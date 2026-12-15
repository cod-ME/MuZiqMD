"""Screenshots of the window at different sizes, interface sizes and section layouts, plus the
dialogs, to check nothing overlaps or gets cut off.
usage: layout_shots.py CONFIG_DIR MUSIC_DIR OUT_DIR [theme] [scale]"""
import os
import shutil
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("MUZIQMD_AUDIO", "null")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from PySide6.QtCore import Qt, QTimer  # noqa: E402
from PySide6.QtGui import QColor, QPalette  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

cfg, music, out = sys.argv[1], sys.argv[2], sys.argv[3]
theme = sys.argv[4] if len(sys.argv) > 4 else "dark"
scale = sys.argv[5] if len(sys.argv) > 5 else "auto"
shutil.rmtree(cfg, ignore_errors=True)
os.makedirs(out, exist_ok=True)
app = QApplication(["muziqmd"])
# pretend the desktop uses a light Qt theme (qt6ct / Breeze light): it must not leak into our windows
light = QPalette()
for role, col in ((QPalette.ColorRole.Window, "#f4f4f4"), (QPalette.ColorRole.WindowText, "#ffffff"),
                  (QPalette.ColorRole.Base, "#ffffff"), (QPalette.ColorRole.Text, "#ffffff"),
                  (QPalette.ColorRole.Button, "#efefef"), (QPalette.ColorRole.ButtonText, "#ffffff")):
    light.setColor(role, QColor(col))
app.setPalette(light)
from muziqmd.gui.app import _load_fonts, apply_look  # noqa: E402
_load_fonts()
from muziqmd.audio.engine import AudioEngine  # noqa: E402
from muziqmd.audio.player import Player  # noqa: E402
from muziqmd.core.app import Core  # noqa: E402
from muziqmd.gui.art import ArtCache  # noqa: E402
from muziqmd.gui.ctx import Ctx  # noqa: E402
from muziqmd.gui.mainwindow import MainWindow  # noqa: E402
from muziqmd.gui.theme import Palette  # noqa: E402

core = Core(cfg, cfg + "-data", sync_server=False)
core.settings.save(roots=[music], theme=theme, scanOnStart=False, autoArt=False, autoLyrics=False, autoMoods=False,
                   window=None, uiScale=scale if scale == "auto" else float(scale))
core.load()
core.scan()
engine = AudioEngine()
player = Player(engine, core.library, core.state, core.settings, core.cfg)
ctx = Ctx(core, engine, player)
ctx.platform_hooks = None
ctx.pal = Palette(core.settings)
apply_look(app, ctx)
ctx.art = ArtCache(core.library, core.cfg)
songs = core.library.songs
core.state.save_playlist({"name": "Evening", "items": [s.key for s in songs[4:9]]})
core.state.save_smart({"name": "Jazz from the 90s", "q": "genre:jazz year:1990-1999"})
win = MainWindow(ctx)
win.resize(1400, 880)
win.show()
player.play_list(songs, 3, shuffle=False)
player.pause()


def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


def shot(name, w=None):
    pump(0.5)
    (w or win).grab().save(os.path.join(out, name + ".png"))


errors = []


def step(name, fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        errors.append((name, e))


win.go("songs")
for w, h in ((1400, 880), (1000, 720), (780, 640), (560, 760), (420, 700)):
    win.resize(w, h)
    pump(0.4)
    shot("win-%dx%d" % (w, h))
win.resize(1400, 880)
pump(0.4)
win.go("settings/look")
shot("settings-1400")
win.resize(520, 760)
pump(0.3)
shot("settings-520")
win.resize(1400, 880)
win.go("songs")

# the player dock: normal (its border locked), maximised, the controls dragged taller, dragged back down
vs, hs = win.vsplit, win.hsplit
P = win.ctx.player
P.play_list(songs, 2, shuffle=False)
pump(0.6)
shot("dock-normal")
tot = sum(vs.sizes())
before = vs.sizes()
step("locked", lambda: (vs.handle(1).mousePressEvent, None))
assert vs.handle(1).locked, "the dock's border should be locked"
step("bar-full", lambda: win.toggle_dock_max())
pump(0.4)
shot("bar-full")
ds = win.dock.split
step("bar-tall", lambda: ds.set_sizes([sum(ds.sizes()) - 420, 420]))
pump(0.4)
shot("bar-tall")
win.resize(560, 820)
pump(0.3)
shot("bar-full-narrow")
win.resize(1400, 880)
pump(0.3)
# drag the top of the maximised dock down to about its normal height: it snaps back
def drag_down():
    t = sum(vs.sizes())
    vs.setSizes([t - win.dock.normal_h() - 10, win.dock.normal_h() + 10])
    vs.released()
step("drag-down", drag_down)
pump(0.4)
assert not win.dock.big, "dragging the dock back down should make it normal again"
shot("dock-back")

# drag the sidebar past 85%: it fills the window, the page hides and leaves a tab
def drag_side():
    t = sum(hs.sizes())
    hs.drag_from = hs.sizes()
    hs.setSizes([int(t * 0.9), t - int(t * 0.9), 0])
    hs._moving(0, 1)
step("drag-side", drag_side)
shot("side-dragging")
step("release", hs.released)
shot("side-full")
step("restore", lambda: hs.show_pane(1))
shot("side-restored")
step("hide-bar", win.toggle_bar)
step("hide-side", win.toggle_sidebar)
shot("both-hidden")
step("show", lambda: (win.toggle_bar(), win.toggle_sidebar()))
win.go("now")
shot("now")
win.go("album/" + songs[3].albumKey)
shot("album-from-bar")


def dialog(name, make, sizes=((None, None), (420, 520))):
    def run():
        d = make()
        d.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, False)
        d.show()
        for w, h in sizes:
            if w:
                d.resize(w, h)
            pump(0.4)
            d.grab().save(os.path.join(out, "dlg-%s-%s.png" % (name, "%dx%d" % (w, h) if w else "default")))
        d.close()
    step(name, run)


from muziqmd.gui.dialogs import EqDialog, MetaEditor, ProfileEditor, SmartEditor  # noqa: E402
from muziqmd.gui.sidebar import ArrangeDialog  # noqa: E402
dialog("meta", lambda: MetaEditor(ctx, [songs[3]], win))
dialog("meta-many", lambda: MetaEditor(ctx, songs[:5], win), ((None, None),))
dialog("shuffle", lambda: ProfileEditor(ctx, None, win))
dialog("eq", lambda: EqDialog(ctx, win), ((None, None), (380, 340)))
dialog("smart", lambda: SmartEditor(ctx, None, win))
dialog("arrange", lambda: ArrangeDialog(ctx, win), ((None, None),))
print("layout ok" if not errors else errors)
engine.shutdown()
