#!/usr/bin/env python3
"""
Asciifly: un cielo de nubes ASCII que recorres con un avioncito, y le sacas fotos.

  .venv/bin/python nubes_ascii.py

Flechas: manejar el avión · X: disparar · Espacio: foto 1080x1350 · Esc: menú de configuración

  cielo.py / cielo.wgsl  ruido, suelo y el dibujo del cielo en la tarjeta gráfica (wgpu)
  avion.py               cómo vuela, aterriza, dispara y se dibuja el avión
  interfaz.py            datos del vuelo, controles y el menú
  ventana.py             la ventana: tiempo, cámara, teclas y fotos
"""

import random
import sys


def main():
    # toda la configuración se cambia dentro del juego, en el menú (Esc)
    cfg = {"seed": random.randrange(1 << 30), "density": 0.55, "speed": 1.0, "cols": 180, "fps": None}
    try:
        import ventana
    except ImportError as e:
        sys.exit(f"falta {e.name}: .venv/bin/pip install -r requirements.txt")
    ventana.run(cfg)


if __name__ == "__main__":
    main()
