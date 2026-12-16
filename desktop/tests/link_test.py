"""Two MuZiqMD computers on one machine (different ports): pairing in one direction pairs both, they
see each other as connected, A plays its queue on B (B has no files of its own), B's Next button skips
A's queue, A switches back. Also: the file is served with byte ranges.

Who's in charge (whoever acted last): B choosing its own music stops A there (A is told at once) and
keeps A's place; A's Play takes B back, and when A moves back to itself B gets its own music again.
A that goes quiet: B ends the session and gets its own music back. B shows the waveform A sends.

    python3 tests/link_test.py WORKDIR MUSIC_DIR
"""
import json
import os
import shutil
import sys
import time
import urllib.request

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["MUZIQMD_AUDIO"] = "null"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PySide6.QtCore import QCoreApplication  # noqa: E402
app = QCoreApplication([])
from muziqmd.core.app import Core  # noqa: E402
from muziqmd.core.outputs import PeerOutput  # noqa: E402
from muziqmd.audio.engine import AudioEngine  # noqa: E402
from muziqmd.audio.player import Player  # noqa: E402

work, music = sys.argv[1], sys.argv[2]
shutil.rmtree(work, ignore_errors=True)


def pump(t):
    end = time.time() + t
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def wait(cond, t=10):
    end = time.time() + t
    while time.time() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return False


def device(name, port, roots):
    cfg = os.path.join(work, name)
    os.makedirs(cfg, exist_ok=True)
    with open(os.path.join(cfg, "sync.json"), "w") as f:
        json.dump({"port": port, "enabled": True}, f)
    with open(os.path.join(cfg, "device.json"), "w") as f:
        json.dump({"id": ("%016x" % port), "name": name}, f)
    core = Core(cfg, cfg + "-data", sync_server=True)
    core.settings.save(roots=roots)
    core.load()
    if roots:
        core.scan()
    P = Player(AudioEngine(), core.library, core.state, core.settings, core.cfg)
    P.link = core.link

    class Guest:
        def play(self, data, sender):
            QTimerCall(lambda: P.guest_play(data, sender))

        def cmd(self, cmd, arg, sender):
            QTimerCall(lambda: P.guest_cmd(cmd, arg, sender))

        def state(self, sid):
            return P.guest_state(sid)
    core.link.guest = Guest()
    core.link.remote_control = lambda cmd, sender, arg=None: QTimerCall(lambda: P.remote_request(cmd, sender, arg))
    core.start_sync_server()
    return core, P


from PySide6.QtCore import QObject, Signal  # noqa: E402


class _B(QObject):
    call = Signal(object)


_bridge = _B()
_bridge.call.connect(lambda fn: fn())


def QTimerCall(fn):
    _bridge.call.emit(fn)


A, PA = device("Laptop", 47870, [music])
B, PB = device("Desk", 47871, [])
print("A songs:", len(A.library.songs), "B songs:", len(B.library.songs))

# pair A -> B with B's code (like the Settings dialog does after a sync)
A.settings["peers"] = [{"host": "127.0.0.1", "port": 47871, "code": B.sync_server.conf["code"], "name": ""}]
A.settings.save()
A.link.poke()
ok = wait(lambda: A.link.connected_devices() and B.link.connected_devices(), 15)
print("1 connected both ways:", ok, [d["name"] for d in A.link.connected_devices()], [d["name"] for d in B.link.connected_devices()])
print("  B paired back with A's code:", [(p["name"], p["port"], p["code"] == A.sync_server.conf["code"]) for p in B.settings.get("peers")])

# serving a file with ranges
tok = A.link.publish(path=A.library.songs[0].p)
url = A.link.url_for(tok, "127.0.0.1", "x.mp3")
req = urllib.request.Request(url, headers={"Range": "bytes=100-199"})
with urllib.request.urlopen(req, timeout=5) as r:
    body = r.read()
    print("2 range request:", r.status, r.headers.get("Content-Range"), len(body), r.headers.get("Content-Type"))
with open(A.library.songs[0].p, "rb") as f:
    f.seek(100)
    print("  same bytes as the file:", f.read(100) == body)
try:
    urllib.request.urlopen(url.replace(tok, "nope"), timeout=5)
    print("  unknown token: served (BAD)")
except urllib.error.HTTPError as e:
    print("  unknown token:", e.code)

# A plays an album, then moves it to B
album = sorted([s for s in A.library.songs if s.album == "Glass Weather"], key=lambda s: s.track)
PA.play_list(album, 0, shuffle=False)
pump(1.0)
peer = A.link.peer_by_id(B.device.id)
out = PeerOutput(peer, A.link.me())
PA.set_output(out)
ok = wait(lambda: PB.guest is not None and PB.playing, 10)
print("3 B plays A's song:", ok, "| B current:", PB.current and PB.current.title, "| from:", PB.guest and PB.guest["from"]["name"],
      "| A current:", PA.current.title, "| A shows playing:", PA.playing)
pump(2.5)
print("  A's position follows B:", round(PA.position, 1), "B:", round(PB.position, 1))
# the song on B ends -> A moves on and B plays the next one
first = PA.current.title
ok = wait(lambda: PA.current.title != first, 30)
pump(2.0)
print("4 after the end, A moved on:", ok, first, "->", PA.current.title, "| B now:", PB.current and PB.current.title)
plays = [x for x in A.state.plays if x["k"] in {s.key for s in album}]
print("  A logged the play:", [(x["m"]["ti"], x["d"]) for x in plays][-2:], "| B logged nothing:", len(B.state.plays) == 0)
# B's Next button asks A to skip
before = PA.current.title
PB.next()
ok = wait(lambda: PA.current.title != before, 8)
pump(1.5)
print("5 B's Next skipped A:", ok, before, "->", PA.current.title, "| B now:", PB.current and PB.current.title)
# pause on A pauses B
PA.pause()
ok = wait(lambda: not PB.playing, 6)
print("6 A paused, B paused:", ok)
PA.play()
ok = wait(lambda: PB.playing, 6)
print("  A played, B plays:", ok)
# A takes the music back
pos = PA.position
PA.set_output(None)
ok = wait(lambda: PB.guest is None, 8)
pump(0.5)
print("7 back on A:", ok, "| A output:", PA.output, "| A playing:", PA.playing, "near", round(pos, 1), "->", round(PA.position, 1))
print("  B stopped and has its own (empty) queue back:", not PB.playing, PB.current)

# --- who's in charge ---
messages = []
PA.message.connect(messages.append)
PB.message.connect(messages.append)
waves = []
PB.wave_in.connect(waves.append)
PA.play_list(album, 0, shuffle=False)
pump(0.5)
PA.set_output(out)
ok = wait(lambda: PB.guest is not None and PB.playing, 10)
print("8 A plays on B again:", ok, "| B:", PB.current and PB.current.title)
ok = wait(lambda: waves, 10)
from muziqmd.core import media  # noqa: E402
want = media.waveform(PA.current.p, A.cfg)
got = PB.guest_peaks.get(PB.current.key) if PB.current else None
print("  B got the song's waveform from A:", ok, "| same as A's:", got is not None and want is not None and len(got) == len(want)
      and float(abs(got - want).max()) < 0.01)
# likes and ratings belong to the song where it is (A): B shows A's, and B's go to A
A.state.set_fav(PA.current.key, False); A.state.set_rating(PA.current.key, 3)
gk = PB.current.key
ok = wait(lambda: B.state.song_stat(gk)["rating"] == 3, 6)
print("8b B shows A's rating for the song:", ok, B.state.song_stat(gk)["fav"], B.state.song_stat(gk)["rating"])
B.state.set_fav(gk, True)                  # liked on B
B.state.set_rating(gk, 5)                  # rated on B
ok = wait(lambda: A.state.song_stat(PA.current.key)["fav"] and A.state.song_stat(PA.current.key)["rating"] == 5, 6)
print("8c B's like and rating reached A's song:", ok, "| nothing logged on B under the stream's key:",
      not any(str(e.get("k", "")).startswith("guest|") for e in B.state.store.all()) if hasattr(B.state.store, "all") else "n/a")
pump(1.0)
a_pos = PA.position
# B's user picks their own music: B tells A, A stops there and keeps its place
own = [s for s in A.library.songs if s.album != "Glass Weather"][:2]
PB.play_list(own, 0, shuffle=False)
ok = wait(lambda: PA.e.is_away and not PA.playing, 6)
print("9 B chose its own music -> A stopped and knows:", ok, "| A output still B:", PA.output is not None,
      "| B plays its own:", PB.playing, PB.current and PB.current.title, "| B guest:", PB.guest)
print("  A's message:", [m for m in messages if "own music" in m][-1:])
print("  A kept its place:", round(a_pos, 1), "->", round(PA.position, 1))
# A presses Play: B is taken back (its own music put aside), from A's place
PA.play()
ok = wait(lambda: PB.guest is not None and PB.playing and not PA.e.is_away, 10)
pump(1.5)
print("10 A's Play took B back:", ok, "| B:", PB.current and PB.current.title, "| A:", PA.current.title,
      "| positions A", round(PA.position, 1), "B", round(PB.position, 1))
# B ends the session without a word while A is paused (it thought A had gone quiet, say): A's Play still
# takes it back
PA.pause()
ok = wait(lambda: not PB.playing, 6)
PB.guest_end(restore=True)              # (nothing is told to A)
PA.play()
ok2 = wait(lambda: PB.guest is not None and PB.playing, 10)
print("10b B forgot the session; A's Play took it back anyway:", ok and ok2, "| B:", PB.current and PB.current.title)
# A moves back to itself: B gets its own music back (paused)
PA.set_output(None)
ok = wait(lambda: PB.guest is None, 8)
pump(0.5)
print("11 back on A, B has its own music back:", ok, "| B current:", PB.current and PB.current.title, "| B playing:", PB.playing)
PA.pause()
# A goes quiet while B plays for it: once nothing plays, B gives up waiting and gets its own music back
import muziqmd.audio.player as player_mod  # noqa: E402
player_mod.GUEST_QUIET = 3.0
PA.set_output(out)
PA.play()
ok = wait(lambda: PB.guest is not None and PB.playing, 10)
PA.e.shutdown(stop_there=False)          # A vanishes without a word (closed, or off the network)
PA.output, PA.e = None, PA.local
PB.pause()                               # nothing plays on B any more
ok2 = wait(lambda: PB.guest is None, 15)
print("12 A went quiet -> B ended it:", ok and ok2, "| B current:", PB.current and PB.current.title,
      "| message:", [m for m in messages if "stopped answering" in m][-1:])
A.close(); B.close()
PA.e.shutdown(); PB.e.shutdown()
print("done")
