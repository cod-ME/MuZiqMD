"""Plugins without a window: package checks, install, start, settings, events, songs from a source and
resolving them, a failing handler, a plugin that can't start, imports inside a plugin, a crash while
starting, removal. Uses the Hello test plugin (examples/plugins/hello).
usage: plugins_test.py"""
import json, os, shutil, sys, tempfile, zipfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtCore import QCoreApplication, QTimer
app = QCoreApplication([])
from muziqmd.core.app import Core
from muziqmd.plugins import package
from muziqmd.plugins.manager import PluginManager
from muziqmd.plugins.package import PluginError
from muziqmd.core import sources

tmp = tempfile.mkdtemp()
HELLO = os.path.join(tmp, "hello-1.0.0.muzplugin")
package.pack(os.path.join(HERE, "..", "..", "examples", "plugins", "hello"), HELLO)
core = Core(os.path.join(tmp, "cfg"), os.path.join(tmp, "data"))
core.load()
def ok(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c:
        sys.exit(1)

# --- bad files ---
def mk(name, files):
    p = os.path.join(tmp, name)
    with zipfile.ZipFile(p, "w") as z:
        for n, d in files.items():
            z.writestr(n, d)
    return p
cases = {
    "no manifest": mk("a.muzplugin", {"x.txt": "hi"}),
    "escape": mk("b.muzplugin", {"plugin.json": "{}", "../evil.py": "x"}),
    "bad id": mk("c.muzplugin", {"plugin.json": json.dumps({"id": "Bad Id", "name": "x", "version": "1", "desktop": "m.py"}), "m.py": ""}),
    "missing entry": mk("d.muzplugin", {"plugin.json": json.dumps({"id": "x.y", "name": "x", "version": "1", "desktop": "m.py"})}),
    "newer api": mk("e.muzplugin", {"plugin.json": json.dumps({"id": "x.y", "name": "x", "version": "1", "api": 2, "desktop": "m.py"}), "m.py": ""}),
    "newer app": mk("f.muzplugin", {"plugin.json": json.dumps({"id": "x.y", "name": "x", "version": "1", "app": "9.0", "desktop": "m.py"}), "m.py": ""}),
    "empty": mk("g.muzplugin", {"plugin.json": json.dumps({"id": "x.y", "name": "x", "version": "1"})}),
    "not zip": os.path.join(tmp, "h.muzplugin"),
}
open(cases["not zip"], "w").write("nope")
for what, path in cases.items():
    try:
        package.read_file(path, "3.0.0")
        ok(False, "rejected: " + what)
    except PluginError as e:
        ok(True, "rejected %s: %s" % (what, e))

# one folder inside the zip works too
inner = os.path.join(tmp, "inner.muzplugin")
with zipfile.ZipFile(HELLO) as src, zipfile.ZipFile(inner, "w") as z:
    for i in src.infolist():
        z.writestr("hello/" + i.filename, src.read(i))
ok(package.read_file(inner, "3.0.0")["id"] == "app.muziqmd.hello", "a plugin inside one folder in the zip")

# --- the real one ---
class Host:
    ctx = None
    def __init__(s): s.said = []
    def toast(s, t, ms=0): s.said.append(t)
    def in_gui(s, fn): fn()
    def run_bg(s, job): return core.pool.submit(job)
    def later(s, sec, fn, rep=False): return lambda: None
    def go(s, r): pass
    def add_theme(s, app, t): s.theme = t
    def plugin_gone(s, app): s.gone = app.id
host = Host()
mgr = PluginManager(core, "3.0.0", "desktop", host=host)
m = mgr.preview(HELLO)
ok(m["name"] == "Hello" and m["uses"] == ["playback", "interface", "notifications"], "preview reads the manifest")
m = mgr.install(HELLO)
ok("app.muziqmd.hello" in mgr.loaded, "installed and running")
ok(set(mgr.reg["source"]) == {"app.muziqmd.hello:tones"} and set(mgr.reg["page"]) == {"app.muziqmd.hello:main"}, "its source and page are registered")
ok(len(mgr.actions("song", [])) == 1 and len(mgr.actions("tools")) == 1, "its actions are there")
ok(getattr(host, "theme", {}).get("label") == "Hello Mint", "its look is added")
ok(mgr.setting("app.muziqmd.hello", "greeting") == "Hello", "a setting's default")

# source -> songs -> resolve
r = mgr.reg["source"]["app.muziqmd.hello:tones"]
tracks = r.browse()
songs = [mgr.make_song("app.muziqmd.hello", "tones", t) for t in tracks]
ok(len(songs) == 3 and songs[0].remote and songs[0].p.startswith("plugin:app.muziqmd.hello/tones/"), "songs from its source")
path = sources.resolve(songs[0].p)
ok(os.path.isfile(path) and path.endswith("tone-a.ogg"), "resolve gives the tone's file: " + path)
ok([t["title"] for t in r.search("in c")] == ["Sine in C"], "search")

# events and actions
app_ = mgr.loaded["app.muziqmd.hello"].app
mgr.emit("track", songs[1])
fn = mgr.actions("tools")[0][2]; fn()
ok(host.said and host.said[-1] == "Hello, silence!", "tools action toasts: %r" % host.said[-1:])
mgr.set_setting("app.muziqmd.hello", "style", "loud")
mgr.actions("song", [songs[1]])[0][2]()
ok(host.said[-1] == "HELLO, SINE IN C!", "song action uses its settings: %r" % host.said[-1])
mgr.set_setting("app.muziqmd.hello", "announce", True)
mgr.emit("track", songs[2])
ok(host.said[-1] == "HELLO, SINE IN E!", "announces new songs when turned on")
ok(app_.storage.get("said") == 3, "its storage counts: %s" % app_.storage.get("said"))

# an error in a handler is caught and noted
mgr.listen("app.muziqmd.hello", "queue", lambda: 1 / 0)
mgr.emit("queue")
ok(mgr.errors.get("app.muziqmd.hello") and "division" in mgr.errors["app.muziqmd.hello"][-1]["msg"], "a failing handler is noted, not fatal")

# background jobs: the result, or the error, comes back
import time
got = []
app_.run_bg(lambda: 6 * 7, done=got.append)
app_.run_bg(lambda: 1 / 0, error=lambda e: got.append(type(e).__name__))
end = time.time() + 3
while len(got) < 2 and time.time() < end:
    time.sleep(0.05)
ok(sorted(map(str, got)) == ["42", "ZeroDivisionError"], "background jobs report back: %s" % got)

# off: everything goes
mgr.set_on("app.muziqmd.hello", False)
ok(not mgr.reg["source"] and not mgr.reg["page"] and not mgr.reg["action"] and not mgr.listeners["track"], "off: everything it added is gone")
try:
    sources.resolve(songs[0].p); ok(False, "resolve when off")
except ValueError as e:
    ok("isn't on" in str(e), "resolve when off says so: %s" % e)
ok(not any(k.startswith("muzplugin_") for k in sys.modules), "its modules are forgotten")
mgr.set_on("app.muziqmd.hello", True)
ok("app.muziqmd.hello" in mgr.loaded and mgr.reg["source"], "on again")
ok(app_.storage.get("said") == 3, "storage kept")

# a plugin whose setup raises
bad = os.path.join(tmp, "bad"); os.makedirs(os.path.join(bad, "desktop"))
json.dump({"id": "test.bad", "name": "Bad", "version": "1.0", "desktop": "desktop/main.py"}, open(os.path.join(bad, "plugin.json"), "w"))
open(os.path.join(bad, "desktop", "main.py"), "w").write("def setup(app):\n    app.add_page('x', 'X', lambda a: None)\n    raise RuntimeError('boom')\n")
package.pack(bad, os.path.join(tmp, "bad.muzplugin"))
mgr.install(os.path.join(tmp, "bad.muzplugin"))
ok("test.bad" not in mgr.loaded and "boom" in mgr.problems.get("test.bad", "") and "test.bad:x" not in mgr.reg["page"], "a plugin that fails to start: not running, problem noted, its page gone")

# a plugin that imports its own helper module and has a lib/ folder
hp = os.path.join(tmp, "helper"); os.makedirs(os.path.join(hp, "desktop", "lib", "extpkg"))
json.dump({"id": "test.helper", "name": "Helper", "version": "1.0", "desktop": "desktop/main.py"}, open(os.path.join(hp, "plugin.json"), "w"))
open(os.path.join(hp, "desktop", "util.py"), "w").write("X = 41\n")
open(os.path.join(hp, "desktop", "lib", "extpkg", "__init__.py"), "w").write("Y = 1\n")
open(os.path.join(hp, "desktop", "main.py"), "w").write("from . import util\nimport extpkg\ndef setup(app):\n    app.answer = util.X + extpkg.Y\n")
package.pack(hp, os.path.join(tmp, "helper.muzplugin"))
mgr.install(os.path.join(tmp, "helper.muzplugin"))
ok(getattr(mgr.loaded["test.helper"].app, "answer", None) == 42, "relative imports and a lib/ folder work")

# crash while starting: the marker turns it off next time
open(mgr.marker, "w").write(json.dumps({"id": "app.muziqmd.hello"}))
mgr2 = PluginManager(core, "3.0.0", "desktop", host=Host())
mgr.unload_all()
mgr2.load_all()
ok("app.muziqmd.hello" not in mgr2.loaded and "turned off" in mgr2.notice and not mgr2.is_on("app.muziqmd.hello"), "after a crash while starting: turned off, with a notice")
mgr2.load_all(safe=True)

# remove
mgr2.remove("app.muziqmd.hello")
ok(not os.path.exists(os.path.join(mgr2.dir, "app.muziqmd.hello")) and "app.muziqmd.hello" not in mgr2.state(), "removed")
mgr2.unload_all()
core.close(wait=1)
shutil.rmtree(tmp, ignore_errors=True)
print("done")
