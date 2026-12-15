"""Render the SVG brand assets to PNG and ICO files.

Usage (from the project root)::

    .venv\\Scripts\\python tools\\export_brand_assets.py

Outputs:
    assets/branding/png/logo-<size>.png   for 16, 24, 32, 48, 64, 128, 256 and 512 px
    assets/branding/png/wordmark.png      at 1520 x 400 px
    assets/branding/droidwerk.ico         multi-resolution Windows icon
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if sys.platform == "win32":
    os.environ.setdefault(
        "QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", "C:/Windows"), "Fonts")
    )

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

ROOT = Path(__file__).resolve().parents[1]
BRANDING = ROOT / "assets" / "branding"
LOGO_SIZES = (16, 24, 32, 48, 64, 128, 256, 512)
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)


def render(svg: Path, width: int, height: int) -> QImage:
    """Render ``svg`` into a transparent ARGB image of the given size."""
    renderer = QSvgRenderer(str(svg))
    if not renderer.isValid():
        raise RuntimeError(f"Invalid SVG: {svg}")
    image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter, QRectF(0, 0, width, height))
    painter.end()
    return image


def write_ico(images: list[QImage], target: Path) -> None:
    """Write a multi-resolution .ico file with PNG-compressed entries."""
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice

    blobs: list[bytes] = []
    for image in images:
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, "PNG")
        blobs.append(bytes(data.data()))

    header = (0).to_bytes(2, "little") + (1).to_bytes(2, "little")
    header += len(images).to_bytes(2, "little")
    offset = 6 + 16 * len(images)
    entries = b""
    for image, blob in zip(images, blobs, strict=True):
        w = image.width() if image.width() < 256 else 0
        h = image.height() if image.height() < 256 else 0
        entries += bytes([w, h, 0, 0])
        entries += (1).to_bytes(2, "little") + (32).to_bytes(2, "little")
        entries += len(blob).to_bytes(4, "little") + offset.to_bytes(4, "little")
        offset += len(blob)
    target.write_bytes(header + entries + b"".join(blobs))


def main() -> int:
    """Export every brand asset and print what was written."""
    _app = QGuiApplication(sys.argv)
    png_dir = BRANDING / "png"
    png_dir.mkdir(parents=True, exist_ok=True)

    logo = BRANDING / "logo.svg"
    for size in LOGO_SIZES:
        out = png_dir / f"logo-{size}.png"
        render(logo, size, size).save(str(out))
        print(f"wrote {out.relative_to(ROOT)}")

    wordmark_out = png_dir / "wordmark.png"
    render(BRANDING / "wordmark.svg", 1520, 400).save(str(wordmark_out))
    print(f"wrote {wordmark_out.relative_to(ROOT)}")

    ico_out = BRANDING / "droidwerk.ico"
    write_ico([render(logo, s, s) for s in ICO_SIZES], ico_out)
    print(f"wrote {ico_out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
