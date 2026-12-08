"""El avioncito: cómo vuela, aterriza y dispara (update) y cómo se dibuja (draw)."""

import math
import random

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPainterPath, QPen

TRAIL_LIFE = 2.5  # segundos que dura la estela
SHOT_LIFE, SHOT_EVERY = 1.2, 0.12  # segundos que vuela una bala, y entre bala y bala con X apretada
PLANE = ["  \\", "=--=>", "  /"]  # visto desde arriba, mirando a la derecha; se gira al dibujarlo
PLANE_SIDE = ["|\\____o>", "  o   o"]  # de lado (cerca del suelo), mirando a la derecha
WHEELS = 1.05  # de la mitad del avión a las ruedas, en altos de letra (a escala 1.3)
SCALE = 1.3  # el avión, un poco más grande que las letras de las nubes
SIGHT_DIST = 28  # la mira, a cuántas letras delante de la nariz
LAND_SPEED = 1.5  # para aterrizar: a lo sumo esta velocidad (en veces la de crucero)...
LAND_PITCH = math.radians(20)  # ...y bajando con la nariz a lo sumo así de inclinada
BOOM_LIFE = 1.5  # segundos que dura la explosión al estrellarse
BOOM_COLORS = ((255, 240, 120), (255, 150, 40), (220, 50, 20), (90, 90, 95))  # fuego a humo


class Plane:
    """Posición en píxeles del mapa. Antes de despegar no existe (active = False): la
    primera tecla lo hace entrar solo desde el borde izquierdo hasta el centro."""

    def __init__(self, cw, ch, font, ground_y):
        self.cw, self.ch, self.font = cw, ch, font
        self.ground_y = ground_y  # ground_y(x): y del suelo en esa x
        self.active = False
        self.x = self.y = self.a = self.v = 0.0  # posición, rumbo (radianes) y velocidad (px/s)
        self.intro_x = None  # al despegar: x en pantalla mientras entra solo hasta el centro
        self.landed = False  # en tierra: rueda a lo ancho del suelo
        self.crash = None  # por qué se estrelló (la ventana lo muestra y lo hace despegar de nuevo)
        self.trail = []  # estela al acelerar: (x, y, momento en que se dejó, ala)
        self.shots = []  # balas: [x, y, rumbo, momento del disparo, velocidad px/s]
        self.last_shot = -1.0
        self.trail_img = None

    @property
    def flying(self):
        """Ya se maneja (y la cámara lo sigue)."""
        return self.active and self.intro_x is None

    @property
    def near_ground(self):
        """Cerca del suelo (o en tierra): se ve de lado y valen las reglas para aterrizar."""
        return self.landed or self.ground_y(self.x) - self.y < 6 * self.ch

    def update(self, keys, el, dt, W, H, view):
        """Un cuadro: keys = teclas apretadas, el = segundos de juego, view = esquina de la pantalla."""
        cruise = W / 9  # 9 s en cruzar la pantalla
        if not self.active:
            if not keys:
                return
            self.active, self.v, self.intro_x = True, 2 * cruise, -3 * self.cw
        if self.intro_x is not None:
            # entrada: en coordenadas de pantalla (si no, el viento lo dejaría atrás)
            self.intro_x += self.v * dt
            self.x, self.y = view[0] + self.intro_x, view[1] + H / 2
            if self.intro_x >= W / 2:
                self.intro_x = None
            return
        if self.landed:
            self._roll(keys, dt, cruise)
        else:
            self._fly(keys, dt, cruise)
        self._update_shots(keys, el, dt, cruise)
        self._update_trail(keys, el)

    def _fly(self, k, dt, cruise):
        """En el aire: ← → giran el rumbo, ↑ acelera, ↓ frena; al tocar el suelo aterriza."""
        self.a += ((Qt.Key_Right in k) - (Qt.Key_Left in k)) * 2.5 * dt  # ~2.5 s una vuelta entera
        self.v += ((Qt.Key_Up in k) - (Qt.Key_Down in k)) * cruise * dt
        self.v = min(max(self.v, cruise * 0.4), cruise * 4)
        self.x += math.cos(self.a) * self.v * dt
        self.y = max(self.y + math.sin(self.a) * self.v * dt, 3 * self.cw)  # techo del mapa
        if self.y >= self.ground_y(self.x) - WHEELS * self.ch:
            pitch = math.atan2(math.sin(self.a), abs(math.cos(self.a)))  # + = nariz abajo
            if self.v > LAND_SPEED * cruise:
                self.crash = f"¡te estrellaste! llegaste a {self.v / cruise:.1f}x, frena a {LAND_SPEED}x o menos"
            elif pitch > LAND_PITCH:
                self.crash = f"¡te estrellaste! bajabas a {math.degrees(pitch):.0f}°, baja más suave (≤ {math.degrees(LAND_PITCH):.0f}°)"
            if self.crash:
                return
            self.landed = True
            self.y = self.ground_y(self.x) - WHEELS * self.ch
            self.a = 0.0 if math.cos(self.a) >= 0 else math.pi

    def _roll(self, k, dt, cruise):
        """En tierra: ← → dan la vuelta, ↑ acelera (y a 2x despega), ↓ frena hasta parar."""
        face = -1 if Qt.Key_Left in k else 1 if Qt.Key_Right in k else (1 if math.cos(self.a) >= 0 else -1)
        self.v = min(max(self.v + ((Qt.Key_Up in k) - (Qt.Key_Down in k)) * cruise * dt, 0.0), cruise * 4)
        self.x += face * self.v * dt
        self.y = self.ground_y(self.x) - WHEELS * self.ch
        self.a = 0.0 if face > 0 else math.pi
        if Qt.Key_Up in k and self.v >= 2 * cruise:
            self.landed = False
            self.a = -0.4 if face > 0 else math.pi + 0.4  # nariz arriba
            self.y -= 2

    def _update_shots(self, k, el, dt, cruise):
        """Balas: salen de la nariz, en línea recta, más rápido que el avión (solo en el aire)."""
        self.shots = [b for b in self.shots if el - b[3] < SHOT_LIFE]
        for b in self.shots:
            b[0] += math.cos(b[2]) * b[4] * dt
            b[1] += math.sin(b[2]) * b[4] * dt
        if Qt.Key_X in k and not self.landed and el - self.last_shot >= SHOT_EVERY:
            nose = 2.5 * self.cw * SCALE
            self.shots.append([self.x + math.cos(self.a) * nose, self.y + math.sin(self.a) * nose,
                               self.a, el, self.v + 6 * cruise])
            self.last_shot = el

    def _update_trail(self, k, el):
        """Estela: dos líneas desde la punta de las alas mientras aceleras en el aire."""
        self.trail = [t for t in self.trail if el - t[2] < TRAIL_LIFE]
        if Qt.Key_Up not in k or self.landed:
            return
        ca, sa = math.cos(self.a), math.sin(self.a)
        for side in (-1, 1):
            lx, ly = -0.5 * self.cw * SCALE, side * SCALE * self.ch * SCALE  # punta del ala, sin girar
            tx, ty = self.x + lx * ca - ly * sa, self.y + lx * sa + ly * ca
            last = next((t for t in reversed(self.trail) if t[3] == side), None)
            if last is None or math.hypot(tx - last[0], ty - last[1]) >= self.cw:
                self.trail.append((tx, ty, el, side))

    # --- dibujo --------------------------------------------------------------------------

    def draw(self, p, px, py, el, sight=True):
        """Estela, balas, mira y avión; (px, py) = esquina de lo que se dibuja, en el mapa."""
        if not self.active:
            return
        self._draw_trail(p, px, py, el)
        self._draw_shots(p, px, py)
        if sight and self.intro_x is None and not self.landed:  # en tierra no dispara
            self._draw_sight(p, px, py)
        self._draw_body(p, px, py)

    def _text_path(self, lines):
        """Las líneas como figura (para borde y relleno), centradas en (0, 0)."""
        path = QPainterPath()
        for i, line in enumerate(lines):
            path.addText(-max(map(len, lines)) / 2 * self.cw, (i - (len(lines) - 1) / 2 + 0.3) * self.ch,
                         self.font, line)
        return path

    def _draw_trail(self, p, px, py, el):
        cw, ch = self.cw, self.ch
        if self.trail_img is None:
            # letras de la estela dibujadas una vez: drawText por cada punto, cada cuadro, es lento
            self.trail_img = {}
            for c in "=-.":
                im = QImage(cw, ch, QImage.Format_ARGB32_Premultiplied)
                im.fill(0)
                with QPainter(im) as q:
                    q.setFont(self.font)
                    q.setPen(QColor(255, 255, 255))
                    q.drawText(0, QFontMetrics(self.font).ascent(), c)
                self.trail_img[c] = im
        asc = QFontMetrics(self.font).ascent()
        p.save()
        for tx, ty, t0, _ in self.trail:
            age = (el - t0) / TRAIL_LIFE  # 0 recién hecha .. 1 desaparece
            p.setOpacity(0.9 * (1 - age))
            c = "=" if age < 0.25 else "-" if age < 0.6 else "."
            p.drawImage(round(tx - px - cw / 2), round(ty - py + ch * 0.3) - asc, self.trail_img[c])
        p.restore()

    def _draw_shots(self, p, px, py):
        bullet = self._text_path(["-"])
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        for bx, by, ba, _, _ in self.shots:
            p.save()
            p.translate(bx - px, by - py)
            p.rotate(math.degrees(ba))
            p.scale(1.8, 1.8)  # que se vean a la velocidad que van
            p.strokePath(bullet, QPen(QColor(120, 70, 0), 1.0))
            p.fillPath(bullet, QColor(255, 225, 60))
            p.restore()
        p.restore()

    def _draw_sight(self, p, px, py):
        """Mira: delante de la nariz, siempre derecha (no gira con el avión)."""
        d = SIGHT_DIST * self.cw
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(self.x - px + math.cos(self.a) * d, self.y - py + math.sin(self.a) * d)
        p.scale(SCALE, SCALE)
        p.setOpacity(0.6)  # discreta: que no tape las nubes
        p.fillPath(self._text_path(["(+)"]), QColor(170, 170, 170))
        p.restore()

    def _draw_body(self, p, px, py):
        # cerca del suelo (o en tierra) se ve de lado, con la nariz hacia donde va
        if self.near_ground:
            face = 1 if math.cos(self.a) >= 0 else -1
            pitch = max(-0.6, min(0.6, math.atan2(math.sin(self.a), abs(math.cos(self.a)))))  # + = nariz abajo
            width = max(map(len, PLANE_SIDE))
            sprite = PLANE_SIDE if face > 0 else [
                l.ljust(width)[::-1].translate(str.maketrans("\\/<>[]", "/\\><][")) for l in PLANE_SIDE]
            angle = pitch * face
        else:
            sprite, angle = PLANE, self.a
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(self.x - px, self.y - py)
        p.scale(SCALE, SCALE)
        p.rotate(math.degrees(angle))
        # borde fino y relleno rojo vivo
        path = self._text_path(sprite)
        p.strokePath(path, QPen(QColor(90, 10, 10), 1.2))
        p.fillPath(path, QColor(255, 40, 30))
        p.restore()


class Explosion:
    """Al estrellarse: un destello y chispas de letras que saltan, se apagan a humo y caen."""

    def __init__(self, x, y, el, font, cw, ch):
        self.x, self.y, self.t0, self.cw, self.ch = x, y, el, cw, ch
        self.font = QFont(font)
        self.font.setPixelSize(round(font.pixelSize() * 1.8))  # chispas más grandes que las nubes
        rng = random.Random()
        # hacia arriba y a los costados (el suelo está abajo): (ángulo, distancia, letra, retraso de color)
        self.bits = [(rng.uniform(-math.pi, 0), rng.uniform(0.25, 1) * 32 * cw, rng.choice("*#@%+x"),
                      rng.uniform(0, 0.3)) for _ in range(60)]

    def alive(self, el):
        return el - self.t0 < BOOM_LIFE

    def draw(self, p, px, py, el):
        k = (el - self.t0) / BOOM_LIFE  # 0 recién .. 1 terminó
        if not 0 <= k < 1:
            return
        cx, cy = self.x - px, self.y - py
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        if k < 0.3:  # destello
            p.setOpacity(1 - k / 0.3)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 245, 200))
            r = self.cw * (4 + 30 * k)
            p.drawEllipse(QPointF(cx, cy), r, r * 0.8)
        p.setFont(self.font)
        out = 1 - (1 - k) ** 3  # salen rápido y se frenan
        for a, d, c, late in self.bits:
            col = _blend(BOOM_COLORS, min(1.0, k * 1.6 + late))
            p.setOpacity(min(1.0, 2.5 * (1 - k)))
            p.setPen(QColor(*col))
            bx = cx + math.cos(a) * d * out - self.cw / 2
            by = cy + math.sin(a) * d * out * 0.7 + k * k * 4 * self.ch  # gravedad
            by = min(by, cy + self.ch) + self.ch * 0.6  # no se hunden en el suelo
            p.drawText(QPointF(bx, by), c)
        p.restore()


def _blend(colors, t):
    """Color en t (0..1) a lo largo de la lista de colores."""
    t *= len(colors) - 1
    i = min(int(t), len(colors) - 2)
    f = t - i
    return tuple(round(a + (b - a) * f) for a, b in zip(colors[i], colors[i + 1]))
