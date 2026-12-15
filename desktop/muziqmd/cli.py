"""muziqmd-tui (MuZiqMD-TUI) — MuZiqMD in a terminal. Same library, history, playlists, shuffle
styles, lyrics, sync and audio engine as the desktop app (they can run at the
same time: history is written through a shared lock)."""
import argparse
import json
import os
import shutil
import sys
import time

from . import AUTHOR, VERSION

COLOR = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None


def c(text, code):
    return "\033[%sm%s\033[0m" % (code, text) if COLOR else str(text)


def bold(t):
    return c(t, "1")


def dim(t):
    return c(t, "2")


def accent(t):
    return c(t, "38;5;205")


def table(rows, headers):
    if not rows:
        return
    cols = list(zip(*([headers] + rows)))
    width = shutil.get_terminal_size((120, 20)).columns
    widths = [min(max(len(str(x)) for x in col), 42) for col in cols]
    while sum(widths) + 2 * len(widths) > width and max(widths) > 8:
        i = widths.index(max(widths))
        widths[i] -= 1

    def fmt(row, head=False):
        out = []
        for v, w in zip(row, widths):
            v = str(v)
            v = v if len(v) <= w else v[:w - 1] + "…"
            out.append(v.ljust(w))
        line = "  ".join(out).rstrip()
        return bold(line) if head else line
    print(fmt(headers, True))
    for r in rows:
        print(fmt(r))


def open_core(args, sync_server=False):
    from .core.app import Core
    core = Core(args.config, args.data, sync_server=sync_server)
    core.load()
    return core


def pick(core, query, podcasts=False):
    from .core.library import filter_songs, sort_songs
    L = core.library
    pool = L.all_songs if podcasts else L.songs
    songs = filter_songs(pool, query or "", L)
    return sort_songs(songs, core.settings.get("songSort"), L) if not query else songs


# ---------------- commands ----------------
def cmd_info(core, a):
    L = core.library
    print(bold("MuZiqMD %s" % VERSION) + dim("  ·  author: " + AUTHOR))
    print("config     ", core.cfg)
    print("downloads  ", core.data)
    print("device     ", "%s (%s)" % (core.device.name, core.device.id))
    print("folders    ", ", ".join(core.settings.get("roots") or []) or dim("none — add one with: muziqmd-tui scan --add DIR"))
    print("library    ", "%d songs, %d albums, %d artists, %d podcast episodes" % (
        len(L.songs), len({s.albumKey for s in L.songs}), len({s.artist for s in L.songs}), len(L.podcasts)))
    print("history    ", "%d plays from %d devices" % (len(core.state.plays), len(core.state.devices)))


def cmd_scan(core, a):
    from .core.util import ui_path
    roots = list(core.settings.get("roots") or [])
    for d in a.add or []:
        d = ui_path(os.path.abspath(os.path.expanduser(d))).rstrip("/")
        if not os.path.isdir(d):
            print("Not a folder:", d)
            return 1
        if d not in roots:
            roots.append(d)
    for d in a.remove or []:
        d = ui_path(os.path.abspath(os.path.expanduser(d))).rstrip("/")
        roots = [r for r in roots if r != d]
    core.settings.save(roots=roots)
    if not roots:
        print("No music folders yet. Add one: muziqmd-tui scan --add ~/Music")
        return 1

    def prog(phase, done, total, info):
        if phase == "reading" and total:
            sys.stdout.write("\rReading tags %d / %d" % (done, total))
            sys.stdout.flush()
        elif phase == "listing":
            sys.stdout.write("\rLooking in %s…" % info)
            sys.stdout.flush()
        elif phase == "error":
            print("\n" + str(info))
        elif phase == "done":
            sys.stdout.write("\r\033[K" if COLOR else "\n")
            print("%d songs in your library (%d removed)" % (info["count"], info["removed"]))
    core.scan(prog, full=a.full)


def cmd_ls(core, a):
    from .core.library import FIELDS, group_songs, sort_songs
    from .core.util import fmt_dur
    L = core.library
    songs = pick(core, " ".join(a.query), a.podcasts)
    if a.sort:
        specs = []
        for f in a.sort.split(","):
            d = -1 if f.endswith("-") else 1
            f = f.rstrip("-+")
            if f not in FIELDS:
                print("Unknown field:", f, "\nFields:", ", ".join(FIELDS))
                return 1
            specs.append({"field": f, "dir": d})
        songs = sort_songs(songs, specs, L)
    if a.json:
        print(json.dumps([{"title": s.title, "artist": s.artist, "album": s.album, "year": s.year, "genre": s.genre,
                           "mood": s.mood, "duration": s.dur, "path": s.p, "key": s.key, **L.stat(s)} for s in songs],
                         ensure_ascii=False, indent=1))
        return
    if a.group:
        if a.group not in FIELDS:
            print("Unknown field:", a.group)
            return 1
        groups = group_songs(songs, a.group, L)
        for g in groups[:a.limit or None]:
            print("%s  %s" % (bold(g["label"]), dim("%d songs" % len(g["songs"]))))
        return
    fields = a.fields.split(",") if a.fields else ["title", "artist", "album", "year", "duration", "plays"]
    rows = [[FIELDS[f]["get"](s, L) if f in FIELDS else "" for f in fields] for s in songs[:a.limit or None]]
    table(rows, [FIELDS[f]["label"] if f in FIELDS else f for f in fields])
    total = sum(s.dur or 0 for s in songs)
    print(dim("\n%d songs · %s" % (len(songs), fmt_dur(total) if total < 3600 else "%.1f hours" % (total / 3600))))


def cmd_stats(core, a):
    from .core import stats as S
    from .core.util import fmt_dur
    kind = getattr(a, "kind", None) or "music"
    rng, frm, to = a.range, getattr(a, "frm", None), getattr(a, "to", None)
    if frm:
        import datetime as _dt
        rng, to = "custom", to or _dt.date.today().isoformat()
    st = S.compute(core.state, core.library, rng, a.device or "all", "time" if a.time else "plays", kind, frm, to)
    T = st["totals"]
    frame = S.custom_label(frm, to) if rng == "custom" else dict(S.RANGES).get(rng, rng)
    print(bold("Listening to %s — %s" % (dict(S.KINDS)[kind].lower(), frame)))
    print("  %s plays, %s listened (%s minutes), %d skips, %d songs, %d artists, %d albums" % (
        format(T["plays"], ","), fmt_dur(T["secs"]), format(int(round(T["secs"] / 60)), ","), T["skips"], T["songs"],
        T["artists"], T["albums"]))
    print("  streak: %d days (longest %d), %.1f plays a day" % (st["streak"]["current"], st["streak"]["longest"], T["perDay"]))
    if st["peakHour"] >= 0:
        print("  most active: %02d:00 · busiest day: %s" % (st["peakHour"], S.WEEKDAYS[st["peakDay"]]))
    mx = max(st["hours"]) or 1
    print("\n" + bold("By hour"))
    for h in range(24):
        v = st["hours"][h]
        print("  %02d %s %s" % (h, accent("█" * int(round(30 * v / mx))), dim(str(int(v)) if v else "")))
    for key, title in st["tops"]:
        rows = st["top"][key][:a.top]
        if not rows:
            continue
        print("\n" + bold("Top " + title.lower()))
        for i, r in enumerate(rows, 1):
            v = fmt_dur(r["secs"]) if a.time else "%d plays" % r["plays"]
            print("  %2d. %s%s  %s" % (i, r["label"], dim("  — " + r["sub"]) if r.get("sub") else "", dim(v)))
    ins = st.get("insights") or {}
    if ins.get("compare"):
        print("\n" + bold("You and the average listener"))
        for c in ins["compare"]:
            print("  %-26s you %-20s average %-28s %s" % (c["title"], c["mine"], c["avg"], dim(c["verdict"])))
        print(dim("  sources: " + "; ".join(dict.fromkeys(c["source"] for c in ins["compare"]))))
    if ins.get("style"):
        print("\n" + bold("What your listening says about you"))
        for b in ins["style"]:
            print("  %s — %s %s" % (accent(b["title"]), b["line"], dim(b["why"])))
    if kind != "music":
        return
    cur = core.settings.get("currency") or "USD"
    name, price = S.SERVICES.get(cur, S.SERVICES["USD"]).get(core.settings.get("service") or "spotify", ("Streaming", 12.99))
    price = float(core.settings.get("price") or price)
    ms = S.money_saved(core.state, price, a.device or "all", core.library)
    print("\n" + bold("Money saved") + "  %s%.2f over %d months of listening (vs %s at %s%.2f/month)" % (
        S.CURRENCY_SIGN.get(cur, ""), ms["saved"], ms["months"], name, S.CURRENCY_SIGN.get(cur, ""), price))


def cmd_lyrics(core, a):
    songs = pick(core, " ".join(a.query))
    if not songs:
        print("No song matches.")
        return 1
    s = songs[0]
    res = core.lyrics(s, force=a.refresh)
    print(bold("%s — %s" % (s.artist, s.title)))
    if not res:
        print(dim("No lyrics found."))
        return 1
    print(dim("(%s)" % res.source) + "\n")
    print(res.plain or "\n".join(t for _, t in res.synced))


def cmd_edit(core, a):
    from .core.library import EDITABLE, NUMERIC_FIELDS
    songs = pick(core, " ".join(a.query))
    if not songs:
        print("No song matches.")
        return 1
    fields = {}
    for kv in a.set or []:
        k, _, v = kv.partition("=")
        if k not in EDITABLE:
            print("Can't edit %r. Fields: %s" % (k, ", ".join(EDITABLE)))
            return 1
        fields[k] = (int(v) if v else 0) if k in NUMERIC_FIELDS else (v.lower() in ("1", "true", "yes") if k == "compilation" else v)
    if not fields and not a.reset:
        print("Nothing to change. Example: muziqmd-tui edit artist:abba --set genre=Pop --set mood=Happy")
        return 1
    if len(songs) > 1 and not a.yes:
        print("%d songs match. Add --yes to edit all of them." % len(songs))
        return 1
    if a.reset:
        fields = {f: None for f in EDITABLE}
        fields["art"] = None
    core.edit(songs, fields)
    print("Updated %d song%s (synced edits; the files themselves aren't changed)." % (len(songs), "" if len(songs) == 1 else "s"))


def cmd_fav(core, a):
    songs = pick(core, " ".join(a.query))
    for s in songs:
        core.state.set_fav(s.key, not a.off)
    print("%s %d song(s)." % ("Unfavourited" if a.off else "Favourited", len(songs)))


def cmd_rate(core, a):
    songs = pick(core, " ".join(a.query))
    for s in songs:
        core.state.set_rating(s.key, a.stars)
    print("Rated %d song(s) %d★." % (len(songs), a.stars))


def cmd_playlists(core, a):
    st = core.state
    if a.name is None:
        for p in st.list_playlists():
            print("%s  %s" % (bold(p["name"]), dim("%d songs" % len(p.get("items") or []))))
        for p in st.list_smart():
            print("%s  %s" % (bold(p["name"]), dim("smart: " + (p.get("q") or "everything"))))
        return
    pl = next((p for p in st.list_playlists() if p["name"].lower() == a.name.lower()), None)
    if a.add:
        songs = pick(core, a.add)
        if pl is None:
            pl = st.save_playlist({"name": a.name, "items": []})
        items = list(pl.get("items") or [])
        items += [s.key for s in songs if s.key not in items]
        st.save_playlist(dict(pl, items=items))
        print("“%s” now has %d songs." % (a.name, len(items)))
        return
    if a.smart is not None:
        sm = next((p for p in st.list_smart() if p["name"].lower() == a.name.lower()), None)
        st.save_smart(dict(sm or {}, name=a.name, q=a.smart))
        print("Saved smart playlist “%s”: %s" % (a.name, a.smart))
        return
    if pl is None:
        print("No playlist called %r." % a.name)
        return 1
    for k, s in core.library.playlist_songs(pl):
        print(("%s — %s" % (s.artist, s.title)) if s else dim("(not on this computer) " + k))


def cmd_profiles(core, a):
    from .core.shuffle import all_profiles
    cur = core.settings.get("shuffleProfile", "true")
    for p in all_profiles(core.state):
        print("%s %s  %s" % (accent("●") if p["id"] == cur else " ", bold(p["name"]), dim(p.get("note") or p["id"])))
    if a.use:
        p = next((x for x in all_profiles(core.state) if x["name"].lower() == a.use.lower() or x["id"] == a.use), None)
        if not p:
            print("No shuffle style called %r" % a.use)
            return 1
        core.settings.save(shuffleProfile=p["id"])
        print("Shuffle style:", p["name"])


def cmd_fetch(core, a):
    what = a.what
    s = core.settings
    keep = {k: s.get(k) for k in ("autoArt", "autoLyrics", "autoMoods")}
    s.update(autoArt=what in ("art", "all"), autoLyrics=what in ("lyrics", "all"), autoMoods=what in ("moods", "all"))

    def status(t):
        sys.stdout.write("\r\033[K" + t if COLOR else (t + "\n" if t else ""))
        sys.stdout.flush()
    try:
        core.autofetch(status=status)
    except KeyboardInterrupt:
        core.stop_autofetch()
    finally:
        s.update(keep)
    print("\nDone.")


def cmd_sync(core, a):
    if a.peer:
        host, _, port = a.peer.partition(":")
        peers = [p for p in core.settings.get("peers") or [] if p["host"] != host]
        peers.append({"host": host, "port": int(port or 47800), "code": a.code or ""})
        core.settings.save(peers=peers)
    if not core.settings.get("peers"):
        print("No devices yet. Add one: muziqmd-tui sync --peer 192.168.1.20 --code 123456")
        found = core.discover()
        for d in found:
            print("  found:", d.get("name"), "%s:%s" % (d["host"], d.get("port")))
        return 1
    for peer, r, err in core.sync_peers():
        name = peer.get("name") or peer["host"]
        print(("%s: %s" % (name, err)) if err else "%s: sent %d, received %d" % (name, r["sent"], r["received"]))


def cmd_devices(core, a):
    for dev, name in core.state.devices.items():
        n = len([e for e in core.state.plays if e.get("dev") == dev])
        print("%s %s  %s" % (accent("●") if dev == core.device.id else " ", bold(name), dim("%s · %d plays" % (dev, n))))


def cmd_podcasts(core, a):
    from .core.online import search_podcasts
    from .core.util import fmt_dur
    pod = core.podcasts
    if a.action == "search":
        for r in search_podcasts(" ".join(a.args)):
            print(bold(r["title"]), dim("— %s" % (r.get("author") or "")))
            print("   ", r["url"])
    elif a.action == "add":
        f = pod.subscribe(a.args[0])
        print("Subscribed to", f.get("title"))
    elif a.action == "remove":
        sub = next((s for s in pod.subs() if s["id"] == a.args[0] or (s.get("title") or "").lower() == " ".join(a.args).lower()), None)
        if sub:
            pod.unsubscribe(sub)
            print("Unsubscribed.")
    elif a.action == "episodes":
        sub = _find_sub(pod, a.args)
        if not sub:
            return 1
        f = pod.feed(sub, force=True)
        for i, ep in enumerate(f["episodes"][:30], 1):
            mark = dim("✓") if pod.played(ep["key"]) else " "
            print("%3d %s %s  %s" % (i, mark, ep["title"], dim(fmt_dur(ep.get("dur") or 0))))
    else:
        for s in pod.subs():
            print(bold(s.get("title") or s["url"]), dim(s["id"]))


def _find_sub(pod, args):
    q = " ".join(args).lower()
    sub = next((s for s in pod.subs() if s["id"] == q or q in (s.get("title") or "").lower()), None)
    if not sub:
        print("No subscription matches %r" % q)
    return sub


# ---------------- the terminal player ----------------
class Keys:
    """Non-blocking single key presses on Linux/macOS (termios) and Windows (msvcrt)."""

    def __init__(self):
        self.win = os.name == "nt"
        self.old = None
        if not self.win and sys.stdin.isatty():
            import termios
            import tty
            self.old = termios.tcgetattr(sys.stdin)
            tty.setcbreak(sys.stdin.fileno())

    def read(self):
        if self.win:
            import msvcrt
            out = []
            while msvcrt.kbhit():
                ch = msvcrt.getwch()
                if ch in ("\x00", "\xe0"):
                    ch = {"K": "LEFT", "M": "RIGHT", "H": "UP", "P": "DOWN"}.get(msvcrt.getwch(), "")
                out.append(ch)
            return out
        import select
        out = []
        while sys.stdin.isatty() and select.select([sys.stdin], [], [], 0)[0]:
            ch = os.read(sys.stdin.fileno(), 8).decode(errors="ignore")
            if ch.startswith("\x1b["):
                out.append({"\x1b[D": "LEFT", "\x1b[C": "RIGHT", "\x1b[A": "UP", "\x1b[B": "DOWN"}.get(ch[:3], ""))
            else:
                out.extend(ch)
        return out

    def restore(self):
        if self.old is not None:
            import termios
            termios.tcsetattr(sys.stdin, termios.TCSADRAIN, self.old)


def cmd_play(core, a):
    from PySide6.QtCore import QCoreApplication, QTimer
    from .audio.engine import AudioEngine
    from .audio.player import Player
    from .core.util import fmt_dur

    app = QCoreApplication.instance() or QCoreApplication([])
    songs = pick(core, " ".join(a.query), a.podcasts)
    if a.playlist:
        pl = next((p for p in core.state.list_playlists() if p["name"].lower() == a.playlist.lower()), None)
        if not pl:
            print("No playlist called %r" % a.playlist)
            return 1
        songs = [s for _, s in core.library.playlist_songs(pl) if s is not None]
    if not songs:
        print("Nothing to play." + ("" if core.library.songs else " Add music first: muziqmd-tui scan --add ~/Music"))
        return 1
    if a.style:
        from .core.shuffle import all_profiles
        p = next((x for x in all_profiles(core.state) if x["name"].lower() == a.style.lower() or x["id"] == a.style), None)
        if p:
            core.settings["shuffleProfile"] = p["id"]
            a.shuffle = True
    engine = AudioEngine()
    P = Player(engine, core.library, core.state, core.settings, core.cfg)
    if a.dj:
        core.dj.station(P, "CLI", songs[:20], start_with_seed=True)
    else:
        P.play_list(songs, -1 if a.shuffle else 0, shuffle=a.shuffle, label="CLI")
    keys = Keys()
    state = {"lyrics": None, "song": None, "show_lyrics": True, "msg": "", "msg_until": 0}
    from .core import lyrics as lyricsmod

    def load_lyrics(s):
        state["lyrics"] = None
        if s is None or s.remote:
            return
        core.pool.submit(lambda: state.__setitem__("lyrics", core.lyrics(s) if state["song"] is s else None))

    def flash(t):
        state["msg"], state["msg_until"] = t, time.time() + 2.5

    def line_for(pos):
        lyr = state["lyrics"]
        if not lyr or not lyr.synced:
            return ""
        cur = ""
        for t, text in lyr.synced:
            if t <= pos + 0.15:
                cur = text
            else:
                break
        return cur

    print(bold("MuZiqMD") + dim("  space pause · n/p next/prev · ←/→ seek · s shuffle · r repeat · +/- volume · f fav · "
                               "l lyrics · q quit"))

    def tick():
        for k in keys.read():
            if k == "q":
                app.quit()
            elif k == " ":
                P.toggle()
            elif k == "n":
                P.next()
            elif k == "p":
                P.prev()
            elif k == "RIGHT":
                P.seek(P.position + 10)
            elif k == "LEFT":
                P.seek(P.position - 10)
            elif k == "s":
                P.set_shuffle(not P.shuffle)
                flash("shuffle " + ("on · " + P.profile()["name"] if P.shuffle else "off"))
            elif k == "r":
                P.cycle_repeat()
                flash("repeat " + P.repeat)
            elif k in ("+", "=", "UP"):
                P.set_volume(P.volume + 0.05)
                flash("volume %d%%" % round(P.volume * 100))
            elif k in ("-", "DOWN"):
                P.set_volume(P.volume - 0.05)
                flash("volume %d%%" % round(P.volume * 100))
            elif k == "f" and P.current:
                on = not core.library.stat(P.current)["fav"]
                core.state.set_fav(P.current.key, on)
                flash("♥ favourite" if on else "removed from favourites")
            elif k == "l":
                state["show_lyrics"] = not state["show_lyrics"]
        s = P.current
        if s is not state["song"]:
            state["song"] = s
            load_lyrics(s)
            if s:
                sys.stdout.write("\r\033[K" if COLOR else "\n")
                print(accent("▶ ") + bold(s.title) + dim("  %s — %s" % (s.artist, s.album)))
        if s is None:
            return
        pos, dur = P.position, P.duration
        width = max(10, shutil.get_terminal_size((80, 20)).columns - 40)
        filled = int(width * pos / dur) if dur else 0
        bar = accent("━" * filled) + dim("━" * (width - filled))
        status = "▮▮" if not P.playing else "▶ "
        extra = state["msg"] if time.time() < state["msg_until"] else (line_for(pos) if state["show_lyrics"] else "")
        line = "%s %s %s %s  %s" % (status, fmt_dur(pos), bar, fmt_dur(dur), extra)
        if COLOR:
            sys.stdout.write("\r\033[K" + line[:shutil.get_terminal_size((80, 20)).columns + 40])
            sys.stdout.flush()

    t = QTimer()
    t.timeout.connect(tick)
    t.start(100)
    P.message.connect(lambda m: flash(m))
    end_check = QTimer()
    end_check.timeout.connect(lambda: (not P.playing and P.cur_token is None and P.current is not None
                                       and P.pos >= len(P.order) - 1 and app.quit()))
    end_check.start(1000)
    try:
        app.exec()
    except KeyboardInterrupt:
        pass
    finally:
        keys.restore()
        print()
        P._persist_now()
        engine.shutdown()


def cmd_tui(core, a):
    try:
        import curses  # noqa: F401
    except ImportError:
        print("The full-screen player needs curses (on Windows: pip install windows-curses).")
        return 1
    from .tui import run
    return run(core)


def cmd_analyse(core, a):
    L = core.library
    songs = [s for s in L.songs if not s.remote]
    todo = core.analysis.todo(songs, a.redo)
    print("Analysing %d song%s (%d already done)…" % (len(todo), "" if len(todo) == 1 else "s", len(songs) - len(todo)))
    t0 = time.time()

    def prog(done, total, s):
        el = time.time() - t0
        eta = el / done * (total - done) if done else 0
        sys.stdout.write("\r  %d / %d  %s  ~%d min left   " % (done, total, (s.title or "")[:30].ljust(30), eta // 60))
        sys.stdout.flush()
    try:
        done, failed = core.analysis.run(songs, prog, redo=a.redo)
    except KeyboardInterrupt:
        print("\nStopped — run it again to carry on where it left off.")
        return 130
    print("\nDone: %d analysed%s." % (done - failed, (", %d couldn't be read" % failed) if failed else ""))
    if a.lyrics:
        n = core.lyrics_index.build(L.songs, core.settings)
        print("Lyrics indexed for %d song%s." % (n, "" if n == 1 else "s"))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="muziqmd-tui", description="MuZiqMD in your terminal (author: %s). With no command it opens the full-screen player." % AUTHOR)
    ap.add_argument("--config", help="config folder (shared with the desktop app by default)")
    ap.add_argument("--data", help="folder for downloaded podcast episodes")
    ap.add_argument("--version", action="version", version="MuZiqMD " + VERSION)
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("info", help="where things are, library size")
    p = sub.add_parser("scan", help="scan your music folders (add/remove folders)")
    p.add_argument("--add", nargs="*", metavar="DIR")
    p.add_argument("--remove", nargs="*", metavar="DIR")
    p.add_argument("--full", action="store_true", help="re-read every file's tags")
    p = sub.add_parser("ls", help="list songs: filter, sort, group (same filters as the app)")
    p.add_argument("query", nargs="*", help='e.g. artist:radiohead year:1995-2000 -genre:live plays:>5 is:fav "phrase"')
    p.add_argument("--sort", help="fields, e.g. year,album or plays- (- = descending)")
    p.add_argument("--group", help="list groups instead: artist, album, genre, mood, year, decade, folder…")
    p.add_argument("--fields", help="columns, e.g. title,artist,mood,bpm")
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--podcasts", action="store_true", help="include podcast episodes")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("play", help="play in the terminal (gapless, crossfade, EQ — same engine as the app)")
    p.add_argument("query", nargs="*")
    p.add_argument("--shuffle", "-s", action="store_true")
    p.add_argument("--style", help="shuffle style (see: muziqmd-tui profiles)")
    p.add_argument("--dj", action="store_true", help="SmartDJ station seeded by the matching songs")
    p.add_argument("--playlist", help="play a playlist by name")
    p.add_argument("--podcasts", action="store_true")
    p = sub.add_parser("stats", help="listening stats")
    p.add_argument("--range", default="30d", choices=["7d", "30d", "90d", "365d", "year", "all"])
    p.add_argument("--from", dest="frm", metavar="YYYY-MM-DD", help="your own time frame: from this day…")
    p.add_argument("--to", metavar="YYYY-MM-DD", help="…to this one (both included; default today)")
    p.add_argument("--device")
    p.add_argument("--time", action="store_true", help="rank by time listened instead of plays")
    p.add_argument("--kind", default="music", choices=["music", "podcasts", "books"],
                   help="music (default), podcasts or audiobooks")
    p.add_argument("--top", type=int, default=10)
    p = sub.add_parser("lyrics", help="show lyrics for the first matching song")
    p.add_argument("query", nargs="*")
    p.add_argument("--refresh", action="store_true", help="look online again")
    p = sub.add_parser("edit", help="edit metadata (title, artist, album, genre, year, mood, …)")
    p.add_argument("query", nargs="*")
    p.add_argument("--set", action="append", metavar="FIELD=VALUE")
    p.add_argument("--reset", action="store_true", help="undo your edits")
    p.add_argument("--yes", action="store_true")
    p = sub.add_parser("fav", help="mark favourites")
    p.add_argument("query", nargs="*")
    p.add_argument("--off", action="store_true")
    p = sub.add_parser("rate", help="rate songs 0-5")
    p.add_argument("stars", type=int, choices=range(6))
    p.add_argument("query", nargs="*")
    p = sub.add_parser("playlists", help="list playlists, show one, add songs, or save a smart playlist")
    p.add_argument("name", nargs="?")
    p.add_argument("--add", metavar="QUERY")
    p.add_argument("--smart", metavar="QUERY")
    p = sub.add_parser("profiles", help="shuffle styles")
    p.add_argument("--use", metavar="NAME")
    p = sub.add_parser("fetch", help="download missing album art, lyrics and moods")
    p.add_argument("what", nargs="?", default="all", choices=["all", "art", "lyrics", "moods"])
    p = sub.add_parser("sync", help="sync with your other devices")
    p.add_argument("--peer", metavar="HOST[:PORT]")
    p.add_argument("--code")
    sub.add_parser("devices", help="devices in your history")
    p = sub.add_parser("podcasts", help="podcasts: list | search TERM | add URL | episodes NAME | remove NAME")
    p.add_argument("action", nargs="?", default="list", choices=["list", "search", "add", "episodes", "remove"])
    p.add_argument("args", nargs="*")
    sub.add_parser("tui", help="the full-screen player (what you get with no command)")
    p = sub.add_parser("analyse", help="work out BPM, key and melody of your songs (for SmartDJ)")
    p.add_argument("--redo", action="store_true", help="analyse songs again")
    p.add_argument("--lyrics", action="store_true", help="also index the lyrics you have, for 'similar lyrics'")
    a = ap.parse_args(argv)
    if not a.cmd:
        if not sys.stdout.isatty():
            ap.print_help()
            return 0
        a.cmd = "tui"
    core = open_core(a)
    try:
        return globals()["cmd_" + a.cmd](core, a) or 0
    except KeyboardInterrupt:
        return 130
    finally:
        core.close()


if __name__ == "__main__":
    sys.exit(main())
