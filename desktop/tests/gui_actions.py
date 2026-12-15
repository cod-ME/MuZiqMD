"""Drive the GUI: play from the table, edit info through the dialog, favourite, EQ preset, theme switch."""
import os, sys, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen"); os.environ.setdefault("MUZIQMD_AUDIO", "null")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PySide6.QtWidgets import QApplication
app = QApplication(["muziqmd"])
from muziqmd.gui.app import _load_fonts; _load_fonts()
from muziqmd.audio.engine import AudioEngine
from muziqmd.audio.player import Player
from muziqmd.core.app import Core
from muziqmd.gui.art import ArtCache
from muziqmd.gui.ctx import Ctx
from muziqmd.gui.mainwindow import MainWindow
from muziqmd.gui.theme import Palette, stylesheet
from muziqmd.gui import dialogs
import numpy as np
cfg, out = sys.argv[1], sys.argv[2]
core = Core(cfg, cfg + "-data"); core.load()
engine = AudioEngine(); P = Player(engine, core.library, core.state, core.settings, core.cfg)
ctx = Ctx(core, engine, P); ctx.platform_hooks = None; ctx.pal = Palette(core.settings)
from muziqmd.gui.app import apply_look  # noqa: E402
apply_look(app, ctx); ctx.art = ArtCache(core.library, core.cfg)
win = MainWindow(ctx); win.resize(1400, 880); win.show()
def pump(t):
    e = time.time() + t
    while time.time() < e: app.processEvents(); time.sleep(0.02)
pump(0.4)
win.go("songs"); pump(0.3)
page = win.stack.currentWidget()
table = page.panel.table
row = next(i for i, s in enumerate(table.songs()) if s.title == "Blue Hour")
table._play_row(row); pump(0.6)
print("1 play from table:", P.current.title, P.playing)
s = P.current
d = dialogs.MetaEditor(ctx, [s], win)
d.inputs["title"].setText("Blue Hour (edited)"); d._toggle_mood("Romantic"); d.inputs["bpm"].setText("92")
d.accept(); pump(0.5)
s2 = core.library.by_key[s.key]
print("2 edit:", s2.title, s2.mood, s2.bpm, "| key unchanged:", s2.key == s.key, "| player relinked:", P.current is s2)
win.bar._fav(); pump(0.2)
print("3 favourite:", core.library.stat(s2)["fav"], "| bar icon:", win.bar.fav.name)
eqd = dialogs.EqDialog(ctx, win); eqd.preset.setCurrentText("Rock"); pump(0.4)
H = engine.worker.eq.H
print("4 EQ Rock on:", core.settings["eq"]["on"], core.settings["eq"]["gains"][:3], "| filter not flat:",
      not np.allclose(np.abs(H[:, 0]), 1.0, atol=0.05))
core.settings.save(theme="black", accent="custom", customAccent="#7cfc00")
win.retheme("now"); pump(0.8)
print("5 theme:", ctx.pal.name, ctx.pal.accent, "| route:", win.route)
win.grab().save(os.path.join(out, "black-custom-now.png"))
win.go("songs"); pump(0.5)
win.grab().save(os.path.join(out, "black-custom-songs.png"))
engine.shutdown()
