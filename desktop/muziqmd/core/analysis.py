"""Listening to the music itself: tempo (BPM), musical key, a 12-note "melody fingerprint"
(chroma), loudness and brightness — worked out from the audio with FFmpeg + numpy, no
online service. SmartDJ uses these to find songs with a similar tempo or melody.

Results live in <data>/analysis.json (keyed by song key). BPM and key are also written as
low-priority metadata ("auto"), so they sync to your other devices and never overwrite a
BPM that's in the file's tags or one you typed yourself."""
import json
import math
import os
import threading
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from .util import fs_path

VERSION = 1
SR = 22050
NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
# Krumhansl–Kessler key profiles
MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])
# Camelot wheel numbers, for "keys that mix well"
CAMELOT_MAJ = {0: 8, 7: 9, 2: 10, 9: 11, 4: 12, 11: 1, 6: 2, 1: 3, 8: 4, 3: 5, 10: 6, 5: 7}
CAMELOT_MIN = {9: 8, 4: 9, 11: 10, 6: 11, 1: 12, 8: 1, 3: 2, 10: 3, 5: 4, 0: 5, 7: 6, 2: 7}


def decode(path, seconds=75.0):
    """Mono float32 samples at 22.05 kHz from the middle of the song (or all of a short one)."""
    import av
    c = av.open(fs_path(path))
    try:
        if not c.streams.audio:
            raise ValueError("no audio")
        st = c.streams.audio[0]
        dur = (c.duration / 1e6) if c.duration else 0
        start = max(0.0, dur / 2 - seconds / 2) if dur > seconds + 20 else 0.0
        if start > 1:
            try:
                c.seek(int(start / st.time_base), stream=st, backward=True)
            except av.error.FFmpegError:
                c.seek(int(start * 1e6))
        rs = av.AudioResampler(format="flt", layout="mono", rate=SR)
        out, need = [], int(seconds * SR)
        got = 0
        for fr in c.decode(st):
            for r in rs.resample(fr):
                a = r.to_ndarray().reshape(-1)
                out.append(a)
                got += len(a)
            if got >= need:
                break
        if not out:
            raise ValueError("no audio")
        return np.concatenate(out)[:need].astype(np.float32)
    finally:
        c.close()


def _stft(x, n=2048, hop=512):
    if len(x) < n:
        x = np.pad(x, (0, n - len(x)))
    frames = 1 + (len(x) - n) // hop
    idx = np.arange(n)[None, :] + hop * np.arange(frames)[:, None]
    win = np.hanning(n).astype(np.float32)
    return np.abs(np.fft.rfft(x[idx] * win, axis=1)).astype(np.float32)


def tempo(mag, hop=512):
    """BPM from the autocorrelation of spectral flux (onsets), with a gentle preference for 80–160."""
    flux = np.maximum(0, np.diff(np.log1p(mag * 1000), axis=0)).sum(axis=1)
    if len(flux) < 64 or not flux.any():
        return 0
    flux = flux - np.convolve(flux, np.ones(16) / 16, mode="same")
    flux = np.maximum(flux, 0)
    ac = np.correlate(flux, flux, mode="full")[len(flux) - 1:]
    fps = SR / hop
    lags = np.arange(len(ac))
    with np.errstate(divide="ignore"):
        bpm = 60 * fps / lags
    ok = (bpm >= 60) & (bpm <= 200)
    if not ok.any():
        return 0
    prior = np.exp(-0.5 * (np.log2(bpm[ok] / 120.0) / 0.9) ** 2)
    score = ac[ok] * prior
    # reward lags whose double also lines up (the beat, not an off-beat)
    l2 = np.minimum(lags[ok] * 2, len(ac) - 1)
    score = score + 0.5 * ac[l2] * prior
    best = lags[ok][int(np.argmax(score))]
    # refine around the peak with parabolic interpolation
    if 1 <= best < len(ac) - 1:
        a, b, c = ac[best - 1], ac[best], ac[best + 1]
        d = (a - c) / (2 * (a - 2 * b + c)) if (a - 2 * b + c) else 0
        best = best + max(-0.5, min(0.5, d))
    return int(round(60 * fps / best))


def chroma(mag, n=2048):
    """Energy in each of the 12 notes (all octaves together), normalised."""
    freqs = np.fft.rfftfreq(n, 1 / SR)
    ok = (freqs >= 55) & (freqs <= 4200)
    pc = np.round(12 * np.log2(freqs[ok] / 440.0) + 9).astype(int) % 12
    spec = mag[:, ok] ** 2
    ch = np.zeros(12, dtype=np.float64)
    np.add.at(ch, pc, spec.sum(axis=0))
    s = ch.sum()
    return (ch / s) if s > 0 else ch


def key_of(ch):
    """('A minor', camelot '8A') from a chroma vector."""
    best = (-2, 0, "maj")
    for i in range(12):
        for prof, mode in ((MAJOR, "maj"), (MINOR, "min")):
            r = np.corrcoef(ch, np.roll(prof, i))[0, 1]
            if r > best[0]:
                best = (r, i, mode)
    _, root, mode = best
    name = NAMES[root] + (" minor" if mode == "min" else " major")
    cam = "%d%s" % ((CAMELOT_MIN if mode == "min" else CAMELOT_MAJ)[root], "A" if mode == "min" else "B")
    return name, cam


def analyze(path):
    x = decode(path)
    if len(x) < SR * 3:
        raise ValueError("too short")
    mag = _stft(x)
    ch = chroma(mag)
    name, cam = key_of(ch)
    rms = float(np.sqrt(np.mean(x ** 2)))
    freqs = np.fft.rfftfreq(2048, 1 / SR)
    tot = mag.sum(axis=1)
    cent = float(np.median((mag * freqs).sum(axis=1) / np.maximum(tot, 1e-9)))
    return {"v": VERSION, "bpm": tempo(mag), "key": name, "camelot": cam,
            "chroma": [round(float(v), 4) for v in ch], "loud": round(20 * math.log10(max(rms, 1e-6)), 1),
            "bright": round(cent)}


def camelot_distance(a, b):
    """0 = same key, 1 = a neighbour that mixes well, larger = further apart."""
    if not a or not b:
        return 3
    na, la, nb, lb = int(a[:-1]), a[-1], int(b[:-1]), b[-1]
    d = min((na - nb) % 12, (nb - na) % 12)
    return d + (0 if la == lb else 1) if not (d == 0 and la != lb) else 1


class Analyzer:
    """The analysis cache plus a background job that works through the library."""

    def __init__(self, data_dir, state=None):
        self.path = os.path.join(data_dir, "analysis.json")
        self.state = state
        self.lock = threading.Lock()
        self.db = {}
        self.running = None
        try:
            with open(self.path) as fh:
                self.db = json.load(fh)
        except (OSError, ValueError):
            self.db = {}

    def get(self, key):
        own = self.db.get(key)
        if own and not own.get("err"):
            return own
        theirs = self.state.ana.get(key) if self.state is not None else None
        return theirs if theirs and theirs.get("v") == VERSION else own

    def _done(self, key):
        """Already worked out here, or on another device that synced it."""
        if (self.db.get(key) or {}).get("v") == VERSION:
            return True
        theirs = self.state.ana.get(key) if self.state is not None else None
        return bool(theirs and theirs.get("v") == VERSION)

    # ---- sharing results with your other devices ----
    SHARE_FIELDS = ("v", "bpm", "key", "camelot", "chroma", "loud", "bright")

    def publish(self, keys=None):
        """Put results worked out here (and not shared yet) into the synced event log, in batches."""
        if self.state is None:
            return 0
        with self.lock:
            todo = [(k, r) for k, r in self.db.items() if (keys is None or k in keys)
                    and r.get("v") == VERSION and not r.get("err") and not r.get("sent")]
        n = 0
        for i in range(0, len(todo), 150):
            items = {}
            for k, r in todo[i:i + 150]:
                items[k] = {f: r[f] for f in self.SHARE_FIELDS if f in r}
            try:
                self.state.append({"type": "ana", "items": items})
            except Exception:  # noqa: BLE001 - sharing is a bonus; never break the analysis for it
                return n
            with self.lock:
                for k, _ in todo[i:i + 150]:
                    if k in self.db:
                        self.db[k]["sent"] = 1
            n += len(items)
        if n:
            self.save()
        return n

    def save(self):
        with self.lock:
            tmp = self.path + ".tmp"
            with open(tmp, "w") as fh:
                json.dump(self.db, fh, separators=(",", ":"))
            os.replace(tmp, self.path)

    def todo(self, songs, redo=False):
        return [s for s in songs if not s.remote and (redo or not self._done(s.key))]

    def run(self, songs, progress=None, threads=2, redo=False, cancel=None):
        """Analyse songs (skipping finished ones). progress(done, total, song). Returns (done, failed)."""
        work = self.todo(songs, redo)
        total, done, failed = len(work), 0, 0
        cancel = cancel or threading.Event()
        self.running = cancel
        metas = []

        def one(s):
            if cancel.is_set():
                return s, None
            try:
                return s, analyze(s.p)
            except Exception:  # noqa: BLE001
                return s, {"v": VERSION, "err": True}
        try:
            with ThreadPoolExecutor(max_workers=threads, thread_name_prefix="muziqmd-analysis") as ex:
                for s, res in ex.map(one, work):
                    if res is None:
                        break
                    with self.lock:
                        self.db[s.key] = res
                    if res.get("err"):
                        failed += 1
                    else:
                        fields = {"musicKey": res["camelot"] + " · " + res["key"]}
                        if res.get("bpm") and not s.bpm:
                            fields["bpm"] = res["bpm"]
                        metas.append((s.key, fields))
                    done += 1
                    if progress:
                        progress(done, total, s)
                    if done % 50 == 0:
                        self.save()
                        self._flush(metas)
        finally:
            self.save()
            self._flush(metas)
            self.running = None
        return done, failed

    def _flush(self, metas):
        if self.state is None:
            metas.clear()
            return
        keys = {k for k, _ in metas}
        for k, f in metas:
            self.state.edit_meta(k, f, src="auto")
        metas.clear()
        if keys:
            self.publish(keys)
