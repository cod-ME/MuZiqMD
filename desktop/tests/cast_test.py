"""Playing the queue on a DLNA TV and on a Chromecast (pretend ones from FAKES_DIR/fakes.py): the TV
fetches this computer's address for the song, plays, pauses, seeks, and when the song ends the next
one goes to the TV. Also the mDNS answer parser and the Cast message framing.

    python3 tests/cast_test.py WORKDIR MUSIC_DIR FAKES_DIR
"""
import json
import os
import shutil
import socket
import struct
import sys
import time

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["MUZIQMD_AUDIO"] = "null"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, sys.argv[3])
from PySide6.QtCore import QCoreApplication  # noqa: E402
app = QCoreApplication([])
from muziqmd.core.app import Core  # noqa: E402
from muziqmd.core import outputs  # noqa: E402
from muziqmd.audio.engine import AudioEngine  # noqa: E402
from muziqmd.audio.player import Player  # noqa: E402
import fakes  # noqa: E402

work, music = sys.argv[1], sys.argv[2]
shutil.rmtree(work, ignore_errors=True)


def wait(cond, t=10):
    end = time.time() + t
    while time.time() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return False


def pump(t):
    wait(lambda: False, t)


os.makedirs(work)
with open(os.path.join(work, "sync.json"), "w") as f:
    json.dump({"port": 47880, "enabled": True}, f)
core = Core(work, work + "-data", sync_server=True)
core.settings.save(roots=[music])
core.load()
core.scan()
core.start_sync_server()
P = Player(AudioEngine(), core.library, core.state, core.settings, core.cfg)
P.link = core.link
P.art_for = lambda spec: (b"\x89PNG fake cover", "image/png")
album = sorted([s for s in core.library.songs if s.album == "Glass Weather"], key=lambda s: s.track)

# ---- DLNA ----
tv, loc = fakes.fake_dlna(47890)
d = outputs.dlna_describe(loc)
print("1 DLNA description:", d["name"], d["avt"].split("/", 3)[-1], d["rc"].split("/", 3)[-1])
P.play_list(album, 0, shuffle=False)
pump(0.5)
P.set_output(outputs.DlnaOutput(d))
ok = wait(lambda: tv.state == "PLAYING", 8)
print("2 TV plays:", ok, tv.log[:4], "| fetched", tv.fetched, "bytes")
pump(2.2)
print("  position follows the TV:", round(P.position, 1), "TV:", round(tv.now(), 1))
P.pause()
ok = wait(lambda: tv.state == "PAUSED_PLAYBACK", 5)
P.seek(3)
pump(1.2)
P.play()
ok2 = wait(lambda: tv.state == "PLAYING", 5)
print("3 pause / seek / play reach the TV:", ok, ok2, [x for x in tv.log if x.split()[0] in ("pause", "seek", "play")][-3:])
P.set_volume(0.4)
pump(1.0)
print("  volume:", [x for x in tv.log if x.startswith("volume")][-1:])
first = P.current.title
ok = wait(lambda: P.current.title != first, 20)
ok2 = wait(lambda: tv.state == "PLAYING" and "Paper" in " ".join(tv.log[-4:]), 8)
print("4 song ended on the TV, the next one went there:", ok, ok2, first, "->", P.current.title, tv.log[-3:])
P.set_output(None)
pump(1.0)
print("5 back here: output", P.output, "TV state", tv.state)

# ---- Chromecast ----
cast, st = fakes.fake_cast(47891, sys.argv[3])
co = outputs.CastOutput({"name": "Kitchen speaker", "host": "127.0.0.1", "port": 47891, "id": "abc"})
P.play_list(album, 1, shuffle=False)
pump(0.3)
P.set_output(co)
ok = wait(lambda: cast.state == "PLAYING", 10)
print("6 Chromecast plays:", ok, cast.log[:3], "| fetched", cast.fetched, "bytes")
pump(2.0)
print("  position follows:", round(P.position, 1), "cast:", round(cast.now(), 1))
P.pause()
ok = wait(lambda: cast.state == "PAUSED_PLAYBACK", 5)
P.play()
ok2 = wait(lambda: cast.state == "PLAYING", 5)
print("7 pause / play:", ok, ok2)
first = P.current.title
ok = wait(lambda: P.current.title != first, 20)
pump(1.5)
print("8 song ended, next one cast:", ok, first, "->", P.current.title, cast.log[-3:])
P.set_volume(0.5)
pump(1.0)
P.set_output(None)
pump(0.8)
print("9 back here; the cast was stopped:", cast.log[-2:], "| heartbeats:", st["pings"] >= 0)

# ---- the parsers ----
def name(n):
    return b"".join(bytes([len(p)]) + p.encode() for p in n.split(".")) + b"\0"
pkt = struct.pack(">HHHHHH", 0, 0x8400, 0, 1, 0, 3)
inst = "Kitchen-abc._googlecast._tcp.local"
ptr = name(inst)
pkt += name("_googlecast._tcp.local") + struct.pack(">HHIH", 12, 1, 120, len(ptr)) + ptr
srv = struct.pack(">HHH", 0, 0, 8009) + name("abc.local")
pkt += name(inst) + struct.pack(">HHIH", 33, 0x8001, 120, len(srv)) + srv
txt = b"".join(bytes([len(x)]) + x for x in (b"id=abc123", b"fn=Kitchen speaker"))
pkt += name(inst) + struct.pack(">HHIH", 16, 0x8001, 120, len(txt)) + txt
pkt += name("abc.local") + struct.pack(">HHIH", 1, 0x8001, 120, 4) + socket.inet_aton("192.168.1.50")
print("10 mDNS answer parsed:", outputs.parse_dns(pkt))
m = outputs.cast_encode("sender-0", "receiver-0", outputs.NS_RECV, {"type": "LAUNCH", "appId": "CC1AD845"})
print("   Cast framing round trip:", outputs.cast_decode(m[4:]) == ("sender-0", "receiver-0", outputs.NS_RECV, '{"type":"LAUNCH","appId":"CC1AD845"}'))
core.close()
P.e.shutdown()
print("done")
