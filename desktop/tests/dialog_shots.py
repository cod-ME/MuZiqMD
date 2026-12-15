import os, sys, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen"); os.environ.setdefault("MUZIQMD_AUDIO", "null")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PySide6.QtCore import QTimer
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
cfg, out = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)
core = Core(cfg, cfg + "-data"); core.load()
engine = AudioEngine(); player = Player(engine, core.library, core.state, core.settings, core.cfg)
ctx = Ctx(core, engine, player); ctx.platform_hooks = None; ctx.pal = Palette(core.settings)
from muziqmd.gui.app import apply_look  # noqa: E402
apply_look(app, ctx); ctx.art = ArtCache(core.library, core.cfg)
win = MainWindow(ctx); win.resize(1400, 880); win.show()
def pump(t):
    e = time.time() + t
    while time.time() < e: app.processEvents(); time.sleep(0.02)
pump(0.5)
L = core.library
songs = [s for s in L.songs if s.album == "Glass Weather"]
for name, dlg in [("editor", lambda: dialogs.MetaEditor(ctx, [songs[0]], win)), ("editor-multi", lambda: dialogs.MetaEditor(ctx, songs, win)),
                  ("eq", lambda: dialogs.EqDialog(ctx, win)), ("profile", lambda: dialogs.ProfileEditor(ctx, None, win)),
                  ("smart", lambda: dialogs.SmartEditor(ctx, None, win)), ("peer", lambda: dialogs.AddPeerDialog(ctx, win))]:
    d = dlg(); d.show(); pump(1.4 if name == "peer" else 0.5)
    if name == "profile": d.do_preview(); pump(0.2)
    d.grab().save(os.path.join(out, "dlg-" + name + ".png")); d.close()
print("ok")
engine.shutdown()
