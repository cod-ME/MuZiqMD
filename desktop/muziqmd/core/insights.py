"""Fun facts for the Listening page, for whatever time frame is picked:

- how your listening compares with an average listener, using published studies (each figure keeps
  its source, so the page can say where it comes from), and
- what your listening says about you: a few "listening style" badges worked out from your own
  history, each with the numbers behind it.

The Android app has the same rules in ui/js/insights.js; keep the two in step."""
from datetime import date, datetime, timedelta

from .util import norm, now_ms

DAY = 864e5

# ---- published averages (with where they come from) ----
SOURCES = {
    "ifpi": ("IFPI, Engaging with Music 2023 (43,000 people in 26 countries)",
             "https://www.ifpi.org/ifpis-global-study-finds-were-listening-to-more-music-in-more-ways-than-ever"),
    "ifpi_genres": ("IFPI, Engaging with Music 2022", "https://www.ifpi.org/ifpi-releases-engaging-with-music-2022-report/"),
    "lamere": ("Paul Lamere, “The Skip”, from billions of Spotify plays (2014)",
               "http://musicmachinery.com/2014/05/02/the-skip/"),
    "edison_hours": ("Edison Research, Share of Ear (US listeners 13+, 2022)",
                     "https://ssrs.com/insights/weekly-insights-11-16-22-weekends-are-for-music-listening/"),
    "midia": ("MIDiA Research, Spotify Wrapped of 10 of its analysts (2023) — keen listeners, not a survey",
              "https://www.midiaresearch.com/blog/overanalysing-our-spotify-wrapped-what-midias-stats-say-about-the-industry"),
    "edison_pod": ("Edison Research, Share of Ear (US podcast listeners, 2025)",
                   "https://podnews.net/article/time-spent-podcasting-weekly-us"),
    "apa": ("Audio Publishers Association, 2026 Consumer Survey (US audiobook listeners)",
            "https://www.shelf-awareness.com/theshelf/2026-06-08/apa:_audiobook_sales_rise_9_to_$2.43_billion_in_2025.html"),
}
MUSIC_MIN_A_DAY = 20.7 * 60 / 7          # 20.7 hours a week (IFPI 2023)
MUSIC_SONGS_A_DAY = 20.7 * 60 / 3 / 7     # IFPI counts its hours as three-minute songs
# Lamere: 28.97 % of plays stop in the first 10 s, 48.6 % before the end. MuZiqMD doesn't log
# listens under 10 s, so the fair comparison is the share of the rest that stops early.
SKIP_AFTER_10S = (48.6 - 28.97) / (100 - 28.97)
GENRES = 8
DIFFERENT_SONGS_A_YEAR = 3272
PODCAST_HOURS_A_WEEK = 7.7
BOOKS_A_YEAR = 3.8

NIGHT = {22, 23, 0, 1, 2, 3}
MORNING = {5, 6, 7, 8}
COMMUTE = {7, 8, 16, 17, 18}
BEDTIME = {21, 22, 23, 0, 1}


def _hour_label(h):
    return "midnight" if h == 0 else "noon" if h == 12 else "%d %s" % (h % 12, "am" if h < 12 else "pm")


def _when(mine, theirs):
    """Earlier or later in the day than `theirs` (a day counted from 5 am, so 1 am is late, not early)."""
    a, b = (mine - 5) % 24, (theirs - 5) % 24
    return "same as most people" if a == b else ("earlier than most" if a < b else "later than most")


def _span(h):
    return "%s–%s" % (_hour_label(h), _hour_label((h + 1) % 24))


def _mins(m):
    m = int(round(m))
    if m >= 90:
        return "%.1f hours" % (m / 60) if m < 600 else "%d hours" % round(m / 60)
    return "%d minute%s" % (m, "" if m == 1 else "s")


def _pct(x):
    return "%d%%" % round(x * 100)


def _verdict(mine, avg, more="more", less="less"):
    """A friendly "how far from the average" phrase."""
    if avg <= 0:
        return ""
    r = mine / avg
    if r >= 1.9:
        return "%s× the average" % (("%.1f" % r).rstrip("0").rstrip(".") if r < 10 else "%d" % round(r))
    if r >= 1.1:
        return "%d%% %s than average" % (round((r - 1) * 100), more)
    if r > 0.9:
        return "about average"
    if r > 0.0:
        return "%d%% %s than average" % (round((1 - r) * 100), less)
    return "none yet"


def _days(start, end):
    """Calendar days from start to end (ms), and how many of them are Saturdays or Sundays."""
    d0 = datetime.fromtimestamp(start / 1000).date()
    d1 = datetime.fromtimestamp((end - 1) / 1000).date()
    n = (d1 - d0).days + 1
    we = sum(1 for i in range(n) if (d0 + timedelta(days=i)).weekday() >= 5)
    return max(1, n), we


def _sessions(evs):
    """Listening sessions: plays with less than half an hour between them."""
    out, cur, end = [], 0.0, None
    for e in evs:
        if end is not None and e["ts"] - end > 30 * 60000:
            out.append(cur)
            cur = 0.0
        cur += (e.get("d") or 0)
        end = e["ts"] + (e.get("d") or 0) * 1000
    if end is not None:
        out.append(cur)
    return out


def insights(state, library, events, all_kind, start, end, kind="music"):
    """events: the plays of this kind in the time frame (any order); all_kind: every play of this
    kind (for "new to you"); start/end: the frame in ms (end may be in the future)."""
    evs = sorted(events, key=lambda e: e.get("ts", 0))
    if not evs:
        return {"compare": [], "style": [], "headline": None}
    now = now_ms()
    first = evs[0]["ts"]
    s0 = start if start > 0 else first
    e0 = min(end, now) if end else now
    span_days, weekend_days = _days(s0, max(e0, s0 + 1))
    weekday_days = max(0, span_days - weekend_days)
    secs = sum(e.get("d") or 0 for e in evs)
    full = [e for e in evs if e.get("full")]
    skips = len(evs) - len(full)
    starts = len(evs)

    hours = [0.0] * 24
    we_secs = wd_secs = 0.0
    wd_hours, we_hours = [0.0] * 24, [0.0] * 24
    for e in evs:
        d = datetime.fromtimestamp(e["ts"] / 1000)
        v = e.get("d") or 0
        hours[d.hour] += v
        if d.weekday() >= 5:
            we_secs += v
            we_hours[d.hour] += v
        else:
            wd_secs += v
            wd_hours[d.hour] += v

    def share(hset):
        return sum(hours[h] for h in hset) / secs if secs else 0.0

    def song_of(e):
        return library.by_key.get(e.get("k")) if library is not None else None

    meta = []
    for e in evs:
        s = song_of(e)
        m = e.get("m") or {}
        meta.append({
            "artist": (s.artist if s else m.get("ar")) or "",
            "album": (s.album if s else m.get("al")) or "",
            "albumKey": s.albumKey if s else norm(m.get("aa") or m.get("ar") or "") + "|" + norm(m.get("al") or ""),
            "track": getattr(s, "track", 0) if s else 0,
            "genres": (s.genres if s else [g for g in (m.get("ge") or "").replace("/", ";").split(";") if g.strip()]) or [],
            "year": (s.year if s else m.get("yr")) or 0,
        })

    per_day_min = secs / 60 / span_days
    compare, style = [], []

    def cmp(key, title, mine, avg, src, note="", verdict=None):
        compare.append({"key": key, "title": title, "mine": mine, "avg": avg, "verdict": verdict or "",
                        "note": note, "source": SOURCES[src][0], "url": SOURCES[src][1]})

    def badge(key, title, line, why, score):
        style.append({"key": key, "title": title, "line": line, "why": why, "score": score})

    full_keys = [e.get("k") for e in full]
    uniq = len(set(full_keys))
    first_seen = {}
    for e in all_kind:
        if e.get("full"):
            k = e.get("k")
            if k not in first_seen or e["ts"] < first_seen[k]:
                first_seen[k] = e["ts"]
    new_songs = sum(1 for k in set(full_keys) if first_seen.get(k, 0) >= s0)
    skip_rate = skips / starts if starts else 0.0
    sessions = _sessions(evs)
    avg_session = sum(sessions) / len(sessions) / 60 if sessions else 0.0
    active = {datetime.fromtimestamp(e["ts"] / 1000).date() for e in full if e["ts"] <= now}
    wd_per = wd_secs / 60 / weekday_days if weekday_days else 0.0
    we_per = we_secs / 60 / weekend_days if weekend_days else 0.0
    peak_wd = max(range(24), key=lambda h: wd_hours[h]) if sum(wd_hours) else -1
    peak_we = max(range(24), key=lambda h: we_hours[h]) if sum(we_hours) else -1

    # streak (days in a row with a finished play, up to today), over every play of this kind
    days_all = {datetime.fromtimestamp(e["ts"] / 1000).date() for e in all_kind if e.get("full")}
    streak, t = 0, date.today()
    if t not in days_all:
        t -= timedelta(days=1)
    while t in days_all:
        streak += 1
        t -= timedelta(days=1)

    if kind == "music":
        # ---- compared with an average listener
        cmp("time", "Time with music", "%s a day" % _mins(per_day_min), "%s a day" % _mins(MUSIC_MIN_A_DAY), "ifpi",
            "The average counts every way of listening: radio, streaming, videos, concerts.",
            _verdict(per_day_min, MUSIC_MIN_A_DAY))
        songs_day = len(full) / span_days
        cmp("plays", "Songs a day", "%.1f" % songs_day if songs_day < 10 else "%d" % round(songs_day),
            "about %d" % round(MUSIC_SONGS_A_DAY), "ifpi",
            "IFPI counts its 20.7 hours a week as three-minute songs.", _verdict(songs_day, MUSIC_SONGS_A_DAY))
        if starts >= 10:
            cmp("skips", "Songs left early", _pct(skip_rate), "about %s" % _pct(SKIP_AFTER_10S), "lamere",
                "Spotify listeners leave 48.6% of songs before the end, 29% of them within 10 seconds. MuZiqMD "
                "doesn’t count listens under 10 seconds, and counts a skip only before halfway.",
                _verdict(skip_rate, SKIP_AFTER_10S, "more often", "less often"))
        genres = {norm(g) for m, e in zip(meta, evs) if e.get("full") for g in m["genres"] if g.strip()}
        if genres and span_days >= 28:
            cmp("genres", "Different genres", "%d" % len(genres), "8 or more", "ifpi_genres", "",
                _verdict(len(genres), GENRES))
        if peak_wd >= 0:
            cmp("weekday_peak", "Busiest hour on weekdays", _span(peak_wd), "3–4 pm", "edison_hours",
                "When the most music is played on a weekday (US).",
                _when(peak_wd, 15))
        if peak_we >= 0:
            cmp("weekend_peak", "Busiest hour at weekends", _span(peak_we), "10–11 am", "edison_hours", "",
                _when(peak_we, 10))
        if weekday_days and weekend_days and (wd_per or we_per):
            r = we_per / wd_per if wd_per else 9.9
            cmp("weekend", "A weekend day", ("%.1f× a weekday" % r) if wd_per else "all of it",
                "more than a weekday", "edison_hours",
                "Most people play more music on Saturdays and Sundays, from 9 am to 11 pm.",
                "like most people" if r > 1.05 else ("the other way round" if r < 0.95 else "about even"))
        if span_days >= 300 and uniq:
            per_year = uniq * 365 / span_days
            cmp("variety", "Different songs a year", "%d" % round(per_year), "about 3,272 (keen listeners)", "midia", "",
                _verdict(per_year, DIFFERENT_SONGS_A_YEAR))

        # ---- listening style
        if secs >= 3600:
            n = share(NIGHT)
            if n >= 0.25:
                badge("night", "Night owl", "The music comes out after dark.",
                      "%s of your listening is between 10 pm and 4 am." % _pct(n), 1 + (n - 0.25) * 4)
            m = share(MORNING)
            if m >= 0.25:
                badge("morning", "Early bird", "You start the day with music.",
                      "%s of your listening is between 5 and 9 am." % _pct(m), 1 + (m - 0.25) * 4)
            if weekday_days and weekend_days and wd_per and we_per >= 1.5 * wd_per:
                badge("weekend", "Weekend listener", "Saturdays and Sundays are for music.",
                      "A weekend day has %.1f× the music of a weekday." % (we_per / wd_per), 0.8 + we_per / wd_per / 4)
            elif weekday_days and weekend_days and we_per and wd_per >= 1.5 * we_per:
                badge("weekday", "Workday soundtrack", "Music keeps your week going.",
                      "A weekday has %.1f× the music of a weekend day." % (wd_per / we_per), 0.8 + wd_per / we_per / 4)
            if per_day_min >= 1.5 * MUSIC_MIN_A_DAY:
                badge("heavy", "Always on", "Music is the soundtrack to your day.",
                      "%s a day, %s." % (_mins(per_day_min), _verdict(per_day_min, MUSIC_MIN_A_DAY)),
                      0.9 + per_day_min / MUSIC_MIN_A_DAY / 3)
        if len(full) >= 20:
            if uniq / len(full) >= 0.75:
                badge("explorer", "Explorer", "You rarely play the same song twice.",
                      "%d different songs in %d plays." % (uniq, len(full)), 1 + (uniq / len(full) - 0.75) * 3)
            elif len(full) / max(1, uniq) >= 3:
                badge("repeat", "Comfort listener", "You know what you love and play it again.",
                      "Each song you played, you played %.1f times on average." % (len(full) / uniq),
                      0.8 + len(full) / uniq / 6)
            if uniq and new_songs / uniq >= 0.5 and s0 > first_of(all_kind) + 7 * DAY:
                badge("discover", "Discoverer", "Always on the lookout for something new.",
                      "%s of the songs you played were new to you." % _pct(new_songs / uniq), 1 + (new_songs / uniq - 0.5) * 2)
            arts = {}
            for m, e in zip(meta, evs):
                if e.get("full"):
                    for a in [x.strip() for x in m["artist"].split(";") if x.strip()][:1]:
                        arts[a] = arts.get(a, 0) + 1
            if arts:
                top_a, n_a = max(arts.items(), key=lambda kv: kv[1])
                if n_a / len(full) >= 0.25:
                    badge("superfan", "Superfan", "One artist has your heart.",
                          "%s is %s of your plays." % (top_a, _pct(n_a / len(full))), 1 + (n_a / len(full) - 0.25) * 3)
            gs = {}
            for m, e in zip(meta, evs):
                if e.get("full"):
                    for g in m["genres"]:
                        if g.strip():
                            gs[g.strip()] = gs.get(g.strip(), 0) + 1
            if len(gs) >= 12:
                badge("genres", "Genre-hopper", "No one style can hold you.",
                      "You played %d genres." % len(gs), 0.9 + len(gs) / 30)
            elif gs:
                top_g, n_g = max(gs.items(), key=lambda kv: kv[1])
                if n_g / len(full) >= 0.6:
                    badge("devoted", "%s devotee" % top_g, "You know your sound.",
                          "%s of your plays are %s." % (_pct(n_g / len(full)), top_g), 0.9 + (n_g / len(full) - 0.6) * 3)
            years = [m["year"] for m, e in zip(meta, evs) if e.get("full") and m["year"]]
            if len(years) >= 20:
                decs = {}
                for y in years:
                    decs[y // 10 * 10] = decs.get(y // 10 * 10, 0) + 1
                d, n_d = max(decs.items(), key=lambda kv: kv[1])
                this_dec = date.today().year // 10 * 10
                if d <= this_dec - 20 and n_d / len(years) >= 0.35:
                    badge("retro", "Time traveller", "Your heart lives in another decade.",
                          "%s of your plays are from the %ds." % (_pct(n_d / len(years)), d), 1 + (n_d / len(years) - 0.35) * 2)
                elif d >= this_dec - 10 and n_d / len(years) >= 0.6:
                    badge("fresh", "Fresh ears", "You keep up with new music.",
                          "%s of your plays are from the %ds." % (_pct(n_d / len(years)), d), 0.8 + (n_d / len(years) - 0.6) * 2)
        if starts >= 20:
            if skip_rate <= 0.08:
                badge("patient", "Patient listener", "You give every song its chance.",
                      "%s of the songs you start play past halfway." % _pct(1 - skip_rate), 1 + (0.08 - skip_rate) * 6)
            elif skip_rate >= 0.35:
                badge("picky", "Curator", "You know within seconds if it’s right.",
                      "You moved on from %s of the songs you started." % _pct(skip_rate), 0.9 + (skip_rate - 0.35) * 2)
            runs = 0
            for a, b, ma, mb in zip(evs, evs[1:], meta, meta[1:]):
                if ma["albumKey"] == mb["albumKey"] and ma["track"] and mb["track"] == ma["track"] + 1 \
                        and b["ts"] - (a["ts"] + (a.get("d") or 0) * 1000) < 30 * 60000:
                    runs += 1
            if runs / (len(evs) - 1) >= 0.4:
                badge("albums", "Album listener", "You hear records the way they were made.",
                      "%s of your songs followed the track before them on the same album." % _pct(runs / (len(evs) - 1)),
                      1 + (runs / (len(evs) - 1) - 0.4) * 2)
        if len(sessions) >= 3:
            if avg_session >= 90:
                badge("marathon", "Marathoner", "When you press play, you settle in.",
                      "Your listening sessions last %s on average." % _mins(avg_session), 0.9 + avg_session / 240)
            elif avg_session <= 15 and len(sessions) >= 6:
                badge("snacker", "Quick dips", "A song or three, then on with the day.",
                      "Your listening sessions last %s on average." % _mins(avg_session), 0.8 + (15 - avg_session) / 30)
        if span_days >= 7 and len(active) / span_days >= 0.8:
            badge("daily", "Every day", "Music is part of your routine.",
                  "You listened on %d of %d days." % (len(active), span_days), 1 + (len(active) / span_days - 0.8) * 3)
        elif streak >= 14:
            badge("streak", "On a roll", "Day after day, you keep listening.",
                  "Your streak is %d days and counting." % streak, 0.9 + streak / 60)

    elif kind == "podcasts":
        per_week = secs / 3600 / span_days * 7
        cmp("time", "Podcasts a week", "%.1f hours" % per_week if per_week < 10 else "%d hours" % round(per_week),
            "7.7 hours", "edison_pod", "The average among people who listen to podcasts.",
            _verdict(per_week, PODCAST_HOURS_A_WEEK))
        shows = {}
        for m, e in zip(meta, evs):
            shows[m["album"]] = shows.get(m["album"], 0) + (e.get("d") or 0)
        if secs >= 3600:
            if share(COMMUTE) >= 0.5:
                badge("commute", "Commute companion", "Podcasts get you there and back.",
                      "%s of your listening is 7–9 am or 4–7 pm." % _pct(share(COMMUTE)), 1 + (share(COMMUTE) - 0.5) * 2)
            if share(NIGHT) >= 0.3:
                badge("night", "Night owl", "Voices to keep you company late.",
                      "%s of your listening is between 10 pm and 4 am." % _pct(share(NIGHT)), 1 + (share(NIGHT) - 0.3) * 3)
            if per_week >= 1.5 * PODCAST_HOURS_A_WEEK:
                badge("heavy", "Superlistener", "There’s always an episode on.",
                      "%.1f hours a week, %s." % (per_week, _verdict(per_week, PODCAST_HOURS_A_WEEK)), 0.9 + per_week / 20)
        if shows and secs >= 3600:
            top_s, t_s = max(shows.items(), key=lambda kv: kv[1])
            if t_s / secs >= 0.5 and len(shows) > 1:
                badge("loyal", "Loyal listener", "You have a show and you stick with it.",
                      "%s is %s of your listening." % (top_s, _pct(t_s / secs)), 1 + (t_s / secs - 0.5) * 2)
            elif len(shows) >= 8:
                badge("wide", "Wide-ranging", "So many shows, so little time.",
                      "You listened to %d shows." % len(shows), 0.9 + len(shows) / 40)
        per_day_show = {}
        for m, e in zip(meta, evs):
            if e.get("full"):
                k = (datetime.fromtimestamp(e["ts"] / 1000).date(), m["album"])
                per_day_show[k] = per_day_show.get(k, 0) + 1
        if per_day_show:
            (d, show), n = max(per_day_show.items(), key=lambda kv: kv[1])
            if n >= 3:
                badge("binge", "Binge listener", "One more episode… and another.",
                      "You finished %d episodes of %s on %d %s." % (n, show, d.day, d.strftime("%B")),
                      0.9 + n / 10)
        if starts >= 5:
            if skip_rate <= 0.15:
                badge("finisher", "Finisher", "You hear every episode out.",
                      "You finished %s of the episodes you started." % _pct(1 - skip_rate), 1 + (0.15 - skip_rate) * 4)
            elif skip_rate >= 0.5:
                badge("sampler", "Sampler", "You try a lot of episodes to find the good ones.",
                      "You finished %s of %d episodes you started." % (_pct(1 - skip_rate), starts), 0.8 + skip_rate / 2)

    else:  # audiobooks
        books = {m["album"] for m, e in zip(meta, evs) if m["album"]}
        if span_days >= 30 and books:
            per_year = len(books) * 365 / span_days
            cmp("books", "Books a year", "on pace for %.1f" % per_year if per_year < 10 else "on pace for %d" % round(per_year),
                "3.8", "apa", "Counting every book you listened to in this time.", _verdict(per_year, BOOKS_A_YEAR))
            if per_year >= 12:
                badge("bookworm", "Bookworm", "A book is never far away.",
                      "You’re on pace for %d books a year." % round(per_year), 0.9 + per_year / 40)
        if secs >= 3600:
            if share(BEDTIME) >= 0.4:
                badge("bedtime", "Bedtime stories", "A chapter before sleep.",
                      "%s of your listening is between 9 pm and 2 am." % _pct(share(BEDTIME)), 1 + (share(BEDTIME) - 0.4) * 2)
            if share(COMMUTE) >= 0.5:
                badge("commute", "Commute reader", "Books for the road.",
                      "%s of your listening is 7–9 am or 4–7 pm." % _pct(share(COMMUTE)), 1 + (share(COMMUTE) - 0.5) * 2)
        if len(sessions) >= 3 and avg_session >= 60:
            badge("marathon", "Marathon reader", "Once you’re in, you’re in.",
                  "Your listening sessions last %s on average." % _mins(avg_session), 0.9 + avg_session / 180)
        if starts >= 10 and skip_rate <= 0.1:
            badge("finisher", "Finisher", "Every chapter, start to end.",
                  "You finished %s of the chapters you started." % _pct(1 - skip_rate), 1 + (0.1 - skip_rate) * 5)

    style.sort(key=lambda b: -b["score"])
    return {"compare": compare, "style": style[:5], "headline": style[0] if style else None, "days": span_days}


def first_of(evs):
    return min((e.get("ts", 0) for e in evs), default=0)
