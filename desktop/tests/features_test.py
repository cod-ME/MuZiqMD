"""New features end to end, headless: video files, audiobooks + resume, audio analysis and
SmartDJ tempo/melody/lyrics stations, live seeking helpers, visualiser data, auto-volume ramp,
adding folders, the sidebar order, the terminal-UI-independent bits.
usage: features_test.py WORKDIR"""
import os
import shutil
import sys
import time
import wave

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("MUZIQMD_AUDIO", "null")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np  # noqa: E402

work = sys.argv[1]
shutil.rmtree(work, ignore_errors=True)
music = os.path.join(work, "music")
books_dir = os.path.join(work, "books", "The Long Road")
os.makedirs(music)
os.makedirs(books_dir)
SR = 44100


def tone(path, bpm, root, secs=24):
    n = SR * secs
    t = np.arange(n) / SR
    x = np.zeros(n)
    beat = 60 / bpm
    for k in range(int(secs / beat)):
        i = int(k * beat * SR)
        env = np.exp(-np.arange(int(0.08 * SR)) / (0.015 * SR))
        seg = env * np.sin(2 * np.pi * 60 * np.arange(len(env)) / SR)
        x[i:i + len(seg)] += seg[:max(0, min(len(seg), n - i))]
    for semis in (0, 4, 7):
        x += 0.15 * np.sin(2 * np.pi * 220 * 2 ** ((root - 9 + semis) / 12) * t)
    x = (x / np.abs(x).max() * 0.7 * 32767).astype(np.int16)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(x.tobytes())


for i, (bpm, root) in enumerate([(120, 0), (121, 0), (90, 7), (174, 2), (119, 5), (60, 9)]):
    d = os.path.join(music, "Artist %d" % (i % 3), "Album %d" % i)
    os.makedirs(d, exist_ok=True)
    tone(os.path.join(d, "%02d - Track %d.wav" % (1, i)), bpm, root)
for i in range(3):
    tone(os.path.join(books_dir, "Chapter %02d.wav" % (i + 1)), 80, 0, secs=30)


def make_video(path):
    """A real little video (picture + sound), like a music video file."""
    import av
    c = av.open(path, "w")
    vs = c.add_stream("mpeg4", rate=10)
    vs.width, vs.height, vs.pix_fmt = 64, 48, "yuv420p"
    aus = c.add_stream("aac", rate=SR)
    aus.layout = "stereo"
    for f in range(30):
        img = np.full((48, 64, 3), f * 8 % 255, np.uint8)
        fr = av.VideoFrame.from_ndarray(img, format="rgb24")
        for p in vs.encode(fr):
            c.mux(p)
    t = np.arange(SR * 3) / SR
    a = (0.3 * np.sin(2 * np.pi * 330 * t)).astype(np.float32)
    a = np.stack([a, a])
    for k in range(0, a.shape[1], 1024):
        af = av.AudioFrame.from_ndarray(a[:, k:k + 1024].copy(), format="fltp", layout="stereo")
        af.sample_rate = SR
        for p in aus.encode(af):
            c.mux(p)
    for p in vs.encode():
        c.mux(p)
    for p in aus.encode():
        c.mux(p)
    c.close()


vid = os.path.join(music, "Videos", "Live at the Hall.mkv")
os.makedirs(os.path.dirname(vid))
make_video(vid)

from PySide6.QtWidgets import QApplication  # noqa: E402
app = QApplication(["muziqmd"])
from muziqmd.gui.app import _load_fonts, apply_look  # noqa: E402
_load_fonts()
from muziqmd.audio.engine import AudioEngine  # noqa: E402
from muziqmd.audio.player import Player  # noqa: E402
from muziqmd.core.app import Core  # noqa: E402
from muziqmd.gui.art import ArtCache  # noqa: E402
from muziqmd.gui.ctx import Ctx  # noqa: E402
from muziqmd.gui.mainwindow import MainWindow  # noqa: E402
from muziqmd.gui.theme import Palette  # noqa: E402

cfg = os.path.join(work, "cfg")
core = Core(cfg, os.path.join(work, "data"), sync_server=False)
core.settings.save(roots=[music, os.path.dirname(books_dir)], audiobookRoots=[os.path.dirname(books_dir)],
                   scanOnStart=False, autoArt=False, autoLyrics=False, autoMoods=False)
core.load()
core.scan()
L = core.library
ok = []


def check(name, cond, extra=""):
    ok.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + ((" — " + str(extra)) if extra else ""))


v = [s for s in L.all_songs if s.ext == "mkv"]
check("video file scanned", v and v[0].video, [(s.file, s.dur) for s in v])
check("audiobook chapters separated from songs", len(L.books) == 3 and not any(s.book for s in L.songs),
      (len(L.books), len(L.songs)))

engine = AudioEngine()
player = Player(engine, L, core.state, core.settings, core.cfg)
ctx = Ctx(core, engine, player)
ctx.platform_hooks = None
ctx.pal = Palette(core.settings)
apply_look(app, ctx)
ctx.art = ArtCache(L, core.cfg)
win = MainWindow(ctx)
win.resize(1300, 820)
win.show()


def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


# --- the video's sound plays
player.play_list(v, 0, shuffle=False)
pump(1.2)
check("video plays (position moves)", player.position > 0.3, round(player.position, 2))
# visualiser data from what's heard
spec = engine.spectrum(32)
check("visualiser sees the sound", float(spec.max()) > 0.2, round(float(spec.max()), 2))

# --- seek helpers: buttons / wheel / arrow keys use bar.seek_by
player.play_list(L.songs, 0, shuffle=False)
pump(0.6)
t0 = player.position
win.bar.seek_by(1)
pump(0.5)
check("seek forward button", player.position >= t0 + 8, (round(t0, 1), round(player.position, 1)))
win.bar.seek_by(-1)
pump(0.5)
check("seek back button", player.position < t0 + 6, round(player.position, 1))
win.bar.seek_by(2, wheel=True)
pump(0.4)
check("wheel on the seek bar steps 5 s", player.position > 8, round(player.position, 1))
# live scrubbing: moving the slider seeks before release
win.bar._scrub(500)
pump(0.3)
check("scrubbing seeks while dragging", abs(player.position - player.duration / 2) < 2.5,
      (round(player.position, 1), player.duration))
win.bar._seek_release()

# double-click the playing song toggles pause
win.go("songs")
pump(0.3)
page = win.stack.currentWidget()
table = page.findChild(type(page.table)) if hasattr(page, "table") else None
from muziqmd.gui.songtable import SongTable  # noqa: E402
table = win.stack.currentWidget().findChild(SongTable)
cur_row = next(i for i, r in enumerate(table.model_.rows) if r is player.current)
was = player.playing
table._play_row(cur_row)
pump(0.3)
check("double-click the playing song pauses", player.playing != was)
table._play_row(cur_row)
pump(0.2)

# --- audiobooks: resume where you left off
from muziqmd.gui import booksview  # noqa: E402
ch = booksview.books(L)[L.books[0].albumKey]
player.play_list(ch, 1, shuffle=False)
pump(0.4)
player.seek(12)
pump(0.6)
player._save_pod_position(final=True)
cur, t, frac = booksview.progress(ctx, ch)
check("book remembers chapter and second", cur is ch[1] and 10 <= t <= 14, (cur.file, t, round(frac, 2)))
player.play_list(L.songs, 0, shuffle=False)
pump(0.3)
booksview.play_book(ctx, ch)
pump(0.8)
check("Continue resumes the chapter", player.current is ch[1] and player.position >= 11, (player.current.file,
                                                                                          round(player.position, 1)))
win.go("books")
pump(0.3)
win.stack.currentWidget().grab().save(os.path.join(work, "books.png"))
win.go("book/" + ch[0].albumKey)
pump(0.3)
win.stack.currentWidget().grab().save(os.path.join(work, "book.png"))

# --- analysis + SmartDJ by tempo / melody
done, failed = core.analysis.run(L.songs, threads=2)
L.rehydrate()
check("analysed every song", done == len(L.songs) and failed <= 1, (done, failed))
byname = {s.file: s for s in L.songs}
s120 = byname["01 - Track 0.wav"]
check("BPM written for songs without a BPM tag", abs((s120.bpm or 0) - 120) <= 2, s120.bpm)
check("key shown", bool(s120.musicKey), s120.musicKey)
p = core.dj.profile([s120])
picks = core.dj.pick_similar([s120], 3, mode="tempo")
check("tempo station picks the 120/121/119 BPM songs first",
      picks and all(abs(core.dj._bpm(x) - 120) <= 3 or abs(core.dj._bpm(x) - 60) <= 2 for x in picks[:2]),
      [(x.file, core.dj._bpm(x)) for x in picks])
mel = core.dj.pick_similar([s120], 3, mode="melody")
check("melody station finds songs in a close key", bool(mel), [(x.file, core.analysis.get(x.key).get("key")) for x in mel])

# --- lyrics index + lyrics station
from muziqmd.core import lyrics as lyricsmod  # noqa: E402
texts = ["the ocean waves crash on the shore under the moon tonight, the sea is calling me home to the water",
         "waves of the ocean, salt water and the shore, the tide comes in under a silver moon by the sea",
         "money cars and diamonds, counting money in the club, diamonds on my wrist, cars outside",
         "the sea, the shore and the ocean breeze, moonlight on the water as the waves come in"]
for s, text in zip(L.songs[:4], texts):
    lyricsmod.save_manual(core.cfg, s, "\n".join(text.split(", ")) * 3)
n = core.lyrics_index.build(L.songs, core.settings)
lyr = core.dj.pick_similar([L.songs[0]], 2, mode="lyrics")
check("lyrics station finds songs about the same thing", n >= 4 and lyr and L.songs[2] not in lyr[:2],
      [x.file for x in lyr])

# --- auto-volume ramps the player down and back up
ctx.duck.other = 0.5
ctx.duck.last_loud = 0
for _ in range(25):
    ctx.duck._step()
low = player.duck
ctx.duck.other = 0.0
ctx.duck.last_loud = time.monotonic() - 5
for _ in range(120):
    ctx.duck._step()
check("auto-volume lowers then restores", low < 0.45 and player.duck > 0.95, (round(low, 2), round(player.duck, 2)))

# --- folders dropped on the window are added
extra = os.path.join(work, "more music", "Someone", "New Album")
os.makedirs(extra)
tone(os.path.join(extra, "01 - Fresh.wav"), 100, 4, secs=6)
ctx.add_roots([os.path.join(work, "more music")])
for _ in range(100):
    pump(0.1)
    if any(s.file == "01 - Fresh.wav" for s in L.songs):
        break
check("dropped folder added and scanned", any(s.file == "01 - Fresh.wav" for s in L.songs))

# --- sidebar order and hiding
win.sidebar.move("books", -1)
from muziqmd.gui.sidebar import nav_order  # noqa: E402
order = nav_order(core.settings)
check("sidebar section moved", order.index("books") < order.index("podcasts"), order)
win.sidebar.hide_section("dj")
check("sidebar section hidden", "dj" not in win.sidebar.nav, list(win.sidebar.nav))
win.sidebar.unhide_section("dj")

print("%d/%d passed" % (sum(ok), len(ok)))
engine.shutdown()
sys.exit(0 if all(ok) else 1)
