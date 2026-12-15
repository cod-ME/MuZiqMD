"""Works out a song's waveform and chapters in the background and announces them (ready signal)."""
import collections

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from ..core import media
from ..core.util import fs_path


class _Job(QRunnable):
    def __init__(self, svc, s):
        super().__init__()
        self.svc, self.key, self.path, self.remote = svc, s.key, fs_path(s.p), s.remote

    def run(self):
        if self.remote:
            return
        try:
            ch = media.chapters(self.path)
        except Exception:  # noqa: BLE001
            ch = []
        self.svc._emit.emit(self.key, "chapters", ch)
        if self.svc.want_wave():
            try:
                w = media.waveform(self.path, self.svc.cfg)
            except Exception:  # noqa: BLE001
                w = None
            self.svc._emit.emit(self.key, "wave", w)


class MediaInfo(QObject):
    ready = Signal(str, str, object)     # song key, "wave" | "chapters", value
    _emit = Signal(str, str, object)

    def __init__(self, settings, cfg):
        super().__init__()
        self.settings, self.cfg = settings, cfg
        self.mem = collections.OrderedDict()   # (key, what) -> value
        self.pool = QThreadPool()
        self.pool.setMaxThreadCount(1)
        self._emit.connect(self._got)

    def want_wave(self):
        return self.settings.get("waveformSeek", True) is not False

    def get(self, key, what):
        return self.mem.get((key, what))

    def request(self, s):
        """Announce the song's chapters and waveform: at once if known, else when worked out."""
        if s is None or s.remote:
            return
        have_c = (s.key, "chapters") in self.mem
        have_w = (s.key, "wave") in self.mem or not self.want_wave()
        if have_c:
            self.ready.emit(s.key, "chapters", self.mem[(s.key, "chapters")])
        if (s.key, "wave") in self.mem and self.want_wave():
            self.ready.emit(s.key, "wave", self.mem[(s.key, "wave")])
        if not (have_c and have_w):
            self.pool.start(_Job(self, s))

    def _got(self, key, what, value):
        self.mem[(key, what)] = value
        while len(self.mem) > 400:
            self.mem.popitem(last=False)
        self.ready.emit(key, what, value)
