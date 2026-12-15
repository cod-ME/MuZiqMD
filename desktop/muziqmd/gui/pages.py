"""Library pages: songs, browse (albums, artists, genres, moods, years...),
album and group pages, playlists, smart playlists, favourites, folders and SmartDJ."""
import os

from PySide6.QtCore import QAbstractListModel, QModelIndex, QRect, QSize, Qt, Signal
from PySide6.QtGui import QAction, QColor, QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QHBoxLayout, QLabel, QListView, QMenu, QPushButton,
                               QStyle, QStyledItemDelegate, QVBoxLayout, QWidget)

from ..core.library import FIELDS, album_order, filter_songs, group_songs, sort_songs
from ..core.shuffle import rand_int
from ..core.util import fmt_dur, norm, plural, sort_key
from . import icons
from .art import draw_cover, placeholder
from .bar import ArtButton
from .songtable import SongListPanel
from .widgets import FlowLayout, IconButton, ScrollPage, button, chip, label
from .metrics import px


# ---------------- cover grid ----------------
class GridModel(QAbstractListModel):
    def __init__(self):
        super().__init__()
        self.items = []   # dict(title, sub, song, route, songs)

    def set_items(self, items):
        self.beginResetModel()
        self.items = items
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return len(self.items)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        it = self.items[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return it["title"]
        if role == Qt.ItemDataRole.ToolTipRole:
            return it["title"] + ("\n" + it["sub"] if it.get("sub") else "")
        return None


class GridDelegate(QStyledItemDelegate):
    def __init__(self, ctx, view, cell=176, round_art=False):
        super().__init__(view)
        self.ctx, self.view, self.cell, self.round = ctx, view, cell, round_art

    def sizeHint(self, option, index):
        return QSize(self.cell, self.cell + px(50))

    def paint(self, p, option, index):
        it = index.model().items[index.row()]
        pal = self.ctx.pal
        g = px(6)
        r = option.rect.adjusted(g, g, -g, -g)
        size = r.width()
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if option.state & QStyle.StateFlag.State_MouseOver:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(pal.hover if not pal.light else "#00000010"))
            p.drawRoundedRect(option.rect.adjusted(1, 1, -1, -1), px(14), px(14))
        pm = self.ctx.art.get(it.get("song"), size) if it.get("song") else None
        if pm is None:
            pm = placeholder(it.get("seed") or it["title"], size, pal)
        art_rect = QRect(r.left(), r.top(), size, size)
        draw_cover(p, art_rect, pm, size / 2 if self.round else px(10))
        if it.get("done"):
            # a finished audiobook: a tick on its cover
            tick = icons.tick_badge(pal.accent, pal.on_accent, 24)
            tw = int(tick.width() / tick.devicePixelRatio())
            p.drawPixmap(art_rect.right() - tw - px(8), art_rect.top() + px(8), tick)
        f = QFont(option.font)
        f.setPixelSize(px(14))
        f.setWeight(QFont.Weight.DemiBold)
        p.setFont(f)
        fm = QFontMetrics(f)
        p.setPen(QColor(pal.text))
        p.drawText(QRect(r.left(), art_rect.bottom() + px(8), size, px(20)), int(Qt.AlignmentFlag.AlignLeft),
                   fm.elidedText(it["title"], Qt.TextElideMode.ElideRight, size))
        f2 = QFont(option.font)
        f2.setPixelSize(px(12))
        p.setFont(f2)
        p.setPen(QColor(pal.muted))
        p.drawText(QRect(r.left(), art_rect.bottom() + px(28), size, px(18)), int(Qt.AlignmentFlag.AlignLeft),
                   QFontMetrics(f2).elidedText(it.get("sub") or "", Qt.TextElideMode.ElideRight, size))
        p.restore()


class CoverGrid(QListView):
    def __init__(self, ctx, cell=176, round_art=False, scroll=True):
        super().__init__()
        self.ctx = ctx
        self.m = GridModel()
        self.setModel(self.m)
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setMovement(QListView.Movement.Static)
        self.setUniformItemSizes(True)
        self.setSpacing(px(4))
        self.setMouseTracking(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        cell = px(cell)
        self.base = cell
        self.dg = GridDelegate(ctx, self, cell, round_art)
        self.setItemDelegate(self.dg)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(self._open)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        ctx.art.ready.connect(lambda k: self.viewport().update())
        self.cell = cell
        self.scroll = scroll
        if not scroll:
            self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    def set_items(self, items):
        self.m.set_items(items)
        if not self.scroll:
            self._fit()

    def _fit(self):
        per = max(1, (self.viewport().width() or 800) // (self.cell + px(8)))
        rows = -(-len(self.m.items) // per) if self.m.items else 0
        self.setFixedHeight(rows * (self.cell + px(58)) + px(8))

    def _cells(self):
        # Covers grow or shrink a little so the row always fills the width (no ragged gap on the right).
        w = (self.viewport().width() or 800) - px(10)
        gap = px(8)
        per = max(1, round(w / (self.base + gap)))
        cell = max(px(96), min(int(self.base * 1.6), w // per - gap))
        if cell != self.cell:
            self.cell = self.dg.cell = cell
            self.doItemsLayout()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._cells()
        if not self.scroll:
            self._fit()

    def _open(self, idx):
        it = self.m.items[idx.row()]
        if it.get("route"):
            self.ctx.go(it["route"])

    def _menu(self, pos):
        idx = self.indexAt(pos)
        if not idx.isValid():
            return
        it = self.m.items[idx.row()]
        songs = it.get("songs") or []
        if songs:
            self.ctx.song_menu(songs, self, self.viewport().mapToGlobal(pos))


# ---------------- songs ----------------
class SongsPage(QWidget):
    def __init__(self, ctx, arg=None):
        super().__init__()
        self.ctx = ctx
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(0), px(0), px(0), px(0))
        self.panel = SongListPanel(ctx, "Songs", "Songs", default_sort=ctx.settings.get("songSort"))
        lay.addWidget(self.panel)
        if ctx.query:
            self.panel.filter.setText(ctx.query)
        self.refresh()

    def refresh(self):
        L = self.ctx.L
        self.panel.set_songs(L.songs)
        if not L.songs:
            self.panel.set_empty("Your library is empty. Add a music folder in Settings — everything inside it, "
                                 "subfolders included, will show up here.")


# ---------------- browse ----------------
BROWSE_TABS = [("album", "Albums"), ("artist", "Artists"), ("genre", "Genres"), ("mood", "Moods"), ("year", "Years"),
               ("decade", "Decades"), ("composer", "Composers"), ("codec", "Formats")]


class BrowsePage(QWidget):
    def __init__(self, ctx, arg=None):
        super().__init__()
        self.ctx = ctx
        self.field = arg if arg in dict(BROWSE_TABS) else ctx.settings.get("browseTab", "album")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(28), px(22), px(28), px(0))
        lay.setSpacing(px(12))
        top = QHBoxLayout()
        top.addWidget(label("Browse", "PageTitle"))
        top.addStretch(1)
        self.sort = QComboBox()
        for k, v in (("name", "By name"), ("plays", "Most played"), ("added", "Recently added"), ("year", "By year"),
                     ("count", "Most songs")):
            self.sort.addItem(v, k)
        i = self.sort.findData(ctx.settings.get("browseSort", "name"))
        self.sort.setCurrentIndex(max(0, i))
        self.sort.currentIndexChanged.connect(self._sort_changed)
        top.addWidget(self.sort)
        lay.addLayout(top)
        tabs = FlowLayout(None, 6)      # wraps onto two lines in a narrow window
        self.chips = {}
        for f, text in BROWSE_TABS:
            c = chip(text, f == self.field, lambda _=False, f=f: self.set_field(f))
            self.chips[f] = c
            tabs.addWidget(c)
        lay.addLayout(tabs)
        self.grid = CoverGrid(ctx)
        lay.addWidget(self.grid, 1)
        self.refresh()

    def set_field(self, f):
        self.field = f
        self.ctx.settings["browseTab"] = f
        for k, c in self.chips.items():
            c.setChecked(k == f)
        self.refresh()

    def _sort_changed(self):
        self.ctx.settings["browseSort"] = self.sort.currentData()
        self.refresh()

    def refresh(self):
        L = self.ctx.L
        groups = group_songs(L.songs, self.field, L)
        how = self.sort.currentData()

        def plays(g):
            return sum(L.stat(s)["plays"] for s in g["songs"])
        if how == "plays":
            groups.sort(key=lambda g: -plays(g))
        elif how == "added":
            groups.sort(key=lambda g: -max(s.a or 0 for s in g["songs"]))
        elif how == "year":
            groups.sort(key=lambda g: (-(max(s.year or 0 for s in g["songs"])), sort_key(g["label"])))
        elif how == "count":
            groups.sort(key=lambda g: -len(g["songs"]))
        else:
            groups.sort(key=lambda g: sort_key(FIELDS["artist"]["sort"](g["songs"][0], L) if self.field == "artist"
                                               else g["label"]))
        items = []
        for g in groups:
            songs = g["songs"]
            rep = max(songs, key=lambda s: (bool(s.t.get("pic") or s.cv or s.artCache or s.artOverride), L.stat(s)["plays"]))
            if self.field == "album":
                yr = max(s.year or 0 for s in songs)
                sub = g["sub"] + (" · %d" % yr if yr else "")
                route = "album/" + g["id"]
            else:
                sub = plural(len(songs), "song")
                if self.field == "artist":
                    sub = plural(len({s.albumKey for s in songs}), "album") + " · " + sub
                route = "group/%s/%s" % (self.field, g["label"])
            items.append({"title": g["label"], "sub": sub, "song": rep, "route": route, "songs": songs, "seed": g["id"]})
        self.grid.set_items(items)


class AlbumPage(QWidget):
    def __init__(self, ctx, key):
        super().__init__()
        self.ctx, self.key = ctx, key
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(0), px(0), px(0), px(0))
        self.hero = ArtButton(ctx, 180)
        edit = button("Edit album info", None, "edit", ctx, self._edit)
        self.panel = SongListPanel(ctx, "", "", hero=self.hero, show_tools=False, sortable=False, groupable=False,
                                   actions=[edit])
        self.panel.table.model_.set_columns(["track", "title", "artist", "duration", "plays", "rating"])
        self.panel.table._apply_widths()
        lay.addWidget(self.panel)
        self.refresh()

    def refresh(self):
        L = self.ctx.L
        songs = album_order([s for s in L.all_songs if s.albumKey == self.key])
        self.songs = songs
        if not songs:
            self.panel.title.setText("Album not found")
            self.panel.set_songs([])
            return
        s0 = songs[0]
        self.hero.set_song(s0)
        self.panel.title.setText(s0.album)
        self.panel.source_label = s0.album
        self.panel.table.source_label = s0.album
        bits = [s0.albumArtist]
        yr = max(s.year or 0 for s in songs)
        if yr:
            bits.append(str(yr))
        if s0.genre:
            bits.append(s0.genres[0] if s0.genres else s0.genre)
        self.panel.set_songs(songs)
        self.panel.sub.setText(" · ".join(bits + [self.panel.summary(songs)]))

    def _edit(self):
        if self.songs:
            self.ctx.edit(self.songs)


class GroupPage(QWidget):
    """Every song for one artist, genre, mood, year, decade, composer or format."""

    def __init__(self, ctx, arg):
        super().__init__()
        self.ctx = ctx
        self.field, _, self.value = arg.partition("/")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(0), px(0), px(0), px(0))
        self.hero = ArtButton(ctx, 150)
        radio = button("Station", None, "dj", ctx, self._station, tip="SmartDJ station from these songs")
        self.panel = SongListPanel(ctx, self.value, self.value, hero=self.hero, actions=[radio],
                                   default_sort=[{"field": "year", "dir": 1}, {"field": "album", "dir": 1},
                                                 {"field": "track", "dir": 1}])
        lay.addWidget(self.panel)
        self.refresh()

    def refresh(self):
        L = self.ctx.L
        F = FIELDS.get(self.field)
        if F is None:
            return
        n = norm(self.value)
        songs = [s for s in L.songs if any(norm(k) == n for k in (F["group"](s, L) if "group" in F else [F["get"](s, L)]))]
        self.songs = songs
        if songs:
            self.hero.set_song(max(songs, key=lambda s: (bool(s.t.get("pic") or s.cv or s.artCache), L.stat(s)["plays"])))
        label_ = {"artist": "Artist", "genre": "Genre", "mood": "Mood", "year": "Year", "decade": "Decade",
                  "composer": "Composer", "codec": "Format", "albumArtist": "Album artist", "folder": "Folder"}.get(self.field, "")
        self.panel.set_songs(songs)
        albums = len({s.albumKey for s in songs})
        self.panel.sub.setText("%s · %s · %s" % (label_, plural(albums, "album"), self.panel.summary(songs)))

    def _station(self):
        if self.songs:
            self.ctx.station(self.value, self.songs[:40])


class FavsPage(QWidget):
    def __init__(self, ctx, arg=None):
        super().__init__()
        self.ctx = ctx
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(0), px(0), px(0), px(0))
        self.panel = SongListPanel(ctx, "Favourites", "Favourites")
        lay.addWidget(self.panel)
        self.refresh()

    def refresh(self):
        L = self.ctx.L
        songs = [s for s in L.all_songs if L.stat(s)["fav"]]
        self.panel.set_songs(songs)
        self.panel.set_empty("Songs you mark with ♥ show up here.")


class PlaylistPage(QWidget):
    def __init__(self, ctx, pid):
        super().__init__()
        self.ctx, self.pid = ctx, pid
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(0), px(0), px(0), px(0))
        more = IconButton(ctx, "more", "Playlist options", 20, self._menu)
        self.panel = SongListPanel(ctx, "", "", reorder=self._reorder, sortable=True, groupable=False, actions=[more])
        self.panel.table.on_remove = self._remove
        self.panel.table.playlist = pid
        lay.addWidget(self.panel)
        self.more = more
        self.refresh()

    def pl(self):
        return self.ctx.state.playlists.get(self.pid)

    def refresh(self):
        pl = self.pl()
        if not pl or pl.get("del"):
            self.panel.title.setText("Playlist not found")
            self.panel.set_songs([])
            return
        self.panel.title.setText(pl["name"])
        self.panel.source_label = pl["name"]
        self.panel.table.source_label = pl["name"]
        songs = self.ctx.playlist_songs(pl)
        self.panel.set_songs(songs)
        missing = len(pl.get("items") or []) - len(songs)
        if missing > 0:
            self.panel.sub.setText(self.panel.sub.text() + " · %d not on this device" % missing)
        self.panel.set_empty("This playlist is empty. Right-click songs anywhere and choose “Add to playlist”.")

    def _reorder(self, new_rows, rows, to):
        if self.panel.filter.text().strip() or self.panel.sort_box.currentData():
            self.ctx.toast("Clear the filter and sorting to reorder")
            return
        pl = self.pl()
        keys = [self.ctx.playlist_key(pl, s) for s in new_rows if not isinstance(s, tuple)]
        others = [k for k in pl.get("items") or [] if k not in keys]  # songs not on this device keep their place at the end
        self.ctx.state.save_playlist(dict(pl, items=keys + others))

    def _remove(self, songs):
        pl = self.pl()
        drop = {self.ctx.playlist_key(pl, s) for s in songs}
        self.ctx.state.save_playlist(dict(pl, items=[k for k in pl.get("items") or [] if k not in drop]))
        self.ctx.toast("Removed %s" % plural(len(songs), "song"))

    def _menu(self):
        pl = self.pl()
        if not pl:
            return
        m = QMenu(self)
        a = QAction("Rename…", m)
        a.triggered.connect(lambda: self.ctx.win.rename_list("pl", pl))
        m.addAction(a)
        a = QAction("Delete playlist", m)
        a.triggered.connect(lambda: self.ctx.win.delete_list("pl", pl))
        m.addAction(a)
        m.exec(self.more.mapToGlobal(self.more.rect().bottomLeft()))


class SmartPage(QWidget):
    def __init__(self, ctx, sid):
        super().__init__()
        self.ctx, self.sid = ctx, sid
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(0), px(0), px(0), px(0))
        edit = button("Edit filter", None, "filter", ctx, lambda: ctx.win.edit_smart(self.sm()))
        self.panel = SongListPanel(ctx, "", "", actions=[edit])
        lay.addWidget(self.panel)
        self.refresh()

    def sm(self):
        return self.ctx.state.smart.get(self.sid)

    def refresh(self):
        sm = self.sm()
        if not sm or sm.get("del"):
            self.panel.title.setText("Smart playlist not found")
            return
        L = self.ctx.L
        songs = filter_songs(L.all_songs, sm.get("q") or "", L)
        if sm.get("sort"):
            songs = sort_songs(songs, sm["sort"], L)
        self.panel.title.setText(sm["name"])
        self.panel.source_label = sm["name"]
        self.panel.table.source_label = sm["name"]
        self.panel.set_songs(songs)
        self.panel.sub.setText(self.panel.sub.text() + " · " + (sm.get("q") or "everything"))


class FolderPage(ScrollPage):
    def __init__(self, ctx, path):
        super().__init__(margins=(0, 0, 0, 0))
        self.ctx, self.path = ctx, path.rstrip("/") or path
        self.setWidgetResizable(True)
        self.refresh()

    def refresh(self):
        self.clear()
        ctx, L = self.ctx, self.ctx.L
        roots = [r.rstrip("/") for r in ctx.settings.get("roots") or []]
        root = next((r for r in roots if self.path == r or self.path.startswith(r + "/")), "")
        prefix = self.path + "/"
        inside = [s for s in L.all_songs if s.p.startswith(prefix)]
        here = [s for s in inside if "/" not in s.p[len(prefix):]]
        subs = {}
        for s in inside:
            rest = s.p[len(prefix):]
            if "/" in rest:
                subs.setdefault(rest.split("/")[0], []).append(s)
        head = QWidget()
        hl = QVBoxLayout(head)
        hl.setContentsMargins(px(28), px(20), px(28), px(0))
        hl.setSpacing(px(8))
        crumbs = QHBoxLayout()
        crumbs.setSpacing(px(2))
        if root:
            acc = root
            b = button(os.path.basename(root) or root, "link", on=lambda _=False, p=root: ctx.go("folder/" + p))
            crumbs.addWidget(b)
            for part in [x for x in self.path[len(root):].split("/") if x]:
                acc += "/" + part
                crumbs.addWidget(label("/", faint=True))
                crumbs.addWidget(button(part, "link", on=lambda _=False, p=acc: ctx.go("folder/" + p)))
        crumbs.addStretch(1)
        hl.addLayout(crumbs)
        self.lay.addWidget(head)
        if subs:
            box = QWidget()
            flow = FlowLayout(box, 8)
            box.setContentsMargins(px(28), px(0), px(28), px(0))
            for name in sorted(subs, key=str.lower):
                b = QPushButton("  %s  ·  %d" % (name, len(subs[name])))
                b.setIcon(icons.icon("folder", ctx.pal.muted, 16))
                b.setProperty("chip", True)
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                b.clicked.connect(lambda _=False, p=prefix + name: ctx.go("folder/" + p))
                flow.addWidget(b)
            self.lay.addWidget(box)
        panel = SongListPanel(ctx, os.path.basename(self.path) or self.path, "Folder: " + os.path.basename(self.path),
                              default_sort=[{"field": "folder", "dir": 1}, {"field": "track", "dir": 1},
                                            {"field": "file", "dir": 1}])
        panel.setMinimumHeight(px(520))
        panel.set_songs(inside)
        if subs and here:
            panel.group_box.setCurrentIndex(panel.group_box.findData("folder"))
        panel.sub.setText("%s here · %s" % (plural(len(here), "song"), panel.summary(inside)) if subs else panel.summary(inside))
        self.lay.addWidget(panel, 1)
        if not inside:
            self.lay.addWidget(label("No music in this folder.", muted=True))


# ---------------- SmartDJ ----------------
class DJPage(ScrollPage):
    def __init__(self, ctx, arg=None):
        super().__init__()
        self.ctx = ctx
        self.refresh()

    def card(self, title, sub, ic, fn, big=False):
        b = QPushButton()
        b.setObjectName("Station")
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setFixedSize(px(300) if big else px(230), px(96) if big else px(84))
        lay = QHBoxLayout(b)
        lay.setContentsMargins(px(14), px(10), px(14), px(10))
        lay.setSpacing(px(12))
        ico = QLabel()
        ico.setPixmap(icons.pixmap(ic, self.ctx.pal.accent, 30 if big else 24))
        ico.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        lay.addWidget(ico)
        txt = QVBoxLayout()
        txt.setSpacing(px(2))
        t = label(title, "SubTitle")
        s = label(sub, muted=True)
        s.setWordWrap(True)
        for w in (t, s):
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            txt.addWidget(w)
        lay.addLayout(txt, 1)
        b.clicked.connect(fn)
        return b

    def _match_section(self, cur, mix):
        """Stations that follow one thing: tempo, melody or lyrics."""
        ctx, dj = self.ctx, self.ctx.core.dj
        seeds = [cur] if cur is not None and not (cur.podcast or cur.book) else (mix[:8] or [])
        if not seeds:
            return
        about = ("“%s”" % cur.title) if seeds and seeds[0] is cur else "your mix"
        an = ctx.core.analysis.get(seeds[0].key) or {}
        bpm = seeds[0].bpm or an.get("bpm")
        cards = []
        n_tempo, n_mel, n_lyr = dj.coverage("tempo"), dj.coverage("melody"), dj.coverage("lyrics")

        def need_analysis():
            ctx.toast("SmartDJ needs to listen to your songs first — starting the analysis")
            ctx.start_analysis()
        cards.append(self.card("Same tempo", ("%d BPM, like %s" % (bpm, about)) if bpm and n_tempo > 20 else
                               "Analyse songs first", "speed",
                               (lambda: ctx.station("tempo of " + about, seeds, mode="tempo")) if bpm and n_tempo > 20
                               else need_analysis))
        cards.append(self.card("Similar melody", ("Key and notes of %s" % (an.get("key") or about))
                               if an.get("chroma") and n_mel > 20 else "Analyse songs first", "note",
                               (lambda: ctx.station("melody of " + about, seeds, mode="melody"))
                               if an.get("chroma") and n_mel > 20 else need_analysis))
        lyr_ready = n_lyr > 20 and (dj.lyr.load().get(seeds[0].key) if dj.lyr else None)

        def lyrics_station():
            if lyr_ready:
                ctx.station("lyrics like " + about, seeds, mode="lyrics")
            else:
                ctx.build_lyrics_index(then=lambda: ctx.station("lyrics like " + about, seeds, mode="lyrics"))
        cards.append(self.card("Similar lyrics", "Songs about the same things" if lyr_ready else
                               ("Reads your lyrics first" if n_lyr <= 20 else "No lyrics for this one yet"), "lyrics",
                               lyrics_station))
        self.section("Match by", cards)

    def _analysis_row(self):
        """How much of the library SmartDJ has listened to, with Analyse / Stop and the lyrics index."""
        ctx = self.ctx
        box = QWidget()
        box.setObjectName("DJAnalysis")
        row = FlowLayout(box, 8)
        row.setSpacing(px(8))
        self.an_label = label("", muted=True)
        row.addWidget(self.an_label)
        self.an_go = button("Analyse songs", "primary", "speed", ctx, self._analyse)
        self.an_go.setToolTip("Work out every song’s BPM, key and melody from the audio, for the tempo and melody "
                              "stations. Runs in the background; results sync to your other devices.")
        self.an_stop = button("Stop analysing", "danger", on=lambda: (ctx.stop_analysis(), self._an_update()))
        self.an_lyr = button("Index lyrics", "ghost", "lyrics", ctx, lambda: ctx.build_lyrics_index(then=self.refresh))
        self.an_lyr.setToolTip("Read the lyrics you have so “Similar lyrics” can match songs by their words")
        for b in (self.an_go, self.an_stop, self.an_lyr):
            row.addWidget(b)
        self.lay.addWidget(box)
        from PySide6.QtCore import QTimer
        self.an_timer = QTimer(self)
        self.an_timer.setInterval(1000)
        self.an_timer.timeout.connect(self._an_update)
        self._an_was = None
        self._an_update()

    def _analyse(self):
        self.ctx.start_analysis()
        self._an_update()

    def _an_update(self):
        ctx = self.ctx
        try:
            job = getattr(ctx, "analysis_job", None)
            prog = getattr(ctx, "analysis_progress", None)
            songs = [s for s in ctx.L.songs if not s.remote and not s.podcast]
            if job and prog:
                text = "Listening to your songs: %d of %d done" % (prog[0], prog[1])
            else:
                left = len(ctx.core.analysis.todo(songs))
                text = ("All %s analysed for tempo and melody." % plural(len(songs), "song")) if not left else \
                    "%s of %s analysed for tempo and melody." % (plural(len(songs) - left, "song"), len(songs))
            self.an_label.setText(text)
            self.an_go.setVisible(not job and text.find("All ") != 0)
            self.an_stop.setVisible(bool(job))
            if job and not self.an_timer.isActive():
                self.an_timer.start()
            elif not job and self.an_timer.isActive():
                self.an_timer.stop()
                self.refresh()      # finished: the tempo and melody stations can light up
        except RuntimeError:
            pass

    def _search_artist(self, name, anchor):
        """An artist SmartDJ suggests that you don't have: look them up."""
        from urllib.parse import quote_plus
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        q = quote_plus(name)
        m = QMenu(self)
        m.addSection(name)
        for text, url in (("Search the web", "https://www.google.com/search?q=%s+music" % q),
                          ("YouTube", "https://www.youtube.com/results?search_query=%s" % q),
                          ("Bandcamp", "https://bandcamp.com/search?q=%s&item_type=b" % q),
                          ("Last.fm", "https://www.last.fm/search/artists?q=%s" % q),
                          ("Deezer", "https://www.deezer.com/search/%s/artist" % quote_plus(name).replace("+", "%20"))):
            m.addAction(icons.icon("search", self.ctx.pal.text, 16), text, lambda u=url: QDesktopServices.openUrl(QUrl(u)))
        m.addSeparator()
        m.addAction(icons.icon("dj", self.ctx.pal.text, 16), "Find in your library", lambda: self._find_in_library(name))
        m.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))

    def _find_in_library(self, name):
        ctx = self.ctx
        ctx.go("songs")
        w = ctx.win.stack.currentWidget()
        from PySide6.QtWidgets import QLineEdit
        for e in w.findChildren(QLineEdit):
            if e.objectName() == "Search":
                e.setText(name)
                e.setFocus()
                return

    def section(self, title, cards):
        if title:
            self.lay.addWidget(label(title, "SectionTitle", wrap=True))
        box = QWidget()
        flow = FlowLayout(box, 10)
        for c in cards:
            flow.addWidget(c)
        self.lay.addWidget(box)

    def refresh(self):
        self.clear()
        ctx, L, dj = self.ctx, self.ctx.L, self.ctx.core.dj
        self.lay.addWidget(label("SmartDJ", "PageTitle"))
        self.lay.addWidget(label("Endless stations built from your own library: similar genres and moods, related artists, "
                                 "and songs you tend to play together. Artists are kept apart.", muted=True, wrap=True))
        if not L.songs:
            self.lay.addWidget(label("Add some music first.", muted=True))
            self.lay.addStretch(1)
            return
        self._analysis_row()
        lead = []
        cur = ctx.player.current
        if cur is not None and not cur.podcast:
            lead.append(self.card("More like this", "%s, %s" % (cur.title, cur.artist), "dj",
                                  lambda: ctx.station("like " + cur.title, [cur]), True))
        mix = dj.recent_top(90, 25)
        if len(mix) >= 3:
            lead.append(self.card("Your mix", "Built around what you play most", "heart", lambda: ctx.station("Your mix", mix), True))
            lead.append(self.card("Deep cuts", "Like your favourites, but rarely played", "smart",
                                  lambda: ctx.station("Deep cuts", mix, deep=True), True))
        else:
            def surprise():
                s = dj.random_song()
                ctx.station("from " + s.artist, [s], start_with_seed=True)
            lead.append(self.card("Surprise me", "A station from a random corner of your library", "shuffle", surprise, True))
            favs = [s for s in L.songs if L.stat(s)["fav"]]
            if favs:
                lead.append(self.card("Favourites radio", "Around the songs you love", "heart",
                                      lambda: ctx.station("Favourites", favs[:25]), True))
        self.section("", lead)
        self._match_section(cur, mix)
        moods = dj.top_by("moods", 10)
        if moods:
            self.section("Moods", [self.card(m, plural(len([s for s in L.songs if m in s.moods]), "song"), "dj",
                                             lambda _=False, m=m: ctx.station(m, [s for s in L.songs if m in s.moods][:30]))
                                   for m in moods])
        else:
            self.lay.addWidget(label("Moods", "SectionTitle", wrap=True))
            self.lay.addWidget(label("No moods yet. Turn on “Find moods online” in Settings, or add moods in any song’s "
                                     "Edit info.", muted=True, wrap=True))
        genres = dj.top_by("genres", 12)
        if genres:
            self.section("Genres", [self.card(g, plural(len([s for s in L.songs if g in s.genres]), "song"), "tag",
                                              lambda _=False, g=g: ctx.station(g, [s for s in L.songs if g in s.genres][:40]))
                                    for g in genres])
        decades = sorted({s.year // 10 * 10 for s in L.songs if s.year}, reverse=True)[:8]
        if len(decades) > 1:
            self.section("Time machine", [self.card("%ds" % d, plural(len([s for s in L.songs if s.year // 10 * 10 == d]), "song"),
                                                    "calendar",
                                                    lambda _=False, d=d: ctx.station("%ds" % d, [s for s in L.songs
                                                                                                 if s.year // 10 * 10 == d][:40]))
                                          for d in decades])
        if cur is not None and not cur.podcast and ctx.settings.get("onlineDj") is not False:
            holder = QWidget()
            hl = QVBoxLayout(holder)
            hl.setContentsMargins(px(0), px(0), px(0), px(0))
            self.lay.addWidget(holder)
            artist = cur.artists[0] if cur.artists else cur.artist

            def show(names):
                if not names or not holder.isVisible() and holder.parent() is None:
                    return
                have = {norm(s.artists[0] if s.artists else s.artist) for s in L.songs}
                inlib = [n for n in names if norm(n) in have]
                missing = [n for n in names if norm(n) not in have][:12]
                hl.addWidget(label("Artists like " + cur.artist, "SectionTitle", wrap=True))
                if inlib:
                    box = QWidget()
                    flow = FlowLayout(box, 6)
                    for n in inlib:
                        flow.addWidget(chip(n, False, lambda _=False, n=n: ctx.go("group/artist/" + n)))
                    hl.addWidget(box)
                if missing:
                    hl.addWidget(label("Not in your library yet — click a name to look them up:", muted=True, wrap=True))
                    box = QWidget()
                    flow = FlowLayout(box, 6)
                    for n in missing:
                        c = chip(n, False)
                        c.setCheckable(False)
                        c.setProperty("ghostchip", True)
                        c.setToolTip("Look up %s on the web" % n)
                        c.clicked.connect(lambda _=False, n=n, c=c: self._search_artist(n, c))
                        flow.addWidget(c)
                    hl.addWidget(box)
            ctx.run_bg(lambda: ctx.core.related.fetch(artist), done=show, error=lambda e: None)
        self.lay.addStretch(1)
