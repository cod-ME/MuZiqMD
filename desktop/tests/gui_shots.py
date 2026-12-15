"""Open the app offscreen against a test library and save a screenshot of each page.
usage: gui_shots.py CONFIG_DIR MUSIC_DIR OUT_DIR [theme] [accent]"""
import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("MUZIQMD_AUDIO", "null")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

cfg, music, out = sys.argv[1], sys.argv[2], sys.argv[3]
theme = sys.argv[4] if len(sys.argv) > 4 else "dark"
accent = sys.argv[5] if len(sys.argv) > 5 else "fuchsia"
os.makedirs(out, exist_ok=True)
app = QApplication(["muziqmd"])
from muziqmd.gui.app import _load_fonts  # noqa: E402
_load_fonts()
from muziqmd.audio.engine import AudioEngine  # noqa: E402
from muziqmd.audio.player import Player  # noqa: E402
from muziqmd.core.app import Core  # noqa: E402
from muziqmd.gui.art import ArtCache  # noqa: E402
from muziqmd.gui.ctx import Ctx  # noqa: E402
from muziqmd.gui.mainwindow import MainWindow  # noqa: E402
from muziqmd.gui.theme import Palette, stylesheet  # noqa: E402

core = Core(cfg, cfg + "-data", sync_server=True)
core.settings.save(roots=[music], theme=theme, accent=accent, scanOnStart=False, autoArt=False, autoLyrics=False,
                   autoMoods=False, window=None)
core.load()
core.scan()
engine = AudioEngine()
player = Player(engine, core.library, core.state, core.settings, core.cfg)
ctx = Ctx(core, engine, player)
ctx.platform_hooks = None
ctx.pal = Palette(core.settings)
from muziqmd.gui.app import apply_look  # noqa: E402
apply_look(app, ctx)
ctx.art = ArtCache(core.library, core.cfg)
win = MainWindow(ctx)
win.resize(1400, 880)
win.show()
errors = []


def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


def shot(name):
    pump(0.6)
    win.grab().save(os.path.join(out, name + ".png"))


L = core.library
songs = L.songs
# some history so the stats and favourites have content
import random  # noqa: E402
random.seed(4)
now = int(time.time() * 1000)
for i in range(60):
    s = random.choice(songs)
    core.state.append({"type": "play", "k": s.key, "ts": now - random.randint(0, 60) * 864e5 - random.randint(0, 86400000),
                       "d": int(s.dur or 30), "full": random.random() > 0.15,
                       "m": {"ti": s.title, "ar": s.artist, "al": s.album}})
core.state.set_fav(songs[2].key, True)
core.state.set_fav(songs[9].key, True)
core.state.save_playlist({"name": "Evening", "items": [s.key for s in songs[4:9]]})
core.state.save_smart({"name": "Jazz from the 90s", "q": "genre:jazz year:1990-1999"})
core.edit([s for s in songs if s.album == "Glass Weather"], {"mood": "Dreamy; Calm"})
player.play_list([s for s in songs if s.album == "Glass Weather"], 1, shuffle=False)
pump(1.5)
routes = sys.argv[6].split(",") if len(sys.argv) > 6 else [
    "songs", "browse", "browse/artist", "album/" + songs[9].albumKey, "group/artist/Mara Velo", "dj", "stats",
    "playlist/" + core.state.list_playlists()[0]["id"], "smart/" + core.state.list_smart()[0]["id"],
    "folder/" + music + "/Neon Harbor", "now", "podcasts", "settings", "settings/look", "settings/sync", "settings/about"]
for r in routes:
    try:
        win.go(r)
        shot(r.split("/")[0] + ("-" + r.split("/")[1][:10] if "/" in r and r.split("/")[0] in ("settings", "browse") else ""))
    except Exception as e:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        errors.append((r, e))
win.show_full_lyrics()
shot("full-lyrics")
win.full_lyrics.close_view()
print("routes ok" if not errors else errors)
engine.shutdown()
