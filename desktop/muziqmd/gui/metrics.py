"""Interface size. Every size in the GUI goes through px(), so the whole app — text,
icons, spacing, covers — grows or shrinks together (Settings → Appearance → Interface
size, or Ctrl + / Ctrl − / Ctrl 0)."""
import re

from PySide6.QtCore import QSize

SCALE = 1.0
STEPS = (0.75, 0.85, 0.9, 1.0, 1.1, 1.25, 1.4, 1.5, 1.75, 2.0, 2.25, 2.5)


def set_scale(s):
    global SCALE
    SCALE = max(0.6, min(3.0, float(s or 1.0)))
    return SCALE


def px(n):
    """Scale a size given at 100%."""
    if not n:
        return 0
    v = round(n * SCALE)
    if v == 0:
        return 1 if n > 0 else -1
    return int(v)


def qsize(w, h=None):
    return QSize(px(w), px(w if h is None else h))


def scale_qss(text):
    """Scale every 'Npx' in a style sheet (1px lines stay 1px; rounding is rounded down so a pill
    never asks for more than half its height, which Qt would draw as a square)."""
    import math

    def one(m):
        prop, v = m.group(1), float(m.group(2))
        if abs(v) <= 1:
            return m.group(0)
        if prop is not None and "radius" in prop:
            return "%s%dpx" % (prop, max(1, math.floor(v * SCALE)))
        return "%s%dpx" % (prop or "", px(v))
    # optional "property:" prefix lets rounding be treated differently; \b stops "13px" matching as "3px"
    return re.sub(r"([a-z-]*radius:\s*)?(?<![\d.])(-?\d+(?:\.\d+)?)px", one, text)


def auto_scale(app):
    """Size that follows your system font (qt6ct, KDE, GNOME text scaling): 100% for a 10 pt font
    at 96 dpi, bigger if you've asked your desktop for bigger text."""
    f = app.font()
    pt = f.pointSizeF()
    if pt <= 0:
        size = f.pixelSize() or 13
    else:
        screen = app.primaryScreen()
        dpi = screen.logicalDotsPerInch() if screen else 96.0
        size = pt * dpi / 72.0
    return max(0.85, min(2.5, round(size / 13.33 * 20) / 20))


def step(cur, d):
    """Next interface size up (d=1) or down (d=-1)."""
    if d > 0:
        return next((s for s in STEPS if s > cur + 0.01), STEPS[-1])
    return next((s for s in reversed(STEPS) if s < cur - 0.01), STEPS[0])
