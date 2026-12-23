"""Line icons (24x24, drawn as SVG in the current text or accent colour)."""
from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QIcon, QImage, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from .metrics import px

PATHS = {
    'copy': '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V5.5A1.5 1.5 0 0 0 14.5 4h-9A1.5 1.5 0 0 0 4 5.5v9A1.5 1.5 0 0 0 5.5 16H8"/>',
    'warning': '<path d="M12 4 2.8 19.5h18.4z"/><path d="M12 10v4.5"/><circle cx="12" cy="17" r=".6" fill="currentColor"/>',
    'github': '<path d="M9 19c-4.3 1.4-4.3-2.5-6-3m12 5v-3.5c0-1 .1-1.4-.5-2 2.8-.3 5.5-1.4 5.5-6a4.6 4.6 0 0 0-1.3-3.2 4.2 4.2 0 0 0-.1-3.2s-1.1-.3-3.5 1.3a12.3 12.3 0 0 0-6.2 0C6.5 2.8 5.4 3.1 5.4 3.1a4.2 4.2 0 0 0-.1 3.2A4.6 4.6 0 0 0 4 9.5c0 4.6 2.7 5.7 5.5 6-.6.6-.6 1.2-.5 2V21"/>',
    'cast': '<path d="M3 8V6a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-6"/><path d="M3 12a9 9 0 0 1 9 9M3 16a5 5 0 0 1 5 5"/><circle cx="3.6" cy="20.4" r=".9" fill="currentColor"/>',
    'speaker': '<rect x="6" y="3" width="12" height="18" rx="2.5"/><circle cx="12" cy="14" r="3.5"/><circle cx="12" cy="7" r="1" fill="currentColor"/>',
    'link': '<path d="M10 14a4.5 4.5 0 0 0 6.4 0l3-3a4.5 4.5 0 0 0-6.4-6.4l-1 1"/><path d="M14 10a4.5 4.5 0 0 0-6.4 0l-3 3a4.5 4.5 0 0 0 6.4 6.4l1-1"/>',
    'connected': '<rect x="2.5" y="5" width="11" height="8" rx="1.5"/><path d="M5.5 16h5"/><rect x="15.5" y="8" width="6" height="11" rx="1.5"/><path d="M8 13v3"/>',
    'update': '<path d="M20 12a8 8 0 1 1-2.3-5.7"/><path d="M20 4v4.5h-4.5"/><path d="M12 8v5l3 2"/>',
    'external': '<path d="M14 4h6v6M20 4l-9 9"/><path d="M18 14v4.5A1.5 1.5 0 0 1 16.5 20h-11A1.5 1.5 0 0 1 4 18.5v-11A1.5 1.5 0 0 1 5.5 6H10"/>',
    'play': '<path d="M8 5.2v13.6c0 .8.9 1.3 1.6.9l10.6-6.8c.6-.4.6-1.3 0-1.7L9.6 4.3C8.9 3.9 8 4.4 8 5.2z" fill="currentColor" stroke="none"/>',
    'pause': '<rect x="6.5" y="5" width="3.8" height="14" rx="1.2" fill="currentColor" stroke="none"/><rect x="13.7" y="5" width="3.8" height="14" rx="1.2" fill="currentColor" stroke="none"/>',
    'next': '<path d="M6 6.2v11.6c0 .7.8 1.1 1.4.7l8.2-5.8c.5-.4.5-1.1 0-1.5L7.4 5.5C6.8 5.1 6 5.5 6 6.2z" fill="currentColor" stroke="none"/><path d="M18.5 5.5v13"/>',
    'prev': '<path d="M18 6.2v11.6c0 .7-.8 1.1-1.4.7l-8.2-5.8a.9.9 0 0 1 0-1.5l8.2-5.7c.6-.4 1.4 0 1.4.7z" fill="currentColor" stroke="none"/><path d="M5.5 5.5v13"/>',
    'shuffle': '<path d="M3 7h3.5c2 0 3.2 1 4.3 2.7l2.4 4.6c1 1.7 2.3 2.7 4.3 2.7H21"/><path d="M3 17h3.5c1.4 0 2.4-.5 3.2-1.4M14 8.4c.8-.9 1.8-1.4 3.2-1.4H21"/><path d="M18.5 4.5 21 7l-2.5 2.5M18.5 14.5 21 17l-2.5 2.5"/>',
    'repeat': '<path d="M4 11V9.5A3.5 3.5 0 0 1 7.5 6H19"/><path d="m16 3 3 3-3 3"/><path d="M20 13v1.5a3.5 3.5 0 0 1-3.5 3.5H5"/><path d="m8 21-3-3 3-3"/>',
    'repeatOne': '<path d="M4 11V9.5A3.5 3.5 0 0 1 7.5 6H19"/><path d="m16 3 3 3-3 3"/><path d="M20 13v1.5a3.5 3.5 0 0 1-3.5 3.5H5"/><path d="m8 21-3-3 3-3"/><path d="M11.2 10.4 12.6 9.5v5"/>',
    'heart': '<path d="M12 20s-7.5-4.6-7.5-10A4.3 4.3 0 0 1 12 7.4 4.3 4.3 0 0 1 19.5 10c0 5.4-7.5 10-7.5 10z"/>',
    'heartFill': '<path d="M12 20s-7.5-4.6-7.5-10A4.3 4.3 0 0 1 12 7.4 4.3 4.3 0 0 1 19.5 10c0 5.4-7.5 10-7.5 10z" fill="currentColor"/>',
    'star': '<path d="m12 4 2.4 5 5.4.6-4 3.7 1.1 5.3L12 16l-4.9 2.6 1.1-5.3-4-3.7 5.4-.6z"/>',
    'starFill': '<path d="m12 4 2.4 5 5.4.6-4 3.7 1.1 5.3L12 16l-4.9 2.6 1.1-5.3-4-3.7 5.4-.6z" fill="currentColor"/>',
    'starHalf': '<path d="m12 4 2.4 5 5.4.6-4 3.7 1.1 5.3L12 16l-4.9 2.6 1.1-5.3-4-3.7 5.4-.6z"/><path d="M12 4 9.6 9l-5.4.6 4 3.7-1.1 5.3L12 16z" fill="currentColor"/>',
    'fullscreen': '<path d="M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5"/>',
    'exitFullscreen': '<path d="M9 4v5H4M20 9h-5V4M15 20v-5h5M4 15h5v5"/>',
    'maximize': '<rect x="4" y="4" width="16" height="16" rx="2.5"/><path d="M9 4v16"/>',
    'restore': '<path d="m7 10 5 5 5-5"/><path d="M5 19h14"/>',
    'chapters': '<path d="M5 5.5h3v13H5zM10.5 5.5h3v13h-3z"/><path d="m16 6.2 2.9-.8 3.3 12.4-2.9.8z"/>',
    'search': '<circle cx="10.5" cy="10.5" r="6"/><path d="m15 15 5 5"/>',
    'filter': '<path d="M4 6h16M7 12h10M10 18h4"/>',
    'sort': '<path d="M7 4v16M4 17l3 3 3-3M17 20V4M14 7l3-3 3 3"/>',
    'group': '<rect x="4" y="4" width="16" height="5" rx="1.5"/><rect x="4" y="11" width="16" height="4" rx="1.2"/><rect x="4" y="17" width="16" height="3" rx="1"/>',
    'columns': '<rect x="3.5" y="5" width="17" height="14" rx="2"/><path d="M9.5 5v14M14.5 5v14"/>',
    'folder': '<path d="M3.5 7.5A1.5 1.5 0 0 1 5 6h4.2l2 2H19a1.5 1.5 0 0 1 1.5 1.5v8A1.5 1.5 0 0 1 19 19H5a1.5 1.5 0 0 1-1.5-1.5z"/>',
    'note': '<path d="M9 18V6.5l10-2V16"/><circle cx="6.5" cy="18" r="2.5"/><circle cx="16.5" cy="16" r="2.5"/>',
    'disc': '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="2.5"/>',
    'person': '<circle cx="12" cy="8.5" r="3.8"/><path d="M4.5 20c1.2-3.6 4-5.5 7.5-5.5s6.3 1.9 7.5 5.5"/>',
    'tag': '<path d="M4 4h7.5L20 12.5 12.5 20 4 11.5z"/><circle cx="8.5" cy="8.5" r="1.3"/>',
    'calendar': '<rect x="4" y="5.5" width="16" height="14" rx="2"/><path d="M4 10h16M8.5 3.5v4M15.5 3.5v4"/>',
    'list': '<path d="M9 6.5h11M9 12h11M9 17.5h11"/><circle cx="4.8" cy="6.5" r=".9" fill="currentColor"/><circle cx="4.8" cy="12" r=".9" fill="currentColor"/><circle cx="4.8" cy="17.5" r=".9" fill="currentColor"/>',
    'grid': '<rect x="4" y="4" width="7" height="7" rx="1.5"/><rect x="13" y="4" width="7" height="7" rx="1.5"/><rect x="4" y="13" width="7" height="7" rx="1.5"/><rect x="13" y="13" width="7" height="7" rx="1.5"/>',
    'chart': '<path d="M4 20h16"/><rect x="5.5" y="11" width="3" height="6.5" rx="1"/><rect x="10.5" y="6" width="3" height="11.5" rx="1"/><rect x="15.5" y="9" width="3" height="8.5" rx="1"/>',
    'gear': '<circle cx="12" cy="12" r="3"/><path d="M19.4 13.5a7.6 7.6 0 0 0 0-3l2-1.6-2-3.4-2.4.9a7.6 7.6 0 0 0-2.6-1.5L14 2.5h-4l-.4 2.4A7.6 7.6 0 0 0 7 6.4l-2.4-.9-2 3.4 2 1.6a7.6 7.6 0 0 0 0 3l-2 1.6 2 3.4 2.4-.9a7.6 7.6 0 0 0 2.6 1.5l.4 2.4h4l.4-2.4a7.6 7.6 0 0 0 2.6-1.5l2.4.9 2-3.4z"/>',
    'queue': '<path d="M4 6h12M4 11h12M4 16h7"/><path d="M15 14.5v6l5-3z" fill="currentColor"/>',
    'lyrics': '<path d="M5 6.5h14M5 11h9M5 15.5h11M5 20h6"/>',
    'more': '<circle cx="5.5" cy="12" r="1.5" fill="currentColor" stroke="none"/><circle cx="12" cy="12" r="1.5" fill="currentColor" stroke="none"/><circle cx="18.5" cy="12" r="1.5" fill="currentColor" stroke="none"/>',
    'plus': '<path d="M12 5v14M5 12h14"/>',
    'close': '<path d="m6 6 12 12M18 6 6 18"/>',
    'back': '<path d="m14.5 5-7 7 7 7"/>',
    'chevron': '<path d="m9.5 5 7 7-7 7"/>',
    'down': '<path d="m5 9.5 7 7 7-7"/>',
    'sync': '<path d="M19.5 9A8 8 0 0 0 5 7.5M4.5 15A8 8 0 0 0 19 16.5"/><path d="M5 3.5v4h4M19 20.5v-4h-4"/>',
    'volume': '<path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4z"/><path d="M15.5 9a4 4 0 0 1 0 6M18 6.5a7.5 7.5 0 0 1 0 11"/>',
    'mute': '<path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4z"/><path d="m16 9.5 5 5M21 9.5l-5 5"/>',
    'trash': '<path d="M5 7h14M10 7V5h4v2M7 7l1 12.5h8L17 7"/>',
    'edit': '<path d="M5 19h4L19.5 8.5a2.1 2.1 0 0 0-3-3L6 16z"/>',
    'check': '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
    'playlist': '<path d="M4 6h11M4 11h11M4 16h6"/><path d="M18 9v8.5"/><circle cx="16" cy="17.5" r="2"/><path d="M18 9l3-1"/>',
    'smart': '<path d="M12 3.5 13.8 9l5.7 1.5-5.7 1.6L12 17.5l-1.8-5.4L4.5 10.5 10.2 9z"/><path d="M18.5 16.5l.7 1.8 1.8.7-1.8.7-.7 1.8-.7-1.8-1.8-.7 1.8-.7z"/>',
    'clock': '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
    'info': '<circle cx="12" cy="12" r="8.5"/><path d="M12 11v5.5M12 7.8v.2"/>',
    'refresh': '<path d="M19 12a7 7 0 1 1-2.1-5"/><path d="M19.5 4v4.5H15"/>',
    'device': '<rect x="7" y="3" width="10" height="18" rx="2.5"/><path d="M11 17.5h2"/>',
    'coin': '<circle cx="12" cy="12" r="8.5"/><path d="M14.5 9.2c-.5-.9-1.4-1.3-2.5-1.3-1.5 0-2.5.8-2.5 2s1.1 1.6 2.5 1.9c1.5.3 2.6.8 2.6 2.1s-1.1 2.2-2.6 2.2c-1.2 0-2.2-.5-2.7-1.4M12 6v1.9M12 16.1V18"/>',
    'grip': '<circle cx="9" cy="7" r="1" fill="currentColor"/><circle cx="15" cy="7" r="1" fill="currentColor"/><circle cx="9" cy="12" r="1" fill="currentColor"/><circle cx="15" cy="12" r="1" fill="currentColor"/><circle cx="9" cy="17" r="1" fill="currentColor"/><circle cx="15" cy="17" r="1" fill="currentColor"/>',
    'home': '<path d="M4 11 12 4l8 7v8.5H14.5v-5h-5v5H4z"/>',
    'expand': '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
    'moon': '<path d="M19.5 14.5A8 8 0 0 1 9.5 4.5a8 8 0 1 0 10 10z"/>',
    'eq': '<path d="M5 20v-6M5 10V4M12 20v-9M12 7V4M19 20v-4M19 12V4"/><path d="M3 14h4M10 7h4M17 16h4"/>',
    'dj': '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="3"/><path d="M12 3.5v3M18 12h2.5"/>',
    'podcast': '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21M8.5 21h7"/>',
    'download': '<path d="M12 4v11M7 10l5 5 5-5M5 20h14"/>',
    'tune': '<path d="M4 7h10M18 7h2M4 17h4M12 17h8"/><circle cx="16" cy="7" r="2"/><circle cx="10" cy="17" r="2"/>',
    'speed': '<path d="M5 17a8 8 0 1 1 14 0"/><path d="m12 13 4-4"/>',
    'rewind': '<path d="M11 6 5 12l6 6M19 6l-6 6 6 6"/>',
    'forward': '<path d="m13 6 6 6-6 6M5 6l6 6-6 6"/>',
    'chevronRight': '<path d="m9.5 5 7 7-7 7"/>',
    'chevronLeft': '<path d="m14.5 5-7 7 7 7"/>',
    'chevronUp': '<path d="m5 14.5 7-7 7 7"/>',
    'chevronDown': '<path d="m5 9.5 7 7 7-7"/>',
    'arrowLeft': '<path d="M19 12H5M11 6l-6 6 6 6"/>',
    'arrowRight': '<path d="M5 12h14M13 6l6 6-6 6"/>',
    'sidebar': '<rect x="3.5" y="4.5" width="17" height="15" rx="2.5"/><path d="M9.5 4.5v15"/>',
    'panelBottom': '<rect x="3.5" y="4.5" width="17" height="15" rx="2.5"/><path d="M3.5 14.5h17"/>',
    'focus': '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/><rect x="9" y="9" width="6" height="6" rx="1"/>',
    'arrange': '<path d="M8 5v14M5 8l3-3 3 3M16 19V5M13 16l3 3 3-3"/>',
    'zoomIn': '<circle cx="11" cy="11" r="6.5"/><path d="m20 20-4.2-4.2M8 11h6M11 8v6"/>',
    'zoomOut': '<circle cx="11" cy="11" r="6.5"/><path d="m20 20-4.2-4.2M8 11h6"/>',
    'book': '<path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v15H6.5A2.5 2.5 0 0 0 4 20.5z"/><path d="M4 20.5A2.5 2.5 0 0 0 6.5 23H20v-5"/><path d="M8.5 7.5h7"/>',
    'headphones': '<path d="M4 15v-3a8 8 0 0 1 16 0v3"/><rect x="3" y="14" width="5" height="7" rx="2"/><rect x="16" y="14" width="5" height="7" rx="2"/>',
    'browse': '<rect x="4" y="4" width="7" height="7" rx="1.5"/><circle cx="16.5" cy="7.5" r="3.5"/><rect x="4" y="13" width="7" height="7" rx="1.5"/><path d="M13 13h7v7h-7z"/>',
    'plugin': '<path d="M9 4.5a2 2 0 1 1 4 0V6h3.5a1.5 1.5 0 0 1 1.5 1.5V11h-1.5a2 2 0 1 0 0 4H18v3.5a1.5 1.5 0 0 1-1.5 1.5H13v-1.5a2 2 0 1 0-4 0V20H5.5A1.5 1.5 0 0 1 4 18.5V15h1.5a2 2 0 1 0 0-4H4V7.5A1.5 1.5 0 0 1 5.5 6H9z"/>',
    'cloud': '<path d="M7 18a4.5 4.5 0 0 1-.6-8.96A6 6 0 0 1 18 9.5a4.25 4.25 0 0 1-.5 8.5z"/>',
}
# icons plugins add or replace (an icon pack): name -> what was there before (None: nothing)
_REPLACED = {}


def set_icon(name, body):
    """Add an icon, or replace one of MuZiqMD's (a plugin's icon pack). body: the inside of a 24×24 SVG
    drawn with strokes in currentColor, like the icons above, or a whole <svg> (its inside is taken)."""
    import re
    m = re.search(r"<svg[^>]*>(.*)</svg>", body or "", re.S)
    if m:
        body = m.group(1)
    if name not in _REPLACED:
        _REPLACED[name] = PATHS.get(name)
    PATHS[name] = body
    _cache.clear()


def reset_icon(name):
    if name in _REPLACED:
        old = _REPLACED.pop(name)
        if old is None:
            PATHS.pop(name, None)
        else:
            PATHS[name] = old
        _cache.clear()


_cache = {}


def svg(name, color, width=1.8):
    body = PATHS.get(name, "").replace("currentColor", color)
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="%s" stroke-width="%s" '
            'stroke-linecap="round" stroke-linejoin="round">%s</svg>' % (color, width, body))


def _dpr():
    from PySide6.QtGui import QGuiApplication
    scr = QGuiApplication.primaryScreen()
    return max(2.0, scr.devicePixelRatio() if scr else 1.0)


def pixmap(name, color, size=20, dpr=None, width=1.8, raw=False):
    """An icon drawn at size (at 100% interface size; raw=True: size is already in pixels)."""
    if not raw:
        size = px(size)
    dpr = dpr or _dpr()
    key = (name, color, size, dpr, width)
    pm = _cache.get(key)
    if pm is None:
        r = QSvgRenderer(QByteArray(svg(name, color, width).encode()))
        img = QImage(int(size * dpr), int(size * dpr), QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r.render(p, QRectF(0, 0, size * dpr, size * dpr))
        p.end()
        pm = QPixmap.fromImage(img)
        pm.setDevicePixelRatio(dpr)
        _cache[key] = pm
    return pm


def svg_file(name, color, size=12):
    """An icon written to a file, for style sheets (url(...)): returns its path with / separators."""
    import os
    import tempfile
    folder = os.path.join(tempfile.gettempdir(), "muziqmd-ui")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "%s-%s-%d.svg" % (name, color.strip("#"), size))
    if not os.path.exists(path):
        body = svg(name, color, 2.2).replace('viewBox="0 0 24 24"', 'viewBox="0 0 24 24" width="%d" height="%d"' % (size, size))
        with open(path, "w") as f:
            f.write(body)
    return path.replace("\\", "/")


def icon(name, color, size=20, active=None):
    """A QIcon; pair it with setIconSize(qsize(size))."""
    ic = QIcon()
    ic.addPixmap(pixmap(name, color, size), QIcon.Mode.Normal)
    if active:
        ic.addPixmap(pixmap(name, active, size), QIcon.Mode.Active)
        ic.addPixmap(pixmap(name, active, size), QIcon.Mode.Selected)
    return ic


def tick_badge(accent, on_accent, size=18):
    """A filled circle with a tick: a finished podcast episode or audiobook chapter."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPixmap
    from .metrics import px as _px
    dpr = QGuiApplication.primaryScreen().devicePixelRatio() if QGuiApplication.primaryScreen() else 1.0
    s = _px(size)
    pm = QPixmap(int(s * dpr), int(s * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(accent))
    p.drawEllipse(QRectF(0, 0, s, s))
    ic = pixmap("check", on_accent, int(size * 0.72), width=2.6)
    w = ic.width() / ic.devicePixelRatio()
    p.drawPixmap(int((s - w) / 2), int((s - w) / 2), ic)
    p.end()
    return pm
