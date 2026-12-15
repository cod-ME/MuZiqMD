"""Reading tags with mutagen (FFmpeg through PyAV as a fallback).

The result uses the same field names and value rules as the Android app's
tag reader (first value wins, multiple values joined with "; "), so the song
keys built from them match across devices.
"""
import base64
import re

import mutagen
from mutagen.flac import Picture

ID3_GENRES = None


def _clean(v):
    return str(v).replace("\x00", " ").lstrip("﻿").strip()


def _set(meta, field, values):
    if values is None:
        return
    if not isinstance(values, (list, tuple)):
        values = [values]
    values = [_clean(v) for v in values if v is not None]
    values = [v for v in values if v]
    if not values:
        return
    v0 = values[0]
    if field in ("track", "disc"):
        m = re.search(r"(\d+)(?:\s*/\s*(\d+))?", v0)
        if m:
            meta.setdefault(field, int(m.group(1)))
            if m.group(2):
                meta.setdefault(field + "Total", int(m.group(2)))
    elif field in ("trackTotal", "discTotal", "bpm"):
        m = re.match(r"\s*(\d+)", v0)
        if m and int(m.group(1)):
            meta.setdefault(field, int(m.group(1)))
    elif field in ("year", "origYear"):
        m = re.search(r"(\d{4})", v0)
        if m:
            meta.setdefault(field, int(m.group(1)))
    elif field == "compilation":
        meta["compilation"] = meta.get("compilation") or v0 == "1" or v0.lower() == "true"
    elif field == "lyrics":
        meta["hasLyrics"] = True
        meta.setdefault("_lyrics", "\n".join(values))
    elif field == "synced":
        meta["hasLyrics"] = True
        meta.setdefault("synced", v0)
    else:
        meta.setdefault(field, "; ".join(values))


def _lrc_time(t):
    m, s = divmod(max(0.0, t), 60)
    return "%02d:%05.2f" % (m, s)


VORBIS = {
    "TITLE": "title", "ARTIST": "artist", "ALBUM": "album", "ALBUMARTIST": "albumArtist", "ALBUM ARTIST": "albumArtist",
    "ALBUM_ARTIST": "albumArtist", "GENRE": "genre", "DATE": "year", "YEAR": "year", "ORIGINALDATE": "origYear",
    "ORIGINALYEAR": "origYear", "TRACKNUMBER": "track", "TRACKTOTAL": "trackTotal", "TOTALTRACKS": "trackTotal",
    "DISCNUMBER": "disc", "DISCTOTAL": "discTotal", "TOTALDISCS": "discTotal", "COMPOSER": "composer", "BPM": "bpm",
    "MOOD": "mood", "COMMENT": "comment", "DESCRIPTION": "comment", "COMPILATION": "compilation",
    "LYRICS": "lyrics", "UNSYNCEDLYRICS": "lyrics", "UNSYNCED LYRICS": "lyrics", "USLT": "lyrics", "SYNCEDLYRICS": "synced",
}
APE = {
    "TITLE": "title", "ARTIST": "artist", "ALBUM": "album", "ALBUM ARTIST": "albumArtist", "ALBUMARTIST": "albumArtist",
    "GENRE": "genre", "YEAR": "year", "DATE": "year", "TRACK": "track", "DISC": "disc", "COMPOSER": "composer",
    "LYRICS": "lyrics", "COMPILATION": "compilation", "BPM": "bpm", "MOOD": "mood", "COMMENT": "comment",
}
MP4 = {
    "\xa9nam": "title", "\xa9ART": "artist", "\xa9alb": "album", "aART": "albumArtist", "\xa9gen": "genre",
    "\xa9day": "year", "\xa9wrt": "composer", "\xa9lyr": "lyrics", "\xa9cmt": "comment",
    "----:com.apple.iTunes:MOOD": "mood", "----:com.apple.iTunes:mood": "mood",
}
ASF = {
    "Title": "title", "Author": "artist", "WM/AlbumTitle": "album", "WM/AlbumArtist": "albumArtist", "WM/Genre": "genre",
    "WM/Year": "year", "WM/TrackNumber": "track", "WM/PartOfSet": "disc", "WM/Composer": "composer",
    "WM/Lyrics": "lyrics", "WM/Mood": "mood", "WM/BeatsPerMinute": "bpm", "Description": "comment",
}
ID3 = {
    "TIT2": "title", "TPE1": "artist", "TALB": "album", "TPE2": "albumArtist", "TDRC": "year", "TYER": "year",
    "TDOR": "origYear", "TORY": "origYear", "TRCK": "track", "TPOS": "disc", "TCOM": "composer", "TBPM": "bpm",
    "TMOO": "mood", "TCMP": "compilation",
}
LOSSLESS = {"FLAC", "ALAC", "WAV", "AIFF", "APE", "WavPack", "WAV (float)"}


def _codec(f, path):
    name = type(f).__name__
    info = f.info
    if name == "MP4":
        c = (getattr(info, "codec", "") or "").lower()
        return "ALAC" if c.startswith("alac") else "AAC"
    return {
        "MP3": "MP3", "EasyMP3": "MP3", "FLAC": "FLAC", "OggFLAC": "FLAC", "OggVorbis": "Vorbis", "OggOpus": "Opus",
        "OggSpeex": "Speex", "WAVE": "WAV", "AIFF": "AIFF", "MonkeysAudio": "APE", "WavPack": "WavPack", "ASF": "WMA",
        "AAC": "AAC", "Musepack": "Musepack", "TrueAudio": "TTA", "DSF": "DSD", "OptimFROG": "OptimFROG",
    }.get(name, path.rsplit(".", 1)[-1].upper())


def _id3(tags, meta, want_pictures):
    for frame in tags.values():
        fid = frame.FrameID
        if fid == "TCON":
            if "genre" not in meta:
                g = [x for x in (frame.genres or []) if x.strip()]
                if g:
                    meta["genre"] = "; ".join(_clean(x) for x in g)
        elif fid in ID3:
            _set(meta, ID3[fid], [str(x) for x in frame.text])
        elif fid == "TXXX":
            field = VORBIS.get((frame.desc or "").upper())
            if field and field not in ("title", "artist", "album", "genre", "year", "track", "disc"):
                vals = [str(x) for x in frame.text]
                _set(meta, field, ["\n".join(vals)] if field == "lyrics" else vals)
        elif fid == "COMM":
            if not (frame.desc or "").startswith("iTun"):
                _set(meta, "comment", [str(x) for x in frame.text])
        elif fid == "USLT":
            _set(meta, "lyrics", [frame.text])
        elif fid == "SYLT":
            lines = []
            if getattr(frame, "format", 2) == 2:  # milliseconds
                for text, t in frame.text:
                    lines.append("[%s]%s" % (_lrc_time(t / 1000), text.strip()))
            if lines:
                _set(meta, "synced", ["\n".join(lines)])
        elif fid == "APIC":
            meta["pic"] = True
            if want_pictures is not None and not want_pictures:
                want_pictures.append((frame.data, frame.mime or "image/jpeg", frame.type))


def read(path, want_lyrics=False):
    """Tags and stream info for one file, as a plain dict (JSON friendly)."""
    meta = {}
    try:
        f = mutagen.File(path)
    except Exception as e:  # noqa: BLE001 - corrupt files are common
        f = None
        meta["_error"] = str(e)
    if f is not None:
        info = f.info
        meta["duration"] = round(float(getattr(info, "length", 0) or 0), 3)
        br = getattr(info, "bitrate", 0) or 0
        if br:
            meta["bitrate"] = int(round(br / 1000))
        sr = getattr(info, "sample_rate", 0) or 0
        if sr:
            meta["sampleRate"] = int(sr)
        ch = getattr(info, "channels", 0) or 0
        if ch:
            meta["channels"] = int(ch)
        meta["codec"] = _codec(f, path)
        tags = f.tags
        kind = type(f).__name__
        if tags is not None:
            tname = type(tags).__name__
            if tname in ("ID3", "_WaveID3", "_IFFID3", "EasyID3"):
                _id3(tags, meta, None)
            elif kind == "MP4":
                for k, field in MP4.items():
                    if k in tags:
                        vals = [v.decode("utf-8", "replace") if isinstance(v, (bytes, bytearray)) else v for v in tags[k]]
                        _set(meta, field, [str(v) for v in vals])
                if "trkn" in tags and tags["trkn"]:
                    n, t = (tags["trkn"][0] + (0, 0))[:2]
                    if n:
                        meta.setdefault("track", int(n))
                    if t:
                        meta.setdefault("trackTotal", int(t))
                if "disk" in tags and tags["disk"]:
                    n, t = (tags["disk"][0] + (0, 0))[:2]
                    if n:
                        meta.setdefault("disc", int(n))
                    if t:
                        meta.setdefault("discTotal", int(t))
                if "tmpo" in tags and tags["tmpo"]:
                    _set(meta, "bpm", [str(tags["tmpo"][0])])
                if tags.get("cpil"):
                    meta["compilation"] = True
                if "gnre" in tags and "genre" not in meta:
                    from mutagen.id3 import TCON
                    try:
                        meta["genre"] = TCON.GENRES[int(tags["gnre"][0]) - 1]
                    except (IndexError, ValueError):
                        pass
                if tags.get("covr"):
                    meta["pic"] = True
            elif kind == "ASF":
                for k, field in ASF.items():
                    if k in tags:
                        vals = [str(v.value) if hasattr(v, "value") else str(v) for v in tags[k]]
                        _set(meta, field, list(dict.fromkeys(vals)))
                if "WM/Picture" in tags:
                    meta["pic"] = True
            elif tname == "APEv2":
                for k in tags.keys():
                    field = APE.get(k.upper())
                    if field:
                        _set(meta, field, [str(x) for x in tags[k]])
                if any(k.lower().startswith("cover art") for k in tags.keys()):
                    meta["pic"] = True
            else:  # Vorbis comments (FLAC, Ogg)
                try:
                    items = tags.items() if hasattr(tags, "items") else list(tags)
                except Exception:  # noqa: BLE001
                    items = []
                acc = {}
                for k, v in items:
                    field = VORBIS.get(str(k).upper())
                    if field:
                        acc.setdefault(field, []).extend(v if isinstance(v, list) else [v])
                    elif str(k).upper() == "METADATA_BLOCK_PICTURE":
                        meta["pic"] = True
                for field, vals in acc.items():
                    _set(meta, field, ["\n".join(vals)] if field == "lyrics" else vals)
        if getattr(f, "pictures", None):
            meta["pic"] = True
        if kind in ("WAVE", "AIFF") and "title" not in meta and "artist" not in meta:
            _probe_ffmpeg(path, meta, tags_only=True)  # RIFF INFO / AIFF text chunks
    else:
        _probe_ffmpeg(path, meta)
    if "year" not in meta and "origYear" in meta:
        meta["year"] = meta["origYear"]
    meta.pop("origYear", None)
    lyr = meta.pop("_lyrics", None)
    if want_lyrics and lyr:
        meta["lyrics"] = lyr
    if not want_lyrics:
        meta.pop("synced", None)
    return {k: v for k, v in meta.items() if v not in (None, "", False) and not k.startswith("_")}


def _probe_ffmpeg(path, meta, tags_only=False):
    """Formats mutagen doesn't know (e.g. .mka / .webm): ask FFmpeg."""
    try:
        import av
        with av.open(path) as c:
            if c.duration and not tags_only:
                meta["duration"] = round(c.duration / 1e6, 3)
            st = c.streams.audio[0] if c.streams.audio else None
            if st is not None and not tags_only:
                meta["codec"] = (st.codec_context.name or "").upper()
                if st.codec_context.sample_rate:
                    meta["sampleRate"] = st.codec_context.sample_rate
                if c.bit_rate:
                    meta["bitrate"] = int(c.bit_rate / 1000)
            if any(s.type == "video" and (int(s.disposition) & 1024) for s in c.streams):
                meta["pic"] = True     # a cover attached to the file (e.g. a Matroska attachment)
            md = {k.lower(): v for k, v in (c.metadata or {}).items()}
            if st is not None:
                md.update({k.lower(): v for k, v in (st.metadata or {}).items() if k.lower() not in md})
            for k, field in (("title", "title"), ("artist", "artist"), ("album", "album"), ("album_artist", "albumArtist"),
                             ("genre", "genre"), ("date", "year"), ("track", "track"), ("disc", "disc"),
                             ("composer", "composer"), ("mood", "mood"), ("comment", "comment"), ("lyrics", "lyrics")):
                if k in md:
                    _set(meta, field, [md[k]])
    except Exception as e:  # noqa: BLE001
        meta["_error"] = str(e)


VIDEO_EXT = (".mkv", ".mp4", ".m4v", ".mov", ".avi", ".webm", ".wmv", ".flv", ".mpg", ".mpeg", ".ts", ".m2ts", ".3gp", ".ogv")


def read_picture(path):
    """Embedded cover art: (bytes, mime) or None. Videos (and files mutagen can't read) also get
    their attached cover from FFmpeg, and videos with no cover a frame from the video."""
    got = _read_picture_tags(path)
    if got:
        return got
    from . import media
    return media.picture(path, frame_fallback=path.lower().endswith(VIDEO_EXT))


def _read_picture_tags(path):
    try:
        f = mutagen.File(path)
    except Exception:  # noqa: BLE001
        return None
    if f is None:
        return None
    pics = []
    tags = f.tags
    if getattr(f, "pictures", None):
        pics += [(p.data, p.mime or "image/jpeg", p.type) for p in f.pictures]
    if tags is not None:
        tname = type(tags).__name__
        if tname in ("ID3", "_WaveID3", "_IFFID3"):
            for fr in tags.getall("APIC"):
                pics.append((fr.data, fr.mime or "image/jpeg", fr.type))
        elif type(f).__name__ == "MP4":
            for c in tags.get("covr", []):
                pics.append((bytes(c), "image/png" if c.imageformat == 14 else "image/jpeg", 3))
        elif type(f).__name__ == "ASF":
            from mutagen.asf._util import ASFError  # noqa: F401
            for v in tags.get("WM/Picture", []):
                try:
                    data = v.value
                    # WM/Picture: type(1) size(4) mime(utf16z) desc(utf16z) data
                    ptype = data[0]
                    i = 5
                    j = data.index(b"\x00\x00", i)
                    while (j - i) % 2:
                        j = data.index(b"\x00\x00", j + 1)
                    mime = data[i:j].decode("utf-16-le")
                    k = data.index(b"\x00\x00", j + 2)
                    while (k - j - 2) % 2:
                        k = data.index(b"\x00\x00", k + 1)
                    pics.append((data[k + 2:], mime or "image/jpeg", ptype))
                except (ValueError, IndexError):
                    pass
        elif tname == "APEv2":
            for k in tags.keys():
                if k.lower().startswith("cover art"):
                    raw = bytes(tags[k].value)
                    i = raw.find(b"\x00")
                    pics.append((raw[i + 1:], "image/jpeg", 3 if "front" in k.lower() else 0))
        else:
            for v in tags.get("METADATA_BLOCK_PICTURE", []) if hasattr(tags, "get") else []:
                try:
                    p = Picture(base64.b64decode(v))
                    pics.append((p.data, p.mime or "image/jpeg", p.type))
                except Exception:  # noqa: BLE001
                    pass
    if not pics:
        return None
    pics.sort(key=lambda p: 0 if p[2] == 3 else 1)  # front cover first
    return pics[0][0], pics[0][1]


def read_lyrics(path):
    """(plain, synced_lrc_text) from the file's own tags."""
    t = read(path, want_lyrics=True)
    return t.get("lyrics") or "", t.get("synced") or ""
