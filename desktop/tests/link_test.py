"""Two MuZiqMD computers on one machine (different ports): pairing in one direction pairs both, they
see each other as connected, A plays its queue on B (B has no files of its own), B's Next button skips
A's queue, A switches back. Also: the file is served with byte ranges.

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
    core.link.remote_control = lambda cmd, sender: QTimerCall(lambda: P.remote_skip(cmd, sender))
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
A.close(); B.close()
PA.e.shutdown(); PB.e.shutdown()
print("done")
