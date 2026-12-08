# Asciifly

Un cielo infinito de nubes hechas con letras ASCII, que recorres manejando un avioncito. Pensado para sacar fotos de las nubes y subirlas a Instagram (4:5, 1080x1350).

```
            .,-~:;=+*oO#@@#Oo*+=;:~-,.          \
     .,-~:;=+*oO#@@@@@@@@@@@#Oo*+=;:~-,.      =--=>
  .,-~:;=+*oO#@@@@@@@@@@@@@@@@@@#Oo*+=;:~-,.    /
```

## Qué hace

- Nubes generadas con ruido (value noise + fBm) que el viento empuja y que se deforman lentamente.
- Un mapa infinito a lo ancho y de 6 pantallas de alto: cielo oscuro arriba, claro abajo.
- Estrellas desde el 80% de altitud hacia arriba.
- El cielo se dibuja en la tarjeta gráfica con un shader ([wgpu](https://github.com/pygfx/wgpu-py), que en Linux corre sobre Vulkan), a tantos cuadros por segundo como tu monitor.
- Fotos a 1080x1350 con un toque, con el avión incluido.

## Instalación

Requiere Python 3.10 o más nuevo y una tarjeta gráfica con Vulkan (en Linux) o Metal / DirectX 12.

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

Para que las letras se vean igual que en las capturas, conviene tener instalada la fuente DejaVu Sans Mono.

## Uso

```sh
.venv/bin/python nubes_ascii.py
.venv/bin/python nubes_ascii.py --seed 42 --density 0.5 --speed 1.5 --cols 180
```

| Tecla | Acción |
|---|---|
| ← → | girar el avión (la primera flecha lo hace despegar) |
| ↑ ↓ | acelerar / frenar |
| Espacio | guardar una foto en `fotos/nube_<seed>_<hora>.png` |
| Esc / Q | salir |

| Opción | Qué cambia | Por defecto |
|---|---|---|
| `--seed` | el cielo: misma semilla, mismas nubes | al azar |
| `--density` | cantidad de nubes, de 0.1 a 0.9 | 0.55 |
| `--speed` | velocidad del viento | 1.0 |
| `--cols` | letras a lo ancho de la foto (más = letra más chica) | 180 |
| `--fps` | cuadros por segundo | los del monitor |

La interfaz muestra la semilla, la velocidad y la altitud del avión. La cámara sigue al avión; al salir se imprime la semilla en la terminal.

## Contribuir

Los commits siguen [Conventional Commits](https://www.conventionalcommits.org/es/) en español, por ejemplo `feat(avion): agregar estrellas`, sin líneas `Co-Authored-By`.
