"""Online lookups (all free, no account needed unless noted):
  cover art        iTunes Search API, Deezer API
  moods            MusicBrainz tags (+ Last.fm tags with your own free API key)
  related artists  Deezer (SmartDJ)
  podcasts         iTunes podcast search + the show's own RSS feed
"""
import html
import ipaddress
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from email.utils import parsedate_to_datetime

from .store import read_json, write_json
from .util import hash16, norm, now_ms

UA = "MuZiqMD/2.0 (personal music player)"


class NetError(Exception):
    pass


def is_lan(host):
    host = (host or "").strip("[]")
    if host == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_private or ip.is_loopback or ip.is_link_local
    except ValueError:
        return False


_direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_default = urllib.request.build_opener()


def request(url, method="GET", headers=None, body=None, timeout=15, raw=False, limit=32 << 20):
    """-> (status, text or bytes). Status 0 means no connection (the error is raised as NetError)."""
    h = {"User-Agent": UA}
    h.update(headers or {})
    data = body.encode("utf-8") if isinstance(body, str) else body
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    host = urllib.parse.urlsplit(url).hostname
    opener = _direct if is_lan(host) else _default
    try:
        with opener.open(req, timeout=timeout) as r:
            payload = r.read(limit)
            status = r.status
            ctype = r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        try:
            payload = e.read(limit)
        except Exception:  # noqa: BLE001
            payload = b""
        status, ctype = e.code, e.headers.get("Content-Type", "") if e.headers else ""
    except (urllib.error.URLError, OSError, ValueError) as e:
        reason = getattr(e, "reason", e)
        raise NetError(str(reason) or "no connection") from e
    if raw:
        return status, payload
    m = re.search(r"charset=([\w-]+)", ctype or "", re.I)
    try:
        return status, payload.decode(m.group(1) if m else "utf-8", "replace")
    except LookupError:
        return status, payload.decode("utf-8", "replace")


def get_json(url, headers=None, timeout=15):
    h = {"Accept": "application/json"}
    h.update(headers or {})
    status, body = request(url, headers=h, timeout=timeout)
    if status == 404:
        return None
    if status in (429, 503):
        raise NetError("rate limited")
    if status >= 400:
        raise NetError("HTTP %d" % status)
    try:
        return json.loads(body)
    except ValueError:
        return None


def download(url, dest, limit=20 << 20, image=False, progress=None, timeout=60, cancel=None):
    """Download to dest (written to dest.part first). Returns the size. Setting the `cancel` event
    stops it at the next chunk (the part file is removed)."""
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    tmp = dest + ".part"
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    host = urllib.parse.urlsplit(url).hostname
    opener = _direct if is_lan(host) else _default
    try:
        with opener.open(req, timeout=timeout) as r, open(tmp, "wb") as f:
            if image and not (r.headers.get("Content-Type") or "").startswith("image/"):
                raise NetError("not an image")
            total = int(r.headers.get("Content-Length") or 0)
            size = 0
            while True:
                if cancel is not None and cancel.is_set():
                    raise NetError("cancelled")
                chunk = r.read(1 << 16)
                if not chunk:
                    break
                size += len(chunk)
                if size > limit:
                    raise NetError("file too large")
                f.write(chunk)
                if progress:
                    progress(size, total)
        os.replace(tmp, dest)
        return size
    except urllib.error.HTTPError as e:
        raise NetError("HTTP %d" % e.code) from e
    except (urllib.error.URLError, OSError) as e:
        raise NetError(str(getattr(e, "reason", e))) from e
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


# ---------------- cover art ----------------
def _sim(a, b):
    a, b = norm(a), norm(b)
    if not a or not b:
        return 0
    if a == b:
        return 1
    if a in b or b in a:
        return 0.8
    A, B = set(a.split(" ")), set(b.split(" "))
    return len(A & B) / max(len(A), len(B))


def search_art(artist, album):
    out = []
    term = urllib.parse.quote((artist + " " + album).strip())
    try:
        it = get_json("https://itunes.apple.com/search?term=%s&entity=album&limit=10" % term) or {}
        for r in it.get("results") or []:
            if r.get("artworkUrl100"):
                out.append({"source": "iTunes", "url": re.sub(r"/\d+x\d+bb\.", "/1000x1000bb.", r["artworkUrl100"]),
                            "thumb": r["artworkUrl100"], "album": r.get("collectionName"), "artist": r.get("artistName"),
                            "score": _sim(r.get("collectionName"), album) * 0.6 + _sim(r.get("artistName"), artist) * 0.4})
    except NetError:
        pass
    try:
        q = urllib.parse.quote('artist:"%s" album:"%s"' % (artist, album))
        dz = get_json("https://api.deezer.com/search/album?q=%s&limit=10" % q) or {}
        for r in dz.get("data") or []:
            if r.get("cover_xl"):
                an = (r.get("artist") or {}).get("name")
                out.append({"source": "Deezer", "url": r["cover_xl"], "thumb": r.get("cover_medium") or r["cover_xl"],
                            "album": r.get("title"), "artist": an,
                            "score": _sim(r.get("title"), album) * 0.6 + _sim(an, artist) * 0.4 + 0.01})
    except NetError:
        pass
    return sorted(out, key=lambda x: -x["score"])


def fetch_album_art(cfg, song):
    """Download art for one album into the cache (art/<hash>.jpg). True if found."""
    if not song.album or song.album == "Unknown album":
        return False
    hits = search_art("" if song.albumArtist == "Various artists" else song.albumArtist, song.album)
    if not hits or hits[0]["score"] < 0.55:
        return False
    download(hits[0]["url"], os.path.join(cfg, "art", hash16(song.albumKey) + ".jpg"), image=True)
    return True


# ---------------- moods ----------------
MOOD_WORDS = {
    "Happy": ["happy", "cheerful", "joyful", "joy", "fun", "feel good", "feelgood", "sunny", "good mood", "carefree"],
    "Sad": ["sad", "sadness", "melancholy", "melancholic", "melancolic", "depressing", "depressive", "sorrow", "tearjerker", "mournful", "grief", "crying"],
    "Heartbroken": ["heartbreak", "heartbroken", "breakup", "break up", "break-up", "heartache", "unrequited love"],
    "Lonely": ["lonely", "loneliness", "alone", "isolation", "solitude"],
    "Chill": ["chill", "chillout", "chill out", "relaxing", "relax", "mellow", "laid back", "laidback", "easy listening", "lounge", "downtempo", "smooth"],
    "Calm": ["calm", "peaceful", "serene", "tranquil", "soothing", "quiet", "gentle", "soft"],
    "Sleep": ["sleep", "sleepy", "lullaby", "bedtime", "relaxation"],
    "Focus": ["study", "focus", "concentration", "background", "studying", "work music", "instrumental focus"],
    "Reflective": ["reflective", "introspective", "thoughtful", "contemplative", "pensive", "meditative"],
    "Energetic": ["energetic", "energy", "upbeat", "high energy", "powerful", "fast", "adrenaline"],
    "Workout": ["workout", "gym", "running", "training", "pump up", "motivation", "motivational", "beast mode"],
    "Party": ["party", "dance", "danceable", "club", "dancefloor", "banger", "bangers"],
    "Euphoric": ["euphoric", "ecstatic", "blissful", "bliss", "rave", "uplifting trance"],
    "Aggressive": ["aggressive", "angry", "anger", "rage", "brutal", "furious", "violent", "heavy"],
    "Rebellious": ["rebellious", "rebel", "defiant", "protest", "riot", "anarchy"],
    "Confident": ["confident", "swagger", "empowering", "empowerment", "bold", "badass", "boss"],
    "Romantic": ["romantic", "love", "love songs", "love song", "tender", "in love", "wedding"],
    "Sensual": ["sensual", "sexy", "seductive", "steamy", "sultry", "slow jam", "slow jams"],
    "Dark": ["dark", "ominous", "haunting", "gloomy", "sinister", "brooding", "creepy", "eerie", "spooky"],
    "Tense": ["tense", "anxious", "anxiety", "nervous", "suspense", "suspenseful", "paranoid", "unsettling"],
    "Mysterious": ["mysterious", "mystical", "enigmatic", "mystery", "cryptic"],
    "Dreamy": ["dreamy", "ethereal", "atmospheric", "hypnotic", "spacey", "trippy", "psychedelic", "floating"],
    "Uplifting": ["uplifting", "inspiring", "inspirational", "anthemic", "feel-good", "life affirming"],
    "Hopeful": ["hopeful", "optimistic", "hope", "positive", "bright"],
    "Epic": ["epic", "cinematic", "majestic", "grand", "triumphant", "heroic", "orchestral epic"],
    "Nostalgic": ["nostalgic", "nostalgia", "bittersweet", "wistful", "sentimental", "memories", "throwback"],
    "Groovy": ["groovy", "funky", "groove", "grooves"],
    "Playful": ["playful", "quirky", "whimsical", "silly", "goofy", "humorous", "funny", "cute"],
    "Cozy": ["cozy", "cosy", "rainy day", "rainy", "rain", "autumn", "fall", "winter", "warm"],
    "Summer": ["summer", "summery", "beach", "tropical", "sunshine", "vacation", "holiday"],
    "Night": ["night", "late night", "nocturnal", "midnight", "night drive", "nighttime", "after hours"],
    "Driving": ["driving", "road trip", "roadtrip", "cruising", "drive", "highway"],
    "Spiritual": ["spiritual", "worship", "devotional", "sacred", "prayer", "praise", "meditation"],
}
MOODS = list(MOOD_WORDS)


def hidden_moods(settings=None):
    return {m.lower() for m in ((settings or {}).get("hiddenMoods") or [])}


def all_moods(settings=None, library=None):
    """Built-in moods (minus the ones you removed), then your own (Settings → Library → Moods), then any
    other mood already in your tags."""
    out, seen = [], set(hidden_moods(settings))
    extra = list((settings or {}).get("customMoods") or [])
    if library is not None:
        extra += sorted({m for s in library.all_songs for m in (getattr(s, "moods", None) or [])}, key=str.lower)
    for m in MOODS + extra:
        k = (m or "").strip()
        if k and k.lower() not in seen:
            seen.add(k.lower())
            out.append(k)
    return out
_WORD_TO_MOOD = {w: m for m, ws in MOOD_WORDS.items() for w in ws}


HIDDEN = set()    # built-in moods you removed: never guessed for your songs (kept up to date by the app)


def moods_from_tags(tags):
    score = {}
    for t in tags:
        m = _WORD_TO_MOOD.get(norm(t.get("name")))
        if m and m.lower() not in HIDDEN:
            score[m] = score.get(m, 0) + (t.get("count") or 1)
    return [m for m, _ in sorted(score.items(), key=lambda x: -x[1])[:3]]


_mb_lock = threading.Lock()
_mb_last = [0.0]


def _mb(url):
    with _mb_lock:  # MusicBrainz allows one request per second
        wait = 1.1 - (time.time() - _mb_last[0])
        if wait > 0:
            time.sleep(wait)
        _mb_last[0] = time.time()
    return get_json(url)


def _q(s):
    return '"' + re.sub(r'["\\]', " ", str(s)) + '"'


_artist_tags = {}


def fetch_moods(song, settings):
    tags = []
    key = settings.get("lastfmKey")
    enc = urllib.parse.quote
    if key:
        j = get_json("https://ws.audioscrobbler.com/2.0/?method=track.gettoptags&artist=%s&track=%s&api_key=%s&format=json"
                     "&autocorrect=1" % (enc(song.artist), enc(song.title), enc(key))) or {}
        tags = [{"name": t.get("name"), "count": int(t.get("count") or 1)} for t in (j.get("toptags") or {}).get("tag") or []]
    if not moods_from_tags(tags):
        j = _mb("https://musicbrainz.org/ws/2/recording/?query=%s&fmt=json&limit=5"
                % enc("recording:" + _q(song.title) + " AND artist:" + _q(song.artist))) or {}
        for r in j.get("recordings") or []:
            if (r.get("score") or 0) >= 80:
                tags += r.get("tags") or []
    moods = moods_from_tags(tags)
    if not moods:
        ak = norm(song.artist)
        if ak not in _artist_tags:
            at = []
            if key:
                j = get_json("https://ws.audioscrobbler.com/2.0/?method=artist.gettoptags&artist=%s&api_key=%s&format=json"
                             "&autocorrect=1" % (enc(song.artist), enc(key))) or {}
                at = [{"name": t.get("name"), "count": int(t.get("count") or 1)}
                      for t in ((j.get("toptags") or {}).get("tag") or [])[:30]]
            else:
                j = _mb("https://musicbrainz.org/ws/2/artist/?query=%s&fmt=json&limit=1" % enc("artist:" + _q(song.artist))) or {}
                a = (j.get("artists") or [None])[0]
                if a and (a.get("score") or 0) >= 90:
                    at = a.get("tags") or []
            _artist_tags[ak] = at
        moods = moods_from_tags(_artist_tags[ak])
    return moods


# ---------------- related artists (SmartDJ) ----------------
class Related:
    def __init__(self, cfg):
        self.path = os.path.join(cfg, "cache", "related.json")
        self.cache = read_json(self.path, {}) or {}
        self.lock = threading.Lock()

    def cached(self, artist):
        hit = self.cache.get(norm(artist))
        return hit["names"] if hit else None

    def fetch(self, artist):
        k = norm(artist)
        hit = self.cache.get(k)
        if hit and now_ms() - hit["ts"] < 60 * 864e5:
            return hit["names"]
        try:
            s = get_json("https://api.deezer.com/search/artist?q=%s&limit=3" % urllib.parse.quote(artist)) or {}
            data = s.get("data") or []
            a = next((x for x in data if norm(x.get("name")) == k), data[0] if data else None)
            names = []
            if a:
                r = get_json("https://api.deezer.com/artist/%s/related?limit=40" % a["id"]) or {}
                names = [x.get("name") for x in r.get("data") or [] if x.get("name")]
            with self.lock:
                self.cache[k] = {"names": names, "ts": now_ms()}
                write_json(self.path, self.cache)
            return names
        except NetError:
            return hit["names"] if hit else []


# ---------------- podcasts ----------------
def search_podcasts(term):
    j = get_json("https://itunes.apple.com/search?media=podcast&entity=podcast&limit=25&term=%s" % urllib.parse.quote(term)) or {}
    return [{"title": r.get("collectionName"), "author": r.get("artistName"), "url": r.get("feedUrl"),
             "image": r.get("artworkUrl600") or r.get("artworkUrl100"), "genre": r.get("primaryGenreName")}
            for r in j.get("results") or [] if r.get("feedUrl")]


def _decode_xml(s):
    if not s:
        return ""
    m = re.fullmatch(r"\s*<!\[CDATA\[([\s\S]*?)\]\]>\s*", s)
    if m:
        return m.group(1).strip()
    return html.unescape(s).strip()


def _tag(xml, name):
    m = re.search(r"<" + re.escape(name) + r"(?:\s[^>]*)?>([\s\S]*?)</" + re.escape(name) + ">", xml, re.I)
    return _decode_xml(m.group(1)) if m else ""


def _attr(xml, name, a):
    m = re.search(r"<" + re.escape(name) + r"\s[^>]*" + a + r"\s*=\s*[\"']([^\"']*)[\"']", xml, re.I)
    return _decode_xml(m.group(1)) if m else ""


def strip_html(s):
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    s = re.sub(r"</p>", "\n\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    return re.sub(r"\n{3,}", "\n\n", html.unescape(s)).strip()


def _duration(s):
    if not s:
        return 0
    if s.isdigit():
        return int(s)
    try:
        p = [float(x) for x in s.split(":")]
    except ValueError:
        return 0
    return p[0] * 3600 + p[1] * 60 + p[2] if len(p) == 3 else p[0] * 60 + p[1] if len(p) == 2 else 0


def _date(s):
    try:
        return int(parsedate_to_datetime(s).timestamp() * 1000)
    except (TypeError, ValueError, IndexError):
        try:
            return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() * 1000)
        except ValueError:
            return 0


def parse_feed(xml, url):
    head = re.split(r"<item[\s>]", xml, maxsplit=1, flags=re.I)[0]
    feed = {"url": url, "title": _tag(head, "title"), "author": _tag(head, "itunes:author"),
            "description": strip_html(_tag(head, "description") or _tag(head, "itunes:summary")),
            "image": _attr(head, "itunes:image", "href") or _tag(_tag(head, "image"), "url"), "episodes": []}
    for it in re.findall(r"<item[\s>][\s\S]*?</item>", xml, re.I):
        enc = _attr(it, "enclosure", "url")
        if not enc:
            continue
        guid = _tag(it, "guid") or enc
        feed["episodes"].append({
            "key": "ep|" + hash16(url + "|" + guid), "title": _tag(it, "title") or "Episode", "url": enc,
            "type": _attr(it, "enclosure", "type") or "audio/mpeg", "date": _date(_tag(it, "pubDate")),
            "dur": _duration(_tag(it, "itunes:duration")), "image": _attr(it, "itunes:image", "href") or feed["image"],
            "notes": strip_html(_tag(it, "content:encoded") or _tag(it, "description") or _tag(it, "itunes:summary"))[:4000],
        })
    feed["episodes"].sort(key=lambda e: -e["date"])
    return feed


def fetch_feed(url):
    status, body = request(url, headers={"Accept": "application/rss+xml, application/xml, text/xml, */*"}, timeout=30)
    if status >= 400:
        raise NetError("Feed returned HTTP %d" % status)
    if not re.search(r"<rss|<feed|<channel", body or "", re.I):
        raise NetError("That address isn’t a podcast feed")
    return parse_feed(body, url)
