"""Settings: library folders, look (themes and accents), playback, shuffle
styles, online features, sync, money saved, and about."""
import os

from PySide6.QtCore import QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QPainter
from PySide6.QtWidgets import (QCheckBox, QLabel, QColorDialog, QComboBox, QDoubleSpinBox, QFileDialog, QGridLayout,
                               QHBoxLayout, QLineEdit, QPushButton, QSlider, QSpinBox, QVBoxLayout, QWidget)

from .. import AUTHOR, VERSION
from ..core import lyrics as lyricsmod
from ..core import stats as S
from ..core.shuffle import all_profiles
from ..core.util import ago, plural, ui_path
from . import icons
from .theme import ACCENTS, THEMES, logo_pixmap
from .widgets import Card, ElidedLabel, FlowLayout, IconButton, Line, ScrollPage, ThresholdSlider, button, chip, label
from .metrics import px

SECTIONS = [("library", "Library"), ("look", "Look"), ("playback", "Playback"), ("shuffle", "Shuffle"),
            ("online", "Online"), ("sync", "Sync"), ("plugins", "Plugins"), ("money", "Money saved"), ("about", "About")]


def switch(text, checked, on):
    """An on/off switch with a label that wraps in narrow windows (clicking the words flips it too)."""
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, px(2), 0, px(2))
    h.setSpacing(px(10))
    c = QCheckBox()
    c.setChecked(bool(checked))
    c.setCursor(Qt.CursorShape.PointingHandCursor)
    c.toggled.connect(on)
    c.setAccessibleName(text)
    t = label(text, wrap=True)
    t.setCursor(Qt.CursorShape.PointingHandCursor)
    t.mousePressEvent = lambda e: c.toggle()
    h.addWidget(c, 0, Qt.AlignmentFlag.AlignTop)
    h.addWidget(t, 1)
    w.box = c
    w.setChecked = c.setChecked
    w.isChecked = c.isChecked
    return w


class ThemeCard(QPushButton):
    def __init__(self, ctx, key, selected):
        super().__init__()
        self.ctx, self.key = ctx, key
        self.setCheckable(True)
        self.setChecked(selected)
        self.setFixedSize(px(150), px(112))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(THEMES[key]["label"])
        self.setStyleSheet("QPushButton { background: transparent; border: none; }")

    def paintEvent(self, e):
        from PySide6.QtCore import QRect
        from PySide6.QtGui import QFont
        from .metrics import SCALE
        t = THEMES[self.key]
        pal = self.ctx.pal
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(SCALE, SCALE)   # drawn at 100% and scaled with the interface
        full = QRect(0, 0, round(self.width() / SCALE), round(self.height() / SCALE))
        f = QFont(self.font())
        f.setPixelSize(13)
        p.setFont(f)
        r = full.adjusted(3, 3, -3, -26)
        p.setPen(QColor(pal.accent) if self.isChecked() else QColor(t["line"]))
        p.setBrush(QColor(t["bg"]))
        p.drawRoundedRect(r, 12, 12)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t["bg2"]))
        p.drawRoundedRect(r.adjusted(1, 1, -r.width() + 38, -1), 11, 11)
        p.drawPixmap(QRect(r.left() + 6, r.top() + 8, 26, 26), logo_pixmap(pal.accent, px(26), bg=t["bg2"]))
        p.setBrush(QColor(t["surface2"]))
        for i in range(3):
            p.drawRoundedRect(r.left() + 48, r.top() + 14 + i * 16, 80 - i * 18, 8, 4, 4)
        p.setBrush(QColor(pal.accent))
        p.drawRoundedRect(r.left() + 48, r.bottom() - 18, 26, 9, 4, 4)
        p.setPen(QColor(pal.accent_ink if self.isChecked() else pal.text))
        p.drawText(full.adjusted(0, full.height() - 22, 0, 0), int(Qt.AlignmentFlag.AlignHCenter), t["label"])


class Swatch(QPushButton):
    def __init__(self, color, selected, tip):
        super().__init__()
        self.color = color
        self.setCheckable(True)
        self.setChecked(selected)
        self.setFixedSize(px(40), px(40))
        self.setToolTip(tip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet("QPushButton { background: transparent; border: none; }")

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.isChecked():
            from PySide6.QtGui import QPen
            p.setPen(QPen(QColor(self.color), max(1, px(2))))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(self.rect().adjusted(px(2), px(2), -px(2), -px(2)))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self.color))
        p.drawEllipse(self.rect().adjusted(px(7), px(7), -px(7), -px(7)))


class SettingsPage(ScrollPage):
    def __init__(self, ctx, arg=None):
        super().__init__()
        self.ctx = ctx
        self.anchor = arg
        self.anchors = {}
        self.build()

    def section(self, key, title):
        # (the tab above already names the part you're in, so the card goes straight under it)
        self.lay.addSpacing(px(6))
        c = Card()
        c.setAccessibleName(title)
        self.anchors[key] = c
        self.lay.addWidget(c)
        return c.lay

    def build(self):
        S_ = self.ctx.settings
        self.lay.addWidget(label("Settings", "PageTitle"))
        # One part of the settings at a time: the row of tabs picks which (it used to be one long page
        # with everything on it). The part you were on last opens next time.
        keys = dict(SECTIONS)
        key = self.anchor if self.anchor in keys else (S_.get("settingsTab") if S_.get("settingsTab") in keys else "library")
        self.current = key
        if S_.get("settingsTab") != key:
            S_["settingsTab"] = key
        tabs = FlowLayout(None, 8)
        tabs.setSpacing(px(4))
        for k, t in SECTIONS:
            b = chip(t, k == key)
            b.clicked.connect(lambda _=False, k=k, b=b: (b.setChecked(True), self._open(k)))
            b.setAccessibleName("Settings: " + t)
            tabs.addWidget(b)
        tabs.addStretch(1)
        tw = QWidget()
        tw.setObjectName("SettingsTabs")
        tw.setLayout(tabs)
        self.lay.addWidget(tw)
        getattr(self, "_sec_" + key)()
        self.lay.addStretch(1)

    def _open(self, key):
        if key == self.current:
            return
        self.ctx.settings.save(settingsTab=key)
        QTimer.singleShot(0, lambda: self.ctx.win.go("settings/" + key, push=False))

    def _sec_library(self):
        ctx, S_ = self.ctx, self.ctx.settings
        # ---- library ----
        lay = self.section("library", "Library")
        lay.addWidget(label("Music folders. Everything inside them — subfolders included — is in your library, and the "
                            "Folders list in the sidebar mirrors how they’re organised.", muted=True, wrap=True))
        for r in S_.get("roots") or []:
            row = QHBoxLayout()
            ic = label("")
            ic.setPixmap(icons.pixmap("folder", ctx.pal.muted, 18))
            row.addWidget(ic)
            row.addWidget(label(r, wrap=True, sel=True), 1)
            row.addWidget(IconButton(ctx, "close", "Remove from library", 16, lambda _=False, r=r: self.remove_root(r)))
            lay.addLayout(row)
        btns = FlowLayout(None, 8)
        btns.addWidget(button("Add folder…", "primary", "plus", ctx, self.add_root))
        btns.addWidget(button("Scan for changes", None, "refresh", ctx, lambda: ctx.rescan()))
        btns.addWidget(button("Re-read all tags", "ghost", on=lambda: ctx.rescan(full=True)))
        btns.addStretch(1)
        lay.addLayout(btns)
        lay.addWidget(label("%s · %s · %s in podcast folders" % (plural(len(ctx.L.songs), "song"),
                                                                plural(len({s.albumKey for s in ctx.L.songs}), "album"),
                                                                plural(len(ctx.L.podcasts), "episode")), faint=True))
        lay.addWidget(Line())
        lay.addWidget(switch("Scan for new music when MuZiqMD starts", S_.get("scanOnStart", True),
                             lambda v: S_.save(scanOnStart=v)))
        lay.addWidget(switch("Use folder names for songs without tags (Artist/Album/Song)", S_.get("guessFromFolders", True),
                             self._guess))
        lay.addWidget(switch("Play the sound of video files too (mkv, mp4, avi, mov, webm…)", S_.get("videoFiles", True),
                             lambda v: (S_.save(videoFiles=v), ctx.rescan())))
        lay.addWidget(Line())
        lay.addWidget(label("Podcasts and audiobooks", "SubTitle"))
        lay.addWidget(label("Files in these folders are episodes or book chapters: they play in order, have speed "
                            "control, pick up where you left off and stay out of your music stats. .m4b files and the "
                            "genres “Podcast” / “Audiobook” are recognised by themselves.", muted=True, wrap=True))
        for kind, key in (("Podcasts", "podcastRoots"), ("Audiobooks", "audiobookRoots")):
            for r in S_.get(key) or []:
                row = QHBoxLayout()
                ic = label("")
                ic.setPixmap(icons.pixmap("podcast" if key == "podcastRoots" else "book", ctx.pal.muted, 18))
                row.addWidget(ic)
                row.addWidget(label(r, wrap=True), 1)
                row.addWidget(IconButton(ctx, "close", "Remove", 16, lambda _=False, r=r, k=key: self._pod_root(r, False, k)))
                lay.addLayout(row)
        prow = FlowLayout(None, 8)
        prow.addWidget(button("Mark a folder as podcasts…", "ghost", "podcast", ctx, lambda: self._pod_root(None, True)))
        prow.addWidget(button("Mark a folder as audiobooks…", "ghost", "book", ctx,
                              lambda: self._pod_root(None, True, "audiobookRoots")))
        lay.addLayout(prow)
        lay.addWidget(Line())
        lay.addWidget(label("Listen to the music (tempo, key, melody)", "SubTitle"))
        an = ctx.core.analysis
        left = len(an.todo(ctx.L.songs))
        lay.addWidget(label("Works out each song’s BPM, musical key and melody from the audio itself — for SmartDJ’s "
                            "tempo and melody stations and the BPM column. Songs that already have a BPM tag keep it. "
                            "Takes a while for a big library; you can keep listening meanwhile.", muted=True, wrap=True))
        self.an_status = label("%s analysed · %s to go" % (plural(len(ctx.L.songs) - left, "song"), left)
                               if ctx.L.songs else "", faint=True, wrap=True)
        lay.addWidget(self.an_status)
        arow = FlowLayout(None, 8)
        if getattr(ctx, "analysis_job", None):
            arow.addWidget(button("Stop analysing", "danger", on=lambda: (ctx.stop_analysis(), ctx.go("settings/library"))))
        else:
            arow.addWidget(button("Analyse songs (scan BPM and key)", "primary", "speed", ctx,
                                  lambda: (ctx.start_analysis(), ctx.go("settings/library"))))
            arow.addWidget(button("Re-analyse everything", "ghost", on=lambda: (ctx.start_analysis(redo=True),
                                                                               ctx.go("settings/library"))))
        arow.addWidget(button("Index lyrics for SmartDJ", "ghost", "lyrics", ctx, lambda: ctx.build_lyrics_index()))
        lay.addLayout(arow)
        lay.addWidget(Line())
        lay.addWidget(label("Moods", "SubTitle"))
        lay.addWidget(label("The moods offered when you edit a song (and found for songs online). Click ✕ to remove one "
                            "you don’t want — built-in ones too; songs already tagged with it keep it. Add your own below.",
                            muted=True, wrap=True))
        from ..core.online import MOODS
        from .widgets import chip
        self.mood_flow = FlowLayout(None, 6)
        hidden = {m.lower() for m in S_.get("hiddenMoods") or []}
        for m in MOODS:
            if m.lower() in hidden:
                continue
            c = chip(m + "  ✕")
            c.setCheckable(False)
            c.setToolTip("Built in — click to remove it from the list")
            c.clicked.connect(lambda _=False, m=m: self._remove_mood(m))
            self.mood_flow.addWidget(c)
        for m in S_.get("customMoods") or []:
            c = chip(m + "  ✕", True)
            c.setToolTip("Your mood — click to remove it from the list")
            c.clicked.connect(lambda _=False, m=m: self._remove_mood(m))
            self.mood_flow.addWidget(c)
        lay.addLayout(self.mood_flow)
        if hidden:
            lay.addWidget(button("Bring back the %d built-in mood%s you removed" % (len(hidden), "" if len(hidden) == 1 else "s"),
                                 "ghost", "refresh", ctx, self._restore_moods), 0, Qt.AlignmentFlag.AlignLeft)
        self.mood_in = QLineEdit()
        self.mood_in.setPlaceholderText("New mood, e.g. Rainy Sunday")
        self.mood_in.setMaximumWidth(px(320))
        self.mood_in.returnPressed.connect(self._add_mood)
        mrow = FlowLayout(None, 8)
        mrow.addWidget(self.mood_in)
        mrow.addWidget(button("Add mood", None, "plus", ctx, self._add_mood))
        lay.addLayout(mrow)

    def _sec_look(self):
        ctx, S_ = self.ctx, self.ctx.settings
        # ---- look ----
        lay = self.section("look", "Look")
        lay.addWidget(label("Theme", "SubTitle"))
        row = FlowLayout(None, 8)
        row.setSpacing(px(10))
        for k in THEMES:
            c = ThemeCard(ctx, k, S_.get("theme", "dark") == k)
            c.clicked.connect(lambda _=False, k=k: self.set_look(theme=k))
            row.addWidget(c)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addWidget(label("Accent colour — the willow’s leaves and the notes in the app icon follow it", "SubTitle",
                            wrap=True))
        row = FlowLayout(None, 8)
        row.setSpacing(px(4))
        for k, (name, col) in ACCENTS.items():
            sw = Swatch(col, S_.get("accent") == k, name)
            sw.clicked.connect(lambda _=False, k=k: self.set_look(accent=k))
            row.addWidget(sw)
        custom = Swatch(S_.get("customAccent") or "#ff4fa3", S_.get("accent") == "custom", "Custom")
        custom.clicked.connect(self.pick_custom)
        row.addWidget(custom)
        row.addWidget(button("Custom…", "link", on=self.pick_custom))
        row.addStretch(1)
        lay.addLayout(row)
        lay.addWidget(Line())
        lay.addWidget(label("Lists and visualiser", "SubTitle"))
        lay.addWidget(switch("Small album covers in song lists", S_.get("thumbs", True) is not False,
                             lambda v: (S_.save(thumbs=v), QTimer.singleShot(0, lambda: ctx.win.retheme("settings/look")))))
        lay.addWidget(switch("Lists follow the song that’s playing", S_.get("followPlaying", True) is not False,
                             lambda v: S_.save(followPlaying=v)))
        lay.addWidget(switch("Visualiser — a strip on top of the player, and on Now playing (double-click it for full "
                             "screen)", S_.get("visualizer", True) is not False, lambda v: ctx.win.set_visualizer(v)))
        lay.addWidget(switch("Show the whole song’s waveform in the seek bar", S_.get("waveformSeek", True) is not False,
                             lambda v: (S_.save(waveformSeek=v), ctx.player.track_changed.emit())))
        lay.addWidget(switch("Lyrics beside the page (it steps aside on Now playing and in narrow windows)",
                             S_.get("lyricsPanel", True) is not False,
                             lambda v: (S_.save(lyricsPanel=v), ctx.win._apply_lyrics())))
        vs = QComboBox()
        from .visualizer import STYLES
        for k, name in STYLES.items():
            vs.addItem(name, k)
        vs.setCurrentIndex(max(0, vs.findData(S_.get("vizStyle") or "bars")))
        vs.currentIndexChanged.connect(lambda: S_.save(vizStyle=vs.currentData()))
        vrow = FlowLayout(None, 8)
        vrow.addWidget(label("Style"))
        vrow.addWidget(vs)
        lay.addLayout(vrow)
        lay.addWidget(Line())
        lay.addWidget(label("Interface size", "SubTitle"))
        from . import metrics
        size = QComboBox()
        auto = getattr(__import__("PySide6.QtWidgets", fromlist=["QApplication"]).QApplication.instance(), "_muz_auto", 1.0)
        size.addItem("Automatic — follows your desktop’s text size (%d%%)" % round(auto * 100), "auto")
        for v in metrics.STEPS:
            size.addItem("%d%%" % round(v * 100), v)
        cur_scale = S_.get("uiScale") or "auto"
        size.setCurrentIndex(max(0, size.findData(cur_scale)) if cur_scale == "auto" else
                             min(range(1, size.count()), key=lambda i: abs(size.itemData(i) - float(cur_scale))))
        size.currentIndexChanged.connect(lambda: self._set_scale(size.currentData()))
        lay.addWidget(size, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(label("Ctrl + and Ctrl − change it from anywhere; Ctrl 0 goes back to automatic.", faint=True,
                            wrap=True))
        lay.addWidget(Line())
        lay.addWidget(label("Layout", "SubTitle"))
        lay.addWidget(label("Drag the lines between the sidebar, the page and the lyrics to resize them — all the way "
                            "across if you like. A section squeezed too small hides and leaves a small tab on the edge to "
                            "bring it back. Double-click a line to reset it. The player keeps its size; its maximise "
                            "button (Ctrl+M) makes it fill the window.", muted=True, wrap=True))
        fill = QComboBox()
        for v in (60, 70, 75, 80, 85, 90, 95):
            fill.addItem("Past %d%% of the window" % v, v)
        fill.addItem("Never", 100)
        fill.setCurrentIndex(max(0, fill.findData(int(S_.get("fillAt") or 85))))
        fill.currentIndexChanged.connect(lambda: S_.save(fillAt=fill.currentData()))
        frow = FlowLayout(None, 8)
        frow.addWidget(label("A section dragged this far fills the window"))
        frow.addWidget(fill)
        lay.addLayout(frow)
        start = QComboBox()
        start.addItem("Now playing", "now")
        start.addItem("Where I left off", "last")
        start.setCurrentIndex(max(0, start.findData(S_.get("startPage") or "now")))
        start.currentIndexChanged.connect(lambda: S_.save(startPage=start.currentData()))
        srow = FlowLayout(None, 8)
        srow.addWidget(label("Open the app on"))
        srow.addWidget(start)
        lay.addLayout(srow)
        lrow = FlowLayout(None, 8)
        lrow.addWidget(button("Arrange sidebar…", None, "arrange", ctx, lambda: ctx.win.sidebar.arrange()))
        lrow.addWidget(button("Show or hide sidebar", "ghost", "sidebar", ctx, lambda: ctx.win.toggle_sidebar()))
        lrow.addWidget(button("Show or hide player", "ghost", "panelBottom", ctx, lambda: ctx.win.toggle_bar()))
        lrow.addWidget(button("Show or hide lyrics", "ghost", "lyrics", ctx, lambda: ctx.win.toggle_lyrics_panel()))
        lrow.addWidget(button("Reset layout", "ghost", on=self._reset_layout))
        lay.addLayout(lrow)

    def _sec_playback(self):
        ctx, S_ = self.ctx, self.ctx.settings
        # ---- playback ----
        lay = self.section("playback", "Playback")
        cf = float(S_.get("crossfade") or 0)
        self.cf_label = label("", muted=True)
        sl = QSlider(Qt.Orientation.Horizontal)
        sl.setRange(0, 12)
        sl.setValue(int(round(cf)))
        sl.setMaximumWidth(px(360))

        def cf_text(v):
            self.cf_label.setText("Gapless — each song flows straight into the next, with no gap and no fade" if v == 0 else
                                  "Crossfade: %d second%s" % (v, "" if v == 1 else "s"))
        cf_text(int(round(cf)))
        sl.valueChanged.connect(lambda v: (cf_text(v), S_.save(crossfade=v), ctx.player.apply_audio_settings()))
        lay.addWidget(label("Transitions", "SubTitle"))
        lay.addWidget(sl)
        lay.addWidget(self.cf_label)
        lay.addWidget(switch("Keep albums gapless (no crossfade between consecutive tracks of one album)",
                             S_.get("smartCrossfade", True),
                             lambda v: (S_.save(smartCrossfade=v), ctx.player.apply_audio_settings())))
        row = FlowLayout(None, 8)
        row.addWidget(button("Equalizer…", None, "eq", ctx, lambda: ctx.win.show_eq()))
        out_lbl = label("Sound goes to the system’s default output: " + (ctx.engine.state().get("device") or "default"), faint=True)
        out_lbl.setToolTip("Change it in your system’s sound settings; MuZiqMD follows it, even mid-song.")
        row.addWidget(out_lbl)

        def dev_changed(name, w=out_lbl):
            try:
                w.setText("Sound goes to the system’s default output: " + (name or "default"))
            except RuntimeError:
                pass
        ctx.engine.device_changed.connect(dev_changed)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addWidget(Line())
        lay.addWidget(label("Automatic volume", "SubTitle"))
        duck = ctx.duck

        def other_level():
            if duck.thread is None:
                return None
            duck.calibrate()
            v = duck.other_seen
            return (20 * __import__("math").log10(v) if v > 1e-5 else -120.0), duck.other > 0.0

        lay.addWidget(switch("Lower the music while other apps make sound — games, videos in the browser, calls, "
                             "ringtones and notifications", S_.get("autoDuck") is True,
                             lambda v: (S_.save(autoDuck=v), duck.apply_settings(),
                                        QTimer.singleShot(400, lambda: ctx.go("settings/playback")))))
        if S_.get("autoDuck") is True:
            odb = float(S_.get("duckOtherDb") if S_.get("duckOtherDb") is not None else -30)
            otxt = label("", muted=True)

            def other_txt(v):
                otxt.setText("Other apps count when they’re louder than %d dB (the line). The bar shows the loudest "
                             "one right now." % v)
            other_txt(odb)
            osl = ThresholdSlider(ctx, -60, -10, odb, other_level, "Other apps count when louder than")
            osl.valueChanged.connect(lambda v: (other_txt(v), S_.save(duckOtherDb=v)))
            lay.addWidget(osl)
            lay.addWidget(otxt)

        def voice_switch(v):
            if v and not S_.get("duckVoiceAsked"):
                if not ctx.confirm("Listen for voices?",
                                   "To hear when someone talks to you, MuZiqMD listens to your microphone while music "
                                   "plays, and while this page shows its level.\n\nIt only measures how loud voices "
                                   "are around you: the sound is never recorded, saved or sent anywhere.\n\n"
                                   + ("Windows shows the microphone in use in the taskbar while it listens. "
                                      if os.name == "nt" else
                                      "Your desktop may show that the microphone is in use while it listens. ")
                                   + "On a laptop running on battery, listening all the time uses a little more power.",
                                   ok="Listen for voices"):
                    QTimer.singleShot(0, lambda: ctx.go("settings/playback"))
                    return
                S_.save(duckVoiceAsked=True)
            S_.save(duckVoice=v)
            duck.apply_settings()
            QTimer.singleShot(400, lambda: ctx.go("settings/playback"))

        lay.addWidget(switch("Lower the music when someone talks to you (listens to the microphone while music "
                             "plays; nothing is recorded)", S_.get("duckVoice") is True, voice_switch))
        if S_.get("duckVoice") is True:
            vdb = float(S_.get("duckVoiceDb") if S_.get("duckVoiceDb") is not None else -45)
            vtxt = label("", muted=True, wrap=True)

            def voice_txt(v):
                vtxt.setText("Voices count when they’re louder than %d dB (the line). Talk the way people talk to "
                             "you, and set the line just under where the bar reaches; the white mark is the loudest "
                             "moment." % v)
            voice_txt(vdb)

            def voice_level():
                duck.calibrate()
                got = duck.voice_level()
                return None if got is None else (got[0], got[2])
            vsl = ThresholdSlider(ctx, -70, -15, vdb, voice_level, "Voices count when louder than")
            vsl.valueChanged.connect(lambda v: (voice_txt(v), S_.save(duckVoiceDb=v), duck.apply_settings()))
            lay.addWidget(vsl)
            lay.addWidget(vtxt)
        dl = QSlider(Qt.Orientation.Horizontal)
        dl.setRange(5, 90)
        dl.setValue(int(round(float(S_.get("duckLevel") or 0.35) * 100)))
        dl.setMaximumWidth(px(360))
        dlab = label("", muted=True)
        dlab.setText("Turn the music down to %d%% of its volume" % dl.value())
        dl.valueChanged.connect(lambda v: (dlab.setText("Turn the music down to %d%% of its volume" % v),
                                           S_.save(duckLevel=v / 100)))
        lay.addWidget(dl)
        lay.addWidget(dlab)
        bits = []
        if duck.error:
            bits.append(duck.error)
        elif duck.thread:
            bits.append("Other apps: listening through " + duck.backend)
            if duck.ignored:
                bits.append("not counted, because they play MuZiqMD’s own music back: " + ", ".join(duck.ignored[:4]))
        if duck.voice is not None:
            if duck.voice.error:
                bits.append(duck.voice.error)
            elif duck.voice.device:
                bits.append("Voices: " + duck.voice.device)
        st = "; ".join(bits)
        if st:
            lay.addWidget(label(st, error=bool(duck.error or (duck.voice and duck.voice.error)),
                                faint=not (duck.error or (duck.voice and duck.voice.error)), wrap=True))
        lay.addWidget(Line())
        lay.addWidget(label("Podcasts and audiobooks", "SubTitle"))
        lay.addWidget(switch("Podcasts: resume where you left off", S_.get("resumePodcasts", True),
                             lambda v: S_.save(resumePodcasts=v)))
        lay.addWidget(switch("Audiobooks: resume where you left off", S_.get("resumeBooks", True),
                             lambda v: S_.save(resumeBooks=v)))
        drow = QHBoxLayout()
        drow.setSpacing(px(8))
        drow.addWidget(label("Downloaded episodes go to", muted=True))
        dl = ElidedLabel(os.path.join(ctx.core.podcasts.root(), "podcasts"))
        dl.setToolTip(dl.text_full())
        drow.addWidget(dl, 1)
        drow.addWidget(button("Change…", "ghost", "folder", ctx, self._pick_download_dir))
        if S_.get("downloadDir"):
            drow.addWidget(button("Use the default", "link", on=lambda: self._set_download_dir("")))
        lay.addLayout(drow)
        step = QComboBox()
        for n in (5, 10, 15, 30, 60):
            step.addItem("%d seconds" % n, n)
        step.setCurrentIndex(max(0, step.findData(int(S_.get("seekStep") or 10))))
        step.currentIndexChanged.connect(lambda: S_.save(seekStep=step.currentData()))
        srow = FlowLayout(None, 8)
        srow.addWidget(label("Seek buttons and ←/→ over the player jump"))
        srow.addWidget(step)
        srow.addWidget(label("in music (podcasts and books: 15 back, 30 forward).", faint=True))
        lay.addLayout(srow)

    def _sec_shuffle(self):
        ctx, S_ = self.ctx, self.ctx.settings
        # ---- shuffle ----
        lay = self.section("shuffle", "Shuffle")
        lay.addWidget(label("True shuffle plays every song once in a random order. Shuffle styles let you decide how often "
                            "artists, albums, genres, moods and decades come back, spread them apart or keep them "
                            "together, and favour or leave out songs. Right-click the shuffle button to switch.",
                            muted=True, wrap=True))
        combo = QComboBox()
        profs = all_profiles(ctx.state)
        for p in profs:
            combo.addItem(p["name"], p["id"])
        combo.setCurrentIndex(max(0, combo.findData(S_.get("shuffleProfile", "true"))))
        combo.currentIndexChanged.connect(lambda: ctx.player.set_profile(combo.currentData()))
        row = FlowLayout(None, 8)
        row.addWidget(label("Shuffle style"))
        row.addWidget(combo)
        row.addStretch(1)
        lay.addLayout(row)
        for p in profs:
            if p.get("builtin"):
                continue
            r = QHBoxLayout()
            r.addWidget(label(p["name"]), 1)
            r.addWidget(button("Edit", "link", on=lambda _=False, p=p: ctx.win.edit_profile(p)))
            lay.addLayout(r)
        lay.addWidget(button("New shuffle style…", None, "tune", ctx, lambda: ctx.win.edit_profile(None)), 0,
                      Qt.AlignmentFlag.AlignLeft)

    def _sec_online(self):
        ctx, S_ = self.ctx, self.ctx.settings
        # ---- online ----
        lay = self.section("online", "Online")
        lay.addWidget(label("Free services, no account needed: album art from iTunes and Deezer, lyrics from LRCLIB, "
                            "moods from MusicBrainz. Downloads run quietly in the background.", muted=True, wrap=True))
        lay.addWidget(switch("Download missing album art", S_.get("autoArt", True), lambda v: S_.save(autoArt=v)))
        lay.addWidget(switch("Download lyrics for songs that don’t have them", S_.get("autoLyrics", True),
                             lambda v: S_.save(autoLyrics=v)))
        lay.addWidget(switch("Find moods for songs without one (you can always edit them)", S_.get("autoMoods", True),
                             lambda v: S_.save(autoMoods=v)))
        lay.addWidget(switch("SmartDJ: look up related artists", S_.get("onlineDj", True), lambda v: S_.save(onlineDj=v)))
        row = FlowLayout(None, 8)
        row.addWidget(button("Find missing art, lyrics and moods now", None, "download", ctx, ctx.start_autofetch))
        self.af = label(ctx.core.autofetch_status, faint=True)
        ctx.bridge.autofetch.connect(self.af.setText)
        row.addWidget(self.af)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addWidget(Line())
        lay.addWidget(label("Lyrics sources, in the order they’re tried", "SubTitle"))
        lay.addWidget(label("Drag a source (or use its arrows) to change the order. Untick one to skip it.",
                            muted=True, wrap=True))
        from .lyricsources import SourceList
        self.lyr_list = SourceList(ctx)
        lay.addWidget(self.lyr_list)
        lay.addWidget(button("Add a lyrics source", "ghost", "plus", ctx, self.lyr_list.add,
                             tip="A folder of .lrc / .txt files, or a website that has lyrics"), 0, Qt.AlignmentFlag.AlignLeft)
        grid = QGridLayout()
        mx = QLineEdit(S_.get("musixmatchKey") or "")
        mx.setPlaceholderText("Musixmatch API key (optional)")
        mx.editingFinished.connect(lambda: S_.save(musixmatchKey=mx.text().strip()))
        lf = QLineEdit(S_.get("lastfmKey") or "")
        lf.setPlaceholderText("Last.fm API key (optional, better moods)")
        lf.editingFinished.connect(lambda: S_.save(lastfmKey=lf.text().strip()))
        grid.addWidget(label("Musixmatch"), 0, 0)
        grid.addWidget(mx, 0, 1)
        grid.addWidget(label("Last.fm"), 1, 0)
        grid.addWidget(lf, 1, 1)
        lay.addLayout(grid)

    def _sec_sync(self):
        ctx, S_ = self.ctx, self.ctx.settings
        # ---- sync ----
        lay = self.section("sync", "Sync")
        lay.addWidget(label("Play history, favourites, ratings, playlists, edits, moods, shuffle styles, podcast "
                            "subscriptions and progress, and song analysis are shared between your devices on the same "
                            "network. Nothing goes through the internet.",
                            muted=True, wrap=True))
        row = FlowLayout(None, 8)
        row.addWidget(label("This computer’s name"))
        name = QLineEdit(ctx.core.device.name)
        name.setMaximumWidth(px(260))
        name.editingFinished.connect(lambda: self._rename(name.text()))
        row.addWidget(name)
        row.addStretch(1)
        lay.addLayout(row)
        srv = ctx.core.sync_server
        if srv:
            st = srv.status()
            lay.addWidget(switch("Let my phone and other devices sync with this computer", st["enabled"],
                                 lambda v: (srv.configure(enabled=v), ctx.go("settings/sync"))))
            if st["enabled"]:
                box = Card("Tile")
                box.lay.addWidget(label("On your other device (phone or computer): Settings → Sync → Add a device, then enter. "
                                        "Pairing one way pairs both ways.", muted=True, wrap=True))
                box.lay.addWidget(label("Address  %s    Port  %d" % (", ".join(st["addresses"]) or "this computer’s IP",
                                                                    st["port"]), "SubTitle"))
                code = label("Pairing code  " + " ".join(st["code"]), "Big")
                code.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                box.lay.addWidget(code)
                if st["error"]:
                    e = label(st["error"])
                    e.setProperty("error", True)
                    box.lay.addWidget(e)
                box.lay.addWidget(button("New pairing code", "link", on=lambda: (srv.configure(regenerate=True),
                                                                                 ctx.go("settings/sync"))), 0,
                                  Qt.AlignmentFlag.AlignLeft)
                lay.addWidget(box)
        lay.addWidget(label("Your devices", "SubTitle"))
        lay.addWidget(label("While a device is on the same network with MuZiqMD open, it shows as connected (green, also on the "
                            "player bar): you can play on it, and it can play from here without the files.", muted=True, wrap=True))
        on_ids = {d["id"] for d in ctx.core.link.connected_devices()}
        for peer in S_.get("peers") or []:
            r = QHBoxLayout()
            on = peer.get("id") in on_ids
            dot = QLabel()
            dot.setPixmap(icons.icon("connected", ctx.pal.ok if on else ctx.pal.faint, 16).pixmap(px(16), px(16)))
            dot.setToolTip("Connected" if on else "Not connected right now")
            r.addWidget(dot)
            r.addWidget(label("%s  (%s:%s)%s" % (peer.get("name") or peer["host"], peer["host"], peer.get("port") or 47800,
                                                 "  — connected" if on else "")), 1)
            r.addWidget(label(("Error: " + peer["error"]) if peer.get("error") else "Synced " + ago(peer.get("last")), faint=True))
            r.addWidget(IconButton(ctx, "close", "Forget this device", 16, lambda _=False, p=peer: self._forget(p)))
            lay.addLayout(r)
        row = FlowLayout(None, 8)
        row.addWidget(button("Sync now", "primary", "sync", ctx, lambda: ctx.win.sync_now(True)))
        row.addWidget(button("Play on…", None, "cast", ctx, lambda: ctx.win.bar._cast_menu() if getattr(ctx.win, "bar", None) else None))
        row.addWidget(button("Add a device…", None, "plus", ctx, lambda: ctx.win.add_peer()))
        row.addStretch(1)
        lay.addLayout(row)
        lay.addWidget(switch("Sync automatically every %d minutes" % int(S_.get("syncEvery") or 15), S_.get("autoSync", True),
                             lambda v: S_.save(autoSync=v)))

    def _sec_money(self):
        S_ = self.ctx.settings
        # ---- money ----
        lay = self.section("money", "Money saved")
        lay.addWidget(label("Compares your listening with what a streaming subscription would cost, counting each month "
                            "you listened.", muted=True, wrap=True))
        row = FlowLayout(None, 8)
        cur = QComboBox()
        for c in ("GBP", "USD"):
            cur.addItem({"GBP": "£ Pound", "USD": "$ Dollar"}[c], c)
        cur.setCurrentIndex(max(0, cur.findData(S_.get("currency") or "USD")))
        svc = QComboBox()

        def fill_svc():
            svc.blockSignals(True)
            svc.clear()
            for k, (n, pr) in S.SERVICES[cur.currentData()].items():
                svc.addItem("%s (%s%.2f/month)" % (n, S.CURRENCY_SIGN[cur.currentData()], pr), k)
            svc.setCurrentIndex(max(0, svc.findData(S_.get("service") or "spotify")))
            svc.blockSignals(False)
        fill_svc()
        cur.currentIndexChanged.connect(lambda: (S_.save(currency=cur.currentData()), fill_svc()))
        svc.currentIndexChanged.connect(lambda: S_.save(service=svc.currentData()))
        price = QDoubleSpinBox()
        price.setRange(0, 100)
        price.setDecimals(2)
        price.setSpecialValueText("Use the service’s price")
        price.setValue(float(S_.get("price") or 0))
        price.valueChanged.connect(lambda v: S_.save(price=v or None))
        row.addWidget(cur)
        row.addWidget(svc)
        row.addWidget(label("Your price"))
        row.addWidget(price)
        row.addStretch(1)
        lay.addLayout(row)

    def _sec_plugins(self):
        from ..plugins.gui import plugins_section
        plugins_section(self.ctx, self.section("plugins", "Plugins"))

    def _sec_about(self):
        ctx = self.ctx
        # ---- about ----
        lay = self.section("about", "About")
        row = QHBoxLayout()
        lg = label("")
        lg.setPixmap(logo_pixmap(ctx.pal.accent, px(84), bg=ctx.pal.surface))
        row.addWidget(lg)
        info = QVBoxLayout()
        info.addWidget(label("MuZiqMD", "PageTitle"))
        info.addWidget(label("Version %s" % VERSION, muted=True))
        from ..core import update as upd
        arow = QHBoxLayout()
        arow.setSpacing(px(10))
        arow.addWidget(label("Author: " + AUTHOR, "SubTitle"))
        gh = button("github.com/cod-ME/MuZiqMD", "link", "github", ctx, lambda: QDesktopServices.openUrl(QUrl(upd.PAGE)),
                    tip="MuZiqMD on GitHub: the source, releases and issues")
        arow.addWidget(gh)
        arow.addStretch(1)
        info.addLayout(arow)
        from .dialogs import changelog_dialog, crash_reports_dialog, update_dialog
        from ..core import crashlog
        links = QHBoxLayout()
        links.setSpacing(px(8))
        links.addWidget(button("Check for updates", None, "update", ctx, lambda: update_dialog(ctx)))
        links.addWidget(button("View change log", "ghost", "info", ctx, lambda: changelog_dialog(ctx)))
        n = len(crashlog.reports())
        links.addWidget(button("Crash reports" + (" (%d)" % n if n else ""), "ghost", "warning", ctx,
                               lambda: crash_reports_dialog(ctx)))
        links.addStretch(1)
        info.addLayout(links)
        row.addLayout(info, 1)
        lay.addLayout(row)
        lay.addWidget(switch("Check for updates when MuZiqMD starts (says something only when there’s a new version)",
                             ctx.settings.get("updateCheck", True) is not False,
                             lambda v: ctx.settings.save(updateCheck=bool(v))))
        lay.addWidget(switch("Update by itself: download new versions in the background and install them when MuZiqMD "
                             "closes (used from the next start). Plugins from the catalogue update too.",
                             bool(ctx.settings.get("autoUpdate")), lambda v: ctx.settings.save(autoUpdate=bool(v))))
        if not upd.can_install():
            lay.addWidget(label("This copy of MuZiqMD can’t replace itself (a package manager installed it, or it runs "
                                "from the source), so it tells you about new versions instead.", faint=True, wrap=True))
        lay.addWidget(label("A local music player: your files, your history, synced between your own devices.",
                            muted=True, wrap=True))
        grid = QGridLayout()
        grid.addWidget(label("Settings and history", faint=True), 0, 0)
        grid.addWidget(button("Open", "link", on=lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(ctx.core.cfg)),
                              tip=ctx.core.cfg), 0, 1)
        grid.addWidget(label("Downloaded episodes", faint=True), 1, 0)
        grid.addWidget(button("Open", "link", on=lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(ctx.core.data)),
                              tip=ctx.core.data), 1, 1)
        grid.addWidget(label("Device", faint=True), 2, 0)
        grid.addWidget(label("%s (%s)" % (ctx.core.device.name, ctx.core.device.id[:6])), 2, 1)
        grid.setColumnStretch(2, 1)
        lay.addLayout(grid)
        lay.addWidget(label("Keyboard: Space play/pause · Ctrl+→/← next/previous · ←/→ seek and ↑/↓ volume with the mouse "
                            "over the player · Ctrl+F search · Ctrl+L full-screen lyrics · Ctrl+Shift+L lyrics panel · "
                            "Ctrl+Shift+V full-screen visualiser · Ctrl+Shift+M maximise the visualiser · Ctrl+M maximise the player · Ctrl+U up next · Alt+← or Backspace back · "
                            "Ctrl+B sidebar · Ctrl+J player · Ctrl+Shift+F just the page · Ctrl +/−/0 interface size · "
                            "F11 full screen", faint=True, wrap=True))
        lay.addWidget(label("MuZiqMD is free software under the GNU GPL, version 3 or later. Font: Fira Code (SIL Open "
                            "Font License). Audio decoding by FFmpeg (LGPL) via PyAV; interface by Qt (LGPL) via PySide6.",
                            faint=True, wrap=True))

    # ---- actions ----
    def _set_scale(self, v):
        if (self.ctx.settings.get("uiScale") or "auto") == v:
            return
        self.ctx.settings.save(uiScale=v)
        QTimer.singleShot(0, lambda: self.ctx.win.retheme("settings/look"))

    def _reset_layout(self):
        self.ctx.settings.save(layout={}, navOrder=None, navHidden=[])
        QTimer.singleShot(0, lambda: self.ctx.win.retheme("settings/look"))
        self.ctx.toast("Layout reset")

    def _add_mood(self):
        name = self.mood_in.text().strip()
        if not name:
            return
        from ..core.online import all_moods
        if name.lower() in {m.lower() for m in all_moods(self.ctx.settings)}:
            self.ctx.toast("“%s” is already a mood" % name)
            return
        self.ctx.settings.save(customMoods=list(self.ctx.settings.get("customMoods") or []) + [name])
        QTimer.singleShot(0, lambda: self.ctx.win.go("settings/library", push=False))
        self.ctx.toast("Added the mood “%s”" % name)

    def _remove_mood(self, m):
        from ..core import online
        mine = [x for x in (self.ctx.settings.get("customMoods") or []) if x != m]
        hidden = list(self.ctx.settings.get("hiddenMoods") or [])
        if m in online.MOODS and m not in hidden:
            hidden.append(m)
        self.ctx.settings.save(customMoods=mine, hiddenMoods=hidden)
        online.HIDDEN = online.hidden_moods(self.ctx.settings)
        QTimer.singleShot(0, lambda: self.ctx.win.go("settings/library", push=False))
        self.ctx.toast("Removed “%s” from the moods (songs tagged with it keep it)" % m)

    def _restore_moods(self):
        from ..core import online
        self.ctx.settings.save(hiddenMoods=[])
        online.HIDDEN = set()
        QTimer.singleShot(0, lambda: self.ctx.win.go("settings/library", push=False))
        self.ctx.toast("The built-in moods are back")

    def add_root(self):
        d = QFileDialog.getExistingDirectory(self, "Add a music folder", os.path.expanduser("~"))
        if not d:
            return
        if self.ctx.add_roots([d]):
            self.ctx.go("settings/library")

    def remove_root(self, r):
        if not self.ctx.confirm("Remove folder?", "Songs in “%s” will leave your library. The files stay where they are, "
                                "and their play history is kept." % r, "Remove"):
            return
        self.ctx.settings.save(roots=[x for x in self.ctx.settings.get("roots") or [] if x != r])
        self.ctx.rescan()
        self.ctx.go("settings/library")

    def _pick_download_dir(self):
        d = QFileDialog.getExistingDirectory(self, "Folder for downloaded podcast episodes", self.ctx.core.podcasts.root())
        if d:
            self._set_download_dir(ui_path(d).rstrip("/"))

    def _set_download_dir(self, d):
        ctx = self.ctx
        pod = ctx.core.podcasts
        old = pod.root()
        ctx.settings.save(downloadDir=d)
        new = pod.root()
        ctx.go("settings/playback")
        if os.path.abspath(old) == os.path.abspath(new):
            return
        ctx.toast("Moving your downloaded episodes…")
        ctx.run_bg(lambda: pod.move_downloads(old, new),
                   done=lambda n: ctx.toast("Downloads now go to %s%s" % (os.path.join(new, "podcasts"),
                                            (" (moved %s)" % plural(n, "episode")) if n else "")),
                   error=lambda e: ctx.toast("Couldn’t move the downloads: %s" % e))

    def _pod_root(self, r, add, key="podcastRoots"):
        roots = list(self.ctx.settings.get(key) or [])
        if add:
            d = QFileDialog.getExistingDirectory(self, "Folder with podcasts" if key == "podcastRoots" else
                                                 "Folder with audiobooks",
                                                 (self.ctx.settings.get("roots") or [os.path.expanduser("~")])[0])
            if not d:
                return
            roots.append(ui_path(d).rstrip("/"))
        else:
            roots = [x for x in roots if x != r]
        self.ctx.settings.save(**{key: roots})
        self.ctx.core._apply_lib_opts()
        self.ctx.L.rehydrate()
        self.ctx.go("settings/library")

    def _guess(self, v):
        self.ctx.settings.save(guessFromFolders=v)
        self.ctx.core._apply_lib_opts()
        self.ctx.L.rehydrate()

    def set_look(self, **kw):
        acc = THEMES.get(kw.get("theme"), {}).get("accent")
        if acc:     # a plugin's look that comes with its own accent colour
            kw.update(accent="custom", customAccent=acc)
        self.ctx.settings.save(**kw)
        self.ctx.win.retheme("settings/look")

    def pick_custom(self):
        c = QColorDialog.getColor(QColor(self.ctx.settings.get("customAccent") or "#ff4fa3"), self, "Your accent colour")
        if c.isValid():
            self.set_look(accent="custom", customAccent=c.name())

    def _rename(self, name):
        name = name.strip()
        core = self.ctx.core
        if name and name != core.device.name:
            core.device.rename(name)
            self.ctx.state.append({"type": "device", "name": core.device.name})
            self.ctx.toast("Renamed this computer to “%s”" % core.device.name)

    def _forget(self, peer):
        self.ctx.settings.save(peers=[p for p in self.ctx.settings.get("peers") or [] if p is not peer])
        self.ctx.go("settings/sync")
