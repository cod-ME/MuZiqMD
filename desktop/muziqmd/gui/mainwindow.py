"""The main window: sidebar, pages, lyrics panel, player dock, toasts and overlays.

The sidebar, the page and the lyrics panel are resizable sections (see layout.py): drag the lines
between them anywhere; dragged past the fill size (Settings → Look) a section fills the window,
squeezed too small it hides, and the buttons at the top of the page hide or show them. The player
dock along the bottom keeps its size unless it's maximised (see dock.py). Narrow windows tidy up
by themselves, and the lyrics panel steps aside on Now playing (which has its own)."""
from PySide6.QtCore import QByteArray, QEvent, Qt, QTimer
from PySide6.QtGui import QCursor, QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLineEdit, QMainWindow, QStackedWidget, QVBoxLayout, QWidget

from ..core.util import plural
from . import pages
from .dock import PlayerDock, VizFullscreen, VizMaximised
from .nowplaying import FullLyrics, LyricsPanel, NowPlayingPage
from .booksview import BookPage, BooksPage
from .podcastsview import PodcastPage, PodcastsPage
from .settingsview import SettingsPage
from .sidebar import Sidebar
from .statsview import StatsPage
from ..plugins.gui import PluginPage, SourcePage
from .theme import Palette, app_icon
from .layout import SnapSplitter
from .widgets import ElidedLabel, IconButton, Toast
from .metrics import px

ROUTES = {
    "songs": pages.SongsPage, "browse": pages.BrowsePage, "album": pages.AlbumPage, "group": pages.GroupPage,
    "favs": pages.FavsPage, "playlist": pages.PlaylistPage, "smart": pages.SmartPage, "folder": pages.FolderPage,
    "dj": pages.DJPage, "stats": StatsPage, "podcasts": PodcastsPage, "podcast": PodcastPage, "now": NowPlayingPage,
    "settings": SettingsPage, "books": BooksPage, "book": BookPage,
    "plugin": PluginPage, "source": SourcePage,     # plugins' pages, and songs from plugins' sources
}
# pages that redraw from scratch when your history changes (plays, favourites, playlists...)
HISTORY_PAGES = {"stats", "favs", "playlist", "smart", "dj", "books", "book"}


class MainWindow(QMainWindow):
    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        ctx.win = self
        self.setWindowTitle("MuZiqMD")
        self.setMinimumSize(px(360), px(320))
        self.setAcceptDrops(True)   # drop music folders on the window to add them
        QApplication.instance().installEventFilter(self)
        self._auto = None    # what the narrow-window tidying changed, so it can be put back
        self.route = None
        self.history, self.fwd = [], []
        self.full_lyrics = None
        self.viz_full = None
        self.viz_max = None
        self._lyr_auto = set()      # why the lyrics panel is stepping aside right now (narrow, now playing…)
        self.build()
        geo = ctx.settings.get("window")
        if geo:
            try:
                self.restoreGeometry(QByteArray.fromBase64(geo.encode()))
            except Exception:  # noqa: BLE001
                self.resize(px(1360), px(860))
        else:
            self.resize(px(1360), px(860))
        b = ctx.bridge
        b.library_changed.connect(self.on_library)
        b.history_changed.connect(self.on_history)
        b.scan_progress.connect(lambda *a: self.sidebar.show_progress(*a))
        b.autofetch.connect(lambda s: self.sidebar.show_status(s))
        # another of your devices came or went: Settings → Sync shows who's connected
        b.links_changed.connect(lambda: (self.route or "").startswith("settings/sync") and self.go("settings/sync", push=False))
        ctx.L.on(lambda what: ctx.in_gui(b.library_changed.emit))
        ctx.state.on(lambda kind: ctx.in_gui(lambda: b.history_changed.emit(kind)))
        ctx.player.message.connect(lambda m: ctx.toast(m))
        for keys, fn in ((Qt.Key.Key_Space, self._space), ("Ctrl+Right", ctx.player.next), ("Ctrl+Left", ctx.player.prev),
                         ("Ctrl+Shift+L", self.toggle_lyrics_panel), ("Ctrl+Shift+V", self.show_viz_fullscreen),
                         ("Ctrl+Shift+M", self.toggle_viz_max),
                         ("Ctrl+M", self.toggle_dock_max), ("Ctrl+U", lambda: self.bar.show_up_next()),
                         ("Ctrl+F", self.focus_search), ("Ctrl+L", self.show_full_lyrics), ("F11", self.toggle_fullscreen),
                         ("Alt+Left", self.back), ("Alt+Right", self.forward), ("Ctrl+Q", self.close),
                         ("Ctrl+,", lambda: ctx.go("settings")), (QKeySequence.StandardKey.Back, self.back),
                         ("Ctrl+B", self.toggle_sidebar), ("Ctrl+J", self.toggle_bar), ("Ctrl+Shift+F", self.focus_page),
                         ("Ctrl+=", lambda: self.zoom(1)), ("Ctrl++", lambda: self.zoom(1)),
                         ("Ctrl+-", lambda: self.zoom(-1)), ("Ctrl+0", lambda: self.zoom(0)),
                         ("Backspace", self._backspace)):
            QShortcut(QKeySequence(keys), self, activated=fn)
        self.sync_timer = QTimer(self)
        self.sync_timer.timeout.connect(lambda: self.sync_now(False))
        self.sync_timer.start(max(1, int(ctx.settings.get("syncEvery") or 15)) * 60000)
        ctx.core.on_synced = lambda n, peer: ctx.in_gui(lambda: self._synced_in(n, peer))
        # pick up history written by the command-line tool or a sync
        self.history_timer = QTimer(self)
        self.history_timer.timeout.connect(lambda: ctx.state.refresh())
        self.history_timer.start(20000)
        # Now playing is home; Settings → Look can make the app open where you left off instead
        start = "now" if (ctx.settings.get("startPage") or "now") == "now" else (ctx.settings.get("lastRoute") or "now")
        self.go(start)

    def build(self):
        ctx = self.ctx
        root = QWidget()
        root.setObjectName("Root")
        v = QVBoxLayout(root)
        v.setContentsMargins(px(0), px(0), px(0), px(0))
        v.setSpacing(px(0))
        self.vsplit = SnapSplitter(ctx, Qt.Orientation.Vertical, "main-v", ["your library", "the player"],
                                   [None, 114], [180, 40], {0})
        self.vsplit._restored = True     # the dock's size is set below, not remembered
        self._bar_hidden = False          # you hid the player (Ctrl+J); never remembered between runs
        self.hsplit = SnapSplitter(ctx, Qt.Orientation.Horizontal, "main-h3", ["the sidebar", "the page", "the lyrics"],
                                   [240, None, 320], [52, 240, 200], {1})
        self.sidebar = Sidebar(ctx)
        self.hsplit.add(self.sidebar)
        content = QWidget()
        content.setObjectName("Content")
        cv = QVBoxLayout(content)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(0)
        cv.addWidget(self._header())
        self.stack = QStackedWidget()
        self.stack.setObjectName("Pages")
        cv.addWidget(self.stack, 1)
        self.hsplit.add(content)
        self.lyrics_panel = LyricsPanel(ctx)
        self.hsplit.add(self.lyrics_panel)
        self.vsplit.add(self.hsplit)
        self.dock = PlayerDock(ctx)
        self.bar = self.dock.bar
        self.vsplit.add(self.dock)
        v.addWidget(self.vsplit, 1)
        for sp in (self.hsplit, self.vsplit):
            sp.changed.connect(self._layout_changed)
        self.vsplit.changed.connect(self._dock_changed)
        self.hsplit.user_changed.connect(self._lyrics_changed)
        self.vsplit.user_changed.connect(self._dock_user)
        QTimer.singleShot(0, self._dock_start)
        self.setCentralWidget(root)
        self.toast = Toast(root)
        QTimer.singleShot(2500, self._whats_new)
        self.full_lyrics = FullLyrics(ctx, root)
        self.setWindowIcon(app_icon(ctx.pal))
        self.cache = {}

    # ---------------- header: back / forward, show or hide sections ----------------
    def _header(self):
        ctx = self.ctx
        hd = QWidget()
        hd.setObjectName("Header")
        hd.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        h = QHBoxLayout(hd)
        h.setContentsMargins(px(8), px(4), px(10), px(4))
        h.setSpacing(px(2))
        self.side_btn = IconButton(ctx, "sidebar", "Show or hide the sidebar (Ctrl+B)", 17, self.toggle_sidebar)
        self.back_btn = IconButton(ctx, "arrowLeft", "Back (Alt+←)", 18, self.back)
        self.fwd_btn = IconButton(ctx, "arrowRight", "Forward (Alt+→)", 18, self.forward)
        self.crumb = ElidedLabel("", "Crumb")
        self.focus_btn = IconButton(ctx, "focus", "Just this page — hide the sidebar and player (Ctrl+Shift+F)", 17,
                                    self.focus_page)
        self.barbtn = IconButton(ctx, "panelBottom", "Show or hide the player bar (Ctrl+J)", 17, self.toggle_bar)
        for w in (self.side_btn, self.back_btn, self.fwd_btn):
            h.addWidget(w)
        h.addSpacing(px(8))
        h.addWidget(self.crumb, 1)
        h.addWidget(self.focus_btn)
        h.addWidget(self.barbtn)
        return hd

    def _crumb_text(self, route):
        kind, _, arg = (route or "").partition("/")
        names = {"songs": "Songs", "browse": "Browse", "favs": "Favourites", "dj": "SmartDJ", "stats": "Listening",
                 "podcasts": "Podcasts", "now": "Now playing", "settings": "Settings", "books": "Audiobooks"}
        if kind in names:
            return names[kind] + ((" · " + arg.capitalize()) if arg and kind in ("browse", "settings") else "")
        if kind == "group":
            f, _, v = arg.partition("/")
            return "%s · %s" % (f.capitalize(), v)
        if kind == "album":
            s = next((x for x in self.ctx.L.all_songs if x.albumKey == arg), None)
            return "Album · " + (s.album if s else "")
        if kind in ("playlist", "smart"):
            p = (self.ctx.state.smart if kind == "smart" else self.ctx.state.playlists).get(arg) or {}
            return ("Smart playlist · " if kind == "smart" else "Playlist · ") + (p.get("name") or "")
        if kind == "folder":
            return "Folder · " + arg
        if kind == "podcast":
            return "Podcast"
        if kind in ("plugin", "source") and self.ctx.plugins:
            r = self.ctx.plugins.reg["page" if kind == "plugin" else "source"].get(arg)
            return ("Plugin · " + (r.title if kind == "plugin" else r.name)) if r else "Plugin"
        if kind == "book":
            s = next((x for x in self.ctx.L.books if x.albumKey == arg), None)
            return "Audiobook · " + (s.album if s else "")
        return ""

    def _nav_buttons(self):
        self.back_btn.setEnabled(bool(self.history))
        self.fwd_btn.setEnabled(bool(self.fwd))
        self.crumb.setText(self._crumb_text(self.route))

    def _layout_changed(self):
        side_hidden = self.hsplit.is_hidden(0)
        self.side_btn.setToolTip(("Show" if side_hidden else "Hide") + " the sidebar (Ctrl+B)")
        bar_hidden = self.vsplit.is_hidden(1)
        self.barbtn.setToolTip(("Show" if bar_hidden else "Hide") + " the player bar (Ctrl+J)")
        if hasattr(self, "bar"):
            self.bar.relayout(force=True)

    def toggle_sidebar(self):
        self._auto = None
        self.hsplit.toggle(0)

    def toggle_bar(self):
        # Hiding the player lasts until you show it again or restart: the app always opens with it showing.
        if self.vsplit.is_hidden(1):
            self._bar_hidden = False
            self._dock_normal()
        else:
            if self.dock.big:
                self._dock_normal()
            self._bar_hidden = True
            self.vsplit.hide_pane(1)

    # ---------------- the player dock ----------------
    def _dock_start(self):
        lay = self.ctx.settings.get("layout") or {}
        if "dockHidden" in lay:     # older versions remembered a hidden player; that confused people
            lay = dict(lay)
            lay.pop("dockHidden")
            self.ctx.settings["layout"] = lay
        self._bar_hidden = False
        self._dock_normal()

    def _dock_user(self):
        # the little tab a hidden player leaves behind was clicked
        if not self.vsplit.is_hidden(1) and self._bar_hidden:
            self._bar_hidden = False
            if not self.dock.big:
                QTimer.singleShot(0, self._dock_normal)

    def _ensure_dock(self):
        if self._bar_hidden or self.dock.big or not self.vsplit.is_hidden(1):
            return
        if self.vsplit.height() >= self.dock.normal_h() + px(120):
            self._dock_normal()

    def dock_is_big(self):
        return hasattr(self, "dock") and self.dock.big

    def _dock_normal(self):
        """The dock at its normal height, its top border locked."""
        tot = sum(self.vsplit.sizes()) or self.vsplit.height()
        nh = self.dock.normal_h()
        self.dock.set_normal()
        self.vsplit.handle(1).set_locked(True)
        self.vsplit.set_sizes([max(0, tot - nh), nh], quiet=True)
        self.bar.relayout(force=True)

    def toggle_dock_max(self):
        """Maximise the player (visualiser big above the controls) — or put it back."""
        if self.dock.big:
            self._dock_normal()
            return
        if self.vsplit.is_hidden(1):
            self._bar_hidden = False
            self.vsplit.show_pane(1)
        tot = sum(self.vsplit.sizes()) or self.vsplit.height()
        self.dock.set_big(tot)
        self.vsplit.handle(1).set_locked(False)
        self.vsplit.before = None
        self.vsplit.set_sizes([0, tot], quiet=True)
        self.bar.relayout(force=True)

    def _dock_changed(self):
        if not hasattr(self, "dock"):
            return
        h = self.vsplit.sizes()[1]
        if h == 0:
            # squeezed away by the window being tiny (a tiling window manager opening it, say) or
            # by a drag: unless you hid it, the player comes back
            if not self._bar_hidden and not self.dock.big:
                QTimer.singleShot(0, self._ensure_dock)
            return
        nh = self.dock.normal_h()
        if self.dock.big:
            # dragged back down to about the normal size: snap back to the normal player
            if self.vsplit.full() != 1 and h <= nh + px(24):
                self._dock_normal()
        elif abs(h - nh) > 1:
            QTimer.singleShot(0, self._dock_normal)

    # ---------------- the lyrics panel ----------------
    def lyrics_wanted(self):
        return self.ctx.settings.get("lyricsPanel", True) is not False

    def toggle_lyrics_panel(self):
        on = not (self.lyrics_wanted() and not self.lyrics_panel.isHidden() and not self.hsplit.is_hidden(2))
        self.ctx.settings.save(lyricsPanel=on)
        if on and self._lyr_auto:
            self.ctx.toast("The lyrics panel comes back when there's room (it steps aside on Now playing and in narrow windows)")
        self._apply_lyrics()

    def _apply_lyrics(self):
        """Show or hide the lyrics panel by your choice and by context."""
        panel = self.lyrics_panel
        if self._lyr_auto:
            panel.hide()      # (isHidden, not isVisible: this also runs before the window is shown)
            return
        if panel.isHidden():
            panel.show()
        s = self.hsplit.sizes()
        want = self.lyrics_wanted()
        if want and s[2] == 0:
            w = self.hsplit.last.get(2) or px(320)
            tot = s[1] + s[2]
            w = min(w, max(px(200), tot - px(360)))
            self.hsplit.set_sizes([s[0], max(0, tot - w), w], quiet=True)
        elif not want and s[2] > 0:
            self.hsplit.set_sizes([s[0], s[1] + s[2], 0], quiet=True)

    def _lyrics_changed(self):
        """You dragged the lyrics panel shut or open: remember that as your choice."""
        if self._lyr_auto or self.lyrics_panel.isHidden():
            return
        open_ = self.hsplit.sizes()[2] > 0
        if open_ != self.lyrics_wanted():
            self.ctx.settings.save(lyricsPanel=open_)

    def _set_lyr_auto(self, reason, on):
        before = set(self._lyr_auto)
        (self._lyr_auto.add if on else self._lyr_auto.discard)(reason)
        if before != self._lyr_auto:
            self._apply_lyrics()

    # ---------------- overlays ----------------
    def toggle_viz_max(self):
        """The visualiser over everything but the player bar, or back to the page."""
        if self.viz_max is not None:
            self.viz_max.close_()
            return
        self.viz_max = VizMaximised(self.ctx, self.centralWidget(), self.hsplit)

    def show_viz_fullscreen(self):
        if self.viz_full is not None:
            self.viz_full.close()
            return
        self.viz_full = VizFullscreen(self.ctx)
        self.viz_full.showFullScreen()

    def close_overlay(self):
        """Back (mouse button, Backspace, Alt+←) closes full-screen lyrics or the visualiser first."""
        if self.viz_full is not None:
            self.viz_full.close()
            return True
        if self.full_lyrics is not None and self.full_lyrics.isVisible():
            self.full_lyrics.close_view()
            return True
        return False

    def focus_page(self):
        """Hide the sidebar, lyrics and player so the page has the whole window (again: bring them back)."""
        if self.hsplit.is_hidden(0) and self.vsplit.is_hidden(1):
            self.hsplit.show_pane(0)
            self._bar_hidden = False
            self._dock_normal()
            self._set_lyr_auto("focus", False)
        else:
            if not self.hsplit.is_hidden(0):
                self.hsplit.hide_pane(0)
            if not self.vsplit.is_hidden(1):
                if self.dock.big:
                    self._dock_normal()
                self._bar_hidden = True
                self.vsplit.hide_pane(1)
            self._set_lyr_auto("focus", True)

    def zoom(self, d):
        """Interface size: Ctrl + bigger, Ctrl − smaller, Ctrl 0 back to automatic."""
        from . import metrics
        if d == 0:
            self.ctx.settings["uiScale"] = "auto"
        else:
            self.ctx.settings["uiScale"] = metrics.step(metrics.SCALE, d)
        self.ctx.settings.save()
        self.retheme(self.route)
        self.ctx.toast("Interface size: %d%%" % round(metrics.SCALE * 100) +
                       (" (automatic)" if self.ctx.settings["uiScale"] == "auto" else ""))

    def _backspace(self):
        f = QApplication.focusWidget()
        if isinstance(f, QLineEdit) or (f and f.__class__.__name__ in ("QPlainTextEdit", "QTextEdit", "QSpinBox")):
            return
        self.back()

    # ---------------- drop folders to add them ----------------
    def _dropped_paths(self, e):
        md = e.mimeData()
        if not md.hasUrls():
            return []
        import os
        return [u.toLocalFile() for u in md.urls() if u.isLocalFile() and os.path.isdir(u.toLocalFile())]

    def dragEnterEvent(self, e):
        if self._dropped_paths(e):
            e.acceptProposedAction()
            self.toast("Drop to add this folder to your library")
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        if self._dropped_paths(e):
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = self._dropped_paths(e)
        if paths:
            e.acceptProposedAction()
            self.ctx.add_roots(paths)

    # ---------------- arrow keys, tooltips ----------------
    def _over_player(self):
        dock = getattr(self, "dock", None)
        return dock is not None and dock.isVisible() and dock.width() > 0 and dock.underMouse()

    def eventFilter(self, obj, ev):
        """Arrow keys: with the mouse over the player, ←/→ seek and ↑/↓ change the volume — and only
        that (the list behind doesn't move); anywhere else they move around lists and pages as usual."""
        t = ev.type()
        if t in (QEvent.Type.KeyPress, QEvent.Type.ShortcutOverride, QEvent.Type.KeyRelease):
            k = ev.key()
            if k in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down) and \
                    not (ev.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)) and \
                    isinstance(obj, QWidget) and obj.window() is self and self._over_player():
                if t == QEvent.Type.KeyPress:
                    P = self.ctx.player
                    if k == Qt.Key.Key_Left:
                        self.bar.seek_by(-1)
                    elif k == Qt.Key.Key_Right:
                        self.bar.seek_by(1)
                    else:
                        P.set_volume(P.volume + (0.05 if k == Qt.Key.Key_Up else -0.05))
                        self.toast("Volume %d%%" % round(P.volume * 100))
                ev.accept()
                return True
        elif t == QEvent.Type.Show and obj.objectName() == "qtooltip_label":
            # A tooltip mustn't catch the mouse: if it opens under the pointer it would hide the thing
            # you're pointing at, vanish, come back… Let the pointer pass through it, and keep it clear.
            wh = obj.windowHandle()
            if wh is not None:
                wh.setFlag(Qt.WindowType.WindowTransparentForInput, True)
            cur = QCursor.pos()
            g = obj.geometry()
            if g.contains(cur):
                obj.move(g.x(), cur.y() + px(20))
        return super().eventFilter(obj, ev)

    def set_visualizer(self, on):
        self.ctx.settings.save(visualizer=bool(on))
        self.dock.apply_viz()
        if not self.dock.big:
            self._dock_normal()
        page = self.stack.currentWidget()
        if hasattr(page, "refresh_viz"):
            page.refresh_viz()
        self.toast("Visualiser on" if on else "Visualiser off — turn it back on in Settings → Look")

    # ---------------- tidying up in narrow windows ----------------
    def resizeEvent(self, e):
        super().resizeEvent(e)
        if hasattr(self, "dock") and not self.dock.big:
            if not self.vsplit.is_hidden(1):
                QTimer.singleShot(0, self._dock_normal)
            elif not self._bar_hidden:
                QTimer.singleShot(0, self._ensure_dock)
        if self.full_lyrics and self.full_lyrics.isVisible():
            self.full_lyrics.setGeometry(self.centralWidget().rect())
        QTimer.singleShot(0, self._auto_layout)

    def _auto_layout(self):
        """Narrow window: the lyrics panel steps aside, then the sidebar becomes a rail of icons, then
        hides; widen again and they come back."""
        if not hasattr(self, "hsplit"):
            return
        w = self.width()
        self._set_lyr_auto("narrow", w < px(1150))
        if self.hsplit.full() is not None:
            return
        sizes = self.hsplit.sizes()
        side = sizes[0]
        rail = px(60)

        def set_side(n):
            s2 = self.hsplit.sizes()
            self.hsplit.set_sizes([n, max(0, s2[0] + s2[1] - n), s2[2]], quiet=True)
        if w < px(620):
            if side > 0:
                self._auto = self._auto or {"side": side}
                set_side(0)
        elif w < px(900):
            if self._auto and side == 0:
                pass  # leave it hidden until there's room for the whole sidebar
            elif side > rail:
                self._auto = self._auto or {"side": side}
                set_side(rail)
        elif self._auto:
            want = self._auto["side"]
            self._auto = None
            set_side(want)

    def _whats_new(self):
        """Just updated: say so once, with a way to read what changed."""
        from .. import VERSION as now
        last = self.ctx.settings.get("lastVersion")
        if last != now:
            self.ctx.settings.save(lastVersion=now)
            if last:
                from .dialogs import changelog_dialog
                self.ctx.toast("Updated to MuZiqMD %s" % now, 10000, "What’s new", lambda: changelog_dialog(self.ctx))

    # ---------------- navigation ----------------
    KEEP_PAGES = 8

    def go(self, route, push=True):
        route = route.lstrip("#/") or "songs"
        if push and self.route and self.route != route:
            self.history.append(self.route)
            self.history = self.history[-50:]
            self.fwd = []
        self._show(route)

    def _show(self, route):
        kind, _, arg = route.partition("/")
        cls = ROUTES.get(kind) or ROUTES["songs"]
        page = self.cache.get(route)
        if page is None:
            try:
                page = cls(self.ctx, arg or None) if kind not in ("album", "group", "playlist", "smart", "folder", "podcast", "book") \
                    else cls(self.ctx, arg)
            except Exception as e:  # noqa: BLE001 - a broken page shouldn't take the app down
                import traceback
                traceback.print_exc()
                self.ctx.toast("Couldn’t open that page: %s" % e)
                return
            self.stack.addWidget(page)
            self.cache[route] = page
            if kind in ("settings",):
                self.cache.pop(route, None)
                page._transient = True
        if route in self.cache:
            # the pages you've been to lately stay built (going back is instant); the rest are let go,
            # so a long session of opening albums doesn't keep every one of them in memory
            self.cache[route] = self.cache.pop(route)
            while len(self.cache) > self.KEEP_PAGES:
                r0 = next(iter(self.cache))
                p0 = self.cache.pop(r0)
                if p0 is self.stack.currentWidget():
                    p0._transient = True        # goes when you leave it
                    continue
                self.stack.removeWidget(p0)
                p0.deleteLater()
        old = self.stack.currentWidget()
        self.stack.setCurrentWidget(page)
        if old is not None and old is not page and getattr(old, "_transient", False):
            self.stack.removeWidget(old)
            old.deleteLater()
        self.route = route
        self.sidebar.set_route(route)
        # going somewhere while the sidebar or the player fills the window: show the page again
        if self.hsplit.is_hidden(1):
            self.hsplit.show_pane(1)
        if self.vsplit.is_hidden(0):
            if self.dock.big:
                self._dock_normal()
            else:
                self.vsplit.show_pane(0)
        # Now playing has its own lyrics and visualiser: the side panel and the strip step aside
        self._set_lyr_auto("now", kind == "now")
        self.dock.context_hidden = kind == "now"
        self.dock.apply_viz()
        if not self.dock.big and not self._bar_hidden:
            self._dock_normal()
        self._nav_buttons()
        if kind not in ("settings",):
            self.ctx.settings["lastRoute"] = route

    def back(self):
        if self.close_overlay():
            return
        if self.history:
            self.fwd.append(self.route)
            self._show(self.history.pop())

    def forward(self):
        if self.fwd:
            self.history.append(self.route)
            self._show(self.fwd.pop())

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.BackButton:
            self.back()
        elif e.button() == Qt.MouseButton.ForwardButton:
            if not self.close_overlay():
                self.forward()
        else:
            super().mousePressEvent(e)

    def drop_cache(self, keep_current=True, kinds=None):
        for r in list(self.cache):
            if keep_current and r == self.route:
                continue
            if kinds and r.split("/")[0] not in kinds:
                continue
            w = self.cache.pop(r)
            self.stack.removeWidget(w)
            w.deleteLater()

    def refresh_current(self):
        w = self.stack.currentWidget()
        if w is not None and hasattr(w, "refresh"):
            w.refresh()

    # ---------------- events ----------------
    def on_library(self):
        self.ctx.player.relink()
        self.ctx.art.forget()
        self.sidebar.refresh_tree()
        self.drop_cache()
        self.refresh_current()

    def on_history(self, kind):
        if kind in ("pl", "smart", "load", "refresh"):
            self.sidebar.refresh_playlists()
        if kind == "meta":
            return  # the library rehydrates and redraws
        if kind in ("load", "refresh"):
            self.ctx.L.rehydrate()
            if kind == "refresh":
                # a sync brought in other devices' history: podcasts you subscribed to there, plays, playlists
                self.drop_cache(kinds=HISTORY_PAGES | {"podcasts", "podcast", "books", "book", "dj"})
                if (self.route or "").split("/")[0] in HISTORY_PAGES | {"podcasts", "podcast", "books", "book"}:
                    self.refresh_current()
            return
        if kind in ("play", "fav", "rate", "pl", "smart", "shp", "sub", "done", "pos"):
            self.drop_cache(kinds=HISTORY_PAGES | {"podcasts", "podcast"})
            top = (self.route or "").split("/")[0]
            if top in HISTORY_PAGES or (kind in ("sub", "done") and top in ("podcasts", "podcast")):
                if not (kind == "play" and top == "stats" and self.isActiveWindow() is False):
                    self.refresh_current()
            elif kind in ("fav", "rate"):
                w = self.stack.currentWidget()
                for t in w.findChildren(QWidget) if w else []:
                    if t.__class__.__name__ == "SongTable":
                        t.viewport().update()

    def _space(self):
        f = QApplication.focusWidget()
        if isinstance(f, QLineEdit) or (f and f.__class__.__name__ in ("QPlainTextEdit", "QTextEdit")):
            return
        self.ctx.player.toggle()

    def focus_search(self):
        if (self.route or "").split("/")[0] not in ("songs", "favs", "playlist", "smart", "group", "folder"):
            self.go("songs")
        w = self.stack.currentWidget()
        for e in w.findChildren(QLineEdit):
            if e.objectName() == "Search":
                e.setFocus()
                e.selectAll()
                return

    def toggle_fullscreen(self):
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    def show_full_lyrics(self):
        if self.full_lyrics.isVisible():
            self.full_lyrics.close_view()
        else:
            self.full_lyrics.open()

    # ---------------- dialogs ----------------
    def show_eq(self):
        from .dialogs import EqDialog
        EqDialog(self.ctx, self).exec()

    def edit_profile(self, prof):
        from .dialogs import ProfileEditor
        if prof is None:
            cur = self.ctx.player.profile()
            prof = cur if not cur.get("builtin") else None
        ProfileEditor(self.ctx, prof, self).exec()
        self.bar.update_modes()

    def edit_smart(self, sm):
        from .dialogs import SmartEditor
        SmartEditor(self.ctx, sm, self).exec()

    def add_peer(self):
        from .dialogs import AddPeerDialog
        AddPeerDialog(self.ctx, self).exec()

    def rename_list(self, kind, p):
        name = self.ctx.prompt("Rename", "Name", p["name"])
        if not name:
            return
        if kind == "smart":
            self.ctx.state.save_smart(dict(p, name=name))
        else:
            self.ctx.state.save_playlist(dict(p, name=name))

    def delete_list(self, kind, p):
        if not self.ctx.confirm("Delete “%s”?" % p["name"], "It will be removed on all your synced devices. "
                                "The songs stay in your library.", "Delete", danger=True):
            return
        if kind == "smart":
            self.ctx.state.save_smart(dict(p, **{"del": True}))
        else:
            self.ctx.state.save_playlist(dict(p, **{"del": True}))
        if self.route and self.route.endswith(p["id"]):
            self.go("songs")

    # ---------------- sync ----------------
    def sync_now(self, manual, connected_only=False):
        ctx = self.ctx
        only = None
        if connected_only:
            only = {d["id"] for d in ctx.core.link.connected_devices()}
            if not only:
                ctx.toast("None of your devices is connected right now")
                return
            ctx.toast("Syncing with " + ", ".join(d["name"] for d in ctx.core.link.connected_devices()) + "…")
        if not ctx.settings.get("peers"):
            if manual:
                ctx.toast("Add a device first (Settings → Sync)")
            return
        if not manual and not ctx.settings.get("autoSync", True):
            return

        def done(results):
            got = sum((r or {}).get("received", 0) for _, r, _ in results)
            errs = [e for _, _, e in results if e]
            if got:
                ctx.state.refresh()
            if manual:
                ctx.toast(("Synced — %s received" % plural(got, "change")) if not errs else "Sync problem: " + errs[0])
            if (self.route or "").startswith("settings"):
                self.go("settings/sync", push=False)
        ctx.run_bg(lambda: ctx.core.sync_peers(only), done=done)

    def _synced_in(self, n, peer):
        if n:
            self.ctx.state.refresh()
            self.ctx.toast("Synced with %s — %s" % (peer or "a device", plural(n, "change")))

    # ---------------- theme ----------------
    def retheme(self, route=None):
        ctx = self.ctx
        ctx.pal = Palette(ctx.settings)
        from . import icons
        icons._cache.clear()
        from .app import apply_look
        apply_look(QApplication.instance(), ctx)
        ctx.art.forget()
        for sp in (self.hsplit, self.vsplit):
            if sp._save_timer.isActive():
                sp._save()
        old = self.centralWidget()
        for w in list(self.cache.values()):
            w.deleteLater()
        self.build()
        old.deleteLater()
        self.route = None
        self.go(route or "songs", push=False)
        if ctx.platform_hooks:
            ctx.platform_hooks.theme_changed()
        from .app import update_launcher_icon
        update_launcher_icon(ctx.pal)

    # ---------------- closing ----------------
    # ---- is anything of the window on screen? Animations and timers stop when it isn't ----
    def on_screen(self):
        return self.isVisible() and not self.isMinimized()

    def _shown_changed(self):
        now = self.on_screen()
        if now != getattr(self, "_was_shown", None):
            self._was_shown = now
            self.ctx.bridge.shown.emit(now)
            # hidden or minimised for a while (playing from the tray, say): give back the memory the
            # covers and pictures take; they load again when the window comes back
            if not hasattr(self, "_trim_timer"):
                self._trim_timer = QTimer(self)
                self._trim_timer.setSingleShot(True)
                self._trim_timer.setInterval(30000)
                self._trim_timer.timeout.connect(self._trim_memory)
            if now:
                self._trim_timer.stop()
            else:
                self._trim_timer.start()

    def _trim_memory(self):
        if self.on_screen():
            return
        from ..core.util import release_memory
        art = getattr(self.ctx, "art", None)
        if art is not None:
            art.trim(4 << 20)
        from PySide6.QtGui import QPixmapCache
        QPixmapCache.clear()
        release_memory()

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QEvent.Type.WindowStateChange:
            QTimer.singleShot(0, self._shown_changed)

    def showEvent(self, e):
        super().showEvent(e)
        QTimer.singleShot(0, self._shown_changed)

    def hideEvent(self, e):
        super().hideEvent(e)
        QTimer.singleShot(0, self._shown_changed)

    def closeEvent(self, e):
        QApplication.instance().removeEventFilter(self)
        if self.viz_full is not None:
            self.viz_full.close()
        ctx = self.ctx
        ctx.settings["window"] = bytes(self.saveGeometry().toBase64()).decode()
        for sp in (self.hsplit, self.vsplit):
            if sp._save_timer.isActive():
                sp._save()
        ctx.player._persist_now()
        e.accept()
