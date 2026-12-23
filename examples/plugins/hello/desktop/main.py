"""Hello, the MuZiqMD test plugin (the computer part). It touches every kind of thing a plugin can add,
so you can see each one work: a page, a song menu action, a tools button, settings, a look (in
plugin.json), a source with songs, events, a timer and its own storage."""
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

TONES = [
    {"id": "a", "title": "Sine in A", "file": "assets/tone-a.ogg"},
    {"id": "c", "title": "Sine in C", "file": "assets/tone-c.ogg"},
    {"id": "e", "title": "Sine in E", "file": "assets/tone-e.ogg"},
]


def setup(app):
    started = {"songs": 0}

    def say(text):
        style = app.settings.get("style", "plain")
        text = text.upper() if style == "loud" else (text.lower() + "…" if style == "quiet" else text)
        app.toast(text)
        app.storage.set("said", app.storage.get("said", 0) + 1)

    def hello(song=None):
        song = song or app.player.current()
        greeting = app.settings.get("greeting") or "Hello"
        say("%s, %s!" % (greeting, song.title if song else "silence"))

    # ---- a source: three test tones that come with the plugin ----
    def track(t):
        return {"id": t["id"], "title": t["title"], "artist": "Hello plugin", "album": "Test tones",
                "duration": 8, "file": t["file"]}

    app.add_source(
        id="tones", name="Hello tones", icon="note",
        browse=lambda: [track(t) for t in TONES],
        search=lambda text: [track(t) for t in TONES if text.lower() in t["title"].lower()],
        # asked just before a tone plays: where it is (a file inside the plugin, here)
        resolve=lambda t: app.path(*t["file"].split("/")),
    )

    # ---- a page of its own ----
    def build(app):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        now = QLabel()
        now.setObjectName("SubTitle")
        info = QLabel()
        info.setWordWrap(True)

        def refresh(*_):
            s = app.player.current()
            now.setText("Now: %s" % (("%s — %s" % (s.title, s.artist)) if s else "nothing"))
            info.setText("This is the Hello plugin's page. Songs started since it started: %d. "
                         "Hellos said, ever: %d." % (started["songs"], app.storage.get("said", 0)))
        refresh()
        off = app.on("track", refresh)
        w.destroyed.connect(lambda *_: off())
        row = QHBoxLayout()
        b = QPushButton("Say hello")
        b.setProperty("kind", "primary")
        b.clicked.connect(lambda: (hello(), refresh()))
        row.addWidget(b)
        t = QPushButton("Play the test tones")
        t.clicked.connect(lambda: app.player.play_songs([app.make_song(track(x), "tones") for x in TONES]))
        row.addWidget(t)
        row.addStretch(1)
        v.addWidget(now)
        v.addWidget(info)
        v.addLayout(row)
        return w
    app.add_page("main", "Hello", build, icon="plugin")

    # ---- actions: in the songs' menu, and a button in Settings → Plugins ----
    app.add_action("hello", "Say hello", lambda songs: [hello(s) for s in songs[:3]], where="song", icon="info")
    app.add_action("hello-tools", "Say hello", lambda: hello(), where="tools")

    # ---- events ----
    def on_track(song):
        if song is None:
            return
        started["songs"] += 1
        if app.settings.get("announce"):
            hello(song)
    app.on("track", on_track)
    app.on("ready", lambda: app.log("ready: MuZiqMD %s, %s" % (app.muziqmd, app.platform)))
    app.settings.on_change(lambda k, v: app.log("setting %s is now %r" % (k, v)))
    app.log("started (%s)" % app.platform)


def teardown(app):
    app.log("stopped")
