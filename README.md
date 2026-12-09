# Asciifly

Un cielo infinito de nubes hechas con letras ASCII, que recorres manejando un avioncito. Pensado para sacar fotos de las nubes y subirlas a Instagram (4:5, 1080x1350).

<p align="center">
  <img src="docs/estela.png" width="32%" alt="El avión dejando una estela en curva entre las nubes">
  <img src="docs/tormenta.png" width="32%" alt="Una tormenta con nubes oscuras y lluvia">
  <img src="docs/estrellas.png" width="32%" alt="El cielo alto con estrellas">
</p>

## Qué hace

- Nubes generadas con ruido (value noise + fBm) que el viento empuja y que se deforman lentamente.
- Un mapa infinito a lo ancho y de 6 pantallas de alto: cielo oscuro arriba, claro abajo.
- Estrellas desde el 80% de altitud hacia arriba, suelo al 0% y tormentas con lluvia y relámpagos.
- El cielo se dibuja en la tarjeta gráfica con un shader ([wgpu](https://github.com/pygfx/wgpu-py), que en Linux corre sobre Vulkan), a tantos cuadros por segundo como tu monitor.
- Fotos a 1080x1350 con un toque, con el avión incluido.

## Descargar (Windows)

En [Releases](../../releases) está `Asciifly-<versión>-windows.zip`: descomprímelo y abre `Asciifly.exe`, sin instalar nada más. Las fotos se guardan en la carpeta `fotos` junto al `.exe`. Windows puede avisar que es un programa de un editor desconocido (no está firmado): "Más información" → "Ejecutar de todas formas".

Si en cambio dice que el **Control inteligente de aplicaciones** lo bloqueó, ese aviso no deja ejecutarlo. Juégalo con Python:

1. Instala **Python 3.13** desde la Microsoft Store.
2. En GitHub, "Code" → "Download ZIP", y descomprímelo.
3. Abre la carpeta descomprimida, escribe `cmd` en la barra de direcciones del Explorador y presiona Enter.
4. Solo la primera vez: `python -m pip install -r requirements.txt`
5. Para jugar: `python nubes_ascii.py`

## Instalación desde el código

Requiere Python 3.10 o más nuevo y una tarjeta gráfica con Vulkan (en Linux) o Metal / DirectX 12.

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

Las letras usan DejaVu Sans Mono (Linux), Consolas (Windows) o Menlo (macOS), la que encuentre.

## Uso

```sh
.venv/bin/python nubes_ascii.py
```

| Tecla | Acción |
|---|---|
| ← → | girar el avión (la primera flecha lo hace despegar) |
| ↑ ↓ | acelerar / frenar |
| X | disparar (mantenla apretada para ráfaga) |
| Espacio | guardar una foto en `fotos/nube_<seed>_<hora>.png` |
| Esc | menú de configuración (pausa el juego) |

Para aterrizar hay que tocar el suelo a 1.5x de velocidad o menos y bajando suave (20° o menos);
si no, el avión se estrella y vuelve a despegar desde el borde. En tierra, ← → dan la vuelta y ↑
acelera hasta despegar.

Toda la configuración se cambia en el menú, con ↑ ↓ para elegir, ← → para cambiar y Enter para aceptar:

| Opción | Qué cambia | Al empezar |
|---|---|---|
| Densidad de nubes | cantidad de nubes, de 0.10 a 0.90 | 0.55 |
| Velocidad del viento | de 0 a 3x | 1.00x |
| Tamaño de letra | letras a lo ancho de la foto: 120 a 260 (más = letra más chica) | 180 |
| Cuadros por segundo | los del monitor, 30, 60, 120 o 144 | los del monitor |
| Nuevo cielo | otra semilla: otras nubes | al azar |
| Salir del juego | | |

La interfaz muestra la semilla, la velocidad y la altitud del avión. La cámara sigue al avión; al salir se imprime la semilla en la terminal.

## Publicar una versión

Al subir un tag `vX.Y.Z`, GitHub Actions arma `Asciifly.exe` en Windows con PyInstaller y lo publica en Releases (`.github/workflows/release.yml`):

```sh
git tag v0.1.0
git push origin v0.1.0
```

## Contribuir

Los commits siguen [Conventional Commits](https://www.conventionalcommits.org/es/) en español, por ejemplo `feat(avion): agregar estrellas`, sin líneas `Co-Authored-By`.
