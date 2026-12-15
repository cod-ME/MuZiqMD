"""Audiobooks: every book in your library (folders marked as audiobooks in Settings → Library,
.m4b files, or the genre "Audiobook"), with where you stopped. Press Continue to carry on from
that chapter and second; chapters always play in order."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QProgressBar, QVBoxLayout, QWidget

from ..core.util import fmt_dur, plural
from . import icons
from .metrics import px
from .pages import CoverGrid
from .songtable import SongListPanel
from .widgets import ScrollPage, button, label


def books(L):
    """{albumKey: [chapters in order]}"""
    out = {}
    for s in L.books:
        out.setdefault(s.albumKey, []).append(s)
    for k, ch in out.items():
        ch.sort(key=lambda s: (s.disc or 0, s.track or 0, s.file.lower()))
    return out


def progress(ctx, chapters):
    """(chapter to continue, seconds into it, fraction of the book done)."""
    st = ctx.state
    total = sum(s.dur or 0 for s in chapters) or 1
    latest, latest_ts = None, -1
    for i, s in enumerate(chapters):
        p = st.positions.get(s.key)
        if p and p.get("ts", 0) > latest_ts:
            latest, latest_ts = i, p.get("ts", 0)
    if latest is None:
        return chapters[0], 0.0, 0.0
    s = chapters[latest]
    done = (st.done.get(s.key) or {}).get("v")
    t = float((st.positions.get(s.key) or {}).get("t") or 0)
    from ..audio.player import near_end
    if done or (s.dur and t > s.dur - near_end(s.dur)):
        if latest + 1 < len(chapters):
            nxt = chapters[latest + 1]
            heard = sum(c.dur or 0 for c in chapters[:latest + 1])
            return nxt, 0.0, min(1.0, heard / total)
        return s, 0.0, 1.0
    heard = sum(c.dur or 0 for c in chapters[:latest]) + t
    return s, t, min(1.0, heard / total)


def play_book(ctx, chapters, start_at=None):
    ch, t, _ = progress(ctx, chapters)
    if start_at is not None:
        ch = start_at
    i = chapters.index(ch)
    ctx.player.play_list(chapters, i, shuffle=False, label="Audiobook: " + (chapters[0].album or ""))


class BooksPage(ScrollPage):
    def __init__(self, ctx, arg=None):
        super().__init__()
        self.ctx = ctx
        self.refresh()

    def refresh(self):
        self.clear()
        ctx = self.ctx
        self.lay.addWidget(label("Audiobooks", "PageTitle"))
        bk = books(ctx.L)
        if not bk:
            self.lay.addWidget(label("No audiobooks yet. Mark a folder as audiobooks in Settings → Library, or give "
                                     "files the genre “Audiobook”. .m4b files are picked up by themselves.",
                                     muted=True, wrap=True))
            self.lay.addWidget(button("Mark a folder as audiobooks…", "primary", "book", ctx,
                                      lambda: ctx.go("settings/library")), 0, Qt.AlignmentFlag.AlignLeft)
            self.lay.addStretch(1)
            return
        rows = []
        for k, ch in bk.items():
            cur, t, frac = progress(ctx, ch)
            rows.append((k, ch, cur, t, frac))
        going = [r for r in rows if 0 < r[4] < 1]
        if going:
            self.lay.addWidget(label("Continue listening", "SectionTitle", wrap=True))
            for k, ch, cur, t, frac in sorted(going, key=lambda r: -max(
                    (ctx.state.positions.get(s.key) or {}).get("ts", 0) for s in r[1])):
                self.lay.addWidget(self._continue_row(ch, cur, t, frac))
        self.lay.addWidget(label("All books", "SectionTitle", wrap=True))
        grid = CoverGrid(ctx, 168, scroll=False)
        grid.set_items([{"title": ch[0].album, "sub": "%s · %s" % (ch[0].albumArtist or ch[0].artist,
                                                                  "finished" if frac >= 1 else ("%d%%" % (frac * 100)
                                                                                              if frac else "new")),
                         "song": ch[0], "route": "book/" + k, "seed": k, "done": frac >= 1}
                        for k, ch, cur, t, frac in sorted(rows, key=lambda r: (r[1][0].album or "").lower())])
        self.lay.addWidget(grid)
        self.lay.addStretch(1)

    def _continue_row(self, ch, cur, t, frac):
        ctx = self.ctx
        from PySide6.QtWidgets import QFrame
        w = QFrame()
        w.setObjectName("Card")
        h = QHBoxLayout(w)
        h.setContentsMargins(px(12), px(10), px(12), px(10))
        h.setSpacing(px(14))
        from .bar import ArtButton
        art = ArtButton(ctx, 64, lambda: ctx.go("book/" + ch[0].albumKey))
        art.set_song(ch[0])
        h.addWidget(art)
        v = QVBoxLayout()
        v.addWidget(label(ch[0].album, "SubTitle", wrap=True))
        v.addWidget(label("%s · chapter %d of %d · %s in" % (ch[0].albumArtist or ch[0].artist, ch.index(cur) + 1, len(ch),
                                                            fmt_dur(t)), muted=True, wrap=True))
        bar = QProgressBar()
        bar.setRange(0, 1000)
        bar.setValue(int(frac * 1000))
        v.addWidget(bar)
        h.addLayout(v, 1)
        h.addWidget(button("Continue", "primary", "play", ctx, lambda: play_book(ctx, ch)))
        return w


class BookPage(QWidget):
    """One book: its chapters (in order), where you are, Continue / Start over."""

    def __init__(self, ctx, arg=None):
        super().__init__()
        self.ctx = ctx
        self.key = arg or ""
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        ch = books(ctx.L).get(self.key) or []
        self.chapters = ch
        hero = None
        if ch:
            from .bar import ArtButton
            hero = ArtButton(ctx, 150)
            hero.set_song(ch[0])
        actions = []
        if ch:
            cur, t, frac = progress(ctx, ch)
            actions.append(button("Continue" if frac > 0 else "Start listening", "primary", "play", ctx,
                                  lambda: play_book(ctx, ch)))
            actions.append(button("Start over", "ghost", None, ctx, lambda: play_book(ctx, ch, start_at=ch[0])))
        self.panel = SongListPanel(ctx, ch[0].album if ch else "Book not found", label_text="Audiobook",
                                   hero=hero, sortable=False, groupable=False, actions=actions)
        self.panel.play_btn.hide()
        self.panel.shuffle_btn.hide()
        lay.addWidget(self.panel)
        if ch:
            cur, t, frac = progress(ctx, ch)
            secs = sum(s.dur or 0 for s in ch)
            self.panel.set_songs(ch, "%s · %s · %s · %d%% done" % (ch[0].albumArtist or ch[0].artist,
                                                                    plural(len(ch), "chapter"),
                                                                    "%.1f h" % (secs / 3600) if secs >= 3600 else
                                                                    fmt_dur(secs), round(frac * 100)))
