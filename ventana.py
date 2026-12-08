"""La ventana del juego: el tiempo (y la pausa), la cámara, las teclas, la foto y el menú."""

import os
import random
import sys
import time

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont, QImage, QPainter
from PySide6.QtWidgets import QApplication, QWidget

import interfaz
from avion import Explosion, Plane
from cielo import CELL, GpuSky, ValueNoise, ground_top, letter_size

PHOTO = (1080, 1350)  # tamaño de la foto (4:5 de Instagram) y proporción de la ventana
MONO = ["DejaVu Sans Mono", "Consolas", "Menlo"]  # letra de ancho fijo de Linux, Windows y macOS
MAP_SCREENS = 6  # alto del mapa, en pantallas (a lo ancho es infinito)


def mono_font(px, bold=False):
    f = QFont(MONO)
    f.setPixelSize(px)
    f.setBold(bold)
    return f


class Sky(QWidget):
    """Un cielo enorme que recorres manejando el avioncito; el cielo lo dibuja la tarjeta
    gráfica en cada cuadro. cfg: seed, density, speed, cols, fps (se cambian con el menú)."""

    def __init__(self, cfg):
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
        self.hud_font = mono_font(13)
        self.menu_font = mono_font(16)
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
        fsize = letter_size(c["cols"])  # letra y nubes como en la foto de 1080 de ancho
        self.gpu = GpuSky(self.noise, fsize, c["density"], c["cols"])
        self.cw, self.ch = self.gpu.cw, self.gpu.ch
        self.step_t = CELL * 70 / c["cols"]  # tiempo que tarda el viento en correr una letra
        self.pan = [0.0, None]  # corrimiento de la cámara; y se ubica al mostrar (mitad del mapa)
        self.t_base, self.el_base = self.now(), self.el()  # el viento sigue desde donde iba
        self.plane = Plane(self.cw, self.ch, mono_font(fsize, bold=True), self.ground_y)
        self.boom = None  # explosión del último choque

    def set_fps(self):
        # tantos cuadros por segundo como refresca el monitor, salvo que se elija otro
        hz = self.cfg["fps"] or QApplication.primaryScreen().refreshRate() or 60
        self.timer.start(max(1, round(1000 / hz)))

    # --- tiempo y cámara -----------------------------------------------------------------

    def el(self):
        """Segundos de juego (no corren con el menú abierto)."""
        return (self.paused_at or time.monotonic()) - self.start

    def now(self):
        """Tiempo del viento."""
        return self.t_base + (self.el() - self.el_base) * 0.45 * self.cfg["speed"]

    def map_rows(self):
        return MAP_SCREENS * (self.height() // self.ch)

    def ground_y(self, x):
        """y (px) donde empieza el suelo en la x (px) del mapa."""
        return ground_top(self.noise, [x / self.cw], 70 / self.cfg["cols"], self.map_rows())[0] * self.ch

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

    # --- cada cuadro ---------------------------------------------------------------------

    def paintEvent(self, _):
        el = self.el()
        dt, self.last = el - self.last, el
        plane = self.plane
        plane.update(self.keys, el, dt, self.width(), self.height(), self.view())
        if plane.crash:  # vuelve a entrar desde el borde con la próxima flecha
            self.toast = (plane.crash, time.monotonic() + 3.5)
            self.boom = Explosion(plane.x, plane.y, el, plane.font, self.cw, self.ch)
            self.plane = plane = Plane(self.cw, self.ch, plane.font, self.ground_y)
            self.keys = set()
        if plane.flying:  # cámara centrada en el avión (clamp_pan la frena arriba y abajo)
            self.pan[0] = plane.x - self.width() / 2 - self.now() / self.step_t * self.cw
            self.pan[1] = plane.y - self.height() / 2
        px, py = self.view()
        img = self.gpu.render(px, py, self.width(), self.height(), self.now(), self.map_rows())
        qimg = QImage(img.data, img.shape[1], img.shape[0], img.strides[0], QImage.Format_RGBA8888)
        with QPainter(self) as p:
            p.drawImage(0, 0, qimg)
            plane.draw(p, np.floor(px), np.floor(py), el)
            if self.boom and self.boom.alive(el):
                self.boom.draw(p, np.floor(px), np.floor(py), el)
            p.setFont(self.hud_font)
            alt = 0 if plane.landed else int(100 * (1 - plane.y / (self.map_rows() * self.ch)))  # truncado
            msg, until = self.toast
            interfaz.draw_hud(p, self.width(), self.height(), self.cfg["seed"], plane, self.width() / 9, alt,
                              msg if time.monotonic() < until else "")
            if self.menu is not None:
                p.setFont(self.menu_font)
                interfaz.draw_menu(p, self.width(), self.height(), self.cfg, self.menu)

    # --- teclas y menú -------------------------------------------------------------------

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

    def open_menu(self, on):
        if on:
            self.menu, self.paused_at, self.keys = 0, time.monotonic(), set()
        else:
            self.start += time.monotonic() - self.paused_at
            self.menu = self.paused_at = None

    def menu_key(self, key):
        items = interfaz.menu_items(self.cfg)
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
            c["cols"] = interfaz.SIZES[(interfaz.SIZES.index(c["cols"]) + step) % len(interfaz.SIZES)]
            self.setup()
        elif step and what == "fps":
            c["fps"] = interfaz.FPS_CHOICES[(interfaz.FPS_CHOICES.index(c["fps"]) + step) % len(interfaz.FPS_CHOICES)]
            self.set_fps()
        elif key in (Qt.Key_Return, Qt.Key_Enter):
            if what is None:
                self.open_menu(False)
            elif what == "seed":
                c["seed"] = random.randrange(1 << 30)
                self.setup()
            elif what == "quit":
                self.close()

    # --- foto ----------------------------------------------------------------------------

    def photo(self):
        """Foto de lo que se ve, a tamaño de foto, centrada en la vista (sin la mira)."""
        px, py = self.view()
        x0 = np.floor(px + self.width() / 2 - PHOTO[0] / 2)
        y0 = np.floor(py + self.height() / 2 - PHOTO[1] / 2)
        img = self.gpu.render(x0, y0, PHOTO[0], PHOTO[1], self.now(), self.map_rows())
        qimg = QImage(img.data, PHOTO[0], PHOTO[1], img.strides[0], QImage.Format_RGBA8888)
        qimg = qimg.convertToFormat(QImage.Format_RGB888)
        with QPainter(qimg) as p:  # el avión, en el mismo lugar que en la ventana
            self.plane.draw(p, x0, y0, self.el(), sight=False)
            if self.boom:
                self.boom.draw(p, x0, y0, self.el())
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


def run(cfg):
    app = QApplication.instance() or QApplication(sys.argv[:1])
    win = Sky(cfg)
    win.show()
    app.exec()
