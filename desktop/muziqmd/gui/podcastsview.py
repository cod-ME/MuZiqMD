"""Podcasts: your shows, search, episodes (stream or download), resume points
and played marks (synced with your other devices)."""
from datetime import datetime

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QProgressBar,
                               QVBoxLayout, QWidget)

from ..core.online import search_podcasts
from ..core.util import fmt_dur, plural
from . import icons
from .bar import ArtButton
from .pages import CoverGrid
from .widgets import Card, IconButton, ScrollPage, button, label
from .metrics import px


class _Fake:
    """Enough of a Song for the art cache (a show's picture)."""

    def __init__(self, image, key):
        self.image, self.remote, self.podcast, self.albumKey, self.key = image, True, True, key, key
        self.t, self.cv, self.artCache, self.artOverride = {}, None, None, None
        self.video, self.book, self.p, self.title, self.artist, self.album = False, False, "", "", "", ""


class PodcastsPage(ScrollPage):
    def __init__(self, ctx, arg=None):
        super().__init__()
        self.ctx = ctx
        self.refresh()

    def refresh(self):
        self.clear()
        ctx = self.ctx
        self.lay.addWidget(label("Podcasts", "PageTitle"))
        row = QHBoxLayout()
        self.q = QLineEdit()
        self.q.setObjectName("Search")
        self.q.setPlaceholderText("Find a podcast by name, or paste a feed address")
        self.q.addAction(icons.icon("search", ctx.pal.faint, 16), QLineEdit.ActionPosition.LeadingPosition)
        self.q.returnPressed.connect(self.search)
        row.addWidget(self.q, 1)
        row.addWidget(button("Search", "primary", None, ctx, self.search))
        w = QWidget()
        w.setLayout(row)
        self.lay.addWidget(w)
        self.results = QVBoxLayout()
        rw = QWidget()
        rw.setLayout(self.results)
        self.lay.addWidget(rw)
        subs = ctx.core.podcasts.subs()
        self.lay.addWidget(label("Your shows", "SectionTitle", wrap=True))
        if subs:
            grid = CoverGrid(ctx, 160, scroll=False)
            grid.set_items([{"title": s.get("title") or s["url"], "sub": "", "song": _Fake(s.get("image"), "pod|" + s["id"]),
                             "route": "podcast/" + s["id"], "seed": s["id"]} for s in subs])
            self.lay.addWidget(grid)
        else:
            self.lay.addWidget(label("Search above to subscribe. Subscriptions, positions and “played” marks sync to your "
                                     "other devices.", muted=True, wrap=True))
        local = ctx.L.podcasts
        if local:
            self.lay.addWidget(label("From your folders", "SectionTitle", wrap=True))
            self.lay.addWidget(button("%s in your podcast folders" % plural(len(local), "episode"), "ghost",
                                      on=lambda: ctx.go("group/genre/Podcast")), 0, Qt.AlignmentFlag.AlignLeft)
        self.lay.addStretch(1)

    def search(self):
        term = self.q.text().strip()
        if not term:
            return
        while self.results.count():
            it = self.results.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        if term.startswith(("http://", "https://")) or term.endswith((".xml", ".rss")) or "/feed" in term:
            self.subscribe(term)
            return
        self.results.addWidget(label("Searching…", muted=True))

        def show(rs):
            while self.results.count():
                it = self.results.takeAt(0)
                if it.widget():
                    it.widget().deleteLater()
            if not rs:
                self.results.addWidget(label("No podcasts found.", muted=True))
            for r in rs[:12]:
                c = Card()
                h = QHBoxLayout()
                a = ArtButton(self.ctx, 56)
                a.set_song(_Fake(r.get("image"), r["url"]))
                h.addWidget(a)
                v = QVBoxLayout()
                v.addWidget(label(r["title"] or "", "SubTitle"))
                v.addWidget(label(" · ".join(x for x in [r.get("author"), r.get("genre")] if x), muted=True))
                h.addLayout(v, 1)
                h.addWidget(button("Subscribe", "primary", None, self.ctx, lambda _=False, u=r["url"], t=r["title"]:
                                   self.subscribe(u, t)))
                c.lay.addLayout(h)
                self.results.addWidget(c)
        self.ctx.run_bg(lambda: search_podcasts(term), done=show)

    def subscribe(self, url, title=""):
        self.ctx.toast("Adding podcast…")
        self.ctx.run_bg(lambda: self.ctx.core.podcasts.subscribe(url, title),
                        done=lambda f: (self.ctx.toast("Subscribed to " + (f.get("title") or "the podcast")),
                                        self.ctx.go("podcast/" + f["id"])),
                        error=lambda e: self.ctx.toast("Couldn’t add that podcast: %s" % e))


class EpisodeRow(QWidget):
    def __init__(self, page, feed, ep):
        super().__init__()
        self.page, self.feed, self.ep = page, feed, ep
        ctx = page.ctx
        pod = ctx.core.podcasts
        lay = QHBoxLayout(self)
        lay.setContentsMargins(px(4), px(6), px(4), px(6))
        v = QVBoxLayout()
        v.setSpacing(px(2))
        played = pod.played(ep["key"])
        t = label(ep["title"], "SubTitle")
        t.setWordWrap(True)
        if played:
            t.setProperty("muted", True)
            # heard to the end: a tick in front of the title
            tick = QLabel()
            tick.setPixmap(icons.tick_badge(ctx.pal.accent, ctx.pal.on_accent, 18))
            tick.setToolTip("Played")
            tick.setAccessibleName("Played")
            tr = QHBoxLayout()
            tr.setSpacing(px(8))
            tr.addWidget(tick, 0, Qt.AlignmentFlag.AlignTop)
            tr.addWidget(t, 1)
            v.addLayout(tr)
        else:
            v.addWidget(t)
        bits = []
        if ep.get("date"):
            bits.append(datetime.fromtimestamp(ep["date"] / 1000).strftime("%d %b %Y").lstrip("0"))
        if ep.get("dur"):
            bits.append(fmt_dur(ep["dur"]))
        pos = ctx.state.positions.get(ep["key"])
        if played:
            bits.append("Played")
        elif pos and pos.get("t", 0) > 5:
            bits.append("%s left" % fmt_dur(max(0, (ep.get("dur") or 0) - pos["t"])) if ep.get("dur") else "Started")
        v.addWidget(label(" · ".join(bits), muted=True))
        if ep.get("notes"):
            n = label(ep["notes"][:220].replace("\n", " ") + ("…" if len(ep["notes"]) > 220 else ""), faint=True, wrap=True)
            v.addWidget(n)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setTextVisible(False)
        self.progress.setMaximumHeight(px(6))
        self.progress.hide()
        v.addWidget(self.progress)
        lay.addLayout(v, 1)
        lay.addWidget(IconButton(ctx, "play", "Play", 22, self.play))
        # download → (progress + cancel) → a "Downloaded" mark that can't be clicked again
        self.dl = IconButton(ctx, "download", "Download", 20, self.download)
        self.cancel_btn = IconButton(ctx, "close", "Stop downloading", 18, lambda: pod.cancel_download(self.feed, self.ep))
        self.done_mark = QLabel()
        self.done_mark.setPixmap(icons.pixmap("check", ctx.pal.accent, 20))
        self.done_mark.setToolTip("Downloaded — plays from this computer. To remove it: ⋯ → Delete download")
        self.done_mark.setFixedSize(px(32), px(32))
        self.done_mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        for w in (self.dl, self.cancel_btn, self.done_mark):
            lay.addWidget(w)
        lay.addWidget(IconButton(ctx, "more", "More", 20, self.menu))
        self.timer = QTimer(self)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self._show_state)
        self._show_state()

    def play(self):
        songs = self.page.songs()
        idx = next((i for i, s in enumerate(songs) if s.key == self.ep["key"]), 0)
        self.page.ctx.play(songs, idx, label=self.feed.get("title") or "Podcast", shuffle=False)

    def _show_state(self):
        try:
            st = self.page.ctx.core.podcasts.download_state(self.feed, self.ep)
        except RuntimeError:
            return
        busy = isinstance(st, float)
        self.dl.setVisible(st is None)
        self.cancel_btn.setVisible(busy)
        self.done_mark.setVisible(st == "done")
        self.progress.setVisible(busy)
        if busy:
            self.progress.setValue(int(1000 * st))
            if not self.timer.isActive():
                self.timer.start()
        elif self.timer.isActive():
            self.timer.stop()

    def download(self):
        ctx, pod = self.page.ctx, self.page.ctx.core.podcasts
        if pod.download_state(self.feed, self.ep) is not None:
            return      # already downloaded, or downloading now
        title = self.ep["title"]
        page = self.page

        def finished(ok):
            if ok:
                ctx.toast("Downloaded “%s”" % title)
            try:
                page.refresh()
            except RuntimeError:
                pass

        def failed(e):
            if str(e) != "cancelled":
                ctx.toast("Download failed: %s" % e)
            try:
                page.refresh()
            except RuntimeError:
                pass
        ctx.run_bg(lambda: pod.download(self.feed, self.ep), done=finished, error=failed)
        QTimer.singleShot(50, self._show_state)

    def menu(self):
        ctx, pod = self.page.ctx, self.page.ctx.core.podcasts
        m = QMenu(self)
        played = pod.played(self.ep["key"])
        a = QAction("Mark as not played" if played else "Mark as played", m)
        a.triggered.connect(lambda: (pod.set_played(self.ep["key"], not played), self.page.refresh()))
        m.addAction(a)
        song = pod.song(self.feed, self.ep)
        a = QAction("Play next", m)
        a.triggered.connect(lambda: ctx.play_next([song]))
        m.addAction(a)
        a = QAction("Add to queue", m)
        a.triggered.connect(lambda: ctx.enqueue([song]))
        m.addAction(a)
        if pod.local_path(self.feed, self.ep):
            a = QAction("Delete download", m)
            a.triggered.connect(lambda: (pod.delete_download(self.feed, self.ep), self.page.refresh()))
            m.addAction(a)
        m.exec(self.mapToGlobal(self.rect().center()))


class PodcastPage(ScrollPage):
    def __init__(self, ctx, sid):
        super().__init__()
        self.ctx, self.sid = ctx, sid
        self.feed = None
        self.hide_played = False
        self.sub = next((s for s in ctx.core.podcasts.subs() if s["id"] == sid), None)
        self.lay.addWidget(label("Loading…", muted=True))
        if self.sub:
            self.load(False)
        else:
            self.clear()
            self.lay.addWidget(label("You’re not subscribed to this podcast.", muted=True))

    def load(self, force):
        self.ctx.run_bg(lambda: self.ctx.core.podcasts.feed(self.sub, force), done=self._got,
                        error=lambda e: (self.clear(), self.lay.addWidget(label("Couldn’t load the feed: %s" % e, muted=True))))

    def _got(self, feed):
        self.feed = feed
        self.refresh()

    def songs(self):
        pod = self.ctx.core.podcasts
        return [pod.song(self.feed, e) for e in self.feed["episodes"]]

    def refresh(self):
        if not self.feed:
            return
        v = self.verticalScrollBar().value()
        self.clear()
        ctx, f = self.ctx, self.feed
        head = QHBoxLayout()
        head.setSpacing(px(18))
        art = ArtButton(ctx, 150)
        art.set_song(_Fake(f.get("image"), "pod|" + f["id"]))
        head.addWidget(art)
        info = QVBoxLayout()
        info.addStretch(1)
        info.addWidget(label(f.get("title") or "", "PageTitle", wrap=True))
        info.addWidget(label(" · ".join(x for x in [f.get("author"), plural(len(f["episodes"]), "episode")] if x), muted=True))
        btns = QHBoxLayout()
        unplayed = [s for s in self.songs() if not ctx.core.podcasts.played(s.key)]
        btns.addWidget(button("Play latest", "primary", "play", ctx, lambda: unplayed and ctx.play(unplayed, 0, label=f["title"],
                                                                                                   shuffle=False)))
        btns.addWidget(button("Refresh", None, "refresh", ctx, lambda: self.load(True)))
        hp = button("Show played" if self.hide_played else "Hide played", "ghost", on=self._toggle_played)
        btns.addWidget(hp)
        btns.addWidget(button("Unsubscribe", "danger", on=self.unsubscribe))
        btns.addStretch(1)
        info.addLayout(btns)
        head.addLayout(info, 1)
        hw = QWidget()
        hw.setLayout(head)
        self.lay.addWidget(hw)
        if f.get("description"):
            self.lay.addWidget(label(f["description"][:600], muted=True, wrap=True))
        pod = ctx.core.podcasts
        shown = 0
        for ep in f["episodes"]:
            if self.hide_played and pod.played(ep["key"]):
                continue
            self.lay.addWidget(EpisodeRow(self, f, ep))
            shown += 1
            if shown >= 150:
                break
        self.lay.addStretch(1)
        self.verticalScrollBar().setValue(v)

    def _toggle_played(self):
        self.hide_played = not self.hide_played
        self.refresh()

    def unsubscribe(self):
        if self.ctx.confirm("Unsubscribe?", "“%s” will be removed on all your synced devices. Downloaded episodes are deleted "
                            "from this computer." % (self.feed or {}).get("title", ""), "Unsubscribe", danger=True):
            self.ctx.core.podcasts.unsubscribe(self.sub)
            self.ctx.go("podcasts")
