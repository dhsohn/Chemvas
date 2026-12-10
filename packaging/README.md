# Packaging Assets

[한국어](README.ko.md)

Platform icons and desktop bundling configurations generated from [`app/chemvas/assets/icon/chemvas.svg`](../app/chemvas/assets/icon/chemvas.svg).

| File | Target |
| --- | --- |
| `icons/chemvas.icns` | macOS `.app` bundle icon |
| `icons/chemvas.ico` | Windows executable / installer icon |
| `icons/chemvas-1024.png` | High-resolution master raster |

## Regenerating Icons

```bash
QT_QPA_PLATFORM=offscreen python scripts/generate_icons.py
```

## Desktop Bundle (PyInstaller)

Build a standalone desktop executable using [`chemvas.spec`](chemvas.spec):

```bash
python -m pip install -e . pyinstaller
pyinstaller packaging/chemvas.spec
```

Output is placed in `dist/Chemvas.app` (macOS) or `dist/chemvas/` (Windows/Linux).

To update an existing Apple Silicon installation from published PyPI releases and bundle its Python runtime, see [macOS installation and updates](macos/README.md).

## Windows Installer

See the [Windows build guide](windows/README.md) for building the standalone Inno Setup installer.

## Linux user package

See [Linux installation and build instructions](linux/README.md). The tar.gz
includes a per-user installer and uninstaller, launcher, desktop entry, icon and
CDXML MIME registration. Existing defaults and user documents are preserved.

All desktop bundles include upstream distribution metadata and license texts
from PyQt6, its Qt/sip dependencies and Pillow. Release licensing review remains
required; notices are under `_internal/*.dist-info` on Linux/Windows and the
corresponding `Contents/Resources` tree in the macOS app.
