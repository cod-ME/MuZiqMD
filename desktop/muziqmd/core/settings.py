"""Settings (settings.json in the config folder; same keys as the Android app)."""
import copy
import locale
import os

from .lyrics import DEFAULT_ORDER
from .store import read_json, write_json

EQ_FREQS = [31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]
EQ_PRESETS = {
    "Flat": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    "Bass boost": [6, 5, 4, 2, 0, 0, 0, 0, 0, 0],
    "Bass cut": [-6, -5, -3, -1, 0, 0, 0, 0, 0, 0],
    "Treble boost": [0, 0, 0, 0, 0, 1, 2, 4, 5, 6],
    "Vocal": [-2, -2, -1, 1, 3, 4, 3, 1, 0, -1],
    "Rock": [4, 3, 1, -1, -2, -1, 1, 3, 4, 4],
    "Pop": [-1, 1, 3, 4, 3, 0, -1, -1, 1, 2],
    "Jazz": [3, 2, 1, 2, -1, -1, 0, 1, 2, 3],
    "Classical": [4, 3, 2, 1, 0, 0, 0, 2, 3, 4],
    "Electronic": [5, 4, 1, 0, -2, 1, 0, 1, 4, 5],
    "Hip-hop": [5, 4, 2, 3, -1, -1, 1, 0, 2, 3],
    "Loudness": [5, 3, 0, 0, -1, 0, -1, 0, 3, 5],
    "Spoken word": [-4, -3, -1, 1, 3, 4, 4, 2, 0, -3],
}


def _currency():
    try:
        loc = (locale.getlocale()[0] or os.environ.get("LANG") or "")
    except ValueError:
        loc = os.environ.get("LANG") or ""
    return "GBP" if any(x in loc for x in ("GB", "IE", "UK")) else "USD"


DEFAULTS = {
    "roots": [], "scanOnStart": True, "guessFromFolders": True, "updateCheck": True, "autoUpdate": False,
    "plugins": {}, "pluginCatalogue": "",
    "lyricsOrder": list(DEFAULT_ORDER), "lyricsOff": [], "musixmatchKey": "",
    "currency": None, "service": "spotify", "price": None,
    "theme": "dark", "accent": "fuchsia", "customAccent": "#ff4fa3",
    "columns": ["track", "title", "artist", "album", "year", "genre", "duration", "plays"],
    "songSort": [{"field": "artist", "dir": 1}, {"field": "year", "dir": 1}, {"field": "album", "dir": 1},
                 {"field": "track", "dir": 1}],
    "peers": [], "autoSync": True, "syncEvery": 15,
    "crossfade": 0, "smartCrossfade": True, "skipFade": True,
    "eq": {"on": False, "preset": "Flat", "preamp": 0, "gains": [0] * 10},
    "shuffleProfile": "true",
    "autoArt": True, "autoLyrics": True, "autoMoods": True, "onlineDj": True, "wifiOnly": True, "lastfmKey": "",
    "podcastRoots": [], "volume": 1.0, "speed": 1.0,
    # your own moods, offered next to the built-in ones when tagging songs; built-in ones you removed
    "customMoods": [], "hiddenMoods": [],
    # play the sound of video files found in your folders (mkv, mp4, avi...)
    "videoFiles": True,
    # folders whose files are audiobooks; resume where you left off in podcasts / audiobooks
    "audiobookRoots": [], "resumePodcasts": True, "resumeBooks": True,
    # where downloaded podcast episodes go ("" = MuZiqMD's data folder); not synced (each device its own)
    "downloadDir": "",
    # small covers in song lists, the visualiser, lists follow the playing song
    "thumbs": True, "visualizer": True, "vizStyle": "bars", "followPlaying": True,
    # lower the music while other apps (games, calls, browser, microphone) make sound
    "autoDuck": False, "duckLevel": 0.35, "duckMic": False, "duckOtherDb": -30.0, "duckVoice": False,
    "duckVoiceDb": -45.0, "duckVoiceAsked": False,
    # seconds the seek buttons jump (music; podcasts/audiobooks use 15 back / 30 forward)
    "seekStep": 10,
    # the page the app opens on ("now": Now playing, "last": where you left off); the waveform in the
    # seek bar; the lyrics panel beside the page; how far (%) a section is dragged before it fills the window
    "startPage": "now", "waveformSeek": True, "lyricsPanel": True, "fillAt": 85,
    # sidebar sections, top to bottom, and the ones you've hidden
    "navOrder": ["songs", "browse", "dj", "podcasts", "books", "stats", "playlists", "favs", "folders"], "navHidden": [],
    # interface size: "auto" (follows the desktop's text size) or a factor such as 1.25
    "uiScale": "auto",
    # sizes and hidden sections of the window layout
    "layout": {},
    # desktop only
    "window": None, "sidebarFolders": True, "closeToTray": False,
}


class Settings(dict):
    def __init__(self, cfg):
        super().__init__(copy.deepcopy(DEFAULTS))
        self.path = os.path.join(cfg, "settings.json")
        saved = read_json(self.path, {}) or {}
        if isinstance(saved, dict):
            self.update(saved)
        if not self.get("currency"):
            self["currency"] = _currency()
        eq = dict(DEFAULTS["eq"], **(self.get("eq") or {}))
        if len(eq.get("gains") or []) != 10:
            eq["gains"] = [0] * 10
        self["eq"] = eq
        self.listeners = []

    def for_this_session(self, **values):
        """Use these values until the app closes, without saving them (safe mode)."""
        self.kept = getattr(self, "kept", None) or {}
        for k, v in values.items():
            self.kept.setdefault(k, self.get(k))
            self[k] = v

    def on(self, fn):
        self.listeners.append(fn)

    def save(self, **patch):
        self.update(patch)
        data = {k: v for k, v in self.items()}
        # values changed for this session only (safe mode) are saved as they were before
        data.update({k: v for k, v in (getattr(self, "kept", None) or {}).items() if k not in patch})
        for k in patch:
            (getattr(self, "kept", None) or {}).pop(k, None)
        write_json(self.path, data)
        for fn in list(self.listeners):
            fn(set(patch))
