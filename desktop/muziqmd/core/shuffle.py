"""True shuffle and the advanced shuffle profiles ("personal mix").

True shuffle: an unbiased Fisher–Yates permutation driven by the system's
cryptographic random numbers — every song plays once before anything repeats.

Profiles decide how often artists, albums, genres, moods and decades come back,
whether they're spread apart or kept together, which songs are favoured and
which are left out. Same rules and settings format as the Android app.
"""
import copy
import math
import secrets

from .util import norm, now_ms, sort_key

_rng = secrets.SystemRandom()


def rand_int(n):
    return secrets.randbelow(n)


def rand01():
    return _rng.random()


def true_shuffle(items):
    a = list(items)
    for i in range(len(a) - 1, 0, -1):
        j = secrets.randbelow(i + 1)
        a[i], a[j] = a[j], a[i]
    return a


ATTRS = [("artist", "Artist"), ("album", "Album"), ("genre", "Genre"), ("mood", "Mood"), ("decade", "Decade")]
WEIGHTS = [
    ("fav", "Favourites", "Avoid", "Prefer"),
    ("rating", "Rating", "Low rated", "High rated"),
    ("plays", "Play count", "Rarely played", "Most played"),
    ("lastPlayed", "Last played", "Heard recently", "Not heard for a while"),
    ("added", "Date added", "Older additions", "New additions"),
    ("skips", "Songs you skip", "Don’t mind", "Avoid"),
]
DEFAULT_CFG = {
    "spread": {"artist": 0, "album": 0, "genre": 0, "mood": 0, "decade": 0},
    "artistGap": 0, "albumGap": 0,
    "weights": {"fav": 0, "rating": 0, "plays": 0, "lastPlayed": 0, "added": 0, "skips": 0},
    "exclude": {"playedWithinHours": 0, "minRating": 0, "maxSkips": 0},
    "tempoFlow": 0, "albumMode": False, "start": "any", "limit": 0,
}


def normalize_cfg(over):
    over = over or {}
    c = copy.deepcopy(DEFAULT_CFG)
    for k, v in over.items():
        if k in ("spread", "weights", "exclude") and isinstance(v, dict):
            c[k].update(v)
        else:
            c[k] = v
    return c


BUILTIN_PROFILES = [
    {"id": "true", "name": "True shuffle", "builtin": True, "note": "Pure, unweighted. Every song once, in a random order.", "cfg": None},
    {"id": "balanced", "name": "Balanced mix", "builtin": True,
     "note": "Artists and albums spread out; never the same artist within 3 songs.",
     "cfg": normalize_cfg({"spread": {"artist": 70, "album": 50, "genre": 10}, "artistGap": 3})},
    {"id": "discover", "name": "Rediscover", "builtin": True,
     "note": "Favours songs you rarely play or haven’t heard in a while, skips the ones you skip.",
     "cfg": normalize_cfg({"spread": {"artist": 50}, "artistGap": 2, "weights": {"plays": -60, "lastPlayed": 60, "skips": 50}})},
    {"id": "favs", "name": "Favourites first", "builtin": True, "note": "Leans on favourites and highly rated songs.",
     "cfg": normalize_cfg({"spread": {"artist": 50}, "artistGap": 2, "weights": {"fav": 70, "rating": 60, "skips": 40}})},
    {"id": "flow", "name": "Flow", "builtin": True, "note": "Keeps genres and moods together and tempo changes gentle.",
     "cfg": normalize_cfg({"spread": {"artist": 40, "genre": -60, "mood": -70}, "artistGap": 1, "tempoFlow": 60})},
    {"id": "albums", "name": "Album shuffle", "builtin": True, "note": "Shuffles whole albums; songs inside an album stay in order.",
     "cfg": normalize_cfg({"albumMode": True})},
]


def _attr_vals(s, a):
    if a == "artist":
        return [norm(s.artists[0] if s.artists else s.artist)]
    if a == "album":
        return [s.albumKey]
    if a == "genre":
        return [norm(g) for g in s.genres]
    if a == "mood":
        return [norm(m) for m in s.moods]
    if a == "decade":
        return [str(s.year // 10)] if s.year else []
    return []


def _shares(a, b):
    return any(x in b for x in a)


def _pick(items):
    total = sum(w for _, w in items)
    r = rand01() * total
    for it, w in items:
        r -= w
        if r <= 0:
            return it
    return items[-1][0]


def profile_shuffle(songs, cfg_in, L, first=None, avoid_first=None, now=None, context=(), stop_after=None):
    cfg = normalize_cfg(cfg_in)
    now = now or now_ms()
    stat = L.stat
    ex = cfg["exclude"]

    # 1. leave out songs the rules exclude (never the one you picked to start with)
    def keep(s):
        if s is first:
            return True
        st = stat(s)
        if ex.get("playedWithinHours") and st["last"] and now - st["last"] < ex["playedWithinHours"] * 3600e3:
            return False
        if ex.get("minRating") and st["rating"] and st["rating"] < ex["minRating"]:
            return False
        if ex.get("maxSkips") and st["skips"] > ex["maxSkips"]:
            return False
        return True
    pool = [s for s in songs if keep(s)] or list(songs)

    # 2. preference weight per song
    W = cfg["weights"]
    max_plays = max([1] + [stat(s)["plays"] for s in pool])
    added = [s.a or 0 for s in pool]
    min_a = min(added) if added else 0
    span_a = max(1, (max(added) if added else 0) - min_a)
    weight = {}
    for s in pool:
        st = stat(s)
        w = 1.0
        if W.get("fav"):
            w *= 2 ** (W["fav"] / 33) if st["fav"] else 1
        if W.get("rating"):
            w *= 2 ** (((st["rating"] or 2.5) - 2.5) / 2.5 * W["rating"] / 40)
        if W.get("plays"):
            w *= 2 ** ((math.log1p(st["plays"]) / math.log1p(max_plays) - 0.5) * W["plays"] / 25)
        if W.get("added"):
            w *= 2 ** ((((s.a or min_a) - min_a) / span_a - 0.5) * W["added"] / 25)
        if W.get("lastPlayed"):
            stale = min(1, (now - st["last"]) / (180 * 864e5)) if st["last"] else 1
            w *= 2 ** ((stale - 0.5) * W["lastPlayed"] / 25)
        if W.get("skips", 0) > 0 and st["skips"]:
            w *= 2 ** (-min(1, st["skips"] / max(1, st["plays"] + st["skips"])) * W["skips"] / 20)
        weight[id(s)] = max(1e-6, w)

    # 3a. album shuffle: weighted order of albums, tracks kept in order
    if cfg.get("albumMode"):
        albums = {}
        for s in pool:
            albums.setdefault(s.albumKey, []).append(s)
        left = []
        for lst in albums.values():
            lst.sort(key=lambda s: (s.disc or 0, s.track or 0, sort_key(s.file)))
            left.append((lst, sum(weight[id(s)] for s in lst) / len(lst)))
        out = []
        if first is not None:
            for i, (lst, _) in enumerate(left):
                if first in lst:
                    j = lst.index(first)
                    out += lst[j:] + lst[:j]
                    left.pop(i)
                    break
        while left:
            lst = _pick(left)
            out += lst
            left = [x for x in left if x[0] is not lst]
        out = out[:cfg["limit"]] if cfg.get("limit") else out
        return (out, []) if stop_after is not None else out

    # 3b. song by song: weighted pick among a sample of candidates, shaped by spacing rules.
    ctx_songs = [c for c in context if c is not None]
    vals = {id(s): {a: _attr_vals(s, a) for a, _ in ATTRS} for s in list(pool) + ctx_songs}
    first_val = {a: {k: (v[a][0] if v[a] else None) for k, v in vals.items()} for a, _ in ATTRS}
    buckets = {a: {} for a, _ in ATTRS}
    for s in pool:
        for a, _ in ATTRS:
            for v in vals[id(s)][a]:
                buckets[a].setdefault(v, {})[id(s)] = s
    # bucket sizes per attribute (for the "most songs left first" rule), kept up to date as songs are taken
    hist = {}
    for a in ("artist", "album"):
        h = {}
        for b in buckets[a].values():
            h[len(b)] = h.get(len(b), 0) + 1
        hist[a] = h
    remaining = {id(s): s for s in pool}
    out = list(ctx_songs)
    n_ctx = len(ctx_songs)

    def take(s):
        remaining.pop(id(s), None)
        for a, _ in ATTRS:
            for v in vals[id(s)][a]:
                b = buckets[a][v]
                if a in hist:
                    h = hist[a]
                    h[len(b)] -= 1
                    if len(b) > 1:
                        h[len(b) - 1] = h.get(len(b) - 1, 0) + 1
                b.pop(id(s), None)
        out.append(s)

    if first is not None and id(first) in remaining:
        take(first)
    elif cfg.get("start", "any") != "any" and not ctx_songs:
        cands = [s for s in remaining.values() if (stat(s)["fav"] if cfg["start"] == "fav" else not stat(s)["plays"])]
        if cands:
            take(cands[rand_int(len(cands))])
    spread = cfg["spread"]
    group_attrs = [a for a, _ in ATTRS if spread.get(a, 0) < 0]
    spread_attrs = [(a, spread[a], 1 + round(spread[a] / 12)) for a, _ in ATTRS if spread.get(a, 0) > 0]
    hard_gap = {"artist": int(cfg.get("artistGap") or 0), "album": int(cfg.get("albumGap") or 0)}
    left_attrs = [a for a in ("artist", "album") if hard_gap[a] or spread.get(a, 0) >= 50]
    tempo = cfg.get("tempoFlow") or 0
    sample_n = 160 if len(pool) <= 2000 else 60
    cache, cache_size = [], -1
    limit = cfg.get("limit") or 0
    while remaining:
        if cache_size != len(remaining):
            cache = list(remaining.values())
            cache_size = len(remaining)
        if len(cache) <= sample_n:
            cand = {id(s): s for s in cache}
        else:
            cand = {}
            for _ in range(sample_n):
                s = cache[rand_int(len(cache))]
                cand[id(s)] = s
        prev = out[-1] if out else None
        # values used by the last few songs: {attr: {value: distance back}}
        recent = {}
        for a, sp, win in spread_attrs:
            d = {}
            for k in range(1, min(win, len(out)) + 1):
                for v in vals[id(out[-k])][a]:
                    d.setdefault(v, k)
            recent[a] = (sp, d)
        gap_vals = {a: {v for r in out[-hard_gap[a]:] for v in vals[id(r)][a]} if hard_gap[a] else set()
                    for a in ("artist", "album")}
        # Feasibility for "at least N songs apart": with little slack left (the k-distance arrangement
        # bound), the artists/albums with the most songs remaining go first.
        forced = None
        for a in ("artist", "album"):
            g = hard_gap[a]
            if not g or forced is not None:
                continue
            h = hist[a]
            mx = max((k for k, n in h.items() if n > 0), default=0)
            n_mx = h.get(mx, 0)
            if mx < 2 or (mx - 1) * (g + 1) + n_mx < len(remaining) - g:
                continue
            sets = [b for v, b in buckets[a].items() if len(b) == mx and v not in gap_vals[a]]
            if sets:
                forced = {}
                for b in sets:
                    forced.update(b)
        if forced:
            cand = dict(forced)
        if prev is not None and not forced:
            for a in group_attrs:
                for v in vals[id(prev)][a]:
                    b = buckets[a].get(v)
                    if b:
                        for n, (i, s) in enumerate(b.items()):
                            if n >= 40:
                                break
                            cand[i] = s
        prev_vals = vals[id(prev)] if prev is not None else None
        scored = []
        for strict in (True, False):
            for s in cand.values():
                sv = vals[id(s)]
                if strict and ((hard_gap["artist"] and gap_vals["artist"].intersection(sv["artist"])) or
                               (hard_gap["album"] and gap_vals["album"].intersection(sv["album"]))):
                    continue
                w = weight[id(s)]
                for a in left_attrs:
                    v = first_val[a][id(s)]
                    b = buckets[a].get(v) if v is not None else None
                    w *= max(1, len(b) if b else 1) ** (1.6 if hard_gap[a] else 0.8)
                if prev is not None:
                    for a, (sp, d) in recent.items():
                        mine = sv[a]
                        if mine:
                            k = min((d[v] for v in mine if v in d), default=0)
                            if k:
                                w *= (1 - sp / 101) ** (2 / k)
                    for a in group_attrs:
                        if sv[a] and _shares(prev_vals[a], sv[a]):
                            w *= 1 + (-spread[a] / 100) * 25
                    if tempo and prev.bpm and s.bpm:
                        w *= math.exp(-(((prev.bpm - s.bpm) / 18) ** 2) * tempo / 40)
                scored.append((s, w))
            if scored:
                break  # hard gaps are relaxed only when nothing satisfies them
        chosen = _pick(scored)
        if len(out) == n_ctx and avoid_first is not None and chosen is avoid_first and len(remaining) > 1:
            continue
        take(chosen)
        if limit and len(out) - n_ctx >= limit:
            break
        if stop_after and len(out) - n_ctx >= stop_after:
            break
    result = out[n_ctx:]
    if stop_after is not None:
        return result, list(remaining.values())
    return result


def all_profiles(state):
    return BUILTIN_PROFILES + [dict(p, cfg=normalize_cfg(p.get("cfg"))) for p in state.list_shuffle_profiles()]


def find_profile(state, pid):
    for p in all_profiles(state):
        if p["id"] == pid:
            return p
    return BUILTIN_PROFILES[0]


def shuffle_with(profile, songs, L, first=None, avoid_first=None):
    """Order a list with the given profile (true shuffle when it has no settings)."""
    if not profile or not profile.get("cfg"):
        rest = true_shuffle([s for s in songs if s is not first])
        if avoid_first is not None and len(rest) > 1 and rest[0] is avoid_first:
            j = 1 + rand_int(len(rest) - 1)
            rest[0], rest[j] = rest[j], rest[0]
        return ([first] if first is not None else []) + rest
    return profile_shuffle(songs, profile["cfg"], L, first=first, avoid_first=avoid_first)
