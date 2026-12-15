"""Library: scanning folders, song records, fields, the query language,
grouping and sorting. A port of the Android app's library.js; song keys are
identical so history and edits sync between devices."""
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from . import tags as tagreader
from .store import read_json, write_json
from .util import (basename, dirname, fmt_date, fmt_dur, fs_path, hash16, month_label, norm, now_ms, sort_key,
                   sort_name, split_list, title_from_file, ui_path, under)

AUDIO_RE = re.compile(r"\.(mp3|flac|ogg|oga|opus|m4a|m4b|mp4|aac|alac|wav|aif|aiff|aifc|ape|wv|wma|mka|webm|dsf|dff|"
                      r"tta|mpc|spx|amr|ac3|dts|caf)$", re.I)
# videos: we play their sound (like AIMP); Settings → Library can leave them out
VIDEO_RE = re.compile(r"\.(mkv|mp4|m4v|mov|avi|wmv|flv|webm|ts|mts|m2ts|3gp|mpg|mpeg|vob|ogv|divx|asf)$", re.I)
VIDEO_EXT = {"mkv", "m4v", "mov", "avi", "wmv", "flv", "ts", "mts", "m2ts", "3gp", "mpg", "mpeg", "vob", "ogv", "divx",
             "asf"}
BOOK_EXT = {"m4b", "aa", "aax"}
IMAGE_RE = re.compile(r"\.(jpe?g|png|webp)$", re.I)
LOSSLESS = {"FLAC", "ALAC", "WAV", "AIFF", "APE", "WavPack", "WAV (float)"}

# Fields the metadata editor can change. Edits are stored by MuZiqMD (and
# synced) as overrides on top of the file's own tags; files are not modified.
EDITABLE = ["title", "artist", "album", "albumArtist", "genre", "year", "track", "trackTotal", "disc", "discTotal",
            "composer", "bpm", "mood", "comment", "compilation"]
NUMERIC_FIELDS = {"year", "track", "trackTotal", "disc", "discTotal", "bpm"}


class Song:
    """A hydrated song. Raw record fields: p (path), r (library root), s (size), m (mtime ms),
    a (added ms), t (tags dict), cv (folder cover image)."""
    __slots__ = ("p", "r", "s", "m", "a", "t", "cv", "key", "edited", "file", "dir", "ext", "title", "artist", "album",
                 "albumArtist", "genre", "genres", "mood", "moods", "artists", "year", "track", "disc", "bpm", "composer",
                 "comment", "compilation", "dur", "codec", "lossless", "albumKey", "artOverride", "artCache", "podcast",
                 "remote", "image", "url", "_search", "trackTotal", "discTotal", "book", "video", "musicKey", "host")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, None)
        for k, v in kw.items():
            setattr(self, k, v)

    def raw(self):
        return {"p": self.p, "r": self.r, "s": self.s, "m": self.m, "a": self.a, "t": self.t, "cv": self.cv}

    def __repr__(self):
        return "<Song %s - %s>" % (self.artist, self.title)


def hydrate(rec, opts=None, overrides=None, art_index=None):
    opts = opts or {}
    t0 = rec.get("t") or {}
    p, root = rec["p"], rec.get("r") or ""
    file = basename(p)
    rel_dir = dirname(re.sub(r"^[\\/]", "", p[len(root):]))
    parts = re.split(r"[\\/]", rel_dir) if rel_dir else []
    guess = opts.get("guess", True) is not False

    def artist_of(t):
        return t.get("artist") or t.get("albumArtist") or (parts[-2] if guess and len(parts) >= 2 else "") or "Unknown artist"

    def album_of(t):
        g = re.sub(r"\s*[([]\d{4}[)\]]\s*$", "", parts[-1]) if guess and len(parts) >= 1 else ""
        return t.get("album") or g or "Unknown album"

    def title_of(t):
        return t.get("title") or title_from_file(file)

    s = Song(p=p, r=root, s=rec.get("s") or 0, m=rec.get("m") or 0, a=rec.get("a") or 0, t=t0, cv=rec.get("cv"))
    a0 = artist_of(t0)
    first = re.split(r"\s*;\s*", a0)[0] or a0
    s.key = norm(first) + "|" + norm(title_of(t0)) + "|" + norm(album_of(t0))
    ov = overrides.get(s.key) if overrides else None
    t = dict(t0, **ov["values"]) if ov else t0
    s.edited = bool(ov and set(ov["values"]) - set(ov.get("auto") or ()))
    s.file = file
    s.dir = rel_dir
    m = re.search(r"\.([^.]+)$", file)
    s.ext = m.group(1).lower() if m else ""
    s.title = title_of(t)
    s.artist = artist_of(t)
    s.album = album_of(t)
    s.compilation = bool(t.get("compilation"))
    s.albumArtist = t.get("albumArtist") or ("Various artists" if s.compilation else s.artist)
    s.genre = t.get("genre") or ""
    s.genres = split_list(s.genre)
    s.mood = t.get("mood") or ""
    s.moods = split_list(s.mood)
    s.artists = [x for x in re.split(r"\s*;\s*", s.artist) if x]
    y = _int(t.get("year"))
    if not y:
        ym = re.search(r"[([](\d{4})[)\]]", rel_dir)
        y = int(ym.group(1)) if ym else 0
    s.year = y
    tr = _int(t.get("track"))
    if not tr:
        tm = re.match(r"^\s*(\d{1,3})\b", file)
        tr = int(tm.group(1)) if tm else 0
    s.track = tr
    s.trackTotal = _int(t.get("trackTotal"))
    s.disc = _int(t.get("disc"))
    s.discTotal = _int(t.get("discTotal"))
    s.bpm = _int(t.get("bpm"))
    s.composer = t.get("composer") or ""
    s.comment = t.get("comment") or ""
    s.dur = t0.get("duration") or 0
    s.codec = t0.get("codec") or s.ext.upper()
    s.lossless = s.codec in LOSSLESS
    s.albumKey = norm(s.albumArtist) + "|" + norm(s.album)
    s.artOverride = ov.get("art") if ov else None
    ah = "art/" + hash16(s.albumKey) + ".jpg"
    s.artCache = ah if art_index and ah in art_index else None
    roots = opts.get("podcastRoots") or []
    s.podcast = any(under(p, r) for r in roots) or bool(re.match(r"^podcast", s.genre, re.I))
    broots = opts.get("audiobookRoots") or []
    s.book = not s.podcast and (any(under(p, r) for r in broots) or s.ext in BOOK_EXT or
                                bool(re.match(r"^(audio ?books?|hörbuch|hörspiel|spoken ?word)", s.genre, re.I)))
    s.video = s.ext in VIDEO_EXT or (s.ext == "mp4" and t0.get("video"))
    s.musicKey = t.get("musicKey") or ""
    s.remote = False
    return s


def _int(v):
    try:
        return int(float(v)) if v not in (None, "") else 0
    except (TypeError, ValueError):
        return 0


# ---------------- fields ----------------
def _stat(L, s):
    return L.stat(s)


def _decade(s):
    return "%ds" % (s.year // 10 * 10) if s.year else ""



def stars_text(r):
    """3.5 → "★★★½"."""
    r = r or 0
    return "★" * int(r) + ("½" if r - int(r) >= 0.5 else "")

FIELDS = {
    "title": dict(label="Title", type="text", get=lambda s, L: s.title),
    "artist": dict(label="Artist", type="text", get=lambda s, L: s.artist, sort=lambda s, L: sort_name(s.artist),
                   group=lambda s, L: s.artists or [s.artist]),
    "album": dict(label="Album", type="text", get=lambda s, L: s.album, group=lambda s, L: [s.album]),
    "albumArtist": dict(label="Album artist", type="text", get=lambda s, L: s.albumArtist,
                        sort=lambda s, L: sort_name(s.albumArtist), group=lambda s, L: [s.albumArtist]),
    "genre": dict(label="Genre", type="text", get=lambda s, L: s.genre, group=lambda s, L: s.genres or ["No genre"]),
    "year": dict(label="Year", type="num", get=lambda s, L: s.year or "", num=lambda s, L: s.year,
                 group=lambda s, L: [str(s.year) if s.year else "Unknown year"]),
    "decade": dict(label="Decade", type="text", get=lambda s, L: _decade(s), group=lambda s, L: [_decade(s) or "Unknown decade"]),
    "track": dict(label="#", type="num", get=lambda s, L: s.track or "", num=lambda s, L: (s.disc or 0) * 1000 + (s.track or 0)),
    "disc": dict(label="Disc", type="num", get=lambda s, L: s.disc or "", num=lambda s, L: s.disc),
    "duration": dict(label="Length", type="dur", get=lambda s, L: fmt_dur(s.dur), num=lambda s, L: s.dur),
    "composer": dict(label="Composer", type="text", get=lambda s, L: s.composer, group=lambda s, L: [s.composer or "No composer"]),
    "mood": dict(label="Mood", type="text", get=lambda s, L: s.mood, group=lambda s, L: s.moods or ["No mood"]),
    "comment": dict(label="Comment", type="text", get=lambda s, L: s.comment),
    "codec": dict(label="Format", type="text", get=lambda s, L: s.codec, group=lambda s, L: [s.codec]),
    "bitrate": dict(label="Bitrate", type="num", get=lambda s, L: "%d kbps" % s.t["bitrate"] if s.t.get("bitrate") else "",
                    num=lambda s, L: s.t.get("bitrate") or 0),
    "sampleRate": dict(label="Sample rate", type="num",
                       get=lambda s, L: "%g kHz" % (s.t["sampleRate"] / 1000) if s.t.get("sampleRate") else "",
                       num=lambda s, L: s.t.get("sampleRate") or 0),
    "bpm": dict(label="BPM", type="num", get=lambda s, L: s.bpm or "", num=lambda s, L: s.bpm),
    "musicKey": dict(label="Key", type="text", get=lambda s, L: s.musicKey or "", group=lambda s, L: [s.musicKey or "?"]),
    "folder": dict(label="Folder", type="text", get=lambda s, L: s.dir, group=lambda s, L: [s.dir or "(top level)"]),
    "file": dict(label="File name", type="text", get=lambda s, L: s.file),
    "path": dict(label="Path", type="text", get=lambda s, L: s.p),
    "size": dict(label="Size", type="num", get=lambda s, L: "%.1f MB" % (s.s / 1048576), num=lambda s, L: s.s),
    "plays": dict(label="Plays", type="num", stat=True, get=lambda s, L: L.stat(s)["plays"] or "", num=lambda s, L: L.stat(s)["plays"]),
    "skips": dict(label="Skips", type="num", stat=True, get=lambda s, L: L.stat(s)["skips"] or "", num=lambda s, L: L.stat(s)["skips"]),
    "listened": dict(label="Time listened", type="dur", stat=True,
                     get=lambda s, L: fmt_dur(L.stat(s)["secs"]) if L.stat(s)["secs"] else "", num=lambda s, L: L.stat(s)["secs"]),
    "lastPlayed": dict(label="Last played", type="date", stat=True, get=lambda s, L: fmt_date(L.stat(s)["last"]),
                       num=lambda s, L: L.stat(s)["last"], group=lambda s, L: [month_label(L.stat(s)["last"])]),
    "firstPlayed": dict(label="First played", type="date", stat=True, get=lambda s, L: fmt_date(L.stat(s)["first"]),
                        num=lambda s, L: L.stat(s)["first"]),
    "added": dict(label="Date added", type="date", get=lambda s, L: fmt_date(s.a), num=lambda s, L: s.a,
                  group=lambda s, L: [month_label(s.a)]),
    "modified": dict(label="Modified", type="date", get=lambda s, L: fmt_date(s.m), num=lambda s, L: s.m),
    "rating": dict(label="Rating", type="num", stat=True, get=lambda s, L: stars_text(L.stat(s)["rating"]),
                   num=lambda s, L: L.stat(s)["rating"],
                   group=lambda s, L: [stars_text(L.stat(s)["rating"]) if L.stat(s)["rating"] else "Unrated"]),
    "fav": dict(label="Favourite", type="bool", stat=True, get=lambda s, L: "♥" if L.stat(s)["fav"] else "",
                num=lambda s, L: 1 if L.stat(s)["fav"] else 0),
}
GROUPABLE = ["artist", "albumArtist", "album", "genre", "mood", "year", "decade", "folder", "codec", "composer", "rating",
             "added", "lastPlayed"]
DEFAULT_COLUMNS = ["track", "title", "artist", "album", "year", "genre", "duration", "plays"]

ALIAS = {
    "t": "title", "title": "title", "a": "artist", "artist": "artist", "al": "album", "album": "album", "aa": "albumArtist",
    "albumartist": "albumArtist", "g": "genre", "genre": "genre", "y": "year", "year": "year", "decade": "decade",
    "track": "track", "disc": "disc", "dur": "duration", "duration": "duration", "length": "duration", "len": "duration",
    "c": "composer", "composer": "composer", "fmt": "codec", "format": "codec", "codec": "codec", "ext": "ext",
    "br": "bitrate", "bitrate": "bitrate", "bpm": "bpm", "f": "folder", "folder": "folder", "dir": "folder",
    "file": "file", "path": "path", "p": "plays", "plays": "plays", "skips": "skips", "listened": "listened",
    "lp": "lastPlayed", "lastplayed": "lastPlayed", "played": "lastPlayed", "fp": "firstPlayed",
    "firstplayed": "firstPlayed", "added": "added", "modified": "modified", "r": "rating", "rating": "rating",
    "stars": "rating", "is": "is", "has": "has", "samplerate": "sampleRate", "sr": "sampleRate", "mood": "mood",
    "mo": "mood", "comment": "comment",
}

QUERY_HELP = ("artist:radiohead  year:1995-2000  -genre:live  plays:>5  added:<30d  is:fav  has:lyrics  "
              "mood:calm|happy  \"exact phrase\"")


def parse_query(q):
    terms = []
    for m in re.finditer(r'(-)?(?:([A-Za-z]+):)?("[^"]*"?|\S+)', q or ""):
        neg = bool(m.group(1))
        field = ALIAS.get(m.group(2).lower()) if m.group(2) else None
        value = m.group(3)
        if m.group(2) and not field:
            value = m.group(2) + ":" + value
            field = None
        if value.startswith('"'):
            value = value.strip('"')
        if value:
            terms.append((neg, field, value))
    return terms


def _rel_date(v):
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(h|d|w|m|mo|y)", v, re.I)
    if not m:
        return None
    return float(m.group(1)) * {"h": 3600e3, "d": 864e5, "w": 6048e5, "m": 2592e6, "mo": 2592e6, "y": 31536e6}[m.group(2).lower()]


def _dur_val(v):
    p = v.split(":")
    try:
        p = [float(x) for x in p]
    except ValueError:
        return float("nan")
    return p[0] * 60 + p[1] if len(p) == 2 else p[0] * 3600 + p[1] * 60 + p[2] if len(p) == 3 else p[0]


def _date_range(v):
    m = re.fullmatch(r"(\d{4})(?:-(\d{1,2}))?(?:-(\d{1,2}))?", v)
    if not m:
        return None
    y = int(m.group(1))
    mo = int(m.group(2)) if m.group(2) else None
    d = int(m.group(3)) if m.group(3) else None
    ts = lambda *a: datetime(*a).timestamp() * 1000  # noqa: E731
    try:
        start = ts(y, mo or 1, d or 1)
        if d is not None:
            end = start + 864e5
        elif mo is not None:
            end = ts(y + (mo == 12), mo % 12 + 1, 1)
        else:
            end = ts(y + 1, 1, 1)
    except ValueError:
        return None
    return start, end


def _has_art(s):
    return bool(s.t.get("pic") or s.cv or s.artCache or s.artOverride)


def _make_test(field, value, L):
    if not field:
        n = norm(value)

        def test(s):
            if s._search is None:
                s._search = norm(" ".join([s.title, s.artist, s.album, s.albumArtist, s.genre, s.mood, s.dir or "", s.file,
                                           s.composer]))
            return n in s._search
        return test
    if field in ("is", "has"):
        st = L.stat
        checks = {
            "fav": lambda s: st(s)["fav"], "favourite": lambda s: st(s)["fav"], "favorite": lambda s: st(s)["fav"],
            "loved": lambda s: st(s)["fav"], "played": lambda s: st(s)["plays"] > 0, "unplayed": lambda s: not st(s)["plays"],
            "rated": lambda s: st(s)["rating"] > 0, "compilation": lambda s: s.compilation, "lossless": lambda s: s.lossless,
            "lossy": lambda s: not s.lossless, "lyrics": lambda s: bool(s.t.get("hasLyrics")), "art": _has_art,
            "cover": _has_art, "mood": lambda s: bool(s.moods), "edited": lambda s: s.edited, "podcast": lambda s: s.podcast,
            "tags": lambda s: bool(s.t.get("title")), "skipped": lambda s: st(s)["skips"] > 0,
        }
        return checks.get(value.lower(), lambda s: False)
    if field == "ext":
        vs = re.split(r"[|,]", value.lower())
        return lambda s: s.ext in vs
    F = FIELDS[field]
    get = F["get"]
    if F["type"] == "text":
        tests = []
        for a in [x.strip() for x in value.split("|") if x.strip()]:
            if a.startswith("="):
                n = norm(a[1:])
                tests.append(lambda x, n=n: norm(x) == n)
            elif a.startswith("^"):
                n = norm(a[1:])
                tests.append(lambda x, n=n: norm(x).startswith(n))
            else:
                n = norm(a)
                tests.append(lambda x, n=n: n in norm(x))
        return lambda s: any(t(get(s, L)) for t in tests)
    num = lambda s: F["num"](s, L) or 0  # noqa: E731
    m = re.match(r"^(>=|<=|>|<|=)?(.+)$", value)
    op, v = m.group(1) or "=", m.group(2)
    if F["type"] == "date":
        rel = _rel_date(v)
        if rel is not None:
            cutoff = now_ms() - rel
            if op in ("<", "<=", "="):
                return lambda s: num(s) >= cutoff
            return lambda s: 0 < num(s) < cutoff
        r = _date_range(v)
        if not r:
            return lambda s: False
        return {
            ">": lambda s: num(s) >= r[1], ">=": lambda s: num(s) >= r[0], "<": lambda s: 0 < num(s) < r[0],
            "<=": lambda s: 0 < num(s) < r[1],
        }.get(op, lambda s: r[0] <= num(s) < r[1])
    conv = _dur_val if F["type"] == "dur" else (lambda x: float(x) if re.fullmatch(r"-?[\d.]+", x) else float("nan"))
    rng = re.fullmatch(r"([\d.:]+)\s*(?:-|\.\.)\s*([\d.:]+)", v)
    if rng and op == "=":
        a, b = conv(rng.group(1)), conv(rng.group(2))
        return lambda s: a <= num(s) <= b
    x = conv(v)
    if x != x:  # NaN
        return lambda s: False
    return {">": lambda s: num(s) > x, "<": lambda s: num(s) < x, ">=": lambda s: num(s) >= x, "<=": lambda s: num(s) <= x,
            "=": lambda s: num(s) == x}[op]


def filter_songs(songs, query, L):
    terms = parse_query(query)
    if not terms:
        return list(songs)
    tests = []
    for neg, field, value in terms:
        f = _make_test(field, value, L)
        tests.append((lambda s, f=f: not f(s)) if neg else f)
    return [s for s in songs if all(t(s) for t in tests)]


def sort_songs(songs, specs, L):
    """specs: [{"field": name, "dir": 1|-1}] — stable multi-key sort."""
    out = list(songs)
    for sp in reversed(specs or []):
        F = FIELDS.get(sp.get("field")) or FIELDS["title"]
        if "num" in F:
            key = lambda s, F=F: F["num"](s, L) or 0  # noqa: E731
        else:
            g = F.get("sort") or F["get"]
            key = lambda s, g=g: sort_key(g(s, L) or "")  # noqa: E731
        out.sort(key=key, reverse=sp.get("dir", 1) < 0)
    return out


def group_songs(songs, field, L):
    F = FIELDS[field]
    groups = {}
    for s in songs:
        keys = F["group"](s, L) if "group" in F else [str(F["get"](s, L) or "—")]
        for k in keys:
            gid = s.albumKey if field == "album" else (norm(k) or k)
            g = groups.get(gid)
            if g is None:
                g = groups[gid] = {"id": gid, "label": k, "songs": [], "sub": s.albumArtist if field == "album" else ""}
            g["songs"].append(s)
    return list(groups.values())


def album_order(songs):
    return sorted(songs, key=lambda s: (s.disc or 0, s.track or 0, sort_key(s.file)))


# ---------------- scanning ----------------
def _pick_covers(images):
    def rank(n):
        n = n.lower()
        if re.match(r"^(cover|folder|front)\.", n):
            return 0
        if re.match(r"^(album|albumart|artwork)", n):
            return 1
        if "cover" in n or "front" in n:
            return 2
        return 3
    best = {}
    for p in images:
        d, r = dirname(p), rank(basename(p))
        if r > 2:
            continue
        if d not in best or r < best[d][0]:
            best[d] = (r, p)
    return {d: v[1] for d, v in best.items()}


def walk(root, video=True):
    """All audio files (and videos, for their sound) (sorted, folders first-level order kept) and images under root."""
    files, images, seen = [], [], set()

    def rec(d, depth):
        if depth > 40:
            return
        try:
            rp = os.path.realpath(fs_path(d))
        except OSError:
            return
        if rp in seen:
            return
        seen.add(rp)
        try:
            entries = sorted(os.scandir(fs_path(d)), key=lambda e: e.name)
        except OSError:
            return
        sub = []
        for e in entries:
            if e.name.startswith("."):
                continue
            p = ui_path(os.path.join(d, e.name))
            try:
                if e.is_dir():
                    if os.path.exists(os.path.join(e.path, ".muziqmd-downloads")):
                        continue    # downloaded podcast episodes (Settings → Playback → download folder)
                    sub.append(p)
                elif AUDIO_RE.search(e.name) or (video and VIDEO_RE.search(e.name)):
                    st = e.stat()
                    files.append({"p": p, "s": st.st_size, "m": int(st.st_mtime * 1000)})
                elif IMAGE_RE.search(e.name):
                    images.append(p)
            except OSError:
                pass
        for x in sub:
            rec(x, depth + 1)
    rec(root, 0)
    return files, images


class Library:
    """Songs from the library folders, hydrated with edits and downloaded art."""

    def __init__(self, cfg, state):
        self.cfg = cfg
        self.state = state
        self.path = os.path.join(cfg, "library-v2.json")
        self.raw = []
        self.all_songs = []
        self.songs = []
        self.books = []
        self.podcasts = []
        self.by_path = {}
        self.by_key = {}
        self.roots = []
        self.opts = {"guess": True, "podcastRoots": [], "audiobookRoots": [], "video": True}
        self.art_index = set()
        self.version = 0
        self.listeners = []
        self.lock = threading.RLock()
        self.scanning = False

    def on(self, fn):
        self.listeners.append(fn)

    def emit(self, what="library"):
        self.version += 1
        for fn in list(self.listeners):
            fn(what)

    def stat(self, s):
        return self.state.song_stat(s.key)

    def load(self):
        data = read_json(self.path)
        if data is None:
            # Carry the Android-compatible v1 cache over (keeps "date added" and identical song keys).
            data = read_json(os.path.join(self.cfg, "library.json")) or {}
        self.load_art_index()
        self.set_records(data.get("songs") or [])

    def load_art_index(self):
        try:
            self.art_index = {"art/" + n for n in os.listdir(os.path.join(self.cfg, "art"))}
        except OSError:
            self.art_index = set()

    def rehydrate(self):
        self.set_records(self.raw)

    def set_records(self, recs):
        overrides = self.state.overrides
        songs = []
        for r in recs:
            try:
                songs.append(hydrate(r, self.opts, overrides, self.art_index))
            except Exception:  # noqa: BLE001 - one bad record must not hide the library
                pass
        with self.lock:
            self.raw = recs
            self.all_songs = songs
            self.songs = [s for s in songs if not s.podcast and not s.book]
            self.books = [s for s in songs if s.book]
            self.podcasts = [s for s in songs if s.podcast]
            self.by_path = {s.p: s for s in songs}
            self.by_key = {}
            for s in songs:
                self.by_key.setdefault(s.key, s)
        self.emit("library")

    def save(self):
        write_json(self.path, {"version": 2, "songs": self.raw})

    def scan(self, roots, progress=lambda *a: None, full=False):
        """Scan all roots; read tags of new or changed files. progress(phase, done, total, info)."""
        self.scanning = True
        try:
            prev = {r["p"]: r for r in self.raw}
            seen, nxt, todo = set(), [], []
            for root in roots:
                progress("listing", 0, 0, root)
                if not os.path.isdir(fs_path(root)):
                    progress("error", 0, 0, "Can't open " + root)
                    continue
                files, images = walk(root, self.opts.get("video", True))
                covers = _pick_covers(images)
                for f in files:
                    if f["p"] in seen:
                        continue
                    seen.add(f["p"])
                    old = prev.get(f["p"])
                    rec = {"p": f["p"], "r": root, "s": f["s"], "m": f["m"], "a": old["a"] if old else now_ms(),
                           "t": old.get("t") if old else None}
                    cv = covers.get(dirname(f["p"]))
                    if cv:
                        rec["cv"] = cv
                    if not old or old.get("s") != f["s"] or old.get("m") != f["m"] or not old.get("t") or full:
                        todo.append(rec)
                    nxt.append(rec)
            total = len(todo)
            progress("reading", 0, total, "")
            done = [0]

            def work(rec):
                try:
                    rec["t"] = tagreader.read(fs_path(rec["p"]))
                except Exception as e:  # noqa: BLE001
                    rec["t"] = {"codec": rec["p"].rsplit(".", 1)[-1].upper(), "err": str(e)}
                done[0] += 1
                if done[0] % 10 == 0 or done[0] == total:
                    progress("reading", done[0], total, "")
            with ThreadPoolExecutor(max_workers=4) as ex:
                list(ex.map(work, todo))
            self.roots = list(roots)
            self.set_records(nxt)
            self.save()
            removed = len([p for p in prev if p not in seen])
            progress("done", total, total, {"count": len(nxt), "removed": removed})
            return len(nxt)
        finally:
            self.scanning = False

    # ---- helpers for views ----
    def albums(self, songs=None):
        return group_songs(songs if songs is not None else self.songs, "album", self)

    # ---- playlists synced from other devices ----
    def song_hint(self, k):
        s = self.by_key.get(k)
        if s is None:
            return None
        return [s.title, s.artist, s.album, s.file or basename(s.p or ""), int(round(s.dur or 0))]

    def playlist_songs(self, pl):
        """A playlist's songs on this device: [(key, song)] in order (song None when it isn't here). By
        key first; otherwise by the hint saved with the playlist — same title and artist, or file name."""
        idx = getattr(self, "_hint_idx", None)
        if idx is None or idx[0] != self.version:
            by_ta, by_file = {}, {}
            for s in self.all_songs:
                by_ta.setdefault(norm(s.title) + "|" + norm(re.split(r"\s*[;,&/]\s*", s.artist or "")[0]), s)
                by_file.setdefault((s.file or basename(s.p or "")).lower(), s)
            idx = self._hint_idx = (self.version, by_ta, by_file)
        _, by_ta, by_file = idx
        hints = pl.get("hints") or {}
        out = []
        for k in pl.get("items") or []:
            s = self.by_key.get(k)
            h = hints.get(k) if s is None else None
            if h:
                s = by_ta.get(norm(h[0]) + "|" + norm(re.split(r"\s*[;,&/]\s*", h[1] or "")[0])) or \
                    (by_file.get(h[3].lower()) if len(h) > 3 and h[3] else None)
            out.append((k, s))
        return out

    def art_source(self, s):
        """Best picture for a song: ('file', path) for images, ('embedded', path) or None."""
        if s.artOverride:
            return ("file", os.path.join(self.cfg, s.artOverride))
        if s.t.get("pic") and not s.remote:
            return ("embedded", s.p)
        if s.cv:
            return ("file", s.cv)
        if s.artCache:
            return ("file", os.path.join(self.cfg, s.artCache))
        if getattr(s, "video", False) and not s.remote:
            return ("embedded", s.p)    # a video's attached cover, else a frame from the video
        return None
