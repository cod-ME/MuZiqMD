"""Headless checks of the player + audio engine: gapless hand-over, play logging,
crossfade (and smart crossfade inside an album), repeat-all laps, sleep timer, seek."""
import os, sys, time, glob
os.environ["QT_QPA_PLATFORM"] = "offscreen"; os.environ["MUZIQMD_AUDIO"] = "null"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PySide6.QtCore import QCoreApplication
app = QCoreApplication([])
from muziqmd.core.app import Core
from muziqmd.audio.engine import AudioEngine
from muziqmd.audio.player import Player
import shutil
cfg = sys.argv[1]; shutil.rmtree(cfg, ignore_errors=True)
core = Core(cfg, cfg + "-data"); core.settings.save(roots=[sys.argv[2]]); core.load(); core.scan()
L = core.library
e = AudioEngine(); P = Player(e, L, core.state, core.settings, core.cfg)
def pump(t):
    end = time.time() + t
    while time.time() < end: app.processEvents(); time.sleep(0.01)
changes = []
P.track_changed.connect(lambda: changes.append((round(time.time() - t0, 2), P.current.title if P.current else None)))
album = sorted([s for s in L.songs if s.album == "Glass Weather"], key=lambda s: s.track)
# 1. gapless through the player, play events logged
t0 = time.time(); P.play_list(album, 0, shuffle=False); pump(22.5)
plays = [x for x in core.state.plays if x["k"] in {s.key for s in album}]
print("1 gapless track changes:", changes, "| playing:", P.playing)
print("  plays logged:", [(x["m"]["ti"], x["d"], x["full"]) for x in plays])
# 2. crossfade 3 s between different albums, but album tracks stay gapless (smart crossfade)
core.settings.save(crossfade=3, smartCrossfade=True); P.apply_audio_settings()
other = [s for s in L.songs if s.album == "Low Orbit"]
changes.clear(); t0 = time.time(); P.play_list(album[1:] + other[:1], 0, shuffle=False); pump(16)
print("2 crossfade changes (6s gapless into 8s track, then 3s fade):", changes)
# 3. repeat all with shuffle: second lap reshuffled, never starts with the song that just ended
core.settings.save(crossfade=0); P.apply_audio_settings()
changes.clear(); P.set_repeat("all"); t0 = time.time(); P.play_list(album, 0, shuffle=True); pump(24)
print("3 repeat-all laps:", [c[1] for c in changes])
# 4. sleep timer at end of this song
P.set_repeat("off"); changes.clear(); t0 = time.time(); P.play_list(album, 0, shuffle=False); pump(0.5)
P.set_sleep("track"); pump(8.0)
print("4 sleep after track: playing =", P.playing, "changes:", changes, "sleep:", P.sleep)
# 5. seek + position
P.play_list(album, 2, shuffle=False); pump(0.6); P.seek(5.0); pump(0.8)
print("5 position after seek to 5s: %.2f" % P.position)
# 6. sleep timer by time, with fade
P.set_repeat("all"); P.play_list(album, 0, shuffle=False); pump(0.3); P.set_sleep("time", 0.1); pump(7.5)
print("6 sleep 6s: playing =", P.playing, "sleep =", P.sleep)
e.shutdown()
