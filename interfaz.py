"""Lo que se dibuja encima del juego: datos del vuelo, controles, avisos y el menú (Esc)."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor

from avion import LAND_SPEED

SIZES = (120, 150, 180, 220, 260)  # letras a lo ancho de la foto (más = letra más chica)
FPS_CHOICES = (None, 30, 60, 120, 144)  # None = los del monitor


def box(p, lines, x, y, width, anchor_bottom=False, bold=None):
    """Recuadro semitransparente con líneas de texto, con la letra que tenga p.
    x = None lo centra en width; bold = índice de la línea resaltada."""
    fm = p.fontMetrics()
    lh = fm.height()
    w = max(fm.horizontalAdvance(t) for t in lines) + 20
    h = lh * len(lines) + 12
    if x is None:
        x = (width - w) // 2
    if anchor_bottom:
        y -= h
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(10, 20, 40, 150))
    p.drawRoundedRect(x, y, w, h, 8, 8)
    for i, t in enumerate(lines):
        p.setPen(QColor(255, 210, 90) if i == bold else QColor(235, 240, 250))
        p.drawText(x + 10, y + 6 + fm.ascent() + i * lh, t)


def draw_hud(p, W, H, seed, plane, cruise, alt, toast):
    """Datos del vuelo arriba a la izquierda, controles abajo, aviso (toast) al centro."""
    info = [f"seed  {seed}"]
    if plane.active:
        info.append(f"vel   {plane.v / cruise:.1f}x")
        info.append(f"alt   {alt}%")
    box(p, info, 12, 12, W)
    keys = ["← →  girar   ↑ ↓  acelerar / frenar", "X  disparar   Espacio  foto   Esc  menú"]
    if not plane.active:
        keys.insert(0, "pulsa una flecha para despegar")
    elif plane.intro_x is not None:
        keys.insert(0, "despegando...")
    elif plane.landed:
        keys.insert(0, "en tierra: ← → dar la vuelta   ↑ acelerar para despegar")
    elif plane.near_ground:
        keys.insert(0, f"para aterrizar: ↓ frena a {LAND_SPEED}x o menos y baja suave")
    box(p, keys, 12, H - 12, W, anchor_bottom=True)
    if toast:
        box(p, [toast], None, H // 3, W)


def menu_items(cfg):
    """(texto, qué cambia) de cada opción del menú."""
    return [
        ("Continuar", None),
        (f"Densidad de nubes     ◀ {cfg['density']:.2f} ▶", "density"),
        (f"Velocidad del viento  ◀ {cfg['speed']:.2f}x ▶", "speed"),
        (f"Tamaño de letra       ◀ {cfg['cols']} letras ▶", "cols"),
        (f"Cuadros por segundo   ◀ {cfg['fps'] or 'monitor'} ▶", "fps"),
        (f"Nuevo cielo  (seed {cfg['seed']})", "seed"),
        ("Salir del juego", "quit"),
    ]


def draw_menu(p, W, H, cfg, selected):
    p.fillRect(0, 0, W, H, QColor(0, 0, 0, 110))
    items = [f"{'›' if i == selected else ' '} {t}" for i, (t, _) in enumerate(menu_items(cfg))]
    lines = ["CONFIGURACIÓN", ""] + items + ["", "↑ ↓ elegir  ← → cambiar  Enter aceptar  Esc volver"]
    h = p.fontMetrics().height() * len(lines) + 12
    box(p, lines, None, (H - h) // 2, W, bold=selected + 2)
