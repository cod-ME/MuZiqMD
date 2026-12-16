"""Auto-volume: when other apps make sound (a game, a video in the browser, a call or ringtone,
a notification) or someone talks to you, MuZiqMD turns itself down, then back up when they go
quiet. Settings → Playback → Automatic volume.

Other apps (each its own switch and threshold):
  Linux: PulseAudio or PipeWire (through its PulseAudio side) — the peak level of every other app's stream.
  Windows: the peak meters of the other audio sessions (WASAPI).
Someone talking: the microphone, measured while music plays and never recorded (audio/voice.py)."""
import os
import sys
import threading
import time

import numpy as np
from PySide6.QtCore import QObject, QTimer, Signal

THRESHOLD = 0.03     # peak level (0..1) that counts as "making sound" (about −30 dB): what the echo test uses
OTHER_DB = -30.0     # the default for Settings' "other apps count when louder than"
HOLD = 1.6           # seconds of quiet before the music comes back up
SUSTAIN = 2          # readings in a row (a tenth of a second each) before it counts: a click or a pop doesn't

# Apps that pass every sound on to the speakers (effects, loopbacks, virtual mixers): their stream
# carries MuZiqMD's own music, so they're never "another app making sound".
FORWARDERS = ("easyeffects", "easy effects", "pulseeffects", "jamesdsp", "loopback", "filter-chain",
              "noisetorch", "carla", "voicemeeter", "equalizer apo", "peace", "fxsound", "soundsource")


def is_forwarder(*names):
    low = " ".join(n for n in names if n).lower()
    return any(f in low for f in FORWARDERS)


class EchoGuard:
    """Spots a stream that is really MuZiqMD's own music coming back (through a sound-effects app,
    a loopback, a virtual mixer, or the microphone hearing the speakers), so the music doesn't turn
    itself down. It compares each stream's level with what MuZiqMD is playing, a few seconds at a
    time: a stream that rises and falls with the music, and goes quiet whenever the music stops, is
    an echo of it and is left out from then on."""
    N = 30          # about three seconds of readings
    MIN = 12        # (the pause test can answer after this many; the level test needs 20 while playing)

    DECIDE = 80     # a stream is judged during its first 8 s alongside our music, then left alone

    def __init__(self):
        self.hist = {}          # key -> list of (other, own)
        self.played = {}        # key -> readings taken while our music played
        self.echo = set()       # stream labels found to be echoes (for this run)
        self.echo_keys = set()
        self.clean = set()      # streams judged to be other apps

    def forget(self, keep):
        keep = set(keep)
        for d in (self.hist, self.played):
            for k in list(d):
                if k not in keep:
                    del d[k]
        self.echo_keys &= keep
        self.clean &= keep

    def is_echo(self, key, label, other, own):
        if key in self.echo_keys or (label and label in self.echo):
            self.echo_keys.add(key)
            return True
        if key in self.clean:
            return False
        h = self.hist.setdefault(key, [])
        h.append((other, own))
        if len(h) > self.N:
            del h[0]
        if own > 0.05:
            self.played[key] = self.played.get(key, 0) + 1
            if self.played[key] > self.DECIDE:     # it's had its chance: an app of its own
                self.clean.add(key)
                self.hist.pop(key, None)
                return False
        if len(h) < self.MIN or not self._echoes(h):
            return False
        self.echo_keys.add(key)
        if label:
            self.echo.add(label)
        return True

    @staticmethod
    def _echoes(h):
        xs = [a for a, _ in h]
        ys = [b for _, b in h]
        playing = [x for x, y in zip(xs, ys) if y > 0.05]
        silent = [x for x, y in zip(xs, ys) if y < 0.003]
        # quiet every time the music is, loud nearly every time it plays
        if len(playing) >= 5 and len(silent) >= 4 and max(silent) < THRESHOLD and \
                sum(1 for x in playing if x > THRESHOLD) >= 0.8 * len(playing):
            return True
        # or its level follows the music's ups and downs (allowing for it arriving up to 0.3 s late):
        # compared step to step, so two songs that both happen to get louder don't look alike
        if len(playing) < 20:
            return False
        dx = [b - a for a, b in zip(xs, xs[1:])]
        dy = [b - a for a, b in zip(ys, ys[1:])]
        best = 0.0
        for lag in range(4):
            a, b = dx[lag:], dy[:len(dy) - lag]
            n = len(a)
            if n < 8:
                break
            ma, mb = sum(a) / n, sum(b) / n
            sa = (sum((x - ma) ** 2 for x in a) / n) ** 0.5
            sb = (sum((y - mb) ** 2 for y in b) / n) ** 0.5
            if sa < 0.005 or sb < 0.01:
                continue
            best = max(best, sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (n * sa * sb))
        return best > 0.8


class _LinuxMeter:
    """Keeps a tiny peak-meter stream open on every other app's sound (25 readings a second),
    the same way pavucontrol draws its level bars."""
    name = "PulseAudio / PipeWire"

    def __init__(self):
        try:
            import pulsectl
        except ImportError:
            from .._vendor import pulsectl
        from .._vendor.pulsectl import _pulsectl as c
        self.c = c
        self.pulse = pulsectl.Pulse("MuZiqMD auto-volume")
        self.me = str(os.getpid())
        self.meters = {}        # key -> [stream, peak holder, callback, label]
        self.listed = 0.0
        self.names = {}

    def _open(self, key, source, stream_idx, label):
        c = self.c
        peak = [0.0]
        proplist = c.pa.proplist_from_string("application.id=org.PulseAudio.pavucontrol")
        ss = c.PA_SAMPLE_SPEC(format=c.PA_SAMPLE_FLOAT32NE, rate=25, channels=1)
        st = c.pa.stream_new_with_proplist(self.pulse._ctx, "MuZiqMD peak", c.byref(ss), None, proplist)
        c.pa.proplist_free(proplist)

        @c.PA_STREAM_REQUEST_CB_T
        def read_cb(s, bs, userdata):
            buff, n = c.c_void_p(), c.c_int(bs)
            c.pa.stream_peek(s, buff, c.byref(n))
            try:
                if buff and n.value >= 4:
                    peak[0] = max(peak[0], c.cast(buff, c.POINTER(c.c_float))[0])
            finally:
                if n.value:
                    c.pa.stream_drop(s)
        if stream_idx is not None:
            c.pa.stream_set_monitor_stream(st, stream_idx)
        c.pa.stream_set_read_callback(st, read_cb, None)
        try:
            c.pa.stream_connect_record(st, source.encode("utf-8") if source else None,
                                       c.PA_BUFFER_ATTR(fragsize=4, maxlength=2 ** 32 - 1),
                                       c.PA_STREAM_DONT_MOVE | c.PA_STREAM_PEAK_DETECT | c.PA_STREAM_ADJUST_LATENCY |
                                       c.PA_STREAM_DONT_INHIBIT_AUTO_SUSPEND)
        except c.pa.CallError:
            c.pa.stream_unref(st)
            return
        self.meters[key] = [st, peak, read_cb, label]

    def _close(self, key):
        m = self.meters.pop(key, None)
        if m is None:
            return
        try:
            self.c.pa.stream_disconnect(m[0])
        except self.c.pa.CallError:
            pass
        self.c.pa.stream_unref(m[0])

    def _relist(self, want_mic):
        p = self.pulse
        want = {}
        sinks = {s.index: s for s in p.sink_list()}
        for si in p.sink_input_list():
            pl = si.proplist or {}
            if pl.get("application.process.id") == self.me or si.corked or si.mute:
                continue
            app = pl.get("application.name") or ""
            if app.startswith("MuZiqMD") or "muziqmd" in (pl.get("application.process.binary") or "").lower():
                continue
            if is_forwarder(app, pl.get("application.id"), pl.get("media.name"), pl.get("node.name"),
                            pl.get("application.process.binary")):
                continue
            sink = sinks.get(si.sink)
            if sink is not None:
                want[("si", si.index)] = (sink.monitor_source_name, si.index,
                                          app or pl.get("media.name") or "an app")
        if want_mic:
            mons = {s.index for s in p.source_list() if s.monitor_of_sink != 0xffffffff}
            recording = False
            for so in p.source_output_list():
                pl = so.proplist or {}
                if pl.get("application.process.id") == self.me or so.source in mons:
                    continue
                if pl.get("application.id") == "org.PulseAudio.pavucontrol":
                    continue
                # sound-effects apps keep the microphone open all the time: that isn't someone recording
                if is_forwarder(pl.get("application.name"), pl.get("application.id"), pl.get("media.name"),
                                pl.get("node.name"), pl.get("application.process.binary")):
                    continue
                recording = True
            if recording:
                want[("mic", 0)] = (p.server_info().default_source_name, None, "microphone")
        for k in list(self.meters):
            if k not in want:
                self._close(k)
        for k, (src, idx, label) in want.items():
            if k not in self.meters:
                self._open(k, src, idx, label)

    def levels(self, want_mic):
        """[(key, label, level, is_mic)] for every stream being watched."""
        now = time.monotonic()
        if now - self.listed > 1.5:
            self.listed = now
            self._relist(want_mic)
        self.pulse._pulse_poll(0.1)
        out = []
        for k, m in self.meters.items():
            v = min(1.0, m[1][0])
            m[1][0] = 0.0
            out.append((k, m[3], v, k[0] == "mic"))
        return out

    def close(self):
        for k in list(self.meters):
            self._close(k)
        try:
            self.pulse.close()
        except Exception:  # noqa: BLE001
            pass


# ---- Windows: COM objects are let go of on the listening thread, never elsewhere ----
# comtypes releases a COM object when Python frees it, on whatever thread that happens. COM objects caught
# in reference cycles are freed by Python's garbage collector, which runs on whichever thread happens to set
# it off: the library scan, the waveform worker… Releasing them there crashed MuZiqMD on Windows (an access
# violation in comtypes' Release, a minute or two after starting, with automatic volume on). So on any other
# thread the object is kept, and the listening thread — where it was made — releases it a moment later.
_com_owner = None          # the listening thread, while COM is set up there
_com_epoch = 0             # one per time COM is set up; objects from an earlier one are never released
_com_later = []            # (epoch, object) let go of on other threads
_com_lock = threading.Lock()


def _guard_com_releases():
    try:
        from comtypes._post_coinit.unknwn import _compointer_base
    except ImportError:                       # older comtypes
        from comtypes import _compointer_base
    if getattr(_compointer_base, "_muziqmd_guard", False):
        return
    plain = _compointer_base.__del__

    def __del__(self):
        if threading.get_ident() == _com_owner:
            plain(self)
        elif self:                            # (a null pointer has nothing to release)
            with _com_lock:
                _com_later.append((_com_epoch, self))     # kept alive until the listening thread releases it
    _compointer_base.__del__ = __del__
    _compointer_base._muziqmd_guard = True


def _release_later_ones():
    """On the listening thread: release what other threads let go of (Python calls __del__ only once per
    object, so after this the object just goes away)."""
    if not _com_later:
        return 0
    with _com_lock:
        later = _com_later[:]
        del _com_later[:]
    n = 0
    for epoch, p in later:
        if epoch != _com_epoch:
            continue                          # its COM has been shut down: releasing it now would crash
        try:
            if p and not type(p)._com_shutting_down:
                p.Release()
                n += 1
            p.value = None                    # never released twice
        except Exception:  # noqa: BLE001
            pass
    return n


class _WindowsMeter:
    name = "Windows audio sessions"

    def __init__(self):
        # COM, free-threaded, in this (the listening) thread: everything below is made, used and let
        # go here. (comtypes would otherwise set this thread up single-threaded on import, and a COM
        # object released later from another thread — Python's garbage collector runs wherever it
        # happens to — can bring the whole app down.)
        if "comtypes" not in sys.modules:
            sys.coinit_flags = 0      # COINIT_MULTITHREADED, read by comtypes when it's imported
        import comtypes
        try:
            comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        except OSError:
            pass                      # already set up for this thread
        global _com_owner, _com_epoch
        _guard_com_releases()
        with _com_lock:
            _com_epoch += 1
            _com_owner = threading.get_ident()
        self.sessions = []
        from pycaw.pycaw import AudioUtilities, IAudioMeterInformation
        self.AU, self.IM = AudioUtilities, IAudioMeterInformation
        self.me = os.getpid()
        self._mic = None

    def _relist(self, want_mic):
        """Every app's audio session and its level meter, looked up every 2 s (listing them is the
        expensive part; reading a meter is cheap). Muted apps, apps turned all the way down in the
        volume mixer and sound-effects apps (which carry our own music) are left out."""
        out = []
        for s in self.AU.GetAllSessions():
            try:
                if s.ProcessId in (0, self.me):
                    continue
                try:
                    name = s.Process.name() if s.Process is not None else ""
                except Exception:  # noqa: BLE001
                    name = ""
                if name.lower().startswith("muziqmd") or is_forwarder(name):
                    continue
                try:
                    vol = s.SimpleAudioVolume
                    if vol.GetMute() or vol.GetMasterVolume() < 0.01:
                        continue
                except Exception:  # noqa: BLE001
                    pass
                meter = s._ctl.QueryInterface(self.IM)
                out.append((("s", s.ProcessId, name), meter, name or "an app"))
            except Exception:  # noqa: BLE001
                continue
        self.sessions = out
        self.recording = self._someone_recording() if want_mic else False
        self.listed = time.monotonic()

    def _someone_recording(self):
        """Is another app using the default microphone right now? (Its level only counts then; a
        microphone left open by nobody, or by a sound-effects app, is just the room.)"""
        try:
            from ctypes import POINTER, cast
            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import IAudioSessionControl2, IAudioSessionManager2
            dev = self.AU.GetMicrophone()
            if dev is None:
                return False
            mgr = cast(dev.Activate(IAudioSessionManager2._iid_, CLSCTX_ALL, None), POINTER(IAudioSessionManager2))
            en = mgr.GetSessionEnumerator()
            for i in range(en.GetCount()):
                ctl = en.GetSession(i).QueryInterface(IAudioSessionControl2)
                pid = ctl.GetProcessId()
                if ctl.GetState() != 1 or pid in (0, self.me):       # 1 = active
                    continue
                try:
                    import psutil
                    if is_forwarder(psutil.Process(pid).name()):
                        continue
                except Exception:  # noqa: BLE001
                    pass
                return True
        except Exception:  # noqa: BLE001
            return False
        return False

    def levels(self, want_mic):
        if time.monotonic() - getattr(self, "listed", 0) > 2.0:
            self._relist(want_mic)
            # the session list just replaced is garbage now: collect it here, on this thread, rather than
            # wherever the garbage collector next happens to run (the young generations only: quick)
            import gc
            gc.collect(1)
        _release_later_ones()
        out = []
        for key, meter, name in self.sessions:
            try:
                out.append((key, name, meter.GetPeakValue(), False))
            except Exception:  # noqa: BLE001
                continue
        if want_mic and getattr(self, "recording", False):
            try:
                if self._mic is None:
                    from ctypes import POINTER, cast
                    from comtypes import CLSCTX_ALL
                    dev = self.AU.GetMicrophone()
                    self._mic = cast(dev.Activate(self.IM._iid_, CLSCTX_ALL, None), POINTER(self.IM))
                out.append((("mic", 0), "microphone", self._mic.GetPeakValue(), True))
            except Exception:  # noqa: BLE001
                pass
        return out

    def close(self):
        # let go of every COM object here, in the thread that made them, then of COM itself
        global _com_owner, _com_epoch
        self.sessions = []
        self._mic = None
        import gc
        gc.collect()
        _release_later_ones()
        with _com_lock:
            _com_owner = None         # from now on nothing more is released (it would crash once COM is gone)
            _com_epoch += 1
            del _com_later[:]
        try:
            import comtypes
            comtypes.CoUninitialize()
        except Exception:  # noqa: BLE001
            pass


def make_meter():
    if sys.platform.startswith("win"):
        return _WindowsMeter()
    return _LinuxMeter()


def db(v):
    return 20.0 * __import__("math").log10(max(float(v), 1e-6))


class AutoDuck(QObject):
    """Other apps' sound (watched in a background thread) and voices near you (the microphone, in the
    window's thread): either eases the player's volume down, and back up when it's quiet again."""
    status = Signal(str)

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.thread = None
        self.stop_ev = threading.Event()
        self.other = 0.0          # loudest other app counted (peak, 0..1)
        self.other_seen = 0.0     # loudest other app, counted or not (for the meter in Settings)
        self.mic = 0.0
        self.who = []
        self.error = ""
        self.backend = ""
        self.last_loud = 0.0
        self.factor = 1.0
        self.guard = EchoGuard()
        self.ignored = []         # streams found to carry our own music (shown in Settings)
        self.voice = None         # audio.voice.VoiceListener while the voice switch is on
        self.calibrating = 0.0    # Settings is showing the meters until then: listen even when paused
        self.voice_idle_at = 0.0
        self.timer = QTimer(self)
        self.timer.setInterval(80)
        self.timer.timeout.connect(self._step)

    def settings(self):
        S = self.ctx.settings
        return (S.get("autoDuck") is True, S.get("duckVoice") is True,
                float(S.get("duckOtherDb") if S.get("duckOtherDb") is not None else OTHER_DB),
                float(S.get("duckVoiceDb") if S.get("duckVoiceDb") is not None else -45.0))

    def apply_settings(self):
        others, voice, _, vdb = self.settings()
        if others and self.thread is None:
            self.start()
        elif not others and self.thread is not None:
            self.stop()
        if voice and self.voice is None:
            from ..audio.voice import VoiceListener
            self.voice = VoiceListener(self._own_db, vdb)
        elif not voice and self.voice is not None:
            self.voice.stop()
            self.voice = None
        if self.voice is not None:
            self.voice.det.threshold = vdb
        self._hook()
        self._sync()

    def _hook(self):
        if not getattr(self, "_hooked", False):
            self.ctx.player.state_changed.connect(self._sync)
            self._hooked = True

    def start(self):
        # a stop signal of its own for each listening thread: turning it off and on again quickly
        # must not leave an old thread running beside the new one
        self.stop_ev = threading.Event()
        self.error = ""
        self.thread = threading.Thread(target=self._run, args=(self.stop_ev,), name="muziqmd-autoduck", daemon=True)
        self.thread.start()
        self._hook()
        self._sync()

    def calibrate(self, seconds=2.0):
        """Settings shows the meters: listen to the microphone now, even if nothing plays."""
        self.calibrating = time.monotonic() + seconds
        self._sync()

    def _sync(self, *a):
        """The microphone is only listened to while music plays (or Settings shows its meter), and the
        volume only needs easing while MuZiqMD plays (or is still ducked)."""
        playing = self.ctx.player.playing
        listening = self.voice is not None and (playing or time.monotonic() < self.calibrating)
        if self.voice is not None:
            if listening:
                self.voice_idle_at = 0.0
                if not self.voice.running and self.voice.start():
                    self.status.emit("Listening for voices through " + (self.voice.device or "the microphone"))
                elif self.voice.running and self.voice.check():
                    # the default microphone changed, or the one in use was unplugged
                    self.status.emit("Listening for voices through " + (self.voice.device or "the microphone"))
            elif self.voice.running:
                # paused: let go of the microphone after a few seconds (not at every pause)
                if not self.voice_idle_at:
                    self.voice_idle_at = time.monotonic() + 4.0
                elif time.monotonic() > self.voice_idle_at:
                    self.voice.stop()
                    self.voice_idle_at = 0.0
        busy = (self.thread is not None or self.voice is not None) and (
            playing or self.factor < 1.0 or listening or (self.voice is not None and self.voice.running))
        if busy:
            if not self.timer.isActive():      # (start() on a running timer starts its wait over)
                self.timer.start()
        elif self.timer.isActive():
            self.timer.stop()

    def stop(self):
        self.stop_ev.set()
        self.thread = None
        self.other = self.other_seen = 0.0
        if self.voice is None:
            self.timer.stop()
            self.factor = 1.0
            self.ctx.player.set_duck(1.0)

    def shutdown(self):
        self.stop_ev.set()
        if self.voice is not None:
            self.voice.stop()

    def voice_level(self):
        """(level dB, background dB, talking?) for the meter in Settings, or None."""
        v = self.voice
        if v is None or not v.running:
            return None
        return v.det.level, v.det.floor if v.det.floor is not None else -120.0, v.det.talking()

    def _run(self, stop_ev):
        try:
            meter = make_meter()
            self.backend = meter.name
        except Exception as e:  # noqa: BLE001
            self.error = "Can’t listen to other apps here: %s" % (e or type(e).__name__)
            self.status.emit(self.error)
            return
        self.status.emit("Listening to other apps through " + meter.name)
        streak = {}
        try:
            while not stop_ev.is_set():
                try:
                    streams = meter.levels(False)
                except Exception as e:  # noqa: BLE001
                    self.error = str(e)
                    streams = []
                    stop_ev.wait(1.0)
                own = self._own_level()
                limit = 10 ** (self.settings()[2] / 20.0)
                other = seen = 0.0
                who = []
                keys = []
                for key, label, v, is_mic in streams:
                    keys.append(key)
                    if self.guard.is_echo(key, label, v, own):
                        if label not in self.ignored:
                            self.ignored.append(label)
                        continue
                    seen = max(seen, v)
                    # it has to keep making sound for a moment (a click or a pop doesn't count)
                    loud = v > limit
                    streak[key] = streak.get(key, 0) + 1 if loud else 0
                    if streak[key] < SUSTAIN:
                        continue
                    other = max(other, v)
                    who.append(label)
                for k in list(streak):
                    if k not in keys:
                        del streak[k]
                self.guard.forget(keys)
                self.other, self.other_seen, self.who = other, seen, who
                # ten looks a second is quick enough to duck; while MuZiqMD is paused there's nothing to duck
                stop_ev.wait(0.1 if self.ctx.player.playing or time.monotonic() < self.calibrating else 0.6)
        finally:
            meter.close()

    def _tap(self, seconds):
        e = self.ctx.player.e
        if not e.snap.get("playing"):
            return None, 0
        R = e.tap.shape[0]
        end = e.tap_audible
        rate = e.snap.get("rate") or 48000
        n = min(int(rate * seconds), R)
        if end < n:
            return None, rate
        s0 = (end - n) % R
        seg = e.tap[s0:s0 + n] if s0 + n <= R else e.tap[np.arange(end - n, end) % R]
        return seg, rate

    def _own_level(self):
        """How loud MuZiqMD itself is right now (the peak of the last tenth of a second heard)."""
        try:
            seg, _ = self._tap(0.1)
            return float(abs(seg).max()) if seg is not None and len(seg) else 0.0
        except Exception:  # noqa: BLE001
            return 0.0

    def _own_db(self):
        """MuZiqMD's own music, as loud as the microphone would measure it (the voice band, dB), or None."""
        try:
            from ..audio.voice import band_db
            seg, rate = self._tap(0.064)
            if seg is None or not len(seg):
                return None
            return band_db(seg.mean(axis=1) if seg.ndim > 1 else seg, rate)
        except Exception:  # noqa: BLE001
            return None

    def _step(self):
        now = time.monotonic()
        self._sync()
        talking = self.voice is not None and self.voice.running and self.voice.det.talking(now)
        self.mic = 1.0 if talking else 0.0
        if self.other > 0.0 or talking:
            self.last_loud = now
        want = float(self.ctx.settings.get("duckLevel") or 0.35) if now - self.last_loud < HOLD else 1.0
        if not self.ctx.player.playing and self.factor >= 1.0:
            return
        # quick to duck (~0.3 s), gentle to come back (~1.5 s)
        rate = 0.25 if want < self.factor else 0.045
        self.factor += (want - self.factor) * rate
        if abs(want - self.factor) < 0.005:
            self.factor = want
        self.ctx.player.set_duck(self.factor)
