"""The player dock along the bottom of the window: a thin visualiser strip on top of the player bar,
with a line between them.

  * Normally the dock keeps its size — the border above it can't be dragged.
  * Maximise it (the button on the bar) and it fills the window with the visualiser big above the
    controls. Then the line between visualiser and controls can be dragged (up to either one taking
    the whole window), and the top edge can be dragged down to bring the library back; drag it
    below the dock's normal height and everything snaps back to normal.
  * The visualiser can also go full screen on its own (double-click it, or the button on it)."""
from PySide6.QtCore import QEvent, QSize, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QHBoxLayout, QToolButton, QVBoxLayout, QWidget

from . import icons
from .bar import PlayerBar
from .layout import SnapSplitter
from .metrics import px
from .visualizer import Visualizer
from .widgets import ElidedLabel, IconButton

BAR_H = 84      # the player bar's normal height (at 100%)
STRIP_H = 30    # the visualiser strip above it


def viz_on(ctx):
    return ctx.settings.get("visualizer", True) is not False


class VizStrip(QWidget):
    """The visualiser along the top of the player bar, with a full-screen button that shows on hover."""

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.setObjectName("VizStrip")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(px(10), px(3), px(6), px(1))
        lay.setSpacing(px(4))
        self.viz = Visualizer(ctx, None)
        self.viz.on_double_click = self.fullscreen
        lay.addWidget(self.viz, 1)
        # maximise: the visualiser over the whole window except the player bar (Ctrl+Shift+M)
        self.max_btn = IconButton(ctx, "maximize", "Maximise the visualiser — keeps the player bar (Ctrl+Shift+M)", 15,
                                  lambda: ctx.win.toggle_viz_max())
        self.max_btn.setObjectName("StripButton")
        self.full_btn = IconButton(ctx, "fullscreen", "Visualiser full screen (double-click it too)", 15, self.fullscreen)
        self.full_btn.setObjectName("StripButton")
        for b in (self.max_btn, self.full_btn):
            b.hide()
            lay.addWidget(b, 0, Qt.AlignmentFlag.AlignTop)
        self.setMinimumHeight(0)

    def enterEvent(self, e):
        self.max_btn.show()
        self.full_btn.show()

    def leaveEvent(self, e):
        self.max_btn.hide()
        self.full_btn.hide()

    def fullscreen(self):
        self.ctx.win.show_viz_fullscreen()


class VizMaximised(QWidget):
    """The visualiser over the whole window except the player bar, which stays where it is. The button
    again, Esc or a double-click puts the page back."""

    def __init__(self, ctx, host, cover):
        # (a child of the window's central widget, laid over `cover`: putting it inside the splitter
        #  would make it one more pane)
        super().__init__(host)
        self.ctx, self.host, self.cover = ctx, host, cover
        self.setObjectName("Page")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(28), px(18), px(28), px(18))
        lay.setSpacing(px(10))
        row = QHBoxLayout()
        col = QVBoxLayout()
        col.setSpacing(px(2))
        self.title = ElidedLabel("", "SectionTitle")
        self.sub = ElidedLabel("", "BarLink")
        col.addWidget(self.title)
        col.addWidget(self.sub)
        row.addLayout(col, 1)
        row.addWidget(IconButton(ctx, "fullscreen", "Full screen (Ctrl+Shift+V)", 20,
                                 lambda: (self.close_(), ctx.win.show_viz_fullscreen())))
        row.addWidget(IconButton(ctx, "restore", "Back to the page (Esc)", 20, self.close_))
        lay.addLayout(row)
        self.viz = Visualizer(ctx, None)
        self.viz.on_double_click = self.close_
        lay.addWidget(self.viz, 1)
        self.esc = QShortcut(QKeySequence(Qt.Key.Key_Escape), self, activated=self.close_)
        self.esc.setContext(Qt.ShortcutContext.WindowShortcut)
        ctx.player.track_changed.connect(self._track)
        self._track()
        host.installEventFilter(self)
        cover.installEventFilter(self)
        self._place()
        self.raise_()
        self.show()
        self.setFocus()

    def _track(self):
        s = self.ctx.player.current
        self.title.setText(s.title if s else "Nothing playing")
        self.sub.setText(("%s — %s" % (s.artist, s.album)) if s else "")

    def _place(self):
        from PySide6.QtCore import QPoint, QRect
        self.setGeometry(QRect(self.cover.mapTo(self.host, QPoint(0, 0)), self.cover.size()))

    def eventFilter(self, o, e):
        if e.type() in (QEvent.Type.Resize, QEvent.Type.Move):
            self._place()
        return False

    def close_(self):
        try:
            self.ctx.player.track_changed.disconnect(self._track)
        except (RuntimeError, TypeError):
            pass
        self.host.removeEventFilter(self)
        self.cover.removeEventFilter(self)
        if self.ctx.win is not None and self.ctx.win.viz_max is self:
            self.ctx.win.viz_max = None
        self.hide()
        self.deleteLater()


class VizFullscreen(QWidget):
    """The visualiser on the whole screen. Esc, double-click, the mouse's back button or Backspace closes it."""

    def __init__(self, ctx):
        super().__init__(None, Qt.WindowType.Window)
        self.ctx = ctx
        self.setObjectName("Page")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowTitle("MuZiqMD — Visualiser")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(40), px(36), px(40), px(28))
        lay.setSpacing(px(14))
        self.viz = Visualizer(ctx, None)
        self.viz.on_double_click = self.close
        lay.addWidget(self.viz, 1)
        row = QHBoxLayout()
        self.title = ElidedLabel("", "SectionTitle")
        self.sub = ElidedLabel("", "BarLink")
        col = QVBoxLayout()
        col.setSpacing(px(2))
        col.addWidget(self.title)
        col.addWidget(self.sub)
        row.addLayout(col, 1)
        P = ctx.player
        self.play = IconButton(ctx, "play", "Play / pause", 22, P.toggle)
        for w in (IconButton(ctx, "prev", "Previous", 22, P.prev), self.play, IconButton(ctx, "next", "Next", 22, P.next),
                  IconButton(ctx, "exitFullscreen", "Leave full screen (Esc)", 20, self.close)):
            row.addWidget(w)
        lay.addLayout(row)
        for k in (Qt.Key.Key_Escape, Qt.Key.Key_Backspace, Qt.Key.Key_F11):
            QShortcut(QKeySequence(k), self, activated=self.close)
        QShortcut(QKeySequence(Qt.Key.Key_Space), self, activated=P.toggle)
        P.track_changed.connect(self._track)
        P.state_changed.connect(self._state)
        self._track()
        self._state()

    def _track(self):
        s = self.ctx.player.current
        self.title.setText(s.title if s else "Nothing playing")
        self.sub.setText(("%s — %s" % (s.artist, s.album)) if s else "")

    def _state(self):
        self.play.set_icon("pause" if self.ctx.player.playing else "play")

    def mousePressEvent(self, e):
        if e.button() in (Qt.MouseButton.BackButton, Qt.MouseButton.ForwardButton):
            self.close()
            return
        super().mousePressEvent(e)

    def closeEvent(self, e):
        try:
            self.ctx.player.track_changed.disconnect(self._track)
            self.ctx.player.state_changed.disconnect(self._state)
        except (RuntimeError, TypeError):
            pass
        if self.ctx.win is not None:
            self.ctx.win.viz_full = None
            self.ctx.win.activateWindow()
        super().closeEvent(e)


class PlayerDock(QWidget):
    """Visualiser strip + player bar, with the rules above for resizing."""

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.setObjectName("Dock")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.split = SnapSplitter(ctx, Qt.Orientation.Vertical, "dock", ["the visualiser", "the player controls"],
                                  [STRIP_H, None], [0, 52], {0})
        self.split.setHandleWidth(px(5))
        self.split._restored = True     # the dock decides its own sizes
        self.strip = VizStrip(ctx)
        self.bar = PlayerBar(ctx)
        self.split.add(self.strip)
        self.split.add(self.bar)
        self.split.setStretchFactor(0, 1)
        self.split.setStretchFactor(1, 0)
        lay.addWidget(self.split)
        self.big = False          # maximised or dragged taller than normal
        self.context_hidden = False   # strip hidden because the page already shows a visualiser
        self.split.changed.connect(self._inner_changed)
        self.apply_viz()

    # ---- sizes ----
    def strip_h(self):
        return px(STRIP_H) if (viz_on(self.ctx) and not self.context_hidden) else 0

    def normal_h(self):
        return px(BAR_H) + self.strip_h() + (self.split.handleWidth() if self.strip_h() else 0)

    def apply_viz(self):
        """The visualiser setting changed, or the page (Now playing) has its own."""
        show = viz_on(self.ctx) and (self.big or not self.context_hidden)
        self.strip.setVisible(show)
        if not self.big:
            self.set_normal()

    def set_normal(self):
        """Back to the normal strip + bar, with both borders locked."""
        self.big = False
        self.split.handle(1).set_locked(True)
        sh = self.strip_h()
        self.strip.setVisible(sh > 0)
        self.split.set_sizes([sh, px(BAR_H)], quiet=True)
        self.bar.relayout(force=True)

    def set_big(self, total=None):
        """Maximised (or dragged taller than normal): the visualiser grows; the line under it can be dragged."""
        first = not self.big
        self.big = True
        self.split.handle(1).set_locked(False)
        if viz_on(self.ctx):
            self.strip.setVisible(True)
        if first:
            total = total or max(1, self.height())
            bar = min(px(BAR_H), total)
            sh = max(0, total - bar - self.split.handleWidth()) if viz_on(self.ctx) else 0
            self.split.set_sizes([sh, bar], quiet=True)
        self.bar.relayout(force=True)

    def _inner_changed(self):
        self.bar.relayout(force=True)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if not self.big:
            QTimer.singleShot(0, self._keep_normal)

    def _keep_normal(self):
        if not self.big:
            s = self.split.sizes()
            want = [self.strip_h(), px(BAR_H)]
            if abs(s[0] - want[0]) > 1 or (len(s) > 1 and abs(s[1] - want[1]) > 1 and self.height() >= sum(want)):
                self.split.set_sizes(want, quiet=True)
