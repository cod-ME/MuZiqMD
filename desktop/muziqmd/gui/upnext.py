"""Up next: a pop-up list of the coming songs, opened from the player bar.
Double-click a song to play it, drag to reorder, Delete to take songs out."""
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QVBoxLayout

from ..core.util import plural
from .metrics import px
from .widgets import IconButton, button, label


class UpNextPopup(QFrame):
    def __init__(self, ctx):
        super().__init__(ctx.win, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.ctx = ctx
        self.setObjectName("UpNext")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)   # round corners (painted below)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(12), px(10), px(12), px(12))
        lay.setSpacing(px(8))
        top = QHBoxLayout()
        top.setSpacing(px(6))
        title = label("Up next")
        f = title.font()
        f.setBold(True)
        title.setFont(f)
        top.addWidget(title)
        self.count = label("", faint=True)
        top.addWidget(self.count, 1)
        self.clear = button("Clear", "ghost", on=self._clear, tip="Take every song out of up next")
        top.addWidget(self.clear)
        top.addWidget(IconButton(ctx, "expand", "Open in Now playing", 17, self._open_now))
        lay.addLayout(top)
        from .songtable import SongTable
        self.table = SongTable(ctx, ["title", "artist", "duration"], reorder=self._reorder)
        self.table.on_remove = self._remove
        self.table.menu_extra = lambda songs: [("Remove from up next", "close", lambda: self._remove(songs))]
        try:
            self.table.doubleClicked.disconnect()
        except (RuntimeError, TypeError):
            pass
        self.table.doubleClicked.connect(lambda i: self._jump(i.row()))
        lay.addWidget(self.table, 1)
        self.empty = label("Nothing up next. Play an album, a playlist or a folder, or add songs with “Play next”.",
                           muted=True, wrap=True)
        lay.addWidget(self.empty)
        ctx.player.queue_changed.connect(self.refresh)
        ctx.player.track_changed.connect(self.refresh)
        self.refresh()

    def paintEvent(self, e):
        from PySide6.QtGui import QColor, QPainter, QPen
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(self.ctx.pal.line), 1))
        p.setBrush(QColor(self.ctx.pal.surface))
        r = px(12)
        p.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), r, r)

    def closeEvent(self, e):
        for sig in (self.ctx.player.queue_changed, self.ctx.player.track_changed):
            try:
                sig.disconnect(self.refresh)
            except (RuntimeError, TypeError):
                pass
        super().closeEvent(e)

    # ---- contents ----
    def refresh(self, *a):
        P = self.ctx.player
        up = P.up_next()
        self.table.set_rows(up)
        self.table.setVisible(bool(up))
        self.empty.setVisible(not up)
        self.clear.setEnabled(bool(up))
        bits = [plural(len(up), "song")]
        if P.source_label:
            bits.insert(0, P.source_label)
        self.count.setText("  " + " · ".join(bits))

    def _reorder(self, new_rows, rows, to):
        P = self.ctx.player
        if len(rows) == 1:
            P.move(P.pos + 1 + rows[0], P.pos + 1 + (to - (1 if to > rows[0] else 0)))

    def _remove(self, songs):
        P = self.ctx.player
        for s in songs:
            up = P.up_next()
            if s in up:
                P.remove_at(P.pos + 1 + up.index(s))

    def _jump(self, row):
        P = self.ctx.player
        P.jump(P.pos + 1 + row)

    def _clear(self):
        self.ctx.player.clear_up_next()

    def _open_now(self):
        self.close()
        self.ctx.go("now")
        page = getattr(self.ctx.win, "page_now", None) or self.ctx.win.stack.currentWidget()
        if hasattr(page, "show_tab"):
            page.show_tab(1)

    # ---- placement: above the button, inside the screen ----
    def open_at(self, anchor):
        w, h = px(480), px(460)
        self.resize(w, h)
        g = anchor.mapToGlobal(QPoint(anchor.width(), 0))
        scr = (anchor.screen() or QApplication.primaryScreen()).availableGeometry()
        x = min(max(scr.left() + px(8), g.x() - w), scr.right() - w - px(8))
        y = g.y() - h - px(8)
        if y < scr.top() + px(8):
            y = anchor.mapToGlobal(QPoint(0, anchor.height())).y() + px(8)
        self.move(x, y)
        self.show()
        self.table.setFocus()


def toggle(ctx, anchor):
    old = getattr(ctx, "_upnext", None)
    if old is not None:
        try:
            if old.isVisible():
                old.close()
                ctx._upnext = None
                return
        except RuntimeError:
            pass
    pop = UpNextPopup(ctx)
    ctx._upnext = pop
    pop.open_at(anchor)
