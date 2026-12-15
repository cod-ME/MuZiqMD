#!/usr/bin/env python3
"""Generate a small tagged test library in many formats with ffmpeg."""
import os
import subprocess
import sys

from PIL import Image, ImageDraw

out = sys.argv[1] if len(sys.argv) > 1 else "/tmp/muz-music"
os.makedirs(out, exist_ok=True)


def cover(path, color, text):
    im = Image.new("RGB", (500, 500), color)
    d = ImageDraw.Draw(im)
    for i in range(0, 500, 25):
        d.ellipse([250 - i, 250 - i, 250 + i, 250 + i], outline=tuple(min(255, c + 40) for c in color))
    d.text((30, 440), text, fill=(255, 255, 255))
    im.save(path, quality=88)


ALBUMS = [
    ("Neon Harbor", "Glass Weather", 2019, "Synthpop", "mp3", (190, 40, 120), [
        ("Tidal Lights", 7), ("Paper Satellites", 6), ("Undertow", 8)]),
    ("Neon Harbor", "Low Orbit", 2022, "Synthpop", "flac", (60, 40, 170), [
        ("Low Orbit", 6), ("Static Bloom", 7)]),
    ("The Quiet Hours", "Field Recordings", 2008, "Folk", "ogg", (30, 120, 90), [
        ("Morning Train", 6), ("Kettle Song", 5)]),
    ("Mara Velo", "Copper Sun", 1997, "Jazz", "m4a", (200, 120, 30), [
        ("Copper Sun", 6), ("Blue Hour", 7), ("Night Market", 5)]),
    ("Mara Velo", "Live at the Cellar", 2001, "Jazz", "opus", (120, 60, 30), [
        ("Intro (Live)", 4), ("Copper Sun (Live)", 6)]),
    ("Breakline", "Concrete Gardens", 2014, "Rock", "wav", (90, 90, 90), [("Concrete Gardens", 5)]),
    ("Breakline", "Bootlegs", 2016, "Rock", "aiff", (60, 60, 80), [("Feedback Loop", 5)]),
    ("Kite Theory", "Updrafts", 2011, "Electronic", "wv", (20, 140, 190), [("Updraft", 5)]),
    ("Kite Theory", "Old Disks", 2005, "Electronic", "wma", (40, 100, 140), [("Floppy", 5)]),
]

CODEC = {
    "mp3": ["-c:a", "libmp3lame", "-b:a", "128k", "-id3v2_version", "3"],
    "flac": ["-c:a", "flac"],
    "ogg": ["-c:a", "libvorbis", "-q:a", "3"],
    "opus": ["-c:a", "libopus", "-b:a", "96k"],
    "m4a": ["-c:a", "aac", "-b:a", "160k"],
    "wav": ["-c:a", "pcm_s16le"],
    "aiff": ["-c:a", "pcm_s16be", "-write_id3v2", "1"],
    "wv": ["-c:a", "wavpack"],
    "wma": ["-c:a", "wmav2", "-b:a", "128k"],
}
ART_OK = {"mp3", "flac", "m4a"}
freq = 220
for artist, album, year, genre, ext, color, tracks in ALBUMS:
    d = os.path.join(out, artist, f"{album} ({year})")
    os.makedirs(d, exist_ok=True)
    cov = os.path.join(d, "cover.jpg")
    cover(cov, color, album)
    for n, (title, secs) in enumerate(tracks, 1):
        freq += 37
        dst = os.path.join(d, f"{n:02d} - {title}.{ext}")
        cmd = ["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"sine=f={freq}:d={secs}"]
        if ext in ART_OK:
            cmd += ["-i", cov, "-map", "0", "-map", "1", "-c:v", "mjpeg" if ext != "m4a" else "copy",
                    "-disposition:v", "attached_pic"]
        cmd += CODEC[ext]
        meta = {"title": title, "artist": artist, "album": album, "album_artist": artist, "genre": genre,
                "date": str(year), "track": f"{n}/{len(tracks)}"}
        if ext == "mp3" and n == 1:
            meta["lyrics"] = "First line of the song\nSecond line here\nThird line"
        for k, v in meta.items():
            cmd += ["-metadata", f"{k}={v}"]
        cmd.append(dst)
        subprocess.run(cmd, check=True)

# A loose folder of untagged files: names must drive the metadata.
loose = os.path.join(out, "Unsorted", "Phone Recordings")
os.makedirs(loose, exist_ok=True)
for name in ["03 Voice memo.mp3", "Untitled jam.mp3"]:
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "sine=f=500:d=4",
                    "-c:a", "libmp3lame", "-b:a", "96k", "-map_metadata", "-1", "-write_xing", "0",
                    "-id3v2_version", "0", os.path.join(loose, name)], check=True)
# Sidecar .lrc lyrics for one song
with open(os.path.join(out, "Neon Harbor", "Glass Weather (2019)", "02 - Paper Satellites.lrc"), "w") as f:
    f.write("[00:00.50]Folding paper satellites\n[00:02.50]Throwing them at the sky\n[00:04.50]Watching every one return\n")
print("library at", out)
