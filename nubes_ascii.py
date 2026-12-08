#!/usr/bin/env python3
"""
nubes_ascii.py - Cielo de nubes ASCII animadas en una ventana, con un avioncito.

Usa ruido de valor (value noise) con varias octavas (fBm) para formar
nubes que se mueven con el viento. El cielo se dibuja en la tarjeta gráfica con un
shader (wgpu, que en Linux corre sobre Vulkan).

Uso:
  .venv/bin/python nubes_ascii.py
Flechas: manejar el avión (la cámara lo sigue) · Espacio: foto 1080x1350 · Esc: menú de configuración
"""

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
MONO = ["DejaVu Sans Mono", "Consolas", "Menlo"]  # letra de ancho fijo de Linux, Windows y macOS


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


def ground_top(noise, cols, zoom, map_rows):
    """Fila del mapa donde empieza el suelo en cada columna: lomas bajas de ~2 pantallas
    de ancho, solo en el último 0.5% del mapa (lo que la interfaz muestra como alt 0%).
    Igual que ground_top del shader; acá solo para que el avión no lo atraviese."""
    c = np.asarray(cols, dtype=float) * zoom * CELL * 0.25
    v = noise.fbm(c, np.full_like(c, 913.7), octaves=3)
    return np.floor(map_rows * (1 - 0.002 - 0.003 * np.clip((v - 0.25) / 0.5, 0, 1)))


SKY_TOP, SKY_BOT = np.array([14, 62, 128]), np.array([120, 180, 230])  # degradado del cielo
SHADOW = np.array([90, 100, 125])  # gris azulado de la base de la nube
# letras extra, después de RAMP en el atlas: estrellas y suelo (pasto, pasto con tierra, tierra)
STARS, GROUND, STORM = ".+*", "^#%", "/\\"  # tormenta: lluvia "/", rayo "/" y "\\"
EXTRA = STARS + GROUND + STORM
STAR = (255, 244, 200)
GROUND_FG = ((130, 210, 90), (80, 150, 60), (140, 105, 70))
GROUND_BG = ((45, 100, 45), (40, 80, 40), (80, 58, 40))  # el suelo tapa el cielo


@functools.lru_cache(maxsize=4)
def glyphs(fsize):
    """Cada carácter de RAMP + EXTRA dibujado una vez como máscara (0..1): (letras, alto, ancho)."""
    from PIL import Image, ImageDraw, ImageFont

    font = None
    # Linux, Windows (Consolas) y macOS (Menlo): tiene que ser de ancho fijo
    for name in ("DejaVuSansMono-Bold.ttf", "NotoSansMono-Bold.ttf", "DejaVuSansMono.ttf", "consolab.ttf", "Menlo.ttc"):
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


def _vec3(c):
    return f"vec3<f32>({c[0]:.1f}, {c[1]:.1f}, {c[2]:.1f})"


# Shader WGSL: hace por píxel lo mismo que hacía numpy por celda. Cada píxel calcula el
# nivel de nube de su letra (y de las letras de arriba y abajo, para la sombra).
SHADER = f"""
struct U {{ ox: i32, oy: i32, fx: f32, fy: f32, cw: f32, ch: f32, zoom: f32, cover: f32,
           m: f32, map_rows: f32, octaves: i32, time: f32 }};
@group(0) @binding(0) var<uniform> u: U;
@group(0) @binding(1) var table: texture_2d<f32>;  // 257x257 valores del ruido
@group(0) @binding(2) var atlas: texture_2d<f32>;  // las letras, una al lado de la otra

const CELL: f32 = {CELL};
const N: i32 = {len(RAMP) - 1};
const NR: i32 = {len(RAMP)};
const NS: u32 = {len(STARS)}u;
const SLASH: i32 = {len(RAMP) + len(STARS) + len(GROUND)};  // "/" (lluvia y rayo); SLASH + 1 = "\\"
const STORM_SCALE: f32 = 0.08;  // zonas de tormenta de ~4 pantallas

@vertex fn vs(@builtin(vertex_index) i: u32) -> @builtin(position) vec4<f32> {{
    let p = vec2<f32>(f32((i << 1u) & 2u), f32(i & 2u));  // un triángulo que cubre todo
    return vec4<f32>(p * 2.0 - 1.0, 0.0, 1.0);
}}

fn T(ix: i32, iy: i32) -> f32 {{ return textureLoad(table, vec2<i32>(iy, ix), 0).r; }}
fn smooth5(t: f32) -> f32 {{ return t * t * t * (t * (t * 6.0 - 15.0) + 10.0); }}

fn noise(x: f32, y: f32) -> f32 {{
    let fx = floor(x); let fy = floor(y);
    let su = smooth5(x - fx); let sv = smooth5(y - fy);
    let ix = i32(fx) & 255; let iy = i32(fy) & 255;
    let a = T(ix, iy); let b = T(ix + 1, iy); let c = T(ix, iy + 1); let d = T(ix + 1, iy + 1);
    let top = a + (b - a) * su; let bot = c + (d - c) * su;
    return top + (bot - top) * sv;
}}

fn fbm(x: f32, y: f32, oct: i32) -> f32 {{
    var total = 0.0; var amp = 1.0; var freq = 1.0; var norm = 0.0;
    for (var k = 0; k < oct; k++) {{
        total += noise(x * freq, y * freq) * amp; norm += amp; amp *= 0.5; freq *= 2.0;
    }}
    return total / norm;
}}

fn ground_top(col: i32) -> f32 {{
    let g = fbm(f32(col) * u.zoom * CELL * 0.25, 913.7, 3);
    return floor(u.map_rows * (1.0 - 0.002 - 0.003 * clamp((g - 0.25) / 0.5, 0.0, 1.0)));
}}

fn hash(a: i32, b: i32) -> u32 {{
    return ((bitcast<u32>(a) * 73856093u) ^ (bitcast<u32>(b) * 19349663u)) * 2654435761u & 0xFFFFFFu;
}}

// coordenadas del ruido de las zonas de tormenta (fijas en el mapa)
fn storm_xy(col: i32, row: i32) -> vec2<f32> {{
    return vec2<f32>(f32(col) * u.zoom * CELL, f32(row) * u.zoom * 0.09) * STORM_SCALE + vec2<f32>(500.0, 300.0);
}}

// 0 = cielo normal .. 1 = centro de una tormenta
fn storm(col: i32, row: i32) -> f32 {{
    let p = storm_xy(col, row);
    return smoothstep(0.6, 0.72, noise(p.x, p.y));
}}

// nivel de nube (índice en RAMP) de una letra del mapa
fn cloud(col: i32, row: i32) -> i32 {{
    let X = f32(col) * u.zoom * CELL;
    let Y = f32(row) * u.zoom * 0.09;  // las letras son el doble de altas que anchas
    let low = f32(row) / max(1.0, u.map_rows - 1.0);  // 0 arriba .. 1 en el suelo
    // menos nube abajo, y del 10% de altitud al suelo se van difuminando hasta desaparecer
    let fade = (1.0 - low * 0.35) * smoothstep(0.0, 0.1, 1.0 - low);
    // deformación lenta: un ruido grande empuja la nube de a poco
    let wx = noise(X * 0.4 + u.m, Y * 0.4 + 37.0) - 0.5;
    let wy = noise(X * 0.4 + 71.0, Y * 0.4 + u.m) - 0.5;
    var v = fbm(X + wx * 1.2, Y + wy * 1.2, u.octaves);
    let cover = u.cover - 0.2 * storm(col, row);  // en la tormenta, más nube
    v = max(v - cover, 0.0) / (1.0 - cover);
    return i32(min(1.0, v * 2.2 * fade) * f32(N));
}}

@fragment fn fs(@builtin(position) pos: vec4<f32>) -> @location(0) vec4<f32> {{
    let cs = vec2<f32>(u.cw, u.ch);
    let gp = vec2<f32>(u.fx, u.fy) + floor(pos.xy);  // píxel desde la esquina de la letra de origen
    let cell = floor(gp / cs);
    let inner = vec2<i32>(gp - cell * cs);
    let col = u.ox + i32(cell.x);
    let row = u.oy + i32(cell.y);
    let k = clamp((f32(u.oy) * u.ch + gp.y) / (u.map_rows * u.ch), 0.0, 1.0);
    let st = storm(col, row);
    let sky = mix({_vec3(SKY_TOP)} + ({_vec3(SKY_BOT)} - {_vec3(SKY_TOP)}) * k, vec3<f32>(55.0, 65.0, 85.0), st * 0.7);
    // relámpago: cada zona (celda del ruido de tormenta) a veces destella un instante
    let zp = storm_xy(col, row);
    let zone = floor(zp);
    let slot = i32(floor(u.time * 0.8));
    let hz = hash(i32(zone.x) + slot * 7919, i32(zone.y));
    var flash = 0.0;
    if (hz % 3u == 0u) {{
        // se apaga hacia el borde de la zona, para que no se vea un corte recto
        let e = min(fract(zp), 1.0 - fract(zp));
        flash = exp(-fract(u.time * 0.8) * 12.0) * smoothstep(0.0, 0.25, min(e.x, e.y));
    }}
    var bg = sky;
    var fg = sky;
    var idx = 0;
    let top = ground_top(col);
    if (f32(row) >= top) {{
        var g = 0;
        if (f32(row) - top >= 1.0) {{ g = 1; }}
        if (f32(row) - top >= 3.0) {{ g = 2; }}
        var gfg = array<vec3<f32>, 3>({", ".join(_vec3(c) for c in GROUND_FG)});
        var gbg = array<vec3<f32>, 3>({", ".join(_vec3(c) for c in GROUND_BG)});
        idx = NR + i32(NS) + g; fg = gfg[g]; bg = gbg[g];
    }} else {{
        let lv = cloud(col, row);
        if (lv == 0) {{
            // estrellas: fijas en el mapa (hash de la celda), del 80% de altura hacia arriba
            let h = hash(col, row);
            let alt = 1.0 - (f32(row) + 0.5) / u.map_rows;
            if (alt >= 0.8 && f32(h) < (0.01 + 0.04 * min(1.0, (alt - 0.8) / 0.2)) * 16777216.0) {{
                idx = NR + i32(h % NS); fg = {_vec3(STAR)};
            }}
        }} else {{
            // luz desde arriba: más nube encima que debajo = base de la nube, en sombra
            var above = 0; var below = 0;
            if (f32(row - 1) < top) {{ above = cloud(col, row - 1); }}
            if (f32(row + 1) < top) {{ below = cloud(col, row + 1); }}
            let g = 170.0 + 85.0 * f32(lv) / f32(N);
            let base = vec3<f32>(g, g, min(255.0, g + 8.0));
            let sh = clamp(f32(above - below) / f32(N) * 2.5, 0.0, 0.75);
            fg = base + ({_vec3(SHADOW)} - base) * sh;
            let dark = 60.0 + 60.0 * f32(lv) / f32(N);  // nube de tormenta: gris plomo
            fg = mix(fg, vec3<f32>(dark, dark, dark + 12.0) * (1.0 - 0.5 * sh), st * 0.85);
            idx = lv;
        }}
        // lluvia: gotas "/" que caen y el viento corre a la izquierda; sobre cielo y nube liviana
        let fall = u.time * 60.0;
        let wet = f32(hash(col + i32(floor(fall * 0.25)), row - i32(floor(fall)))) < 0.2 * st * 16777216.0;
        if (wet && lv <= 3 && f32(row) / u.map_rows > 0.2) {{
            idx = SLASH; fg = vec3<f32>(150.0, 175.0, 220.0);
        }}
        // rayos: algunos bloques de 120x40 letras tienen un zigzag de "\\" y "/" mientras destella
        let cb = i32(floor(f32(col) / 120.0));
        let rb = i32(floor(f32(row) / 40.0));
        let hb = hash(cb * 31 + slot * 7919, rb);
        let cx = cb * 120 + 20 + i32(hb % 80u);
        let zz = ((row % 6) + 6) % 6;
        if (hb % 4u == 0u && flash > 0.2 && st > 0.5 && lv < 6 && col == cx + min(zz, 6 - zz)) {{
            idx = select(SLASH, SLASH + 1, zz < 3); fg = vec3<f32>(255.0, 255.0, 210.0);
        }}
        bg = mix(bg, vec3<f32>(235.0, 240.0, 255.0), flash * st * 0.35);
        fg = mix(fg, vec3<f32>(255.0, 255.0, 255.0), flash * st * 0.35);
    }}
    let a = textureLoad(atlas, vec2<i32>(idx * i32(u.cw) + inner.x, inner.y), 0).r;
    return vec4<f32>((bg * (1.0 - a) + fg * a) / 255.0, 1.0);
}}
"""


class GpuSky:
    """El cielo dibujado en la tarjeta gráfica con wgpu (en Linux, sobre Vulkan)."""

    def __init__(self, noise, fsize, density, cols):
        import wgpu

        self.wgpu = wgpu
        adapter = wgpu.gpu.request_adapter_sync(power_preference="high-performance")
        self.dev = dev = adapter.request_device_sync()
        G = glyphs(fsize)
        L, self.ch, self.cw = G.shape
        self.zoom, self.cover = 70 / cols, 1.0 - density
        self.octaves = 5 if self.zoom < 0.8 else 4  # con letra chica cabe una octava más de detalle

        def texture(data, fmt, bpp):
            h, w = data.shape
            tex = dev.create_texture(size=(w, h, 1), format=fmt,
                                     usage=wgpu.TextureUsage.TEXTURE_BINDING | wgpu.TextureUsage.COPY_DST)
            dev.queue.write_texture({"texture": tex}, np.ascontiguousarray(data),
                                    {"bytes_per_row": w * bpp}, (w, h, 1))
            return tex

        table = texture(noise.table.astype(np.float32).reshape(257, 257), wgpu.TextureFormat.r32float, 4)
        atlas = np.round(G * 255).astype(np.uint8).transpose(1, 0, 2).reshape(self.ch, L * self.cw)
        atlas = texture(atlas, wgpu.TextureFormat.r8unorm, 1)
        module = dev.create_shader_module(code=SHADER)
        self.pipe = dev.create_render_pipeline(
            layout="auto",
            vertex={"module": module, "entry_point": "vs"},
            fragment={"module": module, "entry_point": "fs",
                      "targets": [{"format": wgpu.TextureFormat.rgba8unorm}]},
            primitive={"topology": wgpu.PrimitiveTopology.triangle_list},
        )
        self.ubuf = dev.create_buffer(size=48, usage=wgpu.BufferUsage.UNIFORM | wgpu.BufferUsage.COPY_DST)
        self.bind = dev.create_bind_group(layout=self.pipe.get_bind_group_layout(0), entries=[
            {"binding": 0, "resource": {"buffer": self.ubuf}},
            {"binding": 1, "resource": table.create_view()},
            {"binding": 2, "resource": atlas.create_view()},
        ])
        self.targets = {}  # una textura de salida por tamaño (ventana, foto)

    def render(self, px, py, w, h, t, map_rows):
        """Imagen RGBA (h x w x 4, uint8) del mapa desde el píxel (px, py)."""
        import struct

        wgpu = self.wgpu
        px, py = int(np.floor(px)), int(np.floor(py))
        ox, oy = px // self.cw, py // self.ch
        self.dev.queue.write_buffer(self.ubuf, 0, struct.pack(
            "<iiffffffffif", ox, oy, px - ox * self.cw, py - oy * self.ch, self.cw, self.ch,
            self.zoom, self.cover, t * MORPH, map_rows, self.octaves, t))
        if (w, h) not in self.targets:
            self.targets[(w, h)] = self.dev.create_texture(
                size=(w, h, 1), format=wgpu.TextureFormat.rgba8unorm,
                usage=wgpu.TextureUsage.RENDER_ATTACHMENT | wgpu.TextureUsage.COPY_SRC)
        tex = self.targets[(w, h)]
        enc = self.dev.create_command_encoder()
        rp = enc.begin_render_pass(color_attachments=[{
            "view": tex.create_view(), "load_op": wgpu.LoadOp.clear,
            "store_op": wgpu.StoreOp.store, "clear_value": (0, 0, 0, 1)}])
        rp.set_pipeline(self.pipe)
        rp.set_bind_group(0, self.bind)
        rp.draw(3)
        rp.end()
        self.dev.queue.submit([enc.finish()])
        # shortcut: se trae la imagen de vuelta para pintar encima con QPainter (avión, interfaz);
        # cuesta ~1-2 ms por cuadro, si molesta, presentar directo en la ventana con rendercanvas
        data = self.dev.queue.read_texture({"texture": tex}, {"bytes_per_row": w * 4, "rows_per_image": h},
                                           (w, h, 1))
        return np.frombuffer(data, np.uint8).reshape(h, w, 4)


TRAIL_LIFE = 2.5  # segundos que dura la estela
SHOT_LIFE, SHOT_EVERY = 1.2, 0.12  # segundos que vuela una bala, y entre bala y bala con X apretada
PLANE = ["  \\", "=--=>", "  /"]  # avioncito visto desde arriba, mirando a la derecha; se gira al dibujarlo
PLANE_SIDE = ["|\\____o>", "  o   o"]  # de lado (cerca del suelo), mirando a la derecha
WHEELS = 1.05  # de la mitad del avión a las ruedas, en altos de letra (a escala 1.3)


SIZES = (120, 150, 180, 220, 260)  # letras a lo ancho de la foto (más = letra más chica)
FPS_CHOICES = (None, 30, 60, 120, 144)  # None = los del monitor


def run_window(cfg):
    """Animación en una ventana: un cielo enorme que recorres manejando el avioncito.

    El mapa es infinito a lo ancho y MAP_SCREENS pantallas de alto (arriba cielo oscuro,
    abajo el suelo). El cielo lo dibuja la tarjeta gráfica en cada cuadro. Esc abre el menú
    de configuración (cfg: seed, density, speed, cols, fps)."""
    import math

    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPainterPath, QPen
    from PySide6.QtWidgets import QApplication, QWidget

    MAP_SCREENS = 6
    app = QApplication.instance() or QApplication(sys.argv[:1])

    class Sky(QWidget):
        def __init__(self):
            super().__init__()
            self.setWindowTitle("Asciifly")
            # 4:5 como la foto, lo más grande que entre en la pantalla
            scr = QApplication.primaryScreen().availableGeometry()
            hh = min(PHOTO[1], int(scr.height() * 0.9))
            self.resize(min(int(hh * PHOTO[0] / PHOTO[1]), scr.width()), hh)
            self.cfg = dict(cfg)
            self.start = time.monotonic()
            self.paused_at = None  # con el menú abierto el juego se detiene
            self.t_base = self.el_base = 0.0  # para cambiar la velocidad del viento sin saltos
            self.menu = None  # índice de la opción elegida, o None si el menú está cerrado
            self.keys = set()
            self.last = 0.0
            self.hud_font = QFont(MONO)
            self.hud_font.setPixelSize(13)
            self.menu_font = QFont(MONO)
            self.menu_font.setPixelSize(16)
            self.toast = ("", 0.0)  # (mensaje, hasta cuándo se muestra)
            self.timer = QTimer(self)
            self.timer.setTimerType(Qt.PreciseTimer)
            self.timer.timeout.connect(self.update)
            self.setup()
            self.set_fps()

        def setup(self):
            """(Re)arma el cielo con la seed y el tamaño de letra de cfg; el avión vuelve a despegar."""
            c = self.cfg
            self.noise = ValueNoise(c["seed"])
            self.fsize = letter_size(c["cols"])  # letra y nubes como en la foto de 1080 de ancho
            self.gpu = GpuSky(self.noise, self.fsize, c["density"], c["cols"])
            self.cw, self.ch = self.gpu.cw, self.gpu.ch
            self.step_t = CELL * 70 / c["cols"]  # tiempo que tarda el viento en correr una letra
            self.font_ = QFont(MONO)
            self.font_.setPixelSize(self.fsize)
            self.font_.setBold(True)
            self.trail_img = None
            self.pan = [0.0, None]  # corrimiento de la cámara; y se ubica al mostrar (mitad del mapa)
            self.t_base, self.el_base = self.now(), self.el()  # el viento sigue desde donde iba
            self.plane = None  # [x, y en el mapa, rumbo en radianes, velocidad px/s]
            self.intro_x = None  # al despegar: x en pantalla mientras entra solo hasta el centro
            self.trail = []  # estela al acelerar: (x, y en el mapa, momento en que se dejó)
            self.landed = False  # en tierra: rueda a lo ancho del suelo
            self.shots = []  # balas: [x, y en el mapa, rumbo, momento del disparo, velocidad px/s]
            self.last_shot = -1.0

        def set_fps(self):
            # tantos cuadros por segundo como refresca el monitor, salvo que se elija otro
            hz = self.cfg["fps"] or QApplication.primaryScreen().refreshRate() or 60
            self.timer.start(max(1, round(1000 / hz)))

        def el(self):
            """Segundos de juego (no corren con el menú abierto)."""
            return (self.paused_at or time.monotonic()) - self.start

        def now(self):
            """Tiempo del viento."""
            return getattr(self, "t_base", 0.0) + (self.el() - getattr(self, "el_base", 0.0)) * 0.45 * self.cfg["speed"]

        def map_rows(self):
            return MAP_SCREENS * (self.height() // self.ch)

        def clamp_pan(self):
            # baja un cuarto de pantalla más allá del suelo: en tierra el avión no queda bajo la interfaz
            top = self.map_rows() * self.ch - self.height() * 0.75
            if self.pan[1] is None:
                self.pan[1] = top / 2
            self.pan[1] = min(max(self.pan[1], 0.0), top)

        def view(self):
            """Posición de la esquina de la vista en el mapa, en píxeles."""
            self.clamp_pan()
            return self.now() / self.step_t * self.cw + self.pan[0], self.pan[1]

        def paintEvent(self, _):
            self.fly()
            px, py = self.view()
            img = self.gpu.render(px, py, self.width(), self.height(), self.now(), self.map_rows())
            qimg = QImage(img.data, img.shape[1], img.shape[0], img.strides[0], QImage.Format_RGBA8888)
            with QPainter(self) as p:
                p.drawImage(0, 0, qimg)
                self.draw_plane(p, np.floor(px), np.floor(py))
                self.draw_hud(p)
                if self.menu is not None:
                    self.draw_menu(p)

        def box(self, p, lines, x, y, anchor_bottom=False, bold=None):
            """Recuadro semitransparente con líneas de texto; bold: índice de la línea resaltada."""
            fm = p.fontMetrics()
            lh = fm.height()
            w = max(fm.horizontalAdvance(t) for t in lines) + 20
            h = lh * len(lines) + 12
            if x is None:
                x = (self.width() - w) // 2
            if anchor_bottom:
                y -= h
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(10, 20, 40, 150))
            p.drawRoundedRect(x, y, w, h, 8, 8)
            for i, t in enumerate(lines):
                p.setPen(QColor(255, 210, 90) if i == bold else QColor(235, 240, 250))
                p.drawText(x + 10, y + 6 + fm.ascent() + i * lh, t)
            return w, h

        def draw_hud(self, p):
            """Interfaz: datos del vuelo arriba a la izquierda, controles abajo, avisos al centro."""
            p.setFont(self.hud_font)
            info = [f"seed  {self.cfg['seed']}"]
            if self.plane:
                x, y, _, v = self.plane
                info.append(f"vel   {v / (self.width() / 9):.1f}x")
                alt = 0 if self.landed else int(100 * (1 - y / (self.map_rows() * self.ch)))  # truncado
                info.append(f"alt   {alt}%")
            self.box(p, info, 12, 12)
            keys = ["← →  girar   ↑ ↓  acelerar / frenar", "X  disparar   Espacio  foto   Esc  menú"]
            if not self.plane:
                keys.insert(0, "pulsa una flecha para despegar")
            elif self.intro_x is not None:
                keys.insert(0, "despegando...")
            elif self.landed:
                keys.insert(0, "en tierra: ← → dar la vuelta   ↑ acelerar para despegar")
            self.box(p, keys, 12, self.height() - 12, anchor_bottom=True)
            msg, until = self.toast
            if msg and time.monotonic() < until:
                self.box(p, [msg], None, 12)

        def menu_items(self):
            c = self.cfg
            return [
                ("Continuar", None),
                (f"Densidad de nubes     ◀ {c['density']:.2f} ▶", "density"),
                (f"Velocidad del viento  ◀ {c['speed']:.2f}x ▶", "speed"),
                (f"Tamaño de letra       ◀ {c['cols']} letras ▶", "cols"),
                (f"Cuadros por segundo   ◀ {c['fps'] or 'monitor'} ▶", "fps"),
                (f"Nuevo cielo  (seed {c['seed']})", "seed"),
                ("Salir del juego", "quit"),
            ]

        def draw_menu(self, p):
            p.fillRect(self.rect(), QColor(0, 0, 0, 110))
            p.setFont(self.menu_font)
            items = [f"{'›' if i == self.menu else ' '} {t}" for i, (t, _) in enumerate(self.menu_items())]
            lines = ["CONFIGURACIÓN", ""] + items + ["", "↑ ↓ elegir  ← → cambiar  Enter aceptar  Esc volver"]
            h = p.fontMetrics().height() * len(lines) + 12
            self.box(p, lines, None, (self.height() - h) // 2, bold=self.menu + 2)

        def open_menu(self, on):
            if on:
                self.menu, self.paused_at, self.keys = 0, time.monotonic(), set()
            else:
                self.start += time.monotonic() - self.paused_at
                self.menu = self.paused_at = None

        def menu_key(self, key):
            items = self.menu_items()
            what = items[self.menu][1]
            c = self.cfg
            step = {Qt.Key_Left: -1, Qt.Key_Right: 1}.get(key, 0)
            if key == Qt.Key_Escape:
                self.open_menu(False)
            elif key in (Qt.Key_Up, Qt.Key_Down):
                self.menu = (self.menu + (1 if key == Qt.Key_Down else -1)) % len(items)
            elif step and what == "density":
                c["density"] = round(min(0.9, max(0.1, c["density"] + 0.05 * step)), 2)
                self.gpu.cover = 1.0 - c["density"]
            elif step and what == "speed":
                self.t_base, self.el_base = self.now(), self.el()  # sin salto en el viento
                c["speed"] = min(3.0, max(0.0, c["speed"] + 0.25 * step))
            elif step and what == "cols":
                c["cols"] = SIZES[(SIZES.index(c["cols"]) + step) % len(SIZES)]
                self.setup()
            elif step and what == "fps":
                c["fps"] = FPS_CHOICES[(FPS_CHOICES.index(c["fps"]) + step) % len(FPS_CHOICES)]
                self.set_fps()
            elif key in (Qt.Key_Return, Qt.Key_Enter):
                if what is None:
                    self.open_menu(False)
                elif what == "seed":
                    c["seed"] = random.randrange(1 << 30)
                    self.setup()
                elif what == "quit":
                    self.close()

        def fly(self):
            """Mueve el avión: ← → giran el rumbo, ↑ acelera, ↓ frena. Con la primera
            flecha entra solo desde el borde izquierdo; al llegar al centro se maneja y la
            cámara lo sigue."""
            cw, ch = self.cw, self.ch
            el = self.el()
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
            gy = lambda x: ground_top(self.noise, [x / cw], 70 / self.cfg["cols"], self.map_rows())[0] * ch
            if self.landed:
                # en tierra: ← → dan la vuelta, ↑ acelera (y a 2x despega), ↓ frena hasta parar
                face = -1 if Qt.Key_Left in k else 1 if Qt.Key_Right in k else (1 if math.cos(a) >= 0 else -1)
                v = min(max(v + ((Qt.Key_Up in k) - (Qt.Key_Down in k)) * cruise * dt, 0.0), cruise * 4)
                x += face * v * dt
                y = gy(x) - WHEELS * ch
                a = 0.0 if face > 0 else math.pi
                if Qt.Key_Up in k and v >= 2 * cruise:
                    self.landed = False
                    a = -0.4 if face > 0 else math.pi + 0.4  # nariz arriba
                    y -= 2
            else:
                a += ((Qt.Key_Right in k) - (Qt.Key_Left in k)) * 2.5 * dt  # ~2.5 s una vuelta entera
                v += ((Qt.Key_Up in k) - (Qt.Key_Down in k)) * cruise * dt
                v = min(max(v, cruise * 0.4), cruise * 4)
                x += math.cos(a) * v * dt
                y = max(y + math.sin(a) * v * dt, 3 * cw)  # techo del mapa
                if y >= gy(x) - WHEELS * ch:  # tocó el suelo: aterriza
                    self.landed = True
                    y = gy(x) - WHEELS * ch
                    a = 0.0 if math.cos(a) >= 0 else math.pi
            # cámara centrada en el avión (clamp_pan la frena en el borde de arriba y abajo)
            self.pan[0] = x - W / 2 - self.now() / self.step_t * cw
            self.pan[1] = y - H / 2
            self.plane = [x, y, a, v]
            # estela: dos líneas desde la punta de las alas mientras aceleras; se desvanece
            self.trail = [t for t in self.trail if el - t[2] < TRAIL_LIFE]
            # balas: salen de la nariz, en línea recta, más rápido que el avión
            self.shots = [b for b in self.shots if el - b[3] < SHOT_LIFE]
            for b in self.shots:
                b[0] += math.cos(b[2]) * b[4] * dt
                b[1] += math.sin(b[2]) * b[4] * dt
            if Qt.Key_X in k and el - self.last_shot >= SHOT_EVERY:
                nose = 2.5 * cw * 1.3
                self.shots.append([x + math.cos(a) * nose, y + math.sin(a) * nose, a, el, v + 6 * cruise])
                self.last_shot = el
            if Qt.Key_Up in k and not self.landed:
                ca, sa = math.cos(a), math.sin(a)
                for side in (-1, 1):
                    lx, ly = -0.5 * cw * 1.3, side * 1.3 * ch * 1.3  # punta del ala, sin girar
                    tx, ty = x + lx * ca - ly * sa, y + lx * sa + ly * ca
                    last = next((t for t in reversed(self.trail) if t[3] == side), None)
                    if last is None or math.hypot(tx - last[0], ty - last[1]) >= cw:
                        self.trail.append((tx, ty, el, side))

        def draw_plane(self, p, px, py, sight=True):
            if self.plane is None:
                return
            cw, ch = self.cw, self.ch
            el = self.el()
            if self.trail_img is None:
                # letras de la estela dibujadas una vez: drawText por cada punto, cada cuadro, es lento
                self.trail_img = {}
                for c in "=-.":
                    im = QImage(cw, ch, QImage.Format_ARGB32_Premultiplied)
                    im.fill(0)
                    with QPainter(im) as q:
                        q.setFont(self.font_)
                        q.setPen(QColor(255, 255, 255))
                        q.drawText(0, QFontMetrics(self.font_).ascent(), c)
                    self.trail_img[c] = im
            asc = QFontMetrics(self.font_).ascent()
            p.save()
            for tx, ty, t0, _ in self.trail:
                age = (el - t0) / TRAIL_LIFE  # 0 recién hecha .. 1 desaparece
                p.setOpacity(0.9 * (1 - age))
                c = "=" if age < 0.25 else "-" if age < 0.6 else "."
                p.drawImage(round(tx - px - cw / 2), round(ty - py + ch * 0.3) - asc, self.trail_img[c])
            p.restore()
            bullet = QPainterPath()
            bullet.addText(-cw / 2, ch * 0.3, self.font_, "-")  # centrada en la bala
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
            x, y, a, _ = self.plane
            if sight and self.intro_x is None:
                # mira: delante de la nariz, siempre derecha (no gira con el avión)
                d = 28 * cw
                sight = QPainterPath()
                sight.addText(-1.5 * cw, ch * 0.3, self.font_, "(+)")
                p.save()
                p.setRenderHint(QPainter.Antialiasing)
                p.translate(x - px + math.cos(a) * d, y - py + math.sin(a) * d)
                p.scale(1.3, 1.3)
                p.setOpacity(0.6)  # discreta: que no tape las nubes
                p.fillPath(sight, QColor(170, 170, 170))
                p.restore()
            # cerca del suelo (o en tierra) se ve de lado, con la nariz hacia donde va
            ground = ground_top(self.noise, [x / cw], 70 / self.cfg["cols"], self.map_rows())[0] * ch
            side = self.landed or ground - y < 6 * ch
            if side:
                face = 1 if math.cos(a) >= 0 else -1
                pitch = max(-0.6, min(0.6, math.atan2(math.sin(a), abs(math.cos(a)))))  # + = nariz abajo
                sprite = PLANE_SIDE if face > 0 else [
                    l.ljust(8)[::-1].translate(str.maketrans("\\/<>[]", "/\\><][")) for l in PLANE_SIDE]
                angle = pitch * face
            else:
                sprite, angle = PLANE, a
            path = QPainterPath()
            for i, line in enumerate(sprite):
                # centrado en (x, y)
                path.addText(-max(map(len, sprite)) / 2 * cw, (i - (len(sprite) - 1) / 2 + 0.3) * ch, self.font_, line)
            p.save()
            p.setRenderHint(QPainter.Antialiasing)
            p.translate(x - px, y - py)
            p.scale(1.3, 1.3)  # un poco más grande que las letras de las nubes
            p.rotate(math.degrees(angle))
            # borde fino y relleno rojo vivo
            p.strokePath(path, QPen(QColor(90, 10, 10), 1.2))
            p.fillPath(path, QColor(255, 40, 30))
            p.restore()

        def keyReleaseEvent(self, e):
            if not e.isAutoRepeat():
                self.keys.discard(e.key())

        def keyPressEvent(self, e):
            if self.menu is not None:
                self.menu_key(e.key())
            elif e.key() in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down, Qt.Key_X):
                self.keys.add(e.key())
            elif e.key() == Qt.Key_Escape:
                self.open_menu(True)
            elif e.key() == Qt.Key_Space:
                self.photo()

        def photo(self):
            """Foto de lo que se ve, a tamaño de foto, centrada en la vista."""
            px, py = self.view()
            x0 = np.floor(px + self.width() / 2 - PHOTO[0] / 2)
            y0 = np.floor(py + self.height() / 2 - PHOTO[1] / 2)
            img = self.gpu.render(x0, y0, PHOTO[0], PHOTO[1], self.now(), self.map_rows())
            qimg = QImage(img.data, PHOTO[0], PHOTO[1], img.strides[0], QImage.Format_RGBA8888)
            qimg = qimg.convertToFormat(QImage.Format_RGB888)
            with QPainter(qimg) as p:  # el avión, en el mismo lugar que en la ventana
                self.draw_plane(p, x0, y0, sight=False)  # la mira no sale en la foto
            # junto al .exe si es la versión empaquetada (PyInstaller), si no junto al script
            here = sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__)
            folder = os.path.join(os.path.dirname(here), "fotos")
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, f"nube_{self.cfg['seed']}_{int(time.time())}.png")
            qimg.save(path)
            print(f"foto guardada: {path}")
            self.toast = (f"foto guardada: fotos/{os.path.basename(path)}", time.monotonic() + 2.5)

        def closeEvent(self, e):
            print(f"seed={self.cfg['seed']}")
            super().closeEvent(e)

    win = Sky()
    win.show()
    app.exec()


def main():
    # toda la configuración se cambia dentro del juego, en el menú (Esc)
    cfg = {"seed": random.randrange(1 << 30), "density": 0.55, "speed": 1.0, "cols": 180, "fps": None}
    try:
        run_window(cfg)
    except ImportError as e:
        sys.exit(f"falta {e.name}: .venv/bin/pip install -r requirements.txt")


if __name__ == "__main__":
    main()
