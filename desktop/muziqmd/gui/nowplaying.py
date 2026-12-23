"""Now playing: big cover, lyrics that follow the song (the current line sits a
quarter of the way down), up next, and full-screen lyrics."""
from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QMenu, QPlainTextEdit, QScrollArea, QStackedWidget, QVBoxLayout,
                               QWidget, QDialog, QDialogButtonBox)

from ..core import lyrics as lyricsmod
from ..core.util import plural
from .bar import ArtButton
from .songtable import SongTable
from .widgets import ElidedLabel, IconButton, Stars, button, chip, fit_dialog, label
from .metrics import px

_lyrics_mem = {}


class LyricsView(QScrollArea):
    """Synced lyrics scroll by themselves with the current line at 1/4 of the height."""

    def __init__(self, ctx, size=19, big=False):
        super().__init__()
        self.ctx, self.size, self.big = ctx, size, big
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QScrollArea.Shape.NoFrame)
        self.setObjectName("Transparent")
        self.viewport().setAutoFillBackground(False)
        self.inner = QWidget()
        self.inner.setObjectName("Transparent")
        self.inner.setAutoFillBackground(False)
        self.col = QVBoxLayout(self.inner)
        self.col.setSpacing(px(int(size * 0.55)))
        self.setWidget(self.inner)
        self.lines, self.times, self.cur = [], [], -1
        self.synced = False
        self.user_until = 0
        self.anim = QPropertyAnimation(self.verticalScrollBar(), b"value", self)
        self.anim.setDuration(420)
        self.anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.verticalScrollBar().sliderPressed.connect(self._user)
        # Wakes exactly when the next line is due (not several times a second), and only while the
        # lyrics are on screen, time-synced and playing.
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.tick)
        P = ctx.player
        for sig in (P.state_changed, P.track_changed, P.seeked):
            sig.connect(self._schedule)
        ctx.bridge.shown.connect(self._schedule)

    def showEvent(self, e):
        super().showEvent(e)
        self._schedule()

    def hideEvent(self, e):
        super().hideEvent(e)
        self.timer.stop()

    def _schedule(self, *a):
        try:
            win = getattr(self.ctx, "win", None)
            on = (self.synced and self.isVisible() and self.ctx.player.playing
                  and (win is None or not hasattr(win, "on_screen") or win.on_screen()))
        except RuntimeError:
            return
        if not on:
            self.timer.stop()
            if self.synced and self.isVisible():
                self.tick(reschedule=False)     # paused or seeked: show the right line now
            return
        self.tick(reschedule=False)      # the line that's due now (just loaded, resumed, seeked)
        pos = self.ctx.player.position + 0.15
        nxt = next((t for t in self.times if t is not None and t > pos), None)
        wait = 2.0 if nxt is None else max(0.03, min(2.0, nxt - pos))
        self.timer.start(int(wait * 1000))

    def _user(self):
        import time
        self.user_until = time.time() + 4

    def wheelEvent(self, e):
        self._user()
        super().wheelEvent(e)

    def _style(self, lab, state):
        pal = self.ctx.pal
        color = {"cur": pal.accent_ink, "past": pal.faint, "next": pal.muted, "plain": pal.text}[state]
        weight = 800 if state == "cur" else 600
        weight = 700 if state == "cur" else 500
        lab.setStyleSheet("color: %s; font-size: %dpx; font-weight: %d;" % (color, px(self.size), weight))

    def show_message(self, text):
        self.set_lines([], text)
        for lab in self.lines:
            self._style(lab, "next")

    def set_lines(self, synced, plain=""):
        while self.col.count():
            it = self.col.takeAt(0)
            if it.widget():
                it.widget().hide()
                it.widget().deleteLater()
        self.lines, self.times, self.cur = [], [], -1
        self.synced = bool(synced)
        self.col.addSpacing(int(self.viewport().height() * 0.25) if self.synced else 8)
        items = synced if synced else [(None, t) for t in (plain or "").split("\n")]
        for t, text in items:
            lab = QLabel(text or " ")
            lab.setWordWrap(True)
            lab.setAlignment(Qt.AlignmentFlag.AlignLeft if not self.big else Qt.AlignmentFlag.AlignLeft)
            self._style(lab, "next" if self.synced else "plain")
            if t is not None:
                lab.setCursor(Qt.CursorShape.PointingHandCursor)
                lab.mousePressEvent = lambda e, t=t: self.ctx.player.seek(t)
            self.col.addWidget(lab)
            self.lines.append(lab)
            self.times.append(t)
        self.col.addSpacing(int(self.viewport().height() * 0.75))
        self.col.addStretch(1)
        self.verticalScrollBar().setValue(0)
        QTimer.singleShot(0, self._schedule)

    def tick(self, reschedule=True):
        if reschedule:
            QTimer.singleShot(0, self._schedule)
        if not self.synced or not self.isVisible():
            return
        pos = self.ctx.player.position + 0.15
        i = -1
        for k, t in enumerate(self.times):
            if t is not None and t <= pos:
                i = k
            elif t is not None and t > pos:
                break
        if i == self.cur:
            return
        for k, lab in enumerate(self.lines):
            if k == i or k == self.cur or abs(k - i) < 2:
                self._style(lab, "cur" if k == i else ("past" if k < i else "next"))
        self.cur = i
        import time
        if i >= 0 and time.time() > self.user_until:
            lab = self.lines[i]
            target = max(0, lab.y() - int(self.viewport().height() * 0.25))
            self.anim.stop()
            self.anim.setStartValue(self.verticalScrollBar().value())
            self.anim.setEndValue(min(target, self.verticalScrollBar().maximum()))
            self.anim.start()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.synced and self.col.count() and self.col.itemAt(0).spacerItem():
            self.col.itemAt(0).spacerItem().changeSize(0, int(self.viewport().height() * 0.25))
            self.col.invalidate()


def forget_lyrics(key):
    _lyrics_mem.pop(key, None)


class LyricsLoader:
    """Loads lyrics for the current song into one or more LyricsViews."""

    def __init__(self, ctx, on_result):
        self.ctx, self.on_result = ctx, on_result
        self.song = None
        # another source was picked for a song: show it again if it's this one
        ctx.bridge.lyrics_changed.connect(self._source_changed)

    def _source_changed(self, key):
        if self.song is not None and self.song.key == key:
            self.load(self.song)

    def load(self, song, force=False):
        self.song = song
        if song is None:
            self.on_result(None, "Nothing playing.")
            return
        if song.remote and not str(song.key or "").startswith("plugin|"):     # (a plugin's songs: online lyrics)
            self.on_result(None, "No lyrics for podcast episodes.")
            return
        if not force and song.key in _lyrics_mem:
            res = _lyrics_mem[song.key]
            self.on_result(res, None if res else "No lyrics found for this song.")
            return
        self.on_result(None, "Looking for lyrics…")

        def done(res, s=song):
            _lyrics_mem[s.key] = res
            if self.song is s:
                self.on_result(res, None if res else "No lyrics found for this song.")

        def fail(e, s=song):
            if self.song is s:
                msg = str(e)
                if any(w in msg for w in ("Tunnel", "403", "timed out", "Name or service", "resolve", "unreachable",
                                          "Connection", "SSL")):
                    msg = "Couldn’t reach the lyrics sites — check your internet connection, or add lyrics by hand."
                else:
                    msg = "Couldn’t get lyrics: " + msg
                self.on_result(None, msg)
        self.ctx.run_bg(lambda: self.ctx.core.lyrics(song, force=force), done=done, error=fail)


class LyricsEditor(QDialog):
    def __init__(self, ctx, song, text):
        super().__init__(ctx.win)
        self.setWindowTitle("Lyrics — " + song.title)
        fit_dialog(self, 560, 620)
        lay = QVBoxLayout(self)
        lay.addWidget(label("Paste plain lyrics, or LRC lines like [01:23.45] to make them follow the song.", muted=True,
                            wrap=True))
        self.edit = QPlainTextEdit(text)
        lay.addWidget(self.edit, 1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Save).setProperty("kind", "primary")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)


class NowPlayingPage(QWidget):
    def refresh_viz(self):
        self.viz.setVisible(self.ctx.settings.get("visualizer", True) is not False)

    def __init__(self, ctx, arg=None):
        super().__init__()
        self.ctx = ctx
        P = ctx.player
        lay = QHBoxLayout(self)
        lay.setContentsMargins(px(24), px(20), px(24), px(16))
        lay.setSpacing(0)
        from .layout import SnapSplitter
        self.split = SnapSplitter(ctx, Qt.Orientation.Horizontal, "now", ["the cover and details", "lyrics and up next"],
                                  [360, None], [180, 260], {1})
        left = QVBoxLayout()
        left.setSpacing(px(8))
        self.art = ArtButton(ctx, 320)
        left.addWidget(self.art)
        left.addSpacing(px(8))
        self.title = label("", "HeroTitle", wrap=True)

        self.artist = button("", "link", on=self._go_artist)
        self.album = button("", "link", on=self._go_album)
        self.artist.setStyleSheet("font-size: %dpx; text-align: left;" % px(15))
        self.album.setStyleSheet("text-align: left;")
        left.addWidget(self.title)
        left.addWidget(self.artist, 0, Qt.AlignmentFlag.AlignLeft)
        left.addWidget(self.album, 0, Qt.AlignmentFlag.AlignLeft)
        row = QHBoxLayout()
        self.stars = Stars(ctx)
        self.stars.changed.connect(lambda v: P.current and ctx.state.set_rating(P.current.key, v))
        self.fav = IconButton(ctx, "heart", "Favourite", 20, self._fav)
        self.edit_btn = IconButton(ctx, "edit", "Edit info", 20, lambda: P.current and ctx.edit([P.current]))
        self.more_btn = IconButton(ctx, "more", "More", 20, self._more)
        row.addWidget(self.stars)
        row.addWidget(self.fav)
        row.addWidget(self.edit_btn)
        row.addWidget(self.more_btn)
        row.addStretch(1)
        left.addLayout(row)
        self.facts = label("", muted=True, wrap=True)
        left.addWidget(self.facts)
        left.addStretch(1)
        lw = QWidget()
        lw.setLayout(left)
        left.setContentsMargins(0, 0, px(20), 0)
        lw.resizeEvent = lambda e: self.art.set_px(max(px(96), min(lw.width() - px(20), px(560))))
        self.split.add(lw)

        right = QVBoxLayout()
        right.setContentsMargins(px(16), 0, 0, 0)
        right.setSpacing(px(10))
        tabs = QHBoxLayout()
        tabs.setSpacing(px(6))
        self.t_lyr = chip("Lyrics", True, lambda: self.show_tab(0))
        self.t_q = chip("Up next", False, lambda: self.show_tab(1))
        tabs.addWidget(self.t_lyr)
        tabs.addWidget(self.t_q)
        # where the lyrics came from: shrinks (with "…") and then disappears before anything else gets squeezed
        self.src = ElidedLabel("")
        self.src.setProperty("faint", True)
        self.src.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.src.setMinimumWidth(0)
        tabs.addWidget(self.src, 1)
        self.lyr_more = IconButton(ctx, "more", "Lyrics options", 18, self._lyr_menu)
        tabs.addWidget(self.lyr_more)
        self.lyr_full = IconButton(ctx, "expand", "Full-screen lyrics", 18, lambda: ctx.win.show_full_lyrics())
        tabs.addWidget(self.lyr_full)
        right.addLayout(tabs)
        self._tabs_row = tabs
        self.stack = QStackedWidget()
        self.lyrics = LyricsView(ctx, 20)
        self.stack.addWidget(self.lyrics)
        qw = QWidget()
        ql = QVBoxLayout(qw)
        ql.setContentsMargins(px(0), px(0), px(0), px(0))
        qh = QHBoxLayout()
        self.q_label = label("", muted=True)
        qh.addWidget(self.q_label)
        qh.addStretch(1)
        qh.addWidget(button("Clear up next", "ghost", on=lambda: P.clear_up_next()))
        ql.addLayout(qh)
        self.queue = SongTable(ctx, ["title", "artist", "album", "duration"], reorder=self._reorder)
        self.queue.on_remove = self._remove
        self.queue.menu_extra = lambda songs: [("Remove from up next", "close", lambda: self._remove(songs))]
        self.queue.doubleClicked.disconnect()
        self.queue.doubleClicked.connect(lambda i: self._jump(i.row()))
        ql.addWidget(self.queue, 1)
        self.stack.addWidget(qw)
        right.addWidget(self.stack, 1)
        # the visualiser sits under lyrics / up next, just above the player bar's buttons
        from .visualizer import Visualizer
        self.viz = Visualizer(ctx, None)
        self.viz.setMinimumHeight(px(64))
        self.viz.setMaximumHeight(px(110))
        right.addWidget(self.viz)
        self.viz.setVisible(ctx.settings.get("visualizer", True) is not False)
        rw = QWidget()
        rw.setLayout(right)
        self.split.add(rw)
        # the column is never narrower than its tab row (the splitter's own minimum could be)
        need = (self.t_lyr.sizeHint().width() + self.t_q.sizeHint().width() + self.lyr_more.sizeHint().width()
                + self.lyr_full.sizeHint().width() + 4 * px(6) + px(16) + px(4))
        rw.setMinimumWidth(max(rw.minimumWidth(), need))
        lay.addWidget(self.split)

        self.loader = LyricsLoader(ctx, self._lyrics_result)
        self.lyr = None
        P.track_changed.connect(self.update_track)
        P.queue_changed.connect(self.update_queue)
        ctx.on_state(self, lambda kind: kind in ("fav", "rate") and ctx.in_gui(self.update_marks))
        self.update_track()
        self.update_queue()

    def show_tab(self, i):
        self.stack.setCurrentIndex(i)
        self.t_lyr.setChecked(i == 0)
        self.t_q.setChecked(i == 1)
        self.src.setVisible(i == 0)
        self.lyr_more.setVisible(i == 0)

    def update_track(self):
        s = self.ctx.player.current
        self.art.set_song(s)
        self.title.setText(s.title if s else "Nothing playing")
        self.artist.setText(s.artist if s else "")
        self.album.setText(s.album if s else "")
        if s:
            bits = [x for x in [str(s.year) if s.year else "", s.genre, s.mood and "Mood: " + s.mood, s.codec,
                                ("%d kbps" % s.t["bitrate"]) if s.t.get("bitrate") else ""] if x]
            st = self.ctx.L.stat(s)
            bits.append(plural(st["plays"], "play"))
            self.facts.setText(" · ".join(bits))
        else:
            self.facts.setText("")
        self.update_marks()
        self.loader.load(s)
        self.update_queue()

    def update_marks(self):
        s = self.ctx.player.current
        st = self.ctx.L.stat(s) if s else {"fav": False, "rating": 0}
        self.stars.value = st["rating"]
        self.stars.update()
        self.fav.set_icon("heartFill" if st["fav"] else "heart", self.ctx.pal.accent if st["fav"] else None)

    def update_queue(self):
        P = self.ctx.player
        up = P.up_next()
        self.queue.set_rows(up)
        self.q_label.setText((P.source_label + " · " if P.source_label else "") + plural(len(up), "song") + " up next")

    def _lyrics_result(self, res, msg):
        self.lyr = res
        if res is None:
            self.lyrics.show_message(msg)
            self.src.setText("")
            return
        self.lyrics.set_lines(res.synced, res.plain)
        self.src.setText(lyricsmod.source_names(self.ctx.settings).get(res.source, res.source or "") + (" (partial)" if res.partial else ""))
        if self.ctx.win and self.ctx.win.full_lyrics:
            self.ctx.win.full_lyrics.set_result(res, msg)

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

    def _fav(self):
        s = self.ctx.player.current
        if s:
            self.ctx.state.set_fav(s.key, not self.ctx.L.stat(s)["fav"])

    def _go_artist(self):
        s = self.ctx.player.current
        if s and not s.podcast:
            self.ctx.go("group/artist/" + (s.artists[0] if s.artists else s.artist))

    def _go_album(self):
        s = self.ctx.player.current
        if s and not s.podcast:
            self.ctx.go("album/" + s.albumKey)

    def _more(self):
        s = self.ctx.player.current
        if s:
            self.ctx.song_menu([s], self, self.more_btn.mapToGlobal(self.more_btn.rect().bottomLeft()))

    def _lyr_menu(self):
        s = self.ctx.player.current
        if not s:
            return
        m = QMenu(self)
        a = QAction("Search online again", m)
        a.triggered.connect(lambda: self.loader.load(s, force=True))
        m.addAction(a)
        a = QAction("Edit or paste lyrics…", m)
        a.triggered.connect(self._edit_lyrics)
        m.addAction(a)
        if not s.remote and not s.podcast:
            self.ctx.lyrics_source_menu(m, s)
        a = QAction("Lyrics sources…", m)
        a.triggered.connect(lambda: self.ctx.go("settings/online"))
        m.addAction(a)
        m.exec(self.lyr_more.mapToGlobal(self.lyr_more.rect().bottomLeft()))

    def _edit_lyrics(self):
        s = self.ctx.player.current
        text = ""
        if self.lyr:
            text = "\n".join("[%02d:%05.2f]%s" % (t // 60, t % 60, x) for t, x in self.lyr.synced) if self.lyr.synced \
                else self.lyr.plain
        d = LyricsEditor(self.ctx, s, text)
        if d.exec():
            lyricsmod.save_manual(self.ctx.core.cfg, s, d.edit.toPlainText())
            _lyrics_mem.pop(s.key, None)
            self.loader.load(s)


class LyricsPanel(QWidget):
    """Lyrics beside the page (the right-hand section of the window): they follow the song, and
    the buttons open them full screen or hide the panel."""

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.setObjectName("LyricsPanel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(16), px(12), px(8), px(8))
        lay.setSpacing(px(6))
        top = QHBoxLayout()
        top.setSpacing(px(2))
        t = label("Lyrics", "SideTitle")
        top.addWidget(t)
        top.addSpacing(px(6))
        self.src = label("", faint=True)
        top.addWidget(self.src, 1)
        self.more = IconButton(ctx, "more", "Lyrics options", 16, self._menu)
        top.addWidget(self.more)
        top.addWidget(IconButton(ctx, "fullscreen", "Full-screen lyrics (Ctrl+L)", 16, lambda: ctx.win.show_full_lyrics()))
        top.addWidget(IconButton(ctx, "close", "Hide the lyrics panel (Ctrl+Shift+L)", 16, lambda: ctx.win.toggle_lyrics_panel()))
        lay.addLayout(top)
        self.view = LyricsView(ctx, 16)
        lay.addWidget(self.view, 1)
        self.res = None
        self.loader = LyricsLoader(ctx, self.set_result)
        ctx.player.track_changed.connect(self.update_track)
        self._loaded_for = None

    def showEvent(self, e):
        super().showEvent(e)
        self.update_track()

    def update_track(self):
        if not self.isVisible() or self.width() < 10:
            return
        s = self.ctx.player.current
        if s is self._loaded_for and s is not None:
            return
        self._loaded_for = s
        self.loader.load(s)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self._loaded_for is not self.ctx.player.current:
            self.update_track()

    def set_result(self, res, msg):
        self.res = res
        if res is None:
            self.view.show_message(msg or "")
            self.src.setText("")
        else:
            self.view.set_lines(res.synced, res.plain)
            self.src.setText(lyricsmod.source_names(self.ctx.settings).get(res.source, res.source or ""))

    def _menu(self):
        s = self.ctx.player.current
        if not s:
            return
        m = QMenu(self)
        m.addAction("Search online again", lambda: self.loader.load(s, force=True))
        m.addAction("Edit or paste lyrics…", self._edit)
        if not s.remote and not s.podcast:
            self.ctx.lyrics_source_menu(m, s)
        m.addAction("Lyrics sources…", lambda: self.ctx.go("settings/online"))
        m.exec(self.more.mapToGlobal(self.more.rect().bottomLeft()))

    def _edit(self):
        s = self.ctx.player.current
        res = self.res
        text = ""
        if res:
            text = "\n".join("[%02d:%05.2f]%s" % (t // 60, t % 60, x) for t, x in res.synced) if res.synced else res.plain
        d = LyricsEditor(self.ctx, s, text)
        if d.exec():
            lyricsmod.save_manual(self.ctx.core.cfg, s, d.edit.toPlainText())
            _lyrics_mem.pop(s.key, None)
            self._loaded_for = None
            self.update_track()


class FullLyrics(QWidget):
    """Lyrics filling the whole window (F11 for the whole screen)."""

    def __init__(self, ctx, parent):
        super().__init__(parent)
        self.ctx = ctx
        self.setObjectName("Page")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(48), px(26), px(48), px(26))
        top = QHBoxLayout()
        self.art = ArtButton(ctx, 64)
        top.addWidget(self.art)
        info = QVBoxLayout()
        self.title = label("", "SectionTitle", wrap=True)
        self.sub = label("", muted=True)
        info.addWidget(self.title)
        info.addWidget(self.sub)
        top.addLayout(info, 1)
        P = ctx.player
        self.play = IconButton(ctx, "play", "Play / pause", 22, P.toggle)
        top.addWidget(IconButton(ctx, "prev", "Previous", 22, P.prev))
        top.addWidget(self.play)
        top.addWidget(IconButton(ctx, "next", "Next", 22, P.next))
        top.addSpacing(px(16))
        top.addWidget(IconButton(ctx, "fullscreen", "Whole screen (F11)", 20, ctx.win.toggle_fullscreen))
        top.addWidget(IconButton(ctx, "close", "Close (Esc, Backspace or the mouse's back button)", 22, self.close_view))
        lay.addLayout(top)
        self.view = LyricsView(ctx, 34, big=True)
        lay.addWidget(self.view, 1)
        self.loader = LyricsLoader(ctx, self.set_result)
        P.track_changed.connect(self.update_track)
        # (a method, not a lambda: Qt lets go of it when this view goes, e.g. when the look changes)
        P.state_changed.connect(self._play_icon)
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self, activated=self.close_view)
        self.hide()

    def _play_icon(self):
        self.play.set_icon("pause" if self.ctx.player.playing else "play")

    def mousePressEvent(self, e):
        if e.button() in (Qt.MouseButton.BackButton, Qt.MouseButton.ForwardButton):
            self.close_view()      # the mouse's back button closes the lyrics, it doesn't go back a page
            e.accept()
            return
        super().mousePressEvent(e)

    def open(self):
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self.update_track()

    def close_view(self):
        if self.ctx.win.isFullScreen():
            self.ctx.win.toggle_fullscreen()
        self.hide()

    def update_track(self):
        if not self.isVisible():
            return
        s = self.ctx.player.current
        self.art.set_song(s)
        self.title.setText(s.title if s else "Nothing playing")
        self.sub.setText("%s — %s" % (s.artist, s.album) if s else "")
        self.play.set_icon("pause" if self.ctx.player.playing else "play")
        self.loader.load(s)

    def set_result(self, res, msg):
        if res is None:
            self.view.show_message(msg or "")
        else:
            self.view.set_lines(res.synced, res.plain)
