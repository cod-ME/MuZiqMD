"""Themes (dark, pitch black, light), accent colours (six presets + your own),
the logo (music notes drifting out of a weeping willow, drawn in the accent)
and the application style sheet."""
import os
import re

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

THEMES = {
    "dark": dict(label="Dark", bg="#17131f", bg2="#1c1726", surface="#241e31", surface2="#2e2740", line="#352d47",
                 text="#eee8f6", muted="#a89eba", faint="#776d8c", scrim="rgba(8,6,12,160)"),
    "black": dict(label="Pitch black", bg="#000000", bg2="#000000", surface="#101012", surface2="#1b1b1f", line="#232328",
                  text="#f3f3f5", muted="#a2a2aa", faint="#6c6c74", scrim="rgba(0,0,0,190)"),
    "light": dict(label="Light", bg="#f8f6fa", bg2="#f0edf4", surface="#ffffff", surface2="#e7e2ee", line="#dcd6e4",
                  text="#1c1624", muted="#5e5569", faint="#8a8296", scrim="rgba(40,30,55,90)"),
}
ACCENTS = {
    "fuchsia": ("Fuchsia", "#ff4fa3"), "cyan": ("Cyan", "#4fd2f0"), "amber": ("Amber", "#ffb547"),
    "lime": ("Lime", "#a6e35d"), "violet": ("Violet", "#a98bff"), "coral": ("Coral", "#ff7a6b"),
}
DANGER = "#ff6f7d"
FONT = "Fira Code"


def accent_color(s):
    if s.get("accent") == "custom" and re.fullmatch(r"#[0-9a-fA-F]{6}", s.get("customAccent") or ""):
        return s["customAccent"].lower()
    return ACCENTS.get(s.get("accent"), ACCENTS["fuchsia"])[1]


def _lum(hexc):
    c = [int(hexc[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    c = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def mix(a, b, t):
    """t of colour a, the rest b (hex in, hex out)."""
    ca, cb = QColor(a), QColor(b)
    return QColor(round(ca.red() * t + cb.red() * (1 - t)), round(ca.green() * t + cb.green() * (1 - t)),
                  round(ca.blue() * t + cb.blue() * (1 - t))).name()


def rgba(hexc, alpha):
    c = QColor(hexc)
    return "rgba(%d,%d,%d,%d)" % (c.red(), c.green(), c.blue(), int(alpha * 255))


# Looks plugins add (plugins/gui.py): THEMES["plugin:<plugin>:<theme>"] = the same keys as above, plus
# light (True for a light look), font (a font family), qss (more style sheet) and plugin (whose it is).
# Style sheets plugins add whatever the theme: EXTRA_QSS (plugin -> [text]).
EXTRA_QSS = {}


def add_theme(key, label, colors, light=False, font=None, qss="", plugin=None):
    base = THEMES["light" if light else "dark"]
    t = {k: v for k, v in base.items() if k not in ("label",)}
    t.update({k: v for k, v in (colors or {}).items() if k in base})
    t.update(label=label, light=bool(light), font=font or "", qss=qss or "", plugin=plugin)
    THEMES[key] = t


def remove_themes(plugin):
    for k in [k for k, t in THEMES.items() if t.get("plugin") == plugin]:
        del THEMES[k]


class Palette:
    def __init__(self, settings):
        self.name = settings.get("theme") if settings.get("theme") in THEMES else "dark"
        t = THEMES[self.name]
        for k, v in t.items():
            setattr(self, k, v)
        self.accent = accent_color(settings)
        self.light = bool(t.get("light", self.name == "light"))
        self.font = t.get("font") or FONT
        self.qss = t.get("qss") or ""
        # Accent-coloured text must stay readable on a light background.
        self.accent_ink = mix(self.accent, "#000000", 0.72) if self.light else self.accent
        self.on_accent = "#160e14" if _lum(self.accent) > 0.32 else "#ffffff"
        self.danger = DANGER
        self.hover = rgba(self.text, 0.06)
        self.select = rgba(self.accent, 0.20 if not self.light else 0.16)
        self.gold = "#d99a00" if self.light else "#f5b400"     # rating stars
        self.ok = "#1f9d5c" if self.light else "#3ecf8e"       # connected


# ---------------- logo ----------------
# A weeping willow (wood-brown trunk, leaves in the accent colour) with notes drifting out of it.
# The drawing lives in willow.svg.tmpl (made by tools/willow.py); colours are filled in here.
_WILLOW = None


def _willow():
    global _WILLOW
    if _WILLOW is None:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "willow.svg.tmpl")) as fh:
            _WILLOW = fh.read()
    return _WILLOW


def logo_svg(color="#ff4fa3", tile=None, bg=None, mono=None):
    """The logo as SVG text. tile: draw a rounded background square of that colour.
    bg: colour behind the logo (outlines the notes so they stand off the leaves).
    mono: draw everything in one colour (Android's themed launcher icon)."""
    svg = _willow()
    behind = tile or bg
    if mono:
        svg = svg.replace("#7b5436", mono).replace("#55371f", mono).replace("#9a6c47", mono)
        dark = light = color = mono
        behind = None
    else:
        dark, light = mix(color, "#000000", 0.62), mix(color, "#ffffff", 0.55)
    svg = svg.replace('stroke="{BG}"', 'stroke="%s"' % behind if behind else 'stroke="none"')
    svg = svg.replace("{TILE}", '<rect width="512" height="512" rx="112" fill="%s"/>' % tile if tile else "")
    return svg.replace("{AD}", dark).replace("{AL}", light).replace("{A}", color)


_PIX = {}


def logo_pixmap(color, size, tile=None, dpr=2.0, bg=None):
    key = (color, int(size), tile, dpr, bg)
    pm = _PIX.get(key)
    if pm is not None:
        return pm
    r = QSvgRenderer(QByteArray(logo_svg(color, tile, bg).encode()))
    img = QImage(int(size * dpr), int(size * dpr), QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    r.render(p, QRectF(0, 0, size * dpr, size * dpr))
    p.end()
    pm = QPixmap.fromImage(img)
    pm.setDevicePixelRatio(dpr)
    if len(_PIX) > 64:
        _PIX.clear()
    _PIX[key] = pm
    return pm


def app_icon(pal):
    ic = QIcon()
    tile = THEMES[pal.name]["bg"]
    for s in (16, 24, 32, 48, 64, 128, 256):
        ic.addPixmap(logo_pixmap(pal.accent, s, tile=tile, dpr=1.0))
    return ic


# ---------------- palette ----------------


def qpalette(p):
    """A full Qt palette for the theme, so nothing falls back to the desktop's own colours
    (a light system theme used to leave white text on white in dialogs)."""
    from PySide6.QtGui import QPalette
    pal = QPalette()
    R, G = QPalette.ColorRole, QPalette.ColorGroup
    roles = {
        R.Window: p.bg2, R.WindowText: p.text, R.Base: p.surface, R.AlternateBase: p.bg2,
        R.Text: p.text, R.Button: p.surface2, R.ButtonText: p.text, R.BrightText: "#ffffff",
        R.Highlight: p.accent, R.HighlightedText: p.on_accent, R.ToolTipBase: p.surface2, R.ToolTipText: p.text,
        R.PlaceholderText: p.faint, R.Link: p.accent_ink, R.LinkVisited: p.accent_ink,
        R.Light: mix(p.surface2, "#ffffff", 0.8), R.Midlight: p.surface2, R.Mid: p.line, R.Dark: p.line,
        R.Shadow: "#000000",
    }
    for role, col in roles.items():
        pal.setColor(G.All, role, QColor(col))
    for role in (R.WindowText, R.Text, R.ButtonText):
        pal.setColor(G.Disabled, role, QColor(p.faint))
    pal.setColor(G.Disabled, R.Highlight, QColor(p.line))
    return pal


# ---------------- style sheet ----------------
def stylesheet(p):
    from .metrics import scale_qss
    extra = [p.qss] + [q for lst in EXTRA_QSS.values() for q in lst]
    return scale_qss(_qss(p) + "\n".join(fill_qss(q, p) for q in extra if q))


def fill_qss(text, p):
    """A plugin's style sheet with {{bg}}, {{accent}}, {{text}}… filled in from the look in use."""
    return re.sub(r"\{\{\s*([a-z_0-9]+)\s*\}\}", lambda m: str(getattr(p, m.group(1), m.group(0))), text)


def _branch(name, color):
    from .icons import svg_file
    from .metrics import px
    return svg_file(name, color, max(10, px(12)))


def _qss(p):
    hover_accent = mix(p.accent, "#ffffff", 0.88)
    return f"""
* {{ outline: none; }}
QWidget {{ color: {p.text}; font-family: "{p.font}"; font-size: 13px; }}
QMainWindow, #Root, #Page, QStackedWidget#Pages, #Content {{ background: {p.bg}; }}
QWidget#Page, QScrollArea#Page > QWidget > QWidget {{ background: {p.bg}; }}
QScrollArea {{ background: transparent; border: none; }}
QToolTip {{ background: {p.surface2}; color: {p.text}; border: 1px solid {p.line}; padding: 5px 8px; border-radius: 6px; }}
QLabel {{ background: transparent; }}

#Sidebar {{ background: {p.bg2}; }}
#Brand {{ font-size: 19px; font-weight: 700; color: {p.text}; }}
#SideHeading {{ color: {p.faint}; font-size: 12px; font-weight: 600; }}
QPushButton#SideHead {{ text-align: left; border: none; background: transparent; color: {p.faint}; font-size: 12px;
    font-weight: 600; padding: 6px 4px; }}
QPushButton#SideHead:hover {{ color: {p.text}; }}
QPushButton#NavItem {{ text-align: left; padding: 7px 10px; border-radius: 10px; border: none; background: transparent;
    color: {p.muted}; font-weight: 500; font-size: 13px; }}
QPushButton#NavItem:hover {{ background: {p.hover}; color: {p.text}; }}
QPushButton#NavItem:checked {{ background: {p.select}; color: {p.accent_ink}; font-weight: 600; }}
QPushButton#NavItem[rail="true"] {{ padding: 8px; text-align: center; }}
#Grip {{ background: transparent; }}
#Grip:hover, #Grip[active="true"] {{ background: {p.select}; }}

#Header {{ background: {p.bg}; border-bottom: 1px solid {p.line}; }}
#Crumb {{ color: {p.muted}; font-size: 12px; }}
QToolButton#Reveal {{ background: {p.surface2}; border: 1px solid {p.line}; border-radius: 10px; padding: 3px; }}
QToolButton#Reveal:hover {{ background: {p.accent}; border-color: {p.accent}; }}

#PlayerBar, #Dock, #VizStrip {{ background: {p.bg2}; }}
#LyricsPanel {{ background: {p.bg2}; }}
#SideTitle {{ font-size: 14px; font-weight: 700; }}
#BarTitle {{ font-weight: 700; font-size: 13px; }}
#BarTitle[big="true"] {{ font-size: 24px; }}
#BarLink {{ color: {p.muted}; }}
#BarLink:hover {{ color: {p.accent_ink}; text-decoration: underline; }}
#BarLink[big="true"] {{ font-size: 15px; }}
#BarSub, QLabel[muted="true"] {{ color: {p.muted}; }}
#BarWhere {{ color: {p.accent_ink}; font-size: 11.5px; font-weight: 600; }}
QToolButton#LinkPill {{ color: {p.ok}; font-weight: 600; padding: 2px 8px 2px 4px; border-radius: 12px; }}
QToolButton#LinkPill:hover {{ background: {p.hover}; }}
QLabel[faint="true"] {{ color: {p.faint}; }}
QLabel[error="true"] {{ color: {p.danger}; }}
QLabel#Time {{ color: {p.muted}; font-size: 11px; }}
QLabel#PageTitle {{ font-size: 26px; font-weight: 700; }}
QLabel#HeroTitle {{ font-size: 28px; font-weight: 700; }}
QLabel#SectionTitle {{ font-size: 17px; font-weight: 700; padding-top: 6px; }}
QLabel#SubTitle {{ font-weight: 700; font-size: 14px; }}
QLabel#Big {{ font-size: 24px; font-weight: 700; color: {p.accent_ink}; }}
QLabel#Eyebrow {{ color: {p.muted}; font-size: 12px; font-weight: 600; }}
QLabel#FieldLabel {{ color: {p.muted}; font-size: 12px; font-weight: 600; }}

QToolButton {{ background: transparent; border: none; border-radius: 13px; padding: 5px; color: {p.text}; }}
QToolButton:hover {{ background: {p.hover}; }}
QToolButton:checked {{ background: {p.select}; }}
QToolButton:disabled {{ background: transparent; }}
QToolButton[round="true"] {{ background: {p.accent}; border-radius: 20px; }}
QToolButton[round="true"]:hover {{ background: {hover_accent}; }}
QToolButton::menu-indicator {{ image: none; width: 0; }}

QPushButton {{ background: {p.surface2}; color: {p.text}; border: 1px solid {p.line}; border-radius: 13px;
    padding: 6px 14px; font-weight: 600; }}
QPushButton:hover {{ border-color: {p.faint}; }}
QPushButton:disabled {{ color: {p.faint}; }}
QPushButton[kind="primary"] {{ background: {p.accent}; color: {p.on_accent}; border: none; }}
QPushButton[kind="primary"]:hover {{ background: {hover_accent}; }}
QPushButton[kind="ghost"] {{ background: transparent; border: 1px solid {p.line}; }}
QPushButton[kind="ghost"]:hover {{ background: {p.hover}; }}
QPushButton[kind="danger"] {{ background: transparent; color: {p.danger}; border: 1px solid {p.danger}; }}
QPushButton[kind="link"] {{ background: transparent; border: none; color: {p.accent_ink}; padding: 2px 4px; }}
QPushButton[chip="true"] {{ background: {p.surface}; border: 1px solid {p.line}; border-radius: 12px; padding: 4px 12px;
    font-weight: 600; color: {p.muted}; }}
QPushButton[chip="true"]:hover {{ color: {p.text}; }}
QPushButton[chip="true"]:checked {{ background: {p.accent}; color: {p.on_accent}; border-color: {p.accent}; }}
QPushButton[ghostchip="true"] {{ border-style: dashed; }}
QPushButton[ghostchip="true"]:hover {{ border-color: {p.accent}; border-style: solid; }}

QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{ background: {p.surface}; color: {p.text};
    border: 1px solid {p.line}; border-radius: 9px; padding: 6px 9px; selection-background-color: {p.accent};
    selection-color: {p.on_accent}; }}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus, QComboBox:focus {{ border-color: {p.accent}; }}
QLineEdit:disabled, QSpinBox:disabled, QComboBox:disabled {{ color: {p.faint}; }}
QLineEdit#Search {{ border-radius: 15px; padding: 7px 12px 7px 6px; }}
QListWidget#SideList {{ font-size: 13px; }}
QListWidget#SideList::item {{ padding: 5px 8px; border-radius: 9px; color: {p.muted}; }}
QListWidget#SideList::item:hover {{ background: {p.hover}; color: {p.text}; }}
QListWidget#SideList::item:selected {{ background: {p.select}; color: {p.accent_ink}; }}
QTreeWidget {{ font-size: 12px; }}
QTreeWidget::item {{ padding: 3px 0; }}
#Transparent, #Transparent > QWidget {{ background: transparent; }}
QComboBox::drop-down {{ border: none; width: 20px; }}
QComboBox QAbstractItemView {{ background: {p.surface}; color: {p.text}; border: 1px solid {p.line};
    selection-background-color: {p.select}; selection-color: {p.text}; padding: 4px; }}
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{ width: 0; border: none; }}

QCheckBox {{ spacing: 9px; background: transparent; }}
QCheckBox::indicator {{ width: 32px; height: 18px; border-radius: 9px; background: {p.surface2}; border: 1px solid {p.line}; }}
QCheckBox::indicator:checked {{ background: {p.accent}; border-color: {p.accent}; }}
QListWidget QCheckBox::indicator, QListView::indicator {{ width: 16px; height: 16px; border-radius: 4px;
    background: {p.surface2}; border: 1px solid {p.line}; }}
QListView::indicator:checked {{ background: {p.accent}; border-color: {p.accent}; }}
QRadioButton {{ background: transparent; spacing: 8px; }}
QRadioButton::indicator {{ width: 14px; height: 14px; border-radius: 8px; border: 2px solid {p.faint}; }}
QRadioButton::indicator:checked {{ border-color: {p.accent}; background: {p.accent}; }}

QSlider {{ background: transparent; }}
QSlider::groove:horizontal {{ height: 4px; background: {p.line}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {p.accent}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {p.text}; width: 12px; height: 12px; margin: -4px 0; border-radius: 6px; }}
QSlider::handle:horizontal:hover {{ background: {p.accent}; }}
QSlider::groove:vertical {{ width: 4px; background: {p.line}; border-radius: 2px; }}
QSlider::add-page:vertical {{ background: {p.accent}; border-radius: 2px; }}
QSlider::handle:vertical {{ background: {p.text}; width: 14px; height: 14px; margin: 0 -5px; border-radius: 7px; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {p.line}; border-radius: 3px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {p.faint}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {p.line}; border-radius: 3px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QTableView, QTreeView, QListView, QListWidget, QTreeWidget {{ background: transparent; color: {p.text}; border: none;
    selection-background-color: {p.select}; selection-color: {p.text}; alternate-background-color: {p.hover}; }}
QTableView::item, QTreeView::item {{ padding: 0 6px; border: none; }}
QTableView::item:hover, QTreeView::item:hover, QListView::item:hover {{ background: {p.hover}; }}
QTableView::item:selected, QTreeView::item:selected, QListView::item:selected {{ background: {p.select}; color: {p.text}; }}
QHeaderView {{ background: transparent; }}
QHeaderView::section {{ background: {p.bg}; color: {p.muted}; border: none; border-bottom: 2px solid {mix(p.line, p.faint, 0.5)};
    border-right: 1px solid {p.line}; padding: 6px 8px; font-weight: 600; font-size: 11px; }}
QHeaderView::section:last {{ border-right: none; }}
QHeaderView::section:hover {{ color: {p.text}; background: {p.hover}; }}
QTreeView::branch {{ background: transparent; }}
QTreeView::branch:has-children:closed {{ image: url("{_branch("chevronRight", p.muted)}"); }}
QTreeView::branch:has-children:open {{ image: url("{_branch("chevronDown", p.muted)}"); }}

QMenu {{ background: {p.surface}; color: {p.text}; border: 1px solid {p.line}; border-radius: 12px; padding: 6px; }}
QMenu::item {{ padding: 6px 24px 6px 12px; border-radius: 8px; }}
QMenu::item:selected {{ background: {p.select}; }}
QMenu::item:disabled {{ color: {p.faint}; }}
QMenu::separator {{ height: 1px; background: {p.line}; margin: 5px 8px; }}
QMenu::section {{ color: {p.faint}; padding: 6px 12px 2px; font-weight: 600; }}
QMenu::indicator {{ width: 14px; }}

QDialog, QMessageBox, QInputDialog {{ background: {p.bg2}; color: {p.text}; }}
QDialog QScrollArea, QDialog QScrollArea > QWidget > QWidget#DialogBody {{ background: {p.bg2}; }}
QWidget#DialogBody {{ background: {p.bg2}; }}
QDialog QLabel, QMessageBox QLabel {{ color: {p.text}; }}
QDialogButtonBox {{ background: transparent; }}
QFrame#Card {{ background: {p.surface}; border: 1px solid {p.line}; border-radius: 14px; }}
QFrame#Card QLabel, QFrame#Card QCheckBox {{ background: transparent; }}
QFrame#Tile {{ background: {p.surface}; border-radius: 14px; }}
QFrame#Line {{ background: {p.line}; max-height: 1px; min-height: 1px; border: none; }}
QFrame#Toast {{ background: {p.surface2}; border: 1px solid {p.line}; border-radius: 12px; }}
QPushButton#Station {{ background: {p.surface}; border: 1px solid {p.line}; border-radius: 16px; padding: 12px; text-align: left; }}
QPushButton#Station:hover {{ border-color: {p.accent}; }}
QTabWidget::pane {{ border: none; }}
QTabBar {{ background: transparent; }}
QTabBar::tab {{ background: transparent; color: {p.muted}; padding: 7px 12px; border: none; font-weight: 600; }}
QTabBar::tab:selected {{ color: {p.accent_ink}; border-bottom: 2px solid {p.accent}; }}
QProgressBar {{ background: {p.line}; border: none; border-radius: 3px; max-height: 6px; text-align: center; color: transparent; }}
QProgressBar::chunk {{ background: {p.accent}; border-radius: 3px; }}
QSplitter {{ background: {p.bg}; }}
QSplitter::handle {{ background: transparent; }}
"""
