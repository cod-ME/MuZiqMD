"""Listening stats: totals, money saved, when you listen (hour, weekday, heatmap),
months, and your top songs, artists, albums, genres, moods and decades."""
from datetime import datetime, timedelta

from PySide6.QtCore import QDate, QPointF, QRectF, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFont, QFontMetrics, QPainter, QPainterPath
from PySide6.QtWidgets import (QComboBox, QDateEdit, QDialog, QDialogButtonBox, QFormLayout, QGridLayout, QHBoxLayout,
                               QToolTip, QVBoxLayout, QWidget)

from ..core import stats as S
from ..core.util import fmt_dur, plural
from .theme import mix
from .widgets import Card, FlowLayout, ScrollPage, button, chip, label
from .metrics import px

HOUR_LABELS = ["12 AM"] + ["%d AM" % h for h in range(1, 12)] + ["12 PM"] + ["%d PM" % h for h in range(1, 12)]
DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def fmt_value(v, metric):
    return ("%s" % fmt_dur(v * 60)) if metric == "time" else plural(int(round(v)), "play")


class BarChart(QWidget):
    """Single-series bars with rounded tops, a recessive baseline and hover values."""

    def __init__(self, ctx, values, labels, tips, every=1, height=150, highlight=-1):
        super().__init__()
        self.ctx, self.values, self.labels, self.tips, self.every = ctx, values, labels, tips, every
        self.highlight = highlight
        self.hover = -1
        self.setMinimumHeight(height)
        self.setMouseTracking(True)

    def _geom(self):
        n = max(1, len(self.values))
        left, bottom = 4, 22
        w = (self.width() - left * 2) / n
        return n, left, bottom, w

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pal = self.ctx.pal
        n, left, bottom, w = self._geom()
        h = self.height() - bottom - 6
        mx = max(self.values) if self.values and max(self.values) > 0 else 1
        base = self.height() - bottom
        p.setPen(QColor(pal.line))
        p.drawLine(QPointF(left, base + 0.5), QPointF(self.width() - left, base + 0.5))
        bw = max(2.0, min(26.0, w * 0.62))
        f = QFont(self.font())
        f.setPixelSize(px(11))
        p.setFont(f)
        for i, v in enumerate(self.values):
            x = left + i * w + (w - bw) / 2
            bh = (v / mx) * h if v else 0
            col = QColor(pal.accent)
            if self.hover >= 0 and i != self.hover:
                col.setAlphaF(0.55)
            elif self.highlight >= 0 and i != self.highlight and self.hover < 0:
                col = QColor(mix(pal.accent, pal.bg, 0.72))
            if bh > 0:
                path = QPainterPath()
                r = min(4.0, bw / 2, bh)
                path.moveTo(x, base)
                path.lineTo(x, base - bh + r)
                path.quadTo(x, base - bh, x + r, base - bh)
                path.lineTo(x + bw - r, base - bh)
                path.quadTo(x + bw, base - bh, x + bw, base - bh + r)
                path.lineTo(x + bw, base)
                path.closeSubpath()
                p.fillPath(path, col)
            if i % self.every == 0 and i < len(self.labels):
                p.setPen(QColor(pal.faint))
                p.drawText(QRectF(left + i * w - 20, base + 4, w + 40, 16), int(Qt.AlignmentFlag.AlignHCenter), self.labels[i])

    def mouseMoveEvent(self, e):
        n, left, bottom, w = self._geom()
        i = int((e.position().x() - left) // w)
        i = i if 0 <= i < len(self.values) else -1
        if i != self.hover:
            self.hover = i
            self.update()
        if i >= 0:
            QToolTip.showText(e.globalPosition().toPoint(), self.tips[i], self)

    def leaveEvent(self, e):
        self.hover = -1
        self.update()


class Heatmap(QWidget):
    def __init__(self, ctx, heat, metric):
        super().__init__()
        self.ctx, self.heat, self.mode = ctx, heat, metric
        self.setMinimumHeight(7 * 22 + 26)
        self.setMouseTracking(True)

    def _cell(self):
        left, top = 44, 2
        cw = (self.width() - left - 4) / 24
        ch = 20
        return left, top, cw, ch

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pal = self.ctx.pal
        left, top, cw, ch = self._cell()
        mx = max(max(r) for r in self.heat) or 1
        f = QFont(self.font())
        f.setPixelSize(px(11))
        p.setFont(f)
        for d in range(7):
            p.setPen(QColor(pal.faint))
            p.drawText(QRectF(0, top + d * (ch + 2), left - 8, ch), int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                       S.WEEKDAYS[d])
            for h in range(24):
                v = self.heat[d][h]
                t = (v / mx) ** 0.7 if v else 0
                col = QColor(mix(pal.accent, pal.surface2, 0.12 + 0.88 * t)) if v else QColor(pal.surface)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(col)
                p.drawRoundedRect(QRectF(left + h * cw + 1, top + d * (ch + 2), cw - 2, ch), 3, 3)
        p.setPen(QColor(pal.faint))
        for h in (0, 6, 12, 18):
            p.drawText(QRectF(left + h * cw, top + 7 * (ch + 2), 60, 16), int(Qt.AlignmentFlag.AlignLeft), HOUR_LABELS[h])

    def mouseMoveEvent(self, e):
        left, top, cw, ch = self._cell()
        h = int((e.position().x() - left) // cw)
        d = int((e.position().y() - top) // (ch + 2))
        if 0 <= h < 24 and 0 <= d < 7:
            QToolTip.showText(e.globalPosition().toPoint(), "%s %s: %s" % (DAY_NAMES[d], HOUR_LABELS[h],
                                                                          fmt_value(self.heat[d][h], self.mode)), self)


EMPTY = {"music": "Nothing here yet — play some music.", "podcasts": "No podcast listening here yet.",
         "books": "No audiobook listening here yet."}


class TopList(QWidget):
    def __init__(self, ctx, rows, metric, kind, what="music"):
        super().__init__()
        self.ctx = ctx
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(0), px(0), px(0), px(0))
        lay.setSpacing(px(2))
        mx = max([r["secs"] if metric == "time" else r["plays"] for r in rows] or [1]) or 1
        for i, r in enumerate(rows[:25]):
            v = r["secs"] if metric == "time" else r["plays"]
            row = _TopRow(ctx, i + 1, r, v / mx, fmt_dur(r["secs"]) if metric == "time" else plural(r["plays"], "play"),
                          kind)
            lay.addWidget(row)
        if not rows:
            lay.addWidget(label(EMPTY.get(what, EMPTY["music"]), muted=True))


class _TopRow(QWidget):
    def __init__(self, ctx, rank, r, frac, value, kind):
        super().__init__()
        self.ctx, self.rank, self.r, self.frac, self.value, self.kind = ctx, rank, r, frac, value, kind
        self.setFixedHeight(px(40))
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pal = self.ctx.pal
        w = self.width()
        val_w = 92
        bar_w = (w - 40 - val_w - 12) * self.frac
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(mix(pal.accent, pal.bg, 0.22)))
        p.drawRoundedRect(QRectF(40, 6, max(4, bar_w), 28), 6, 6)
        f = QFont(self.font())
        p.setPen(QColor(pal.faint))
        f.setPixelSize(px(13))
        p.setFont(f)
        p.drawText(QRectF(0, 0, 32, 40), int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), str(self.rank))
        f.setWeight(QFont.Weight.DemiBold)
        p.setFont(f)
        p.setPen(QColor(pal.text))
        text = self.r["label"] + ("  —  " + self.r["sub"] if self.r.get("sub") else "")
        fm = QFontMetrics(f)
        p.drawText(QRectF(50, 0, w - 50 - val_w - 8, 40), int(Qt.AlignmentFlag.AlignVCenter),
                   fm.elidedText(text, Qt.TextElideMode.ElideRight, int(w - 50 - val_w - 8)))
        f.setWeight(QFont.Weight.Normal)
        p.setFont(f)
        p.setPen(QColor(pal.muted))
        p.drawText(QRectF(w - val_w, 0, val_w, 40), int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), self.value)

    def mousePressEvent(self, e):
        r, ctx = self.r, self.ctx
        if self.kind in ("songs", "episodes", "chapters") and r.get("song"):
            ctx.play([r["song"]], 0)
        elif self.kind == "shows":
            sub = next((x for x in ctx.state.list_subs() if (x.get("title") or "").lower() == r["label"].lower()), None)
            if sub:
                ctx.go("podcast/" + sub["id"])
            elif r.get("song"):
                ctx.go("album/" + r["song"].albumKey)
        elif self.kind == "books" and r.get("song"):
            ctx.go("book/" + r["song"].albumKey)
        elif self.kind in ("hosts", "authors"):
            ctx.go("group/artist/" + r["label"])
        elif self.kind == "albums" and r.get("song"):
            ctx.go("album/" + r["song"].albumKey)
        elif self.kind == "artists":
            ctx.go("group/artist/" + r["label"])
        elif self.kind in ("genres", "moods"):
            ctx.go("group/%s/%s" % (self.kind[:-1], r["label"]))
        elif self.kind == "decades":
            ctx.go("group/decade/" + r["label"])


class _SideBySide(QWidget):
    """Two charts next to each other, or one above the other when the window is narrow."""

    def __init__(self, a, b, below):
        super().__init__()
        from PySide6.QtWidgets import QBoxLayout
        self.below = below
        self.box = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.box.setSpacing(px(24))
        self.box.addWidget(a)
        self.box.addWidget(b, 1)

    def resizeEvent(self, e):
        from PySide6.QtWidgets import QBoxLayout
        want = QBoxLayout.Direction.TopToBottom if self.width() < self.below else QBoxLayout.Direction.LeftToRight
        if self.box.direction() != want:
            self.box.setDirection(want)
        super().resizeEvent(e)


class StatsPage(ScrollPage):
    def __init__(self, ctx, arg=None):
        super().__init__()
        self.ctx = ctx
        self.range = ctx.settings.get("statsRange", "30d")
        self.mode = ctx.settings.get("statsMetric", "plays")
        self.device = "all"
        self.what = ctx.settings.get("statsKind", "music")   # music, podcasts or audiobooks
        self.top_kind = "songs"
        today = datetime.now()
        self.frm = ctx.settings.get("statsFrom") or (today - timedelta(days=30)).strftime("%Y-%m-%d")
        self.to = ctx.settings.get("statsTo") or today.strftime("%Y-%m-%d")
        self.refresh()

    def refresh(self):
        self.clear()
        ctx = self.ctx
        if self.what not in dict(S.KINDS):
            self.what = "music"
        if self.top_kind not in dict(S.TOPS[self.what]):
            self.top_kind = S.TOPS[self.what][0][0]
        st = S.compute(ctx.state, ctx.L, self.range, self.device, self.mode, self.what, self.frm, self.to)
        self.lay.addWidget(label("Listening", "PageTitle"))
        # what you listened to: each has its own numbers and top lists
        kinds = QHBoxLayout()
        kinds.setSpacing(px(6))
        for k, t in S.KINDS:
            kinds.addWidget(chip(t, k == self.what, lambda _=False, k=k: self._set(what=k)))
        kinds.addStretch(1)
        kw = QWidget()
        kw.setLayout(kinds)
        self.lay.addWidget(kw)
        ctl = FlowLayout(None, 6)     # wraps in a narrow window
        for k, t in S.RANGES:
            if k == "custom":
                # your own time frame, from one day to another (both included)
                c = chip(S.custom_label(self.frm, self.to) if self.range == "custom" else t, k == self.range)
                c.clicked.connect(lambda _=False, c=c: (c.setChecked(self.range == "custom"), self._pick_custom()))
                c.setToolTip("Pick the days to look at")
                ctl.addWidget(c)
                continue
            ctl.addWidget(chip(t, k == self.range, lambda _=False, k=k: self._set(range=k)))
        sep = QWidget()
        sep.setFixedWidth(px(8))
        ctl.addWidget(sep)
        ctl.addWidget(chip("Plays", self.mode == "plays", lambda: self._set(mode="plays")))
        ctl.addWidget(chip("Time", self.mode == "time", lambda: self._set(mode="time")))
        devs = QComboBox()
        devs.addItem("All devices", "all")
        for dev, name in sorted(ctx.state.devices.items(), key=lambda x: x[1].lower()):
            devs.addItem(name + (" (this computer)" if dev == ctx.state.self_id else ""), dev)
        devs.setCurrentIndex(max(0, devs.findData(self.device)))
        devs.currentIndexChanged.connect(lambda: self._set(device=devs.currentData()))
        ctl.addWidget(devs)
        w = QWidget()
        w.setLayout(ctl)
        self.lay.addWidget(w)

        T = st["totals"]
        tiles = QWidget()
        grid = QGridLayout(tiles)
        grid.setContentsMargins(px(0), px(4), px(0), px(4))
        grid.setSpacing(px(12))
        hours = T["secs"] / 3600
        listened = ("%.1f h" % hours if hours >= 1 else fmt_dur(T["secs"]), "listened")
        minutes = "%s minutes" % format(int(round(T["secs"] / 60)), ",")
        streak = (str(st["streak"]["current"]), "day streak", "longest: %s" % plural(st["streak"]["longest"], "day"))
        day = T["secs"] / max(1, T["activeDays"])
        per_day = ("%.1f h a listening day" % (day / 3600) if day >= 3600 else "%d min a listening day" % round(day / 60)) \
            if T["activeDays"] else ""
        if self.what == "podcasts":
            items = [
                (format(T["plays"], ","), "episodes finished", "%s started, not finished" % format(T["skips"], ",")),
                listened + (minutes + (" · " + per_day if per_day else ""),),
                (format(T["albums"], ","), "shows", "%s · %s" % (plural(T["artists"], "host"), plural(T["songs"], "episode"))),
                streak,
            ]
        elif self.what == "books":
            items = [
                (format(T["albums"], ","), "books", "%s · %s" % (plural(T["artists"], "author"), plural(T["songs"], "chapter"))),
                listened + (minutes + (" · " + per_day if per_day else ""),),
                (format(T["plays"], ","), "chapters finished", "%s started" % format(T["skips"], ",")),
                streak,
            ]
        else:
            items = [
                (format(T["plays"], ","), "plays", "%s skipped" % format(T["skips"], ",")),
                listened + ("%s · %.1f plays a day" % (minutes, T["perDay"]),),
                (format(T["songs"], ","), "different songs", "%s artists · %s albums" % (format(T["artists"], ","),
                                                                                           format(T["albums"], ","))),
                streak,
            ]
        for i, (big, what, sub) in enumerate(items):
            c = Card("Tile")
            c.lay.addWidget(label(big, "Big"))
            c.lay.addWidget(label(what, "SubTitle"))
            c.lay.addWidget(label(sub, muted=True))
            grid.addWidget(c, 0, i)
        self.lay.addWidget(tiles)

        # money saved (your own music instead of a streaming plan)
        if self.what == "music":
            self._money(ctx)
        self._when_and_top(ctx, st)

    def _money(self, ctx):
        cur = ctx.settings.get("currency") or "USD"
        svc = ctx.settings.get("service") or "spotify"
        name, price = S.SERVICES.get(cur, S.SERVICES["USD"]).get(svc, ("Streaming", 12.99))
        if ctx.settings.get("price"):
            price = float(ctx.settings["price"])
        ms = S.money_saved(ctx.state, price, self.device, ctx.L)
        sign = S.CURRENCY_SIGN.get(cur, "")
        money = Card()
        money.lay.addWidget(label("Money saved by listening offline", "SectionTitle", wrap=True))
        if ms["months"]:
            money.lay.addWidget(label("%s%.2f" % (sign, ms["saved"]), "Big"))
            money.lay.addWidget(label("You listened to your own music in %s. At %s%.2f a month for %s, that’s what a "
                                      "subscription would have cost (%s%.2f per play). Since your first play %s, a plan "
                                      "would have cost %s%.2f." % (plural(ms["months"], "month"), sign, price, name, sign,
                                                                   ms["perPlay"], datetime.fromtimestamp(ms["since"] / 1000)
                                                                   .strftime("%B %Y"), sign, ms["sinceSaved"]),
                                      muted=True, wrap=True))
        else:
            money.lay.addWidget(label("Play some music and this will show what streaming would have cost.", muted=True))
        money.lay.addWidget(button("Change service or price", "link", on=lambda: ctx.go("settings/money")),
                            0, Qt.AlignmentFlag.AlignLeft)
        self.lay.addWidget(money)

    def _when_and_top(self, ctx, st):
        # when
        when = Card()
        when.lay.addWidget(label("When you listen", "SectionTitle", wrap=True))
        ph, pd = st["peakHour"], st["peakDay"]
        if ph >= 0:
            when.lay.addWidget(label("Most active around %s · busiest day: %s" % (HOUR_LABELS[ph], DAY_NAMES[pd]), muted=True))
        tips = ["%s: %s" % (HOUR_LABELS[h], fmt_value(v, self.mode)) for h, v in enumerate(st["hours"])]
        when.lay.addWidget(BarChart(ctx, st["hours"], [HOUR_LABELS[h].replace(" ", "").lower() for h in range(24)], tips,
                                    every=3, highlight=ph))
        wd = BarChart(ctx, st["weekdays"], S.WEEKDAYS, ["%s: %s" % (DAY_NAMES[i], fmt_value(v, self.mode))
                                                        for i, v in enumerate(st["weekdays"])], highlight=pd, height=140)
        wd.setMinimumWidth(px(240))
        wd.setMaximumWidth(px(360))
        hm = Heatmap(ctx, st["heat"], self.mode)
        hm.setMinimumWidth(px(320))
        when.lay.addWidget(_SideBySide(wd, hm, px(760)))
        self.lay.addWidget(when)
        self._insights(ctx, st.get("insights") or {})

        months = st["months"][-24:]
        if len(months) > 1:
            mc = Card()
            mc.lay.addWidget(label("Month by month", "SectionTitle", wrap=True))
            vals = [(m["secs"] / 60) if self.mode == "time" else m["plays"] for m in months]
            mc.lay.addWidget(BarChart(ctx, vals, [S.month_short(m["key"]) for m in months],
                                      ["%s: %s" % (S.month_short(m["key"]), fmt_value(v, self.mode))
                                       for m, v in zip(months, vals)], every=max(1, len(months) // 8)))
            self.lay.addWidget(mc)

        top = Card()
        top.lay.addWidget(label("Your top", "SectionTitle", wrap=True))
        tabs = FlowLayout(None, 6)
        for k, t in st["tops"]:
            tabs.addWidget(chip(t, k == self.top_kind, lambda _=False, k=k: self._set(top_kind=k)))
        tw = QWidget()
        tw.setLayout(tabs)
        top.lay.addWidget(tw)
        top.lay.addWidget(TopList(ctx, st["top"][self.top_kind], self.mode, self.top_kind, self.what))
        self.lay.addWidget(top)

        if len(st["devices"]) > 1:
            dc = Card()
            dc.lay.addWidget(label("Devices", "SectionTitle", wrap=True))
            dc.lay.addWidget(TopList(ctx, st["devices"], self.mode, "devices", self.what))
            self.lay.addWidget(dc)
        self.lay.addStretch(1)

    # ---- you and the average listener; what your listening says about you ----
    NOT_A_NOUN = {"weekday", "heavy", "daily", "streak", "snacker", "fresh", "wide", "bedtime"}

    def _insights(self, ctx, ins):
        if ins.get("compare"):
            c = Card()
            who = {"music": "listener", "podcasts": "podcast listener", "books": "audiobook listener"}[self.what]
            c.lay.addWidget(label("You and the average " + who, "SectionTitle", wrap=True))
            c.lay.addWidget(label("Fun comparisons with published studies. Your numbers are for the time frame above.",
                                  muted=True, wrap=True))
            grid = QGridLayout()
            grid.setHorizontalSpacing(px(18))
            grid.setVerticalSpacing(px(10))
            for col, head in enumerate(("", "You", "Average", "")):
                if head:
                    grid.addWidget(label(head, faint=True), 0, col)
            for i, cm in enumerate(ins["compare"], 1):
                t = label(cm["title"], "SubTitle", wrap=True)
                tip = (cm["note"] + "\n\n" if cm["note"] else "") + "Source: " + cm["source"]
                t.setToolTip(tip)
                grid.addWidget(t, i, 0)
                mine = label(cm["mine"])
                f = mine.font()
                f.setWeight(QFont.Weight.Bold)
                mine.setFont(f)
                grid.addWidget(mine, i, 1)
                grid.addWidget(label(cm["avg"], muted=True, wrap=True), i, 2)
                v = label(cm["verdict"], wrap=True)
                v.setStyleSheet("color: %s;" % ctx.pal.accent_ink)
                grid.addWidget(v, i, 3)
            grid.setColumnStretch(0, 3)
            grid.setColumnStretch(2, 2)
            grid.setColumnStretch(3, 2)
            c.lay.addLayout(grid)
            # where the averages come from
            seen = []
            for cm in ins["compare"]:
                if cm["url"] not in [u for _, u in seen]:
                    seen.append((cm["source"], cm["url"]))
            src = FlowLayout(None, 6)
            src.addWidget(label("Sources:", faint=True))
            for name, url in seen:
                src.addWidget(button(name, "link", on=lambda _=False, u=url: QDesktopServices.openUrl(QUrl(u)), tip=url))
            sw = QWidget()
            sw.setLayout(src)
            c.lay.addWidget(sw)
            c.lay.addWidget(label("Hover a row for how it’s counted.", faint=True))
            self.lay.addWidget(c)
        if ins.get("style"):
            c = Card()
            c.lay.addWidget(label("What your listening says about you", "SectionTitle", wrap=True))
            b0 = ins["headline"]
            if b0["key"] in self.NOT_A_NOUN:
                head = "Your listening style: <b>%s</b>. %s" % (b0["title"], b0["line"])
            else:
                head = "You’re %s <b>%s</b>. %s" % ("an" if b0["title"][:1] in "AEIOU" else "a", b0["title"], b0["line"])
            hl = label(head, wrap=True)
            hl.setTextFormat(Qt.TextFormat.RichText)
            f = hl.font()
            f.setPixelSize(px(17))
            hl.setFont(f)
            c.lay.addWidget(hl)
            grid = QGridLayout()
            grid.setSpacing(px(12))
            cols = 3
            for i, b in enumerate(ins["style"]):
                card = Card("Badge")
                card.setStyleSheet("#Badge { background: %s; border: 1px solid %s; border-radius: %dpx; }"
                                   % (ctx.pal.surface2, ctx.pal.accent if i == 0 else ctx.pal.line, px(12)))
                card.lay.addWidget(label(b["title"], "SubTitle", wrap=True))
                card.lay.addWidget(label(b["line"], wrap=True))
                card.lay.addWidget(label(b["why"], muted=True, wrap=True))
                card.lay.addStretch(1)
                grid.addWidget(card, i // cols, i % cols)
            for col in range(cols):
                grid.setColumnStretch(col, 1)
            c.lay.addLayout(grid)
            c.lay.addWidget(label("Worked out from your own plays in this time frame; nothing leaves your devices.", faint=True,
                                  wrap=True))
            self.lay.addWidget(c)

    def _pick_custom(self):
        d = QDialog(self)
        d.setWindowTitle("Custom time frame")
        form = QFormLayout(d)
        a, b = QDateEdit(), QDateEdit()
        for w, iso in ((a, self.frm), (b, self.to)):
            w.setCalendarPopup(True)
            w.setDisplayFormat("d MMMM yyyy")
            w.setMaximumDate(QDate.currentDate())
            w.setDate(QDate.fromString(iso, "yyyy-MM-dd") if iso else QDate.currentDate())
        form.addRow("From", a)
        form.addRow("To", b)
        form.addRow(label("Both days are included.", faint=True))
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        form.addRow(bb)
        if d.exec() != QDialog.DialogCode.Accepted:
            return
        x, y = sorted([a.date().toString("yyyy-MM-dd"), b.date().toString("yyyy-MM-dd")])
        self.ctx.settings["statsFrom"], self.ctx.settings["statsTo"] = x, y
        self._set(range="custom", frm=x, to=y)

    def _set(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)
        self.ctx.settings["statsRange"] = self.range
        self.ctx.settings["statsMetric"] = self.mode
        self.ctx.settings["statsKind"] = self.what
        v = self.verticalScrollBar().value()
        self.refresh()
        self.verticalScrollBar().setValue(v)
