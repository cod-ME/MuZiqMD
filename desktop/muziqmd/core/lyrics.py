"""Lyrics: embedded tags -> .lrc file next to the song -> LRCLIB -> Musixmatch
(official API, needs your key) -> AZLyrics (page scrape, best effort).
Online results are cached in the config folder (lyrics/<hash>.json), shared
format with the Android app."""
import html
import json
import os
import re
import unicodedata
import urllib.parse

from . import tags as tagreader
from .online import NetError, request
from .store import read_json, write_json
from .util import fs_path, hash16, now_ms

PROVIDERS = {
    "embedded": "Embedded in the file",
    "lrc": ".lrc file next to the song",
    "lrclib": "LRCLIB (free, time-synced)",
    "musixmatch": "Musixmatch (needs an API key)",
    "azlyrics": "AZLyrics",
}
DEFAULT_ORDER = ["embedded", "lrc", "lrclib", "musixmatch", "azlyrics"]


def cache_path(cfg, song):
    return os.path.join(cfg, "lyrics", hash16(song.key) + ".json")


def parse_lrc(text):
    if not text:
        return None
    offset, lines = 0.0, []
    for raw in re.split(r"\r?\n", text):
        off = re.match(r"^\[offset:\s*([+-]?\d+)\]", raw, re.I)
        if off:
            offset = int(off.group(1)) / 1000
            continue
        stamps = re.findall(r"\[(\d{1,3}):(\d{1,2}(?:[.:]\d{1,3})?)\]", raw)
        if not stamps:
            continue
        content = re.sub(r"\[[^\]]*\]", "", raw).strip()
        for mm, ss in stamps:
            lines.append((int(mm) * 60 + float(ss.replace(":", ".")) - offset, content))
    lines.sort(key=lambda x: x[0])
    return lines or None


def plain_from_lrc(lines):
    return "\n".join(t for _, t in lines or [])


def _from_embedded(song, settings):
    plain, synced = tagreader.read_lyrics(fs_path(song.p))
    if synced:
        return {"synced": synced, "plain": plain or plain_from_lrc(parse_lrc(synced))}
    if plain:
        if re.match(r"^\s*\[\d+:\d+", plain):
            return {"synced": plain, "plain": plain_from_lrc(parse_lrc(plain))}
        return {"plain": plain}
    return None


def _from_lrc_file(song, settings):
    base = re.sub(r"\.[^.\\/]+$", "", song.p)
    for p in (base + ".lrc", base + ".LRC", base + ".txt"):
        try:
            with open(fs_path(p), "rb") as f:
                text = f.read().decode("utf-8", "replace")
        except OSError:
            continue
        if p.lower().endswith(".lrc"):
            return {"synced": text, "plain": plain_from_lrc(parse_lrc(text))}
        return {"plain": text}
    return None


def _fetch_text(url, headers=None):
    status, body = request(url, headers=headers or {})
    if status == 404:
        return None
    if status >= 400:
        raise NetError("HTTP %d" % status)
    return body


def _from_lrclib(song, settings):
    q = {"artist_name": song.artist, "track_name": song.title, "album_name": song.album}
    if song.dur:
        q["duration"] = int(round(song.dur))
    ua = {"User-Agent": "MuZiqMD music player"}
    body = _fetch_text("https://lrclib.net/api/get?" + urllib.parse.urlencode(q), ua)
    hit = json.loads(body) if body else None
    if not hit or not (hit.get("plainLyrics") or hit.get("syncedLyrics")):
        s = _fetch_text("https://lrclib.net/api/search?" + urllib.parse.urlencode({"track_name": song.title,
                                                                                  "artist_name": song.artist}), ua)
        lst = json.loads(s) if s else []
        lst.sort(key=lambda x: abs((x.get("duration") or 0) - (song.dur or 0)))
        hit = next((x for x in lst if x.get("syncedLyrics") or x.get("plainLyrics")), None)
    if not hit:
        return None
    if hit.get("instrumental"):
        return {"plain": "(Instrumental)"}
    synced = hit.get("syncedLyrics") or None
    return {"synced": synced, "plain": hit.get("plainLyrics") or (plain_from_lrc(parse_lrc(synced)) if synced else "")}


def _from_musixmatch(song, settings):
    key = settings.get("musixmatchKey")
    if not key:
        return None
    q = urllib.parse.urlencode({"q_track": song.title, "q_artist": song.artist, "apikey": key, "format": "json"})
    body = _fetch_text("https://api.musixmatch.com/ws/1.1/matcher.lyrics.get?" + q)
    if not body:
        return None
    j = json.loads(body)
    text = (((j.get("message") or {}).get("body") or {}).get("lyrics") or {}).get("lyrics_body") if isinstance(j, dict) else None
    if not text:
        return None
    partial = bool(re.search(r"NOT for Commercial use", text, re.I))
    text = re.sub(r"\*{3,}[\s\S]*$", "", text)
    return {"plain": re.sub(r"\(\d+\)\s*$", "", text).strip(), "partial": partial}


def _az_slug(s):
    s = unicodedata.normalize("NFKD", str(s).lower())
    return re.sub(r"[^a-z0-9]", "", "".join(c for c in s if not 0x300 <= ord(c) < 0x370))


def _from_azlyrics(song, settings):
    artist = _az_slug(re.sub(r"^the\s+", "", re.split(r"\s*;\s*", song.artist)[0], flags=re.I))
    title = _az_slug(re.sub(r"\s*[([][^)\]]*(remaster|live|version|edit|mix)[^)\]]*[)\]]", "", song.title, flags=re.I))
    if not artist or not title:
        return None
    page = _fetch_text("https://www.azlyrics.com/lyrics/%s/%s.html" % (artist, title),
                       {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64)"})
    if not page:
        return None
    marker = page.find("<!-- Usage of azlyrics.com content")
    if marker < 0:
        return None
    start = page.find("-->", marker) + 3
    end = page.find("</div>", start)
    text = html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"<br\s*/?>", "\n", page[start:end], flags=re.I))).strip()
    return {"plain": text} if text else None


FETCH = {"embedded": _from_embedded, "lrc": _from_lrc_file, "lrclib": _from_lrclib, "musixmatch": _from_musixmatch,
         "azlyrics": _from_azlyrics}
LOCAL = {"embedded", "lrc"}     # read from your own files: never cached, always looked at


# ---------------- sources you add yourself (Settings → Online → Lyrics sources → +) ----------------
# {"id": "c-…", "name": "…", "kind": "folder", "path": "~/Lyrics"}
#   a folder of .lrc / .txt files named "Artist - Title", "Title" or "Artist/Title", anywhere inside
# {"id": "c-…", "name": "…", "kind": "web", "url": "https://…/{artist}/{title}", "format": "auto"|"text"|"json"|"html",
#  "field": "data.lyrics" (json), "start": "<div class=lyrics>", "end": "</div>" (html)}
def custom_sources(settings):
    return [c for c in (settings.get("lyricsCustom") or []) if isinstance(c, dict) and c.get("id")]


def source_names(settings):
    """Every source's name, built-in and your own."""
    out = dict(PROVIDERS)
    for c in custom_sources(settings):
        out[c["id"]] = c.get("name") or ("Lyrics folder" if c.get("kind") == "folder" else "Lyrics website")
    return out


def full_order(settings):
    """All sources in the order they're tried (new ones at the end)."""
    names = source_names(settings)
    order = [p for p in (settings.get("lyricsOrder") or DEFAULT_ORDER) if p in names]
    return order + [p for p in names if p not in order]


def _norm(s):
    s = unicodedata.normalize("NFKD", str(s or "").lower())
    s = "".join(c for c in s if not 0x300 <= ord(c) < 0x370)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


_folder_index = {}    # folder -> (built at, {normalised name: path})


def _index_folder(folder):
    import time
    hit = _folder_index.get(folder)
    if hit and time.monotonic() - hit[0] < 600:
        return hit[1]
    idx = {}
    for dirpath, _, files in os.walk(folder):
        for f in files:
            stem, ext = os.path.splitext(f)
            if ext.lower() not in (".lrc", ".txt"):
                continue
            full = os.path.join(dirpath, f)
            parent = os.path.basename(dirpath)
            for name in (stem, parent + " - " + stem):
                idx.setdefault(_norm(name), full)
    _folder_index[folder] = (time.monotonic(), idx)
    return idx


def _read_lyrics_file(path):
    with open(path, "rb") as f:
        raw = f.read(2 << 20)
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    return _as_result(text)


def _as_result(text):
    text = (text or "").strip()
    if not text:
        return None
    if parse_lrc(text):
        return {"synced": text, "plain": plain_from_lrc(parse_lrc(text))}
    return {"plain": text}


def _from_folder(src, song):
    folder = os.path.expanduser(src.get("path") or "")
    if not os.path.isdir(fs_path(folder)):
        return None
    idx = _index_folder(fs_path(folder))
    artist = re.split(r"\s*;\s*", song.artist or "")[0]
    for name in (artist + " - " + song.title, song.title + " - " + artist, song.title):
        p = idx.get(_norm(name))
        if p:
            return _read_lyrics_file(p)
    return None


def _dig(o, path):
    for part in [x for x in re.split(r"[.\[\]]+", path or "") if x]:
        if isinstance(o, list):
            try:
                o = o[int(part)]
            except (ValueError, IndexError):
                return None
        elif isinstance(o, dict):
            o = o.get(part)
        else:
            return None
    return o


def _from_web(src, song):
    tpl = src.get("url") or ""
    if not tpl.startswith(("http://", "https://")):
        return None
    artist = re.split(r"\s*;\s*", song.artist or "")[0]
    vals = {"artist": artist, "title": song.title or "", "album": song.album or "",
            "duration": str(int(round(song.dur or 0)))}
    url = re.sub(r"\{(artist|title|album|duration)\}", lambda m: urllib.parse.quote(vals[m.group(1)]), tpl)
    body = _fetch_text(url, {"User-Agent": "MuZiqMD music player"})
    if not body:
        return None
    fmt = src.get("format") or "auto"
    if fmt in ("json", "auto"):
        try:
            j = json.loads(body)
        except ValueError:
            j = None
        if j is not None:
            if src.get("field"):
                v = _dig(j, src["field"])
            else:
                if isinstance(j, list):
                    j = j[0] if j else {}
                v = next((j.get(k) for k in ("syncedLyrics", "plainLyrics", "lyrics", "lyric", "text", "content")
                          if isinstance(j, dict) and j.get(k)), None)
            return _as_result(v if isinstance(v, str) else None)
        if fmt == "json":
            raise ValueError("that address didn’t return JSON")
    if fmt == "html" or (fmt == "auto" and re.search(r"<(html|body|div|p)\b", body[:4000], re.I)):
        start, end = src.get("start") or "", src.get("end") or ""
        if start:
            i = body.find(start)
            if i < 0:
                return None
            body = body[i + len(start):]
        if end:
            j = body.find(end)
            body = body[:j] if j >= 0 else body
        body = html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"<br\s*/?>|</p>", "\n", body, flags=re.I)))
    return _as_result(body)


def _fetcher(p, settings):
    if p in FETCH:
        return FETCH[p]
    src = next((c for c in custom_sources(settings) if c["id"] == p), None)
    if not src:
        return None
    if src.get("kind") == "folder":
        return lambda song, settings: _from_folder(src, song)
    return lambda song, settings: _from_web(src, song)


def test_source(src, song):
    """Try one source (perhaps not saved yet) on a song: the result, or raises."""
    return _from_folder(src, song) if src.get("kind") == "folder" else _from_web(src, song)


class Lyrics:
    """Result: source, plain text, synced lines [(seconds, text)] or None, partial flag."""

    def __init__(self, source, plain, synced, partial=False):
        self.source, self.plain, self.synced, self.partial = source, plain or "", synced, partial


def _finish(r):
    synced = r.get("synced")
    lines = parse_lrc(synced) if isinstance(synced, str) else (synced or None)
    return Lyrics(r.get("source"), r.get("plain"), lines, bool(r.get("partial")))


def picked(settings, song):
    """The source you chose for this song (right-click → Lyrics from), if it still exists."""
    p = (settings.get("lyricsPick") or {}).get(getattr(song, "key", None) or "")
    return p if p and p in source_names(settings) else None


def set_picked(settings, song, src):
    """Make `src` the first source tried for this song (None: back to the usual order)."""
    picks = dict(settings.get("lyricsPick") or {})
    if src:
        picks.pop(song.key, None)
        picks[song.key] = src
        while len(picks) > 5000:          # keep the most recent choices
            picks.pop(next(iter(picks)))
    else:
        picks.pop(song.key, None)
    settings.save(lyricsPick=picks)


def get_lyrics(cfg, song, settings, force=False, only=None):
    from_plugin = str(song.key or "").startswith("plugin|")     # a plugin's song: looked up online only
    if song.remote and not from_plugin:
        return None
    off = settings.get("lyricsOff") or []
    order = [only] if only else [p for p in full_order(settings) if p not in off]
    if from_plugin:
        order = [p for p in order if p not in LOCAL]
    pick = None if only else picked(settings, song)
    if pick:
        # the source you chose for this song first (even one you've switched off), then the usual order
        order = [pick] + [p for p in order if p != pick]
    names = source_names(settings)
    local = LOCAL | {c["id"] for c in custom_sources(settings) if c.get("kind") == "folder"}
    cpath = cache_path(cfg, song)
    if not force:
        cached = read_json(cpath)
        if cached and (cached.get("plain") or cached.get("synced")):
            return _finish(cached)
        if cached and cached.get("none") and now_ms() - cached["none"] < 3 * 864e5 and not only:
            for p in [x for x in order if x in local]:
                try:
                    f = _fetcher(p, settings)
                    r = f(song, settings) if f else None
                except Exception:  # noqa: BLE001
                    r = None
                if r and (r.get("plain") or r.get("synced")):
                    return _finish(dict(r, source=p))
            return None
    errors = []
    for p in order:
        f = _fetcher(p, settings)
        if f is None:
            continue
        try:
            r = f(song, settings)
            if r and (r.get("plain") or r.get("synced")):
                res = dict(r, source=p)
                if p not in local:
                    write_json(cpath, {k: v for k, v in res.items() if v is not None})
                return _finish(res)
        except (NetError, ValueError, OSError) as e:
            errors.append("%s: %s" % (names.get(p, p), e))
    if not only:
        write_json(cpath, {"none": now_ms()})
    if errors:
        raise NetError("; ".join(errors))
    return None


def save_manual(cfg, song, text):
    lines = parse_lrc(text)
    write_json(cache_path(cfg, song), {"source": "manual", "plain": plain_from_lrc(lines) if lines else text,
                                       "synced": text if lines else None})


def clear_cache(cfg, song):
    write_json(cache_path(cfg, song), {"none": 0})


def has_cached(cfg, song):
    c = read_json(cache_path(cfg, song))
    return bool(c and (c.get("plain") or c.get("synced")))
