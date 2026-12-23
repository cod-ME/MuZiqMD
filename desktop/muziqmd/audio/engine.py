"""MuZiqMD audio engine.

  decode   FFmpeg through PyAV (gapless trimming of MP3 LAME/Xing and MP4 edit
           lists is done by FFmpeg itself), resampled to float32 stereo
  mix      numpy: sample-accurate hand-over to the next song (gapless), or an
           equal-power crossfade timed exactly from the end of the song
  EQ       10 bands as a linear-phase FIR applied with FFT overlap-save, so
           changes glide in without clicks; then preamp, volume, soft limiter
  output   Qt Multimedia QAudioSink in a dedicated thread (or a silent clock
           when there's no sound device, e.g. in tests)

All decoding and mixing happens on the audio thread. The GUI talks to it with
commands (a queue) and hears back through Qt signals at the moment a change is
actually audible.
"""
import collections
import math
import os
import queue
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction

import av
import numpy as np
from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal, Slot

from ..core import sources
from ..core.settings import EQ_FREQS

BLOCK = 4096          # frames per mix block (~85 ms: fewer, bigger steps in Python)
TAPS = 4097           # EQ filter length (odd: exact centre delay)
NFFT = 8192           # overlap-save FFT size (>= BLOCK + TAPS - 1)
DELAY = TAPS // 2     # latency the EQ adds (constant, also when flat)
TARGET_BUFFER = 0.3   # seconds queued in the sound card buffer
TICK_MS = 40          # how often the audio thread tops the buffer up while playing


def log(*a):
    if os.environ.get("MUZIQMD_DEBUG"):
        print("[audio]", *a, flush=True)


# ---------------- decoding ----------------
class Deck:
    """One song being decoded to float32 stereo at the output rate."""

    def __init__(self, spec, rate, start=0.0):
        self.spec = spec
        self.id = spec["id"]
        self.rate = rate
        self.speed = float(spec.get("speed") or 1.0)
        src = sources.resolve(spec["src"])     # a plugin's song: ask the plugin where it is
        remote = src.startswith(("http://", "https://"))
        opts = {"reconnect": "1", "reconnect_streamed": "1", "reconnect_delay_max": "5"} if remote else {}
        self.container = av.open(src, options=opts, timeout=(15, 30) if remote else None)
        if not self.container.streams.audio:
            raise ValueError("no audio in this file")
        self.stream = self.container.streams.audio[0]
        # one decoding thread: audio decodes far faster than it plays, and extra threads only add overhead
        d = 0.0
        if self.container.duration:
            d = self.container.duration / 1e6
        elif self.stream.duration and self.stream.time_base:
            d = float(self.stream.duration * self.stream.time_base)
        self.duration = d or float(spec.get("dur") or 0)
        self.start = 0.0
        self.buf = collections.deque()
        self.buffered = 0
        self.consumed = 0       # output frames handed to the mixer
        self.played = 0         # output frames written while this deck was the current song
        self.eof = False
        self.graph = None
        self._seek_to(start)

    def _make_filters(self):
        self.resampler = av.AudioResampler(format="flt", layout="stereo", rate=self.rate)
        self.graph = None
        if abs(self.speed - 1.0) > 0.01:
            g = av.filter.Graph()
            src = g.add_abuffer(format="flt", sample_rate=self.rate, layout="stereo", time_base=Fraction(1, self.rate))
            chain, left = [], self.speed
            while left > 2.0:  # atempo takes 0.5..2 per stage
                chain.append(2.0)
                left /= 2.0
            chain.append(left)
            prev = src
            for x in chain:
                f = g.add("atempo", "%.4f" % x)
                prev.link_to(f)
                prev = f
            sink = g.add("abuffersink")
            prev.link_to(sink)
            g.configure()
            self.graph = (g, src, sink)
            self._gpts = 0

    def _seek_to(self, t):
        t = max(0.0, float(t or 0))
        self.buf.clear()
        self.buffered = 0
        self.eof = False
        if t > 0.05:
            try:
                self.container.seek(int(t / self.stream.time_base), stream=self.stream, backward=True, any_frame=False)
            except av.error.FFmpegError:
                self.container.seek(int(t * 1e6), backward=True)
        elif self.start > 0 or self.consumed:
            self.container.seek(0, stream=self.stream)
        self.frames = self.container.decode(self.stream)
        self.drop_until = t
        self.start = t
        self.consumed = 0
        self._make_filters()

    def seek(self, t):
        self._seek_to(t)

    def position(self):
        return self.start + self.consumed * self.speed / self.rate

    def _push(self, arr):
        if arr is not None and len(arr):
            self.buf.append(arr)
            self.buffered += len(arr)

    def _out(self, frames):
        for fr in frames:
            a = fr.to_ndarray()
            a = a.reshape(-1, 2) if a.shape[0] == 1 else a.T
            if self.graph is None:
                self._push(np.ascontiguousarray(a, dtype=np.float32))
            else:
                g, src, sink = self.graph
                f = av.AudioFrame.from_ndarray(np.ascontiguousarray(a.reshape(1, -1), dtype=np.float32), format="flt",
                                               layout="stereo")
                f.sample_rate = self.rate
                f.pts = self._gpts
                f.time_base = Fraction(1, self.rate)
                self._gpts += len(a)
                g.push(f)
                self._pull_graph()

    def _pull_graph(self):
        g, src, sink = self.graph
        while True:
            try:
                o = g.pull()
            except (av.error.BlockingIOError, av.error.EOFError, BlockingIOError, EOFError):
                return
            a = o.to_ndarray()
            self._push(np.ascontiguousarray(a.reshape(-1, 2) if a.shape[0] == 1 else a.T, dtype=np.float32))

    def _decode_some(self):
        try:
            fr = next(self.frames)
        except StopIteration:
            self._finish()
            return
        except av.error.FFmpegError as e:
            log("decode error", self.id, e)
            self._finish()
            return
        if self.drop_until and fr.pts is not None and fr.time_base:
            t0 = float(fr.pts * fr.time_base)
            t1 = t0 + fr.samples / (fr.sample_rate or 44100)
            if t1 <= self.drop_until:
                return
            if t0 < self.drop_until:
                skip = int((self.drop_until - t0) * self.rate)
                self.drop_until = 0
                before = self.buffered
                self._out(self.resampler.resample(fr))
                self._trim_front(min(skip, self.buffered - before))
                return
            self.drop_until = 0
        self._out(self.resampler.resample(fr))

    def _trim_front(self, n):
        while n > 0 and self.buf:
            a = self.buf[0]
            if len(a) <= n:
                self.buf.popleft()
                self.buffered -= len(a)
                n -= len(a)
            else:
                self.buf[0] = a[n:]
                self.buffered -= n
                n = 0

    def _finish(self):
        if self.eof:
            return
        try:
            self._out(self.resampler.resample(None))
        except (av.error.FFmpegError, ValueError):
            pass
        if self.graph is not None:
            try:
                self.graph[0].push(None)
                self._pull_graph()
            except (av.error.FFmpegError, ValueError):
                pass
        self.eof = True

    def fill(self, frames):
        while self.buffered < frames and not self.eof:
            self._decode_some()

    def read(self, n):
        self.fill(n)
        parts, got = [], 0
        while got < n and self.buf:
            a = self.buf[0]
            take = min(len(a), n - got)
            parts.append(a[:take])
            if take == len(a):
                self.buf.popleft()
            else:
                self.buf[0] = a[take:]
            got += take
        self.buffered -= got
        self.consumed += got
        if not parts:
            return np.zeros((0, 2), np.float32)
        return parts[0] if len(parts) == 1 else np.concatenate(parts)

    def close(self):
        try:
            self.container.close()
        except Exception:  # noqa: BLE001
            pass


# ---------------- EQ ----------------
class Equalizer:
    def __init__(self, rate):
        self.rate = rate
        self.hist = np.zeros((NFFT, 2), np.float32)
        self.H = self._design(None)
        self.H_new = None
        self.flat = True          # off, or every slider at 0: just delay the sound (no FFTs)
        self.flat_new = None

    @staticmethod
    def _is_flat(cfg):
        if not cfg or not cfg.get("on"):
            return True
        return not any(float(x or 0) for x in (cfg.get("gains") or [])) and not float(cfg.get("preamp") or 0)

    def _design(self, cfg):
        freqs = np.fft.rfftfreq(NFFT, 1 / self.rate)
        if cfg and cfg.get("on"):
            gains = [float(x or 0) for x in (cfg.get("gains") or [0] * 10)][:10]
            pre = float(cfg.get("preamp") or 0)
            lf = np.log2(np.maximum(freqs, 1.0))
            db = np.interp(lf, np.log2(EQ_FREQS), gains) + pre
            mag = 10 ** (db / 20)
            h = np.fft.irfft(mag, NFFT)              # zero-phase prototype
            h = np.roll(h, DELAY)[:TAPS]             # centre it, then truncate
            h *= np.hanning(TAPS)
        else:
            h = np.zeros(TAPS)
            h[DELAY] = 1.0
        hp = np.zeros(NFFT)
        hp[:TAPS] = h
        return np.fft.rfft(hp, axis=0).astype(np.complex64)[:, None]

    def set(self, cfg):
        self.H_new = self._design(cfg)
        self.flat_new = self._is_flat(cfg)

    def process(self, x):
        n = len(x)
        self.hist[:-n] = self.hist[n:]
        self.hist[-n:] = x
        if self.flat and self.H_new is None:
            # the same DELAY the filter adds, without filtering
            return self.hist[NFFT - n - DELAY:NFFT - DELAY].copy()
        X = np.fft.rfft(self.hist, axis=0)
        y = np.fft.irfft(X * self.H, NFFT, axis=0)[-n:]
        if self.H_new is not None:  # glide to the new curve over one block
            y2 = np.fft.irfft(X * self.H_new, NFFT, axis=0)[-n:]
            ramp = np.linspace(0, 1, n, dtype=np.float32)[:, None]
            y = y * (1 - ramp) + y2 * ramp
            self.H, self.H_new = self.H_new, None
            self.flat, self.flat_new = bool(self.flat_new), None
        return y.astype(np.float32)

    def reset(self):
        self.hist[:] = 0


# ---------------- outputs ----------------
class NullOutput:
    """No sound device: consume audio at real-time speed (keeps positions and timing right)."""

    def __init__(self, rate):
        self.rate = rate
        self.queued = 0.0
        self.last = time.monotonic()
        self.suspended = False
        self.name = "No sound device"
        self.dev_id = b""
        self.capture = [] if os.environ.get("MUZIQMD_CAPTURE") else None

    def _drain(self):
        now = time.monotonic()
        if not self.suspended:
            self.queued = max(0.0, self.queued - (now - self.last) * self.rate)
        self.last = now

    def free(self):
        self._drain()
        return max(0, int(TARGET_BUFFER * self.rate - self.queued))

    def buffered(self):
        self._drain()
        return int(self.queued)

    def write(self, arr):
        self._drain()
        self.queued += len(arr)
        if self.capture is not None:
            self.capture.append(arr.copy())

    def suspend(self):
        self._drain()
        self.suspended = True

    def resume(self):
        self._drain()
        self.suspended = False

    def reset(self):
        self.queued = 0.0
        self.last = time.monotonic()

    def broken(self):
        return False

    def close(self):
        pass


class QtOutput:
    def __init__(self, rate=None):
        from PySide6.QtMultimedia import QAudio, QAudioFormat, QAudioSink, QMediaDevices
        self.QAudio = QAudio
        dev = QMediaDevices.defaultAudioOutput()
        if dev.isNull():
            raise RuntimeError("no sound device")
        self.dev_id = bytes(dev.id().data())
        pref = dev.preferredFormat().sampleRate()
        self.rate = rate or (pref if pref in (44100, 48000, 88200, 96000) else 48000)
        fmt = QAudioFormat()
        fmt.setSampleRate(self.rate)
        fmt.setChannelCount(2)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Float)
        if not dev.isFormatSupported(fmt):
            self.rate = 48000
            fmt.setSampleRate(self.rate)
        self.name = dev.description()
        self.sink = QAudioSink(dev, fmt)
        self.sink.setBufferSize(int(self.rate * (TARGET_BUFFER + 0.1)) * 8)
        self.io = self.sink.start()
        self.suspended = False

    def free(self):
        return max(0, min(self.sink.bytesFree() // 8, int(TARGET_BUFFER * self.rate) - self.buffered()))

    def buffered(self):
        return max(0, (self.sink.bufferSize() - self.sink.bytesFree()) // 8)

    def write(self, arr):
        self.io.write(arr.astype(np.float32).tobytes())

    def suspend(self):
        self.sink.suspend()
        self.suspended = True

    def resume(self):
        self.sink.resume()
        self.suspended = False

    def reset(self):
        self.sink.reset()
        self.io = self.sink.start()
        if self.suspended:
            self.sink.suspend()

    def broken(self):
        st = self.sink.state()
        return st == self.QAudio.State.StoppedState and self.sink.error() != self.QAudio.Error.NoError

    def close(self):
        try:
            self.sink.stop()
        except RuntimeError:
            pass


# ---------------- the engine ----------------
class AudioEngine(QObject):
    """Commands from any thread; signals arrive on the GUI thread when the change is audible."""
    started = Signal(object)            # spec id that became the current song (audible)
    finished = Signal(object, float, bool, float)  # spec id, seconds listened, ended naturally, where it stopped
    ended = Signal()                     # current song ended with nothing after it
    failed = Signal(object, str)         # spec id, message
    state_changed = Signal(bool)         # playing?
    slept = Signal()                     # the sleep fade-out finished and playback paused
    device_changed = Signal(str)
    _wake = Signal()                     # a command is waiting: the audio thread may be asleep

    def __init__(self, null_output=False):
        super().__init__()
        self.cmds = queue.Queue()
        self.null_output = null_output or os.environ.get("MUZIQMD_AUDIO") == "null"
        self.snap = {"playing": False, "pos": 0.0, "dur": 0.0, "id": None, "device": "", "rate": 48000}
        self.snap_lock = threading.Lock()
        # what's been sent to the speakers lately, for the visualiser (ring buffer, stereo)
        self.tap = np.zeros((32768, 2), dtype=np.float32)
        self.tap_pos = 0        # frames written into the ring so far
        self.tap_audible = 0    # ring position being heard right now
        self._viz_prev = None
        self.thread = QThread()
        self.thread.setObjectName("muziqmd-audio")
        self.worker = _Worker(self)
        self.worker.moveToThread(self.thread)
        self._wake.connect(self.worker.wake)
        self.thread.started.connect(self.worker.run)
        self.thread.start(QThread.Priority.HighPriority)

    # ---- commands (thread-safe) ----
    def load(self, spec, play=True, start=0.0):
        with self.snap_lock:
            self.snap.update(id=spec["id"], pos=float(start), dur=float(spec.get("dur") or 0), moving=True)
        self.cmds.put(("load", spec, play, start))
        self._wake.emit()

    def set_next(self, spec, crossfade=0.0):
        self.cmds.put(("next", spec, crossfade))
        self._wake.emit()

    def play(self):
        self.cmds.put(("play",))
        self._wake.emit()

    def pause(self):
        self.cmds.put(("pause",))
        self._wake.emit()

    def stop(self):
        self.cmds.put(("stop",))
        self._wake.emit()

    def seek(self, t):
        # the position reads as the new one straight away, so several quick seeks (the mouse wheel,
        # a held button) each start from where the last one went instead of from a stale position
        with self.snap_lock:
            self.snap["pos"] = float(t)
            self.snap["moving"] = True
        self.cmds.put(("seek", float(t)))
        self._wake.emit()

    def set_volume(self, v):
        self.cmds.put(("volume", float(v)))
        self._wake.emit()

    def set_eq(self, cfg):
        self.cmds.put(("eq", dict(cfg or {})))
        self._wake.emit()

    def set_speed(self, x):
        self.cmds.put(("speed", float(x)))
        self._wake.emit()

    def sleep_fade(self, seconds):
        """Fade out over `seconds`, then pause (sleep timer)."""
        self.cmds.put(("sleepfade", float(seconds)))
        self._wake.emit()

    def cancel_sleep_fade(self):
        self.cmds.put(("sleepfade", 0.0))
        self._wake.emit()

    def shutdown(self):
        self.stopped = threading.Event()
        self.cmds.put(("quit",))
        self._wake.emit()
        self.stopped.wait(1.5)
        self.thread.quit()
        self.thread.wait(2000)

    # ---- visualiser ----
    def spectrum(self, bands=48, n=2048, smooth=True):
        """Loudness of `bands` frequency bands (0..1, log-spaced 35 Hz–16 kHz) of what you hear now,
        smoothed so bars rise fast and fall gently."""
        R = self.tap.shape[0]
        end = self.tap_audible
        rate = self.snap.get("rate") or 48000
        if end < n or not self.snap.get("playing"):
            x = None
        elif getattr(self, "_fft_key", None) == (end, n, rate):
            x = True            # this frame's spectrum is already worked out
        else:
            s0 = (end - n) % R
            x = self.tap[s0:s0 + n].mean(axis=1) if s0 + n <= R else self.tap[np.arange(end - n, end) % R].mean(axis=1)
        if x is None:
            out = np.zeros(bands, dtype=np.float32)
        else:
            # one FFT per frame of sound, shared by every visualiser on screen (the bar's strip and the
            # big one on Now playing ask for the same moment)
            key = (end, n, rate)
            if getattr(self, "_fft_key", None) == key:
                mag = self._fft_mag
            else:
                w = getattr(self, "_hann", None)
                if w is None or len(w) != n:
                    w = self._hann = np.hanning(n).astype(np.float32)
                mag = np.abs(np.fft.rfft(x * w)) / (n / 4)
                self._fft_key, self._fft_mag = key, mag
            bk = (bands, n, rate)
            if getattr(self, "_band_key", None) != bk:
                freqs = np.fft.rfftfreq(n, 1 / rate)
                edges = np.geomspace(35, min(16000, rate / 2 - 1), bands + 1)
                lo = np.searchsorted(freqs, edges[:-1])
                hi = np.maximum(lo + 1, np.searchsorted(freqs, edges[1:]))
                lo = np.minimum(lo, len(mag) - 1)
                self._band_key, self._bands = bk, (lo, hi)
            lo, hi = self._bands
            peaks = np.maximum.reduceat(mag, lo)   # max from each band's first bin to the next band's first
            # reduceat runs to the next start; bands narrower than one bin just take their own bin
            out = np.where(hi - lo <= 1, mag[lo], peaks).astype(np.float32)
            vol = max(0.05, float(self.snap.get("vol") or 1.0))
            out = np.clip((20 * np.log10(out / vol + 1e-6) + 62) / 62, 0, 1)
        if not smooth:
            return out
        prev = self._viz_prev
        if prev is not None and len(prev) == bands:
            out = np.where(out > prev, out, prev * 0.86 + out * 0.14)
        self._viz_prev = out
        return out

    def waveform(self, n=1024):
        """The last n samples you heard (mono), for the oscilloscope style."""
        R = self.tap.shape[0]
        end = self.tap_audible
        if end < n or not self.snap.get("playing"):
            return np.zeros(n, dtype=np.float32)
        vol = max(0.05, float(self.snap.get("vol") or 1.0))
        return self.tap[np.arange(end - n, end) % R].mean(axis=1) / vol

    # ---- state for the GUI (thread-safe snapshot) ----
    def state(self):
        with self.snap_lock:
            return dict(self.snap)

    @property
    def playing(self):
        return self.state()["playing"]

    @property
    def position(self):
        return self.state()["pos"]


class _Worker(QObject):
    def __init__(self, engine):
        super().__init__()
        self.e = engine
        self.pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="muziqmd-open")

    @Slot()
    def run(self):
        self.out = None
        self._open_output()
        self.cur = None            # Deck (current song for position purposes)
        self.cur_pending = None    # (spec, future, play, start) while opening
        self.nxt = None            # Deck prepared for after the current one
        self.nxt_spec = None
        self.nxt_future = None
        self.crossfade = 0.0
        self.xf = None             # active crossfade: dict(old=Deck, left=frames, total=frames)
        self.playing = False
        self.volume = 1.0
        self.gain = 1.0            # smoothed master gain actually applied
        self.sleep = None          # dict(start, length, from)
        self.sleep_gain = 1.0
        self.limit_gain = 1.0
        self.written = 0           # output frames written
        self.marks = collections.deque(maxlen=512)   # (frame, deck, deck_pos, speed)
        self.events = collections.deque()            # (frame, kind, payload)
        self.fade_in = 0
        self.eq = Equalizer(self.rate)
        self.eq_cfg = None
        self.reload = None         # (song id, seconds heard) when a song is re-opened for a new device
        # The audio thread only runs while there's something to do: every 25 ms while playing (the sound
        # card holds 0.25 s, so this is plenty; and over 20 ms, so Windows doesn't switch the whole
        # system to 1 ms timer precision), and not at all when idle (a command wakes it).
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.CoarseTimer)
        self.timer.setInterval(TICK_MS)
        self.timer.timeout.connect(self.tick)
        self.dev_dirty = False
        try:
            from PySide6.QtMultimedia import QMediaDevices
            if not self.e.null_output:
                self.mdev = QMediaDevices(self)       # tells us when outputs (or the default) change
                self.mdev.audioOutputsChanged.connect(self._devices_changed)
        except Exception:  # noqa: BLE001
            self.mdev = None
        self.timer.start()

    @Slot()
    def wake(self):
        if not self.timer.isActive():
            self.tick()

    @Slot()
    def _devices_changed(self):
        self.dev_dirty = True
        self.dev_check = 0
        if self.playing and not self.timer.isActive():
            self.timer.start()

    def _busy(self):
        """Anything that needs the loop: playing, a song opening, events to fire, a fade, a command."""
        if getattr(self, "quitting", False):
            return False
        return (self.playing or self.cur_pending is not None or self.nxt_future is not None
                or not self.e.cmds.empty() or bool(self.e.snap.get("moving")))

    # ---- the sound device: always the system's default, following it when it changes ----
    def _make_output(self, rate=None):
        """A sink on the system's current default output (or None when there's no sound device)."""
        if self.e.null_output:
            return None
        try:
            return QtOutput(rate)
        except Exception as ex:  # noqa: BLE001
            log("no sound output:", ex)
            return None

    def _default_device_id(self):
        """Which output the system is using as its default right now (b"" for none)."""
        if self.e.null_output:
            return b""
        from PySide6.QtMultimedia import QMediaDevices
        dev = QMediaDevices.defaultAudioOutput()
        return b"" if dev.isNull() else bytes(dev.id().data())

    def _open_output(self):
        self.out = self._make_output() or NullOutput(48000)
        self.rate = self.out.rate
        self.dev_check = time.monotonic() + 1.0
        self._announce_device()

    def _announce_device(self):
        with self.e.snap_lock:
            self.e.snap["device"] = self.out.name
            self.e.snap["rate"] = self.rate
        self.e.device_changed.emit(self.out.name)

    def _check_device(self):
        """Once a second: has the system's default output changed (headphones plugged in, a Bluetooth
        speaker connected, a different default picked in the sound settings)? Then move to it."""
        now = time.monotonic()
        if now < self.dev_check or not self.playing:
            return
        self.dev_check = now + 3.0      # and straight away when the system says the outputs changed
        self.dev_dirty = False
        try:
            want = self._default_device_id()
        except Exception:  # noqa: BLE001
            return
        if want == getattr(self.out, "dev_id", b"") and not self.out.broken():
            return
        if self.xf is not None or self.events:
            return      # in the middle of a crossfade or a song change: try again in a second
        self._switch_output()

    def _switch_output(self):
        """Carry on, from what you were hearing, on the system's default output."""
        heard = self._audible_pos(self.cur) if self.cur is not None else -1.0
        old = self.out
        try:
            self._drop_output()
        except Exception:  # noqa: BLE001
            pass
        try:
            old.close()
        except Exception:  # noqa: BLE001
            pass
        new = self._make_output(self.rate) or NullOutput(self.rate)
        if new.rate != self.rate:
            # the new device can't take our sample rate: re-open the songs at its rate
            self.rate = new.rate
            self.eq = Equalizer(self.rate)
            self.eq.set(self.eq_cfg)
            self._discard_next()
            if self.cur is not None:
                spec, played = self.cur.spec, self.cur.played
                pos = heard if heard >= 0 else self.cur.position()
                self.cur.close()
                self.cur = None
                self.reload = (spec["id"], played)
                self.cur_pending = (spec, self._open(spec, pos), self.playing, pos)
            self.marks.clear()
        elif self.cur is not None and heard >= 0:
            try:
                self.cur.seek(heard)
            except av.error.FFmpegError as ex:
                log("seek failed", ex)
            self.marks.clear()
            self.marks.append((self.written, self.cur, self.cur.position(), self.cur.speed))
        self.out = new
        if not self.playing:
            self.out.suspend()
        log("sound now goes to:", self.out.name)
        self._announce_device()

    # ---- helpers ----
    def _open(self, spec, start=0.0):
        return self.pool.submit(Deck, spec, self.rate, start)

    def _set_playing(self, on):
        if on == self.playing:
            return
        self.playing = on
        if on:
            self.out.resume()
        else:
            self.out.suspend()
        self.e.state_changed.emit(on)

    def _drop_output(self):
        """Throw away audio queued in the sound card (seek, jump): returns frames dropped."""
        dropped = self.out.buffered()
        self.out.reset()
        self.written -= dropped
        if self.cur is not None:
            self.cur.played = max(0, self.cur.played - dropped)
        while self.marks and self.marks[-1][0] >= self.written:
            self.marks.pop()
        self.events = collections.deque(ev for ev in self.events if ev[0] < self.written)
        self.eq.reset()
        self.fade_in = int(self.rate * 0.012)
        return dropped

    def _audible_pos(self, deck):
        """Where in `deck` you are hearing right now (or -1 if unknown)."""
        a = self._audible()
        for frame, d, p0, speed in reversed(self.marks):
            if frame <= a:
                return p0 + max(0, a - frame) * speed / self.rate if d is deck else -1.0
        return -1.0

    def _finish_deck(self, deck, natural, pos=-1.0):
        if deck is None:
            return
        self.e.finished.emit(deck.id, deck.played / self.rate, natural, float(pos))
        deck.close()

    def _discard_next(self):
        if self.nxt is not None:
            self.nxt.close()
        self.nxt = None
        self.nxt_spec = None
        if self.nxt_future is not None:
            self.nxt_future.add_done_callback(lambda f: f.exception() is None and f.result().close())
        self.nxt_future = None

    # ---- command handling ----
    def handle(self, c):
        kind = c[0]
        if kind == "load":
            spec, play, start = c[1], c[2], c[3]
            heard = self._audible_pos(self.cur) if self.cur is not None else -1.0
            self._drop_output()
            if self.xf:
                self.xf["old"].close()
                self.xf = None
            self._finish_deck(self.cur, False, heard)
            self.cur = None
            self.marks.clear()
            self._discard_next()
            if self.cur_pending:
                self.cur_pending[1].add_done_callback(lambda f: f.exception() is None and f.result().close())
            self.cur_pending = (spec, self._open(spec, start), play, start)
            with self.e.snap_lock:
                self.e.snap.update(id=spec["id"], pos=float(start), dur=float(spec.get("dur") or 0), moving=False)
            if play:
                self._set_playing(True)
        elif kind == "next":
            spec, cf = c[1], c[2]
            if spec is not None and self.nxt_spec is not None and spec["id"] == self.nxt_spec["id"] \
                    and spec["src"] == self.nxt_spec["src"]:
                self.crossfade = cf
                return
            self._discard_next()
            self.crossfade = cf
            if spec is not None:
                self.nxt_spec = spec
                self.nxt_future = self._open(spec)
        elif kind == "play":
            self.dev_check = 0      # the default output may have changed while paused: look first
            if self.cur is not None or self.cur_pending is not None:
                if self.cur is not None and self.cur.eof and self.cur.buffered == 0:
                    self.cur.seek(0)
                self._set_playing(True)
        elif kind == "pause":
            self._set_playing(False)
        elif kind == "stop":
            self._drop_output()
            self._set_playing(False)
            if self.xf:
                self.xf["old"].close()
                self.xf = None
            self._finish_deck(self.cur, False)
            self.cur = None
            self._discard_next()
        elif kind == "seek":
            if self.cur is not None:
                if self.xf:  # seeking during a crossfade: finish it at once
                    self.xf["old"].close()
                    self.xf = None
                self._drop_output()
                try:
                    self.cur.seek(c[1])
                except av.error.FFmpegError as ex:
                    log("seek failed", ex)
                self.marks.clear()
                self.marks.append((self.written, self.cur, self.cur.position(), self.cur.speed))
            elif self.cur_pending is not None:
                spec, fut, play, _ = self.cur_pending
                self.cur_pending = (spec, self._open(spec, c[1]), play, c[1])
            with self.e.snap_lock:
                self.e.snap["pos"] = float(c[1])
                self.e.snap["moving"] = False
        elif kind == "volume":
            self.volume = max(0.0, min(1.0, c[1]))
        elif kind == "eq":
            self.eq_cfg = c[1]
            self.eq.set(c[1])
        elif kind == "speed":
            if self.cur is not None and self.cur.spec.get("speedable"):
                pos = self.e.state()["pos"]
                self.cur.speed = c[1]
                self.cur.spec["speed"] = c[1]
                self._drop_output()
                self.cur.seek(pos)
                self.marks.clear()
                self.marks.append((self.written, self.cur, self.cur.position(), self.cur.speed))
        elif kind == "sleepfade":
            if c[1] > 0:
                self.sleep = {"left": int(c[1] * self.rate), "total": int(c[1] * self.rate)}
            else:
                self.sleep = None
                self.sleep_gain = 1.0
        elif kind == "quit":
            self.quitting = True
            self.timer.stop()
            self.out.close()
            ev = getattr(self.e, "stopped", None)
            if ev is not None:
                ev.set()

    # ---- the loop ----
    @Slot()
    def tick(self):
        try:
            while True:
                try:
                    c = self.e.cmds.get_nowait()
                except queue.Empty:
                    break
                self.handle(c)
            self._adopt_pending()
            self._adopt_next()
            self._check_device()
            if self.playing:
                free = self.out.free()
                while free >= BLOCK and self.playing:
                    if self.cur is None and not self.events:
                        break  # (pending events: keep flushing the EQ's delay line with silence)
                    block = self.render()
                    self.out.write(block)
                    self._tap(block)
                    free -= BLOCK
            self._fire_events()
            self._update_snapshot()
        except Exception:  # noqa: BLE001 - never let the audio thread die
            traceback.print_exc()
        try:
            if self._busy():
                if not self.timer.isActive():
                    self.timer.start()
            elif self.timer.isActive():
                self.timer.stop()        # idle: sleep until a command arrives
        except RuntimeError:
            pass

    def _adopt_pending(self):
        if self.cur_pending is None or not self.cur_pending[1].done():
            return
        spec, fut, play, start = self.cur_pending
        self.cur_pending = None
        try:
            deck = fut.result()
        except Exception as ex:  # noqa: BLE001
            self.e.failed.emit(spec["id"], str(ex) or type(ex).__name__)
            return
        self.cur = deck
        self.marks.append((self.written, deck, deck.position(), deck.speed))
        if self.reload is not None and self.reload[0] == deck.id:
            deck.played = self.reload[1]      # the same song carrying on: not a new start
        else:
            self.events.append((self.written, "started", deck.id))
        self.reload = None
        with self.e.snap_lock:
            self.e.snap["dur"] = deck.duration or self.e.snap["dur"]

    def _adopt_next(self):
        if self.nxt_future is None or not self.nxt_future.done():
            return
        fut, spec = self.nxt_future, self.nxt_spec
        self.nxt_future = None
        try:
            self.nxt = fut.result()
            self.nxt.fill(BLOCK * 2)
        except Exception as ex:  # noqa: BLE001
            self.nxt = None
            self.nxt_spec = None
            self.e.failed.emit(spec["id"], str(ex) or type(ex).__name__)

    def render(self):
        n = BLOCK
        out = np.zeros((n, 2), np.float32)
        filled = 0
        while filled < n and self.cur is not None:
            want = n - filled
            if self.xf is not None:
                k = min(want, self.xf["left"])
                old = self.xf["old"].read(k)
                new = self.cur.read(k)
                done = self.xf["total"] - self.xf["left"]
                x = (done + np.arange(k, dtype=np.float32)) / max(1, self.xf["total"])
                ga = np.cos(x * math.pi / 2)[:, None]
                gb = np.sin(x * math.pi / 2)[:, None]
                if len(old) < k:
                    old = np.vstack([old, np.zeros((k - len(old), 2), np.float32)])
                if len(new) < k:
                    new = np.vstack([new, np.zeros((k - len(new), 2), np.float32)])
                out[filled:filled + k] = old * ga + new * gb
                self.cur.played += k
                self.xf["left"] -= k
                filled += k
                if self.xf["left"] <= 0:
                    self.xf["old"].close()
                    self.xf = None
                continue
            cf = int(self.crossfade * self.rate) if (self.nxt is not None and self.crossfade > 0) else 0
            if cf:
                self.cur.fill(cf + want + self.rate // 2)
                if self.cur.eof and self.cur.buffered <= cf + want:
                    # never fade over more than a third of a (short) song
                    total = min(cf, self.cur.buffered, (self.cur.consumed + self.cur.buffered) // 3)
                    lead = self.cur.buffered - total
                    if lead < want:
                        a = self.cur.read(lead)
                        out[filled:filled + len(a)] = a
                        self.cur.played += len(a)
                        filled += len(a)
                        self._start_crossfade(filled, total)
                        continue
            a = self.cur.read(want)
            out[filled:filled + len(a)] = a
            self.cur.played += len(a)
            filled += len(a)
            if len(a) < want and self.cur.eof and self.cur.buffered == 0:
                self._song_ended(filled)
        return self._post(out)

    def _start_crossfade(self, at, total):
        old = self.cur
        new = self.nxt
        self.nxt, self.nxt_spec = None, None
        frame = self.written + at
        self.events.append((frame, "finished", (old.id, old.played / self.rate, True, -1.0)))
        old.played = 0
        self.cur = new
        self.xf = {"old": old, "left": total, "total": max(1, total)}
        self.marks.append((frame, new, new.position(), new.speed))
        self.events.append((frame, "started", new.id))

    def _song_ended(self, at):
        frame = self.written + at
        old = self.cur
        self.events.append((frame, "finished", (old.id, old.played / self.rate, True, -1.0)))
        if self.nxt is not None:  # gapless hand-over, sample-accurate
            self.cur = self.nxt
            self.nxt, self.nxt_spec = None, None
            self.marks.append((frame, self.cur, self.cur.position(), self.cur.speed))
            self.events.append((frame, "started", self.cur.id))
            old.close()
        elif self.nxt_future is not None:
            # The next song is still opening (e.g. a stream): wait for it.
            nf, ns = self.nxt_future, self.nxt_spec
            self.nxt_future, self.nxt_spec = None, None
            self.cur = None
            self.cur_pending = (ns, nf, True, 0.0)
            old.close()
        else:
            self.cur = None
            self.events.append((frame, "ended", None))
            old.close()

    def _post(self, out):
        n = len(out)
        if self.fade_in:
            k = min(self.fade_in, n)
            out[:k] *= np.linspace(0, 1, k, dtype=np.float32)[:, None]
            self.fade_in = 0
        y = self.eq.process(out)
        # master gain: volume (perceptual curve) and the sleep timer's fade
        target = (self.volume ** 2) * self.sleep_gain
        if self.sleep is not None:
            self.sleep["left"] -= n
            self.sleep_gain = max(0.0, self.sleep["left"] / self.sleep["total"])
            target = (self.volume ** 2) * self.sleep_gain
            if self.sleep["left"] <= 0:
                self.sleep = None
                self.events.append((self.written + n, "slept", None))
        if target != self.gain:
            y *= np.linspace(self.gain, target, n, dtype=np.float32)[:, None]
        elif target != 1.0:
            y *= target      # steady volume: one multiply, no ramp to build
        self.gain = target
        # soft limiter: ride the gain down on overs, then a gentle clip as a last resort
        peak = float(np.max(np.abs(y))) if n else 0.0
        want = min(1.0, 0.97 / peak) if peak > 0.97 else 1.0
        new_lg = want if want < self.limit_gain else min(1.0, self.limit_gain + 0.02)
        if new_lg != 1.0 or self.limit_gain != 1.0:
            y *= np.linspace(self.limit_gain, new_lg, n, dtype=np.float32)[:, None]
        self.limit_gain = new_lg
        over = np.abs(y) > 0.98
        if over.any():
            y = np.where(over, np.sign(y) * (0.98 + 0.02 * np.tanh((np.abs(y) - 0.98) / 0.02)), y).astype(np.float32)
        self.written += n
        return y

    def _audible(self):
        return self.written - self.out.buffered() - DELAY

    def _fire_events(self):
        a = self._audible()
        while self.events and self.events[0][0] <= a:
            _, kind, payload = self.events.popleft()
            if kind == "started":
                self.e.started.emit(payload)
            elif kind == "finished":
                self.e.finished.emit(*payload)
            elif kind == "ended":
                self._set_playing(False)
                self.out.reset()
                self.written = 0
                self.marks.clear()
                self.e.ended.emit()
            elif kind == "slept":
                self._set_playing(False)
                self.sleep_gain = 1.0
                self.e.slept.emit()

    def _tap(self, arr):
        e = self.e
        R = e.tap.shape[0]
        n = len(arr)
        if n == 0:
            return
        if arr.ndim == 1:
            arr = np.repeat(arr[:, None], 2, axis=1)
        i = e.tap_pos % R
        k = min(n, R - i)
        e.tap[i:i + k] = arr[:k, :2]
        if n > k:
            e.tap[:n - k] = arr[k:, :2]
        e.tap_pos += n

    def _update_snapshot(self):
        try:
            self.e.tap_audible = max(0, self.e.tap_pos - self.out.buffered())
        except Exception:  # noqa: BLE001
            self.e.tap_audible = self.e.tap_pos
        a = self._audible()
        pos, deck = None, None
        for frame, d, p0, speed in reversed(self.marks):
            if frame <= a:
                pos = p0 + max(0, a - frame) * speed / self.rate
                deck = d
                break
        with self.e.snap_lock:
            s = self.e.snap
            s["playing"] = self.playing
            s["vol"] = self.volume
            if s.get("moving") or (not self.e.cmds.empty()):
                return   # a seek or a new song is on its way: keep showing where it's going
            if deck is not None:
                s["id"] = deck.id
                s["pos"] = min(pos, deck.duration) if deck.duration else pos
                s["dur"] = deck.duration or s["dur"]
            elif self.cur is not None and not self.marks:
                s["pos"] = self.cur.position()
