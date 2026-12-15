"""Cover art: loaded and scaled off the GUI thread, cached in memory."""
import collections
import hashlib
import os

from PySide6.QtCore import QObject, QRectF, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPixmap

from ..core import tags
from ..core.online import NetError, download
from ..core.util import fs_path, hash16
from . import icons


class _Emitter(QObject):
    done = Signal(str, QImage)


class _Job(QRunnable):
    def __init__(self, key, kind, src, size, cfg, emitter):
        super().__init__()
        self.key, self.kind, self.src, self.size, self.cfg, self.emitter = key, kind, src, size, cfg, emitter

    def run(self):
        img = QImage()
        try:
            if self.kind == "embedded":
                pic = tags.read_picture(fs_path(self.src))
                if pic:
                    img.loadFromData(pic[0])
            elif self.kind == "url":
                path = os.path.join(self.cfg, "cache", "img", hashlib.sha1(self.src.encode()).hexdigest()[:20] + ".img")
                if not os.path.exists(path):
                    try:
                        download(self.src, path, limit=8 << 20, timeout=20)
                    except NetError:
                        pass
                if os.path.exists(path):
                    img.load(path)
            else:
                img.load(fs_path(self.src))
        except Exception:  # noqa: BLE001
            img = QImage()
        if not img.isNull():
            img = img.scaled(self.size, self.size, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                             Qt.TransformationMode.SmoothTransformation)
            if img.width() != img.height():
                s = min(img.width(), img.height())
                img = img.copy((img.width() - s) // 2, (img.height() - s) // 2, s, s)
        self.emitter.done.emit(self.key, img)


class ArtCache(QObject):
    ready = Signal(str)   # cache key

    def __init__(self, library, cfg):
        super().__init__()
        self.L, self.cfg = library, cfg
        self.mem = collections.OrderedDict()
        self.bytes = 0          # pixels held in memory (4 bytes each)
        self.pending = set()
        self.missing = set()
        self.pool = QThreadPool()
        self.pool.setMaxThreadCount(3)
        self.emitter = _Emitter()
        self.emitter.done.connect(self._done)

    def source(self, s):
        if getattr(s, "image", None) and s.remote:
            return ("url", s.image)
        if s.podcast and getattr(s, "image", None):
            return ("url", s.image)
        return self.L.art_source(s)

    def key_for(self, s, size):
        src = self.source(s)
        if not src:
            return None
        return "%s|%s|%d" % (src[0], src[1], size)

    def get(self, s, size):
        """QPixmap (logical size `size`, 2x pixels) or None while it loads / when there's no art."""
        if s is None:
            return None
        src = self.source(s)
        if not src:
            return None
        px = int(size * 2)
        key = "%s|%s|%d" % (src[0], src[1], px)
        pm = self.mem.get(key)
        if pm is not None:
            self.mem.move_to_end(key)
            return pm
        if key in self.missing:
            # Embedded art missing (e.g. unreadable): fall back to the folder cover / download.
            if src[0] == "embedded" and (s.cv or s.artCache):
                alt = ("file", s.cv or os.path.join(self.cfg, s.artCache))
                key2 = "%s|%s|%d" % (alt[0], alt[1], px)
                if key2 in self.mem:
                    return self.mem[key2]
                if key2 not in self.pending and key2 not in self.missing:
                    self.pending.add(key2)
                    self.pool.start(_Job(key2, alt[0], alt[1], px, self.cfg, self.emitter))
            return None
        if key not in self.pending:
            self.pending.add(key)
            self.pool.start(_Job(key, src[0], src[1], px, self.cfg, self.emitter))
        return None

    def thumb(self, s, size):
        """A small cover for song lists, shared by every song of the album (one read per album)."""
        if s is None:
            return None
        k = "alb|%s|%d" % (s.albumKey, size)
        pm = self.mem.get(k)
        if pm is not None:
            self.mem.move_to_end(k)
            return pm
        if k in self.missing:
            return None
        src = self.source(s)
        if not src:
            return None
        if k not in self.pending:
            self.pending.add(k)
            self.pool.start(_Job(k, src[0], src[1], int(size * 2), self.cfg, self.emitter))
        return None

    def _done(self, key, img):
        self.pending.discard(key)
        if img.isNull():
            self.missing.add(key)
        else:
            pm = QPixmap.fromImage(img)
            pm.setDevicePixelRatio(2.0)
            old = self.mem.pop(key, None)
            if old is not None:
                self.bytes -= _size(old)
            self.mem[key] = pm
            self.bytes += _size(pm)
            self.trim(self.BUDGET)
        self.ready.emit(key)

    # Covers kept in memory, by the space their pixels take rather than how many there are: scrolling
    # through every album used to keep them all (130 MB for 360 albums). The ones used least recently
    # go first; they load again from disk (off the GUI thread) if they come back on screen.
    BUDGET = 40 << 20

    def trim(self, budget):
        while self.bytes > budget and len(self.mem) > 1:
            _, pm = self.mem.popitem(last=False)
            self.bytes -= _size(pm)
        if not self.mem:
            self.bytes = 0

    def forget(self):
        self.mem.clear()
        self.bytes = 0
        self.missing.clear()


def _size(pm):
    return pm.width() * pm.height() * 4


def placeholder(seed, size, pal):
    """A soft tile in a colour derived from the album, with a note on it."""
    h = int(hash16(seed or "x")[:4], 16) % 360
    dpr = 2.0
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    g = QLinearGradient(0, 0, size, size)
    sat, val = (60, 235) if pal.light else (70, 70)
    g.setColorAt(0, QColor.fromHsv(h, sat, val))
    g.setColorAt(1, QColor.fromHsv((h + 40) % 360, sat + 20, val - 18 if not pal.light else val - 12))
    p.fillRect(QRectF(0, 0, size, size), g)
    ic = icons.pixmap("note", pal.muted if pal.light else "#b9b0c9", max(12, int(size * 0.36)), raw=True)
    w = ic.width() / ic.devicePixelRatio()
    p.setOpacity(0.7)
    p.drawPixmap(int((size - w) / 2), int((size - w) / 2), ic)
    p.end()
    return pm


def draw_cover(painter, rect, pm, radius=8):
    path = QPainterPath()
    path.addRoundedRect(QRectF(rect), radius, radius)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    painter.setClipPath(path)
    painter.drawPixmap(rect, pm)
    painter.restore()
