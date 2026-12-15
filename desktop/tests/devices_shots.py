"""Screenshots of the player bar with a connected device (Sync now beside it), the Play on menu, and
playing on a (pretend) TV. usage: devices_shots.py CONFIG_DIR MUSIC_DIR OUT_DIR FAKES_DIR"""
import json
import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("MUZIQMD_AUDIO", "null")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, sys.argv[4])
from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

cfg, music, out = sys.argv[1], sys.argv[2], sys.argv[3]
os.makedirs(out, exist_ok=True)
os.makedirs(cfg, exist_ok=True)
json.dump({"port": 47896, "enabled": True}, open(os.path.join(cfg, "sync.json"), "w"))
app = QApplication(["muziqmd"])
from muziqmd.gui.app import _load_fonts, apply_look, _connect_link  # noqa: E402
_load_fonts()
from muziqmd.audio.engine import AudioEngine  # noqa: E402
from muziqmd.audio.player import Player  # noqa: E402
from muziqmd.core.app import Core  # noqa: E402
from muziqmd.core import outputs  # noqa: E402
from muziqmd.gui.art import ArtCache  # noqa: E402
from muziqmd.gui.ctx import Ctx  # noqa: E402
from muziqmd.gui.mainwindow import MainWindow  # noqa: E402
from muziqmd.gui.theme import Palette  # noqa: E402
import fakes  # noqa: E402

core = Core(cfg, cfg + "-data", sync_server=True)
core.settings.save(roots=[music], scanOnStart=False, autoArt=False, autoLyrics=False, autoMoods=False, window=None,
                   peers=[{"id": "phone0000000001", "name": "Pixel 8", "host": "127.0.0.1", "port": 47897, "code": "111111"}])
core.load()
core.scan()
engine = AudioEngine()
player = Player(engine, core.library, core.state, core.settings, core.cfg)
ctx = Ctx(core, engine, player)
ctx.platform_hooks = None
ctx.pal = Palette(core.settings)
apply_look(app, ctx)
ctx.art = ArtCache(core.library, core.cfg)
_connect_link(ctx)
win = MainWindow(ctx)
win.resize(1280, 800)
win.show()
core.start_sync_server()


def pump(t):
    end = time.time() + t
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


pump(1.0)
album = sorted([s for s in core.library.songs if s.album == "Glass Weather"], key=lambda s: s.track)
player.play_list(album, 0, shuffle=False)
core.link._seen("phone0000000001", "Pixel 8", "127.0.0.1", 47897)
core.link._changed()
pump(1.0)
bar = win.bar
print("link pill:", bar.link_btn.isVisible(), repr(bar.link_btn.text()), "| sync:", bar.sync_btn.isVisible(), "| cast:", bar.cast_btn.isVisible())
win.grab().save(os.path.join(out, "bar-connected.png"))
tv, loc = fakes.fake_dlna(47898)
d = outputs.dlna_describe(loc)
bar._found, bar._found_at = [outputs.DlnaOutput(d)], time.time()
player.set_output(bar._found[0])
pump(3.0)
from PySide6.QtWidgets import QMenu  # noqa: E402
m = QMenu(bar)
bar._fill_cast(m)
print("menu:", [a.text() for a in m.actions()])
m.popup(bar.cast_btn.mapToGlobal(bar.cast_btn.rect().topLeft()) - bar._menu_offset(m))
pump(0.5)
m.grab().save(os.path.join(out, "cast-menu.png"))
m.close()

print("where:", bar.where.text(), bar.where.isVisible(), "| TV:", tv.log[:3])
win.grab().save(os.path.join(out, "bar-on-tv.png"))
win.resize(760, 700)
pump(0.8)
win.grab().save(os.path.join(out, "bar-narrow.png"))
player.set_output(None)
pump(0.5)
core.close()
