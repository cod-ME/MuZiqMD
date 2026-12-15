"""Open every page twice — once with every on/off setting switched on (and the auto-duck reporting an
error, the way it does on a computer it can't watch), once with all of them off — and fail on any
page that can't be built or any error raised while it's on screen.
usage: pages_test.py WORKDIR"""
import os
import shutil
import sys
import time
import traceback
import wave

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("MUZIQMD_AUDIO", "null")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np  # noqa: E402

work = sys.argv[1]
shutil.rmtree(work, ignore_errors=True)
music = os.path.join(work, "music")
SR = 22050
for i in range(6):
    d = os.path.join(music, "Artist %d" % (i % 3), "Album %d" % (i % 2))
    os.makedirs(d, exist_ok=True)
    x = (0.3 * np.sin(2 * np.pi * (220 + 40 * i) * np.arange(SR * 3) / SR) * 32767).astype(np.int16)
    with wave.open(os.path.join(d, "%02d - Song %d.wav" % (i + 1, i)), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(x.tobytes())

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication([])
from muziqmd.audio.engine import AudioEngine  # noqa: E402
from muziqmd.audio.player import Player  # noqa: E402
from muziqmd.core.app import Core  # noqa: E402
from muziqmd.core.settings import DEFAULTS  # noqa: E402
from muziqmd.gui.app import apply_look  # noqa: E402
from muziqmd.gui.art import ArtCache  # noqa: E402
from muziqmd.gui.ctx import Ctx  # noqa: E402
from muziqmd.gui.mainwindow import MainWindow  # noqa: E402
from muziqmd.gui.theme import Palette  # noqa: E402

errors = []
_hook = sys.excepthook


def hook(t, v, tb):
    errors.append("".join(traceback.format_exception(t, v, tb)))
    _hook(t, v, tb)


sys.excepthook = hook


def pump(s):
    end = time.time() + s
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


BOOLS = [k for k, v in DEFAULTS.items() if isinstance(v, bool)]

for run, on in (("all on", True), ("all off", False)):
    cfg, data = os.path.join(work, "cfg-" + run[-2:]), os.path.join(work, "data-" + run[-2:])
    core = Core(cfg, data, sync_server=False)
    core.load()
    core.settings["roots"] = [music]
    core.settings["scanOnStart"] = False
    for k in BOOLS:
        core.settings[k] = on
    core.settings["closeToTray"] = False
    core.scan(full=True)
    engine = AudioEngine(null_output=True)
    player = Player(engine, core.library, core.state, core.settings, core.cfg)
    ctx = Ctx(core, engine, player)
    ctx.platform_hooks = None
    ctx.pal = Palette(core.settings)
    apply_look(app, ctx)
    ctx.art = ArtCache(core.library, core.cfg)
    toasts = []
    win = MainWindow(ctx)
    real_toast = ctx.toast
    ctx.toast = lambda t, *a, **k: (toasts.append(str(t)), real_toast(t, *a, **k))
    win.resize(1400, 900)
    win.show()
    pump(0.4)
    if on:
        ctx.duck.error = "Can’t watch other apps’ sound here"
    songs = core.library.songs
    player.play_list(songs, 0, shuffle=False)
    pump(0.3)
    s = songs[0]
    routes = ["now", "songs", "browse", "dj", "podcasts", "books", "stats", "favs", "settings",
              "album/" + s.albumKey, "group/artist/" + s.artist, "group/genre/No genre", "folder/" + os.path.dirname(s.p)]
    for r in routes:
        n = len(errors)
        win.cache.pop(r, None)
        ctx.go(r)
        pump(0.25)
        bad = [t for t in toasts if "open that page" in t]
        if bad or len(errors) > n:
            print("FAIL", run, r, bad[-1:] or errors[-1][-400:])
        toasts.clear()
    # the bar: Up next pop-up, maximise, hide/show
    win.bar.show_up_next()
    pump(0.2)
    pop = getattr(ctx, "_upnext", None)
    ok_pop = pop is not None and pop.isVisible() and pop.table.model().rowCount() == len(player.up_next()) > 0
    print(run, "up next pop-up:", "ok" if ok_pop else "FAIL")
    pop.close()
    win.toggle_dock_max()
    pump(0.2)
    win.toggle_dock_max()
    pump(0.2)
    print(run, "player at normal size after maximise:", "ok" if win.vsplit.sizes()[1] > 0 and not win.dock.big else "FAIL")
    engine.shutdown()
    win.close()
    win.deleteLater()
    pump(0.2)

print("errors:", len(errors))
for e in errors:
    print(e)
print("PASS" if not errors else "FAIL")
