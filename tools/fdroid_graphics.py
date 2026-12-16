#!/usr/bin/env python3
"""Draw the store graphics F-Droid shows, from the willow logo and the app's own font:
  fastlane/metadata/android/en-US/images/icon.png            512 x 512
  fastlane/metadata/android/en-US/images/featureGraphic.png  1024 x 500 (the banner above the description)
The phone screenshots next to them come from the app itself (see packaging/fdroid/README.md)."""
import math
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "desktop"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from PySide6.QtCore import QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QImage, QLinearGradient, QPainter  # noqa: E402

from make_icons import ACCENT, BG, render  # noqa: E402
from muziqmd.gui.theme import logo_svg  # noqa: E402

OUT = os.path.join(ROOT, "fastlane", "metadata", "android", "en-US", "images")
TEXT, MUTED = "#eee8f6", "#a89eba"


def main():
    app = QGuiApplication([])  # noqa: F841
    fonts = os.path.join(ROOT, "desktop", "muziqmd", "gui", "fonts")
    fam = None
    for f in ("FiraCode-Bold.ttf", "FiraCode-Regular.ttf"):
        i = QFontDatabase.addApplicationFont(os.path.join(fonts, f))
        if i >= 0 and fam is None:
            fam = QFontDatabase.applicationFontFamilies(i)[0]
    os.makedirs(OUT, exist_ok=True)

    # the icon: the launcher's tile, larger
    render(logo_svg(ACCENT, tile=BG), 512).save(os.path.join(OUT, "icon.png"))

    # the banner: the willow on the left, the name and what it is on the right, a quiet level meter
    # along the bottom (the app's visualiser strip)
    W, H = 1024, 500
    img = QImage(W, H, QImage.Format.Format_ARGB32)
    img.fill(QColor(BG))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    glow = QLinearGradient(0, 0, W, H)
    c0 = QColor(ACCENT)
    c0.setAlpha(46)
    c1 = QColor(BG)
    c1.setAlpha(0)
    glow.setColorAt(0, c0)
    glow.setColorAt(0.55, c1)
    p.fillRect(0, 0, W, H, glow)
    logo = render(logo_svg(ACCENT, bg=BG), 300)
    p.drawImage(QRectF(70, 70, 300, 300), logo)
    f = QFont(fam or "monospace")
    f.setPixelSize(92)
    f.setWeight(QFont.Weight.Bold)
    p.setFont(f)
    p.setPen(QColor(TEXT))
    p.drawText(QRectF(410, 120, 600, 110), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "MuZiqMD")
    f.setPixelSize(30)
    f.setWeight(QFont.Weight.Normal)
    p.setFont(f)
    p.setPen(QColor(MUTED))
    p.drawText(QRectF(414, 232, 600, 120), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
               "Your own music, played well.\nNo account, no ads.")
    # the meter
    n, gap = 64, 4
    bw = (W - 2 * 40 - (n - 1) * gap) / n
    for i in range(n):
        x = 40 + i * (bw + gap)
        h = 10 + 46 * (0.5 + 0.5 * math.sin(i * 0.37) * math.cos(i * 0.11 + 1.3)) ** 2
        col = QColor(ACCENT)
        col.setAlpha(110 if i % 7 else 170)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawRoundedRect(QRectF(x, H - 32 - h, bw, h), 2, 2)
    p.end()
    img.save(os.path.join(OUT, "featureGraphic.png"))
    print("written:", os.path.relpath(os.path.join(OUT, "icon.png"), ROOT), os.path.relpath(os.path.join(OUT, "featureGraphic.png"), ROOT))


if __name__ == "__main__":
    main()
