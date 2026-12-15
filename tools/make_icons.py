#!/usr/bin/env python3
"""Draw the MuZiqMD launcher icons from the willow logo:
  android/res/ic_launcher.png, ic_launcher_bg.png, ic_launcher_fg.png, ic_launcher_mono.png
  tools/windows/muziqmd.ico
Run tools/willow.py first if the drawing changed."""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "desktop"))
from PySide6.QtCore import QByteArray, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter  # noqa: E402
from PySide6.QtSvg import QSvgRenderer  # noqa: E402
from muziqmd.gui.theme import THEMES, logo_svg  # noqa: E402

ACCENT, BG = "#ff4fa3", THEMES["dark"]["bg"]


def render(svg, size, box=None, fill=None):
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(QColor(fill) if fill else Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(QByteArray(svg.encode())).render(p, QRectF(*(box or (0, 0, size, size))))
    p.end()
    return img


def main():
    app = QGuiApplication([])  # noqa: F841
    res = os.path.join(ROOT, "android", "res")
    # Legacy icon (Android 7 and older): the rounded tile, 192 px.
    render(logo_svg(ACCENT, tile=BG), 192).save(os.path.join(res, "ic_launcher.png"))
    # Adaptive icon: 108 dp canvas (432 px at xxxhdpi); keep the drawing inside the 72 dp middle.
    bg = QImage(432, 432, QImage.Format.Format_ARGB32)
    bg.fill(QColor(BG))
    bg.save(os.path.join(res, "ic_launcher_bg.png"))
    render(logo_svg(ACCENT, bg=BG), 432, box=(72, 66, 288, 288)).save(os.path.join(res, "ic_launcher_fg.png"))
    render(logo_svg("#ffffff", mono="#ffffff"), 432, box=(72, 66, 288, 288)).save(os.path.join(res, "ic_launcher_mono.png"))
    # Windows icon with the usual sizes.
    ico = os.path.join(ROOT, "tools", "windows", "muziqmd.ico")
    write_ico([render(logo_svg(ACCENT, tile=BG), s) for s in (16, 24, 32, 48, 64, 128, 256)], ico)
    print("icons written")


def write_ico(images, path):
    """Pack PNG images into an .ico file (Windows Vista+ reads PNG entries)."""
    import struct
    from PySide6.QtCore import QBuffer, QIODevice
    blobs = []
    for img in images:
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        img.save(buf, "PNG")
        blobs.append((img.width(), bytes(buf.data())))
    out = struct.pack("<HHH", 0, 1, len(blobs))
    offset = 6 + 16 * len(blobs)
    for w, data in blobs:
        out += struct.pack("<BBBBHHII", w % 256, w % 256, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    with open(path, "wb") as fh:
        fh.write(out + b"".join(d for _, d in blobs))


if __name__ == "__main__":
    main()
