"""Things read out of a media file with FFmpeg (PyAV): the loudness of the whole song for the
waveform seek bar, chapters (videos, audiobooks, podcasts), and a picture for video files (the
embedded cover, else a frame from the video)."""
import hashlib
import os
import struct
import zlib

import numpy as np

WAVE_BINS = 1000


def _cache_name(path):
    try:
        st = os.stat(path)
        sig = "%s|%d|%d" % (path, st.st_size, int(st.st_mtime))
    except OSError:
        sig = path
    return hashlib.sha1(sig.encode("utf-8", "surrogateescape")).hexdigest()[:24]


def waveform(path, cfg=None, bins=WAVE_BINS):
    """Peak loudness of the whole file in `bins` slices, 0..1 (float32), or None.
    Cached in <cfg>/cache/wave/ so each file is only read once."""
    cache = None
    if cfg:
        folder = os.path.join(cfg, "cache", "wave")
        cache = os.path.join(folder, _cache_name(path) + ".u8")
        try:
            with open(cache, "rb") as f:
                data = f.read()
            if len(data) == bins:
                return np.frombuffer(data, dtype=np.uint8).astype(np.float32) / 255.0
        except OSError:
            pass
    import av
    out = _peaks(path, bins)
    if out is None:
        return None
    if cache:
        try:
            os.makedirs(os.path.dirname(cache), exist_ok=True)
            with open(cache, "wb") as f:
                f.write((out * 255).astype(np.uint8).tobytes())
        except OSError:
            pass
    return out


# The waveform only decodes a sample of the packets (several times less work than the whole song).
# These formats' packets decode on their own:
INDEPENDENT = {"flac", "alac", "pcm_s16le", "pcm_s24le", "pcm_s32le", "pcm_f32le", "pcm_s16be", "pcm_u8",
               "adpcm_ima_wav", "ac3", "eac3"}
# these need the packet before (MP3's bit reservoir, AAC's overlapping windows): it's decoded first and dropped
PRIMED = {"mp3", "mp3float", "mp2", "aac", "aac_latm", "wmav1", "wmav2"}


def _peaks(path, bins):
    """Loudest moment of each of `bins` slices of the file, 0..1, or None."""
    import av
    got = np.zeros(bins, dtype=np.float32)
    seen = np.zeros(bins, dtype=bool)
    try:
        with av.open(path) as c:
            if not c.streams.audio:
                return None
            st = c.streams.audio[0]
            dur = (c.duration / 1e6) if c.duration else (float(st.duration * st.time_base) if st.duration else 0.0)
            if dur <= 0:
                return None
            # decode 1 packet in k: about 3 packets per slice is plenty to find each slice's peak
            name = st.codec_context.name
            k = 1
            if name in INDEPENDENT or name in PRIMED:
                k = max(1, min(32, int(dur / bins / 0.08)))
            primed = name in PRIMED and k > 2
            if name in PRIMED and k <= 2:
                k = 1
            i = 0
            prev = None
            for pkt in c.demux(st):
                if pkt.size == 0:
                    continue
                i += 1
                if k > 1 and i % k:
                    prev = pkt
                    continue
                try:
                    if primed:
                        st.codec_context.flush_buffers()
                        if prev is not None:
                            prev.decode()          # sets the decoder up; its sound is thrown away
                    frames = pkt.decode()
                except av.error.FFmpegError:
                    continue
                for fr in frames:
                    a = fr.to_ndarray()
                    if not a.size:
                        continue
                    kind = a.dtype.kind
                    if kind == "f":
                        peak = float(np.abs(a).max())
                    else:
                        info = np.iinfo(a.dtype)
                        peak = float(np.abs(a.astype(np.float32) - (0 if info.min < 0 else (info.max + 1) / 2)).max()) / (info.max + 1)
                    t = fr.time if fr.time is not None else (float(pkt.pts * pkt.time_base) if pkt.pts is not None else None)
                    if t is None:
                        continue
                    j = min(bins - 1, max(0, int(t / dur * bins)))
                    if peak > got[j] or not seen[j]:
                        got[j] = max(got[j], peak)
                    seen[j] = True
    except Exception:  # noqa: BLE001 - a file FFmpeg can't read just has no waveform
        pass
    if not seen.any():
        return None
    if not seen.all():      # slices no decoded packet fell in: take their neighbours'
        idx = np.arange(bins)
        got = np.interp(idx, idx[seen], got[seen]).astype(np.float32)
    # a gentle curve so quiet passages still show, scaled to the loudest part
    top = float(np.percentile(got, 99)) or float(got.max()) or 1.0
    return (np.clip(got / top, 0, 1) ** 0.7).astype(np.float32)


def chapters(path):
    """[(start in seconds, title)] for files with chapters (mkv, mp4/m4b/m4a, mp3 with ID3 chapters, ogg…)."""
    import av
    try:
        with av.open(path) as c:
            out = []
            for ch in c.chapters():
                tb = ch.get("time_base")
                start = float(ch["start"] * tb) if tb is not None else float(ch["start"])
                md = ch.get("metadata") or {}
                title = md.get("title") or md.get("TITLE") or ""
                out.append((max(0.0, start), str(title)))
            out.sort(key=lambda x: x[0])
            return out if len(out) > 1 or (out and out[0][1]) else []
    except Exception:  # noqa: BLE001
        return []


def _png(rgb):
    """A PNG file from an h×w×3 uint8 array (no imaging library needed)."""
    h, w, _ = rgb.shape
    raw = b"".join(b"\x00" + rgb[y].tobytes() for y in range(h))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def picture(path, frame_fallback=True):
    """(bytes, mime): the cover embedded in a video (or any file FFmpeg reads: an attached picture
    or a Matroska image attachment), else a frame from 10% into the video. None if neither."""
    import av
    try:
        with av.open(path) as c:
            for st in c.streams:
                if st.type == "video" and (int(st.disposition) & 1024):   # attached_pic
                    for pkt in c.demux(st):
                        data = bytes(pkt)
                        if data:
                            mime = "image/png" if data[:4] == b"\x89PNG" else "image/jpeg"
                            return data, mime
                        break
            if not frame_fallback:
                return None
            vids = [s for s in c.streams.video if not (int(s.disposition) & 1024)]
            if not vids:
                return None
            st = vids[0]
            if c.duration:
                try:
                    c.seek(int(c.duration * 0.1), any_frame=False, backward=True)
                except av.error.FFmpegError:
                    pass
            for frame in c.decode(st):
                w, h = frame.width, frame.height
                scale = min(1.0, 640 / max(w, h))
                img = frame.reformat(width=max(2, int(w * scale) // 2 * 2), height=max(2, int(h * scale) // 2 * 2),
                                     format="rgb24").to_ndarray()
                return _png(img), "image/png"
    except Exception:  # noqa: BLE001
        return None
    return None
