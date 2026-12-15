"""Launcher icons for the desktop app: the willow logo in the default accent on a dark tile."""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "desktop"))
from PySide6.QtGui import QGuiApplication  # noqa: E402
from muziqmd.gui.theme import THEMES, logo_pixmap, logo_svg  # noqa: E402

out = sys.argv[1]
os.makedirs(out, exist_ok=True)
app = QGuiApplication([])
accent, tile = "#ff4fa3", THEMES["dark"]["bg"]
for s in (16, 24, 32, 48, 64, 128, 256, 512):
    logo_pixmap(accent, s, tile=tile, dpr=1.0).save(os.path.join(out, "%d.png" % s))
with open(os.path.join(out, "muziqmd.svg"), "w") as f:
    f.write(logo_svg(accent, tile=tile))
