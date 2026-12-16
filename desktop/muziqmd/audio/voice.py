"""Lowering the music when someone talks to you: the microphone, measured, never recorded.

While music plays (or while you set the level in Settings), MuZiqMD reads the microphone a moment at a
time and measures one number from it: how loud the voice frequencies (250-3,500 Hz) are. The sound
itself is thrown away straight after; nothing is saved or sent anywhere.

A voice counts when it is
  - louder than the line you set in Settings (the threshold, in dB) at least three times in half a
    second (words; a click or a door doesn't count),
  - clearly louder than the room's steady background (a fan, traffic), and
  - clearly louder than MuZiqMD's own music coming back through the microphone, when it plays on
    speakers. (How much of the music the microphone hears is learnt while nobody talks; with
    headphones it hears none, and this changes nothing.)
The same rules run on Android (android/java/app/muziqmd/VoiceDuck.java)."""
import math
import time
from collections import deque

import numpy as np

LOW, HIGH = 250.0, 3500.0     # the band most of a voice's energy is in
HOLD = 1.6                    # seconds the music stays down after the voice stops
ABOVE_FLOOR = 9.0             # dB over the room's background
ABOVE_MUSIC = 8.0             # dB over the music the microphone hears
DEFAULT_DB = -45.0
RANGE_DB = (-70.0, -15.0)


def frame_size(rate):
    """About 64 ms of sound (1,024 samples at 16 kHz), a power of two."""
    n = 256
    while n < rate * 0.064:
        n *= 2
    return n


_win = {}


def band_db(x, rate):
    """Loudness (dB, RMS; a full-scale sine is -3 dB) of x in the voice band."""
    n = len(x)
    if n < 32:
        return -120.0
    win = _win.get(n)
    if win is None:
        win = _win[n] = np.hanning(n).astype(np.float32)
    spec = np.abs(np.fft.rfft(x * win)) ** 2
    k0 = max(1, int(LOW * n / rate))
    k1 = min(len(spec) - 1, int(HIGH * n / rate))
    power = 2.0 * float(spec[k0:k1 + 1].sum()) / (n * float((win * win).sum()))
    return 10.0 * math.log10(power + 1e-12)


class Detector:
    """Fed one level a frame; says whether someone is talking."""

    def __init__(self, threshold_db=DEFAULT_DB):
        self.threshold = threshold_db
        self.floor = None       # the room's steady background (dB)
        self.bleed = None       # microphone minus our own music (dB), learnt while nobody talks
        self.learnt = 0         # frames of music the bleed has been learnt from
        self.recent = deque(maxlen=8)
        self.last_voice = -1e9
        self.level = -120.0

    def feed(self, mic_db, own_db=None, now=None):
        now = time.monotonic() if now is None else now
        self.level = mic_db
        # the background: follows quiet moments quickly, loud ones slowly (a few seconds of talking
        # don't move it much)
        if self.floor is None:
            self.floor = mic_db
        elif mic_db < self.floor:
            self.floor += (mic_db - self.floor) * 0.3
        else:
            self.floor += min(mic_db - self.floor, 0.05)
        music = own_db is not None and own_db > -60.0
        if music and self.learnt < 15:
            # the first second of music: learn how much of it the microphone hears before judging
            d = mic_db - own_db
            self.bleed = d if self.bleed is None else self.bleed + (d - self.bleed) * 0.3
            self.learnt += 1
            self.recent.append(False)
            return self.talking(now)
        predicted = own_db + self.bleed if music and self.bleed is not None else -1e9
        voice = mic_db > self.threshold and mic_db > self.floor + ABOVE_FLOOR and mic_db > predicted + ABOVE_MUSIC
        if music and not voice and mic_db < predicted + 3.0:
            # nobody talking, and the microphone hears about what it should of the music: keep learning
            # (the moments between a speaker's words don't count: they'd teach it the voice is music)
            d = mic_db - own_db
            self.bleed = d if self.bleed is None else self.bleed + (d - self.bleed) * 0.05
            self.learnt += 1
        elif music and not voice and not self.talking(now) and mic_db < predicted + ABOVE_MUSIC:
            self.bleed += min(0.05, mic_db - predicted)   # the music got louder in the room: follow slowly
        self.recent.append(voice)
        if sum(self.recent) >= 3:          # 3 frames in the last half second: words, not a click or a door
            self.last_voice = now
        return self.talking(now)

    def talking(self, now=None):
        now = time.monotonic() if now is None else now
        return now - self.last_voice < HOLD


def to_mono_float(data, fmt):
    """Raw bytes from QAudioSource -> float32 mono, -1..1."""
    from PySide6.QtMultimedia import QAudioFormat
    sf = fmt.sampleFormat()
    ch = max(1, fmt.channelCount())
    if sf == QAudioFormat.SampleFormat.Int16:
        x = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0
    elif sf == QAudioFormat.SampleFormat.Int32:
        x = np.frombuffer(data, dtype="<i4").astype(np.float32) / 2147483648.0
    elif sf == QAudioFormat.SampleFormat.Float:
        x = np.frombuffer(data, dtype="<f4").astype(np.float32)
    elif sf == QAudioFormat.SampleFormat.UInt8:
        x = (np.frombuffer(data, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    else:
        return np.zeros(0, dtype=np.float32)
    if ch > 1:
        x = x[: len(x) // ch * ch].reshape(-1, ch).mean(axis=1)
    return x


class VoiceListener:
    """The default microphone through Qt Multimedia, in the window's thread (a few hundred
    multiplications every 64 ms). own_db() says how loud MuZiqMD's own music is right now.

    It keeps to the system's default microphone: when that changes (a headset plugged in or out, another
    one chosen in the system's sound settings) or the one in use stops sending sound (unplugged), it
    starts again on the default there is then (check(), called a few times a second)."""

    STALL = 2.5              # seconds without any sound data: the microphone has gone

    def __init__(self, own_db, threshold_db=DEFAULT_DB):
        self.own_db = own_db
        self.det = Detector(threshold_db)
        self.src = self.io = self.fmt = None
        self.rate = 16000
        self.buf = np.zeros(0, dtype=np.float32)
        self.error = ""
        self.device = ""
        self.dev_id = b""
        self.heard = False       # any sound at all yet (a microphone that's off or blocked gives silence)
        self.last_data = 0.0
        self.next_check = 0.0
        self.changed = False     # the list of microphones changed (Qt says so): look at once
        self._devices = None     # QMediaDevices, for that signal

    @property
    def running(self):
        return self.src is not None

    def start(self):
        if self.src is not None:
            return True
        try:
            from PySide6.QtMultimedia import QAudioFormat, QAudioSource, QMediaDevices
            dev = QMediaDevices.defaultAudioInput()
            if dev.isNull():
                self.error = "No microphone found"
                return False
            fmt = QAudioFormat()
            fmt.setSampleRate(16000)
            fmt.setChannelCount(1)
            fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
            if not dev.isFormatSupported(fmt):
                fmt = dev.preferredFormat()
            self.fmt, self.rate = fmt, fmt.sampleRate() or 16000
            self.src = QAudioSource(dev, fmt)
            self.io = self.src.start()
            if self.io is None:
                self.src = None
                self.error = "The microphone couldn’t be opened"
                return False
            self.io.readyRead.connect(self._read)
            self.device = dev.description()
            self.dev_id = bytes(dev.id().data())
            self.error = ""
            self.heard = False
            self.last_data = time.monotonic()
            if self._devices is None:
                try:
                    self._devices = QMediaDevices()
                    self._devices.audioInputsChanged.connect(self._inputs_changed)
                except Exception:  # noqa: BLE001 - then the check every second does it
                    self._devices = None
            return True
        except Exception as e:  # noqa: BLE001
            self.src = self.io = None
            self.error = "The microphone couldn’t be opened (%s)" % e
            return False

    def stop(self):
        src, self.src, self.io = self.src, None, None
        if src is not None:
            try:
                src.stop()
            except Exception:  # noqa: BLE001
                pass
            src.deleteLater()
        self.buf = np.zeros(0, dtype=np.float32)

    def _inputs_changed(self):
        self.changed = True

    def check(self):
        """Still on the default microphone, and still hearing from it? If not, start again on the default
        there is now. True when it moved to another microphone (to say so)."""
        if self.src is None:
            return False
        now = time.monotonic()
        if not self.changed and now < self.next_check:
            return False
        self.changed, self.next_check = False, now + 1.0
        try:
            from PySide6.QtMultimedia import QMediaDevices
            dev = QMediaDevices.defaultAudioInput()
        except Exception:  # noqa: BLE001
            return False
        moved = not dev.isNull() and bytes(dev.id().data()) != self.dev_id
        stalled = now - self.last_data > self.STALL
        if not (moved or stalled):
            return False
        was = self.device
        self.stop()
        if dev.isNull():
            self.error = "No microphone found"
            return False
        return self.start() and self.device != was

    def _read(self):
        io = self.io
        if io is None:
            return
        data = bytes(io.readAll().data())
        if not data:
            return
        self.last_data = time.monotonic()
        x = to_mono_float(data, self.fmt)
        if len(x) and not self.heard and float(np.abs(x).max()) > 1e-6:
            self.heard = True
        self.buf = np.concatenate([self.buf, x]) if len(self.buf) else x
        n = frame_size(self.rate)
        while len(self.buf) >= n:
            frame, self.buf = self.buf[:n], self.buf[n:]
            self.det.feed(band_db(frame, self.rate), self.own_db())
