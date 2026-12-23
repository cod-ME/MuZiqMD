"""The GUI context: core, player, palette, art cache, navigation and the
actions that menus and buttons share (play, queue, playlists, edit...)."""
import os

from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QDesktopServices
from PySide6.QtWidgets import QInputDialog, QMenu, QMessageBox

from ..core.util import fs_path, new_id, plural
from . import icons
from .theme import Palette


class Bridge(QObject):
    """Signals used to hand results from worker threads to the GUI thread."""
    call = Signal(object)            # run a callable on the GUI thread
    library_changed = Signal()
    history_changed = Signal(str)
    theme_changed = Signal()
    scan_progress = Signal(str, int, int, object)
    autofetch = Signal(str)
    toast = Signal(str)
    lyrics_changed = Signal(str)     # a song's lyrics source was changed: its key
    shown = Signal(bool)             # the main window became visible / was minimised or hidden
    links_changed = Signal()         # another of your devices connected or went away

    def __init__(self):
        super().__init__()
        self.call.connect(lambda fn: fn())


class Ctx:
    def __init__(self, core, engine, player):
        self.core, self.engine, self.player = core, engine, player
        self.L, self.state, self.settings = core.library, core.state, core.settings
        self.bridge = Bridge()
        self.pal = Palette(self.settings)
        self.art = None
        self.win = None
        self.plugins = None     # the plugin manager (plugins/manager.py)
        self.pending_update = None      # an automatic update downloaded, put in place when MuZiqMD closes
        from .media import MediaInfo
        self.media = MediaInfo(self.settings, core.cfg)   # waveforms and chapters, worked out in the background
        self.query = ""
        self.analysis_job = None
        from ..platform.duck import AutoDuck
        self.duck = AutoDuck(self)      # lowers the music while other apps make sound (if turned on)
        self.duck.status.connect(lambda t: self.win and self.win.sidebar.show_status(t))
        QTimer.singleShot(1500, self.duck.apply_settings)

    # ---- threads ----
    def in_gui(self, fn):
        self.bridge.call.emit(fn)

    def run_bg(self, fn, done=None, error=None):
        """Run fn on a worker thread; done(result) / error(exc) on the GUI thread."""
        def job():
            try:
                r = fn()
            except Exception as e:  # noqa: BLE001
                err = e
                if error:
                    self.in_gui(lambda: error(err))
                else:
                    self.in_gui(lambda: self.toast(str(err)))
                return
            if done:
                self.in_gui(lambda: done(r))
        return self.core.pool.submit(job)

    def on_state(self, owner, fn):
        """fn(kind) when your history changes (likes, ratings, playlists, a sync…), for as long as the
        widget `owner` lives: the window is rebuilt when the look changes (or a plugin's look or style
        comes or goes), and a listener of a widget that's gone is dropped instead of failing."""
        from shiboken6 import isValid

        def call(kind):
            if isValid(owner):
                fn(kind)
            elif call in self.state.listeners:
                self.state.listeners.remove(call)
        self.state.on(call)

    # ---- ui helpers ----
    def toast(self, text, ms=3500, action=None, on_action=None):
        if self.win:
            self.win.toast.show_message(text, ms, action, on_action)

    def go(self, route):
        if self.win:
            self.win.go(route)

    def confirm(self, title, text, ok="OK", danger=False):
        box = QMessageBox(self.win)
        box.setWindowTitle(title)
        box.setText(text)
        yes = box.addButton(ok, QMessageBox.ButtonRole.AcceptRole)
        if danger:
            yes.setProperty("kind", "danger")
        else:
            yes.setProperty("kind", "primary")
        box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        return box.clickedButton() is yes

    def prompt(self, title, label, text=""):
        v, ok = QInputDialog.getText(self.win, title, label, text=text)
        return v.strip() if ok and v.strip() else None

    def icon(self, name, color=None, size=18):
        return icons.icon(name, color or self.pal.text, size)

    # ---- playing ----
    def open_paths(self, paths):
        """Files (or folders) opened with MuZiqMD from a file manager or the command line: play them
        in that order. Files outside your library play too, they just aren't added to it."""
        import os
        from ..core import library as libmod
        from ..core import tags as tagreader
        from ..core.util import now_ms
        files = []
        for p in paths:
            if p.startswith("file://"):
                from urllib.parse import unquote, urlparse
                p = unquote(urlparse(p).path)
            p = os.path.abspath(p)
            if os.path.isdir(p):
                found, _ = libmod.walk(p, self.settings.get("videoFiles", True) is not False)
                files += sorted((f["p"] for f in found), key=str.lower)
            elif os.path.isfile(p):
                files.append(p)
        songs = []
        for p in files:
            s = self.L.by_path.get(p)
            if s is None:
                try:
                    st = os.stat(p)
                    rec = {"p": p, "r": os.path.dirname(os.path.dirname(p)), "s": st.st_size, "m": int(st.st_mtime * 1000),
                           "a": now_ms(), "t": tagreader.read(p)}
                    s = libmod.hydrate(rec, self.L.opts, {}, getattr(self.L, "art_index", None))
                except Exception:  # noqa: BLE001
                    continue
            songs.append(s)
        if not songs:
            self.toast("Couldn’t open that")
            return
        self.player.play_list(songs, 0, shuffle=False, label="Opened files" if len(songs) > 1 else "")
        if self.win is not None:
            self.win.showNormal()
            self.win.raise_()
            self.win.activateWindow()

    def play(self, songs, index=0, label="", shuffle=None):
        self.player.play_list(songs, index, shuffle=shuffle, label=label)

    def shuffle(self, songs, label=""):
        self.player.shuffle_all(songs, label)

    def play_next(self, songs):
        self.player.play_next(list(songs))
        self.toast(plural(len(songs), "song") + " will play next")

    def enqueue(self, songs):
        self.player.add_to_queue(list(songs))
        self.toast(plural(len(songs), "song") + " added to the queue")

    def station(self, name, seeds, **kw):
        ok = self.core.dj.station(self.player, name, seeds, fetch_related=self._fetch_related, **kw)
        if not ok:
            self.toast("Couldn’t find similar songs in your library yet")

    def _fetch_related(self, artists):
        if self.settings.get("onlineDj") is False:
            return
        self.run_bg(lambda: [self.core.related.fetch(a) for a in artists], error=lambda e: None)

    def finished(self, s):
        """A podcast episode or audiobook chapter you've heard to the end (it gets a tick)."""
        if s is None or not (getattr(s, "podcast", False) or getattr(s, "book", False)):
            return False
        d = self.state.done.get(s.key)
        if d:
            return bool(d.get("v"))
        p = self.state.positions.get(s.key)
        return bool(p and s.dur and (p.get("t") or 0) >= s.dur - 30)

    # ---- playlists ----
    def playlist_songs(self, pl):
        return [s for _, s in self.L.playlist_songs(pl) if s is not None]

    def playlist_key(self, pl, song):
        """The key a playlist knows this song by (it may come from another device's copy of it)."""
        return next((k for k, s in self.L.playlist_songs(pl) if s is song), song.key)

    def add_to_playlist(self, pl, songs):
        items = list(pl.get("items") or [])
        here = {id(s) for _, s in self.L.playlist_songs(pl) if s is not None}
        new = [s.key for s in songs if s.key not in items and id(s) not in here]
        self.state.save_playlist(dict(pl, items=items + new))
        self.toast("Added %s to “%s”" % (plural(len(new), "song"), pl["name"]) if new else "Already in “%s”" % pl["name"])

    def new_playlist(self, songs=()):
        name = self.prompt("New playlist", "Name")
        if not name:
            return None
        pl = self.state.save_playlist({"id": new_id(), "name": name, "items": [s.key for s in songs]})
        self.toast("Created “%s”" % name)
        return pl

    def set_fav(self, songs, v):
        for s in songs:
            self.state.set_fav(s.key, v)

    # ---- song menu ----
    def song_menu(self, songs, parent, pos, playlist=None, on_remove=None, extra=None):
        if not songs:
            return
        m = QMenu(parent)
        one = songs[0] if len(songs) == 1 else None
        ic = self.icon

        def act(text, icon_name, fn, enabled=True):
            a = QAction(ic(icon_name), text, m)
            a.triggered.connect(fn)
            a.setEnabled(enabled)
            m.addAction(a)
            return a
        act("Play", "play", lambda: self.play(songs, 0))
        act("Play next", "queue", lambda: self.play_next(songs))
        act("Add to queue", "list", lambda: self.enqueue(songs))
        sub = m.addMenu(ic("playlist"), "Add to playlist")
        a = QAction(ic("plus"), "New playlist…", sub)
        a.triggered.connect(lambda: self.new_playlist(songs))
        sub.addAction(a)
        lists = self.state.list_playlists()
        if lists:
            sub.addSeparator()
        for pl in lists:
            a = QAction(pl["name"], sub)
            a.triggered.connect(lambda _=False, pl=pl: self.add_to_playlist(pl, songs))
            sub.addAction(a)
        if playlist is not None and on_remove:
            act("Remove from this playlist", "close", on_remove)
        m.addSeparator()
        favs = all(self.L.stat(s)["fav"] for s in songs)
        act("Remove from favourites" if favs else "Add to favourites", "heartFill" if not favs else "heart",
            lambda: self.set_fav(songs, not favs))
        rate = m.addMenu(ic("star"), "Rate")
        cur = self.L.stat(one)["rating"] if one else -1
        for v in range(6):
            a = QAction("★" * v if v else "No rating", rate)
            a.setCheckable(True)
            a.setChecked(v == cur)
            a.triggered.connect(lambda _=False, v=v: [self.state.set_rating(s.key, v) for s in songs])
            rate.addAction(a)
        act("Edit info…" if one else "Edit info of %d songs…" % len(songs), "edit", lambda: self.edit(songs))
        if one and not one.remote and not one.podcast:
            self.lyrics_source_menu(m, one)
        if one and not one.podcast:
            act("More like this (SmartDJ)", "dj", lambda: self.station("like " + one.title, [one]))
            m.addSeparator()
            act("Go to artist", "person", lambda: self.go("group/artist/" + (one.artists[0] if one.artists else one.artist)))
            act("Go to album", "disc", lambda: self.go("album/" + one.albumKey))
            if one.dir is not None and one.r:
                act("Show in folders", "folder", lambda: self.go("folder/" + os.path.dirname(one.p).replace("\\", "/")))
                act("Open file location", "folder", lambda: QDesktopServices.openUrl(
                    QUrl.fromLocalFile(os.path.dirname(fs_path(one.p)))))
        acts = self.plugins.actions("song", songs) if self.plugins else []
        if acts:            # what plugins add to the menu
            m.addSeparator()
            for text, icon_name, fn in acts:
                act(text, icon_name if icon_name in icons.PATHS else "plugin", fn)
        if extra:
            m.addSeparator()
            for text, icon_name, fn in extra:
                act(text, icon_name, fn)
        m.exec(pos)

    def lyrics_source_menu(self, m, song):
        """A "Lyrics from" submenu: where this song's lyrics come from (remembered for the song)."""
        from ..core import lyrics as lyricsmod
        lm = m.addMenu(self.icon("lyrics"), "Lyrics from")
        cur_pick = lyricsmod.picked(self.settings, song)
        a = QAction("Usual order (Settings)", lm)
        a.setCheckable(True)
        a.setChecked(cur_pick is None)
        a.triggered.connect(lambda: self.pick_lyrics_source(song, None))
        lm.addAction(a)
        lm.addSeparator()
        names = lyricsmod.source_names(self.settings)
        for sid in lyricsmod.full_order(self.settings):
            a = QAction(names.get(sid, sid), lm)
            a.setCheckable(True)
            a.setChecked(sid == cur_pick)
            a.triggered.connect(lambda _=False, sid=sid: self.pick_lyrics_source(song, sid))
            lm.addAction(a)
        return lm

    def pick_lyrics_source(self, song, src):
        from ..core import lyrics as lyricsmod
        lyricsmod.set_picked(self.settings, song, src)
        lyricsmod.clear_cache(self.core.cfg, song)
        from .nowplaying import forget_lyrics
        forget_lyrics(song.key)
        self.bridge.lyrics_changed.emit(song.key)
        name = lyricsmod.source_names(self.settings).get(src, src) if src else None
        self.toast(("Lyrics for “%s” now come from %s first" % (song.title, name)) if src else
                   ("Lyrics for “%s” follow the usual order again" % song.title))

    def edit(self, songs):
        from .dialogs import MetaEditor
        MetaEditor(self, songs, self.win).exec()

    def refresh_library_views(self):
        self.bridge.library_changed.emit()

    # ---- listening to the music (BPM, key, melody) ----
    def start_analysis(self, redo=False):
        """Work out BPM, key and melody for every song in the background (Settings → Library)."""
        import threading
        if getattr(self, "analysis_job", None):
            return
        songs = [s for s in self.L.songs if not s.remote]
        left = len(self.core.analysis.todo(songs, redo))
        if not left:
            self.toast("Every song is already analysed")
            return
        cancel = threading.Event()
        self.analysis_job = cancel
        status = lambda t: self.in_gui(lambda: self.win and self.win.sidebar.show_status(t))  # noqa: E731

        self.analysis_progress = (0, left)

        def prog(done, total, song):
            self.analysis_progress = (done, total)
            if done % 5 == 0 or done == total:
                status("Analysing songs %d / %d" % (done, total))

        def finished(res):
            self.analysis_job = None
            self.analysis_progress = None
            done, failed = res
            status("")
            self.toast("Analysed %s%s" % (plural(done - failed, "song"),
                                          (" (%d couldn’t be read)" % failed) if failed else ""))
            self.L.rehydrate() if hasattr(self.L, "rehydrate") else None
            self.refresh_library_views()

        def failed(e):
            self.analysis_job = None
            self.analysis_progress = None
            status("")
            self.toast("Analysis stopped: %s" % e)
        self.toast("Analysing %s in the background…" % plural(left, "song"))
        self.run_bg(lambda: self.core.analysis.run(songs, prog, redo=redo, cancel=cancel), finished, failed)

    def stop_analysis(self):
        job = getattr(self, "analysis_job", None)
        if job:
            job.set()
            self.toast("Stopping after the songs in progress…")

    def build_lyrics_index(self, then=None):
        status = lambda t: self.in_gui(lambda: self.win and self.win.sidebar.show_status(t))  # noqa: E731

        def done(n):
            status("")
            self.toast("Lyrics indexed: %s can be matched by their words" % plural(n, "song"))
            if then:
                then()
        self.toast("Reading the lyrics you have…")
        self.run_bg(lambda: self.core.lyrics_index.build(self.L.songs, self.settings,
                                                         lambda i, t: status("Indexing lyrics %d / %d" % (i, t))), done)

    def add_roots(self, paths):
        """Add music folders (Settings, or folders dropped on the window) and scan them."""
        from ..core.util import ui_path
        roots = list(self.settings.get("roots") or [])
        added = []
        for d in paths:
            d = ui_path(d).rstrip("/") or d
            if any(d == r or d.startswith(r.rstrip("/") + "/") for r in roots):
                continue
            roots = [r for r in roots if not r.startswith(d + "/")] + [d]
            added.append(d)
        if not added:
            self.toast("Already in your library")
            return []
        self.settings.save(roots=roots)
        self.toast("Adding %s to your library…" % (added[0].rsplit("/", 1)[-1] if len(added) == 1
                                                   else "%d folders" % len(added)))
        self.rescan()
        return added

    def rescan(self, full=False):
        if self.L.scanning:
            self.toast("Already scanning…")
            return
        if not self.settings.get("roots"):
            self.go("settings")
            self.toast("Add a music folder first")
            return

        def prog(phase, done, total, info):
            self.bridge.scan_progress.emit(phase, done, total, info)
        self.bridge.scan_progress.emit("listing", 0, 0, "")
        self.run_bg(lambda: self.core.scan(prog, full), done=lambda n: QTimer.singleShot(0, self.after_scan))

    def after_scan(self):
        self.refresh_library_views()
        self.start_autofetch()

    def start_autofetch(self):
        if not (self.settings.get("autoArt") or self.settings.get("autoLyrics") or self.settings.get("autoMoods")):
            return

        def changed():
            self.in_gui(lambda: (self.L.load_art_index(), self.L.rehydrate()))
        self.run_bg(lambda: self.core.autofetch(status=lambda s: self.bridge.autofetch.emit(s), changed=changed),
                    error=lambda e: None)
