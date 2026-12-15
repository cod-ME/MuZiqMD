"""Visualiser: frequency bars, a mirrored spectrum or an oscilloscope line, drawn from what
you're hearing right now (in step with the speakers, not the decoder). Settings → Look turns
it on or off; right-click it to change the style; double-click for full screen."""
import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QMenu, QWidget

from .metrics import px

STYLES = {"bars": "Bars", "mirror": "Mirrored", "wave": "Wave"}


class Visualizer(QWidget):
    def __init__(self, ctx, bands=40, compact=False):
        """bands=None: as many bars as fit the width."""
        super().__init__()
        self.ctx, self.fixed_bands, self.compact = ctx, bands, compact
        self.bands = bands or 48
        self.data = np.zeros(self.bands, dtype=np.float32)
        self.prev = None
        self.wave = None
        self.on_double_click = None
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, False)
        self.setToolTip("Visualiser — double-click for full screen, right-click for styles")
        self.timer = QTimer(self)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self._tick)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        ctx.player.state_changed.connect(self._sync_timer)
        ctx.bridge.shown.connect(self._sync_timer)       # minimised: stop drawing

    def style_(self):
        return self.ctx.settings.get("vizStyle") or "bars"

    def showEvent(self, e):
        super().showEvent(e)
        self._sync_timer()

    def hideEvent(self, e):
        super().hideEvent(e)
        self.timer.stop()

    def _sync_timer(self, *a):
        win = getattr(self.ctx, "win", None)
        try:
            shown = self.isVisible() and (win is None or not hasattr(win, "on_screen") or win.on_screen()
                                          or self.window() is not win)
        except RuntimeError:
            return
        if shown and self.ctx.player.playing:
            self.timer.start()
        else:
            self.timer.stop()
            # let the bars settle back down
            self.data = self.data * 0
            self.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.fixed_bands is None:
            n = int(max(24, min(160, self.width() // max(6, px(9)))))
            if n != self.bands:
                self.bands = n
                self.data = np.zeros(n, dtype=np.float32)
                self.prev = None

    def _tick(self):
        e = self.ctx.engine
        if self.style_() == "wave":
            self.wave = e.waveform(min(2048, max(256, self.width() * 2)))
        else:
            raw = e.spectrum(self.bands, smooth=False)
            prev = self.prev
            if prev is not None and len(prev) == len(raw):
                raw = np.where(raw > prev, raw, prev * 0.86 + raw * 0.14)
            self.prev = self.data = raw
        self.update()

    def mouseDoubleClickEvent(self, e):
        if self.on_double_click:
            self.on_double_click()
        else:
            self.ctx.win.show_viz_fullscreen()

    def _menu(self, pos):
        m = QMenu(self)
        m.addSection("Visualiser")
        for k, name in STYLES.items():
            a = m.addAction(name, lambda k=k: self._set(k))
            a.setCheckable(True)
            a.setChecked(self.style_() == k)
        m.addSeparator()
        if self.window() is self.ctx.win:
            win = self.ctx.win
            m.addAction("Back to the page" if win.viz_max is not None else "Maximise (keeps the player bar)", win.toggle_viz_max)
            m.addAction("Full screen", lambda: self.ctx.win.show_viz_fullscreen())
        m.addAction("Turn the visualiser off", lambda: self.ctx.win.set_visualizer(False))
        m.exec(self.mapToGlobal(pos))

    def _set(self, k):
        self.ctx.settings["vizStyle"] = k
        self.ctx.settings.save()
        self.update()

    def paintEvent(self, ev):
        pal = self.ctx.pal
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect())
        acc = QColor(pal.accent)
        top = QColor(pal.accent_ink)
        st = self.style_()
        if st == "wave":
            w = self.wave
            pen = QPen(acc, max(1.0, px(2) * 0.9))
            p.setPen(pen)
            if w is None or not len(w):
                p.drawLine(QPointF(0, r.center().y()), QPointF(r.width(), r.center().y()))
                return
            path = QPainterPath()
            n = len(w)
            amp = r.height() * 0.45
            step = max(1, n // max(1, int(r.width())))
            xs = np.arange(0, n, step)
            for j, i in enumerate(xs):
                x = r.width() * i / (n - 1)
                y = r.center().y() - float(np.clip(w[i], -1, 1)) * amp
                if j == 0:
                    path.moveTo(x, y)
                else:
                    path.lineTo(x, y)
            p.drawPath(path)
            return
        n = len(self.data)
        gap = max(1.0, r.width() / n * (0.28 if not self.compact else 0.34))
        bw = max(1.0, (r.width() - gap * (n - 1)) / n)
        g = QLinearGradient(0, r.bottom(), 0, r.top())
        g.setColorAt(0, acc)
        g.setColorAt(1, top)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(g)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        # every bar in one call (worked out with numpy), instead of one rounded shape at a time
        hs = np.maximum(px(2), np.asarray(self.data, dtype=np.float32) * r.height())
        xs = np.arange(n, dtype=np.float32) * (bw + gap)
        ys = (r.center().y() - hs / 2) if st == "mirror" else (r.bottom() - hs)
        p.drawRects([QRectF(x, y, bw, h) for x, y, h in zip(xs.tolist(), ys.tolist(), hs.tolist())])
