"""MuZiqMD-TUI: MuZiqMD in the terminal, in the spirit of ncmpcpp (`muziqmd-tui` with no arguments).

Screens (number keys, or Tab):
  1 Queue · 2 Browse (your folders) · 3 Search · 4 Library (artist / album / song columns)
  5 Playlists · 6 Lyrics · 7 Tag editor · 8 Visualizer · 9 SmartDJ · 0 Keyboard shortcuts
Same library, history, playlists, settings and audio engine as the desktop app."""
import curses
import locale
import os
import sys
import threading
import time
import unicodedata

from .core.library import EDITABLE, FIELDS, NUMERIC_FIELDS, filter_songs
from .core.util import fmt_dur, norm, plural, sort_name

SCREENS = ["Queue", "Browse", "Search", "Library", "Playlists", "Lyrics", "Tag editor", "Visualizer", "SmartDJ", "Keys"]
SHORT = ["Queue", "Files", "Find", "Lib", "Lists", "Lyrics", "Tags", "Viz", "DJ", "Keys"]
# Every key the terminal player knows (screen 0 lists them all; ? shows them over any screen).
HELP = [
    ("Screens", ""),
    ("1 2 3 4 5", "queue · browse your folders · search · library columns · playlists"),
    ("6 7 8 9 0", "lyrics · tag editor · visualizer · SmartDJ · these keyboard shortcuts"),
    ("Tab  Shift-Tab", "next / previous screen"),
    ("l  v", "jump to the lyrics · the visualizer"),
    ("?  F1", "show the shortcuts over the current screen (any key closes them)"),
    ("q", "quit (the queue and position are kept for next time)"),
    ("Moving around", ""),
    ("↑ ↓  j k", "move up / down"),
    ("PgUp PgDn", "a page up / down"),
    ("Home End  g G", "top / bottom (g in the library cycles the first column instead)"),
    ("Enter", "play the selected song (folders: open; tag editor: change the field)"),
    ("/", "find in the list"),
    ("n  N", "next / previous match"),
    ("Ctrl-L", "redraw the screen"),
    ("Playing", ""),
    ("p", "play / pause"),
    ("s", "stop (pause and go back to the start)"),
    ("> .  < ,", "next / previous song"),
    ("f ]  →", "seek forward (Settings → seek step; → seeks on screens without columns)"),
    ("b [  ←", "seek back"),
    ("+ =  -", "volume up / down"),
    ("r", "repeat: off → all → this song"),
    ("z  Z", "shuffle on / off · reshuffle"),
    ("x", "crossfade on / off (off = gapless)"),
    ("t", "sleep timer: end of song → 15 → 30 → 60 minutes → off"),
    ("Songs and the queue", ""),
    ("Space  a", "add the selection to the queue (and move down)"),
    ("A", "play the selection next"),
    ("*", "favourite / not a favourite"),
    ("e", "edit the tags of the selected song (or the playing one)"),
    ("D", "SmartDJ station from the selected song"),
    ("o", "show the playing song in the queue"),
    ("Queue (1)", ""),
    ("Enter", "play this song"),
    ("d  Delete", "remove from the queue"),
    ("c", "clear everything after the current song"),
    ("J  K", "move the song down / up"),
    ("Browse (2)", ""),
    ("Enter  →  l", "open a folder · play a song (with the rest of the folder after it)"),
    ("Backspace  ←  h", "up a folder"),
    ("Search (3)", ""),
    ("i", "type a new search (opens by itself when you come to the screen)"),
    ("Library (4)", ""),
    ("←  →  h  l", "move between the columns"),
    ("g", "first column: artist → album artist → genre → year → mood"),
    ("Enter", "play what's selected (a song: the album from that song)"),
    ("Playlists (5)", ""),
    ("←  →  h  l", "move between the lists and their songs"),
    ("Lyrics (6)", ""),
    ("↑ ↓  j k", "scroll (synced lyrics follow the song again after a moment)"),
    ("Tag editor (7)", ""),
    ("Enter", "change the selected field"),
    ("u", "undo all your edits to this song"),
    ("SmartDJ (9)", ""),
    ("Enter", "start a station from the playing song, matched by the selected way"),
    ("While typing (find, search, tags)", ""),
    ("Enter  Esc", "done · cancel"),
    ("Backspace  Ctrl-U", "delete a letter · clear"),
]


# ---------------------------------------------------------------- text helpers
_CW = {}


def _cw(ch):
    w = _CW.get(ch)
    if w is None:
        w = _CW[ch] = 2 if unicodedata.east_asian_width(ch) in "WF" else (0 if unicodedata.combining(ch) else 1)
    return w


def width(s):
    """Terminal cells a string takes (wide characters 2, combining marks 0)."""
    if s.isascii():
        return len(s)
    # most text here (box drawing, bars, accented letters) is one cell a character: count only the rest
    return len(s) + sum(_cw(ch) - 1 for ch in set(s) if _cw(ch) != 1 for _ in range(s.count(ch)))


def fit(s, w, right=False):
    """Cut or pad text to exactly w terminal cells."""
    s = (s or "").replace("\n", " ").replace("\t", " ")
    if w <= 0:
        return ""
    if width(s) > w:
        out, n = "", 0
        for ch in s:
            cw = _cw(ch)
            if n + cw > w - 1:
                break
            out += ch
            n += cw
        s = out + "…"
    pad = w - width(s)
    return (" " * pad + s) if right else (s + " " * pad)


# ---------------------------------------------------------------- list widget
class ListView:
    def __init__(self):
        self.items = []
        self.sel = 0
        self.top = 0
        self.find = ""

    def set(self, items, keep=True):
        cur = self.items[self.sel] if keep and self.items and 0 <= self.sel < len(self.items) else None
        self.items = items
        if cur is not None and cur in items:
            self.sel = items.index(cur)
        self.sel = max(0, min(self.sel, len(items) - 1))

    def current(self):
        return self.items[self.sel] if self.items and 0 <= self.sel < len(self.items) else None

    def move(self, d, h):
        if not self.items:
            return
        self.sel = max(0, min(len(self.items) - 1, self.sel + d))

    def go(self, i):
        if self.items:
            self.sel = max(0, min(len(self.items) - 1, i))

    def scroll_into(self, h):
        if self.sel < self.top:
            self.top = self.sel
        elif self.sel >= self.top + h:
            self.top = self.sel - h + 1
        self.top = max(0, min(self.top, max(0, len(self.items) - h)))

    def draw(self, tui, y, x, h, w, render, active=True):
        self.scroll_into(h)
        for row in range(h):
            i = self.top + row
            if i >= len(self.items):
                tui.put(y + row, x, " " * w)
                continue
            text, attr = render(self.items[i], w)
            if i == self.sel:
                attr = (attr | curses.A_REVERSE) if active else (attr | curses.A_BOLD | curses.A_UNDERLINE)
            tui.put(y + row, x, fit(text, w), attr)
        # scrollbar
        if len(self.items) > h and w > 2:
            frac = self.top / max(1, len(self.items) - h)
            pos = y + int(frac * (h - 1))
            tui.put(pos, x + w - 1, "▐", tui.c_dim)

    def search(self, text_of, query, d=1):
        if not query or not self.items:
            return False
        q = norm(query)
        n = len(self.items)
        for k in range(1, n + 1):
            i = (self.sel + d * k) % n
            if q in norm(text_of(self.items[i])):
                self.sel = i
                return True
        return False


def song_line(tui, s, w, playing=False):
    dur = fmt_dur(s.dur) if s.dur else ""
    star = "♥" if tui.L.stat(s)["fav"] else " "
    mark = "▶" if playing else " "
    rest = w - 2 - 2 - 7
    a = max(10, int(rest * 0.42))
    b = max(8, int(rest * 0.30))
    c = max(0, rest - a - b - 2)
    text = mark + star + " " + fit(s.title, a) + " " + fit(s.artist, b) + " " + fit(s.album, c) + " " + fit(dur, 6, True)
    attr = tui.c_play | curses.A_BOLD if playing else 0
    return text, attr


# ---------------------------------------------------------------- screens
class Screen:
    fps = 0     # screens that animate redraw this often (the rest when something changes)
    name = ""
    columns = False

    def __init__(self, tui):
        self.tui = tui

    def lists(self):
        return []

    def active(self):
        ls = self.lists()
        return ls[0] if ls else None

    def selected_song(self):
        lv = self.active()
        it = lv.current() if lv else None
        return it if hasattr(it, "key") and hasattr(it, "title") else None

    def selected_songs(self):
        s = self.selected_song()
        return [s] if s else []

    def text_of(self, it):
        return getattr(it, "title", None) and "%s %s %s" % (it.title, it.artist, it.album) or str(it)

    def enter(self):
        pass

    def key(self, k):
        return False

    def draw(self, y, h, w):
        pass


class QueueScreen(Screen):
    name = "Queue"

    def __init__(self, tui):
        super().__init__(tui)
        self.lv = ListView()

    def lists(self):
        return [self.lv]

    def draw(self, y, h, w):
        P = self.tui.P
        self.lv.set(list(range(len(P.order))))
        if not P.order:
            self.tui.put(y + 1, 2, "The queue is empty. Find something in Browse (2), Search (3) or Library (4).",
                         self.tui.c_dim)
            return
        head = "%s · %s" % (plural(len(P.order), "song"), P.source_label or "")
        self.tui.put(y, 0, fit(" " + head, w), self.tui.c_dim)
        self.lv.draw(self.tui, y + 1, 0, h - 1, w,
                     lambda i, ww: song_line(self.tui, P.order[i], ww, i == P.pos))

    def selected_song(self):
        i = self.lv.current()
        return self.tui.P.order[i] if i is not None and i < len(self.tui.P.order) else None

    def text_of(self, i):
        s = self.tui.P.order[i]
        return "%s %s %s" % (s.title, s.artist, s.album)

    def key(self, k):
        P = self.tui.P
        i = self.lv.current()
        if k in ("\n", curses.KEY_ENTER) and i is not None:
            P.jump(i)
        elif k in ("d", curses.KEY_DC) and i is not None:
            P.remove_at(i)
        elif k == "c":
            P.clear_up_next()
            self.tui.flash("Cleared everything after the current song")
        elif k in ("J", "K") and i is not None:
            j = i + (1 if k == "J" else -1)
            if 0 <= j < len(P.order):
                P.move(i, j)
                self.lv.sel = j
        elif k == "o":
            self.lv.go(P.pos)
        else:
            return False
        return True


class BrowseScreen(Screen):
    """Your folders, as they are on disk."""
    name = "Browse"

    def __init__(self, tui):
        super().__init__(tui)
        self.lv = ListView()
        self.path = None
        self.history = []

    def lists(self):
        return [self.lv]

    def _tree(self):
        L = self.tui.L
        roots = [r.rstrip("/") for r in (self.tui.core.settings.get("roots") or [])]
        dirs, songs = {}, {}
        for s in L.all_songs:
            if s.remote:
                continue
            d = s.p.rsplit("/", 1)[0]
            songs.setdefault(d, []).append(s)
            root = next((r for r in roots if d == r or d.startswith(r + "/")), None)
            if root is None:
                continue
            while d != root and "/" in d:
                parent = d.rsplit("/", 1)[0]
                dirs.setdefault(parent, set()).add(d)
                d = parent
        return roots, dirs, songs

    def entries(self):
        roots, dirs, songs = self._tree()
        if self.path is None:
            return [("dir", r) for r in roots]
        out = [("up", None)]
        out += [("dir", d) for d in sorted(dirs.get(self.path, ()), key=lambda x: x.lower())]
        out += [("song", s) for s in sorted(songs.get(self.path, []), key=lambda s: (s.disc or 0, s.track or 0,
                                                                                     s.file.lower()))]
        return out

    def draw(self, y, h, w):
        self.lv.set(self.entries())
        self.tui.put(y, 0, fit(" " + (self.path or "Music folders"), w), self.tui.c_dim)

        def render(e, ww):
            kind, v = e
            if kind == "up":
                return "  ..", self.tui.c_dim
            if kind == "dir":
                return "  ▸ " + (v if self.path is None else v.rsplit("/", 1)[-1]) + "/", self.tui.c_acc
            return song_line(self.tui, v, ww, v is self.tui.P.current)
        self.lv.draw(self.tui, y + 1, 0, h - 1, w, render)

    def selected_song(self):
        e = self.lv.current()
        return e[1] if e and e[0] == "song" else None

    def selected_songs(self):
        e = self.lv.current()
        if not e:
            return []
        if e[0] == "song":
            return [e[1]]
        if e[0] == "dir":
            return [s for s in self.tui.L.all_songs if s.p.startswith(e[1] + "/")]
        return []

    def text_of(self, e):
        return "" if e[0] == "up" else (e[1].rsplit("/", 1)[-1] if e[0] == "dir" else e[1].title + " " + e[1].artist)

    def key(self, k):
        e = self.lv.current()
        if k in ("\n", curses.KEY_ENTER) and e:
            if e[0] == "up":
                self.up()
            elif e[0] == "dir":
                self.history.append((self.path, self.lv.sel))
                self.path = e[1]
                self.lv.sel = 0
            else:
                songs = [x[1] for x in self.lv.items if x[0] == "song"]
                self.tui.play(songs, songs.index(e[1]), "Folder " + (self.path or "").rsplit("/", 1)[-1])
        elif k in (curses.KEY_BACKSPACE, "\x7f", "\b", curses.KEY_LEFT, "h"):
            self.up()
        elif k in (curses.KEY_RIGHT, "l") and e and e[0] == "dir":
            return self.key("\n")
        else:
            return False
        return True

    def up(self):
        if self.path is None:
            return
        if self.history:
            self.path, sel = self.history.pop()
            self.lv.sel = sel
        else:
            self.path = None


class SearchScreen(Screen):
    name = "Search"

    def __init__(self, tui):
        super().__init__(tui)
        self.lv = ListView()
        self.query = ""

    def lists(self):
        return [self.lv]

    def enter(self):
        if not self.query:
            self.ask()

    def ask(self):
        self.tui.ask("Search (e.g. artist:abba year:1975-1980 is:fav): ", self.query, self.run)

    def run(self, q):
        self.query = q.strip()
        L = self.tui.L
        self.lv.set(filter_songs(L.songs + L.books, self.query, L) if self.query else [], keep=False)
        self.lv.sel = 0

    def draw(self, y, h, w):
        n = len(self.lv.items)
        self.tui.put(y, 0, fit(" Search: %s   (%s · i or / to change)" % (self.query or "—", plural(n, "result")), w),
                     self.tui.c_dim)
        self.lv.draw(self.tui, y + 1, 0, h - 1, w, lambda s, ww: song_line(self.tui, s, ww, s is self.tui.P.current))

    def key(self, k):
        if k in ("i",):
            self.ask()
        elif k in ("\n", curses.KEY_ENTER) and self.lv.items:
            self.tui.play(self.lv.items, self.lv.sel, "Search: " + self.query)
        else:
            return False
        return True


class LibraryScreen(Screen):
    """Three columns like ncmpcpp's media library: tag → album → songs. g changes the first column."""
    name = "Library"
    columns = True
    TAGS = [("artist", "Artists"), ("albumArtist", "Album artists"), ("genre", "Genres"), ("year", "Years"),
            ("mood", "Moods"), ("composer", "Composers")]

    def __init__(self, tui):
        super().__init__(tui)
        self.cols = [ListView(), ListView(), ListView()]
        self.col = 0
        self.tag = 0

    def lists(self):
        return [self.cols[self.col]] + [c for i, c in enumerate(self.cols) if i != self.col]

    def active(self):
        return self.cols[self.col]

    def _firsts(self):
        L = self.tui.L
        field = self.TAGS[self.tag][0]
        vals = {}
        for s in L.songs:
            for v in FIELDS[field]["group"](s, L) if "group" in FIELDS[field] else [FIELDS[field]["get"](s, L)]:
                v = str(v or "").strip()
                if v:
                    vals.setdefault(v, 0)
                    vals[v] += 1
        key = (lambda x: -int(x) if x.isdigit() else 0) if field == "year" else (lambda x: sort_name(x).lower())
        return sorted(vals, key=key)

    def _songs_for(self, v):
        L = self.tui.L
        field = self.TAGS[self.tag][0]
        if "group" in FIELDS[field]:
            return [s for s in L.songs if v in [str(x) for x in FIELDS[field]["group"](s, L)]]
        return [s for s in L.songs if str(FIELDS[field]["get"](s, L)) == v]

    def draw(self, y, h, w):
        c0, c1, c2 = self.cols
        c0.set(self._firsts())
        v = c0.current()
        songs = self._songs_for(v) if v else []
        albums = []
        seen = set()
        for s in sorted(songs, key=lambda s: (-(s.year or 0), s.album.lower())):
            if s.albumKey not in seen:
                seen.add(s.albumKey)
                albums.append(s)
        c1.set(albums)
        a = c1.current()
        c2.set(sorted([s for s in songs if a and s.albumKey == a.albumKey],
                      key=lambda s: (s.disc or 0, s.track or 0, s.file.lower())) if a else [])
        wa = max(12, w // 4)
        wb = max(14, w // 4)
        wc = max(10, w - wa - wb - 2)
        heads = [self.TAGS[self.tag][1] + " (g)", "Albums", "Songs"]
        for i, (x, cw) in enumerate(((0, wa), (wa + 1, wb), (wa + wb + 2, wc))):
            self.tui.put(y, x, fit(" " + heads[i], cw), (self.tui.c_acc | curses.A_BOLD) if i == self.col else
                         self.tui.c_dim)
        for yy in range(y, y + h):
            self.tui.put(yy, wa, "│", self.tui.c_dim)
            self.tui.put(yy, wa + wb + 1, "│", self.tui.c_dim)
        c0.draw(self.tui, y + 1, 0, h - 1, wa, lambda v, ww: (" " + v, 0), self.col == 0)
        c1.draw(self.tui, y + 1, wa + 1, h - 1, wb,
                lambda s, ww: (" %s%s" % (s.album, (" (%d)" % s.year) if s.year else ""), 0), self.col == 1)
        c2.draw(self.tui, y + 1, wa + wb + 2, h - 1, wc,
                lambda s, ww: (("▶ " if s is self.tui.P.current else "  ") + ("%2d " % s.track if s.track else "   ") +
                               s.title + "  " + fmt_dur(s.dur or 0),
                               (self.tui.c_play | curses.A_BOLD) if s is self.tui.P.current else 0), self.col == 2)

    def selected_songs(self):
        if self.col == 2:
            s = self.cols[2].current()
            return [s] if s else []
        if self.col == 1:
            a = self.cols[1].current()
            return list(self.cols[2].items) if a else []
        v = self.cols[0].current()
        return self._songs_for(v) if v else []

    def selected_song(self):
        return self.cols[2].current() if self.col == 2 else None

    def text_of(self, it):
        return it if isinstance(it, str) else ("%s %s" % (it.album, it.title))

    def key(self, k):
        if k in (curses.KEY_LEFT, "h"):
            self.col = max(0, self.col - 1)
        elif k in (curses.KEY_RIGHT, "l"):
            self.col = min(2, self.col + 1)
        elif k == "g":
            self.tag = (self.tag + 1) % len(self.TAGS)
            self.cols[0].sel = 0
            self.tui.flash("First column: " + self.TAGS[self.tag][1])
        elif k in ("\n", curses.KEY_ENTER):
            songs = self.selected_songs()
            if self.col == 2 and songs:
                allsongs = list(self.cols[2].items)
                self.tui.play(allsongs, allsongs.index(songs[0]), self.cols[1].current().album)
            elif songs:
                self.tui.play(songs, 0, str(self.cols[0].current()))
        else:
            return False
        if k in (curses.KEY_UP, curses.KEY_DOWN):
            pass
        for i in range(self.col + 1, 3):
            self.cols[i].sel = self.cols[i].sel
        return True


class PlaylistsScreen(Screen):
    name = "Playlists"
    columns = True

    def __init__(self, tui):
        super().__init__(tui)
        self.left, self.right = ListView(), ListView()
        self.col = 0

    def lists(self):
        return [self.left, self.right] if self.col == 0 else [self.right, self.left]

    def active(self):
        return self.left if self.col == 0 else self.right

    def _lists(self):
        st = self.tui.core.state
        out = [("favs", {"name": "♥ Favourites"})]
        out += [("smart", p) for p in st.list_smart()]
        out += [("pl", p) for p in st.list_playlists()]
        return out

    def _songs(self, item):
        if not item:
            return []
        L = self.tui.L
        kind, p = item
        if kind == "favs":
            return [s for s in L.songs if L.stat(s)["fav"]]
        if kind == "smart":
            return filter_songs(L.songs, p.get("q") or "", L)
        return [s for _, s in L.playlist_songs(p) if s is not None]

    def draw(self, y, h, w):
        self.left.set(self._lists())
        self.right.set(self._songs(self.left.current()))
        wl = max(16, w // 3)
        wr = w - wl - 1
        self.tui.put(y, 0, fit(" Playlists", wl), (self.tui.c_acc | curses.A_BOLD) if self.col == 0 else self.tui.c_dim)
        self.tui.put(y, wl + 1, fit(" " + plural(len(self.right.items), "song"), wr),
                     (self.tui.c_acc | curses.A_BOLD) if self.col == 1 else self.tui.c_dim)
        for yy in range(y, y + h):
            self.tui.put(yy, wl, "│", self.tui.c_dim)
        self.left.draw(self.tui, y + 1, 0, h - 1, wl,
                       lambda it, ww: ((" ⚙ " if it[0] == "smart" else " ") + it[1]["name"], 0), self.col == 0)
        self.right.draw(self.tui, y + 1, wl + 1, h - 1, wr,
                        lambda s, ww: song_line(self.tui, s, ww, s is self.tui.P.current), self.col == 1)

    def selected_songs(self):
        if self.col == 1:
            s = self.right.current()
            return [s] if s else []
        return list(self.right.items)

    def selected_song(self):
        return self.right.current() if self.col == 1 else None

    def text_of(self, it):
        return it[1]["name"] if isinstance(it, tuple) else "%s %s" % (it.title, it.artist)

    def key(self, k):
        if k in (curses.KEY_LEFT, "h"):
            self.col = 0
        elif k in (curses.KEY_RIGHT, "l"):
            self.col = 1
        elif k in ("\n", curses.KEY_ENTER):
            songs = list(self.right.items)
            if songs:
                self.tui.play(songs, self.right.sel if self.col == 1 else 0, self.left.current()[1]["name"])
        else:
            return False
        return True


class LyricsScreen(Screen):
    name = "Lyrics"
    fps = 4     # time-synced lines move along with the song (only while playing)

    def __init__(self, tui):
        super().__init__(tui)
        self.song = None
        self.res = None
        self.msg = ""
        self.scroll = 0

    def _load(self, s):
        self.song, self.res, self.msg, self.scroll = s, None, "Looking for lyrics…", 0
        if s is None:
            self.msg = "Nothing is playing."
            return
        core = self.tui.core

        def job():
            from .core import lyrics as lyricsmod
            try:
                r = lyricsmod.get_lyrics(core.cfg, s, core.settings)
                msg = "" if r else "No lyrics found for this song."
            except Exception as e:  # noqa: BLE001
                r, msg = None, "Couldn’t get lyrics (%s)" % str(e)[:80]
            if self.song is s:
                self.res, self.msg = r, msg
                self.tui.dirty = True
        threading.Thread(target=job, daemon=True).start()

    def draw(self, y, h, w):
        P = self.tui.P
        if P.current is not self.song:
            self._load(P.current)
        s = self.song
        if s:
            self.tui.put(y, 0, fit(" %s — %s" % (s.title, s.artist), w), self.tui.c_acc | curses.A_BOLD)
        r = self.res
        if not r:
            self.tui.put(y + 2, 2, fit(self.msg, w - 4), self.tui.c_dim)
            return
        area = h - 2
        if r.synced:
            lines = [t for _, t in r.synced]
            pos = P.position
            cur = max([i for i, (t, _) in enumerate(r.synced) if t <= pos + 0.15] or [0])
            top = max(0, cur - area // 3)        # the current line sits a third of the way down
        else:
            lines = (r.plain or "").split("\n")
            cur = -1
            top = max(0, min(self.scroll, len(lines) - area))
        for row in range(area):
            i = top + row
            text = lines[i] if i < len(lines) else ""
            attr = (self.tui.c_play | curses.A_BOLD) if i == cur else (self.tui.c_dim if r.synced and i < cur else 0)
            tw = width(text)
            x = max(0, (w - tw) // 2)
            self.tui.put(y + 2 + row, 0, " " * w)
            self.tui.put(y + 2 + row, x, fit(text, w - x), attr)

    def key(self, k):
        if k in (curses.KEY_DOWN, "j"):
            self.scroll += 1
        elif k in (curses.KEY_UP, "k"):
            self.scroll = max(0, self.scroll - 1)
        else:
            return False
        return True


class TagScreen(Screen):
    name = "Tag editor"

    def __init__(self, tui):
        super().__init__(tui)
        self.lv = ListView()
        self.song = None

    def lists(self):
        return [self.lv]

    def edit(self, s):
        self.song = s

    def draw(self, y, h, w):
        s = self.song or self.tui.P.current
        self.song = s
        if s is None:
            self.tui.put(y + 1, 2, "Select a song in any list and press e.", self.tui.c_dim)
            return
        self.lv.set(list(EDITABLE))
        self.tui.put(y, 0, fit(" %s   (Enter: change · u: undo your edits)" % s.p, w), self.tui.c_dim)
        lw = 16

        def render(f, ww):
            v = getattr(s, f, "")
            if f == "mood":
                v = ", ".join(s.moods or [])
            if f == "genre":
                v = ", ".join(s.genres or []) or s.genre
            return " " + fit(FIELDS.get(f, {}).get("label", f), lw) + " " + str(v if v not in (None, 0) else ""), 0
        self.lv.draw(self.tui, y + 1, 0, h - 1, w, render)

    def key(self, k):
        f = self.lv.current()
        s = self.song
        if k in ("\n", curses.KEY_ENTER) and f and s:
            cur = getattr(s, f, "")
            if f == "mood":
                cur = ", ".join(s.moods or [])
            self.tui.ask("%s: " % FIELDS.get(f, {}).get("label", f), str(cur if cur not in (None, 0) else ""),
                         lambda v, f=f: self._set(f, v))
        elif k == "u" and s:
            self.tui.core.edit([s], {f: None for f in EDITABLE})
            self.tui.reload()
            self.tui.flash("Your edits to this song are undone")
        else:
            return False
        return True

    def _set(self, f, v):
        s = self.song
        if f in NUMERIC_FIELDS:
            try:
                v = int(v) if v.strip() else 0
            except ValueError:
                self.tui.flash("That needs a number")
                return
        elif f == "compilation":
            v = v.strip().lower() in ("1", "true", "yes", "y")
        self.tui.core.edit([s], {f: v})
        self.tui.reload()
        self.song = self.tui.L.by_key.get(s.key) or s
        self.tui.flash("Saved %s (synced; the file isn’t changed)" % FIELDS.get(f, {}).get("label", f).lower())


class VizScreen(Screen):
    name = "Visualizer"
    fps = 30
    BLOCKS = " ▁▂▃▄▅▆▇█"

    def draw(self, y, h, w):
        e = self.tui.engine
        bands = max(8, w // 2)
        spec = e.spectrum(bands, smooth=False)
        prev = getattr(self, "prev", None)
        if prev is not None and len(prev) == len(spec):
            spec = __import__("numpy").where(spec > prev, spec, prev * 0.82 + spec * 0.18)
        area = h - 1
        s = self.tui.P.current
        self.tui.put(y, 0, fit(" " + ("%s — %s" % (s.title, s.artist) if s else "Nothing playing"), w), self.tui.c_dim)
        # the whole picture at once: for each row, how much of each bar reaches into it (0..8 eighths)
        import numpy as np
        lut = getattr(self, "_lut", None)
        if lut is None:
            lut = self._lut = np.array([c * 2 for c in self.BLOCKS])
        tops = np.asarray(spec, dtype=np.float32) * area
        levels = np.arange(area, 0, -1, dtype=np.float32)[:, None] - 1       # row 0 is the top
        eighths = (np.clip(tops[None, :] - levels, 0, 1) * 8).astype(np.int8)
        cells = lut[eighths]
        split = int(area * 0.33)
        for row in range(area):
            attr = self.tui.c_play if row < split else self.tui.c_acc
            self.tui.put(y + 1 + row, 0, fit("".join(cells[row].tolist()), w), attr)
        self.tui.dirty = True   # keep animating
        self.prev = spec


class KeysScreen(Screen):
    """0: every keyboard shortcut. ↑/↓, PgUp/PgDn, Home/End scroll."""
    name = "Keys"

    def __init__(self, tui):
        super().__init__(tui)
        self.top = 0
        self.h = 10

    def draw(self, y, h, w):
        self.h = h - 1
        self.top = max(0, min(self.top, len(HELP) - self.h))
        more = len(HELP) > self.h
        self.tui.put(y, 0, fit(" Keyboard shortcuts%s — ? shows them over any screen" %
                               (" (%d–%d of %d, ↑/↓ PgUp/PgDn to scroll)" % (self.top + 1, min(len(HELP), self.top + self.h), len(HELP))
                                if more else ""), w), self.tui.c_dim)
        for i, (k, d) in enumerate(HELP[self.top:self.top + self.h]):
            row = y + 1 + i
            if not d:
                self.tui.put(row, 1, fit(k, w - 2), self.tui.c_acc | curses.A_BOLD)
            else:
                self.tui.put(row, 3, fit(k, 24), curses.A_BOLD)
                self.tui.put(row, 29, fit(d, max(0, w - 30)), 0)

    def key(self, k):
        step = {curses.KEY_DOWN: 1, "j": 1, curses.KEY_UP: -1, "k": -1, curses.KEY_NPAGE: self.h - 1,
                curses.KEY_PPAGE: -(self.h - 1), curses.KEY_HOME: -10 ** 6, "g": -10 ** 6, curses.KEY_END: 10 ** 6,
                "G": 10 ** 6}.get(k)
        if step is None:
            return False
        self.top = max(0, min(self.top + step, max(0, len(HELP) - self.h)))
        return True


class DJScreen(Screen):
    name = "SmartDJ"
    MODES = [("all", "Everything (genre, mood, related artists, era)"), ("tempo", "Same tempo (BPM)"),
             ("melody", "Similar melody and key"), ("lyrics", "Similar lyrics")]

    def __init__(self, tui):
        super().__init__(tui)
        self.lv = ListView()

    def lists(self):
        return [self.lv]

    def draw(self, y, h, w):
        s = self.tui.P.current
        self.lv.set(self.MODES)
        self.tui.put(y, 0, fit(" Station from: " + ("%s — %s" % (s.title, s.artist) if s else "(play something first)"), w),
                     self.tui.c_dim)
        dj = self.tui.core.dj
        self.lv.draw(self.tui, y + 2, 2, min(h - 3, len(self.MODES)), w - 4,
                     lambda m, ww: ("%-46s %s" % (m[1], "" if m[0] == "all" else
                                                  "(%s ready)" % plural(dj.coverage(m[0]), "song")), 0))
        self.tui.put(y + 3 + len(self.MODES), 2, fit("Enter: start the station · analyse songs with: muziqmd-tui analyse",
                                                     w - 4), self.tui.c_dim)

    def key(self, k):
        if k in ("\n", curses.KEY_ENTER):
            s = self.tui.P.current
            m = self.lv.current()
            if not s or not m:
                self.tui.flash("Play a song first")
                return True
            ok = self.tui.core.dj.station(self.tui.P, "%s (%s)" % (s.title, m[0]), [s], start_with_seed=False, mode=m[0])
            self.tui.flash("SmartDJ: " + m[1] if ok else "No similar songs found for that yet")
            return True
        return False


# ---------------------------------------------------------------- the app
class TUI:
    def __init__(self, core):
        self.core = core
        self.L = core.library
        self.msg, self.msg_until = "", 0
        self.prompt = None
        self.dirty = True
        self.find = ""
        self.screen_i = 0

    def run(self):
        if os.name != "nt" and "UTF" not in (os.environ.get("LC_ALL") or os.environ.get("LC_CTYPE") or
                                              os.environ.get("LANG") or "").upper().replace("-", ""):
            os.environ["LC_ALL"] = "C.UTF-8"   # Qt re-reads this when it starts
        locale.setlocale(locale.LC_ALL, "")
        if "utf" not in (locale.getpreferredencoding(False) or "").lower().replace("-", ""):
            # curses needs a UTF-8 locale for lines, bars and accented names
            for loc in ("C.UTF-8", "en_US.UTF-8", "C.utf8"):
                try:
                    locale.setlocale(locale.LC_ALL, loc)
                    break
                except locale.Error:
                    continue
        self.loc = locale.setlocale(locale.LC_ALL)
        os.environ.setdefault("ESCDELAY", "25")
        return curses.wrapper(self._main)

    # ---- drawing helpers ----
    def put(self, y, x, text, attr=0):
        h, w = self.scr.getmaxyx()
        if y < 0 or y >= h or x >= w:
            return
        text = fit(text, min(width(text), w - x - (1 if y == h - 1 else 0)))
        try:
            self.scr.addstr(y, x, text, attr)
        except curses.error:
            pass

    def flash(self, text, sec=3.0):
        self.msg, self.msg_until = text, time.time() + sec
        self.dirty = True

    def ask(self, label, initial, cb):
        self.prompt = {"label": label, "text": initial, "cb": cb}
        curses.curs_set(1)
        self.dirty = True

    def reload(self):
        self.L.rehydrate()
        self.P.relink()

    def play(self, songs, index, label=""):
        if not songs:
            return
        self.P.play_list(list(songs), index, shuffle=False if not self.P.shuffle else None, label=label)
        self.flash("Playing: " + (label or plural(len(songs), "song")))

    # ---- set-up ----
    def _colors(self):
        curses.start_color()
        try:
            curses.use_default_colors()
            bg = -1
        except curses.error:
            bg = curses.COLOR_BLACK
        acc = 205 if curses.COLORS >= 256 else curses.COLOR_MAGENTA
        dim = 244 if curses.COLORS >= 256 else curses.COLOR_WHITE
        hi = 218 if curses.COLORS >= 256 else curses.COLOR_MAGENTA
        curses.init_pair(1, acc, bg)
        curses.init_pair(2, dim, bg)
        curses.init_pair(3, hi, bg)
        curses.init_pair(4, curses.COLOR_GREEN, bg)
        self.c_acc = curses.color_pair(1)
        self.c_dim = curses.color_pair(2)
        self.c_play = curses.color_pair(3)
        self.c_ok = curses.color_pair(4)

    def _main(self, scr):
        from PySide6.QtCore import QCoreApplication, QTimer
        from .audio.engine import AudioEngine
        from .audio.player import Player
        self.scr = scr
        curses.curs_set(0)
        scr.nodelay(True)
        scr.keypad(True)
        self._colors()
        app = QCoreApplication.instance() or QCoreApplication(["muziqmd-tui"])
        try:   # Qt resets the locale when it starts; curses needs the UTF-8 one back
            locale.setlocale(locale.LC_ALL, self.loc)
        except (locale.Error, AttributeError):
            pass
        self.engine = AudioEngine()
        self.P = Player(self.engine, self.L, self.core.state, self.core.settings, self.core.cfg)
        try:
            self.P.restore()
        except Exception:  # noqa: BLE001
            pass
        self.P.track_changed.connect(self.poke)
        self.P.state_changed.connect(self.poke)
        # plugins that say they work here ("tui": true in their plugin.json); no windows of course
        self.plugins = None
        if os.environ.get("MUZIQMD_NO_PLUGINS") != "1":
            try:
                from . import VERSION
                from .plugins.host import QtHost
                from .plugins.manager import PluginManager
                host = QtHost(self.core, self.P, say=lambda t: (self.flash(t, 4.0), self.poke()))
                self.plugins = PluginManager(self.core, VERSION, "tui", host=host, player=self.P)
                host.attach(self.plugins)
                self.plugins.load_all()
                if self.plugins.notice:
                    self.flash(self.plugins.notice, 8.0)
                QTimer.singleShot(0, lambda: self.plugins.emit("ready"))
            except Exception as e:  # noqa: BLE001
                self.flash("Plugins couldn't start: %s" % e, 6.0)
        self.screens = [QueueScreen(self), BrowseScreen(self), SearchScreen(self), LibraryScreen(self),
                        PlaylistsScreen(self), LyricsScreen(self), TagScreen(self), VizScreen(self), DJScreen(self),
                        KeysScreen(self)]
        self.last_draw = 0
        self.app = app
        # Keys wake us up (where the terminal can be watched; Windows consoles are checked 20 times a
        # second instead). The screen is redrawn when something changed, once a second for the clock
        # while playing, and at the visualiser's frame rate only while it's on screen and playing.
        self.notifier = None
        if not sys.platform.startswith("win"):
            try:
                from PySide6.QtCore import QSocketNotifier
                self.notifier = QSocketNotifier(sys.stdin.fileno(), QSocketNotifier.Type.Read)
                self.notifier.activated.connect(lambda *a: self.tick())
            except Exception:  # noqa: BLE001
                self.notifier = None
        self.frame = QTimer()
        self.frame.timeout.connect(lambda: self.tick())
        self._frame_ms = None
        self.P.state_changed.connect(self._pace)
        self.P.track_changed.connect(self._pace)
        self._pace()
        app.exec()
        try:
            if self.plugins:
                self.plugins.unload_all()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.P._persist_now()
        except Exception:  # noqa: BLE001
            pass
        self.engine.shutdown()
        return 0

    @property
    def screen(self):
        return self.screens[self.screen_i]

    def switch(self, i):
        self.screen_i = i % len(self.screens)
        self.screen.enter()
        self.dirty = True
        self._pace()

    def poke(self, *a):
        """Something changed: redraw soon."""
        self.dirty = True
        try:
            from PySide6.QtCore import QTimer as _T
            _T.singleShot(0, self.tick)
        except Exception:  # noqa: BLE001
            pass

    def _pace(self, *a):
        """How often to wake without a key: the visualiser's frame rate while it plays, once a second
        otherwise (clock and progress), and every 2 s when paused (anything finished in the background)."""
        fps = self.screen.fps if hasattr(self, "screens") else 0
        playing = bool(getattr(self, "P", None) and self.P.playing)
        ms = int(1000 / fps) if (fps and playing) else (1000 if playing else 2000)
        if self.notifier is None:
            ms = min(ms, 50)     # no way to be woken by a key here: look for keys often enough
        if ms != self._frame_ms:
            self._frame_ms = ms
            self.frame.start(ms)

    # ---- loop ----
    def tick(self):
        while True:
            try:
                k = self.scr.get_wch()
            except curses.error:
                break
            self.dirty = True
            if self.prompt is not None:
                self._prompt_key(k)
            elif not self.key(k):
                break
        now = time.time()
        fps = self.screen.fps if self.P.playing else 0
        # the visualiser redraws every frame while playing; everything else when something changed,
        # or once a second while playing (the clock)
        if (fps and now - self.last_draw >= 1.0 / fps - 0.004) or self.dirty or \
                (self.P.playing and now - self.last_draw >= 0.95):
            self.draw()
            self.last_draw = now
            self.dirty = False

    def _prompt_key(self, k):
        p = self.prompt
        if k in ("\n", curses.KEY_ENTER):
            self.prompt = None
            curses.curs_set(0)
            p["cb"](p["text"])
        elif k == "\x1b":
            self.prompt = None
            curses.curs_set(0)
        elif k in (curses.KEY_BACKSPACE, "\x7f", "\b"):
            p["text"] = p["text"][:-1]
        elif k == "\x15":   # Ctrl-U
            p["text"] = ""
        elif isinstance(k, str) and k.isprintable():
            p["text"] += k

    def key(self, k):
        """Returns False to quit."""
        P = self.P
        scr = self.screen
        lv = scr.active()
        h = self.scr.getmaxyx()[0] - 5
        if k == curses.KEY_RESIZE:
            curses.update_lines_cols()
            self.scr.clear()
            return True
        if scr.key(k):
            return True
        if k == "q":
            self.app.quit()
            return False
        if isinstance(k, str) and len(k) == 1 and k in "1234567890":
            self.switch(9 if k == "0" else int(k) - 1)
        elif k == "\t":
            self.switch(self.screen_i + 1)
        elif k == curses.KEY_BTAB:
            self.switch(self.screen_i - 1)
        elif k in ("?", curses.KEY_F1):
            self.show_help()
        elif k in (curses.KEY_DOWN, "j") and lv:
            lv.move(1, h)
        elif k in (curses.KEY_UP, "k") and lv:
            lv.move(-1, h)
        elif k == curses.KEY_NPAGE and lv:
            lv.move(h - 1, h)
        elif k == curses.KEY_PPAGE and lv:
            lv.move(-(h - 1), h)
        elif k in (curses.KEY_HOME, "g") and lv:
            lv.go(0)
        elif k in (curses.KEY_END, "G") and lv:
            lv.go(len(lv.items) - 1)
        elif k == "p":
            P.toggle()
        elif k == "s":
            P.pause()
            P.seek(0)
            self.flash("Stopped")
        elif k in (">", "."):
            P.next()
        elif k in ("<", ","):
            P.prev()
        elif k in ("f", "]", curses.KEY_RIGHT):
            P.seek(P.position + int(self.core.settings.get("seekStep") or 10))
        elif k in ("b", "[", curses.KEY_LEFT):
            P.seek(max(0, P.position - int(self.core.settings.get("seekStep") or 10)))
        elif k in ("+", "="):
            P.set_volume(P.volume + 0.05)
            self.flash("Volume %d%%" % round(P.volume * 100), 1.2)
        elif k == "-":
            P.set_volume(P.volume - 0.05)
            self.flash("Volume %d%%" % round(P.volume * 100), 1.2)
        elif k == "r":
            P.cycle_repeat()
            self.flash("Repeat: " + {"off": "off", "all": "all", "one": "this song"}[P.repeat])
        elif k == "z":
            P.set_shuffle(not P.shuffle)
            self.flash("Shuffle " + ("on" if P.shuffle else "off"))
        elif k == "Z":
            P.reshuffle()
            self.flash("Reshuffled")
        elif k == "x":
            cf = float(self.core.settings.get("crossfade") or 0)
            self.core.settings.save(crossfade=0 if cf else 5)
            P.apply_audio_settings()
            self.flash("Crossfade " + ("off (gapless)" if cf else "5 s"))
        elif k in (" ", "a"):
            songs = scr.selected_songs()
            if songs:
                P.add_to_queue(songs)
                self.flash("Added %s to the queue" % plural(len(songs), "song"))
            if lv:
                lv.move(1, h)
        elif k == "A":
            songs = scr.selected_songs()
            if songs:
                P.play_next(songs)
                self.flash("Playing next: %s" % plural(len(songs), "song"))
        elif k == "*":
            s = scr.selected_song() or P.current
            if s:
                fav = not self.L.stat(s)["fav"]
                self.core.state.set_fav(s.key, fav)
                self.flash(("♥ " if fav else "Not a favourite: ") + s.title)
        elif k == "e":
            s = scr.selected_song() or P.current
            if s:
                self.screens[6].edit(s)
                self.switch(6)
        elif k == "l":
            self.switch(5)
        elif k == "v":
            self.switch(7)
        elif k == "D":
            s = scr.selected_song() or P.current
            if s:
                self.core.dj.station(P, s.title, [s], start_with_seed=True)
                self.flash("SmartDJ station from " + s.title)
        elif k == "t":
            order = [None, "track", 15, 30, 60]
            cur = P.sleep["mode"] if P.sleep and P.sleep["mode"] == "track" else (P.sleep or {}).get("minutes")
            nxt = order[(order.index(cur) + 1) % len(order)] if cur in order else "track"
            if nxt is None:
                P.set_sleep(None)
                self.flash("Sleep timer off")
            elif nxt == "track":
                P.set_sleep("track")
                self.flash("Sleep at the end of this song")
            else:
                P.set_sleep("time", nxt)
                self.flash("Sleep in %d minutes" % nxt)
        elif k == "/" and lv:
            self.ask("Find: ", self.find, self._find)
        elif k in ("n", "N") and lv and self.find:
            if not lv.search(scr.text_of, self.find, 1 if k == "n" else -1):
                self.flash("Not found: " + self.find)
        elif k == "o" and P.current is not None:
            self.switch(0)
            self.screens[0].lv.go(P.pos)
        elif k == "\x0c":   # Ctrl-L
            self.scr.clear()
        return True

    def _find(self, q):
        self.find = q
        lv = self.screen.active()
        if lv and q and not lv.search(self.screen.text_of, q, 1):
            self.flash("Not found: " + q)

    def show_help(self):
        self.help = True
        self.dirty = True
        self.scr.nodelay(False)
        self.draw()
        self.scr.getch()
        self.scr.nodelay(True)
        self.help = False
        self.scr.clear()

    # ---- the frame ----
    def draw(self):
        scr = self.scr
        H, W = scr.getmaxyx()
        if H < 6 or W < 30:
            scr.erase()
            self.put(0, 0, "Make the window bigger")
            scr.refresh()
            return
        scr.erase()
        P = self.P
        # header: screens and flags
        x = 0
        self.put(0, x, " MuZiqMD-TUI ", self.c_acc | curses.A_BOLD | curses.A_REVERSE)
        x += 14
        flags = "[%s%s%s%s] Vol %3d%%" % ("r" if P.repeat == "all" else ("1" if P.repeat == "one" else "-"),
                                          "z" if P.shuffle else "-",
                                          "x" if float(self.core.settings.get("crossfade") or 0) else "-",
                                          "t" if P.sleep else "-", round(P.volume * 100))
        room = W - width(flags) - 2 - x
        # all ten screens in the strip: full names if they fit, short ones if not, else just the numbers
        for names in (SCREENS, SHORT, None):
            tabs = [(" %d:%s " % ((i + 1) % 10, n)) if names else
                    (" %d:%s " % ((i + 1) % 10, SHORT[i]) if i == self.screen_i else " %d " % ((i + 1) % 10))
                    for i, n in enumerate(names or SHORT)]
            if sum(width(t) for t in tabs) <= room or names is None:
                break
        for i, tab in enumerate(tabs):
            if x + width(tab) > W - width(flags) - 2:
                break
            self.put(0, x, tab, (self.c_acc | curses.A_BOLD | curses.A_UNDERLINE) if i == self.screen_i else self.c_dim)
            x += width(tab)
        flags = "[%s%s%s%s] Vol %3d%%" % ("r" if P.repeat == "all" else ("1" if P.repeat == "one" else "-"),
                                          "z" if P.shuffle else "-",
                                          "x" if float(self.core.settings.get("crossfade") or 0) else "-",
                                          "t" if P.sleep else "-", round(P.volume * 100))
        self.put(0, W - width(flags) - 1, flags, self.c_dim)
        self.put(1, 0, "─" * W, self.c_dim)
        if getattr(self, "help", False):
            self._draw_help(2, H - 4, W)
        else:
            self.screen.draw(2, H - 4, W)
        # progress bar
        dur = P.duration or 0
        pos = P.position if P.current else 0
        frac = (pos / dur) if dur else 0
        n = max(0, int(frac * W))
        self.put(H - 2, 0, "━" * n, self.c_acc)
        self.put(H - 2, n, "─" * max(0, W - n), self.c_dim)
        if P.current:
            self.put(H - 2, min(W - 1, n), "●", self.c_play | curses.A_BOLD)
        # status line
        if self.prompt is not None:
            p = self.prompt
            line = p["label"] + p["text"]
            self.put(H - 1, 0, fit(line, W - 1))
            try:
                scr.move(H - 1, min(W - 2, width(line)))
            except curses.error:
                pass
        elif self.msg and time.time() < self.msg_until:
            self.put(H - 1, 0, fit(" " + self.msg, W - 1), self.c_acc)
        else:
            s = P.current
            if s:
                state = "▶" if P.playing else "‖"
                t = "%s / %s" % (fmt_dur(pos), fmt_dur(dur))
                left = " %s  %s — %s" % (state, s.artist, s.title)
                extra = ("  · %s%s" % (s.album, (" (%d)" % s.year) if s.year else "")) if s.album else ""
                room = W - width(t) - 3
                self.put(H - 1, 0, fit(left + extra, room), curses.A_BOLD)
                self.put(H - 1, W - width(t) - 2, t, self.c_dim)
            else:
                self.put(H - 1, 0, " Nothing playing — press ? for keys", self.c_dim)
        scr.refresh()

    def _draw_help(self, y, h, w):
        row = y
        for k, d in HELP:
            if row >= y + h:
                break
            if not d:
                self.put(row, 1, k, self.c_acc | curses.A_BOLD)
            else:
                self.put(row, 3, fit(k, 26), curses.A_BOLD)
                self.put(row, 30, fit(d, w - 31), 0)
            row += 1
        self.put(y + h - 1, 1, "Press any key to go back", self.c_dim)


def run(core):
    return TUI(core).run()
