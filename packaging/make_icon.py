"""Générateur d'icône Windows multi-résolutions (assets/arcanum.ico) depuis le logo SVG."""

from __future__ import annotations

import os
import struct
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

ARCANUM_LOGO_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256">
  <defs>
    <linearGradient id="bg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#6366F1"/>
      <stop offset="100%" stop-color="#3B28CC"/>
    </linearGradient>
    <linearGradient id="shield" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#FFFFFF"/>
      <stop offset="100%" stop-color="#DCE1FF"/>
    </linearGradient>
  </defs>
  <rect x="12" y="12" width="232" height="232" rx="56" fill="url(#bg)"/>
  <path d="M128 42 L198 72 V126 C198 172 168 205 128 220 C88 205 58 172 58 126 V72 Z"
        fill="none" stroke="url(#shield)" stroke-width="14" stroke-linejoin="round"/>
  <path d="M128 80 L166 176 H146 L138 154 H118 L110 176 H90 Z M128 108 L121 136 H135 Z"
        fill="#FFFFFF"/>
</svg>
"""


def _render_png_bytes(svg_text: str, size: int) -> bytes:
    renderer = QSvgRenderer(QByteArray(svg_text.encode("utf-8")))
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    renderer.render(painter)
    painter.end()

    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buf, "PNG")
    return bytes(buf.data())


def generate_ico(output_path: Path, sizes: tuple[int, ...] = (16, 32, 48, 64, 128, 256)) -> Path:
    """Écrit un fichier ``.ico`` Windows valide contenant des images PNG multi-tailles."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    frames = [(size, _render_png_bytes(ARCANUM_LOGO_SVG, size)) for size in sizes]

    # En-tête ICONDIR (6 octets) + N entrées ICONDIRENTRY (16 octets chacune)
    header = struct.pack("<HHH", 0, 1, len(frames))
    offset = 6 + 16 * len(frames)
    entries = bytearray()
    payload = bytearray()

    for size, png_data in frames:
        dim = 0 if size >= 256 else size
        entries.extend(
            struct.pack(
                "<BBBBHHII",
                dim,  # largeur (0 = 256)
                dim,  # hauteur (0 = 256)
                0,  # palette
                0,  # réservé
                1,  # plans couleur
                32,  # bits par pixel
                len(png_data),
                offset,
            )
        )
        payload.extend(png_data)
        offset += len(png_data)

    output_path.write_bytes(header + bytes(entries) + bytes(payload))
    return output_path


def main() -> int:
    """Point d'entrée CLI pour régénérer ``assets/arcanum.ico``."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QGuiApplication

    _app = QGuiApplication.instance() or QGuiApplication([])
    root = Path(__file__).resolve().parent.parent
    out = root / "assets" / "arcanum.ico"
    generate_ico(out)
    print(f"Icône générée : {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
