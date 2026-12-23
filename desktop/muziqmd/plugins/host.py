"""Where plugins run: QtHost works wherever Qt's event loop runs (the window and the terminal player);
the window's own (gui.GuiHost) adds pages, looks and menus on top of it."""
from PySide6.QtCore import QObject, Qt, QTimer, Signal


class _Bridge(QObject):
    call = Signal(object)


class QtHost:
    def __init__(self, core, player=None, say=None):
        self.core, self.player = core, player
        self.say = say                      # fn(text) for toasts (the terminal player's status line)
        self.mgr = None
        self._bridge = _Bridge()
        self._bridge.call.connect(lambda fn: fn(), Qt.ConnectionType.QueuedConnection)
        self._timers = set()
        self._was_playing = None
        self._last_mark = None

    # ---- what every host does ----
    def attach(self, mgr):
        """Send MuZiqMD's events on to the plugins."""
        self.mgr = mgr
        p = self.player
        if p is not None:
            p.track_changed.connect(lambda: mgr.emit("track", p.current))
            p.state_changed.connect(self._playing)
            p.queue_changed.connect(lambda: mgr.emit("queue"))
            p.listened.connect(lambda s, secs, end: mgr.emit("listened", s, secs, end))
            self._pos = QTimer()
            self._pos.setInterval(1000)
            self._pos.timeout.connect(self._position)
            self._pos.start()
        self.core.library.on(lambda what: self.in_gui(lambda: mgr.emit("library")))
        self.core.state.on(lambda kind: self.in_gui(lambda: self._mark(kind)))

    def _playing(self):
        now = bool(self.player.playing)
        if now != self._was_playing:
            self._was_playing = now
            self.mgr.emit("playing", now)

    def _position(self):
        p = self.player
        if p.playing and self.mgr.listeners["position"]:
            self.mgr.emit("position", float(p.position or 0), float(p.duration or 0))

    def _mark(self, kind):
        if kind not in ("fav", "rate"):
            return
        e = getattr(self.core.state, "last", None)
        if not e or e.get("type") != kind or e is self._last_mark:
            return
        self._last_mark = e
        self.mgr.emit("like" if kind == "fav" else "rating", e.get("k"), e.get("v"))

    def toast(self, text, ms=3500):
        if self.say:
            self.in_gui(lambda: self.say(text))

    def in_gui(self, fn):
        self._bridge.call.emit(fn)

    def run_bg(self, job):
        return self.core.pool.submit(job)

    def later(self, seconds, fn, repeat=False):
        state = {"t": None, "stopped": False}

        def make():
            if state["stopped"]:
                return
            t = QTimer()
            t.setSingleShot(not repeat)
            t.setInterval(max(0, int(seconds * 1000)))

            def fire():
                if not repeat:
                    self._timers.discard(t)
                fn()
            t.timeout.connect(fire)
            t.start()
            state["t"] = t
            self._timers.add(t)

        def stop():
            state["stopped"] = True

            def kill():
                t = state["t"]
                if t is not None:
                    t.stop()
                    self._timers.discard(t)
            self.in_gui(kill)
        self.in_gui(make)
        return stop

    def go(self, route):
        pass

    def add_theme(self, app, theme):
        pass

    def plugin_gone(self, app):
        pass
