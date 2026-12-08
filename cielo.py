"""El cielo: ruido de las nubes, suelo, letras y el dibujo en la tarjeta gráfica.

El shader (cielo.wgsl) calcula cada píxel; acá se prepara lo que necesita (tabla del
ruido, atlas de letras, constantes) y se le pide un cuadro con GpuSky.render.
"""

import functools
import os
import random
import struct
import sys

import numpy as np

RAMP = " .,-~:;=+*oO#@"  # de cielo despejado a nube densa
CELL = 0.045  # ancho de un carácter en unidades del ruido (más chico = nubes más grandes)
MORPH = 0.06  # qué tan rápido se deforman las nubes (relativo al viento)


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


def shader_source():
    """cielo.wgsl con las constantes de acá antepuestas, para tener un solo lugar donde cambiarlas."""
    # junto al script, o dentro del paquete de PyInstaller (sys._MEIPASS)
    here = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(here, "cielo.wgsl"), encoding="utf-8") as f:
        body = f.read()
    consts = f"""const CELL: f32 = {CELL};
const N: i32 = {len(RAMP) - 1};  // nivel de nube más denso
const NR: i32 = {len(RAMP)};  // primera letra extra (estrellas) en el atlas
const NS: u32 = {len(STARS)}u;
const SLASH: i32 = {len(RAMP) + len(STARS) + len(GROUND)};  // "/" (lluvia y rayo); SLASH + 1 = "\\"
const SKY_TOP = {_vec3(SKY_TOP)};
const SKY_BOT = {_vec3(SKY_BOT)};
const SHADOW = {_vec3(SHADOW)};
const STAR = {_vec3(STAR)};
const GROUND_FG = array<vec3<f32>, 3>({", ".join(_vec3(c) for c in GROUND_FG)});
const GROUND_BG = array<vec3<f32>, 3>({", ".join(_vec3(c) for c in GROUND_BG)});
"""
    return consts + body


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
        module = dev.create_shader_module(code=shader_source())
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
