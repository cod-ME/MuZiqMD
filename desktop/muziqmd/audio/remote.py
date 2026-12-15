"""Playing on another device: an engine with the same commands and signals as the audio engine,
that sends the songs to an output (another MuZiqMD, a DLNA TV, a Chromecast) instead of the speakers.

The player keeps its queue and doesn't know the difference: when the song on the other device ends,
this engine starts the next one there (like the gapless hand-over of the real engine) and reports it.
Everything that talks to the network happens on one worker thread, in order.
"""
import os
import queue
import threading
import time

from PySide6.QtCore import QObject, Signal

from ..core.outputs import OutputError, PLAYING, LOADING, mime_for


class RemoteEngine(QObject):
    started = Signal(object)
    finished = Signal(object, float, bool, float)
    ended = Signal()
    failed = Signal(object, str)
    state_changed = Signal(bool)
    slept = Signal()
    device_changed = Signal(str)
    lost = Signal(str)                 # the output stopped answering: go back to this computer

    def __init__(self, output, link, art_for=None):
        super().__init__()
        self.out, self.link, self.art_for = output, link, art_for
        self.snap = {"playing": False, "pos": 0.0, "dur": 0.0, "id": None, "device": output.name, "rate": 0}
        self.lock = threading.Lock()
        self.cmds = queue.Queue()
        self.cur = None            # spec playing there
        self.nxt = None            # spec to start when it ends
        self.listened = 0.0
        self.last_pos = None
        self.misses = 0
        self.sleep_at = 0.0
        self.vol_pending = None
        self.closed = False
        self.thread = threading.Thread(target=self._run, daemon=True, name="muziqmd-remote")
        self.thread.start()

    # ---- the engine's commands ----
    def state(self):
        with self.lock:
            s = dict(self.snap)
        if s["playing"]:
            s["pos"] = min(s["dur"] or 1e9, s["pos"] + (time.monotonic() - s.get("at", time.monotonic())))
        return s

    def _set(self, **kw):
        with self.lock:
            self.snap.update(kw)
            self.snap["at"] = time.monotonic()

    def load(self, spec, play=True, start=0.0):
        self._set(id=spec["id"], pos=float(start or 0), dur=float(spec.get("dur") or 0), playing=bool(play))
        self.cmds.put(("load", spec, play, start))

    def set_next(self, spec, crossfade=0.0):
        self.nxt = spec

    def play(self):
        self._set(playing=True)
        self.cmds.put(("play",))

    def pause(self):
        self._set(playing=False, pos=self.state()["pos"])
        self.cmds.put(("pause",))

    def stop(self):
        self._set(playing=False)
        self.cmds.put(("stop",))

    def seek(self, t):
        self._set(pos=float(t))
        self.cmds.put(("seek", float(t)))

    def set_volume(self, v):
        # a dragged slider sends dozens: only the last one goes out
        first = self.vol_pending is None
        self.vol_pending = float(v)
        if first:
            self.cmds.put(("volume",))

    def set_eq(self, cfg):
        pass

    def set_speed(self, x):
        pass

    def sleep_fade(self, seconds):
        self.sleep_at = time.monotonic() + max(0.0, float(seconds))

    def cancel_sleep_fade(self):
        self.sleep_at = 0.0

    def shutdown(self, stop_there=True, wait=False):
        self.closed = True
        self.cmds.put(("quit", stop_there))
        if wait:
            self.thread.join(4)

    # ---- the worker ----
    def _meta(self, spec):
        m = dict(spec.get("meta") or {})
        m.setdefault("dur", spec.get("dur") or 0)
        return m

    def _url(self, spec):
        src = spec["src"]
        if src.startswith(("http://", "https://")):
            return src, mime_for(src.split("?")[0])
        tok = self.link.publish(path=src)
        return self.link.url_for(tok, self._host(), os.path.basename(src)), mime_for(src)

    def _art(self, spec, host):
        if not self.art_for:
            return None
        try:
            got = self.art_for(spec)
        except Exception:  # noqa: BLE001
            return None
        if not got:
            return None
        if isinstance(got, str):
            return got
        data, mime = got
        tok = self.link.publish(data=data, mime=mime)
        return self.link.url_for(tok, host, "cover.jpg")

    def _host(self):
        if hasattr(self.out, "d"):
            return self.out.d["location"].split("/")[2].split(":")[0]
        if hasattr(self.out, "info"):
            return self.out.info["host"]
        if hasattr(self.out, "peer"):
            return self.out.peer["host"]
        return "8.8.8.8"

    def _do_load(self, spec, play, start):
        if self.cur is not None and self.cur is not spec:
            self._finish(False)
        self.cur = spec
        self.listened, self.last_pos = 0.0, None
        url, mime = self._url(spec)
        meta = self._meta(spec)
        meta["mime"] = mime
        art = self._art(spec, self._host())
        if art:
            meta["art"] = art
        self.out.load(url, meta, start, play)
        self.started.emit(spec["id"])
        self.state_changed.emit(bool(play))

    def _finish(self, natural):
        cur = self.cur
        if cur is None:
            return
        self.finished.emit(cur["id"], float(self.listened), bool(natural), float(self.state()["pos"]))
        self.listened = 0.0

    def _ended(self):
        self._finish(True)
        nxt, self.nxt = self.nxt, None
        if nxt is not None:
            self._set(id=nxt["id"], pos=0.0, dur=float(nxt.get("dur") or 0), playing=True)
            self.cur = None
            try:
                self._do_load(nxt, True, 0.0)
            except (OutputError, OSError) as e:
                self.failed.emit(nxt["id"], str(e))
            return
        self.cur = None
        self._set(playing=False, pos=0.0)
        self.state_changed.emit(False)
        self.ended.emit()

    def _poll(self):
        st = self.out.status()
        self.misses = 0
        if st.get("gone"):
            # someone started their own music on that device
            self._set(playing=False)
            self.state_changed.emit(False)
            return
        playing = st["state"] in (PLAYING, LOADING)
        pos = st["pos"]
        if st["state"] == PLAYING and self.last_pos is not None:
            d = pos - self.last_pos
            if 0 < d < 5:
                self.listened += d
        self.last_pos = pos if st["state"] == PLAYING else self.last_pos
        was = self.state()["playing"]
        kw = {"playing": playing}
        if st["state"] != LOADING:
            kw["pos"] = pos
        if st.get("dur"):
            kw["dur"] = st["dur"]
        self._set(**kw)
        if st.get("ended"):
            self._ended()
            return
        if was != playing:
            self.state_changed.emit(playing)

    def _run(self):
        next_poll = 0.0
        while True:
            try:
                cmd = self.cmds.get(timeout=0.25)
            except queue.Empty:
                cmd = None
            try:
                if cmd is not None:
                    c = cmd[0]
                    if c == "quit":
                        if cmd[1]:
                            self._finish(False)
                            try:
                                self.out.stop()
                            except (OutputError, OSError):
                                pass
                        self.out.close()
                        return
                    if c == "load":
                        try:
                            self._do_load(cmd[1], cmd[2], cmd[3])
                        except (OutputError, OSError) as e:
                            self.failed.emit(cmd[1]["id"], str(e))
                    elif c == "play":
                        if self.cur is None:
                            continue
                        self.out.play()
                        self.state_changed.emit(True)
                    elif c == "pause":
                        self.out.pause()
                        self.state_changed.emit(False)
                    elif c == "stop":
                        self._finish(False)
                        self.cur = None
                        self.out.stop()
                    elif c == "seek":
                        self.out.seek(cmd[1])
                        self.last_pos = None
                    elif c == "volume":
                        v, self.vol_pending = self.vol_pending, None
                        if v is not None:
                            self.out.set_volume(v)
                    next_poll = min(next_poll, time.monotonic() + 0.6)
                    continue
                if self.sleep_at and time.monotonic() >= self.sleep_at:
                    self.sleep_at = 0.0
                    self._set(playing=False)
                    self.out.pause()
                    self.slept.emit()
                    self.state_changed.emit(False)
                if self.cur is not None and time.monotonic() >= next_poll:
                    next_poll = time.monotonic() + 1.0
                    self._poll()
            except (OutputError, OSError) as e:
                self.misses += 1
                if self.misses >= 4 and not self.closed:
                    self.misses = 0
                    self.lost.emit(str(e))
                next_poll = time.monotonic() + 1.5
