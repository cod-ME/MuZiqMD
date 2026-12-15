"""Song lists: a sortable, groupable table with columns you choose, the song
menu, drag to reorder (playlists, queue) and a header with Play / Shuffle."""
from PySide6.QtCore import (QAbstractTableModel, QByteArray, QMimeData, QModelIndex, QRect, QSize, Qt, QTimer, Signal)
from PySide6.QtGui import QAction, QColor, QFont, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu,
                               QStyledItemDelegate, QStyle, QTableView, QVBoxLayout, QWidget)

from ..core.library import DEFAULT_COLUMNS, FIELDS, GROUPABLE, QUERY_HELP, filter_songs, group_songs, sort_songs
from ..core.util import fmt_dur, plural
from . import icons
from .widgets import IconButton, ReflowBox, button, label, small_combo
from .metrics import px

ALIGN_RIGHT = {"track", "year", "duration", "plays", "skips", "bitrate", "sampleRate", "bpm", "size", "listened", "disc"}
WIDTHS = {"musicKey": 120, "track": 46, "title": 260, "artist": 180, "album": 200, "year": 62, "genre": 120, "duration": 70, "plays": 60,
          "rating": 112, "fav": 40, "mood": 120, "bpm": 56, "codec": 70, "skips": 56, "disc": 50, "bitrate": 84}
STAR, STAR_GAP = 14, 3     # rating column: star size and gap (at 100%)


class SongModel(QAbstractTableModel):
    def __init__(self, ctx, columns):
        super().__init__()
        self.ctx = ctx
        self.columns = list(columns)
        self.rows = []        # Song or ("group", label, count)
        self.songs = []       # songs only, in display order
        self.reorder_cb = None

    def set_rows(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.songs = [r for r in rows if not isinstance(r, tuple)]
        self.endResetModel()

    def set_columns(self, cols):
        self.beginResetModel()
        self.columns = list(cols)
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.columns)

    def song_at(self, row):
        r = self.rows[row] if 0 <= row < len(self.rows) else None
        return None if r is None or isinstance(r, tuple) else r

    def headerData(self, section, orient, role=Qt.ItemDataRole.DisplayRole):
        if orient == Qt.Orientation.Horizontal and 0 <= section < len(self.columns):
            f = self.columns[section]
            if role == Qt.ItemDataRole.DisplayRole:
                return FIELDS[f]["label"] if f in FIELDS else f
            if role == Qt.ItemDataRole.TextAlignmentRole:
                return int((Qt.AlignmentFlag.AlignRight if f in ALIGN_RIGHT else Qt.AlignmentFlag.AlignLeft)
                           | Qt.AlignmentFlag.AlignVCenter)
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        r = self.rows[index.row()]
        if isinstance(r, tuple):
            if role == Qt.ItemDataRole.DisplayRole and index.column() == 0:
                return "%s  ·  %s" % (r[1], plural(r[2], "song"))
            return None
        f = self.columns[index.column()]
        if role == Qt.ItemDataRole.DisplayRole:
            if f == "rating":
                return ""     # drawn as stars you can click
            v = FIELDS[f]["get"](r, self.ctx.L) if f in FIELDS else ""
            return "" if v is None else str(v)
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return int((Qt.AlignmentFlag.AlignRight if f in ALIGN_RIGHT else Qt.AlignmentFlag.AlignLeft)
                       | Qt.AlignmentFlag.AlignVCenter)
        if role == Qt.ItemDataRole.ForegroundRole:
            if r is self.ctx.player.current:
                return QColor(self.ctx.pal.accent_ink)
            if f not in ("title",):
                return QColor(self.ctx.pal.muted)
        if role == Qt.ItemDataRole.ToolTipRole and f in ("title", "album", "artist", "path", "folder"):
            return FIELDS[f]["get"](r, self.ctx.L)
        if role == Qt.ItemDataRole.ToolTipRole and f == "rating":
            v = self.ctx.L.stat(r)["rating"]
            return ("%g of 5 stars — click to change" % v) if v else "Click a star to rate (left half: half a star)"
        return None

    def flags(self, index):
        if not index.isValid():
            return Qt.ItemFlag.ItemIsDropEnabled if self.reorder_cb else Qt.ItemFlag.NoItemFlags
        r = self.rows[index.row()]
        if isinstance(r, tuple):
            return Qt.ItemFlag.ItemIsEnabled
        fl = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsDragEnabled
        return fl

    # drag to reorder (playlists / queue)
    def supportedDropActions(self):
        return Qt.DropAction.MoveAction

    def mimeTypes(self):
        return ["application/x-muziqmd-rows"]

    def mimeData(self, indexes):
        rows = sorted({i.row() for i in indexes})
        md = QMimeData()
        md.setData("application/x-muziqmd-rows", QByteArray(",".join(map(str, rows)).encode()))
        return md

    def dropMimeData(self, data, action, row, column, parent):
        if not self.reorder_cb or not data.hasFormat("application/x-muziqmd-rows"):
            return False
        rows = [int(x) for x in bytes(data.data("application/x-muziqmd-rows")).decode().split(",") if x]
        if row < 0:
            row = parent.row() if parent.isValid() else len(self.rows)
        moving = [self.rows[i] for i in rows]
        keep = [r for i, r in enumerate(self.rows) if i not in rows]
        before = len([i for i in rows if i < row])
        ins = row - before
        new = keep[:ins] + moving + keep[ins:]
        QTimer.singleShot(0, lambda: self.reorder_cb(new, rows, row))
        return False


class TitleDelegate(QStyledItemDelegate):
    """Group header rows, and a note icon next to the song that's playing."""

    def __init__(self, ctx, table):
        super().__init__(table)
        self.ctx, self.table = ctx, table

    def paint(self, painter, option, index):
        model = index.model()
        r = model.rows[index.row()]
        if isinstance(r, tuple):
            painter.save()
            f = QFont(option.font)
            f.setBold(True)
            f.setPixelSize(px(16))
            painter.setFont(f)
            painter.setPen(QColor(self.ctx.pal.accent_ink))
            rect = QRect(option.rect.left() + 8, option.rect.top(), self.table.viewport().width() - 16, option.rect.height())
            painter.drawText(rect, int(Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignLeft),
                             index.data(Qt.ItemDataRole.DisplayRole) or "")
            painter.restore()
            return
        if model.columns[index.column()] == "title" and self.table.thumbs:
            # a small cover in front of the title
            from PySide6.QtWidgets import QStyleOptionViewItem
            opt = QStyleOptionViewItem(option)
            self.initStyleOption(opt, index)
            style = opt.widget.style() if opt.widget else None
            if style is not None:
                style.drawPrimitive(QStyle.PrimitiveElement.PE_PanelItemViewItem, opt, painter, opt.widget)
            sz = min(px(26), option.rect.height() - px(6))
            ar = QRect(option.rect.left() + px(4), option.rect.center().y() - sz // 2 + 1, sz, sz)
            pm = self.ctx.art.thumb(r, sz)
            from .art import draw_cover, placeholder
            draw_cover(painter, ar, pm if pm is not None else placeholder(r.albumKey, sz, self.ctx.pal), px(4))
            option = QStyleOptionViewItem(option)
            option.rect = option.rect.adjusted(sz + px(8), 0, 0, 0)
        if model.columns[index.column()] == "title" and self.ctx.finished(r):
            # heard to the end: a tick in front of the title
            from PySide6.QtWidgets import QStyleOptionViewItem
            if not self.table.thumbs:
                opt = QStyleOptionViewItem(option)
                self.initStyleOption(opt, index)
                style = opt.widget.style() if opt.widget else None
                if style is not None:
                    style.drawPrimitive(QStyle.PrimitiveElement.PE_PanelItemViewItem, opt, painter, opt.widget)
            pm = icons.tick_badge(self.ctx.pal.accent, self.ctx.pal.on_accent, 16)
            w = pm.width() / pm.devicePixelRatio()
            painter.drawPixmap(option.rect.left() + px(4), int(option.rect.center().y() - w / 2 + 1), pm)
            option = QStyleOptionViewItem(option)
            option.rect = option.rect.adjusted(int(w) + px(8), 0, 0, 0)
        if model.columns[index.column()] == "rating":
            super().paint(painter, option, index)     # selection / hover background
            from .widgets import paint_stars
            hv = self.table.star_hover
            hover = hv[1] if hv and hv[0] == index.row() else None
            rect = option.rect.adjusted(px(8), 0, 0, 0)
            paint_stars(painter, rect, self.ctx.L.stat(r)["rating"], self.ctx.pal, px(STAR), px(STAR_GAP), hover)
            return
        if model.columns[index.column()] == "title" and r is self.ctx.player.current:
            super().paint(painter, option, index)
            pm = icons.pixmap("volume" if self.ctx.player.playing else "pause", self.ctx.pal.accent, 14)
            painter.drawPixmap(option.rect.right() - px(20), option.rect.center().y() - px(7), pm)
            return
        super().paint(painter, option, index)


class SongTable(QTableView):
    play_requested = Signal(int)

    def __init__(self, ctx, columns=None, reorder=None, menu_extra=None):
        super().__init__()
        self.ctx = ctx
        self.model_ = SongModel(ctx, columns or ctx.settings.get("columns") or DEFAULT_COLUMNS)
        self.setModel(self.model_)
        self.menu_extra = menu_extra
        self.playlist = None
        self.on_remove = None
        self.source_label = ""
        self.setItemDelegate(TitleDelegate(ctx, self))
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.verticalHeader().hide()
        self.thumbs = ctx.settings.get("thumbs", True) is not False
        self.verticalHeader().setDefaultSectionSize(px(38) if self.thumbs else px(34))
        if self.thumbs:
            ctx.art.ready.connect(self._art_ready)
        self.setMouseTracking(True)
        self.star_hover = None    # (row, value) while the mouse is over the rating stars
        self._fitting = False
        h = self.horizontalHeader()
        h.setHighlightSections(False)
        h.setSectionsMovable(True)
        h.setStretchLastSection(False)
        h.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        h.customContextMenuRequested.connect(self._header_menu)
        h.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        h.sectionResized.connect(self._col_resized)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.doubleClicked.connect(lambda i: self._play_row(i.row()))
        QShortcut(QKeySequence(Qt.Key.Key_Return), self, activated=lambda: self._play_row(self.currentIndex().row()))
        if reorder:
            self.model_.reorder_cb = reorder
            self.setDragEnabled(True)
            self.setAcceptDrops(True)
            self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
            self.setDropIndicatorShown(True)
            self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self._apply_widths()
        self._last_cur = None
        ctx.player.track_changed.connect(self._track_changed)
        ctx.player.state_changed.connect(self.viewport().update)

    def _art_ready(self, key):
        if self.isVisible():
            self.viewport().update()

    def _track_changed(self):
        """The list follows the playing song — unless you've scrolled away from the one before it."""
        self.viewport().update()
        cur = self.ctx.player.current
        prev, self._last_cur = self._last_cur, cur
        if cur is None or not self.isVisible() or self.ctx.settings.get("followPlaying", True) is False:
            return
        rows = self.model_.rows
        try:
            row = next(i for i, r in enumerate(rows) if r is cur)
        except StopIteration:
            return
        vr = self.viewport().rect()
        if prev is not None:
            prow = next((i for i, r in enumerate(rows) if r is prev), None)
            if prow is not None:
                y = self.rowViewportPosition(prow)
                if y < -self.rowHeight(prow) or y > vr.height():
                    return   # you were looking elsewhere: leave the list alone
        idx = self.model_.index(row, 0)
        self.scrollTo(idx, QAbstractItemView.ScrollHint.EnsureVisible)

    def scroll_to_playing(self):
        cur = self.ctx.player.current
        row = next((i for i, r in enumerate(self.model_.rows) if r is cur), None)
        if row is not None:
            self.scrollTo(self.model_.index(row, 0), QAbstractItemView.ScrollHint.PositionAtCenter)

    def _saved_widths(self):
        from .metrics import SCALE
        return {k: int(v * SCALE) for k, v in (self.ctx.settings.get("colWidths") or {}).items()}

    def _apply_widths(self):
        h = self.horizontalHeader()
        saved = self._saved_widths()
        self._fitting = True
        for i, f in enumerate(self.model_.columns):
            h.setSectionResizeMode(i, QHeaderView.ResizeMode.Interactive)
            self.setColumnWidth(i, saved.get(f) or px(WIDTHS.get(f, 120)))
        self._fitting = False
        self._fit_columns()

    # Columns drop out, least useful first, when the table gets narrow (and come back when it widens),
    # so the title never gets squeezed to nothing and nothing needs scrolling sideways.
    DROP_ORDER = ["comment", "file", "folder", "size", "sampleRate", "bitrate", "codec", "musicKey", "bpm", "added", "lastPlayed",
                  "skips", "listened", "composer", "albumArtist", "disc", "mood", "genre", "rating", "fav", "plays",
                  "year", "track", "album", "duration", "artist"]

    def _fit_columns(self):
        """Hide what doesn't fit; the title takes the room that's left — unless you've sized it yourself."""
        cols = self.model_.columns
        avail = (self.viewport().width() or self.width()) - 2
        if avail <= 0:
            return
        saved = self._saved_widths()
        need_title = saved.get("title") or px(150)
        shown = set(cols)
        widths = {f: saved.get(f) or px(WIDTHS.get(f, 120)) for f in cols if f != "title"}
        total = sum(widths.values()) + need_title
        for f in self.DROP_ORDER:
            if total <= avail:
                break
            if f in shown and f != "title":
                shown.discard(f)
                total -= widths[f]
        self._fitting = True
        for i, f in enumerate(cols):
            self.setColumnHidden(i, f not in shown)
            if f in shown and f != "title":
                self.setColumnWidth(i, widths[f])
        if "title" in cols:
            ti = cols.index("title")
            if "title" in saved:
                self.setColumnWidth(ti, saved["title"])
            else:
                rest = avail - sum(widths[f] for f in shown if f != "title")
                self.setColumnWidth(ti, max(px(150), rest))
        self._fitting = False

    def _col_resized(self, i, old, new):
        """You dragged a column's edge: remember its width (the title then stops filling the leftover room)."""
        if self._fitting or not (0 <= i < len(self.model_.columns)) or new <= 0:
            return
        from .metrics import SCALE
        f = self.model_.columns[i]
        w = dict(self.ctx.settings.get("colWidths") or {})
        w[f] = round(new / SCALE)
        self.ctx.settings["colWidths"] = w
        if f != "title" and "title" not in w:
            QTimer.singleShot(0, self._fit_columns)

    def reset_widths(self):
        self.ctx.settings.save(colWidths={})
        self._apply_widths()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit_columns()

    # ---- the rating column: click the stars ----
    def _star_at(self, pos):
        idx = self.indexAt(pos)
        if not idx.isValid() or self.model_.columns[idx.column()] != "rating":
            return None
        s = self.model_.song_at(idx.row())
        if s is None:
            return None
        x = pos.x() - self.visualRect(idx).left() - px(8)
        from .widgets import stars_value_at
        return idx.row(), s, x

    def mousePressEvent(self, e):
        hit = self._star_at(e.position().toPoint()) if e.button() == Qt.MouseButton.LeftButton else None
        if hit is not None:
            row, s, x = hit
            from .widgets import stars_value_at
            v = stars_value_at(x, px(STAR), px(STAR_GAP), self.ctx.L.stat(s)["rating"])
            if v is not None:
                self.ctx.state.set_rating(s.key, v)
                self.star_hover = None
                self.viewport().update()
                e.accept()
                return
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e):
        if self._star_at(e.position().toPoint()) is not None:
            e.accept()      # double-clicking the stars rates, it doesn't play the song
            return
        super().mouseDoubleClickEvent(e)

    def mouseMoveEvent(self, e):
        hit = self._star_at(e.position().toPoint())
        new = None
        if hit is not None:
            from .widgets import stars_value_at
            v = stars_value_at(hit[2], px(STAR), px(STAR_GAP), None)
            new = (hit[0], v) if v is not None else None
        if new != self.star_hover:
            self.star_hover = new
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if new else Qt.CursorShape.ArrowCursor)
            self.viewport().update()
        super().mouseMoveEvent(e)

    def leaveEvent(self, e):
        if self.star_hover:
            self.star_hover = None
            self.viewport().update()
        super().leaveEvent(e)

    def set_rows(self, rows):
        self.clearSpans()
        self.model_.set_rows(rows)
        for i, r in enumerate(rows):
            if isinstance(r, tuple):
                self.setSpan(i, 0, 1, max(1, len(self.model_.columns)))
                self.setRowHeight(i, px(46))

    def songs(self):
        return self.model_.songs

    def selected_songs(self):
        rows = sorted({i.row() for i in self.selectionModel().selectedRows()})
        return [s for s in (self.model_.song_at(r) for r in rows) if s is not None]

    def _play_row(self, row):
        s = self.model_.song_at(row)
        if s is None:
            return
        if s is self.ctx.player.current:
            self.ctx.player.toggle()   # double-click the playing song: pause / play
            return
        songs = self.model_.songs
        spoken = s.podcast or s.book    # episodes and chapters always play in order
        self.ctx.play(songs, songs.index(s), label=self.source_label,
                      shuffle=False if (spoken or not self.ctx.player.shuffle) else None)

    def _menu(self, pos):
        idx = self.indexAt(pos)
        if not idx.isValid():
            return
        if not self.selectionModel().isRowSelected(idx.row(), QModelIndex()):
            self.selectRow(idx.row())
        songs = self.selected_songs()
        self.ctx.song_menu(songs, self, self.viewport().mapToGlobal(pos), playlist=self.playlist,
                           on_remove=(lambda: self.on_remove(songs)) if self.on_remove else None,
                           extra=self.menu_extra(songs) if self.menu_extra else None)

    def _header_menu(self, pos):
        m = QMenu(self)
        m.addSection("Columns")
        cols = list(self.model_.columns)
        for f in ["track", "title", "artist", "album", "albumArtist", "year", "genre", "mood", "composer", "duration",
                  "plays", "skips", "listened", "rating", "fav", "lastPlayed", "added", "bpm", "musicKey", "codec", "bitrate",
                  "sampleRate", "disc", "folder", "file", "size", "comment"]:
            a = QAction(FIELDS[f]["label"], m)
            a.setCheckable(True)
            a.setChecked(f in cols)
            a.setEnabled(f != "title")
            a.triggered.connect(lambda on, f=f: self._toggle_col(f, on))
            m.addAction(a)
        m.addSeparator()
        m.addAction("Reset column widths", self.reset_widths)
        m.exec(self.horizontalHeader().mapToGlobal(pos))

    def _toggle_col(self, f, on):
        cols = [c for c in self.model_.columns if c != f]
        if on:
            order = ["track", "title", "artist", "album", "albumArtist", "year", "genre", "mood", "composer", "duration"]
            cols.insert(order.index(f) if f in order and order.index(f) <= len(cols) else len(cols), f)
        self.ctx.settings.save(columns=cols)
        self.model_.set_columns(cols)
        self._apply_widths()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Delete and self.on_remove:
            songs = self.selected_songs()
            if songs:
                self.on_remove(songs)
            return
        super().keyPressEvent(e)


class SongListPanel(QWidget):
    """Header (title, counts, Play / Shuffle, filter, group, sort) above a SongTable."""

    def __init__(self, ctx, title="", label_text="", show_tools=True, reorder=None, hero=None, default_sort=None,
                 sortable=True, groupable=True, actions=None):
        super().__init__()
        self.ctx = ctx
        self.all = []
        self.group = ""
        self.sort = default_sort
        self.sortable = sortable
        self.source_label = label_text or title
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(28), px(20), px(28), px(0))
        lay.setSpacing(px(10))
        top = QHBoxLayout()
        top.setSpacing(px(18))
        if hero is not None:
            top.addWidget(hero)
        info = QVBoxLayout()
        info.setSpacing(px(4))
        self.title = label(title, "PageTitle")
        self.title.setWordWrap(True)
        self.sub = label("", muted=True)
        info.addStretch(1)
        info.addWidget(self.title)
        info.addWidget(self.sub)
        btns = QHBoxLayout()
        btns.setSpacing(px(8))
        self.play_btn = button("Play", "primary", "play", ctx, self._play_all)
        self.shuffle_btn = button("Shuffle", None, "shuffle", ctx, self._shuffle_all)
        btns.addWidget(self.play_btn)
        btns.addWidget(self.shuffle_btn)
        for a in actions or []:
            btns.addWidget(a)
        btns.addStretch(1)
        info.addLayout(btns)
        top.addLayout(info, 1)
        lay.addLayout(top)
        self.tools = QHBoxLayout()
        self.tools.setSpacing(px(8))
        self.tools_row = ReflowBox(620, 8)     # narrow: the filter gets its own line above the menus
        self.filter = QLineEdit()
        self.filter.setObjectName("Search")
        self.filter.setPlaceholderText("Filter…   e.g. " + QUERY_HELP.split("  ")[0])
        self.filter.setToolTip("Search, or filter with fields:\n" + QUERY_HELP.replace("  ", "\n"))
        self.filter.setClearButtonEnabled(True)
        self.filter.addAction(icons.icon("search", ctx.pal.faint, 16), QLineEdit.ActionPosition.LeadingPosition)
        info = self.filter.addAction(icons.icon("info", ctx.pal.muted, 16, ctx.pal.accent_ink), QLineEdit.ActionPosition.TrailingPosition)
        info.setToolTip("How to filter")
        info.triggered.connect(self._filter_help)
        self.filter.textChanged.connect(lambda: self._debounce.start())
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(160)
        self._debounce.timeout.connect(self.refresh)
        self.tools_row.box.addWidget(self.filter, 1)
        self.group_box = small_combo(10)
        self.group_box.addItem("No grouping", "")
        for f in GROUPABLE:
            self.group_box.addItem("Group by " + FIELDS[f]["label"].lower(), f)
        self.group_box.currentIndexChanged.connect(self._group_changed)
        self.sort_box = small_combo(10)
        self.sort_box.addItem("Default order", None)
        for f in ["title", "artist", "album", "year", "duration", "plays", "lastPlayed", "added", "rating", "genre", "mood",
                  "bpm", "track"]:
            self.sort_box.addItem("Sort: " + FIELDS[f]["label"].lower(), f)
        self.sort_box.currentIndexChanged.connect(self._sort_changed)
        self.dir_btn = IconButton(ctx, "sort", "Reverse order", 18, self._reverse, checkable=True)
        if groupable:
            self.tools.addWidget(self.group_box)
        if sortable:
            self.tools.addWidget(self.sort_box)
            self.tools.addWidget(self.dir_btn)
        tw = QWidget()
        tw.setLayout(self.tools)
        self.tools.setContentsMargins(0, 0, 0, 0)
        self.tools_row.box.addWidget(tw, 0)
        if show_tools:
            lay.addWidget(self.tools_row)
        self.table = SongTable(ctx, reorder=reorder)
        self.table.source_label = self.source_label
        lay.addWidget(self.table, 1)
        self.empty = label("", muted=True, wrap=True)
        self.empty.hide()
        lay.addWidget(self.empty)

    def _filter_help(self):
        """The filter's syntax, in a small window (the ⓘ in the filter box)."""
        from PySide6.QtWidgets import QDialog, QDialogButtonBox
        from ..core.library import QUERY_HELP
        from .widgets import fit_dialog
        d = QDialog(self)
        d.setWindowTitle("Filtering songs")
        fit_dialog(d, 620, 600)
        v = QVBoxLayout(d)
        v.addWidget(label("Type words to search titles, artists, albums… or use fields:", wrap=True))
        rows = [
            ("radiohead", "any field contains “radiohead”"),
            ("artist:bowie", "artist contains “bowie” (also a: al: g: y: f: …)"),
            ("genre:=rock", "genre is exactly “rock”"),
            ("genre:jazz|soul", "either value"),
            ("year:1990-1999", "a range (also year:>2010, year:<=1979)"),
            ("plays:>10   rating:>=4", "numbers from your listening history"),
            ("added:<30d", "added in the last 30 days (h, d, w, mo, y)"),
            ("lastplayed:>6mo", "not played for six months"),
            ("added:2024-05", "added in May 2024"),
            ("duration:>6:00", "longer than six minutes"),
            ("is:fav  is:unplayed  is:lossless", "flags: fav, played, unplayed, rated, skipped, compilation, lossless, lossy"),
            ("has:lyrics  has:art", "what the file contains"),
            ("format:flac  ext:opus", "by format or file extension"),
            ('folder:"Live Sets"', "quotes keep spaces together"),
            ("-genre:christmas", "a minus sign excludes matches"),
        ]
        from PySide6.QtWidgets import QGridLayout
        g = QGridLayout()
        g.setHorizontalSpacing(px(16))
        g.setVerticalSpacing(px(6))
        for i, (q, what) in enumerate(rows):
            a = label(q)
            a.setStyleSheet("color: %s; font-weight: 600;" % self.ctx.pal.accent_ink)
            a.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            g.addWidget(a, i, 0)
            g.addWidget(label(what, muted=True, wrap=True), i, 1)
        g.setColumnStretch(1, 1)
        from .widgets import dialog_scroll
        body = QWidget()
        body.setLayout(g)
        v.addWidget(body, 1)
        v.addStretch(1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(d.reject)
        bb.accepted.connect(d.accept)
        v.addWidget(bb)
        d.exec()

    def set_songs(self, songs, sub=None):
        self.all = list(songs)
        self.refresh()
        if sub is not None:
            self.sub.setText(sub)

    def summary(self, songs):
        secs = sum(s.dur or 0 for s in songs)
        return "%s · %s" % (plural(len(songs), "song"), fmt_dur(secs) if secs < 3600 else "%.1f h" % (secs / 3600))

    def visible(self):
        songs = filter_songs(self.all, self.filter.text(), self.ctx.L) if self.filter.text().strip() else list(self.all)
        f = self.sort_box.currentData()
        if f:
            songs = sort_songs(songs, [{"field": f, "dir": -1 if self.dir_btn.isChecked() else 1}], self.ctx.L)
        elif self.sort:
            songs = sort_songs(songs, self.sort, self.ctx.L)
            if self.dir_btn.isChecked():
                songs.reverse()
        elif self.dir_btn.isChecked():
            songs.reverse()
        return songs

    def refresh(self):
        songs = self.visible()
        g = self.group_box.currentData()
        rows = []
        if g:
            for grp in group_songs(songs, g, self.ctx.L):
                rows.append(("group", grp["label"], len(grp["songs"])))
                rows += grp["songs"]
        else:
            rows = songs
        self.table.set_rows(rows)
        if not self.sub.text() or self.filter.text().strip() or True:
            self.sub.setText(self.summary(songs) if songs or self.all else "")
        self.play_btn.setEnabled(bool(songs))
        self.shuffle_btn.setEnabled(bool(songs))

    def _group_changed(self):
        self.refresh()

    def _sort_changed(self):
        self.refresh()

    def _reverse(self):
        self.refresh()

    def _play_all(self):
        songs = self.table.songs()
        if songs:
            self.ctx.play(songs, 0, label=self.source_label, shuffle=False)

    def _shuffle_all(self):
        songs = self.table.songs()
        if songs:
            self.ctx.shuffle(songs, label=self.source_label)

    def set_empty(self, text):
        self.empty.setText(text)
        self.empty.setVisible(bool(text) and not self.all)
        self.table.setVisible(bool(self.all) or not text)
