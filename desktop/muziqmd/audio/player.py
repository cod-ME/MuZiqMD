"""Playback queue on top of the audio engine (same rules as the Android app's player):
true shuffle or a shuffle profile, repeat off/all/one (each "repeat all" lap is
reshuffled), play next / add to queue, sleep timer, podcast speed and resume
points, and play logging (a play counts after half the song or 4 minutes)."""
import base64
import itertools
import os
import threading
import time

from PySide6.QtCore import QObject, QTimer, Signal

from ..core.events import EventState  # noqa: F401  (type hints / docs)
from ..core.library import Song
from ..core.shuffle import find_profile, profile_shuffle, shuffle_with
from ..core.store import read_json, write_json
from ..core.util import fs_path, now_ms

SPEEDS = [0.75, 1, 1.1, 1.25, 1.5, 1.75, 2, 2.5]
# Playing for another device: if it hasn't checked on us for this long (it was closed, or left the
# network) and nothing is playing any more, your own music comes back
GUEST_QUIET = 30.0
CHUNK = 300   # big libraries are shuffled with a style a few hundred songs at a time


def guest_song(url, meta, sender):
    """A song another device is playing through this one (it isn't in this library)."""
    s = Song(p=url, r="", s=0, m=0, a=0, t={}, cv=None)
    s.url, s.remote, s.podcast, s.book, s.video = url, True, False, False, False
    s.title = meta.get("title") or "A song"
    s.artist = s.albumArtist = meta.get("artist") or ""
    s.album = meta.get("album") or ""
    s.artists = [s.artist] if s.artist else []
    s.key = "guest|" + url
    s.albumKey = "guest|" + (sender.get("id") or "") + "|" + s.album
    s.edited = False
    s.genre, s.genres, s.mood, s.moods = "", [], "", []
    s.year = s.track = s.disc = s.bpm = s.trackTotal = s.discTotal = 0
    s.dur = float(meta.get("dur") or 0)
    s.file, s.dir, s.ext = s.title, "", ""
    s.image = meta.get("art") or None
    s.host = sender.get("name") or ""
    s.codec, s.composer, s.comment, s.compilation, s.lossless = "", "", "", False, False
    s.artOverride = s.artCache = None
    s._search = None
    return s


def near_end(dur):
    """How close to the end counts as finished (30 s for long episodes, less for short ones)."""
    return min(30.0, max(2.0, (dur or 0) * 0.05))


class Player(QObject):
    queue_changed = Signal()
    track_changed = Signal()
    state_changed = Signal()
    modes_changed = Signal()
    sleep_changed = Signal()
    volume_changed = Signal()
    seeked = Signal()                 # the position jumped (the time shown should follow, even when paused)
    message = Signal(str)
    output_changed = Signal()         # now playing on another device (or back here)
    guest_changed = Signal()          # another device started / stopped playing through this one
    wave_in = Signal(str)             # the device we play for sent the waveform of its song (song key)
    listened = Signal(object, float, bool)   # a listen finished: song, seconds heard, played to the end

    def __init__(self, engine, library, state, settings, cfg):
        super().__init__()
        self.e, self.L, self.state, self.settings, self.cfg = engine, library, state, settings, cfg
        self.list, self.order, self.pos = [], [], -1
        self.shuffle, self.repeat = False, "off"
        self.volume = float(settings.get("volume", 1.0))
        self.duck = 1.0
        self.speed = float(settings.get("speed", 1.0))
        self.sleep = None
        self.pending_lap = None
        self._rest = []        # songs a shuffle style hasn't placed yet (big lists)
        self._lap_rest = []
        self.source_label = ""
        self.on_low_queue = None
        self._ids = itertools.count(1)
        self.tokens = {}           # engine id -> song
        self.cur_token = None
        self.next_token = None
        self._playing = False
        self.local = engine          # this computer's speakers
        self.output = None           # or another device (core.outputs.Output) the music plays on
        self.link = None             # core.link.Link (set by the app)
        self.art_for = None          # spec -> cover (bytes, mime) or address, for other devices
        self.guest = None            # another device is playing through this one: {"from", "ended", "seen"}
        self._saved = None           # this computer's own queue while it's a guest player
        self.guest_peaks = {}        # song key -> waveform the other device sent for its song
        self._attach(engine)
        self._guest_timer = QTimer(self)
        self._guest_timer.setInterval(5000)
        self._guest_timer.timeout.connect(self._guest_watch)
        # likes and ratings while playing for (or on) another device: they belong to the song where it is
        if state is not None and hasattr(state, "on"):
            state.guest_hook = self._guest_mark
            state.on(self._on_marks_changed)
        self.sleep_timer = QTimer(self)
        self.sleep_timer.setSingleShot(True)
        self.sleep_timer.timeout.connect(self._sleep_fade_now)
        self._persist_timer = QTimer(self)
        self._persist_timer.setSingleShot(True)
        self._persist_timer.setInterval(800)
        self._persist_timer.timeout.connect(self._persist_now)
        self._pod_timer = QTimer(self)
        self._pod_timer.setInterval(15000)
        self._pod_timer.timeout.connect(self._save_pod_position)
        self._pod_timer.start()
        engine.set_volume(self.volume)
        self.apply_audio_settings()

    def _handlers(self, e):
        return ((e.started, self._on_started), (e.finished, self._on_finished), (e.ended, self._on_ended),
                (e.failed, self._on_failed), (e.state_changed, self._on_state), (e.slept, self._on_slept))

    def _attach(self, e):
        for sig, fn in self._handlers(e):
            sig.connect(fn)

    def _detach(self, e):
        for sig, fn in self._handlers(e):
            try:
                sig.disconnect(fn)
            except (RuntimeError, TypeError):
                pass

    # ---------------- other places to play ----------------
    def set_output(self, out):
        """Play on another device (a core.outputs.Output), or back on this computer (None). The queue
        stays here; the song carries on there from where it was."""
        if (out is None and self.output is None) or (out is not None and self.output is not None and out.id == self.output.id):
            return
        if out is not None and self.guest:
            self.guest_end()
        pos = self.position if self.current is not None else 0.0
        playing = self._playing
        old = self.e
        self._detach(old)
        if old is self.local:
            old.pause()
        else:
            old.shutdown(stop_there=True)
        if out is None:
            self.output, self.e = None, self.local
            self.e.set_volume(self.volume * self.duck)
        else:
            from .remote import RemoteEngine
            self.output = out
            self.e = RemoteEngine(out, self.link, self.art_for, self._wave_for, self._marks_for)
            self.e.lost.connect(self._on_lost)
            self.e.away.connect(self._on_away)
            self.e.notice.connect(self.message.emit)
        self._attach(self.e)
        self.cur_token = self.next_token = None
        if self.current is not None and (playing or out is None):
            self._load_current(playing, pos)
        elif self.current is not None and out is not None:
            self._load_current(False, pos)
        self._playing = playing
        self.output_changed.emit()
        self.state_changed.emit()

    def _on_lost(self, msg):
        name = self.output.name if self.output else "the other device"
        self.message.emit("Lost touch with %s, so the music came back here (%s)" % (name, msg))
        self.set_output(None)

    def _on_away(self, why):
        self.message.emit(why)
        self.output_changed.emit()      # "… is playing its own music" where it said "Playing on …"

    def _wave_for(self, spec):
        """The waveform of a song we send to another device (worked out here, where the file is)."""
        src = spec.get("src") or ""
        if src.startswith(("http://", "https://")):
            return None
        from ..core import media
        return media.waveform(src, self.cfg)

    def _marks_for(self, spec):
        """A song's key, like and rating, sent with it to the device we play on."""
        s = spec.get("song")
        if s is None or not s.key or s.key.startswith("guest|"):
            return {}
        st = self.state.song_stat(s.key)
        return {"key": s.key, "fav": bool(st.get("fav")), "rating": st.get("rating") or 0}

    def _on_marks_changed(self, kind):
        """A like or rating changed here (or came in from a sync): the device we play on shows it too."""
        if kind not in ("fav", "rate", "refresh", "load"):
            return
        s = self.current
        if s is None or not hasattr(self.e, "push_marks"):
            return
        m = self._marks_for({"song": s})
        if m:
            self.e.push_marks(m)

    def remote_request(self, cmd, sender, arg=None):
        """The device we're playing on asked for something: skip (its own Next / Previous buttons), it's
        playing its own music now ("left"), or a like or rating given there for the song ("mark")."""
        if self.output is None or self.output.id != "dev:" + (sender.get("id") or ""):
            return
        if cmd == "mark":
            a = arg if isinstance(arg, dict) else {}
            s = self.current
            if s is not None and s.key and a.get("key") == s.key:
                if a.get("kind") == "fav":
                    self.state.set_fav(s.key, bool(a.get("v")))
                elif a.get("kind") == "rate":
                    self.state.set_rating(s.key, a.get("v") or 0)
            return
        if cmd == "left":
            if hasattr(self.e, "go_away"):
                self.e.go_away("%s is playing its own music now. Press Play to take it back." % self.output.name)
        elif cmd == "next":
            self.next()
        elif cmd == "prev":
            self.prev()

    # ---------------- playing for another device (this one is the speaker) ----------------
    def guest_play(self, data, sender):
        if self.output is not None:
            self.set_output(None)
        if self.guest is None:
            self._saved = {"list": self.list, "order": self.order, "pos": self.pos, "label": self.source_label,
                           "position": self.position if self.current is not None else 0.0}
            if self._playing:
                self.pause()
        self.guest = {"from": dict(sender), "ended": False, "seen": time.monotonic()}
        self.guest_peaks = {}
        self._guest_timer.start()
        meta = data.get("meta") or {}
        s = guest_song(data["url"], meta, sender)
        self.guest["key"] = meta.get("key")          # the song's key over there: likes and ratings go to it
        self.state.seed_marks(s.key, meta.get("fav"), meta.get("rating"))
        self.list, self.order, self.pos = [s], [s], 0
        self.source_label = "From " + (sender.get("name") or "another device")
        self._track_changed(bool(data.get("play", True)), float(data.get("start") or 0))
        self.queue_changed.emit()
        self.guest_changed.emit()

    def guest_cmd(self, cmd, arg, sender):
        if not self.guest or (sender.get("id") or "") != self.guest["from"].get("id"):
            return
        self.guest["seen"] = time.monotonic()
        if cmd == "marks":                      # the other device's like / rating for its song changed
            s = self.current
            a = arg if isinstance(arg, dict) else {}
            if s is not None and s.remote and s.url == a.get("url"):
                self.state.seed_marks(s.key, a.get("fav"), a.get("rating"))
            return
        if cmd == "wave":
            s = self.current
            arg = arg if isinstance(arg, dict) else {}
            if s is not None and s.remote and s.url == arg.get("url"):
                try:
                    import numpy as np
                    data = base64.b64decode(arg.get("peaks") or "")
                    if data:
                        self.guest_peaks = {s.key: np.frombuffer(data, dtype=np.uint8).astype(np.float32) / 255.0}
                        self.wave_in.emit(s.key)
                except (ValueError, TypeError):
                    pass
            return
        if cmd == "play":
            self.play()
        elif cmd == "pause":
            self.pause()
        elif cmd == "seek":
            self.seek(float(arg or 0))
        elif cmd == "volume":
            self.set_volume(float(arg or 0))
        elif cmd == "stop":
            self.guest_end()

    def guest_state(self, sender_id):
        g = self.guest
        if not g or sender_id != g["from"].get("id"):
            return {"state": "stopped", "session": False}
        g["seen"] = time.monotonic()
        st = self.e.state()
        # still opening the song (it comes over the network): "loading", so the other device's seek bar
        # waits for the music instead of running ahead
        opening = getattr(getattr(self.e, "worker", None), "cur_pending", None) is not None
        state = ("loading" if opening else "playing") if self._playing else ("stopped" if self.cur_token is None else "paused")
        return {"state": state, "pos": st["pos"], "dur": st["dur"] or (self.current.dur if self.current else 0),
                "ended": g["ended"], "session": True}

    def guest_end(self, restore=True):
        """Stop being the other device's speaker; your own queue comes back (paused)."""
        if self.guest is None:
            return
        self.guest = None
        self.guest_peaks = {}
        self._guest_timer.stop()
        saved, self._saved = self._saved, None
        self.e.stop()
        self._playing = False
        self.cur_token = self.next_token = None
        if restore and saved:
            self.list, self.order, self.pos, self.source_label = saved["list"], saved["order"], saved["pos"], saved["label"]
            if self.current is not None:
                self._track_changed(False, saved["position"])
        self.queue_changed.emit()
        self.guest_changed.emit()
        self.state_changed.emit()

    def _tell_controller(self, cmd, arg=None):
        g = self.guest
        if not g or not self.link:
            return
        peer = self.link.peer_by_id(g["from"].get("id"))
        if peer:
            threading.Thread(target=self.link.tell, args=(peer, cmd), kwargs={"arg": arg}, daemon=True).start()

    def _guest_mark(self, kind, k, v):
        """You liked or rated the song another device plays through this one: it's that device's song, so
        the like or rating goes there (and shows here at once)."""
        s = self.current
        g = self.guest
        st = self.state.song_stat(k)
        if kind == "fav":
            st["fav"] = bool(v)
        else:
            st["rating"] = v
        self.state.emit(kind)
        if g and s is not None and s.key == k and g.get("key"):
            self._tell_controller("mark", {"key": g["key"], "kind": kind, "v": v})
        return {"type": kind, "k": k, "v": v}

    def _guest_watch(self):
        """The device we play for went quiet (closed, asleep, off the network): once nothing is playing
        any more, stop waiting for it and give you your own music back."""
        g = self.guest
        if not g:
            self._guest_timer.stop()
            return
        quiet = time.monotonic() - g.get("seen", 0) > GUEST_QUIET
        busy = self._playing and not g["ended"]
        if quiet and not busy:
            name = g["from"].get("name") or "the other device"
            self.guest_end(restore=True)
            self.message.emit("%s stopped answering, so your own music is back (paused)" % name)

    # ---------------- state ----------------
    @property
    def current(self):
        return self.order[self.pos] if 0 <= self.pos < len(self.order) else None

    @property
    def playing(self):
        return self._playing

    @property
    def position(self):
        return self.e.state()["pos"]

    @property
    def duration(self):
        d = self.e.state()["dur"]
        cur = self.current
        return d or (cur.dur if cur else 0)

    def up_next(self):
        return self.order[self.pos + 1:]

    def profile(self):
        return find_profile(self.state, self.settings.get("shuffleProfile") or "true")

    def make_order(self, songs, first=None, avoid_first=None, lap=False):
        prof = self.profile()
        cfg = prof.get("cfg")
        rest = []
        if cfg and not cfg.get("albumMode") and len(songs) > 2 * CHUNK:
            out, rest = profile_shuffle(songs, cfg, self.L, first=first, avoid_first=avoid_first, stop_after=CHUNK)
        else:
            out = shuffle_with(prof, songs, self.L, first=first, avoid_first=avoid_first)
        if lap:
            self._lap_rest = rest
        else:
            self._rest = rest
        return out

    def _extend(self):
        """Place the next few hundred songs of a big shuffled list."""
        if not self._rest or len(self.order) - self.pos > 50:
            return
        cfg = self.profile().get("cfg")
        if not cfg:
            from ..core.shuffle import true_shuffle
            self.order += true_shuffle(self._rest)
            self._rest = []
        else:
            out, self._rest = profile_shuffle(self._rest, cfg, self.L, context=self.order[-10:], stop_after=CHUNK)
            self.order += out
        self.queue_changed.emit()

    def relink(self):
        """The library was rebuilt (edits, rescans): point the queue at the new song objects."""
        by_path = self.L.by_path

        def fix(s):
            return s if s.remote else by_path.get(s.p, s)
        self.list = [fix(s) for s in self.list]
        self.order = [fix(s) for s in self.order]
        if self.pending_lap:
            self.pending_lap = [fix(s) for s in self.pending_lap]
        self.tokens = {k: fix(s) for k, s in self.tokens.items()}

    # ---------------- engine specs ----------------
    def _spec(self, s):
        token = next(self._ids)
        self.tokens[token] = s
        if len(self.tokens) > 64:
            for k in sorted(self.tokens)[:-32]:
                if k not in (self.cur_token, self.next_token):
                    self.tokens.pop(k, None)
        src = s.p if s.remote else fs_path(s.p)
        if not s.remote and os.name == "nt":
            src = src.replace("/", "\\")
        return {"id": token, "src": src, "dur": s.dur or 0, "speedable": bool(s.podcast or s.book),
                "speed": self.speed if (s.podcast or s.book) else 1.0, "song": s,
                "meta": {"title": s.title, "artist": s.artist, "album": s.album, "dur": s.dur or 0}}

    def _crossfade_for(self, a, b):
        cf = float(self.settings.get("crossfade") or 0)
        if not cf or a is None or b is None or a.podcast or b.podcast or getattr(a, "book", False) or \
                getattr(b, "book", False):
            return 0.0
        if self.settings.get("smartCrossfade", True) and a.albumKey == b.albumKey and a.track and b.track == a.track + 1 \
                and (a.disc or 0) == (b.disc or 0):
            return 0.0  # consecutive tracks of one album: keep it gapless
        return cf

    def _load_current(self, play=True, start=0.0):
        s = self.current
        if s is None:
            return
        spec = self._spec(s)
        self.cur_token = spec["id"]
        self.next_token = None
        self.e.load(spec, play, start)
        if play:
            self._playing = True
        self._prepare_next()

    def _prepare_next(self):
        n = self.compute_next()
        s = (n[1] or self.order)[n[0]] if n else None
        if s is None:
            self.next_token = None
            self.e.set_next(None)
            return
        if self.next_token is not None and self.tokens.get(self.next_token) is s:
            self.e.set_next(dict(self._spec_reuse(self.next_token, s)), self._crossfade_for(self.current, s))
            return
        spec = self._spec(s)
        self.next_token = spec["id"]
        self.e.set_next(spec, self._crossfade_for(self.current, s))

    def _spec_reuse(self, token, s):
        src = s.p if s.remote else fs_path(s.p)
        if not s.remote and os.name == "nt":
            src = src.replace("/", "\\")
        return {"id": token, "src": src, "dur": s.dur or 0, "speedable": bool(s.podcast or s.book),
                "speed": self.speed if (s.podcast or s.book) else 1.0, "song": s,
                "meta": {"title": s.title, "artist": s.artist, "album": s.album, "dur": s.dur or 0}}

    # ---------------- playing lists ----------------
    def play_list(self, songs, index=0, shuffle=None, label=""):
        songs = [s for s in songs if s is not None]
        if not songs:
            return
        if self.guest:
            # you chose your own music: no longer the other device's speaker. It's told at once, so it
            # stops there too (keeping its place) instead of waiting for us
            self._tell_controller("left")
            self.guest, self._saved, self.guest_peaks = None, None, {}
            self._guest_timer.stop()
            self.guest_changed.emit()
        shuffle = self.shuffle if shuffle is None else shuffle
        self.list = list(songs)
        self.source_label = label
        self.shuffle = shuffle
        self.pending_lap = None
        self.on_low_queue = None if not label.startswith("SmartDJ") else self.on_low_queue
        if shuffle:
            self.order = self.make_order(songs, first=songs[index] if index is not None and index >= 0 else None)
            self.pos = 0
        else:
            self._rest = []
            self.order = list(songs)
            self.pos = max(0, index or 0)
        self._track_changed(True)
        self.queue_changed.emit()
        self.modes_changed.emit()

    def shuffle_all(self, songs, label=""):
        self.play_list(songs, -1, shuffle=True, label=label)

    def set_shuffle(self, on):
        if on == self.shuffle:
            return
        self.shuffle = on
        self.pending_lap = None
        cur = self.current
        if on:
            self.order = self.make_order(self.list, first=cur)
            self.pos = 0 if cur else -1
        else:
            self._rest = []
            self.order = list(self.list)
            self.pos = self.order.index(cur) if cur in self.order else -1
        self._queue_edited()
        self.modes_changed.emit()

    def reshuffle(self):
        if not self.shuffle:
            return self.set_shuffle(True)
        cur = self.current
        self.order = self.make_order(self.list, first=cur)
        self.pos = 0 if cur else -1
        self.pending_lap = None
        self._queue_edited()

    def set_profile(self, pid):
        self.settings.save(shuffleProfile=pid)
        if self.shuffle:
            self.reshuffle()
        self.modes_changed.emit()

    def set_repeat(self, mode):
        self.repeat = mode
        self.pending_lap = None
        self._prepare_next()
        self.modes_changed.emit()
        self.persist()

    def cycle_repeat(self):
        self.set_repeat({"off": "all", "all": "one", "one": "off"}[self.repeat])

    # ---------------- transport ----------------
    def toggle(self):
        if self.current is None:
            return
        self.pause() if self._playing else self.play()

    def play(self):
        if self.current is None:
            return
        if self.cur_token is None:
            self._load_current(True, self.resume_point(self.current))
            self.state_changed.emit()
            return
        self._playing = True
        self.e.play()
        self.state_changed.emit()

    def pause(self):
        self._playing = False
        self.e.pause()
        self._save_pod_position(final=True)
        self.state_changed.emit()
        self.persist()

    def seek(self, t):
        d = self.duration or 1e9
        self.e.seek(max(0.0, min(t, d - 0.25)))
        self.seeked.emit()

    def set_volume(self, v):
        self.volume = max(0.0, min(1.0, v))
        self.e.set_volume(self.volume * self.duck)
        self.volume_changed.emit()
        self.settings["volume"] = self.volume
        self.persist()

    def set_duck(self, f):
        """Turn the music down to f (0..1) of your volume while other apps make sound (auto-duck)."""
        f = max(0.0, min(1.0, f))
        if abs(f - self.duck) > 0.005:
            self.duck = f
            self.e.set_volume(self.volume * self.duck)

    def set_speed(self, x):
        self.speed = x
        self.settings.save(speed=x)
        self.e.set_speed(x)
        self.state_changed.emit()

    def apply_audio_settings(self):
        self.e.set_eq(self.settings.get("eq"))
        if self.current is not None:
            self._prepare_next()

    # What plays after the current song when it ends by itself: (pos, new_order or None)
    def compute_next(self):
        if not self.order or self.guest:
            return None
        self._extend()
        if self.repeat == "one":
            return (self.pos, None)
        if self.sleep and self.sleep["mode"] == "track":
            return None
        if self.sleep and self.sleep["mode"] == "queue" and self.pos + 1 >= len(self.order):
            return None
        if self.pos + 1 < len(self.order):
            return (self.pos + 1, None)
        if self.repeat == "all":
            if self.pending_lap is None:
                self.pending_lap = self.make_order(self.list, avoid_first=self.current, lap=True) if self.shuffle \
                    else list(self.list)
            return (0, self.pending_lap)
        return None

    def peek_next(self):
        n = self.compute_next()
        return (n[1] or self.order)[n[0]] if n else None

    def next(self):
        if self.guest:
            return self._tell_controller("next")
        if not self.order:
            return
        self._extend()
        if self.pos + 1 < len(self.order):
            self.pos += 1
        elif self.repeat == "all":
            if self.pending_lap is None:
                self.compute_next()
            self.order, self.pending_lap = self.pending_lap or list(self.list), None
            self._rest, self._lap_rest = self._lap_rest, []
            self.pos = 0
            self.queue_changed.emit()
        else:
            self.pause()
            self.seek(0)
            return
        self._track_changed(True)
        self._after_advance()

    def prev(self):
        if self.guest and self.position <= 3:
            return self._tell_controller("prev")
        if self.position > 3 or self.pos <= 0:
            self.seek(0)
            return
        self.pos -= 1
        self._track_changed(True)

    def jump(self, i):
        if 0 <= i < len(self.order):
            self.pos = i
            self._track_changed(True)

    def play_next(self, songs):
        if not self.order:
            return self.play_list(songs, 0, shuffle=False)
        self.order[self.pos + 1:self.pos + 1] = songs
        self.list += [s for s in songs if s not in self.list]
        self._queue_edited()

    def add_to_queue(self, songs):
        if not self.order:
            return self.play_list(songs, 0, shuffle=False)
        self.order += songs
        self.list += [s for s in songs if s not in self.list]
        self._queue_edited()

    def remove_at(self, i):
        if i == self.pos or not 0 <= i < len(self.order):
            return
        self.order.pop(i)
        if i < self.pos:
            self.pos -= 1
        self._queue_edited()

    def move(self, src, dst):
        if src <= self.pos or dst <= self.pos or src == dst or not 0 <= src < len(self.order):
            return
        s = self.order.pop(src)
        self.order.insert(min(dst, len(self.order)), s)
        self._queue_edited()

    def clear_up_next(self):
        self._rest = []
        self.order = self.order[:self.pos + 1]
        self._queue_edited()

    def _queue_edited(self):
        self.pending_lap = None
        self._prepare_next()
        self.queue_changed.emit()
        self.persist()

    def _track_changed(self, autoplay=True, start=None):
        s = self.current
        if s is None:
            return
        if start is None:
            start = self.resume_point(s)
        self._load_current(autoplay, start)
        self.track_changed.emit()
        self.state_changed.emit()
        self.persist()

    def _after_advance(self):
        self.persist()
        if self.on_low_queue and len(self.order) - self.pos < 6:
            self.on_low_queue(self)

    # ---------------- engine events ----------------
    def _on_started(self, token):
        if token == self.cur_token:
            return
        if token == self.next_token:  # gapless / crossfade hand-over happened
            n = self.compute_next()
            if n is None:
                return
            if n[1] is not None:
                self.order = n[1]
                self.pending_lap = None
                self._rest, self._lap_rest = self._lap_rest, []
                self.queue_changed.emit()
            self.pos = n[0]
            self.cur_token, self.next_token = token, None
            self.track_changed.emit()
            self._prepare_next()
            self._after_advance()

    def _on_finished(self, token, secs, natural, pos=-1.0):
        s = self.tokens.get(token)
        if s is None or (s.key or "").startswith("guest|"):   # the other device counts its own plays
            return
        try:
            self.state.log_listen(s, secs, natural)
        except Exception:  # noqa: BLE001
            pass
        self.listened.emit(s, float(secs or 0), bool(natural))
        if s.podcast or s.book:
            # where it stopped (the engine already reports the next song's position)
            self._save_position(s, s.dur if natural else (pos if pos >= 0 else self.position), final=True)

    def _on_ended(self):
        if self.sleep and self.sleep["mode"] in ("track", "queue"):
            # Sleep timer: stop here, but have the next song ready for when you press play.
            self.sleep = None
            self.sleep_changed.emit()
            n = self.compute_next()
            self._playing = False
            if n is not None:
                if n[1] is not None:
                    self.order, self.pending_lap = n[1], None
                    self.queue_changed.emit()
                self.pos = n[0]
                self._track_changed(False)
            else:
                self.cur_token = None
            self.state_changed.emit()
            return
        n = self.compute_next()
        if n is None:
            self._playing = False
            self.cur_token = None
            if self.guest:
                self.guest["ended"] = True    # the device we play for moves on (it asks about every second)
            self.state_changed.emit()
            return
        if n[1] is not None:
            self.order = n[1]
            self.pending_lap = None
            self._rest, self._lap_rest = self._lap_rest, []
            self.queue_changed.emit()
        self.pos = n[0]
        self._track_changed(True)
        self._after_advance()

    def _on_failed(self, token, msg):
        s = self.tokens.get(token)
        name = s.title if s else "a song"
        self.message.emit("Can’t play “%s”: %s" % (name, msg))
        if token == self.cur_token:
            QTimer.singleShot(600, self._skip_broken)
        elif token == self.next_token:
            self.next_token = None

    def _skip_broken(self):
        if self.pos + 1 < len(self.order) or self.repeat == "all":
            self.next()
        else:
            self._playing = False
            self.state_changed.emit()

    def _on_state(self, playing):
        self._playing = playing
        self.state_changed.emit()

    # ---------------- sleep timer ----------------
    def set_sleep(self, mode, minutes=0):
        """mode: None | 'time' (minutes) | 'track' (end of this song) | 'queue' (end of the queue)."""
        self.sleep_timer.stop()
        self.e.cancel_sleep_fade()
        if mode == "time":
            at = now_ms() + int(minutes * 60000)
            self.sleep = {"mode": "time", "at": at, "minutes": minutes}
            self.sleep_timer.start(max(0, int(minutes * 60000) - 20000))
        elif mode in ("track", "queue"):
            self.sleep = {"mode": mode, "at": 0}
        else:
            self.sleep = None
        self._prepare_next()
        self.sleep_changed.emit()

    def _sleep_fade_now(self):
        if self.sleep and self.sleep["mode"] == "time":
            left = max(0.5, (self.sleep["at"] - now_ms()) / 1000)
            self.e.sleep_fade(left)

    def _on_slept(self):
        self.sleep = None
        self._playing = False
        self._save_pod_position(final=True)
        self.sleep_changed.emit()
        self.state_changed.emit()

    def sleep_label(self):
        if not self.sleep:
            return ""
        if self.sleep["mode"] == "track":
            return "After this song"
        if self.sleep["mode"] == "queue":
            return "After the queue"
        left = max(0, (self.sleep["at"] - now_ms()) // 1000)
        return "%d:%02d" % (left // 60, left % 60)

    # ---------------- podcasts and audiobooks ----------------
    def resumes(self, s):
        """Does this episode / book pick up where you left off? (Settings → Playback)"""
        if s is None:
            return False
        if s.podcast:
            return self.settings.get("resumePodcasts", True) is not False
        if getattr(s, "book", False):
            return self.settings.get("resumeBooks", True) is not False
        return False

    def resume_point(self, s):
        if not self.resumes(s):
            return 0.0
        p = self.state.positions.get(s.key)
        d = self.state.done.get(s.key)
        if d and d.get("v"):
            return 0.0
        if p and p.get("t", 0) > 5 and (not s.dur or p["t"] < s.dur - near_end(s.dur)):
            return float(p["t"])
        return 0.0

    def _save_position(self, s, t, final=False):
        if not s or not (s.podcast or getattr(s, "book", False)):
            return
        last = self.state.positions.get(s.key)
        if not final and last and abs(last.get("t", 0) - t) < 30:
            return
        try:
            self.state.append({"type": "pos", "k": s.key, "t": int(round(t))})
            if s.dur and t > s.dur - near_end(s.dur):
                self.state.append({"type": "done", "k": s.key, "v": True})
        except Exception:  # noqa: BLE001
            pass

    def _save_pod_position(self, final=False):
        s = self.current
        if s is not None and (s.podcast or getattr(s, "book", False)) and (self._playing or final):
            self._save_position(s, self.position, final)

    # ---------------- persistence ----------------
    def persist(self):
        self._persist_timer.start()

    def _persist_now(self):
        if self.guest:              # your own queue is put aside, not replaced
            self.settings.save()
            return
        keep = [s for s in self.list if not s.remote]
        order = [s for s in self.order if not s.remote]
        write_json(os.path.join(self.cfg, "state.json"), {
            "list": [s.p for s in keep], "order": [s.p for s in order],
            "pos": len([s for s in self.order[:max(0, self.pos)] if not s.remote]),
            "position": self.position or 0, "shuffle": self.shuffle, "repeat": self.repeat, "volume": self.volume,
            "label": self.source_label,
        })
        self.settings.save()

    def restore(self):
        st = read_json(os.path.join(self.cfg, "state.json"))
        if not st:
            return
        get = self.L.by_path.get
        self.list = [s for s in map(get, st.get("list") or []) if s]
        self.order = [s for s in map(get, st.get("order") or []) if s]
        self.pos = min(int(st.get("pos") or 0), len(self.order) - 1)
        self.shuffle = bool(st.get("shuffle"))
        self.repeat = st.get("repeat") or "off"
        self.source_label = st.get("label") or ""
        if self.current is not None:
            self._load_current(False, float(st.get("position") or 0))
        self.queue_changed.emit()
        self.track_changed.emit()
        self.modes_changed.emit()
