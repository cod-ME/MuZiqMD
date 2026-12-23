"""The player bar along the bottom of the window (inside the dock, under the visualiser strip). It
rearranges itself for the room it has — one row, two rows in a narrow window, and a big "now playing"
view with the cover, controls and synced lyrics when the dock is maximised and the bar dragged taller."""
import time

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QCursor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QGridLayout, QHBoxLayout, QLabel, QMenu, QProgressBar, QSlider, QStyle,
                               QStyleOptionSlider, QVBoxLayout, QWidget, QWidgetAction)

from ..core.shuffle import all_profiles
from ..core.util import fmt_dur
from . import icons
from .art import draw_cover, placeholder
from .widgets import ElidedLabel, IconButton, label
from .metrics import px
import numpy as np


class SeekSlider(QSlider):
    """Click anywhere to jump there; drag to scrub (you hear it as you drag); the mouse wheel
    steps through the song, one step per notch (Shift: bigger steps). With a waveform of the whole
    song it draws that instead of a plain line; chapters show as small marks."""
    wheel_seek = Signal(int)

    def __init__(self, orientation, ctx=None):
        super().__init__(orientation)
        self.ctx = ctx
        self.peaks = None       # loudness of the whole song in slices (0..1), or None
        self.chapters = []      # [(start seconds, title)]
        self.duration = 0.0
        self._wheel = 0
        self.setMouseTracking(True)

    def set_wave(self, peaks):
        self.peaks = peaks
        self.update()

    def set_chapters(self, chapters, duration):
        self.chapters = chapters or []
        self.duration = duration or 0
        self.update()

    def _groove(self):
        opt = QStyleOptionSlider()
        self.initStyleOption(opt)
        return self.style().subControlRect(QStyle.ComplexControl.CC_Slider, opt, QStyle.SubControl.SC_SliderGroove, self)

    def _value_at(self, x):
        if self.peaks is not None:
            w = max(1, self.width())
            return int(round(max(0, min(1, x / w)) * self.maximum()))
        groove = self._groove()
        return QStyle.sliderValueFromPosition(self.minimum(), self.maximum(), int(x - groove.x()), max(1, groove.width()))

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            v = self._value_at(e.position().x())
            self.setValue(v)
            self.sliderMoved.emit(v)
            if self.peaks is not None:
                self.setSliderDown(True)
                self.sliderPressed.emit()
                e.accept()
                return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self.peaks is not None and self.isSliderDown():
            v = self._value_at(e.position().x())
            self.setValue(v)
            self.sliderMoved.emit(v)
            return
        if self.chapters and self.duration:
            t = self._value_at(e.position().x()) / max(1, self.maximum()) * self.duration
            ch = None
            for start, title in self.chapters:
                if start <= t:
                    ch = title
            self.setToolTip(ch or "")
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self.peaks is not None and self.isSliderDown():
            self.setSliderDown(False)
            self.sliderReleased.emit()
            return
        super().mouseReleaseEvent(e)

    def wheelEvent(self, e):
        # add up the wheel's movement so every notch counts (and touchpads move smoothly)
        d = e.angleDelta().y() or e.angleDelta().x()
        if e.inverted():
            d = -d
        self._wheel += d
        steps = int(self._wheel / 120)
        if steps:
            self._wheel -= steps * 120
            if e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                steps *= 6
            self.wheel_seek.emit(steps)
        e.accept()

    def _wave_pixmaps(self):
        """The waveform drawn once in each colour (played / still to come) at this size; painting just shows
        the right part of each. Redrawn only when the size, the song or the colours change."""
        pal = self.ctx.pal
        dpr = self.devicePixelRatioF()
        key = (self.width(), self.height(), dpr, id(self.peaks), pal.accent, pal.faint)
        if getattr(self, "_wave_key", None) == key:
            return self._wave_pm
        w, h = self.width(), self.height()
        n = len(self.peaks)
        bw = max(1.0, px(3) * 0.8)
        gap = max(1.0, px(2) * 0.6)
        count = max(8, int(w / (bw + gap)))
        xs = np.linspace(0, n, count + 1).astype(int)
        ends = np.maximum(xs[1:], xs[:-1] + 1).clip(max=n)
        vals = np.maximum.reduceat(np.asarray(self.peaks, dtype=np.float32), xs[:-1].clip(max=n - 1))
        vals = np.where(ends <= n, vals, 0.0)
        mid = h / 2
        rest = QColor(pal.faint)
        rest.setAlphaF(0.55)
        pms = []
        for col in (QColor(pal.accent), rest):
            pm = QPixmap(max(1, int(w * dpr)), max(1, int(h * dpr)))
            pm.setDevicePixelRatio(dpr)
            pm.fill(Qt.GlobalColor.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(col)
            for i in range(count):
                bh = max(px(2), float(vals[i]) * (h - px(2)))
                p.drawRoundedRect(QRectF(i * (bw + gap), mid - bh / 2, bw, bh), bw / 2, bw / 2)
            p.end()
            pms.append(pm)
        self._wave_key, self._wave_pm = key, pms
        return pms

    def paintEvent(self, e):
        if self.peaks is None or self.ctx is None:
            super().paintEvent(e)
            self._paint_chapters()
            return
        played, rest = self._wave_pixmaps()
        w, h = self.width(), self.height()
        x = self.value() / max(1, self.maximum()) * w
        p = QPainter(self)
        p.setClipRect(QRectF(0, 0, x, h))
        p.drawPixmap(0, 0, played)
        p.setClipRect(QRectF(x, 0, w - x, h))
        p.drawPixmap(0, 0, rest)
        p.setClipping(False)
        # the play head
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self.ctx.pal.text))
        p.drawRoundedRect(QRectF(x - px(1), 0, px(2), h), px(1), px(1))
        self._paint_chapters(p)

    def _paint_chapters(self, p=None):
        if not self.chapters or not self.duration:
            return
        own = p is None
        if own:
            p = QPainter(self)
        col = QColor(self.ctx.pal.text if self.ctx else "#ffffff")
        col.setAlphaF(0.7)
        p.setPen(QPen(col, max(1.0, px(2) * 0.6)))
        h = self.height()
        for start, _ in self.chapters[1:]:
            x = start / self.duration * self.width()
            p.drawLine(QPointF(x, h * 0.15), QPointF(x, h * 0.85))
        if own:
            p.end()


class ArtButton(QWidget):
    def __init__(self, ctx, size, on_click=None):
        super().__init__()
        self.ctx, self.sz, self.on_click = ctx, px(size), on_click
        self.song = None
        self.setFixedSize(self.sz, self.sz)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        ctx.art.ready.connect(lambda k: self.update())

    def set_song(self, s):
        self.song = s
        self.update()

    def set_px(self, n):
        n = int(n)
        if n != self.sz:
            self.sz = n
            self.setFixedSize(n, n)
            self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        pm = self.ctx.art.get(self.song, self.sz) if self.song else None
        if pm is None:
            pm = placeholder(self.song.albumKey if self.song else "", self.sz, self.ctx.pal)
        draw_cover(p, self.rect(), pm, px(8) if self.sz < px(100) else px(14))

    def mousePressEvent(self, e):
        if self.on_click:
            self.on_click()


class PlayerBar(QWidget):
    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        P = ctx.player
        self.setObjectName("PlayerBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.mode = None
        self.lyr = None
        self.grid = QGridLayout(self)

        # now playing: cover, title, artist and album (each its own link), favourite
        self.art = ArtButton(ctx, 60, lambda: ctx.go("now"))
        self.art.setToolTip("Now playing")
        self.title = ElidedLabel("", "BarTitle")
        self.title.setCursor(Qt.CursorShape.PointingHandCursor)
        self.title.setToolTip("Now playing")
        self.title.mousePressEvent = lambda e: ctx.go("now")
        self.artist_lbl = ElidedLabel("", "BarLink")
        self.artist_lbl.setCursor(Qt.CursorShape.PointingHandCursor)
        self.artist_lbl.mousePressEvent = lambda e: self._go_artist()
        self.sep = QLabel("—")
        self.sep.setObjectName("BarSub")
        self.album_lbl = ElidedLabel("", "BarLink")
        self.album_lbl.setCursor(Qt.CursorShape.PointingHandCursor)
        self.album_lbl.mousePressEvent = lambda e: self._go_album()
        # the chapter you're in, for files with chapters (click: all the chapters)
        self.chap_sep = QLabel("·")
        self.chap_sep.setObjectName("BarSub")
        self.chap_lbl = ElidedLabel("", "BarLink")
        self.chap_lbl.setCursor(Qt.CursorShape.PointingHandCursor)
        self.chap_lbl.setToolTip("Chapters")
        self.chap_lbl.mousePressEvent = lambda e: self.chapter_menu()
        self.chapters = []
        self.cur_chapter = -1
        from PySide6.QtWidgets import QSizePolicy
        for w in (self.artist_lbl, self.album_lbl, self.chap_lbl):
            w.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
            w.setMinimumWidth(px(24))
        self.textbox = QWidget()
        tv = QVBoxLayout(self.textbox)
        tv.setContentsMargins(0, 0, 0, 0)
        tv.setSpacing(px(2))
        tv.addWidget(self.title)
        links = QHBoxLayout()
        links.setSpacing(px(6))
        links.addWidget(self.artist_lbl, 0)
        links.addWidget(self.sep, 0)
        links.addWidget(self.album_lbl, 1)
        links.addWidget(self.chap_sep, 0)
        links.addWidget(self.chap_lbl, 1)
        self.chap_sep.hide()
        self.chap_lbl.hide()
        tv.addLayout(links)
        # where the music is: on another device or a TV (this computer plays it otherwise), or for another device
        self.where = ElidedLabel("", "BarWhere")
        self.where.setCursor(Qt.CursorShape.PointingHandCursor)
        self.where.mousePressEvent = lambda e: self._cast_menu()
        self.where.hide()
        tv.addWidget(self.where)
        self.fav = IconButton(ctx, "heart", "Favourite", 18, self._fav)

        # transport
        self.shuffle = IconButton(ctx, "shuffle", "Shuffle", 18, self._shuffle, checkable=True)
        self.shuffle.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.shuffle.customContextMenuRequested.connect(lambda pos: self.shuffle_menu(self.shuffle.mapToGlobal(pos)))
        self.back15 = IconButton(ctx, "rewind", "Seek back", 18, lambda: self._seek_btn(self.back15, -1))
        self.prev = IconButton(ctx, "prev", "Previous", 21, P.prev)
        self.play = IconButton(ctx, "play", "Play", 23, P.toggle, color=ctx.pal.on_accent)
        self.play.setProperty("round", True)
        self.play.setFixedSize(px(42), px(42))
        self.next = IconButton(ctx, "next", "Next", 21, P.next)
        self.fwd30 = IconButton(ctx, "forward", "Seek forward", 18, lambda: self._seek_btn(self.fwd30, 1))
        # hold a seek button to keep going, faster the longer it's held
        for b in (self.back15, self.fwd30):
            b.setAutoRepeat(True)
            b.setAutoRepeatDelay(380)
            b.setAutoRepeatInterval(130)
            b.pressed.connect(lambda b=b: self._seek_pressed(b))
        self._hold = {}
        self.repeat = IconButton(ctx, "repeat", "Repeat", 18, P.cycle_repeat, checkable=True)
        self.transport = QWidget()
        row = QHBoxLayout(self.transport)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(px(6))
        for w in (self.shuffle, self.back15, self.prev, self.play, self.next, self.fwd30, self.repeat):
            row.addWidget(w)

        self.t_pos = QLabel("0:00")
        self.t_pos.setObjectName("Time")
        self.t_pos.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.seek = SeekSlider(Qt.Orientation.Horizontal, ctx)
        self.seek.setRange(0, 1000)
        self.seek.setCursor(Qt.CursorShape.PointingHandCursor)
        self.seek.sliderMoved.connect(self._scrub)
        self.seek.sliderReleased.connect(self._seek_release)
        self.seek.wheel_seek.connect(lambda n: self.seek_by(n, wheel=True))
        self._scrub_to = None
        self._scrub_timer = QTimer(self)
        self._scrub_timer.setSingleShot(True)
        self._scrub_timer.setInterval(70)
        self._scrub_timer.timeout.connect(self._scrub_now)
        self.t_dur = QLabel("0:00")
        self.t_dur.setObjectName("Time")
        self.seekrow = QWidget()
        srow = QHBoxLayout(self.seekrow)
        srow.setContentsMargins(0, 0, 0, 0)
        srow.setSpacing(px(8))
        srow.addWidget(self.t_pos)
        srow.addWidget(self.seek, 1)
        srow.addWidget(self.t_dur)
        self.mini = QProgressBar()
        self.mini.setRange(0, 1000)
        self.mini.setTextVisible(False)
        self.mini.setFixedHeight(px(3))

        # your other devices: which are connected (and Sync now with them), and where the music plays
        self.link_btn = IconButton(ctx, "connected", "Your devices", 17, self._devices_menu, color=ctx.pal.ok)
        self.link_btn.setObjectName("LinkPill")
        self.link_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.sync_btn = IconButton(ctx, "sync", "Sync now with your connected devices", 17,
                                   lambda: ctx.win.sync_now(True, connected_only=True))
        self.cast_btn = IconButton(ctx, "cast", "Play on another device or a TV", 18, self._cast_menu)
        self._found = []            # TVs and speakers found on the network
        self._found_at = 0.0
        self._searching = False
        self._cast_open = None

        # extras
        self.speed = IconButton(ctx, "speed", "Playback speed", 18, self._speed_menu)
        self.lyrics = IconButton(ctx, "lyrics", "Full-screen lyrics (Ctrl+L)", 18, lambda: ctx.win.show_full_lyrics())
        self.queue = IconButton(ctx, "queue", "Up next (Ctrl+U)", 18, self.show_up_next)
        self.sleep = IconButton(ctx, "moon", "Sleep timer", 18, self._sleep_menu)
        self.sleep_lbl = label("", muted=True)
        self.sleep_lbl.setObjectName("Time")
        self.eq = IconButton(ctx, "eq", "Equalizer", 18, lambda: ctx.win.show_eq())
        self.vol_btn = IconButton(ctx, "volume", "Mute (scroll to change the volume)", 18, self._mute)
        self.vol_btn.wheelEvent = self._vol_wheel
        self.vol = QSlider(Qt.Orientation.Horizontal)
        self.vol.setRange(0, 100)
        self.vol.setFixedWidth(px(92))
        self.vol.setValue(int(P.volume * 100))
        self.vol.valueChanged.connect(lambda v: P.set_volume(v / 100))
        self.grow = IconButton(ctx, "maximize", "Maximise the player", 17, lambda: ctx.win.toggle_dock_max())
        self.hide_btn = IconButton(ctx, "chevronDown", "Hide the player bar (Ctrl+J)", 17, lambda: ctx.win.toggle_bar())
        self.more = IconButton(ctx, "more", "More", 18, self._more_menu)
        self.extras = QWidget()
        ex = QHBoxLayout(self.extras)
        ex.setContentsMargins(0, 0, 0, 0)
        ex.setSpacing(px(2))
        ex.addStretch(1)
        for w in (self.link_btn, self.sync_btn, self.cast_btn, self.speed, self.lyrics, self.queue, self.sleep,
                  self.sleep_lbl, self.eq, self.vol_btn, self.vol, self.more, self.grow, self.hide_btn):
            ex.addWidget(w)
        ex.addStretch(0)

        self._muted_vol = None
        self._scrubbing = False
        P.track_changed.connect(self.update_track)
        P.state_changed.connect(self.update_state)
        P.modes_changed.connect(self.update_modes)
        P.sleep_changed.connect(self.update_sleep)
        P.volume_changed.connect(self._vol_changed)
        P.output_changed.connect(self.update_where)
        P.state_changed.connect(self.update_where)     # Play takes a device back that went its own way
        P.guest_changed.connect(self.update_where)
        P.guest_changed.connect(self.update_track)
        P.wave_in.connect(self._guest_wave)      # (a method: let go of when the bar is rebuilt)
        ctx.bridge.links_changed.connect(self.update_links)
        ctx.media.ready.connect(self._media_ready)
        ctx.on_state(self, lambda kind: kind in ("fav", "load", "refresh") and ctx.in_gui(self.update_fav))
        # moves the time and the seek bar along: only while playing with the window on screen
        self.timer = QTimer(self)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self.tick)
        P.state_changed.connect(self._sync_timer)
        P.track_changed.connect(self._sync_timer)
        P.seeked.connect(self.tick)
        ctx.bridge.shown.connect(self._sync_timer)
        self._sync_timer()
        self.update_track()
        self.update_state()
        self.update_modes()
        self.relayout()

    # ---- arranging for the room we have ----
    def show_up_next(self):
        from . import upnext
        anchor = self.queue if self.queue.isVisible() else (self.more if self.more.isVisible() else self)
        upnext.toggle(self.ctx, anchor)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.relayout()

    def _mode(self):
        w, h = self.width(), self.height()
        if h >= px(170):
            return "tall-narrow" if w < px(640) else "tall"
        if w >= px(1000):
            return "wide"
        if w >= px(720):
            return "medium"
        return "narrow" if h >= px(84) else "mini"

    def relayout(self, force=False):
        mode = self._mode()
        if mode.startswith("tall"):
            self._size_tall(mode)
        if mode == self.mode and not force:
            return
        self.mode = mode
        g = self.grid
        while g.count():
            g.takeAt(0)
        for i in range(8):
            g.setRowStretch(i, 0)
            g.setColumnStretch(i, 0)
            g.setRowMinimumHeight(i, 0)
            g.setColumnMinimumWidth(i, 0)
        tall = mode.startswith("tall")
        for w, big in ((self.title, tall), (self.artist_lbl, tall), (self.album_lbl, tall)):
            w.setProperty("big", big)
            w.style().polish(w)
        cur = self.ctx.player.current
        spoken = bool(cur and (cur.podcast or cur.book))
        show = {
            "shuffle": mode != "mini" and mode != "narrow", "repeat": mode not in ("mini", "narrow"),
            "back15": mode in ("wide", "medium", "tall", "tall-narrow"),
            "fwd30": mode in ("wide", "medium", "tall", "tall-narrow"),
            "speed": spoken and mode in ("wide", "tall", "tall-narrow"), "lyrics": mode in ("wide", "medium", "tall-narrow") or
            (mode == "tall" and not self._lyrics_room()), "queue": mode in ("wide", "medium", "tall", "tall-narrow"),
            "sleep": mode in ("wide", "tall", "tall-narrow"), "eq": mode in ("wide", "tall", "tall-narrow"),
            "vol_btn": mode != "mini" and mode != "narrow", "vol": mode in ("wide", "tall", "tall-narrow") or
            (mode == "medium" and self.width() >= px(860)), "more": mode in ("medium", "narrow", "mini"),
            "grow": mode in ("wide", "medium", "tall", "tall-narrow"), "hide_btn": mode != "mini",
            "cast_btn": mode not in ("mini", "narrow"),
        }
        for name, on in show.items():
            getattr(self, name).setVisible(on)
        self.sleep_lbl.setVisible(show["sleep"] and bool(self.ctx.player.sleep))
        self.update_links()
        self.fav.setVisible(bool(self.ctx.player.current))
        self.mini.setVisible(mode == "mini")
        self.seekrow.setVisible(mode != "mini")
        if self.lyr is not None and mode != "tall":
            self.lyr.hide()      # (it only belongs in the big layout)
        b, f = self.seek_step()
        self.back15.setToolTip("Back %d seconds — hold to keep going (← over the player)" % b)
        self.fwd30.setToolTip("Forward %d seconds — hold to keep going (→ over the player)" % f)
        big = self.ctx.win is not None and self.ctx.win.dock_is_big()
        self.grow.set_icon("restore" if big else "maximize")
        self.grow.setToolTip("Back to the normal player" if big else "Maximise the player")
        self.seek.setMinimumHeight(px(22) if self.seek.peaks is not None else 0)
        m = px(12)
        if mode in ("wide", "medium"):
            self.art.set_px(px(58))
            g.setContentsMargins(m, px(8), px(14), px(8))
            g.setHorizontalSpacing(px(12))
            g.setVerticalSpacing(px(2))
            g.addWidget(self.art, 0, 0, 2, 1)
            g.addWidget(self.textbox, 0, 1, 2, 1)
            g.addWidget(self.fav, 0, 2, 2, 1)
            g.addWidget(self.transport, 0, 3, Qt.AlignmentFlag.AlignHCenter)
            g.addWidget(self.seekrow, 1, 3)
            g.addWidget(self.extras, 0, 4, 2, 1)
            g.setColumnStretch(1, 3)
            g.setColumnStretch(3, 5)
            g.setColumnStretch(4, 2 if mode == "wide" else 1)
            self.textbox.setMaximumWidth(px(400))
        elif mode == "narrow":
            self.art.set_px(px(44))
            g.setContentsMargins(px(10), px(6), px(10), px(6))
            g.setHorizontalSpacing(px(8))
            g.setVerticalSpacing(px(2))
            g.addWidget(self.art, 0, 0)
            g.addWidget(self.textbox, 0, 1)
            g.addWidget(self.fav, 0, 2)
            g.addWidget(self.transport, 0, 3)
            g.addWidget(self.extras, 0, 4)
            g.addWidget(self.seekrow, 1, 0, 1, 5)
            g.setColumnStretch(1, 1)
            self.textbox.setMaximumWidth(16777215)
        elif mode == "mini":
            self.art.set_px(max(px(28), min(px(44), self.height() - px(14))))
            g.setContentsMargins(px(10), px(3), px(10), px(3))
            g.setHorizontalSpacing(px(8))
            g.setVerticalSpacing(px(2))
            g.addWidget(self.mini, 0, 0, 1, 5)
            g.addWidget(self.art, 1, 0)
            g.addWidget(self.textbox, 1, 1)
            g.addWidget(self.fav, 1, 2)
            g.addWidget(self.transport, 1, 3)
            g.addWidget(self.extras, 1, 4)
            g.setColumnStretch(1, 1)
            self.textbox.setMaximumWidth(16777215)
        elif mode == "tall":
            g.setContentsMargins(px(24), px(18), px(24), px(18))
            g.setHorizontalSpacing(px(24))
            g.setVerticalSpacing(px(10))
            g.addWidget(self.art, 0, 0, 7, 1, Qt.AlignmentFlag.AlignVCenter)
            g.addWidget(self.textbox, 1, 1)
            g.addWidget(self.fav, 1, 2)
            g.addWidget(self.transport, 2, 1, 1, 2, Qt.AlignmentFlag.AlignHCenter)
            g.addWidget(self.seekrow, 3, 1, 1, 2)
            g.addWidget(self.extras, 4, 1, 1, 2)
            g.setRowStretch(0, 1)
            g.setRowStretch(6, 1)
            g.setColumnStretch(1, 1)
            self.textbox.setMaximumWidth(16777215)
            if self._lyrics_room():
                self._ensure_lyrics()
                g.addWidget(self.lyr, 0, 3, 7, 1)
                g.setColumnStretch(3, 2)
                g.setColumnMinimumWidth(1, px(340))
                self.lyr.show()
            elif self.lyr is not None:
                self.lyr.hide()
            self._size_tall(mode)
        else:  # tall-narrow: one column, like a phone's player
            g.setContentsMargins(px(16), px(14), px(16), px(14))
            g.setHorizontalSpacing(px(8))
            g.setVerticalSpacing(px(8))
            g.addWidget(self.art, 1, 0, 1, 2, Qt.AlignmentFlag.AlignHCenter)
            g.addWidget(self.textbox, 2, 0)
            g.addWidget(self.fav, 2, 1)
            g.addWidget(self.transport, 3, 0, 1, 2, Qt.AlignmentFlag.AlignHCenter)
            g.addWidget(self.seekrow, 4, 0, 1, 2)
            g.addWidget(self.extras, 5, 0, 1, 2)
            g.setRowStretch(0, 1)
            g.setRowStretch(7, 1)
            g.setColumnStretch(0, 1)
            self.textbox.setMaximumWidth(16777215)
            if self.lyr is not None:
                self.lyr.hide()
            self._size_tall(mode)
        ex = self.extras.layout()
        tall = mode.startswith("tall")
        ex.setStretch(0, 1)                       # row modes: buttons sit on the right
        ex.setStretch(ex.count() - 1, 1 if tall else 0)   # tall: centred under the controls

    def _lyrics_room(self):
        return self.width() >= px(900) and self.height() >= px(220)

    def _size_tall(self, mode):
        w, h = self.width(), self.height()
        if mode == "tall":
            room_w = w * (0.32 if self._lyrics_room() else 0.42)
            self.art.set_px(max(px(96), min(h - px(36), int(room_w), px(640))))
        else:
            self.art.set_px(max(px(72), min(w - px(32), h - px(250), px(520))))

    def _ensure_lyrics(self):
        if self.lyr is not None:
            return
        from .nowplaying import LyricsLoader, LyricsView
        self.lyr = LyricsView(self.ctx, 18)
        self.lyr_loader = LyricsLoader(self.ctx, self._lyrics_result)
        self.lyr_loader.load(self.ctx.player.current)

    def _lyrics_result(self, res, msg):
        if self.lyr is None:
            return
        if res is None:
            self.lyr.show_message(msg or "")
        else:
            self.lyr.set_lines(res.synced, res.plain)

    # ---- updates ----
    def update_track(self):
        s = self.ctx.player.current
        self.art.set_song(s)
        self.title.setText(s.title if s else "Nothing playing")
        if s:
            self.artist_lbl.setText(s.artist or "Unknown artist")
            self.artist_lbl.setToolTip("Songs by " + (s.artist or "this artist") if not s.podcast else "This podcast")
            self.album_lbl.setText(s.album or "")
            self.album_lbl.setToolTip("Open the album " + s.album if s.album and not s.podcast else "")
            self.sep.setVisible(bool(s.album) and s.album != s.artist)
            self.album_lbl.setVisible(bool(s.album) and s.album != s.artist)
        else:
            self.artist_lbl.setText("Pick a song, or press Shuffle")
            self.sep.hide()
            self.album_lbl.hide()
        self.artist_lbl.setCursor(Qt.CursorShape.PointingHandCursor if s else Qt.CursorShape.ArrowCursor)
        self.seek.set_wave(None)
        self.set_chapters([])
        if s is not None:
            self.ctx.media.request(s)
            if s.remote and s.key in self.ctx.player.guest_peaks:     # sent by the device we play for
                self._media_ready(s.key, "wave", self.ctx.player.guest_peaks[s.key])
        if self.lyr is not None:
            self.lyr_loader.load(s)
        self.relayout(force=True)
        self.update_fav()

    def _guest_wave(self, key):
        self._media_ready(key, "wave", self.ctx.player.guest_peaks.get(key))

    def _media_ready(self, key, what, value):
        """The waveform or the chapters of a song have been worked out (in the background)."""
        s = self.ctx.player.current
        if s is None or s.key != key:
            return
        if what == "wave":
            on = self.ctx.settings.get("waveformSeek", True) is not False
            self.seek.set_wave(value if on else None)
            self.relayout(force=True)
        elif what == "chapters":
            self.set_chapters(value or [])

    def set_chapters(self, chapters):
        self.chapters = chapters
        self.cur_chapter = -1
        self.seek.set_chapters(chapters, self.ctx.player.duration)
        on = bool(chapters)
        self.chap_lbl.setVisible(on)
        self.chap_sep.setVisible(on and (self.album_lbl.isVisible() or self.artist_lbl.isVisible()))
        self._update_chapter(self.ctx.player.position)

    def _update_chapter(self, pos):
        if not self.chapters:
            return
        i = 0
        for k, (start, _) in enumerate(self.chapters):
            if start <= pos + 0.05:
                i = k
        if i != self.cur_chapter:
            self.cur_chapter = i
            title = self.chapters[i][1] or "Chapter %d" % (i + 1)
            self.chap_lbl.setText(title)
            self.chap_lbl.setToolTip("Chapter %d of %d: %s — click for all chapters" % (i + 1, len(self.chapters), title))

    def chapter_menu(self, at=None):
        if not self.chapters:
            return
        from ..core.util import fmt_dur
        m = QMenu(self)
        m.addSection("Chapters")
        for k, (start, title) in enumerate(self.chapters):
            a = m.addAction("%s   %s" % (fmt_dur(start), title or "Chapter %d" % (k + 1)),
                            lambda t=start: self.ctx.player.seek(t))
            a.setCheckable(True)
            a.setChecked(k == self.cur_chapter)
        m.exec(at or self.chap_lbl.mapToGlobal(self.chap_lbl.rect().topLeft()) - self._menu_offset(m))

    def update_fav(self):
        s = self.ctx.player.current
        on = bool(s and self.ctx.L.stat(s)["fav"])
        self.fav.set_icon("heartFill" if on else "heart", self.ctx.pal.accent if on else None)
        self.fav.setToolTip("Remove from favourites" if on else "Add to favourites")

    def update_state(self):
        playing = self.ctx.player.playing
        self.play.set_icon("pause" if playing else "play")
        self.play.setToolTip("Pause" if playing else "Play")
        self.update_fav()

    def update_modes(self):
        P = self.ctx.player
        self.shuffle.setChecked(P.shuffle)
        prof = P.profile()
        self.shuffle.setToolTip(("Shuffle is on (%s) — click to turn it off" % prof["name"]) if P.shuffle else
                                "Shuffle is off — click to turn it on" + "\nRight-click: shuffle style")
        self.repeat.set_icon("repeatOne" if P.repeat == "one" else "repeat")
        self.repeat.setChecked(P.repeat != "off")
        self.repeat.setToolTip({"off": "Repeat: off", "all": "Repeat: all", "one": "Repeat: this song"}[P.repeat])

    def update_sleep(self):
        P = self.ctx.player
        self.sleep.setChecked(bool(P.sleep))
        self.sleep_lbl.setText(P.sleep_label())
        self.sleep_lbl.setVisible(self.sleep.isVisible() and bool(P.sleep))

    def _vol_changed(self):
        v = int(self.ctx.player.volume * 100)
        if self.vol.value() != v:
            self.vol.blockSignals(True)
            self.vol.setValue(v)
            self.vol.blockSignals(False)
        self.vol_btn.set_icon("mute" if v == 0 else "volume")

    def _sync_timer(self, *a):
        win = self.ctx.win if getattr(self.ctx, "win", None) is not None else None
        shown = win.on_screen() if win is not None and hasattr(win, "on_screen") else True
        if self.ctx.player.playing and shown:
            if not self.timer.isActive():
                self.timer.start()
        else:
            self.timer.stop()
        self.tick()     # show where it is now (paused, after a seek, back on screen)

    def tick(self):
        P = self.ctx.player
        st = P.e.state()
        pos, dur = st["pos"], P.duration
        if self.mini.isVisible():
            self.mini.setValue(int(1000 * pos / dur) if dur else 0)
        self._update_chapter(pos)
        if not self._scrubbing:
            self.t_pos.setText(fmt_dur(pos))
            self.seek.blockSignals(True)
            self.seek.setValue(int(1000 * pos / dur) if dur else 0)
            self.seek.blockSignals(False)
        self.t_dur.setText(fmt_dur(dur))
        if P.sleep:
            self.sleep_lbl.setText(P.sleep_label())

    def _scrub(self, v):
        """Dragging the seek bar: you hear the song move along with it."""
        self._scrubbing = True
        t = v / 1000 * self.ctx.player.duration
        self.t_pos.setText(fmt_dur(t))
        self._scrub_to = t
        if not self._scrub_timer.isActive():
            self._scrub_timer.start()

    def _scrub_now(self):
        if self._scrub_to is not None:
            self.ctx.player.seek(self._scrub_to)

    def _seek_release(self):
        P = self.ctx.player
        self._scrub_timer.stop()
        self._scrub_to = None
        P.seek(self.seek.value() / 1000 * P.duration)
        QTimer.singleShot(350, lambda: setattr(self, "_scrubbing", False))

    def seek_step(self):
        s = self.ctx.player.current
        if s is not None and (s.podcast or s.book):
            return 15, 30
        n = int(self.ctx.settings.get("seekStep") or 10)
        return n, n

    def _seek_pressed(self, b):
        self._hold[b] = [time.monotonic(), 0]

    def _seek_btn(self, b, direction):
        """A click seeks one step; held down it keeps going, 2×, 4× then 8× as fast the longer you hold."""
        start, reps = self._hold.get(b, [time.monotonic(), 0])
        if not b.isDown() and reps:
            self._hold.pop(b, None)       # letting go after holding: don't add one more step
            return
        held = time.monotonic() - start
        mult = 1 if held < 1.6 else 2 if held < 3.2 else 4 if held < 5 else 8
        if b.isDown():
            self._hold[b] = [start, reps + 1]
        else:
            self._hold.pop(b, None)
        self.seek_by(direction * mult)

    def seek_by(self, steps, wheel=False):
        """Seek buttons, the wheel on the seek bar and the arrow keys over the player."""
        P = self.ctx.player
        if P.current is None:
            return
        back, fwd = (5, 5) if wheel else self.seek_step()
        t = P.position + (fwd * steps if steps > 0 else back * steps)
        P.seek(max(0.0, min(t, max(0.0, P.duration - 1))))

    # ---- actions ----
    def _fav(self):
        s = self.ctx.player.current
        if s:
            self.ctx.state.set_fav(s.key, not self.ctx.L.stat(s)["fav"])

    def _go_artist(self):
        """The artist's name: every song by that artist (for a podcast: the show)."""
        s = self.ctx.player.current
        if not s:
            return
        if s.albumKey.startswith("pod|"):
            self.ctx.go("podcast/" + s.albumKey[4:])
        else:
            self.ctx.go("group/artist/" + (s.artists[0] if s.artists else s.artist))

    def _go_album(self):
        """The album's name: the album page with all of its songs."""
        s = self.ctx.player.current
        if not s:
            return
        if s.albumKey.startswith("pod|"):
            self.ctx.go("podcast/" + s.albumKey[4:])
        else:
            self.ctx.go("album/" + s.albumKey)

    def _vol_wheel(self, e):
        d = e.angleDelta().y()
        if d:
            P = self.ctx.player
            P.set_volume(max(0.0, min(1.0, P.volume + (0.05 if d > 0 else -0.05))))

    # ---- your other devices ----
    def update_links(self):
        link = self.ctx.core.link
        conn = link.connected_devices()
        roomy = self.mode in ("wide", "medium", "tall", "tall-narrow")
        self.link_btn.setVisible(bool(conn) and roomy)
        self.sync_btn.setVisible(bool(conn) and roomy)
        if conn:
            names = [d["name"] for d in conn]
            self.link_btn.setText(names[0] if len(names) == 1 else "%d devices" % len(names))
            self.link_btn.setToolTip("Connected: " + ", ".join(names) + "\nClick for your devices")
            self.sync_btn.setToolTip("Sync now with " + ", ".join(names))
        if self.mode in ("wide",) and conn and self.width() < px(1180):
            self.link_btn.setText("")    # just the green icon when room is short

    def update_where(self):
        P = self.ctx.player
        if P.output is not None:
            if getattr(P.e, "is_away", False):
                self.where.setText(P.output.name + " is playing its own music")
            else:
                self.where.setText("Playing on " + P.output.name)
            self.cast_btn.set_icon("cast", self.ctx.pal.accent_ink)
            self.cast_btn.setToolTip("Playing on %s — click to choose where it plays" % P.output.name)
        elif P.guest:
            self.where.setText("Playing for " + (P.guest["from"].get("name") or "another device"))
            self.cast_btn.set_icon("cast", None)
            self.cast_btn.color = None
            self.cast_btn.refresh()
        else:
            self.where.setText("")
            self.cast_btn.color = None
            self.cast_btn.refresh()
            self.cast_btn.setToolTip("Play on another device or a TV")
        self.where.setVisible(bool(self.where.text()))

    def _devices_menu(self):
        ctx = self.ctx
        link = ctx.core.link
        m = QMenu(self)
        st = link.status()
        if not st:
            m.addAction("No devices paired yet").setEnabled(False)
        for d in st:
            a = m.addAction(icons.icon("connected", ctx.pal.ok if d["connected"] else ctx.pal.faint, 17),
                            d["name"] + ("  — connected" if d["connected"] else "  — not connected"))
            a.setEnabled(d["connected"])
        m.addSeparator()
        m.addAction(icons.icon("sync", ctx.pal.text, 17), "Sync now", lambda: ctx.win.sync_now(True, connected_only=True))
        m.addAction(icons.icon("cast", ctx.pal.text, 17), "Play on…", self._cast_menu)
        m.addAction(icons.icon("plus", ctx.pal.text, 17), "Pair a device…", lambda: ctx.win.go("settings/sync"))
        m.exec(self.link_btn.mapToGlobal(self.link_btn.rect().topLeft()) - self._menu_offset(m) if self.link_btn.isVisible() else QCursor.pos())

    def _search_outputs(self, force=False):
        import time as _t
        if self._searching or (not force and _t.time() - self._found_at < 45):
            return
        self._searching = True
        from ..core.outputs import find_all

        def done(found):
            self._searching = False
            self._found, self._found_at = found, _t.time()
            if self._cast_open is not None and self._cast_open.isVisible():
                self._fill_cast(self._cast_open)

        def failed(e):
            self._searching = False
        self.ctx.run_bg(lambda: find_all(2.5), done=done, error=failed)

    def _fill_cast(self, m):
        from ..core.outputs import PeerOutput
        ctx, P = self.ctx, self.ctx.player
        link = ctx.core.link
        cur = P.output.id if P.output is not None else None
        m.clear()
        hdr = m.addAction("Play on")
        hdr.setEnabled(False)

        def pick(out):
            if out is None:
                P.set_output(None)
                ctx.toast("Playing on this computer")
                return
            ctx.toast("Connecting to %s…" % out.name)
            P.set_output(out)

        def add(icon_name, name, out, on):
            a = m.addAction(icons.icon(icon_name, ctx.pal.accent_ink if on else ctx.pal.text, 17), name, lambda: pick(out))
            a.setCheckable(True)
            a.setChecked(on)
        add("speaker", "This computer", None, cur is None)
        conn = link.connected_devices()
        if conn:
            m.addSeparator()
            m.addAction("Your devices").setEnabled(False)
            for d in conn:
                peer = link.peer_by_id(d["id"])
                if peer:
                    out = PeerOutput(dict(peer, host=d["host"], port=d["port"]), link.me())
                    add("connected", d["name"], out, cur == out.id)
        m.addSeparator()
        m.addAction("TVs and speakers").setEnabled(False)
        if P.output is not None and P.output.kind != "device" and not any(o.id == cur for o in self._found):
            add("cast", P.output.name, P.output, True)
        for o in self._found:
            add("cast", o.name, o if o.id != cur else P.output, o.id == cur)
        if self._searching:
            m.addAction("Looking on your network…").setEnabled(False)
        elif not self._found:
            a = m.addAction("None found (DLNA or Chromecast, on this network)")
            a.setEnabled(False)
        m.addSeparator()
        m.addAction(icons.icon("search", ctx.pal.text, 17), "Look again", lambda: (self._search_outputs(True), self._cast_menu()))
        if not conn:
            m.addAction(icons.icon("plus", ctx.pal.text, 17), "Pair one of your devices…", lambda: ctx.win.go("settings/sync"))

    def _cast_menu(self):
        self._search_outputs()
        m = QMenu(self)
        self._cast_open = m
        self._fill_cast(m)
        at = self.cast_btn.mapToGlobal(self.cast_btn.rect().topLeft()) - self._menu_offset(m) if self.cast_btn.isVisible() else QCursor.pos()
        m.exec(at)
        self._cast_open = None

    def _more_menu(self):
        """Everything the bar has no room to show right now."""
        P = self.ctx.player
        m = QMenu(self)
        if not self.cast_btn.isVisible():
            m.addAction(icons.icon("cast", self.ctx.pal.text, 17),
                        ("Playing on %s…" % P.output.name) if P.output is not None else "Play on…", self._cast_menu)
        if self.ctx.core.link.connected_devices() and not self.sync_btn.isVisible():
            m.addAction(icons.icon("sync", self.ctx.pal.text, 17), "Sync now with your connected devices",
                        lambda: self.ctx.win.sync_now(True, connected_only=True))
        if not self.shuffle.isVisible():
            a = m.addAction(icons.icon("shuffle", self.ctx.pal.text, 17), "Shuffle", lambda: P.set_shuffle(not P.shuffle))
            a.setCheckable(True)
            a.setChecked(P.shuffle)
            m.addAction(icons.icon("tune", self.ctx.pal.text, 17), "Shuffle style…",
                        lambda: self.shuffle_menu(self.more.mapToGlobal(self.more.rect().topLeft())))
        if not self.repeat.isVisible():
            m.addAction(icons.icon("repeatOne" if P.repeat == "one" else "repeat", self.ctx.pal.text, 17),
                        {"off": "Repeat: off", "all": "Repeat: all", "one": "Repeat: this song"}[P.repeat], P.cycle_repeat)
        if not self.back15.isVisible():
            b, f = self.seek_step()
            m.addAction(icons.icon("rewind", self.ctx.pal.text, 17), "Back %d seconds" % b, lambda: self.seek_by(-1))
            m.addAction(icons.icon("forward", self.ctx.pal.text, 17), "Forward %d seconds" % f, lambda: self.seek_by(1))
        if not self.lyrics.isVisible():
            m.addAction(icons.icon("lyrics", self.ctx.pal.text, 17), "Lyrics", lambda: self.ctx.win.show_full_lyrics())
        if not self.queue.isVisible():
            m.addAction(icons.icon("queue", self.ctx.pal.text, 17), "Up next", self.show_up_next)
        if not self.sleep.isVisible():
            m.addAction(icons.icon("moon", self.ctx.pal.text, 17), "Sleep timer…", self._sleep_menu)
        if not self.eq.isVisible():
            m.addAction(icons.icon("eq", self.ctx.pal.text, 17), "Equalizer…", lambda: self.ctx.win.show_eq())
        s = P.current
        if s and (s.podcast or s.book) and not self.speed.isVisible():
            m.addAction(icons.icon("speed", self.ctx.pal.text, 17), "Playback speed…", self._speed_menu)
        if not self.vol.isVisible():
            box = QWidget()
            bl = QHBoxLayout(box)
            bl.setContentsMargins(px(12), px(4), px(12), px(4))
            bl.addWidget(label("Volume"))
            sl = QSlider(Qt.Orientation.Horizontal)
            sl.setRange(0, 100)
            sl.setValue(int(P.volume * 100))
            sl.setMinimumWidth(px(140))
            sl.valueChanged.connect(lambda v: P.set_volume(v / 100))
            bl.addWidget(sl, 1)
            wa = QWidgetAction(m)
            wa.setDefaultWidget(box)
            m.addSeparator()
            m.addAction(wa)
        m.addSeparator()
        if self.chapters:
            m.addAction(icons.icon("chapters", self.ctx.pal.text, 17), "Chapters…",
                        lambda: self.chapter_menu(self.more.mapToGlobal(self.more.rect().topLeft())))
        if not self.grow.isVisible():
            big = self.ctx.win.dock_is_big()
            m.addAction(icons.icon("restore" if big else "maximize", self.ctx.pal.text, 17),
                        "Back to the normal player" if big else "Maximise the player", lambda: self.ctx.win.toggle_dock_max())
        m.addAction(icons.icon("chevronDown", self.ctx.pal.text, 17), "Hide the player bar", lambda: self.ctx.win.toggle_bar())
        m.exec(self.more.mapToGlobal(self.more.rect().topLeft()) - self._menu_offset(m))

    def _shuffle(self):
        self.ctx.player.set_shuffle(self.shuffle.isChecked())
        self.update_modes()
        self.ctx.toast(("Shuffle on · " + self.ctx.player.profile()["name"]) if self.shuffle.isChecked() else "Shuffle off")

    def shuffle_menu(self, pos):
        P = self.ctx.player
        m = QMenu(self)
        m.addSection("Shuffle style")
        cur = P.profile()["id"]
        for prof in all_profiles(self.ctx.state):
            a = QAction(prof["name"], m)
            a.setCheckable(True)
            a.setChecked(prof["id"] == cur)
            a.setToolTip(prof.get("note") or "")
            a.triggered.connect(lambda _=False, pid=prof["id"]: self._pick_profile(pid))
            m.addAction(a)
        m.addSeparator()
        a = QAction(icons.icon("tune", self.ctx.pal.text, 18), "Create or edit shuffle styles…", m)
        a.triggered.connect(lambda: self.ctx.win.edit_profile(None))
        m.addAction(a)
        if P.shuffle:
            a = QAction(icons.icon("refresh", self.ctx.pal.text, 18), "Reshuffle the queue", m)
            a.triggered.connect(P.reshuffle)
            m.addAction(a)
        m.exec(pos)

    def _pick_profile(self, pid):
        P = self.ctx.player
        P.set_profile(pid)
        if not P.shuffle and P.current:
            P.set_shuffle(True)
        self.ctx.toast("Shuffle style: " + P.profile()["name"])

    def _sleep_menu(self):
        P = self.ctx.player
        m = QMenu(self)
        m.addSection("Sleep timer")
        for mins in (5, 10, 15, 30, 45, 60, 90, 120):
            a = QAction("%d minutes" % mins if mins < 60 else ("%g hour%s" % (mins / 60, "" if mins == 60 else "s")), m)
            a.triggered.connect(lambda _=False, mins=mins: self._set_sleep("time", mins))
            m.addAction(a)
        a = QAction("Custom…", m)
        a.triggered.connect(self._custom_sleep)
        m.addAction(a)
        m.addSeparator()
        for mode, text in (("track", "At the end of this song"), ("queue", "At the end of the queue")):
            a = QAction(text, m)
            a.setCheckable(True)
            a.setChecked(bool(P.sleep and P.sleep["mode"] == mode))
            a.triggered.connect(lambda _=False, mode=mode: self._set_sleep(mode))
            m.addAction(a)
        if P.sleep:
            m.addSeparator()
            a = QAction("Turn off sleep timer", m)
            a.triggered.connect(lambda: self._set_sleep(None))
            m.addAction(a)
        m.exec(self.sleep.mapToGlobal(self.sleep.rect().topLeft()) - self._menu_offset(m))

    def _menu_offset(self, m):
        from PySide6.QtCore import QPoint
        return QPoint(0, m.sizeHint().height())

    def _custom_sleep(self):
        from PySide6.QtWidgets import QInputDialog
        v, ok = QInputDialog.getInt(self, "Sleep timer", "Stop playing after (minutes)", 25, 1, 600)
        if ok:
            self._set_sleep("time", v)

    def _set_sleep(self, mode, minutes=0):
        self.ctx.player.set_sleep(mode, minutes)
        if mode == "time":
            self.ctx.toast("Music will fade out and stop in %d minutes" % minutes)
        elif mode:
            self.ctx.toast("Music will stop " + ("after this song" if mode == "track" else "at the end of the queue"))
        else:
            self.ctx.toast("Sleep timer off")

    def _speed_menu(self):
        from ..audio.player import SPEEDS
        P = self.ctx.player
        m = QMenu(self)
        m.addSection("Podcast speed")
        for x in SPEEDS:
            a = QAction("%g×" % x, m)
            a.setCheckable(True)
            a.setChecked(abs(P.speed - x) < 0.01)
            a.triggered.connect(lambda _=False, x=x: P.set_speed(x))
            m.addAction(a)
        m.exec(self.speed.mapToGlobal(self.speed.rect().topLeft()) - self._menu_offset(m))

    def _mute(self):
        P = self.ctx.player
        if P.volume > 0:
            self._muted_vol = P.volume
            P.set_volume(0)
        else:
            P.set_volume(self._muted_vol or 0.8)
