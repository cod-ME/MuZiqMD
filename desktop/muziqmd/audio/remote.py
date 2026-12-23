"""Playing on another device: an engine with the same commands and signals as the audio engine,
that sends the songs to an output (another MuZiqMD, a DLNA TV, a Chromecast) instead of the speakers.

The player keeps its queue and doesn't know the difference: when the song on the other device ends,
this engine starts the next one there (like the gapless hand-over of the real engine) and reports it.
Everything that talks to the network happens on one worker thread, in order.

Who's in charge, when this computer plays on another MuZiqMD: whoever acted last.
- Play, a new song or a seek here sends the song there (again), even if the other device has gone its
  own way since: it puts its own music aside and plays this.
- Choosing their own music over there takes the device back: it tells us at once ("left"), or we find
  out at the next check ("gone"). The music stops here too, keeping its place, and Play takes it back.
- The other device's play, pause, seek and volume act on the music together with ours (we follow it
  every second); its Next / Previous come here, because the queue is here.
- If it stops answering, the music comes back to this computer (lost).
"""
import base64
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
    away = Signal(str)                 # the other device went its own way (its own music): stopped, place kept
    notice = Signal(str)               # something to tell you about the other device

    def __init__(self, output, link, art_for=None, wave_for=None, marks_for=None):
        super().__init__()
        self.out, self.link, self.art_for, self.wave_for, self.marks_for = output, link, art_for, wave_for, marks_for
        self.snap = {"playing": False, "pos": 0.0, "dur": 0.0, "id": None, "device": output.name, "rate": 0,
                     "loading": False}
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
        self.parked = None         # the song we were playing there when it went its own way (Play sends it again)
        self.cur_url = None        # the address the other device plays it from
        self.claimed_at = 0.0      # when we last sent it a song (it may not have taken it in yet)
        self.told_blocked = False
        self.thread = threading.Thread(target=self._run, daemon=True, name="muziqmd-remote")
        self.thread.start()

    # ---- the engine's commands ----
    def state(self):
        with self.lock:
            s = dict(self.snap)
        # the position runs on between checks, but not while the other device is still loading the song:
        # the seek bar and its waveform would run ahead of what you hear, then jump back
        if s["playing"] and not s.get("loading"):
            s["pos"] = min(s["dur"] or 1e9, s["pos"] + (time.monotonic() - s.get("at", time.monotonic())))
        return s

    @property
    def is_away(self):
        """The other device is playing its own music now (we're stopped, keeping our place)."""
        return self.cur is None and self.parked is not None

    def _set(self, **kw):
        with self.lock:
            self.snap.update(kw)
            self.snap["at"] = time.monotonic()

    def load(self, spec, play=True, start=0.0):
        self._set(id=spec["id"], pos=float(start or 0), dur=float(spec.get("dur") or 0), playing=bool(play),
                  loading=bool(play))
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

    def go_away(self, why):
        """The other device told us it's playing its own music now."""
        self.cmds.put(("away", why))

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
        if self.marks_for:
            try:
                m.update(self.marks_for(spec) or {})     # its key, like and rating, shown (and changed) there
            except Exception:  # noqa: BLE001
                pass
        return m

    def push_marks(self, marks):
        """The playing song's like or rating changed here: show it on the other device too."""
        self.cmds.put(("marks", marks))

    def _url(self, spec):
        from ..core import sources
        src = sources.resolve(spec["src"])     # a plugin's song: ask the plugin where it is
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
        self.cur, self.parked = spec, None
        self.listened, self.last_pos = 0.0, None
        url, mime = self._url(spec)
        meta = self._meta(spec)
        meta["mime"] = mime
        art = self._art(spec, self._host())
        if art:
            meta["art"] = art
        self.claimed_at = time.monotonic()
        self.cur_url = url
        self.out.load(url, meta, start, play)
        self.started.emit(spec["id"])
        self.state_changed.emit(bool(play))
        if self.wave_for and hasattr(self.out, "send_wave"):
            threading.Thread(target=self._wave_job, args=(spec, url), daemon=True, name="muziqmd-remote-wave").start()

    def _wave_job(self, spec, url):
        """The song's waveform for the other device's seek bar (worked out here, where the file is; from
        the cache after the first time). It follows the song a moment later."""
        try:
            peaks = self.wave_for(spec)
        except Exception:  # noqa: BLE001 - no waveform, then
            peaks = None
        if peaks is None or self.closed:
            return
        data = bytes(int(max(0.0, min(1.0, float(v))) * 255) for v in peaks)
        self.cmds.put(("wave", spec["id"], url, base64.b64encode(data).decode("ascii")))

    def _go_away(self, why):
        if self.cur is None:
            return
        self._finish(False)
        self.parked, self.cur = self.cur, None
        self._set(playing=False, loading=False)
        self.state_changed.emit(False)
        self.away.emit(why)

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
            self._set(id=nxt["id"], pos=0.0, dur=float(nxt.get("dur") or 0), playing=True, loading=True)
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
            if time.monotonic() - self.claimed_at < 4:
                return               # it hasn't taken in the song we just sent
            # someone chose their own music on that device (or its app was restarted)
            self._go_away("%s is playing its own music now. Press Play to take it back." % self.out.name)
            return
        if st.get("blocked") and not self.told_blocked:
            self.notice.emit("%s can’t start playing while MuZiqMD isn’t open on it (an Android rule). "
                             "Open MuZiqMD there, or tap Play in its notification." % self.out.name)
        self.told_blocked = bool(st.get("blocked"))
        playing = st["state"] in (PLAYING, LOADING)
        pos = st["pos"]
        if st["state"] == PLAYING and self.last_pos is not None:
            d = pos - self.last_pos
            if 0 < d < 5:
                self.listened += d
        self.last_pos = pos if st["state"] == PLAYING else self.last_pos
        was = self.state()["playing"]
        kw = {"playing": playing, "loading": st["state"] == LOADING}
        if st["state"] != LOADING:
            kw["pos"] = pos
        else:
            kw["pos"] = self.state()["pos"]       # hold still where it is until the song gets going there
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
                            if self.parked is not None:
                                # it went its own way: Play sends our song again, from where we were
                                spec = self.parked
                                self._set(loading=True)
                                try:
                                    self._do_load(spec, True, self.state()["pos"])
                                except (OutputError, OSError) as e:
                                    self.failed.emit(spec["id"], str(e))
                            continue
                        if self.out.play() is False:
                            # it isn't playing for us any more and we hadn't heard yet: Play takes it back all the same
                            kept = self.listened
                            try:
                                self._do_load(self.cur, True, self.state()["pos"])
                            except (OutputError, OSError) as e:
                                self.failed.emit(self.cur["id"], str(e))
                            self.listened = kept
                            continue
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
                    elif c == "away":
                        self._go_away(cmd[1])
                    elif c == "marks":
                        song = (self.cur or {}).get("song")
                        if song is not None and song.key == cmd[1].get("key") and hasattr(self.out, "send_marks"):
                            try:
                                self.out.send_marks(self.cur_url, cmd[1])
                            except (OutputError, OSError):
                                pass
                        continue
                    elif c == "wave":
                        if self.cur is not None and self.cur["id"] == cmd[1]:
                            try:
                                self.out.send_wave(cmd[2], cmd[3])
                            except (OutputError, OSError):
                                pass         # just no waveform there
                        continue
                    next_poll = min(next_poll, time.monotonic() + 0.6)
                    continue
                if self.sleep_at and time.monotonic() >= self.sleep_at:
                    self.sleep_at = 0.0
                    self._set(playing=False)
                    self.out.pause()
                    self.slept.emit()
                    self.state_changed.emit(False)
                if self.cur is not None and time.monotonic() >= next_poll:
                    # while it loads, check more often: the bar starts moving when the music does
                    next_poll = time.monotonic() + (0.4 if self.snap.get("loading") else 1.0)
                    self._poll()
            except (OutputError, OSError) as e:
                self.misses += 1
                if self.misses >= 4 and not self.closed:
                    self.misses = 0
                    self.lost.emit(str(e))
                next_poll = time.monotonic() + 1.5
