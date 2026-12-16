"""Small building blocks shared by the pages."""
from PySide6.QtCore import QEasingCurve, QPoint, QPropertyAnimation, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter
from PySide6.QtWidgets import (QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QLayout, QPushButton, QScrollArea,
                               QSizePolicy, QToolButton, QVBoxLayout, QWidget, QWidgetItem)

from . import icons
from .metrics import px


def label(text="", obj=None, muted=False, faint=False, wrap=False, sel=False, error=False):
    w = QLabel(text)
    if obj:
        w.setObjectName(obj)
    if error:
        w.setProperty("error", True)
    if muted:
        w.setProperty("muted", True)
    if faint:
        w.setProperty("faint", True)
    if wrap:
        w.setWordWrap(True)
    if sel:
        w.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return w


def button(text, kind=None, icon_name=None, ctx=None, on=None, tip=None):
    b = QPushButton(text)
    if kind:
        b.setProperty("kind", kind)
    if icon_name and ctx is not None:
        color = ctx.pal.on_accent if kind == "primary" else ctx.pal.text
        b.setIcon(icons.icon(icon_name, color, 18))
        b.setIconSize(QSize(px(18), px(18)))
    if on:
        b.clicked.connect(on)
    if tip:
        b.setToolTip(tip)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


def chip(text, checked=False, on=None):
    b = QPushButton(text)
    b.setProperty("chip", True)
    b.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)   # never squeezed into "yric"
    b.setCheckable(True)
    b.setChecked(checked)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if on:
        b.clicked.connect(on)
    return b


class IconButton(QToolButton):
    def __init__(self, ctx, name, tip="", size=20, on=None, checkable=False, color=None):
        super().__init__()
        self.ctx, self.name, self.size_, self.color = ctx, name, size, color
        self.setToolTip(tip)
        self.setAccessibleName(tip)
        self.setCheckable(checkable)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setIconSize(QSize(px(size), px(size)))
        self.refresh()
        if on:
            self.clicked.connect(on)

    def set_icon(self, name, color=None):
        self.name = name
        if color is not None:
            self.color = color
        self.refresh()

    def refresh(self):
        p = self.ctx.pal
        col = self.color or (p.accent_ink if self.isChecked() else p.text)
        self.setIcon(icons.icon(self.name, col, self.size_))

    def nextCheckState(self):
        super().nextCheckState()
        self.refresh()

    def setChecked(self, on):
        super().setChecked(on)
        self.refresh()


class ElidedLabel(QLabel):
    def __init__(self, text="", obj=None):
        super().__init__()
        self._full = text
        if obj:
            self.setObjectName(obj)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(px(10))
        self.setText(text)

    def setText(self, text):
        self._full = text or ""
        self.setToolTip(self._full if len(self._full) > 30 else "")
        self._elide()

    def text_full(self):
        return self._full

    def sizeHint(self):
        sh = super().sizeHint()
        return QSize(QFontMetrics(self.font()).horizontalAdvance(self._full) + 2, sh.height())

    def minimumSizeHint(self):
        return QSize(min(self.minimumWidth() or 10, 30), super().minimumSizeHint().height())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._elide()

    def _elide(self):
        fm = QFontMetrics(self.font())
        super().setText(fm.elidedText(self._full, Qt.TextElideMode.ElideRight, max(10, self.width())))


class Line(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("Line")


class Card(QFrame):
    def __init__(self, obj="Card"):
        super().__init__()
        self.setObjectName(obj)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(px(16), px(14), px(16), px(14))
        self.lay.setSpacing(px(8))


def hbox(*items, spacing=8, margins=(0, 0, 0, 0)):
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(*margins)
    lay.setSpacing(spacing)
    for it in items:
        if it is None:
            continue
        if it == "stretch":
            lay.addStretch(1)
        elif isinstance(it, int):
            lay.addSpacing(it)
        else:
            lay.addWidget(it)
    return w


class ScrollPage(QScrollArea):
    """A vertically scrolling page with a content column (self.body / self.lay)."""

    def __init__(self, margins=(28, 22, 28, 28)):
        super().__init__()
        self.setObjectName("Page")
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body = QWidget()
        self.body.setObjectName("Page")
        self.lay = QVBoxLayout(self.body)
        self.lay.setContentsMargins(*margins)
        self.lay.setSpacing(px(12))
        self.setWidget(self.body)

    def clear(self):
        while self.lay.count():
            it = self.lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.deleteLater()
            elif it.layout() is not None:
                _clear_layout(it.layout())


def _clear_layout(lay):
    while lay.count():
        it = lay.takeAt(0)
        if it.widget():
            it.widget().deleteLater()
        elif it.layout():
            _clear_layout(it.layout())


class FlowLayout(QLayout):
    """Wraps widgets onto new lines (chips, station cards)."""

    def __init__(self, parent=None, spacing=8):
        super().__init__(parent)
        self.items = []
        self.sp = px(spacing)
        self.setContentsMargins(px(0), px(0), px(0), px(0))

    def addItem(self, item):
        self.items.append(item)

    def addWidget(self, w, *args):     # accepts (and ignores) a stretch / alignment like a box layout
        super().addWidget(w)

    def addStretch(self, *a):
        pass

    def addSpacing(self, n):
        pass

    def setSpacing(self, n):
        self.sp = n

    def addLayout(self, lay, *a):
        w = QWidget()
        w.setLayout(lay)
        super().addWidget(w)

    def count(self):
        return len(self.items)

    def itemAt(self, i):
        return self.items[i] if 0 <= i < len(self.items) else None

    def takeAt(self, i):
        return self.items.pop(i) if 0 <= i < len(self.items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, w):
        return self._do(QRect(0, 0, w, 0), True)

    def setGeometry(self, r):
        super().setGeometry(r)
        self._do(r, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        s = QSize()
        for it in self.items:
            s = s.expandedTo(it.minimumSize())
        return s

    def _do(self, r, test):
        # lay items out in lines; each line's items are centred vertically on it
        lines, cur, x, width = [], [], r.x(), r.width()
        for it in self.items:
            if it.widget() is not None and it.widget().isHidden():
                continue
            hint = it.sizeHint()
            w = min(hint.width(), width) if width > 0 else hint.width()
            if cur and x + w > r.x() + width:
                lines.append(cur)
                cur, x = [], r.x()
            cur.append((it, w, hint.height()))
            x += w + self.sp
        if cur:
            lines.append(cur)
        y = r.y()
        for ln in lines:
            hgt = max(h for _, _, h in ln)
            x = r.x()
            for it, w, h in ln:
                if not test:
                    it.setGeometry(QRect(QPoint(x, y + (hgt - h) // 2), QSize(w, h)))
                x += w + self.sp
            y += hgt + self.sp
        return max(0, y - self.sp - r.y()) if lines else 0


def sentence(*parts, spacing=8):
    """A line of words and controls that wraps like text when the window is narrow,
    e.g. sentence("Never the same artist within", spinbox, "songs")."""
    w = QWidget()
    flow = FlowLayout(w, spacing)
    for part in parts:
        if part is None:
            continue
        if isinstance(part, str):
            for word in part.split():
                flow.addWidget(label(word))
            continue
        flow.addWidget(part)
    return w


class Toast(QFrame):
    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("Toast")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(px(16), px(10), px(10), px(10))
        self.text = QLabel()
        self.text.setWordWrap(True)
        self.action = QPushButton()
        self.action.setProperty("kind", "link")
        self.action.hide()
        lay.addWidget(self.text, 1)
        lay.addWidget(self.action)
        self.effect = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self.effect)
        self.anim = QPropertyAnimation(self.effect, b"opacity", self)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._fade)
        self.hide()
        self._cb = None
        self.action.clicked.connect(self._act)

    def show_message(self, text, ms=3500, action=None, on_action=None):
        self.text.setText(text)
        self._cb = on_action
        self.action.setVisible(bool(action))
        if action:
            self.action.setText(action)
        self.adjustSize()
        par = self.parentWidget()
        w = min(460, par.width() - 40)
        self.setFixedWidth(w)
        self.adjustSize()
        self.move((par.width() - w) // 2, par.height() - self.height() - 110)
        self.anim.stop()
        self.effect.setOpacity(1.0)
        self.show()
        self.raise_()
        self.timer.start(ms)

    def _act(self):
        if self._cb:
            self._cb()
        self.hide()

    def _fade(self):
        self.anim.setDuration(300)
        self.anim.setStartValue(1.0)
        self.anim.setEndValue(0.0)
        self.anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.anim.finished.connect(self.hide)
        self.anim.start()


def star_polygon(cx, cy, r):
    """A five-pointed star centred on (cx, cy) with outer radius r."""
    import math
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QPolygonF
    pts = []
    for i in range(10):
        a = -math.pi / 2 + i * math.pi / 5
        rr = r if i % 2 == 0 else r * 0.46
        pts.append(QPointF(cx + rr * math.cos(a), cy + rr * math.sin(a)))
    return QPolygonF(pts)


def paint_stars(p, rect, value, pal, size, gap, hover=None):
    """Five stars in rect (left aligned, vertically centred): filled gold up to value (halves too),
    empty outlines after. hover: the value under the mouse, previewed instead."""
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QBrush, QPen
    v = value if hover is None else hover
    gold = QColor(pal.gold)
    empty = QColor(pal.faint)
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    cy = rect.center().y() + 0.5
    r = size / 2
    for i in range(5):
        cx = rect.left() + i * (size + gap) + r
        poly = star_polygon(cx, cy, r)
        fill = max(0.0, min(1.0, v - i))
        if fill > 0:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(gold if hover is None else QColor(pal.gold).lighter(115)))
            if fill < 1:
                p.save()
                p.setClipRect(QRectF(cx - r - 1, cy - r - 1, r + 1, size + 2))
                p.drawPolygon(poly)
                p.restore()
            else:
                p.drawPolygon(poly)
        if fill < 1:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(gold if fill > 0 else empty, max(1.0, size / 14)))
            p.drawPolygon(poly)
    p.restore()


def stars_value_at(x, size, gap, current=0):
    """The rating a click at x (from the stars' left edge) means: left half of a star = half a star.
    Clicking the rating it already has clears it."""
    i = int(x // (size + gap))
    if x < 0 or i > 4:
        return None
    within = x - i * (size + gap)
    v = i + (0.5 if within < size / 2 else 1.0)
    return 0 if abs(v - (current or 0)) < 0.01 else v


class Stars(QWidget):
    """Rate with a click: five stars, the left half of a star gives half a star."""
    changed = Signal(float)

    def __init__(self, ctx, value=0, size=18):
        super().__init__()
        self.ctx, self.value, self.sz = ctx, value, px(size)
        self.gap = px(3)
        self.hover = None
        self.setMouseTracking(True)
        self.setFixedSize(self.sz * 5 + self.gap * 4 + px(4), self.sz + px(6))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Rating — click a star (its left half for half a star)")

    def paintEvent(self, e):
        p = QPainter(self)
        paint_stars(p, self.rect().adjusted(px(1), 0, 0, 0), self.value, self.ctx.pal, self.sz, self.gap, self.hover)

    def _at(self, x):
        v = stars_value_at(x - px(1), self.sz, self.gap, None)
        return v

    def mouseMoveEvent(self, e):
        self.hover = self._at(e.position().x())
        self.update()

    def leaveEvent(self, e):
        self.hover = None
        self.update()

    def mousePressEvent(self, e):
        v = stars_value_at(e.position().x() - px(1), self.sz, self.gap, self.value)
        if v is None:
            return
        self.value = v
        self.hover = None
        self.changed.emit(float(v))
        self.update()


class ReflowBox(QWidget):
    """Side by side when there's room, stacked when narrow (dialogs and settings rows)."""

    def __init__(self, threshold, spacing=12, parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QBoxLayout
        self.threshold = px(threshold)
        self.box = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.box.setSpacing(px(spacing))
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        from PySide6.QtWidgets import QBoxLayout
        want = QBoxLayout.Direction.TopToBottom if self.width() < self.threshold else QBoxLayout.Direction.LeftToRight
        if self.box.direction() != want:
            self.box.setDirection(want)


def fit_dialog(dlg, w, h):
    """Open a dialog at a comfortable size that never runs off the screen; it stays resizable."""
    from PySide6.QtGui import QGuiApplication
    scr = (dlg.parentWidget().screen() if dlg.parentWidget() else None) or QGuiApplication.primaryScreen()
    avail = scr.availableGeometry() if scr else None
    W, H = px(w), px(h)
    if avail is not None:
        W, H = min(W, int(avail.width() * 0.94)), min(H, int(avail.height() * 0.9))
    dlg.resize(W, H)
    dlg.setSizeGripEnabled(True)


def dialog_scroll(outer):
    """A scrolling body for a dialog; returns (scroll area, body layout)."""
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    body = QWidget()
    body.setObjectName("DialogBody")
    lay = QVBoxLayout(body)
    lay.setContentsMargins(px(4), px(4), px(10), px(4))
    lay.setSpacing(px(10))
    scroll.setWidget(body)
    outer.addWidget(scroll, 1)
    return scroll, lay


def wrap_check(box, text):
    """A checkbox whose words wrap in narrow windows (clicking the words ticks it too)."""
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, px(2), 0, px(2))
    h.setSpacing(px(10))
    box.setText("")
    box.setAccessibleName(text)
    box.setCursor(Qt.CursorShape.PointingHandCursor)
    t = label(text, wrap=True)
    t.setCursor(Qt.CursorShape.PointingHandCursor)
    t.mousePressEvent = lambda e: box.click()
    h.addWidget(box, 0, Qt.AlignmentFlag.AlignTop)
    h.addWidget(t, 1)
    return w


def small_combo(min_chars=8):
    """A drop-down that can shrink below its longest entry (narrow windows) instead of forcing the
    whole page wider."""
    from PySide6.QtWidgets import QComboBox
    c = QComboBox()
    c.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    c.setMinimumContentsLength(min_chars)

    def fit(*_):
        # wide enough for what's chosen (so "Default order" isn't cut off), within reason
        n = len(c.currentText() or "")
        c.setMinimumContentsLength(max(min_chars, min(26, n + 1)))
    c.currentIndexChanged.connect(fit)
    c.model().rowsInserted.connect(lambda *a: fit())
    return c


class ThresholdSlider(QWidget):
    """A slider for a loudness threshold (dB) with the live level drawn on the same track: the bar
    shows how loud it is right now, the handle is the line it has to cross. Drag the handle, click
    the track, or use the arrow keys (Shift: 5 dB a step). level_fn() -> (level dB, crossing?) or None."""
    valueChanged = Signal(float)

    def __init__(self, ctx, lo, hi, value, level_fn=None, name="Threshold"):
        super().__init__()
        self.ctx, self.lo, self.hi = ctx, float(lo), float(hi)
        self.value = max(self.lo, min(self.hi, float(value)))
        self.level_fn = level_fn
        self.level, self.peak, self.on = None, None, False
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumWidth(px(200))
        self.setMaximumWidth(px(420))
        self.setFixedHeight(px(30))
        self.setAccessibleName(name)
        self.timer = QTimer(self)
        self.timer.setInterval(70)
        self.timer.timeout.connect(self._poll)

    def showEvent(self, e):
        if self.level_fn:
            self.timer.start()
        super().showEvent(e)

    def hideEvent(self, e):
        self.timer.stop()
        super().hideEvent(e)

    def _poll(self):
        got = self.level_fn() if self.level_fn else None
        if got is None:
            self.level = self.peak = None
            self.on = False
        else:
            self.level, self.on = got
            # a peak line that falls back slowly, so a word is easy to read
            self.peak = self.level if self.peak is None or self.level > self.peak else self.peak - 0.6
        self.update()

    def _x(self, db):
        m = px(10)
        return m + (max(self.lo, min(self.hi, db)) - self.lo) / (self.hi - self.lo) * (self.width() - 2 * m)

    def _db(self, x):
        m = px(10)
        return self.lo + (x - m) / max(1, self.width() - 2 * m) * (self.hi - self.lo)

    def set_value(self, v, emit=True):
        v = round(max(self.lo, min(self.hi, v)))
        if v != self.value:
            self.value = v
            self.update()
            if emit:
                self.valueChanged.emit(float(v))

    def mousePressEvent(self, e):
        self.set_value(self._db(e.position().x()))

    def mouseMoveEvent(self, e):
        if e.buttons() & Qt.MouseButton.LeftButton:
            self.set_value(self._db(e.position().x()))

    def keyPressEvent(self, e):
        step = 5 if e.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
        if e.key() in (Qt.Key.Key_Left, Qt.Key.Key_Down):
            self.set_value(self.value - step)
        elif e.key() in (Qt.Key.Key_Right, Qt.Key.Key_Up):
            self.set_value(self.value + step)
        else:
            super().keyPressEvent(e)

    def wheelEvent(self, e):
        self.set_value(self.value + (1 if e.angleDelta().y() > 0 else -1))

    def paintEvent(self, e):
        pal = self.ctx.pal
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        h = self.height()
        th = px(8)
        y = (h - th) / 2
        m = px(10)
        track = QRect(int(m), int(y), int(self.width() - 2 * m), int(th))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(pal.surface2))
        p.drawRoundedRect(track, th / 2, th / 2)
        if self.level is not None:
            lx = self._x(self.level)
            col = QColor(pal.accent if self.on else pal.muted)
            col.setAlpha(230 if self.on else 150)
            p.setBrush(col)
            p.drawRoundedRect(QRect(int(m), int(y), max(int(th), int(lx - m)), int(th)), th / 2, th / 2)
            if self.peak is not None:
                px_ = int(self._x(self.peak))
                p.setBrush(QColor(pal.text))
                p.drawRect(QRect(px_ - 1, int(y), 2, int(th)))
        # the handle: the line the level has to cross
        hx = self._x(self.value)
        p.setBrush(QColor(pal.accent))
        if self.hasFocus():
            ring = QColor(pal.accent)
            ring.setAlpha(80)
            p.setBrush(ring)
            p.drawEllipse(QPoint(int(hx), int(h / 2)), px(12), px(12))
            p.setBrush(QColor(pal.accent))
        p.drawEllipse(QPoint(int(hx), int(h / 2)), px(8), px(8))
        p.setBrush(QColor(pal.on_accent))
        p.drawRect(QRect(int(hx) - 1, int(h / 2) - px(4), 2, px(8)))
        p.end()
