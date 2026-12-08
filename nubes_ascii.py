#!/usr/bin/env python3
"""
nubes_ascii.py - Cielo de nubes ASCII animadas en una ventana, con un avioncito.

Usa ruido de valor (value noise) con varias octavas (fBm) para formar
nubes que se mueven con el viento.

Uso:
  python3 nubes_ascii.py
  python3 nubes_ascii.py --seed 42 --density 0.5 --speed 1.5 --cols 180
Flechas: manejar el avión (la cámara lo sigue) · Espacio: foto 1080x1350 · Esc: salir
"""

import argparse
import functools
import os
import random
import sys
import time

import numpy as np

RAMP = " .,-~:;=+*oO#@"  # de cielo despejado a nube densa
CELL = 0.045  # ancho de un carácter en unidades del ruido (más chico = nubes más grandes)
MORPH = 0.06  # qué tan rápido se deforman las nubes (relativo al viento)
PHOTO = (1080, 1350)  # tamaño de la foto (4:5 de Instagram) y proporción de la ventana


class ValueNoise:
    def __init__(self, seed):
        rng = random.Random(seed)
        self.perm = list(range(256))
        rng.shuffle(self.perm)
        self.perm = np.array(self.perm + self.perm)
        self.vals = np.array([rng.random() for _ in range(256)])
        # tabla 257x257 con el valor de cada punto de la grilla, ya calculada:
        # una sola búsqueda por punto en vez de tres (y la fila/columna 256 evita el +1 & 255)
        i = np.arange(257) & 255
        self.table = self.vals[self.perm[(self.perm[i][:, None] + i[None, :]) & 255]].ravel()

    @staticmethod
    def _smooth(t):
        return t * t * t * (t * (t * 6 - 15) + 10)

    def noise(self, x, y):
        # x, y son arrays numpy: se calcula toda la pantalla de una vez
        fx, fy = np.floor(x), np.floor(y)
        u, v = self._smooth(x - fx), self._smooth(y - fy)
        i = (fx.astype(int) & 255) * 257 + (fy.astype(int) & 255)  # índice plano en la tabla
        T = self.table
        a, b = T[i], T[i + 257]
        c, d = T[i + 1], T[i + 258]
        top = a + (b - a) * u
        bot = c + (d - c) * u
        return top + (bot - top) * v

    def fbm(self, x, y, octaves=5):
        total, amp, freq, norm = 0.0, 1.0, 1.0, 0.0
        for _ in range(octaves):
            total += self.noise(x * freq, y * freq) * amp
            norm += amp
            amp *= 0.5
            freq *= 2.0
        return total / norm


def levels(noise, w, h, t, density, zoom, origin, map_rows):
    """Matriz h x w con el nivel (índice en RAMP) de cada celda.

    zoom achica los caracteres sin cambiar el tamaño de las nubes.
    origin: (columna, fila) del mapa en la esquina. map_rows: alto total del mapa en
    filas (para que el suelo quede abajo del mapa)."""
    cover = 1.0 - density  # umbral: más densidad = más nube
    n = len(RAMP) - 1
    y, x = np.mgrid[0:h, 0:w]
    m = t * MORPH
    x = (x + origin[0]) * zoom
    y = y + origin[1]
    # un poco menos de nube cerca del suelo
    fade = 1.0 - (y / max(1, map_rows - 1)) * 0.35
    # y escala el doble porque los caracteres son más altos que anchos
    X, Y = x * CELL, y * zoom * 0.09
    # deformación lenta: un campo de ruido suave y grande empuja la nube de a poco,
    # así se estira e infla por partes en vez de cambiar de golpe
    wx = noise.noise(X * 0.4 + m, Y * 0.4 + 37.0) - 0.5
    wy = noise.noise(X * 0.4 + 71.0, Y * 0.4 + m) - 0.5
    # con letra chica (zoom < 0.8) cabe una quinta octava de textura fina, que da
    # variedad dentro de la nube (con letra grande serían detalles de ~1 carácter: ruido)
    v = noise.fbm(X + wx * 1.2, Y + wy * 1.2, octaves=5 if zoom < 0.8 else 4)
    v = np.maximum(v - cover, 0.0) / (1.0 - cover)
    lv = (np.minimum(1.0, v * 2.2 * fade) * n).astype(int)
    # suelo: tapa las nubes; capa de pasto, pasto con tierra y tierra
    top = ground_top(noise, origin[0] + np.arange(w), zoom, map_rows)
    depth = y - top[None, :]
    g = len(RAMP) + len(STARS) + np.where(depth < 1, 0, np.where(depth < 3, 1, 2))
    return np.where(depth >= 0, g, lv)


def ground_top(noise, cols, zoom, map_rows):
    """Fila del mapa donde empieza el suelo en cada columna: lomas bajas de ~2 pantallas
    de ancho, solo en el último 0.5% del mapa (lo que la interfaz muestra como alt 0%)."""
    c = np.asarray(cols, dtype=float) * zoom * CELL * 0.25
    v = noise.fbm(c, np.full_like(c, 913.7), octaves=3)
    return np.floor(map_rows * (1 - 0.002 - 0.003 * np.clip((v - 0.25) / 0.5, 0, 1)))


SKY_TOP, SKY_BOT = np.array([14, 62, 128]), np.array([120, 180, 230])  # degradado del cielo
SHADOW = np.array([90, 100, 125])  # gris azulado de la base de la nube
# letras extra, después de RAMP en la tabla: estrellas y suelo, con color fijo (sin sombra);
# las del suelo además con fondo propio en vez de cielo
STARS, GROUND = ".+*", "^#%"
EXTRA = STARS + GROUND
EXTRA_FG = np.array([[255, 244, 200]] * len(STARS) + [[130, 210, 90], [80, 150, 60], [140, 105, 70]])
EXTRA_BG = np.array([[0, 0, 0]] * len(STARS) + [[45, 100, 45], [40, 80, 40], [80, 58, 40]])
EXTRA_HAS_BG = np.array([False] * len(STARS) + [True] * len(GROUND))


def stars(origin, w, h, map_rows):
    """Por celda, el índice de letra de una estrella (0 = ninguna). Solo del 80% de altura
    hacia arriba, cada vez más; fijas en el mapa (salen de un hash de la celda)."""
    r = origin[1] + np.arange(h)[:, None]
    c = origin[0] + np.arange(w)[None, :]
    hsh = (((c * 73856093) ^ (r * 19349663)) * 2654435761) & 0xFFFFFF
    alt = 1 - (r + 0.5) / map_rows
    p = np.where(alt >= 0.8, 0.01 + 0.04 * np.minimum(1, (alt - 0.8) / 0.2), 0)
    return np.where(hsh < p * 0x1000000, len(RAMP) + hsh % len(STARS), 0)


@functools.lru_cache(maxsize=4)
def glyphs(fsize):
    """Cada carácter de RAMP + EXTRA dibujado una vez como máscara (0..1): (letras, alto, ancho)."""
    from PIL import Image, ImageDraw, ImageFont

    font = None
    for name in ("DejaVuSansMono-Bold.ttf", "NotoSansMono-Bold.ttf", "DejaVuSansMono.ttf"):
        try:
            font = ImageFont.truetype(name, fsize)
            break
        except OSError:
            pass
    if font is None:
        font = ImageFont.load_default(fsize)  # shortcut: no monoespaciada, instalar DejaVu
    cw = max(1, round(font.getlength("M")))
    asc, desc = font.getmetrics()
    ch = asc + desc
    masks = []
    for c in RAMP + EXTRA:
        im = Image.new("L", (cw, ch))
        ImageDraw.Draw(im).text((0, 0), c, font=font, fill=255)
        masks.append(np.asarray(im, np.float32) / 255)
    return np.stack(masks)


def letter_size(cols, W=1080):
    return max(6, round(W / cols / 0.6))  # monoespaciada: ancho ≈ 0.6 * tamaño


def compose(region, lv, G):
    """Pinta las letras de lv sobre region (el cielo, float32, alto x ancho x 3), en el lugar.
    lv puede traer letras de EXTRA (índices después de RAMP)."""
    _, ch, cw = G.shape
    h, w = lv.shape
    n = len(RAMP) - 1
    extra = lv > n
    e = np.where(extra, lv - n - 1, 0)
    cloud = np.where(extra, 0, lv)
    g = 170 + 85 * cloud / n  # gris -> blanco
    base = np.stack([g, g, np.minimum(255, g + 8)], axis=-1)
    # luz desde arriba: más nube encima que debajo = parte de abajo, en sombra
    pad = np.pad(cloud, ((1, 1), (0, 0)))
    k = np.clip((pad[:-2] - pad[2:]) / n * 2.5, 0.0, 0.75)[..., None]
    color = (base + (SHADOW - base) * k).astype(np.float32)
    color[extra] = EXTRA_FG[e[extra]]
    # fondo propio (suelo) en vez de cielo
    up = lambda a: np.repeat(np.repeat(a, ch, axis=0), cw, axis=1)
    has_bg = extra & EXTRA_HAS_BG[e]
    region[:] = np.where(up(has_bg)[..., None], up(EXTRA_BG[e]).astype(np.float32), region)

    # mosaico: la máscara de cada letra, pintada con el color de su celda
    A = G[lv].transpose(0, 2, 1, 3).reshape(h * ch, w * cw, 1)
    C = np.repeat(np.repeat(color, ch, axis=0), cw, axis=1)
    region += A * (C - region)


def paint_map(noise, t, density, origin, w, h, cols, fsize, map_rows):
    """Un pedazo del mapa: w x h letras desde origin (columna, fila), con el cielo
    oscuro arriba del mapa y claro abajo (así al correr la imagen el cielo no salta)."""
    G = glyphs(fsize)
    _, ch, cw = G.shape
    k = (origin[1] * ch + np.arange(h * ch, dtype=np.float32)) / (map_rows * ch)
    sky = (SKY_TOP + (SKY_BOT - SKY_TOP) * np.clip(k, 0, 1)[:, None]).astype(np.float32)
    img = np.repeat(sky[:, None, :], w * cw, axis=1)
    lv = levels(noise, w, h, t, density, zoom=70 / cols, origin=origin, map_rows=map_rows)
    lv = np.where(lv == 0, stars(origin, w, h, map_rows), lv)
    compose(img, lv, G)
    return np.round(img).astype(np.uint8)


# --- versión rápida para la ventana -------------------------------------------------
SKY_STEPS, SHADE_STEPS = 128, 8  # cielo y sombra en escalones (no se notan) para usar una tabla
_WORKER_NOISE = None


def _init_worker(seed):
    global _WORKER_NOISE
    _WORKER_NOISE = ValueNoise(seed)


def _levels_job(args):
    return levels(_WORKER_NOISE, *args)


@functools.lru_cache(maxsize=2)
def tiles(fsize):
    """Tabla con cada letra ya pintada sobre cada tono de cielo, con cada sombra:
    (SKY_STEPS, letras, SHADE_STEPS, alto, ancho, 3) uint8. Pintar = solo copiar.
    Las letras de EXTRA van siempre con su color, sin sombra (y el suelo con su fondo)."""
    A = glyphs(fsize)[None, :, None, :, :, None]  # 1, letra, 1, alto, ancho, 1
    q = np.linspace(0, 1, SKY_STEPS)[:, None]
    sky = (SKY_TOP + (SKY_BOT - SKY_TOP) * q)[:, None, None, None, None, :]
    n = len(RAMP) - 1
    g = 170 + 85 * np.arange(n + 1) / n
    base = np.stack([g, g, np.minimum(255, g + 8)], axis=-1)[:, None, :]  # letra, 1, 3
    k = np.linspace(0, 0.75, SHADE_STEPS)[None, :, None]
    color = base + (SHADOW - base) * k
    color = np.concatenate([color, np.broadcast_to(EXTRA_FG[:, None], (len(EXTRA), SHADE_STEPS, 3))])
    color = color[None, :, :, None, None, :]
    bg = np.broadcast_to(sky, (SKY_STEPS, len(RAMP) + len(EXTRA), 1, 1, 1, 3)).copy()
    for i in np.flatnonzero(EXTRA_HAS_BG):
        bg[:, len(RAMP) + i] = EXTRA_BG[i]
    return np.round(bg * (1 - A) + color * A).astype(np.uint8)


def paint_map_fast(t, density, origin, w, h, cols, fsize, map_rows, pool, parts):
    """Como paint_map pero mucho más rápido: los niveles se calculan por franjas en
    varios procesos y el dibujo es copiar letras ya pintadas de la tabla `tiles`."""
    zoom = 70 / cols
    # una fila de más arriba y abajo: la sombra mira la fila vecina, también en los bordes
    rows = np.linspace(0, h + 2, parts + 1).astype(int)
    jobs = [(w, r1 - r0, t, density, zoom, (origin[0], origin[1] - 1 + r0), map_rows)
            for r0, r1 in zip(rows[:-1], rows[1:])]
    lv = np.vstack(list(pool.map(_levels_job, jobs)))
    n = len(RAMP) - 1
    st = stars(origin, w, h, map_rows)
    cloud = np.where(lv > n, 0, lv)
    shade = np.clip((cloud[:-2] - cloud[2:]) / n * 2.5, 0.0, 0.75)
    shade = np.round(shade / 0.75 * (SHADE_STEPS - 1)).astype(int)
    lv = lv[1:-1]
    shade[lv > n] = 0
    lv = np.where(lv == 0, st, lv)
    T = tiles(fsize)
    ch, cw = T.shape[3:5]
    # cielo según la fila en el mapa (oscuro arriba, claro abajo)
    k = (origin[1] + np.arange(h) + 0.5) / map_rows
    sky = np.round(np.clip(k, 0, 1) * (SKY_STEPS - 1)).astype(int)[:, None]
    return T[sky, lv, shade].transpose(0, 2, 1, 3, 4).reshape(h * ch, w * cw, 3)


TRAIL_LIFE = 2.5  # segundos que dura la estela
PLANE = ["  \\", "=--=>", "  /"]  # avioncito visto desde arriba, mirando a la derecha; se gira al dibujarlo


def run_window(noise, seed, density, speed, cols, fps):
    """Animación en una ventana: un cielo enorme que recorres manejando el avioncito.

    El mapa es infinito a lo ancho y MAP_SCREENS pantallas de alto (arriba cielo oscuro,
    abajo el horizonte). La nube se corre de a píxel, no de a letra."""
    import multiprocessing
    from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor

    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen
    from PySide6.QtWidgets import QApplication, QWidget

    MAP_SCREENS = 6
    step_t = CELL * 70 / cols  # tiempo que tarda el viento en correr una letra
    # letra y nubes del mismo tamaño que en la foto de 1080 de ancho
    fsize = letter_size(cols)
    _, ch, cw = glyphs(fsize).shape
    # se calcula un pedazo con M letras de margen por lado, alineado a una grilla de M:
    # mientras la vista se mueva dentro del margen (viento o avión) solo se corre la
    # imagen de a píxel, y el cálculo pesado pasa cada M letras, en otro hilo
    M = 24
    EPOCH_HZ = 2  # cada cuánto se actualiza la deformación de las nubes (veces por segundo)
    parts = min(8, os.cpu_count() or 1)
    # procesos (no hilos): el cálculo de ruido es muchas operaciones chicas y en hilos
    # se estorban entre sí; "spawn" porque hacer fork con Qt abierto no es seguro
    procs = ProcessPoolExecutor(parts, multiprocessing.get_context("spawn"),
                                initializer=_init_worker, initargs=(seed,))

    class Sky(QWidget):
        def __init__(self):
            super().__init__()
            self.setWindowTitle("Asciifly")
            # 4:5 como la foto, lo más grande que entre en la pantalla
            scr = QApplication.primaryScreen().availableGeometry()
            hh = min(PHOTO[1], int(scr.height() * 0.9))
            self.resize(min(int(hh * PHOTO[0] / PHOTO[1]), scr.width()), hh)
            self.start = time.monotonic()
            self.pan = [0.0, None]  # corrimiento de la cámara; y se ubica al mostrar (mitad del mapa)
            self.dir = (0, 0)  # hacia dónde vuela el avión: para calcular eso antes
            self.pool = ThreadPoolExecutor(1)  # arma los pedazos sin trabar la ventana
            self.frames = {}
            self.shown = None  # último pedazo listo: (clave, imagen)
            self.plane = None  # [x, y en el mapa, rumbo en radianes, velocidad px/s]
            self.intro_x = None  # al despegar: x en pantalla mientras entra solo hasta el centro
            self.trail = []  # estela al acelerar: (x, y en el mapa, momento en que se dejó)
            self.keys = set()
            self.last = 0.0
            self.font_ = QFont("DejaVu Sans Mono")
            self.font_.setPixelSize(fsize)
            self.font_.setBold(True)
            self.hud_font = QFont("DejaVu Sans Mono")
            self.hud_font.setPixelSize(13)
            self.toast = ("", 0.0)  # (mensaje, hasta cuándo se muestra)
            timer = QTimer(self)
            timer.setTimerType(Qt.PreciseTimer)
            timer.timeout.connect(self.update)
            timer.start(max(1, round(1000 / fps)))

        def now(self):
            return (time.monotonic() - self.start) * 0.45 * speed

        def map_rows(self):
            return MAP_SCREENS * (self.height() // ch)

        def clamp_pan(self):
            top = self.map_rows() * ch - self.height()
            if self.pan[1] is None:
                self.pan[1] = top / 2
            self.pan[1] = min(max(self.pan[1], 0.0), top)

        def view(self):
            """Posición de la esquina de la vista en el mapa, en píxeles."""
            self.clamp_pan()
            return self.now() / step_t * cw + self.pan[0], self.pan[1]

        def piece(self, bx, by, epoch):
            key = (bx, by, epoch, self.width(), self.height())
            if key not in self.frames:
                w = -(-self.width() // cw) + 3 * M
                h = -(-self.height() // ch) + 3 * M
                origin = (bx * M - M, by * M - M)
                # todos los pedazos de una misma época con la misma deformación: encajan
                t = epoch / EPOCH_HZ * 0.45 * speed
                self.frames[key] = self.pool.submit(
                    paint_map_fast, t, density, origin, w, h, cols, fsize,
                    self.map_rows(), procs, parts)
            return key, self.frames[key]

        def paintEvent(self, _):
            self.fly()
            px, py = self.view()
            bx, by = int(px // (cw * M)), int(py // (ch * M))
            epoch = int((time.monotonic() - self.start) * EPOCH_HZ)
            key, fut = self.piece(bx, by, epoch)
            # ya calculándose: hacia donde va el viento y hacia donde vuela el avión
            dx, dy = self.dir
            want = {key}
            for nb in {(bx + 1, by), (bx + dx, by), (bx, by + dy), (bx + dx, by + dy)}:
                want.add(self.piece(*nb, epoch)[0])
            if fut.done() or self.shown is None:
                self.shown = (key, fut.result())
            # olvidar (y cancelar si no empezaron) los pedazos que ya no sirven
            for k in [k for k in self.frames if k not in want]:
                self.frames.pop(k).cancel()
            (sbx, sby, *_), img = self.shown
            # si el pedazo nuevo no está listo, se sigue mostrando el anterior (tiene margen)
            qimg = QImage(img.data, img.shape[1], img.shape[0], img.strides[0], QImage.Format_RGB888)
            with QPainter(self) as p:
                p.fillRect(self.rect(), QColor(*SKY_BOT))
                p.drawImage(round((sbx * M - M) * cw - px), round((sby * M - M) * ch - py), qimg)
                self.draw_plane(p, px, py)
                self.draw_hud(p, py)

        def draw_hud(self, p, py):
            """Interfaz: datos del vuelo arriba a la izquierda, controles abajo, avisos al centro."""
            def box(lines, x, y, anchor_bottom=False):
                fm = p.fontMetrics()
                lh = fm.height()
                w = max(fm.horizontalAdvance(t) for t in lines) + 20
                h = lh * len(lines) + 12
                if anchor_bottom:
                    y -= h
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(10, 20, 40, 150))
                p.drawRoundedRect(x, y, w, h, 8, 8)
                p.setPen(QColor(235, 240, 250))
                for i, t in enumerate(lines):
                    p.drawText(x + 10, y + 6 + fm.ascent() + i * lh, t)
                return w, h

            p.setFont(self.hud_font)
            info = [f"seed  {seed}"]
            if self.plane:
                x, y, _, v = self.plane
                info.append(f"vel   {v / (self.width() / 9):.1f}x")
                info.append(f"alt   {int(100 * (1 - y / (self.map_rows() * ch)))}%")  # truncado: 0% = en el suelo
            box(info, 12, 12)
            keys = ["← →  girar   ↑ ↓  acelerar / frenar", "Espacio  foto   Esc  salir"]
            if not self.plane:
                keys.insert(0, "pulsa una flecha para despegar")
            elif self.intro_x is not None:
                keys.insert(0, "despegando...")
            box(keys, 12, self.height() - 12, anchor_bottom=True)
            msg, until = self.toast
            if msg and time.monotonic() < until:
                fm = p.fontMetrics()
                box([msg], (self.width() - fm.horizontalAdvance(msg) - 20) // 2, 12)

        def fly(self):
            """Mueve el avión: ← → giran el rumbo, ↑ acelera, ↓ frena. Con la primera
            flecha entra solo desde el borde izquierdo; al llegar al centro se maneja y la
            cámara lo sigue."""
            import math

            el = time.monotonic() - self.start
            dt, self.last = el - self.last, el
            k, W, H = self.keys, self.width(), self.height()
            cruise = W / 9  # 9 s en cruzar la pantalla
            if self.plane is None:
                if not k:
                    return
                self.plane = [0.0, 0.0, 0.0, 2 * cruise]
                self.intro_x = -3 * cw
            if self.intro_x is not None:
                # entrada: en coordenadas de pantalla (si no, el viento lo dejaría atrás)
                self.intro_x += self.plane[3] * dt
                vx, vy = self.view()
                self.plane[0], self.plane[1] = vx + self.intro_x, vy + H / 2
                if self.intro_x >= W / 2:
                    self.intro_x = None
                return
            x, y, a, v = self.plane
            a += ((Qt.Key_Right in k) - (Qt.Key_Left in k)) * 2.5 * dt  # ~2.5 s una vuelta entera
            v += ((Qt.Key_Up in k) - (Qt.Key_Down in k)) * cruise * dt
            v = min(max(v, cruise * 0.4), cruise * 4)
            x += math.cos(a) * v * dt
            y += math.sin(a) * v * dt
            r = 3 * cw  # medio avión de margen
            ground = ground_top(noise, [x / cw], 70 / cols, self.map_rows())[0] * ch
            y = min(max(y, r), ground - r)  # el mapa tiene techo y suelo
            # cámara centrada en el avión (clamp_pan la frena en el borde de arriba y abajo)
            self.pan[0] = x - W / 2 - self.now() / step_t * cw
            self.pan[1] = y - H / 2
            self.dir = (round(math.cos(a)), round(math.sin(a)))  # calcular antes hacia donde vuela
            self.plane = [x, y, a, v]
            # estela: dos líneas desde la punta de las alas mientras aceleras; se desvanece
            self.trail = [t for t in self.trail if el - t[2] < TRAIL_LIFE]
            if Qt.Key_Up in k:
                ca, sa = math.cos(a), math.sin(a)
                for side in (-1, 1):
                    lx, ly = -0.5 * cw * 1.3, side * 1.3 * ch * 1.3  # punta del ala, sin girar
                    tx, ty = x + lx * ca - ly * sa, y + lx * sa + ly * ca
                    last = next((t for t in reversed(self.trail) if t[3] == side), None)
                    if last is None or math.hypot(tx - last[0], ty - last[1]) >= cw:
                        self.trail.append((tx, ty, el, side))

        def draw_plane(self, p, px, py):
            import math

            if self.plane is None:
                return
            el = time.monotonic() - self.start
            p.save()
            p.setFont(self.font_)
            for tx, ty, t0, _ in self.trail:
                age = (el - t0) / TRAIL_LIFE  # 0 recién hecha .. 1 desaparece
                p.setPen(QColor(255, 255, 255, round(230 * (1 - age))))
                p.drawText(round(tx - px - cw / 2), round(ty - py + ch * 0.3), "=" if age < 0.25 else "-" if age < 0.6 else ".")
            p.restore()
            x, y, a, _ = self.plane
            path = QPainterPath()
            for i, line in enumerate(PLANE):
                path.addText(-2.5 * cw, (i - 0.7) * ch, self.font_, line)  # centrado en (x, y)
            p.save()
            p.setRenderHint(QPainter.Antialiasing)
            p.translate(x - px, y - py)
            p.scale(1.3, 1.3)  # un poco más grande que las letras de las nubes
            p.rotate(math.degrees(a))
            # borde fino y relleno rojo vivo
            p.strokePath(path, QPen(QColor(90, 10, 10), 1.2))
            p.fillPath(path, QColor(255, 40, 30))
            p.restore()

        def keyReleaseEvent(self, e):
            if not e.isAutoRepeat():
                self.keys.discard(e.key())

        def keyPressEvent(self, e):
            if e.key() in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down):
                self.keys.add(e.key())
            if e.key() in (Qt.Key_Escape, Qt.Key_Q):
                self.close()
            elif e.key() == Qt.Key_Space:
                # foto de lo que se ve, a tamaño de foto, centrada en la vista
                px, py = self.view()
                cx = int((px + self.width() / 2 - PHOTO[0] / 2) // cw)
                cy = int((py + self.height() / 2 - PHOTO[1] / 2) // ch)
                img = paint_map(noise, self.now(), density, (cx, cy), -(-PHOTO[0] // cw),
                                -(-PHOTO[1] // ch), cols, fsize, self.map_rows())
                img = np.ascontiguousarray(img[:PHOTO[1], :PHOTO[0]])
                qimg = QImage(img.data, PHOTO[0], PHOTO[1], img.strides[0], QImage.Format_RGB888)
                with QPainter(qimg) as p:  # el avión, en el mismo lugar que en la ventana
                    self.draw_plane(p, cx * cw, cy * ch)
                folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fotos")
                os.makedirs(folder, exist_ok=True)
                path = os.path.join(folder, f"nube_{seed}_{int(time.time())}.png")
                qimg.save(path)
                print(f"foto guardada: {path}")
                self.toast = (f"foto guardada: fotos/{os.path.basename(path)}", time.monotonic() + 2.5)

        def closeEvent(self, e):
            self.pool.shutdown(wait=False, cancel_futures=True)
            procs.shutdown(wait=False, cancel_futures=True)
            print(f"seed={seed}")
            super().closeEvent(e)

    app = QApplication.instance() or QApplication(sys.argv[:1])
    win = Sky()
    win.show()
    app.exec()


def main():
    p = argparse.ArgumentParser(description="Nubes ASCII animadas")
    p.add_argument("--seed", type=int, default=None, help="semilla")
    p.add_argument("--density", type=float, default=0.55, help="cantidad de nubes 0.1-0.9 (def. 0.55)")
    p.add_argument("--speed", type=float, default=1.0, help="velocidad del viento")
    p.add_argument("--fps", type=float, default=60.0)
    p.add_argument("--cols", type=int, default=180, help="letras a lo ancho de la foto (más = letra más chica)")
    args = p.parse_args()

    seed = args.seed if args.seed is not None else random.randrange(1 << 30)
    density = max(0.05, min(0.95, args.density))
    try:
        run_window(ValueNoise(seed), seed, density, args.speed, max(10, args.cols), args.fps)
    except ImportError:
        sys.exit("falta PySide6: pip install PySide6")


if __name__ == "__main__":
    main()
