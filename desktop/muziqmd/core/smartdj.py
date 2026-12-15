"""SmartDJ: endless stations of similar music from your own library.
Similarity = genre (and genre family) + mood + related artists (Deezer)
+ songs you tend to play together + era + tempo, with artists kept apart.

Stations can also follow one thing only:
  tempo   — songs at a similar BPM (half/double time counts), with similar energy;
  melody  — songs with a similar 12-note fingerprint and a key that mixes well;
  lyrics  — songs whose words are about the same things (TF-IDF over the lyrics you have).
Tempo and melody use the audio analysis (Settings → Library → Analyse songs)."""
import json
import math
import os
import re

from .shuffle import rand01, rand_int
from .util import norm, now_ms

FAMILIES = {
    "rock": ["rock", "grunge", "punk", "alternative", "indie", "garage", "shoegaze", "emo", "post rock", "britpop"],
    "metal": ["metal", "core", "thrash", "doom", "sludge", "djent"],
    "pop": ["pop", "synthpop", "k pop", "j pop", "dance pop", "electropop", "teen"],
    "electronic": ["electronic", "electro", "techno", "house", "trance", "edm", "dubstep", "drum and bass", "drum bass", "idm",
                   "ambient", "synthwave", "downtempo", "trip hop", "garage", "breakbeat", "chillwave", "lo fi"],
    "hiphop": ["hip hop", "hip-hop", "rap", "trap", "grime", "drill", "boom bap"],
    "rnb": ["r b", "rnb", "soul", "funk", "motown", "neo soul", "disco"],
    "jazz": ["jazz", "bebop", "swing", "big band", "fusion", "bossa"],
    "classical": ["classical", "baroque", "romantic", "opera", "symphony", "chamber", "orchestral", "soundtrack", "score", "piano"],
    "folk": ["folk", "acoustic", "singer songwriter", "americana", "country", "bluegrass", "celtic"],
    "latin": ["latin", "reggaeton", "salsa", "bachata", "cumbia", "samba", "tango", "merengue"],
    "reggae": ["reggae", "dub", "ska", "dancehall", "afrobeat", "afrobeats", "amapiano"],
    "blues": ["blues"],
}


def families(genres):
    out = set()
    for g in genres:
        n = " " + norm(g) + " "
        for f, words in FAMILIES.items():
            if any((" " + w + " ") in n or w in n for w in words):
                out.add(f)
    return out


def _first_artist(s):
    return norm(s.artists[0] if s.artists else s.artist)


MODES = {"all": "Everything", "tempo": "Tempo", "melody": "Melody", "lyrics": "Lyrics"}
STOP = set("""a about above after again against all am an and any are as at be because been before being below between
both but by can could did do does doing down during each few for from further had has have having he her here hers
herself him himself his how i if in into is it its itself just me more most my myself no nor not now of off on once only
or other our ours ourselves out over own same she should so some such than that the their theirs them themselves then
there these they this those through to too under until up very was we were what when where which while who whom why will
with you your yours yourself yourselves oh ooh yeah yea na la da hey uh woah whoa ah aah gonna wanna gotta cause cuz
dont im ive ill youre thats its cant wont aint got get gets let lets like just know dont ya yo baby""".split())


def words(text):
    text = re.sub(r"\[[^\]]*\]", " ", (text or "").lower())
    return [w for w in re.findall(r"[^\W\d_]{3,}", text) if w not in STOP]


class LyricsIndex:
    """Word fingerprints of the lyrics you have (embedded, .lrc files and downloaded), for 'similar lyrics'."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.path = os.path.join(cfg, "lyrics-index.json")
        self.vecs = None
        self.df = {}

    def load(self):
        if self.vecs is None:
            try:
                with open(self.path) as fh:
                    d = json.load(fh)
                self.vecs, self.df = d.get("vecs") or {}, d.get("df") or {}
            except (OSError, ValueError):
                self.vecs, self.df = {}, {}
        return self.vecs

    def build(self, songs, settings, progress=None, cancel=None):
        from . import lyrics as lyricsmod
        from .store import read_json
        self.load()
        tf = {}
        total = len(songs)
        for i, s in enumerate(songs):
            if cancel is not None and cancel.is_set():
                break
            if s.remote or s.podcast or s.book:
                continue
            text = None
            c = read_json(lyricsmod.cache_path(self.cfg, s))
            if c and (c.get("plain") or c.get("synced")):
                text = c.get("plain") or lyricsmod.plain_from_lrc(lyricsmod.parse_lrc(c.get("synced")))
            elif s.t.get("hasLyrics"):
                try:
                    plain, synced = lyricsmod.tagreader.read_lyrics(lyricsmod.fs_path(s.p))
                    text = plain or lyricsmod.plain_from_lrc(lyricsmod.parse_lrc(synced))
                except Exception:  # noqa: BLE001
                    text = None
            if text:
                ws = words(text)
                if len(ws) >= 12:
                    counts = {}
                    for w in ws:
                        counts[w] = counts.get(w, 0) + 1
                    tf[s.key] = counts
            if progress and i % 200 == 0:
                progress(i, total)
        df = {}
        for counts in tf.values():
            for w in counts:
                df[w] = df.get(w, 0) + 1
        n = max(1, len(tf))
        vecs = {}
        for k, counts in tf.items():
            v = {w: (1 + math.log(c)) * math.log((1 + n) / (1 + df[w])) for w, c in counts.items()}
            top = sorted(v.items(), key=lambda x: -x[1])[:80]
            norm_ = math.sqrt(sum(x * x for _, x in top)) or 1
            vecs[k] = {w: round(x / norm_, 4) for w, x in top}
        self.vecs, self.df = vecs, df
        try:
            with open(self.path + ".tmp", "w") as fh:
                json.dump({"vecs": vecs, "df": {}}, fh, separators=(",", ":"))
            os.replace(self.path + ".tmp", self.path)
        except OSError:
            pass
        return len(vecs)


def _cos(a, b):
    if len(a) > len(b):
        a, b = b, a
    return sum(v * b.get(w, 0) for w, v in a.items())


class SmartDJ:
    def __init__(self, library, state, related, analysis=None, lyrics_index=None):
        self.L, self.state, self.related = library, state, related
        self.analysis, self.lyr = analysis, lyrics_index
        self._graph, self._graph_v = None, -1

    def coverage(self, mode):
        """How many songs a mode can use (analysed / with lyrics)."""
        if mode in ("tempo",):
            return sum(1 for s in self.L.songs if s.bpm or (self.analysis and (self.analysis.get(s.key) or {}).get("bpm")))
        if mode == "melody":
            return sum(1 for s in self.L.songs if self.analysis and (self.analysis.get(s.key) or {}).get("chroma"))
        if mode == "lyrics":
            return len(self.lyr.load()) if self.lyr else 0
        return len(self.L.songs)

    def _an(self, s):
        return (self.analysis.get(s.key) if self.analysis else None) or {}

    def _bpm(self, s):
        return s.bpm or self._an(s).get("bpm") or 0

    def co_graph(self):
        """Songs/artists you play close together (same listening session)."""
        v = len(self.state.plays)
        if self._graph is not None and self._graph_v == v:
            return self._graph
        songs, artists, by_dev = {}, {}, {}

        def add(m, a, b):
            if a == b:
                return
            x = m.setdefault(a, {})
            x[b] = x.get(b, 0) + 1
        for e in self.state.plays:
            if e.get("full") and not (e.get("m") or {}).get("pod"):
                by_dev.setdefault(e.get("dev"), []).append(e)
        for lst in by_dev.values():
            lst.sort(key=lambda e: e["ts"])
            for i in range(1, len(lst)):
                for j in range(max(0, i - 3), i):
                    if lst[i]["ts"] - lst[j]["ts"] > 45 * 60000:
                        continue
                    add(songs, lst[i]["k"], lst[j]["k"])
                    add(songs, lst[j]["k"], lst[i]["k"])
                    ai = norm((lst[i].get("m") or {}).get("ar") or "")
                    aj = norm((lst[j].get("m") or {}).get("ar") or "")
                    if ai and aj:
                        add(artists, ai, aj)
                        add(artists, aj, ai)
        self._graph, self._graph_v = {"songs": songs, "artists": artists}, v
        return self._graph

    def profile(self, seeds):
        p = {"genres": {}, "fams": {}, "moods": {}, "artists": set(), "related": set(), "decades": {}, "bpm": [],
             "keys": {s.key for s in seeds}, "co": {}}
        g = self.co_graph()

        def bump(m, k, w=1):
            m[k] = m.get(k, 0) + w
        for s in seeds:
            for x in s.genres:
                bump(p["genres"], norm(x))
            for x in families(s.genres):
                bump(p["fams"], x)
            for x in s.moods:
                bump(p["moods"], norm(x))
            a = _first_artist(s)
            p["artists"].add(a)
            for r in self.related.cached(s.artists[0] if s.artists else s.artist) or []:
                p["related"].add(norm(r))
            for x, n in (g["artists"].get(a) or {}).items():
                if n >= 2:
                    p["related"].add(x)
            if s.year:
                bump(p["decades"], s.year // 10)
            if s.bpm:
                p["bpm"].append(s.bpm)
            for k, n in (g["songs"].get(s.key) or {}).items():
                bump(p["co"], k, n)
        for name in ("genres", "fams", "moods", "decades", "co"):
            m = p[name]
            if m:
                t = max(1, max(m.values()))
                for k in m:
                    m[k] /= t
        p["bpmAvg"] = sum(p["bpm"]) / len(p["bpm"]) if p["bpm"] else 0
        # what the audio analysis heard in the seeds
        ans = [self._an(s) for s in seeds]
        ans = [a for a in ans if a.get("chroma")]
        bpms = [self._bpm(s) for s in seeds if self._bpm(s)]
        p["tempo"] = bpms
        if ans:
            ch = [sum(a["chroma"][i] for a in ans) / len(ans) for i in range(12)]
            nn = math.sqrt(sum(x * x for x in ch)) or 1
            p["chroma"] = [x / nn for x in ch]
            p["camelot"] = [a.get("camelot") for a in ans if a.get("camelot")]
            p["loud"] = sum(a.get("loud", -20) for a in ans) / len(ans)
            p["bright"] = sum(a.get("bright", 1500) for a in ans) / len(ans)
        else:
            p["chroma"] = None
            p["camelot"], p["loud"], p["bright"] = [], None, None
        p["lyr"] = None
        if self.lyr is not None:
            vecs = self.lyr.load()
            acc = {}
            for s in seeds:
                for w, v in (vecs.get(s.key) or {}).items():
                    acc[w] = acc.get(w, 0) + v
            if acc:
                nn = math.sqrt(sum(v * v for v in acc.values())) or 1
                p["lyr"] = {w: v / nn for w, v in acc.items()}
        return p

    @staticmethod
    def _tempo_close(seeds_bpm, b):
        """1 for the same tempo (or half / double time), falling to 0 about 8% away."""
        best = 0.0
        for a in seeds_bpm:
            for m in (1, 2, 0.5):
                d = abs(a * m - b) / max(a * m, 1)
                best = max(best, max(0.0, 1 - d / 0.08))
        return best

    def mode_score(self, p, s, mode):
        """0..10 for how well s matches the seeds on tempo / melody / lyrics alone (None = can't tell)."""
        from .analysis import camelot_distance
        if mode == "tempo":
            b = self._bpm(s)
            if not b or not p["tempo"]:
                return None
            sc = 7 * self._tempo_close(p["tempo"], b)
            an = self._an(s)
            if p.get("loud") is not None and an.get("loud") is not None:
                sc += 2 * max(0, 1 - abs(p["loud"] - an["loud"]) / 9)
            if families(s.genres) & set(p["fams"]):
                sc += 1
            return sc
        if mode == "melody":
            an = self._an(s)
            if not an.get("chroma") or not p.get("chroma"):
                return None
            ch = an["chroma"]
            nn = math.sqrt(sum(x * x for x in ch)) or 1
            cos = sum(a * b / nn for a, b in zip(p["chroma"], ch))
            sc = 6 * max(0, (cos - 0.6) / 0.4)
            if p["camelot"] and an.get("camelot"):
                d = min(camelot_distance(c, an["camelot"]) for c in p["camelot"])
                sc += {0: 3, 1: 2.2, 2: 0.8}.get(d, 0)
            if p.get("bright") and an.get("bright"):
                sc += 1 * max(0, 1 - abs(p["bright"] - an["bright"]) / 1500)
            return sc
        if mode == "lyrics":
            if not p.get("lyr") or self.lyr is None:
                return None
            v = self.lyr.load().get(s.key)
            if not v:
                return None
            return 10 * min(1.0, _cos(p["lyr"], v) * 4)
        return None

    def similarity(self, p, s, deep=False, mode="all"):
        if mode in ("tempo", "melody", "lyrics"):
            sc = self.mode_score(p, s, mode)
            if sc is None:
                return 0.0
            st = self.L.stat(s)
            if st["skips"] > 3 and st["skips"] > st["plays"]:
                sc *= 0.5
            return sc * (1.15 if st["fav"] else 1.0)
        sc = 0.0
        for g in s.genres:
            sc += 3 * p["genres"].get(norm(g), 0)
        for f in families(s.genres):
            sc += 1.5 * p["fams"].get(f, 0)
        for m in s.moods:
            sc += 2.5 * p["moods"].get(norm(m), 0)
        a = _first_artist(s)
        if a in p["artists"]:
            sc += 1.5
        elif a in p["related"]:
            sc += 2.5
        if s.year and p["decades"]:
            d = s.year // 10
            sc += max(w * max(0, 1 - abs(k - d) / 3) for k, w in p["decades"].items())
        b = self._bpm(s)
        if p["tempo"] and b:
            sc += self._tempo_close(p["tempo"], b)
        if p.get("chroma"):
            m = self.mode_score(p, s, "melody")
            if m:
                sc += m * 0.12
        sc += 2 * p["co"].get(s.key, 0)
        st = self.L.stat(s)
        if deep:
            sc *= 1 / (1 + math.log1p(st["plays"])) if st["plays"] else 1.6
        else:
            if st["fav"]:
                sc += 0.6
            if st["rating"]:
                sc += (st["rating"] - 3) * 0.2
        if st["skips"] > 3 and st["skips"] > st["plays"]:
            sc *= 0.5
        return sc

    def pick_similar(self, seeds, n=40, exclude=(), deep=False, pool=None, recent_artists=(), mode="all"):
        p = self.profile(seeds)
        exclude = set(exclude)
        scored = []
        floor = {"tempo": 3.0, "melody": 3.0, "lyrics": 1.2}.get(mode, 0.4)
        for s in (pool if pool is not None else self.L.songs):
            if s.key in exclude or s.key in p["keys"] or s.podcast or s.book:
                continue
            sc = self.similarity(p, s, deep, mode)
            if sc > floor:
                scored.append([s, sc])
        scored.sort(key=lambda x: -x[1])
        top = scored[:max(60, n * 5)]
        out = []
        recent = list(recent_artists)[-3:]
        while len(out) < n and top:
            last = (recent + [_first_artist(s) for s in out[-3:]])[-3:]
            cands = [c for c in top if _first_artist(c[0]) not in last] or top
            total = sum(w * w for _, w in cands)
            r = rand01() * total
            chosen = cands[-1]
            for c in cands:
                r -= c[1] * c[1]
                if r <= 0:
                    chosen = c
                    break
            out.append(chosen[0])
            top.remove(chosen)
        return out

    def station(self, player, name, seeds, start_with_seed=False, deep=False, fetch_related=None, mode="all"):
        """Start an endless station on the player. Returns False when there's nothing to play."""
        seeds = [s for s in seeds if s]
        if not seeds:
            return False
        played = set()
        first = [seeds[0]] if start_with_seed else []
        batch = first + self.pick_similar(seeds, 30, exclude={s.key for s in first}, deep=deep, mode=mode)
        if not batch:
            return False
        played.update(s.key for s in batch)
        player.play_list(batch, 0, shuffle=False, label="SmartDJ: " + name)

        def refill(pl):
            if not pl.source_label.startswith("SmartDJ"):
                pl.on_low_queue = None
                return
            recent = pl.order[max(0, pl.pos - 4):pl.pos + 1]
            # tempo / melody stations drift gently: the last songs count as seeds too
            more = self.pick_similar(seeds[:3] + recent, 20, exclude=played, deep=deep, mode=mode,
                                     recent_artists=[_first_artist(s) for s in recent])
            played.update(s.key for s in more)
            if more:
                pl.add_to_queue(more)
        player.on_low_queue = refill
        if fetch_related:
            fetch_related(list(dict.fromkeys((s.artists[0] if s.artists else s.artist) for s in seeds[:5])))
        return True

    # ---- station seeds ----
    def top_by(self, field, n):
        count = {}
        for s in self.L.songs:
            for v in (s.moods if field == "moods" else s.genres):
                count[v] = count.get(v, 0) + 1 + self.L.stat(s)["plays"] * 0.2
        return [k for k, _ in sorted(count.items(), key=lambda x: -x[1])[:n]]

    def recent_top(self, days, n):
        since = now_ms() - days * 864e5
        c = {}
        for e in self.state.plays:
            if e.get("full") and e.get("ts", 0) >= since:
                c[e["k"]] = c.get(e["k"], 0) + 1
        out = []
        for k, _ in sorted(c.items(), key=lambda x: -x[1]):
            s = self.L.by_key.get(k)
            if s and not s.podcast:
                out.append(s)
            if len(out) >= n:
                break
        return out

    def random_song(self):
        return self.L.songs[rand_int(len(self.L.songs))] if self.L.songs else None
