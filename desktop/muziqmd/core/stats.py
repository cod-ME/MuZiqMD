"""Listening statistics from play events (all synced devices)."""
import re
from datetime import date, datetime, timedelta

from .util import norm, now_ms

RANGES = [("7d", "Last 7 days"), ("30d", "Last 30 days"), ("90d", "Last 3 months"), ("365d", "Last 12 months"),
          ("year", "This year"), ("all", "All time"), ("custom", "Custom…")]
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

# Monthly prices for a single-person plan, checked December 2026. Editable in Settings.
SERVICES = {
    "GBP": {"spotify": ("Spotify Premium", 12.99), "apple": ("Apple Music", 11.99), "youtube": ("YouTube Music Premium", 10.99),
            "amazon": ("Amazon Music Unlimited", 12.99), "tidal": ("Tidal", 10.99)},
    "USD": {"spotify": ("Spotify Premium", 12.99), "apple": ("Apple Music", 11.99), "youtube": ("YouTube Music Premium", 11.99),
            "amazon": ("Amazon Music Unlimited", 12.99), "tidal": ("Tidal", 12.99)},
}
CURRENCY_SIGN = {"GBP": "£", "USD": "$"}


# What you listen to, kept apart: each has its own totals and its own "top" lists.
KINDS = [("music", "Music"), ("podcasts", "Podcasts"), ("books", "Audiobooks")]
TOPS = {
    "music": [("songs", "Songs"), ("artists", "Artists"), ("albums", "Albums"), ("genres", "Genres"),
              ("moods", "Moods"), ("decades", "Decades")],
    "podcasts": [("shows", "Shows"), ("hosts", "Hosts"), ("episodes", "Episodes")],
    "books": [("books", "Books"), ("authors", "Authors"), ("genres", "Genres"), ("chapters", "Chapters")],
}
GENERIC_GENRES = re.compile(r"^(podcasts?|audio ?books?|spoken( word)?|speech)$", re.I)


def kind_of(e, library):
    """"music", "podcasts" or "books" for a play event (the song if it's still in the library, else
    what was noted when it was played)."""
    s = library.by_key.get(e.get("k")) if library is not None else None
    if s is not None:
        return "podcasts" if s.podcast else "books" if getattr(s, "book", False) else "music"
    m = e.get("m") or {}
    return "podcasts" if m.get("pod") else "books" if m.get("book") else "music"


def range_start(rng, now=None):
    now = now or now_ms()
    if rng == "all" or rng == "custom":
        return 0
    if rng == "year":
        return datetime(datetime.now().year, 1, 1).timestamp() * 1000
    return now - int(rng.rstrip("d")) * 864e5


def _day_ms(iso, end=False):
    d = datetime.strptime(iso, "%Y-%m-%d")
    if end:
        d += timedelta(days=1)
    return d.timestamp() * 1000


def range_bounds(rng, frm=None, to=None, now=None):
    """(start, end) of a time frame in ms; a custom one runs from the start of `frm` to the end
    of `to` (dates as YYYY-MM-DD, in local time)."""
    if rng == "custom" and frm and to:
        try:
            a, b = _day_ms(frm), _day_ms(to, end=True)
            return (min(a, b), max(a, b)) if a != b else (a, a + 864e5)
        except ValueError:
            pass
    return range_start(rng, now), float("inf")


def custom_label(frm, to):
    """'3 Mar – 14 Apr 2026' for a custom time frame."""
    try:
        a, b = sorted([datetime.strptime(frm, "%Y-%m-%d"), datetime.strptime(to, "%Y-%m-%d")])
    except (TypeError, ValueError):
        return "Custom…"
    left = "%d %s" % (a.day, a.strftime("%b")) + ("" if a.year == b.year else " %d" % a.year)
    return "%s – %d %s %d" % (left, b.day, b.strftime("%b"), b.year) if a != b else "%d %s %d" % (a.day, a.strftime("%b"), a.year)


def _dt(ms):
    return datetime.fromtimestamp(ms / 1000)


def _split(v):
    return [x for x in re.split(r"\s*[;/,]\s*", v) if x] if v else []


def compute(state, library, rng="all", device="all", metric="plays", kind="music", frm=None, to=None):
    start, end = range_bounds(rng, frm, to)
    mine = [e for e in state.plays if (device == "all" or e.get("dev") == device) and kind_of(e, library) == kind]
    evs = [e for e in mine if start <= e.get("ts", 0) < end]
    full = [e for e in evs if e.get("full")]

    def weight(e):
        return (e.get("d") or 0) / 60 if metric == "time" else (1 if e.get("full") else 0)

    def meta_for(e):
        s = library.by_key.get(e.get("k"))
        m = e.get("m") or {}
        if s:
            return dict(title=s.title, artist=s.artist, album=s.album, albumArtist=s.albumArtist, genres=s.genres,
                        moods=s.moods, year=s.year, song=s, host=getattr(s, "host", "") or m.get("ho") or s.artist)
        return dict(title=m.get("ti") or "?", artist=m.get("ar") or "Unknown artist", album=m.get("al") or "Unknown album",
                    albumArtist=m.get("aa") or m.get("ar") or "", genres=_split(m.get("ge")), moods=_split(m.get("mo")),
                    year=m.get("yr") or 0, song=None, host=m.get("ho") or m.get("ar") or "")

    names = [k for k, _ in TOPS[kind]]
    tables = {n: {} for n in set(names) | {"songs", "artists", "albums", "devices"}}
    # the totals count episodes / shows / hosts for podcasts, chapters / books / authors for audiobooks
    if kind == "podcasts":
        tables["songs"], tables["albums"], tables["artists"] = tables["episodes"], tables["shows"], tables["hosts"]
    elif kind == "books":
        tables["songs"], tables["albums"], tables["artists"] = tables["chapters"], tables["books"], tables["authors"]

    def bump(table, key, label, sub, e, **extra):
        o = table.get(key)
        if o is None:
            o = table[key] = dict(id=key, label=label, sub=sub, plays=0, secs=0, **extra)
        if e.get("full"):
            o["plays"] += 1
        o["secs"] += e.get("d") or 0

    hours, weekdays = [0.0] * 24, [0.0] * 7
    heat = [[0.0] * 24 for _ in range(7)]
    months, play_days = {}, set()
    secs = skips = 0
    for e in evs:
        m = meta_for(e)
        d = _dt(e["ts"])
        wd, h = d.weekday(), d.hour
        w = weight(e)
        hours[h] += w
        weekdays[wd] += w
        heat[wd][h] += w
        secs += e.get("d") or 0
        if not e.get("full"):
            skips += 1
        else:
            play_days.add(d.date())
        mk = d.year * 100 + d.month
        mo = months.setdefault(mk, {"key": mk, "plays": 0, "secs": 0})
        if e.get("full"):
            mo["plays"] += 1
        mo["secs"] += e.get("d") or 0
        if kind == "music":
            bump(tables["songs"], e.get("k"), m["title"], m["artist"], e, song=m["song"], album=m["album"])
            for a in re.split(r"\s*;\s*", m["artist"]):
                bump(tables["artists"], norm(a), a, "", e)
            bump(tables["albums"], norm(m["albumArtist"]) + "|" + norm(m["album"]), m["album"], m["albumArtist"], e,
                 song=m["song"])
            for g in (m["genres"] or ["No genre"]):
                bump(tables["genres"], norm(g), g, "", e)
            for g in m["moods"]:
                bump(tables["moods"], norm(g), g, "", e)
            if m["year"]:
                dec = m["year"] // 10 * 10
                bump(tables["decades"], str(dec), "%ds" % dec, "", e)
        elif kind == "podcasts":
            # a show is its feed (the "album"); its host the feed's author, or the file's artist
            bump(tables["episodes"], e.get("k"), m["title"], m["album"], e, song=m["song"])
            bump(tables["shows"], norm(m["album"]), m["album"], "", e, song=m["song"])
            host = m["host"] or m["artist"]
            if norm(host) != norm(m["album"]):     # a feed without an author names only the show
                for a in re.split(r"\s*[;&]\s*|\s+and\s+", host):
                    if a:
                        bump(tables["hosts"], norm(a), a, "", e)
        else:
            # a book is its album; its author the artist (or the album artist)
            author = m["albumArtist"] or m["artist"]
            bump(tables["chapters"], e.get("k"), m["title"], m["album"], e, song=m["song"])
            bump(tables["books"], norm(author) + "|" + norm(m["album"]), m["album"], author, e, song=m["song"])
            for a in re.split(r"\s*;\s*", author):
                if a:
                    bump(tables["authors"], norm(a), a, "", e)
            for g in m["genres"]:
                if not GENERIC_GENRES.match(g):
                    bump(tables["genres"], norm(g), g, "", e)

        dev = e.get("dev", "")
        bump(tables["devices"], dev, state.devices.get(dev) or dev[:6], "", e)

    def top(table, n=50):
        if metric == "time":
            key = lambda o: -o["secs"]  # noqa: E731
        else:
            key = lambda o: (-o["plays"], -o["secs"])  # noqa: E731
        return sorted(table.values(), key=key)[:n]

    def peak(arr):
        return max(range(len(arr)), key=lambda i: arr[i]) if sum(arr) else -1

    # Streaks: days in a row with at least one full play (all time).
    all_days = {_dt(e["ts"]).date() for e in mine if e.get("full")}
    longest = run = 0
    prev = None
    for d in sorted(all_days):
        run = run + 1 if prev is not None and (d - prev).days == 1 else 1
        longest = max(longest, run)
        prev = d
    current = 0
    t = date.today()
    if t not in all_days:
        t -= timedelta(days=1)  # a streak is alive until today ends
    while t in all_days:
        current += 1
        t -= timedelta(days=1)

    span = 0
    if full:
        first = min(e["ts"] for e in full) if rng == "all" else start
        span = max(1, int(-(-(min(now_ms(), end) - first) // 864e5)))
    from .insights import insights
    return {
        "insights": insights(state, library, evs, mine, start, end, kind),
        "minutes": secs / 60,
        "metric": metric,
        "totals": dict(plays=len(full), secs=secs, skips=skips, songs=len(tables["songs"]), artists=len(tables["artists"]),
                       albums=len(tables["albums"]), activeDays=len(play_days), perDay=len(full) / span if span else 0,
                       first=min((e["ts"] for e in evs), default=0)),
        "kind": kind, "tops": TOPS[kind],
        "top": {k: top(tables[k]) for k in names},
        "hours": hours, "weekdays": weekdays, "heat": heat, "peakHour": peak(hours), "peakDay": peak(weekdays),
        "months": [months[k] for k in sorted(months)],
        "devices": top(tables["devices"]), "streak": {"longest": longest, "current": current},
    }


def money_saved(state, price=12.99, device="all", library=None):
    """Money saved by listening to your own files instead of streaming: each calendar month with a listen."""
    evs = [e for e in state.plays if e.get("full") and (device == "all" or e.get("dev") == device)
           and kind_of(e, library) == "music"]
    if not evs:
        return {"months": 0, "saved": 0.0, "perPlay": 0.0, "since": 0, "sinceMonths": 0, "sinceSaved": 0.0}
    months = {(_dt(e["ts"]).year, _dt(e["ts"]).month) for e in evs}
    first = min(e["ts"] for e in evs)
    f, n = _dt(first), datetime.now()
    since_months = (n.year * 12 + n.month) - (f.year * 12 + f.month) + 1
    return {"months": len(months), "saved": len(months) * price, "perPlay": len(months) * price / len(evs), "since": first,
            "sinceMonths": since_months, "sinceSaved": since_months * price}


def month_short(key):
    return datetime(key // 100, key % 100, 1).strftime("%b %y")
