"""Resizable window sections.

SnapSplitter is a splitter whose borders can be dragged anywhere:
  * drag a section past the "fill" size (85% of the window unless changed in Settings → Look) and,
    when you let go, it fills the whole window;
  * squeeze a section below the smallest size it's useful at and it hides;
  * hidden sections leave a small tab on their edge — click it to bring the section back;
  * double-click a border to go back to the default sizes.
Sizes and hidden sections are remembered (settings → layout)."""
from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QLabel, QSplitter, QSplitterHandle, QToolButton

from . import icons
from .metrics import px

def fill_at(ctx):
    """How far a section has to be dragged before it fills the window (0.6–1.0; 1.0: never)."""
    try:
        v = float(ctx.settings.get("fillAt") or 85)
    except (TypeError, ValueError):
        v = 85
    return max(0.6, min(1.0, v / 100))


class SnapHandle(QSplitterHandle):
    def __init__(self, orientation, parent):
        super().__init__(orientation, parent)
        self.hot = False
        self.setMouseTracking(True)
        self.locked = False
        self.setToolTip("Drag to resize · double-click to reset")

    def set_locked(self, on):
        """A locked border can't be dragged (the player bar keeps its size until it's made to fill)."""
        self.locked = on
        self.setCursor(Qt.CursorShape.ArrowCursor if on else
                       (Qt.CursorShape.SplitHCursor if self.orientation() == Qt.Orientation.Horizontal else Qt.CursorShape.SplitVCursor))
        self.setToolTip("" if on else "Drag to resize · double-click to reset")

    def enterEvent(self, e):
        self.hot = not self.locked
        self.update()

    def leaveEvent(self, e):
        self.hot = False
        self.update()

    def paintEvent(self, e):
        sp = self.splitter()
        pal = sp.ctx.pal
        p = QPainter(self)
        r = self.rect()
        if self.hot:
            col, thick = QColor(pal.faint), px(3)
        else:
            col, thick = QColor(pal.line), 1
        if self.orientation() == Qt.Orientation.Horizontal:
            p.fillRect(QRect(r.center().x() - thick // 2, 0, thick, r.height()), col)
        else:
            p.fillRect(QRect(0, r.center().y() - thick // 2, r.width(), thick), col)

    def mousePressEvent(self, e):
        if self.locked:
            e.ignore()
            return
        self.splitter().drag_from = self.splitter().sizes()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self.locked:
            e.ignore()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self.locked:
            e.ignore()
            return
        super().mouseReleaseEvent(e)
        self.splitter().released()

    def mouseDoubleClickEvent(self, e):
        if not self.locked:
            self.splitter().reset()


class RevealTab(QToolButton):
    """The little tab a hidden section leaves behind. (It lives on the window, not in the splitter:
    a splitter would take any child widget for one of its sections.)"""

    def __init__(self, splitter, index, text, parent):
        super().__init__(parent)
        self.setObjectName("Reveal")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Show " + text)
        self.setAccessibleName("Show " + text)
        self.clicked.connect(lambda: (splitter.show_pane(index), splitter.user_changed.emit()))
        self.hide()


class SnapSplitter(QSplitter):
    changed = Signal()
    user_changed = Signal()     # only for changes you made (dragging, the tabs, double-click)

    def __init__(self, ctx, orientation, key, names, defaults, mins, stretch):
        """names: what each section is called (for tooltips); defaults: default size of each fixed
        section in px at 100% (None = takes the rest); mins: smallest useful size (below it: hidden);
        stretch: which sections grow with the window."""
        super().__init__(orientation)
        self.ctx, self.key, self.names = ctx, key, names
        self.defaults, self.mins = defaults, mins
        self.snap_target = None
        self.before = None          # sizes before a section filled the window / got hidden
        self.last = {}              # last visible size of each section
        self.user = False           # True once you've dragged a border (stops automatic resizing)
        self.drag_from = None
        self.quiet = False          # automatic changes (narrow window) aren't remembered
        self._restored = False
        self.setChildrenCollapsible(True)
        self.setHandleWidth(px(7))
        self.setOpaqueResize(True)
        self.splitterMoved.connect(self._moving)
        self.tabs = []
        self._stretch = stretch
        holder = self._overlays = []
        self.destroyed.connect(lambda *a: [w.deleteLater() for w in holder])
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(500)
        self._save_timer.timeout.connect(self._save)

    def createHandle(self):
        return SnapHandle(self.orientation(), self)

    def add(self, w):
        i = self.count()
        self.addWidget(w)
        m = px(self.mins[i])
        if self.orientation() == Qt.Orientation.Horizontal:
            w.setMinimumWidth(m)
        else:
            w.setMinimumHeight(m)
        self.setStretchFactor(i, 1 if i in self._stretch else 0)
        self.setCollapsible(i, True)
        self.tabs.append(None)

    def _host(self):
        w = self.window()
        return None if w is self else w

    def _tab(self, i):
        host = self._host()
        if host is None:
            return None
        t = self.tabs[i]
        if t is None or t.parentWidget() is not host:
            t = RevealTab(self, i, self.names[i], host)
            self.tabs[i] = t
            self._overlays.append(t)
        return t

    # ---------- sizes ----------
    def _len(self):
        return self.width() if self.orientation() == Qt.Orientation.Horizontal else self.height()

    def total(self):
        return max(1, sum(self.sizes()))

    def default_sizes(self, total=None):
        total = total or self.total()
        fixed = [px(d) if d else 0 for d in self.defaults]
        rest = max(0, total - sum(fixed))
        n_flex = sum(1 for d in self.defaults if not d) or 1
        return [f if d else rest // n_flex for f, d in zip(fixed, self.defaults)]

    def reset(self):
        self.user = False
        self.before = None
        self.setSizes(self.default_sizes())
        self._after()
        self.user_changed.emit()
        self.ctx.toast("Layout reset")

    def is_hidden(self, i):
        return self.sizes()[i] == 0

    def full(self):
        """Index of the section that fills the window, if any."""
        s = self.sizes()
        shown = [i for i, v in enumerate(s) if v > 0]
        return shown[0] if len(shown) == 1 else None

    def set_sizes(self, sizes, quiet=False):
        for i, v in enumerate(self.sizes()):
            if v > 0:
                self.last[i] = v
        self.setSizes(sizes)
        self._after(quiet)

    def show_pane(self, i):
        s = self.sizes()
        if s[i] > 0:
            return
        if self.before and self.before[i] > 0 and self.full() is not None:
            self.set_sizes(self.before)   # leave "fills the window"
            self.before = None
            return
        total = self.total()
        want = self.last.get(i) or (px(self.defaults[i]) if self.defaults[i] else total // 2)
        want = max(want, px(self.mins[i]))
        want = min(want, int(total * 0.6))
        new = list(s)
        new[i] = want
        # take the room from the biggest section
        j = max(range(len(new)), key=lambda k: new[k] if k != i else -1)
        new[j] = max(0, new[j] - want)
        self.set_sizes(new)

    def hide_pane(self, i):
        s = self.sizes()
        if s[i] == 0:
            return
        new = list(s)
        give = new[i]
        new[i] = 0
        others = [k for k in range(len(new)) if k != i and new[k] > 0]
        if not others:
            return
        k = next((k for k in others if k in self._stretch), others[0])
        new[k] += give
        self.set_sizes(new)

    def toggle(self, i):
        self.user = True
        if self.is_hidden(i):
            self.show_pane(i)
        else:
            self.hide_pane(i)

    def fill(self, i):
        """Make section i fill the window (or give the others back if it already does)."""
        if self.full() == i:
            if self.before:
                self.set_sizes(self.before)
                self.before = None
            else:
                self.reset()
            return
        self.before = self.sizes()
        new = [0] * self.count()
        new[i] = self.total()
        self.set_sizes(new)

    # ---------- dragging ----------
    def _moving(self, pos, index):
        self.user = True
        s = self.sizes()
        total = self.total()
        snap = fill_at(self.ctx)
        target = None
        if snap < 1.0:
            target = next((i for i, v in enumerate(s) if v > total * snap and sum(1 for x in s if x > 0) > 1), None)
        if target != self.snap_target:
            self.snap_target = target
            for h in (self.handle(k) for k in range(1, self.count())):
                h.update()
        self._place_tabs()

    def released(self):
        t = self.snap_target
        self.snap_target = None
        s = self.sizes()
        if t is not None:
            self.before = self.drag_from or self.last_sizes_before_drag()
            new = [0] * len(s)
            new[t] = sum(s)
            self.set_sizes(new)
        else:
            self._after()
        for k in range(1, self.count()):
            self.handle(k).update()
        self.user_changed.emit()

    def last_sizes_before_drag(self):
        # sizes worth going back to when you un-fill: the last visible size of each section
        out = []
        for i, v in enumerate(self.sizes()):
            out.append(v if v > 0 else self.last.get(i, px(self.defaults[i]) if self.defaults[i] else 0))
        return out

    def _after(self, quiet=False):
        for i, v in enumerate(self.sizes()):
            if v > 0:
                self.last[i] = v
        self._place_tabs()
        if not quiet:
            self._save_timer.start()
        self.changed.emit()

    # ---------- the tabs hidden sections leave behind ----------
    def _place_tabs(self):
        s = self.sizes()
        horiz = self.orientation() == Qt.Orientation.Horizontal
        W, H = self.width(), self.height()
        long_, short = px(54), px(18)
        pos = 0
        host = self._host()
        visible = self.isVisible() and host is not None
        origin = self.mapTo(host, QPoint(0, 0)) if host is not None else QPoint(0, 0)
        for i in range(len(self.tabs)):
            hidden = s[i] == 0 and visible and not self.widget(i).isHidden()
            tab = self._tab(i) if hidden else self.tabs[i]
            if tab is None:
                pos += s[i] + (self.handleWidth() if i < len(s) - 1 else 0)
                continue
            if hidden:
                first, last = i == 0, i == len(s) - 1
                if horiz:
                    arrow = "chevronRight" if first else "chevronLeft"
                    x = 0 if first else (W - short if last else max(0, pos - short // 2))
                    tab.setGeometry(x, (H - long_) // 2, short, long_)
                else:
                    arrow = "chevronDown" if first else "chevronUp"
                    y = 0 if first else (H - short if last else max(0, pos - short // 2))
                    tab.setGeometry((W - long_) // 2, y, long_, short)
                tab.move(tab.pos() + origin)
                tab.setIcon(icons.icon(arrow, self.ctx.pal.text, 14))
                tab.setIconSize(QSize(px(14), px(14)))
                tab.show()
                tab.raise_()
            else:
                tab.hide()
            pos += s[i] + (self.handleWidth() if i < len(s) - 1 else 0)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if not self._restored and self._len() > 0:
            self._restored = True
            self._restore()
        self._place_tabs()

    def moveEvent(self, e):
        super().moveEvent(e)
        self._place_tabs()

    def showEvent(self, e):
        super().showEvent(e)
        QTimer.singleShot(0, self._place_tabs)

    def hideEvent(self, e):
        super().hideEvent(e)
        for t in self.tabs:
            if t is not None:
                t.hide()

    # ---------- remembering ----------
    def _save(self):
        lay = dict(self.ctx.settings.get("layout") or {})
        from .metrics import SCALE
        lay[self.key] = {"sizes": [round(v / SCALE) for v in self.sizes()],
                         "before": [round(v / SCALE) for v in self.before] if self.before else None}
        self.ctx.settings["layout"] = lay

    def _restore(self):
        saved = (self.ctx.settings.get("layout") or {}).get(self.key) or {}
        total = self._len() - self.handleWidth() * (self.count() - 1)
        sizes = saved.get("sizes")
        if not sizes or len(sizes) != self.count():
            self.setSizes(self.default_sizes(total))
            self._place_tabs()
            return
        self.user = True
        sizes = [px(v) for v in sizes]
        shown = [i for i, v in enumerate(sizes) if v > 0]
        if len(shown) == 1:
            new = [0] * len(sizes)
            new[shown[0]] = total
        else:
            # fixed sections keep their size; the stretchy one takes what's left
            flex = next((i for i in shown if i in self._stretch), shown[-1] if shown else 0)
            new = list(sizes)
            new[flex] = max(0, total - sum(v for i, v in enumerate(sizes) if i != flex))
        if saved.get("before"):
            self.before = [px(v) for v in saved["before"]]
        self.setSizes(new)
        for i, v in enumerate(new):
            if v > 0:
                self.last[i] = v
        self._place_tabs()
