"""Settings → Online → Lyrics sources: the order they're tried (drag a row, or its ↑ ↓ buttons),
on/off for each, and your own sources (+): a folder of lyrics files, or a website."""
from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QRadioButton, QVBoxLayout, QWidget)

from ..core import lyrics as lyricsmod
from ..core.util import new_id, ui_path
from . import icons
from .metrics import px
from .widgets import IconButton, button, dialog_scroll, fit_dialog, label

ROW = 44


class SourceList(QListWidget):
    """One row per source. Drag a row by its handle (or anywhere on it) to change the order."""

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.setObjectName("SourceList")
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QListWidget.Shape.NoFrame)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        pal = ctx.pal
        # on/off switches like the rest of Settings (inside a list Qt would draw small boxes)
        self.setStyleSheet(
            "#SourceList { background: transparent; } #SourceList::item { border-radius: %dpx; } "
            "#SourceList::item:selected { background: %s; } "
            "#SourceList QCheckBox::indicator { width: 32px; height: 18px; border-radius: 9px; background: %s; border: 1px solid %s; } "
            "#SourceList QCheckBox::indicator:checked { background: %s; border-color: %s; }"
            % (px(8), pal.surface2, pal.surface2, pal.line, pal.accent, pal.accent))
        self.model().rowsMoved.connect(lambda *a: QTimer.singleShot(0, self._moved))
        self.rebuild()

    # ---- the rows ----
    def rebuild(self):
        S = self.ctx.settings
        names = lyricsmod.source_names(S)
        order = lyricsmod.full_order(S)
        off = set(S.get("lyricsOff") or [])
        custom = {c["id"]: c for c in lyricsmod.custom_sources(S)}
        self.clear()
        for i, sid in enumerate(order):
            it = QListWidgetItem()
            it.setData(Qt.ItemDataRole.UserRole, sid)
            it.setSizeHint(QSize(0, px(ROW)))
            it.setToolTip("Drag to change the order")
            self.addItem(it)
            self.setItemWidget(it, self._row(sid, names[sid], sid not in off, i, len(order), custom.get(sid)))
        self.setFixedHeight(len(order) * px(ROW) + px(4))

    def _row(self, sid, name, on, i, n, custom):
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(px(4), 0, px(4), 0)
        lay.setSpacing(px(6))
        grip = QLabel()
        grip.setPixmap(icons.pixmap("grip", self.ctx.pal.faint, 16))
        grip.setToolTip("Drag to change the order")
        grip.setCursor(Qt.CursorShape.OpenHandCursor)
        grip.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)   # the list does the dragging
        lay.addWidget(grip)
        num = label("%d." % (i + 1), faint=True)
        num.setFixedWidth(px(22))
        lay.addWidget(num)
        c = QCheckBox(name)
        c.setChecked(on)
        c.setToolTip(("Your own source: " + (custom.get("path") or custom.get("url") or "")) if custom else name)
        c.toggled.connect(lambda v, sid=sid: self._toggle(sid, v))
        lay.addWidget(c, 1)
        if custom:
            lay.addWidget(IconButton(self.ctx, "edit", "Change this source", 15, lambda _=False, sid=sid: self._edit(sid)))
            lay.addWidget(IconButton(self.ctx, "trash", "Remove this source", 15, lambda _=False, sid=sid: self._remove(sid)))
        up = IconButton(self.ctx, "chevronUp", "Try earlier", 16, lambda _=False, i=i: self._move(i, -1))
        up.setEnabled(i > 0)
        down = IconButton(self.ctx, "chevronDown", "Try later", 16, lambda _=False, i=i: self._move(i, 1))
        down.setEnabled(i < n - 1)
        lay.addWidget(up)
        lay.addWidget(down)
        return w

    def keyPressEvent(self, e):
        # Alt+↑ / Alt+↓ move the selected source
        if e.modifiers() & Qt.KeyboardModifier.AltModifier and e.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            r = self.currentRow()
            if r >= 0:
                self._move(r, -1 if e.key() == Qt.Key.Key_Up else 1)
                self.setCurrentRow(max(0, min(self.count() - 1, r + (-1 if e.key() == Qt.Key.Key_Up else 1))))
            return
        super().keyPressEvent(e)

    # ---- changes ----
    def _ids(self):
        return [self.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.count())]

    def _moved(self):
        self.ctx.settings.save(lyricsOrder=self._ids())
        self.rebuild()      # dragged rows lose their widgets: redraw them

    def _move(self, i, d):
        order = lyricsmod.full_order(self.ctx.settings)
        j = i + d
        if 0 <= j < len(order):
            order[i], order[j] = order[j], order[i]
            self.ctx.settings.save(lyricsOrder=order)
            self.rebuild()
            self.setCurrentRow(j)

    def _toggle(self, sid, on):
        off = set(self.ctx.settings.get("lyricsOff") or [])
        off.discard(sid) if on else off.add(sid)
        self.ctx.settings.save(lyricsOff=sorted(off))

    def _edit(self, sid):
        src = next((c for c in lyricsmod.custom_sources(self.ctx.settings) if c["id"] == sid), None)
        if src and SourceDialog(self.ctx, dict(src), self).exec():
            self.rebuild()

    def _remove(self, sid):
        S = self.ctx.settings
        S.save(lyricsCustom=[c for c in lyricsmod.custom_sources(S) if c["id"] != sid],
               lyricsOrder=[p for p in lyricsmod.full_order(S) if p != sid],
               lyricsOff=[p for p in (S.get("lyricsOff") or []) if p != sid])
        self.rebuild()

    def add(self):
        if SourceDialog(self.ctx, None, self).exec():
            self.rebuild()


class SourceDialog(QDialog):
    """Add or change one of your own lyrics sources."""

    def __init__(self, ctx, src, parent=None):
        super().__init__(parent)
        self.ctx, self.src = ctx, src or {"kind": "folder"}
        self.setWindowTitle("Change a lyrics source" if src else "Add a lyrics source")
        fit_dialog(self, 600, 560)
        outer = QVBoxLayout(self)
        _, lay = dialog_scroll(outer)
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.name = QLineEdit(self.src.get("name") or "")
        self.name.setPlaceholderText("e.g. My lyrics folder")
        form.addRow("Name", self.name)
        lay.addLayout(form)

        kinds = QHBoxLayout()
        self.k_folder = QRadioButton("A folder of lyrics files")
        self.k_web = QRadioButton("A website")
        grp = QButtonGroup(self)
        grp.addButton(self.k_folder)
        grp.addButton(self.k_web)
        (self.k_web if self.src.get("kind") == "web" else self.k_folder).setChecked(True)
        kinds.addWidget(self.k_folder)
        kinds.addWidget(self.k_web)
        kinds.addStretch(1)
        lay.addLayout(kinds)

        # a folder
        self.fbox = QWidget()
        fl = QVBoxLayout(self.fbox)
        fl.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.path = QLineEdit(self.src.get("path") or "")
        self.path.setPlaceholderText("Folder with .lrc or .txt files")
        row.addWidget(self.path, 1)
        row.addWidget(button("Choose…", "ghost", "folder", ctx, self._pick))
        fl.addLayout(row)
        fl.addWidget(label("Files are matched by name, anywhere inside: “Artist - Title.lrc”, “Title.lrc”, or "
                           "“Artist/Title.lrc”. Time-synced .lrc files scroll with the song.", muted=True, wrap=True))
        lay.addWidget(self.fbox)

        # a website
        self.wbox = QWidget()
        wl = QVBoxLayout(self.wbox)
        wl.setContentsMargins(0, 0, 0, 0)
        wf = QFormLayout()
        wf.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.url = QLineEdit(self.src.get("url") or "")
        self.url.setPlaceholderText("https://example.com/api/lyrics?artist={artist}&song={title}")
        wf.addRow("Address", self.url)
        self.fmt = QComboBox()
        for k, t in (("auto", "Work it out"), ("text", "Lyrics as text (plain or .lrc)"),
                     ("json", "JSON — take one field"), ("html", "A web page — take the text between two markers")):
            self.fmt.addItem(t, k)
        self.fmt.setCurrentIndex(max(0, self.fmt.findData(self.src.get("format") or "auto")))
        wf.addRow("It sends back", self.fmt)
        self.field = QLineEdit(self.src.get("field") or "")
        self.field.setPlaceholderText("e.g. syncedLyrics, or data.lyrics, or results[0].text")
        wf.addRow("JSON field", self.field)
        self.start = QLineEdit(self.src.get("start") or "")
        self.start.setPlaceholderText('e.g. <div class="lyrics">')
        self.end = QLineEdit(self.src.get("end") or "")
        self.end.setPlaceholderText("e.g. </div>")
        wf.addRow("Starts after", self.start)
        wf.addRow("Ends before", self.end)
        wl.addLayout(wf)
        wl.addWidget(label("In the address, {artist}, {title}, {album} and {duration} (seconds) are filled in for "
                           "each song.", muted=True, wrap=True))
        lay.addWidget(self.wbox)

        # try it
        trow = QHBoxLayout()
        self.test_btn = button("Try it on the playing song", "ghost", "play", ctx, self._test)
        trow.addWidget(self.test_btn)
        trow.addStretch(1)
        lay.addLayout(trow)
        self.result = label("", muted=True, wrap=True, sel=True)
        lay.addWidget(self.result)
        lay.addStretch(1)

        bb = QDialogButtonBox()
        ok = bb.addButton("Save" if src else "Add", QDialogButtonBox.ButtonRole.AcceptRole)
        ok.setProperty("kind", "primary")
        bb.addButton("Cancel", QDialogButtonBox.ButtonRole.RejectRole)
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        outer.addWidget(bb)
        for w in (self.k_folder, self.k_web):
            w.toggled.connect(self._kind)
        self.fmt.currentIndexChanged.connect(self._kind)
        self._kind()

    def _kind(self, *a):
        web = self.k_web.isChecked()
        self.fbox.setVisible(not web)
        self.wbox.setVisible(web)
        f = self.fmt.currentData()
        self.field.setEnabled(f in ("json", "auto"))
        self.start.setEnabled(f in ("html", "auto"))
        self.end.setEnabled(f in ("html", "auto"))

    def _pick(self):
        d = QFileDialog.getExistingDirectory(self, "Folder with lyrics files", self.path.text() or "")
        if d:
            self.path.setText(ui_path(d))
            if not self.name.text().strip():
                import os
                self.name.setText(os.path.basename(d.rstrip("/\\")) or "Lyrics folder")

    def _value(self):
        web = self.k_web.isChecked()
        src = {"id": self.src.get("id") or "c-" + new_id()[:10], "kind": "web" if web else "folder",
               "name": self.name.text().strip() or ("Lyrics website" if web else "Lyrics folder")}
        if web:
            src.update(url=self.url.text().strip(), format=self.fmt.currentData(), field=self.field.text().strip(),
                       start=self.start.text(), end=self.end.text())
        else:
            src["path"] = self.path.text().strip()
        return src

    def _problem(self, src):
        if src["kind"] == "web":
            u = src["url"]
            if not u.startswith(("http://", "https://")):
                return "The address should start with https:// (or http://)."
            if "{title}" not in u:
                return "Put {title} in the address (and usually {artist}) so each song gets its own lyrics."
        else:
            import os
            if not src["path"] or not os.path.isdir(os.path.expanduser(src["path"])):
                return "Choose a folder that exists."
        return None

    def _test(self):
        src = self._value()
        msg = self._problem(src)
        if msg:
            self.result.setText(msg)
            return
        song = self.ctx.player.current
        if not song:
            self.result.setText("Play a song first, then try again.")
            return
        self.result.setText("Looking for “%s”…" % song.title)

        def done(r):
            if not r:
                self.result.setText("Nothing found for “%s — %s”." % (song.artist, song.title))
                return
            text = (r.get("plain") or "").strip().splitlines()
            kind = "time-synced lyrics" if r.get("synced") else "lyrics"
            self.result.setText("Found %s for “%s”:\n%s" % (kind, song.title, "\n".join(text[:4]) + ("\n…" if len(text) > 4 else "")))
        self.ctx.run_bg(lambda: lyricsmod.test_source(src, song), done=done,
                        error=lambda e: self.result.setText("That didn’t work: %s" % e))

    def _save(self):
        src = self._value()
        msg = self._problem(src)
        if msg:
            self.result.setText(msg)
            return
        S = self.ctx.settings
        mine = lyricsmod.custom_sources(S)
        if any(c["id"] == src["id"] for c in mine):
            mine = [src if c["id"] == src["id"] else c for c in mine]
        else:
            mine = mine + [src]
        S.save(lyricsCustom=mine)
        lyricsmod._folder_index.clear()
        self.accept()
