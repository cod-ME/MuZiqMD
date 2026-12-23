"""Dialogs: edit song info (every field, mood and cover), equalizer, shuffle
style editor, smart playlist editor, add a sync device."""
import os

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QGridLayout,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit,
                               QPushButton, QScrollArea, QSlider, QSpinBox, QVBoxLayout, QWidget)

from ..core.library import EDITABLE, FIELDS, NUMERIC_FIELDS, QUERY_HELP, filter_songs
from ..core.online import NetError, all_moods, fetch_moods, request, search_art
from ..core.settings import EQ_FREQS, EQ_PRESETS
from ..core.shuffle import ATTRS, DEFAULT_CFG, WEIGHTS, normalize_cfg, shuffle_with
from ..core.util import fmt_dur, new_id, plural, split_list
from .bar import ArtButton
from .widgets import (FlowLayout, Line, ReflowBox, button, chip, dialog_scroll, fit_dialog, label, sentence,
                      small_combo, wrap_check)
from .metrics import px

LABELS = {"title": "Title", "artist": "Artist", "album": "Album", "albumArtist": "Album artist", "genre": "Genre",
          "year": "Year", "track": "Track", "trackTotal": "of", "disc": "Disc", "discTotal": "of", "composer": "Composer",
          "bpm": "BPM", "mood": "Mood", "comment": "Comment", "compilation": "Compilation (various artists)"}
MIXED = "(several values — leave as is)"


def _buttons(dlg, ok="Save"):
    bb = QDialogButtonBox()
    b = bb.addButton(ok, QDialogButtonBox.ButtonRole.AcceptRole)
    b.setProperty("kind", "primary")
    bb.addButton("Cancel", QDialogButtonBox.ButtonRole.RejectRole)
    bb.accepted.connect(dlg.accept)
    bb.rejected.connect(dlg.reject)
    return bb


class MetaEditor(QDialog):
    """Edit any field of one or many songs. Edits are stored by MuZiqMD as
    overrides and synced to your other devices; the music files aren't changed."""

    def __init__(self, ctx, songs, parent=None):
        super().__init__(parent)
        self.ctx, self.songs = ctx, list(songs)
        one = len(songs) == 1
        self.setWindowTitle("Edit info" if one else "Edit info — %d songs" % len(songs))
        fit_dialog(self, 760, 700)
        self.new_art = None   # bytes of a picture to save
        outer = QVBoxLayout(self)
        outer.setContentsMargins(px(16), px(14), px(16), px(14))
        _, lay = dialog_scroll(outer)

        top_w = ReflowBox(620, 18)
        top = top_w.box
        cover_col = QVBoxLayout()
        self.cover = ArtButton(ctx, 150)
        self.cover.set_song(songs[0])
        self.cover_preview = QLabel()
        self.cover_preview.hide()
        cover_col.addWidget(self.cover)
        cover_col.addWidget(self.cover_preview)
        cover_col.addWidget(button("Choose picture…", "ghost", on=self.pick_picture))
        cover_col.addWidget(button("Find cover online…", "ghost", on=self.find_cover))
        cover_col.addStretch(1)
        cw = QWidget()
        cw.setLayout(cover_col)
        top.addWidget(cw, 0, Qt.AlignmentFlag.AlignTop)
        form = QGridLayout()
        form.setHorizontalSpacing(px(10))
        form.setVerticalSpacing(px(8))
        self.inputs = {}
        self.orig = {}

        def val(s, f):
            if f == "compilation":
                return s.compilation
            if f == "trackTotal":
                return s.trackTotal or ""
            if f == "discTotal":
                return s.discTotal or ""
            v = getattr(s, f)
            return "" if v in (None, 0) and f in NUMERIC_FIELDS else (v if v is not None else "")

        for f in EDITABLE:
            vals = {str(val(s, f)) for s in songs}
            self.orig[f] = vals.pop() if len(vals) == 1 else None
        r = 0
        for f in ("title", "artist", "album", "albumArtist", "genre", "composer"):
            if f == "title" and not one:
                continue
            e = QLineEdit(self.orig[f] or "")
            if self.orig[f] is None:
                e.setPlaceholderText(MIXED)
            self.inputs[f] = e
            form.addWidget(label(LABELS[f], "FieldLabel"), r, 0)
            form.addWidget(e, r, 1, 1, 3)
            r += 1
        for a, b in (("year", "bpm"), ("track", "trackTotal"), ("disc", "discTotal")):
            if a == "track" and not one:
                continue
            for i, f in enumerate((a, b)):
                e = QLineEdit(self.orig[f] or "")
                e.setMaximumWidth(px(110))
                if self.orig[f] is None:
                    e.setPlaceholderText("(several)")
                self.inputs[f] = e
                form.addWidget(label(LABELS[f], "FieldLabel"), r, i * 2)
                form.addWidget(e, r, i * 2 + 1)
            r += 1
        form.setColumnStretch(1, 1)
        form.setColumnStretch(3, 1)
        fw = QWidget()
        fw.setLayout(form)
        top.addWidget(fw, 1)
        lay.addWidget(top_w)

        lay.addWidget(label("Mood", "SubTitle"))
        self.mood = QLineEdit(self.orig["mood"] or "")
        if self.orig["mood"] is None:
            self.mood.setPlaceholderText(MIXED)
        self.mood.textChanged.connect(self._sync_mood_chips)
        lay.addWidget(self.mood)
        box = QWidget()
        flow = FlowLayout(box, 6)
        self.mood_flow = flow
        self.mood_chips = {}
        for m in all_moods(ctx.settings):
            self._add_mood_chip(m)
        self.new_mood = chip("+ New mood", False, self._new_mood)
        self.new_mood.setCheckable(False)
        flow.addWidget(self.new_mood)
        lay.addWidget(box)
        row = QHBoxLayout()
        self.mood_btn = button("Find mood online", "ghost", on=self.find_mood)
        row.addWidget(self.mood_btn)
        row.addStretch(1)
        lay.addLayout(row)
        self._sync_mood_chips()
        lay.addWidget(label("Comment", "SubTitle"))
        self.comment = QPlainTextEdit(self.orig["comment"] or "")
        if self.orig["comment"] is None:
            self.comment.setPlaceholderText(MIXED)
        self.comment.setMaximumHeight(px(80))
        lay.addWidget(self.comment)
        self.comp = QCheckBox()
        self.comp.setTristate(self.orig["compilation"] is None)
        if self.orig["compilation"] is None:
            self.comp.setCheckState(Qt.CheckState.PartiallyChecked)
        else:
            self.comp.setChecked(self.orig["compilation"] == "True")
        lay.addWidget(wrap_check(self.comp, LABELS["compilation"]))
        lay.addWidget(Line())
        if one:
            s = songs[0]
            facts = [s.p, " · ".join(x for x in [s.codec, ("%d kbps" % s.t["bitrate"]) if s.t.get("bitrate") else "",
                                                  ("%g kHz" % (s.t["sampleRate"] / 1000)) if s.t.get("sampleRate") else "",
                                                  fmt_dur(s.dur)] if x)]
            for x in facts:
                lay.addWidget(label(x, faint=True, wrap=True, sel=True))
        lay.addWidget(label("Your edits are kept by MuZiqMD and synced to your other devices. The music files themselves "
                            "aren’t changed.", muted=True, wrap=True))
        bottom = QHBoxLayout()
        if any(s.edited for s in songs):
            bottom.addWidget(button("Undo my edits", "danger", on=self.reset))
        bottom.addStretch(1)
        bottom.addWidget(_buttons(self))
        outer.addLayout(bottom)

    def _moods(self):
        return split_list(self.mood.text())

    def _add_mood_chip(self, m):
        c = chip(m, False, lambda _=False, m=m: self._toggle_mood(m))
        self.mood_chips[m] = c
        self.mood_flow.addWidget(c)
        return c

    def _new_mood(self):
        name = self.ctx.prompt("New mood", "Name of the mood (it’s added to your list of moods)")
        if not name:
            return
        mine = list(self.ctx.settings.get("customMoods") or [])
        if name.lower() not in {m.lower() for m in all_moods(self.ctx.settings)}:
            mine.append(name)
            self.ctx.settings["customMoods"] = mine
            self.ctx.settings.save()
            # keep "+ New mood" last
            self.mood_flow.removeWidget(self.new_mood)
            self._add_mood_chip(name)
            self.mood_flow.addWidget(self.new_mood)
        if name.lower() not in {x.lower() for x in self._moods()}:
            self._toggle_mood(name)

    def _sync_mood_chips(self):
        cur = {m.lower() for m in self._moods()}
        for m, c in self.mood_chips.items():
            c.setChecked(m.lower() in cur)

    def _toggle_mood(self, m):
        cur = self._moods()
        if m.lower() in {x.lower() for x in cur}:
            cur = [x for x in cur if x.lower() != m.lower()]
        else:
            cur.append(m)
        self.mood.setText("; ".join(cur))

    def find_mood(self):
        s = self.songs[0]
        self.mood_btn.setEnabled(False)
        self.mood_btn.setText("Looking…")

        def done(moods):
            self.mood_btn.setEnabled(True)
            self.mood_btn.setText("Find mood online")
            if moods:
                self.mood.setText("; ".join(moods))
            else:
                self.ctx.toast("No mood found online for this song")
        self.ctx.run_bg(lambda: fetch_moods(s, self.ctx.settings), done=done,
                        error=lambda e: (done([]), self.ctx.toast("Couldn’t look up moods: %s" % e)))

    def pick_picture(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose a cover picture", os.path.expanduser("~"),
                                              "Images (*.jpg *.jpeg *.png *.webp)")
        if path:
            self._set_picture(open(path, "rb").read())

    def _set_picture(self, data):
        img = QImage()
        if not img.loadFromData(data):
            self.ctx.toast("That picture couldn’t be read")
            return
        if img.width() > 1200:
            img = img.scaledToWidth(1200, Qt.TransformationMode.SmoothTransformation)
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        img.convertToFormat(QImage.Format.Format_RGB32).save(buf, "JPG", 90)
        self.new_art = bytes(ba)
        self.cover.hide()
        self.cover_preview.setPixmap(QPixmap.fromImage(img).scaled(px(150), px(150), Qt.AspectRatioMode.KeepAspectRatio,
                                                                   Qt.TransformationMode.SmoothTransformation))
        self.cover_preview.show()

    def find_cover(self):
        s = self.songs[0]
        artist = self.inputs.get("albumArtist").text() or s.albumArtist
        album = self.inputs.get("album").text() or s.album
        dlg = CoverSearch(self.ctx, artist, album, self)
        if dlg.exec() and dlg.chosen:
            url = dlg.chosen

            def got(data):
                self._set_picture(data)
            self.ctx.run_bg(lambda: request(url, raw=True, timeout=30)[1], done=got)

    def reset(self):
        fields = {f: None for f in EDITABLE}
        fields["art"] = None
        for s in self.songs:
            self.ctx.state.edit_meta(s.key, fields, "user")
        self.ctx.L.rehydrate()
        self.ctx.toast("Back to the file’s own tags")
        self.reject()

    def accept(self):
        changes = {}
        for f, e in self.inputs.items():
            t = e.text().strip()
            if self.orig[f] is None and not t:
                continue  # several values, untouched
            if t == (self.orig[f] or ""):
                continue
            if f in NUMERIC_FIELDS:
                if t and not t.isdigit():
                    self.ctx.toast("%s must be a number" % LABELS[f])
                    e.setFocus()
                    return
                changes[f] = int(t) if t else 0
            else:
                changes[f] = t
        m = "; ".join(self._moods())
        if not (self.orig["mood"] is None and not m) and m != (self.orig["mood"] or ""):
            changes["mood"] = m
        c = self.comment.toPlainText().strip()
        if not (self.orig["comment"] is None and not c) and c != (self.orig["comment"] or ""):
            changes["comment"] = c
        st = self.comp.checkState()
        if st != Qt.CheckState.PartiallyChecked:
            v = st == Qt.CheckState.Checked
            if str(v) != (self.orig["compilation"] or ""):
                changes["compilation"] = v
        if changes:
            self.ctx.core.edit(self.songs, changes)
        if self.new_art:
            self.ctx.core.save_cover(self.songs, self.new_art)
            self.ctx.art.forget()
        if changes or self.new_art:
            self.ctx.toast("Saved — %s updated" % plural(len(self.songs), "song"))
        super().accept()


class CoverSearch(QDialog):
    def __init__(self, ctx, artist, album, parent):
        super().__init__(parent)
        self.ctx = ctx
        self.chosen = None
        self.setWindowTitle("Find a cover")
        fit_dialog(self, 660, 540)
        lay = QVBoxLayout(self)
        row = QHBoxLayout()
        self.q = QLineEdit(("%s %s" % (artist, album)).strip())
        row.addWidget(self.q, 1)
        row.addWidget(button("Search", "primary", on=self.search))
        lay.addLayout(row)
        self.list = QListWidget()
        self.list.setViewMode(QListWidget.ViewMode.IconMode)
        self.list.setIconSize(QSize(px(150), px(150)))
        self.list.setGridSize(QSize(px(170), px(200)))
        self.list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.list.itemDoubleClicked.connect(lambda it: self._pick(it))
        lay.addWidget(self.list, 1)
        self.status = label("", muted=True)
        lay.addWidget(self.status)
        bb = _buttons(self, "Use this cover")
        lay.addWidget(bb)
        self.artist, self.album = artist, album
        self.search()

    def search(self):
        self.list.clear()
        self.status.setText("Searching iTunes and Deezer…")
        parts = self.q.text().strip()

        def done(hits):
            self.status.setText("%s — double-click one to use it" % plural(len(hits), "result") if hits else "Nothing found.")
            for h in hits[:16]:
                it = QListWidgetItem("%s\n%s · %s" % (h.get("album") or "", h.get("artist") or "", h["source"]))
                it.setData(Qt.ItemDataRole.UserRole, h["url"])
                self.list.addItem(it)
                self.ctx.run_bg(lambda h=h: request(h["thumb"], raw=True, timeout=20)[1],
                                done=lambda data, it=it: self._thumb(it, data), error=lambda e: None)
        self.ctx.run_bg(lambda: search_art(self.artist if parts == ("%s %s" % (self.artist, self.album)).strip() else "",
                                           self.album if parts == ("%s %s" % (self.artist, self.album)).strip() else parts),
                        done=done, error=lambda e: self.status.setText("Search failed: %s" % e))

    def _thumb(self, it, data):
        from PySide6.QtGui import QIcon
        img = QImage()
        if img.loadFromData(data):
            it.setIcon(QIcon(QPixmap.fromImage(img)))

    def _pick(self, it):
        self.chosen = it.data(Qt.ItemDataRole.UserRole)
        super().accept()

    def accept(self):
        it = self.list.currentItem()
        if it:
            self.chosen = it.data(Qt.ItemDataRole.UserRole)
        super().accept()


class EqDialog(QDialog):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle("Equalizer")
        fit_dialog(self, 680, 430)
        eq = dict(ctx.settings.get("eq") or {})
        self.eq = {"on": bool(eq.get("on")), "preset": eq.get("preset", "Flat"), "preamp": float(eq.get("preamp") or 0),
                   "gains": list(eq.get("gains") or [0] * 10)}
        outer = QVBoxLayout(self)
        _, lay = dialog_scroll(outer)
        top = FlowLayout(None, 10)
        self.on = QCheckBox("Equalizer on")
        self.on.setChecked(self.eq["on"])
        self.on.toggled.connect(self._changed)
        top.addWidget(self.on)
        top.addStretch(1)
        self.preset = small_combo()
        self.preset.addItems(list(EQ_PRESETS) + ["Custom"])
        self.preset.setCurrentText(self.eq["preset"] if self.eq["preset"] in EQ_PRESETS else "Custom")
        self.preset.currentTextChanged.connect(self._preset)
        top.addWidget(label("Preset"))
        top.addWidget(self.preset)
        lay.addLayout(top)
        # One column per band: value on top, slider, band name underneath. The columns sit in their own
        # scrolling strip, so a small window scrolls sideways instead of squashing labels into the sliders.
        bands = QWidget()
        bands.setObjectName("DialogBody")
        row = QHBoxLayout(bands)
        row.setContentsMargins(px(4), px(4), px(4), px(4))
        row.setSpacing(px(6))
        self.sliders = []
        self.vals = []
        cols = [("Preamp", self.eq["preamp"])] + [(("%dk" % (f // 1000)) if f >= 1000 else str(f), g)
                                                  for f, g in zip(EQ_FREQS, self.eq["gains"])]
        for i, (name, g) in enumerate(cols):
            col = QVBoxLayout()
            col.setSpacing(px(6))
            v = label("%+d" % g, faint=True)
            v.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            s = QSlider(Qt.Orientation.Vertical)
            s.setRange(-12, 12)
            s.setValue(int(round(g)))
            s.setMinimumHeight(px(120))
            s.setToolTip("%s: %+d dB" % (name, g))
            s.valueChanged.connect(lambda val, i=i: self._slide(i, val))
            n = label(name, muted=True)
            n.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            n.setMinimumWidth(n.fontMetrics().horizontalAdvance(name) + px(6))
            col.addWidget(v)
            col.addWidget(s, 1, Qt.AlignmentFlag.AlignHCenter)
            col.addWidget(n)
            w = QWidget()
            w.setLayout(col)
            w.setMinimumWidth(px(58) if i == 0 else px(40))
            row.addWidget(w, 1)
            if i == 0:
                row.addSpacing(px(10))
            self.sliders.append(s)
            self.vals.append(v)
        strip = QScrollArea()
        strip.setWidgetResizable(True)
        strip.setFrameShape(QScrollArea.Shape.NoFrame)
        strip.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        strip.setWidget(bands)
        strip.setMinimumHeight(px(200))
        lay.addWidget(strip, 1)
        lay.addWidget(label("Values in dB.", faint=True))
        lay.addWidget(label("Ten bands from 31 Hz to 16 kHz. Changes glide in while the music plays; a limiter keeps "
                            "boosts from distorting.", muted=True, wrap=True))
        bb = QDialogButtonBox()
        bb.addButton("Reset", QDialogButtonBox.ButtonRole.ResetRole).clicked.connect(lambda: self.preset.setCurrentText("Flat"))
        done = bb.addButton("Done", QDialogButtonBox.ButtonRole.AcceptRole)
        done.setProperty("kind", "primary")
        bb.accepted.connect(self.accept)
        outer.addWidget(bb)
        self._apply_timer = QTimer(self)
        self._apply_timer.setSingleShot(True)
        self._apply_timer.setInterval(60)
        self._apply_timer.timeout.connect(self._apply)
        self._loading = False

    def _slide(self, i, v):
        self.vals[i].setText("%+d" % v)
        if self._loading:
            return
        if i == 0:
            self.eq["preamp"] = v
        else:
            self.eq["gains"][i - 1] = v
            self.preset.blockSignals(True)
            self.preset.setCurrentText("Custom")
            self.preset.blockSignals(False)
            self.eq["preset"] = "Custom"
        if not self.on.isChecked():
            self.on.setChecked(True)
        self._changed()

    def _preset(self, name):
        if name not in EQ_PRESETS:
            return
        self._loading = True
        self.eq["preset"] = name
        self.eq["gains"] = list(EQ_PRESETS[name])
        for i, g in enumerate(self.eq["gains"]):
            self.sliders[i + 1].setValue(g)
        self._loading = False
        if name != "Flat" and not self.on.isChecked():
            self.on.setChecked(True)
        self._changed()

    def _changed(self):
        self.eq["on"] = self.on.isChecked()
        self._apply_timer.start()

    def _apply(self):
        self.ctx.settings.save(eq=dict(self.eq))
        self.ctx.engine.set_eq(self.eq)


class ProfileEditor(QDialog):
    """A shuffle style: sliders and rules for how the songs being played are shuffled."""

    def __init__(self, ctx, prof, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.prof = prof
        self.setWindowTitle("Shuffle style")
        fit_dialog(self, 720, 780)
        cfg = normalize_cfg(prof.get("cfg") if prof else {"spread": {"artist": 60, "album": 40}, "artistGap": 2})
        outer = QVBoxLayout(self)
        outer.setContentsMargins(px(16), px(14), px(16), px(14))
        _, lay = dialog_scroll(outer)
        lay.addWidget(label("Name", "FieldLabel"))
        self.name = QLineEdit(prof["name"] if prof and not prof.get("builtin") else (prof["name"] + " (my version)" if prof
                                                                                      else "My mix"))
        lay.addWidget(self.name)

        def scale_row(title, lo, hi, slider, value=None):
            # title (and value) on top, the slider across the full width, its two ends labelled underneath:
            # reads well at any width and never needs scrolling sideways
            box = QWidget()
            v = QVBoxLayout(box)
            v.setContentsMargins(0, px(4), 0, px(6))
            v.setSpacing(px(2))
            top = QHBoxLayout()
            top.addWidget(label(title, wrap=True), 1)
            if value is not None:
                top.addWidget(value)
            v.addLayout(top)
            v.addWidget(slider)
            ends = QHBoxLayout()
            a, b = label(lo, faint=True, wrap=True), label(hi, faint=True, wrap=True)
            b.setAlignment(Qt.AlignmentFlag.AlignRight)
            ends.addWidget(a, 1)
            ends.addWidget(b, 1)
            v.addLayout(ends)
            return box

        lay.addWidget(label("How often things come back", "SectionTitle", wrap=True))
        lay.addWidget(label("Left keeps songs that share it together; right spreads them apart; the middle doesn’t care.",
                            muted=True, wrap=True))
        self.spread = {}
        for a, name in ATTRS:
            s = QSlider(Qt.Orientation.Horizontal)
            s.setRange(-100, 100)
            s.setValue(int(cfg["spread"].get(a, 0)))
            v = label("", faint=True)
            s.valueChanged.connect(lambda val, v=v: v.setText(self._spread_text(val)))
            v.setText(self._spread_text(s.value()))
            lay.addWidget(scale_row(name, "Together", "Apart", s, v))
            self.spread[a] = s
        self.artist_gap = QSpinBox()
        self.artist_gap.setRange(0, 20)
        self.artist_gap.setValue(int(cfg.get("artistGap") or 0))
        self.album_gap = QSpinBox()
        self.album_gap.setRange(0, 50)
        self.album_gap.setValue(int(cfg.get("albumGap") or 0))
        lay.addWidget(sentence("Never the same artist within", self.artist_gap, "songs, and never the same album within",
                               self.album_gap, "songs (0 = no rule)."))
        self.tempo = QSlider(Qt.Orientation.Horizontal)
        self.tempo.setRange(0, 100)
        self.tempo.setValue(int(cfg.get("tempoFlow") or 0))
        lay.addWidget(scale_row("Smooth tempo changes (uses BPM)", "Off", "Smooth", self.tempo))
        self.album_mode = QCheckBox()
        self.album_mode.setChecked(bool(cfg.get("albumMode")))
        lay.addWidget(wrap_check(self.album_mode, "Shuffle whole albums (songs inside an album stay in order)"))

        lay.addWidget(label("What to favour", "SectionTitle", wrap=True))
        self.weights = {}
        for k, name, lo, hi in WEIGHTS:
            s = QSlider(Qt.Orientation.Horizontal)
            s.setRange(-100 if k != "skips" else 0, 100)
            s.setValue(int(cfg["weights"].get(k, 0)))
            lay.addWidget(scale_row(name, lo, hi, s))
            self.weights[k] = s

        lay.addWidget(label("Rules", "SectionTitle", wrap=True))
        ex = cfg["exclude"]
        self.recent = QSpinBox()
        self.recent.setRange(0, 24 * 60)
        self.recent.setValue(int(ex.get("playedWithinHours") or 0))
        lay.addWidget(sentence("Leave out songs played in the last", self.recent, "hours."))
        self.min_rating = QSpinBox()
        self.min_rating.setRange(0, 5)
        self.min_rating.setValue(int(ex.get("minRating") or 0))
        self.max_skips = QSpinBox()
        self.max_skips.setRange(0, 100)
        self.max_skips.setValue(int(ex.get("maxSkips") or 0))
        lay.addWidget(sentence("Leave out songs rated below", self.min_rating, "stars, and songs skipped more than",
                               self.max_skips, "times (0 = keep them)."))
        self.start = small_combo()
        for k, t in (("any", "any song"), ("fav", "a favourite"), ("unplayed", "a song I haven’t played")):
            self.start.addItem(t, k)
        self.start.setCurrentIndex(max(0, self.start.findData(cfg.get("start", "any"))))
        self.limit = QSpinBox()
        self.limit.setRange(0, 100000)
        self.limit.setSpecialValueText("all")
        self.limit.setValue(int(cfg.get("limit") or 0))
        lay.addWidget(sentence("Start with", self.start, "and play at most", self.limit, "songs."))

        lay.addWidget(label("Preview", "SectionTitle", wrap=True))
        self.preview = label("", muted=True, wrap=True)
        self.preview.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(button("Preview", "ghost", on=self.do_preview, tip="Shuffle what’s playing now with this style"), 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(self.preview)
        lay.addStretch(1)

        bottom = QHBoxLayout()
        if prof and not prof.get("builtin"):
            bottom.addWidget(button("Delete", "danger", on=self.delete))
        bottom.addStretch(1)
        bb = _buttons(self, "Save and use")
        bottom.addWidget(bb)
        outer.addLayout(bottom)

    def _spread_text(self, v):
        return "—" if v == 0 else "%d%%" % abs(v)

    def cfg(self):
        return normalize_cfg({
            "spread": {a: s.value() for a, s in self.spread.items()},
            "artistGap": self.artist_gap.value(), "albumGap": self.album_gap.value(),
            "weights": {k: s.value() for k, s in self.weights.items()},
            "exclude": {"playedWithinHours": self.recent.value(), "minRating": self.min_rating.value(),
                        "maxSkips": self.max_skips.value()},
            "tempoFlow": self.tempo.value(), "albumMode": self.album_mode.isChecked(), "start": self.start.currentData(),
            "limit": self.limit.value(),
        })

    def do_preview(self):
        P = self.ctx.player
        songs = P.list or self.ctx.L.songs
        if not songs:
            self.preview.setText("Nothing to shuffle yet.")
            return
        order = shuffle_with({"cfg": self.cfg()}, songs, self.ctx.L)
        self.preview.setText("\n".join("%d. %s — %s" % (i + 1, s.artist, s.title) for i, s in enumerate(order[:15])))

    def delete(self):
        if self.ctx.confirm("Delete shuffle style?", "“%s” will be removed on all your devices." % self.prof["name"],
                            "Delete", danger=True):
            self.ctx.state.save_shuffle_profile(dict(self.prof, **{"del": True}))
            if self.ctx.settings.get("shuffleProfile") == self.prof["id"]:
                self.ctx.player.set_profile("true")
            super().reject()

    def accept(self):
        name = self.name.text().strip() or "My mix"
        pid = self.prof["id"] if self.prof and not self.prof.get("builtin") else new_id()
        self.ctx.state.save_shuffle_profile({"id": pid, "name": name, "cfg": self.cfg()})
        self.ctx.player.set_profile(pid)
        if not self.ctx.player.shuffle and self.ctx.player.current:
            self.ctx.player.set_shuffle(True)
        self.ctx.toast("Shuffling with “%s”" % name)
        super().accept()


class SmartEditor(QDialog):
    def __init__(self, ctx, sm, parent=None):
        super().__init__(parent)
        self.ctx, self.sm = ctx, sm
        self.setWindowTitle("Smart playlist")
        fit_dialog(self, 600, 420)
        outer = QVBoxLayout(self)
        _, lay = dialog_scroll(outer)
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.name = QLineEdit(sm["name"] if sm else "")
        self.name.setPlaceholderText("e.g. Calm favourites")
        self.q = QLineEdit(sm.get("q", "") if sm else "")
        self.q.setPlaceholderText("e.g. is:fav mood:calm year:1990-2005")
        self.q.textChanged.connect(self._count)
        self.sort = small_combo()
        self.sort.addItem("Library order", None)
        for f in ("added", "lastPlayed", "plays", "rating", "year", "title", "artist"):
            self.sort.addItem(FIELDS[f]["label"], f)
        if sm and sm.get("sort"):
            self.sort.setCurrentIndex(max(0, self.sort.findData(sm["sort"][0]["field"])))
        form.addRow("Name", self.name)
        form.addRow("Songs that match", self.q)
        form.addRow("Order", self.sort)
        lay.addLayout(form)
        self.count = label("", muted=True)
        lay.addWidget(self.count)
        lay.addWidget(label("Filters: " + QUERY_HELP.replace("  ", " · ") + "\nFields: title, artist, album, genre, mood, "
                            "year, decade, plays, skips, rating, added, lastplayed, bpm, format, folder, duration. "
                            "Put - in front to exclude; use | for “or”.", faint=True, wrap=True))
        lay.addStretch(1)
        outer.addWidget(_buttons(self))
        self._count()

    def _count(self):
        n = len(filter_songs(self.ctx.L.all_songs, self.q.text(), self.ctx.L))
        self.count.setText(plural(n, "song") + " match right now — the list updates by itself as your library changes.")

    def accept(self):
        name = self.name.text().strip()
        if not name:
            self.name.setFocus()
            return
        f = self.sort.currentData()
        desc = f in ("added", "lastPlayed", "plays", "rating")
        e = self.ctx.state.save_smart({"id": self.sm["id"] if self.sm else new_id(), "name": name, "q": self.q.text().strip(),
                                       "sort": [{"field": f, "dir": -1 if desc else 1}] if f else None})
        super().accept()
        self.ctx.go("smart/" + e["id"])


class AddPeerDialog(QDialog):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle("Add a device")
        fit_dialog(self, 520, 420)
        outer = QVBoxLayout(self)
        _, lay = dialog_scroll(outer)
        lay.addWidget(label("Another computer running MuZiqMD with its sync server on. (Phones sync with this computer: "
                            "enter this computer’s address and code in the phone app.)", muted=True, wrap=True))
        self.found = QListWidget()
        self.found.setMaximumHeight(px(110))
        self.found.itemClicked.connect(self._pick)
        lay.addWidget(self.found)
        lay.addWidget(button("Look on my network", "ghost", on=self.discover), 0, Qt.AlignmentFlag.AlignLeft)
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.host = QLineEdit()
        self.host.setPlaceholderText("192.168.1.20")
        self.port = QSpinBox()
        self.port.setRange(1024, 65535)
        self.port.setValue(47800)
        self.code = QLineEdit()
        self.code.setPlaceholderText("6-digit pairing code shown on that device")
        form.addRow("Address", self.host)
        form.addRow("Port", self.port)
        form.addRow("Pairing code", self.code)
        lay.addLayout(form)
        outer.addWidget(_buttons(self, "Add and sync"))
        self.discover()

    def discover(self):
        self.found.clear()
        self.found.addItem("Looking…")
        self.ctx.run_bg(self.ctx.core.discover, done=self._found)

    def _found(self, devs):
        self.found.clear()
        for d in devs:
            it = QListWidgetItem("%s — %s:%s" % (d.get("name"), d["host"], d.get("port")))
            it.setData(Qt.ItemDataRole.UserRole, d)
            self.found.addItem(it)
        if not devs:
            self.found.addItem("No other MuZiqMD found — type its address below.")

    def _pick(self, it):
        d = it.data(Qt.ItemDataRole.UserRole)
        if d:
            self.host.setText(d["host"])
            self.port.setValue(int(d.get("port") or 47800))
            self.code.setFocus()

    def accept(self):
        host, code = self.host.text().strip(), self.code.text().strip().replace(" ", "")
        if not host or not code:
            return
        peers = [p for p in self.ctx.settings.get("peers") or [] if p["host"] != host]
        peers.append({"host": host, "port": self.port.value(), "code": code})
        self.ctx.settings.save(peers=peers)
        super().accept()
        self.ctx.win.sync_now(True)


# ---------------- change log ----------------
def changelog_text():
    """The change log of every version (CHANGELOG.md, shipped inside the app)."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for p in (os.path.join(here, "CHANGELOG.md"), os.path.join(here, "..", "..", "CHANGELOG.md")):
        try:
            with open(p, encoding="utf-8") as f:
                return f.read()
        except OSError:
            continue
    return "# What's new in MuZiqMD\n\nThe change log isn't included in this copy."


def changelog_dialog(ctx, parent=None):
    from PySide6.QtWidgets import QTextBrowser, QVBoxLayout
    d = QDialog(parent or ctx.win)
    d.setWindowTitle("MuZiqMD — change log")
    lay = QVBoxLayout(d)
    lay.setContentsMargins(px(16), px(16), px(16), px(12))
    tb = QTextBrowser()
    tb.setOpenExternalLinks(True)
    tb.setMarkdown(changelog_text())
    tb.setStyleSheet("QTextBrowser { border: none; background: transparent; }")
    lay.addWidget(tb, 1)
    bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
    bb.rejected.connect(d.reject)
    bb.accepted.connect(d.accept)
    lay.addWidget(bb)
    d.resize(px(640), px(600))
    d.exec()


# ---------------- crash reports ----------------
def crash_notice(ctx, report, safe):
    """At start-up, after the last run crashed (or after start-up crashes: safe mode)."""
    if safe:
        msg = ("MuZiqMD crashed while starting twice, so it started in safe mode: the last song, automatic volume, "
               "media keys, the visualiser, sync and scanning are off until you restart it.")
        ctx.toast(msg, 15000, "Crash report", lambda: crash_reports_dialog(ctx, report))
    elif report:
        ctx.toast("MuZiqMD closed unexpectedly last time. A crash report was saved.", 12000, "View",
                  lambda: crash_reports_dialog(ctx, report))


def crash_reports_dialog(ctx, select=None):
    """Settings → About → Crash reports: read them, copy one, open the folder."""
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices, QGuiApplication

    from ..core import crashlog
    d = QDialog(ctx.win)
    d.setWindowTitle("MuZiqMD — crash reports")
    lay = QVBoxLayout(d)
    lay.setContentsMargins(px(16), px(16), px(16), px(12))
    reps = crashlog.reports()
    lay.addWidget(QLabel("When MuZiqMD crashes, what it was doing is saved here. To report a problem, copy the report "
                         "and send it along (it holds no personal files, only song names that were in the log)."
                         if reps else "No crash reports — MuZiqMD hasn't crashed since they were kept."))
    lay.itemAt(0).widget().setWordWrap(True)
    pick = QComboBox()
    import time as _t
    for path, when in reps:
        pick.addItem(("Crash  " if os.path.basename(path).startswith("crash-") else "Error  ") +
                     _t.strftime("%d %b %Y, %H:%M", _t.localtime(when)), path)
    text = QPlainTextEdit()
    text.setReadOnly(True)
    text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)

    def show(_=None):
        p = pick.currentData()
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                text.setPlainText(f.read())
        except (OSError, TypeError):
            text.setPlainText("")
    pick.currentIndexChanged.connect(show)
    if reps:
        lay.addWidget(pick)
        lay.addWidget(text, 1)
        if select:
            i = pick.findData(select)
            if i >= 0:
                pick.setCurrentIndex(i)
        show()
    row = QHBoxLayout()
    copy = QPushButton("Copy report")
    copy.setEnabled(bool(reps))
    copy.clicked.connect(lambda: (QGuiApplication.clipboard().setText(text.toPlainText()), ctx.toast("Copied")))
    folder = QPushButton("Open the folder")
    folder.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(crashlog.folder() or "")))
    logb = QPushButton("Open the log")
    logb.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(crashlog.log_path() or "")))
    row.addWidget(copy)
    row.addWidget(folder)
    row.addWidget(logb)
    row.addStretch(1)
    bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
    bb.rejected.connect(d.reject)
    row.addWidget(bb)
    lay.addLayout(row)
    d.resize(px(760), px(560) if reps else px(160))
    d.exec()


# ---------------- updates ----------------
def check_at_start(ctx):
    """Each time MuZiqMD starts (unless it's turned off in Settings → About): ask GitHub quietly, and only
    when there's a newer MuZiqMD say so and offer to update. Nothing at all otherwise: up to date, offline,
    or no package of it for this computer yet. With automatic updates on (off unless you turn it on), the
    new version downloads in the background instead and is put in place when MuZiqMD closes."""
    auto = bool(ctx.settings.get("autoUpdate"))
    try:
        from ..plugins.gui import check_plugin_updates
        if auto or ctx.settings.get("updateCheck", True) is not False:
            check_plugin_updates(ctx, install=auto)
    except Exception as e:  # noqa: BLE001
        print("plugin updates:", e)
    if ctx.settings.get("updateCheck", True) is False and not auto:
        return
    from .. import VERSION
    from ..core import update as up

    def checked(info):
        if not info or not info.get("newer") or not info.get("asset") or not ctx.win.isVisible():
            return
        if auto and up.can_install():
            auto_download(ctx, info)
            return
        box = QMessageBox(ctx.win)
        box.setWindowTitle("MuZiqMD")
        box.setText("MuZiqMD %s is available" % info["latest"])
        box.setInformativeText("You have %s. Update now?" % VERSION)
        yes = box.addButton("Update", QMessageBox.ButtonRole.AcceptRole)
        yes.setProperty("kind", "primary")
        box.addButton("Not now", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is yes:
            update_dialog(ctx, info=info, start_now=True)

    ctx.run_bg(up.check, done=checked, error=lambda e: None)


def auto_download(ctx, info):
    """Automatic updates: download the new version quietly; it's put in place when MuZiqMD closes (or now,
    with Restart now) and used from the next start."""
    from ..core import update as up

    def done(path):
        ctx.pending_update = path
        ctx.toast("MuZiqMD %s is downloaded. It's installed when you close MuZiqMD, and used from the next start."
                  % info["latest"], 12000, "Restart now", lambda: restart_into_update(ctx))

    def failed(e):
        print("automatic update:", e)
    ctx.run_bg(lambda: up.download(info["asset"]), done=done, error=failed)


def restart_into_update(ctx):
    from PySide6.QtWidgets import QApplication

    from ..core import update as up
    path = getattr(ctx, "pending_update", None)
    if not path:
        return

    def installed(_):
        ctx.pending_update = None
        QTimer.singleShot(300, lambda: (ctx.win.close(), QApplication.instance().quit()))
    ctx.toast("Putting the new version in place…", 6000)
    ctx.run_bg(lambda: up.install(path), done=installed,
               error=lambda e: ctx.toast("The update couldn’t be installed: %s" % e, 8000))


def update_dialog(ctx, info=None, start_now=False):
    """Settings → About → Check for updates: GitHub's newest release; download it (into Downloads) and
    install it where this copy of MuZiqMD can, or say where it is to install it yourself. With `info`
    (from the check at start) it doesn't ask GitHub again, and `start_now` starts the download at once."""
    import threading
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtWidgets import QApplication, QProgressBar, QPushButton, QTextBrowser

    from .. import VERSION
    from ..core import update as up
    d = QDialog(ctx.win)
    d.setWindowTitle("MuZiqMD — updates")
    lay = QVBoxLayout(d)
    lay.setContentsMargins(px(18), px(18), px(18), px(12))
    lay.setSpacing(px(10))
    head = label("Checking GitHub for a newer MuZiqMD…", "SubTitle")
    head.setWordWrap(True)
    lay.addWidget(head)
    msg = label("You have version %s." % VERSION, muted=True, wrap=True)
    msg.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    lay.addWidget(msg)
    notes = QTextBrowser()
    notes.setOpenExternalLinks(True)
    notes.setStyleSheet("QTextBrowser { border: none; background: transparent; }")
    notes.hide()
    lay.addWidget(notes, 1)
    bar = QProgressBar()
    bar.setRange(0, 1000)
    bar.setTextVisible(False)
    bar.setFixedHeight(px(6))
    bar.hide()
    lay.addWidget(bar)
    row = QHBoxLayout()
    row.addStretch(1)
    page_btn = QPushButton("Open the releases page")
    page_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(up.PAGE + "/releases")))
    go_btn = QPushButton("Download and install")
    go_btn.setProperty("primary", True)
    go_btn.hide()
    folder_btn = QPushButton("Show in folder")
    folder_btn.hide()
    close_btn = QPushButton("Close")
    close_btn.clicked.connect(d.reject)
    for b in (page_btn, folder_btn, go_btn, close_btn):
        row.addWidget(b)
    lay.addLayout(row)
    state = {"info": None, "path": None, "cancel": threading.Event()}

    def checked(info):
        state["info"] = info
        if not info["newer"]:
            head.setText("You have the newest MuZiqMD")
            msg.setText("Version %s is the latest release on GitHub." % VERSION)
            return
        head.setText("MuZiqMD %s is available" % info["latest"])
        if info["notes"]:
            notes.setMarkdown(info["notes"])
            notes.show()
            d.resize(px(600), px(520))
        if not info["asset"]:
            msg.setText("You have %s. That release has no package for this computer yet; its page has the details."
                        % VERSION)
            return
        if up.can_install():
            msg.setText("You have %s. It downloads into your Downloads folder, then MuZiqMD closes, updates and starts "
                        "again." % VERSION)
            go_btn.setText("Download and install")
        else:
            msg.setText("You have %s. It downloads into your Downloads folder; this copy of MuZiqMD can’t replace "
                        "itself (it was installed by a package manager, or MuZiqMD may not write to its folder), so "
                        "you install it from there." % VERSION)
            go_btn.setText("Download")
        go_btn.show()

    def failed(e):
        head.setText("Couldn’t check for updates")
        msg.setText(str(e))

    def start():
        info = state["info"]
        go_btn.setEnabled(False)
        bar.show()
        head.setText("Downloading MuZiqMD %s…" % info["latest"])

        def prog(done, total):
            ctx.in_gui(lambda: bar.setValue(int(done * 1000 / total) if total else 0))

        def job():
            return up.download(info["asset"], prog, state["cancel"])

        def done(path):
            state["path"] = path
            bar.setValue(1000)
            folder_btn.show()
            folder_btn.clicked.connect(lambda: up.reveal(path))
            if up.can_install():
                head.setText("Installing MuZiqMD %s" % info["latest"])
                msg.setText("Downloaded to %s. Putting the new version in place…" % path)
                bar.setRange(0, 0)

                def installed(_):
                    bar.setRange(0, 1000)
                    bar.setValue(1000)
                    msg.setText("MuZiqMD %s is in place. MuZiqMD closes now and opens again in a moment." % info["latest"])
                    QTimer.singleShot(1200, lambda: (ctx.win.close(), QApplication.instance().quit()))

                def not_installed(e):
                    bar.setRange(0, 1000)
                    msg.setText("Downloaded to %s, but it couldn’t be installed from here (%s). Install it from "
                                "that folder." % (path, e))
                # unpacking and swapping a few thousand files takes a few seconds: not on the window's time
                ctx.run_bg(lambda: up.install(path), done=installed, error=not_installed)
            else:
                go_btn.hide()
                head.setText("MuZiqMD %s is in your Downloads folder" % info["latest"])
                msg.setText("Saved as %s. Install it from there: %s" % (path, "unzip it over your MuZiqMD folder"
                            if os.name == "nt" else "unpack it and run ./install.sh, or use the PKGBUILD inside on Arch"))

        def err(e):
            bar.hide()
            go_btn.setEnabled(True)
            head.setText("The download didn’t work")
            msg.setText(str(e))
        ctx.run_bg(job, done=done, error=err)

    go_btn.clicked.connect(start)
    d.finished.connect(lambda *_: state["cancel"].set())
    if info is not None:
        checked(info)
        if start_now and info.get("asset"):
            QTimer.singleShot(0, start)
    else:
        ctx.run_bg(up.check, done=checked, error=failed)
    d.resize(px(520), px(220))
    d.exec()
