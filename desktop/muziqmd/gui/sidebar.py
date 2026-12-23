"""Sidebar: Songs, Browse, SmartDJ, Podcasts, Listening, Playlists, Favourites and Folders — in the
order you choose (right-click → Arrange sidebar), each one hideable. Playlists and Folders fold
open and closed and can be made taller or shorter by dragging the line under them. When the
sidebar is made narrow it turns into a rail of icons."""
from PySide6.QtCore import QPoint, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QColor
from PySide6.QtWidgets import (QButtonGroup, QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QLabel, QListWidget,
                               QListWidgetItem, QMenu, QProgressBar, QPushButton, QScrollArea, QSizePolicy, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from ..core.util import basename, plural
from . import icons
from .metrics import px, qsize
from .theme import logo_pixmap
from .widgets import IconButton, fit_dialog, label

# Every section the sidebar can show: key -> (title, icon, route or None for the folding ones)
SECTIONS = {
    "songs": ("Songs", "note", "songs"),
    "browse": ("Browse", "browse", "browse"),
    "dj": ("SmartDJ", "dj", "dj"),
    "podcasts": ("Podcasts", "podcast", "podcasts"),
    "books": ("Audiobooks", "book", "books"),
    "stats": ("Listening", "chart", "stats"),
    "playlists": ("Playlists", "playlist", None),
    "favs": ("Favourites", "heart", "favs"),
    "folders": ("Folders", "folder", None),
}
DEFAULT_ORDER = ["songs", "browse", "dj", "podcasts", "books", "stats", "playlists", "favs", "folders"]
RAIL = 150   # narrower than this (at 100%), the sidebar shows icons only


def nav_order(settings):
    order = [k for k in (settings.get("navOrder") or []) if k in SECTIONS]
    for k in DEFAULT_ORDER:   # sections added in a newer version slot in after their neighbour
        if k not in order:
            i = DEFAULT_ORDER.index(k)
            before = next((order.index(x) + 1 for x in reversed(DEFAULT_ORDER[:i]) if x in order), 0)
            order.insert(before, k)
    # plugins' pages and sources: where you put them, or at the end
    order += [k for k in SECTIONS if k not in order]
    return order


def plugin_sections(mgr):
    """Put the pages and sources of the plugins that are on into SECTIONS (and take out the rest)."""
    from ..plugins.gui import sidebar_sections
    for k in [k for k in SECTIONS if k.startswith(("plugin:", "source:"))]:
        del SECTIONS[k]
    SECTIONS.update(sidebar_sections(mgr))


def build_tree(L, roots):
    """{path: node}; node = dict(name, path, kids{name: node}, count)."""
    tops = []
    for r in sorted(roots, key=len):
        node = {"name": basename(r.rstrip("/")) or r, "path": r.rstrip("/") or r, "kids": {}, "count": 0}
        tops.append(node)
    for s in L.all_songs:
        root = next((n for n in tops if s.p.startswith(n["path"] + "/")), None)
        if root is None:
            continue
        parts = s.p[len(root["path"]) + 1:].split("/")[:-1]
        node = root
        node["count"] += 1
        path = root["path"]
        for part in parts:
            path += "/" + part
            nxt = node["kids"].get(part)
            if nxt is None:
                nxt = node["kids"][part] = {"name": part, "path": path, "kids": {}, "count": 0}
            nxt["count"] += 1
            node = nxt
    return tops


class Grip(QWidget):
    """The line under Playlists / Folders: drag it to make the section taller or shorter;
    double-click to let it size itself again."""

    def __init__(self, block):
        super().__init__()
        self.block = block
        self.setObjectName("Grip")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(px(7))
        self.setCursor(Qt.CursorShape.SizeVerCursor)
        self.setToolTip("Drag to resize · double-click to size automatically")
        self._start = None

    def mousePressEvent(self, e):
        self._start = (e.globalPosition().y(), self.block.body.height())
        self.setProperty("active", True)
        self.style().polish(self)

    def mouseMoveEvent(self, e):
        if self._start:
            y0, h0 = self._start
            self.block.drag_to(int(h0 + e.globalPosition().y() - y0))

    def mouseReleaseEvent(self, e):
        self._start = None
        self.setProperty("active", False)
        self.style().polish(self)
        self.block.drag_done()

    def mouseDoubleClickEvent(self, e):
        self.block.set_auto()


class Block(QWidget):
    """A folding sidebar section with a header (title, actions) and a body (list or tree)."""

    def __init__(self, side, key, body, actions=()):
        super().__init__()
        self.side, self.key, self.body = side, key, body
        title, ic, _ = SECTIONS[key]
        st = side.block_state(key)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, px(4), 0, 0)
        v.setSpacing(0)
        head = QHBoxLayout()
        head.setSpacing(px(2))
        self.toggle = QPushButton(title)
        self.toggle.setObjectName("SideHead")
        self.toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle.setIconSize(qsize(12))
        self.toggle.clicked.connect(self.flip)
        self.toggle.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.toggle.customContextMenuRequested.connect(lambda pos: side.section_menu(key, self.toggle.mapToGlobal(pos)))
        head.addWidget(self.toggle, 1)
        for a in actions:
            head.addWidget(a)
        v.addLayout(head)
        v.addWidget(body)
        self.grip = Grip(self)
        v.addWidget(self.grip)
        self.collapsed = bool(st.get("collapsed"))
        self.manual = st.get("h")
        self.apply()

    def flip(self):
        self.collapsed = not self.collapsed
        self.apply()
        self.side.save_block(self.key, collapsed=self.collapsed)

    def apply(self):
        ctx = self.side.ctx
        self.toggle.setIcon(icons.icon("chevronRight" if self.collapsed else "chevronDown", ctx.pal.faint, 12))
        self.toggle.setToolTip(("Show " if self.collapsed else "Fold away ") + SECTIONS[self.key][0])
        self.body.setVisible(not self.collapsed)
        self.grip.setVisible(not self.collapsed)
        if self.collapsed:
            self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
            self.side.set_stretch(self, 0)
            self.side.update_tail()
            return
        if self.manual:
            h = px(self.manual)
            self.body.setMinimumHeight(h)
            self.body.setMaximumHeight(h)
            self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
            self.side.set_stretch(self, 0)
        elif hasattr(self.body, "content_height"):
            # sized to what's in it (a few playlists don't need half the sidebar)
            h = self.auto_max()
            self.body.setMinimumHeight(min(h, px(56)))
            self.body.setMaximumHeight(h)
            self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
            self.side.set_stretch(self, 0)
        else:
            self.body.setMinimumHeight(px(56))
            self.body.setMaximumHeight(16777215)
            self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
            self.side.set_stretch(self, 1)
        self.side.update_tail()

    def auto_max(self):
        if hasattr(self.body, "content_height"):
            return max(px(56), self.body.content_height())
        return 16777215

    def drag_to(self, h):
        avail = self.side.sections_height()
        h = max(px(40), min(h, avail))
        from .metrics import SCALE
        self.manual = max(40, round(h / SCALE))   # remembered at 100% size
        self.body.setMinimumHeight(h)
        self.body.setMaximumHeight(h)
        self.side.set_stretch(self, 0)


    def drag_done(self):
        avail = self.side.sections_height()
        from .layout import fill_at
        snap = fill_at(self.side.ctx)
        if snap < 1.0 and self.body.height() > avail * snap:
            # dragged past the fill size: this section takes the whole sidebar; the other folding sections fold away
            self.side.fill_block(self.key)
            return
        self.side.save_block(self.key, h=self.manual)

    def set_auto(self):
        self.manual = None
        self.apply()
        self.side.save_block(self.key, h=None)


class PlaylistList(QListWidget):
    def content_height(self):
        n = max(1, self.count())
        return n * self.sizeHintForRow(0) + px(8) if self.count() else px(56)


class FolderTree(QTreeWidget):
    pass


class Sidebar(QWidget):
    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.setObjectName("Sidebar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.rail = False
        self.route = ""
        self._tree_items = {}
        outer = QVBoxLayout(self)
        outer.setContentsMargins(px(10), px(14), px(10), px(10))
        outer.setSpacing(px(2))
        self.brand = QWidget()
        bl = QHBoxLayout(self.brand)
        bl.setContentsMargins(px(4), 0, 0, 0)
        bl.setSpacing(px(10))
        self.logo = QLabel()
        self.logo.setPixmap(logo_pixmap(ctx.pal.accent, px(36), bg=ctx.pal.bg2))
        self.logo.setToolTip("MuZiqMD")
        bl.addWidget(self.logo)
        self.brand_name = label("MuZiqMD", "Brand")
        bl.addWidget(self.brand_name)
        bl.addStretch(1)
        outer.addWidget(self.brand)
        outer.addSpacing(px(10))

        self.scroll = QScrollArea()
        self.scroll.setObjectName("Transparent")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.viewport().setAutoFillBackground(False)
        self.inner = QWidget()
        self.inner.setObjectName("Transparent")
        self.sections = QVBoxLayout(self.inner)
        self.sections.setContentsMargins(0, 0, 0, 0)
        self.sections.setSpacing(px(2))
        self.scroll.setWidget(self.inner)
        outer.addWidget(self.scroll, 1)

        self.progress = QProgressBar()
        self.progress.hide()
        self.status = label("", faint=True, wrap=True)
        self.status.setStyleSheet("font-size: %dpx;" % px(11))
        outer.addWidget(self.progress)
        outer.addWidget(self.status)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.settings_btn = self._nav_button("settings", "Settings", "gear")
        outer.addWidget(self.settings_btn)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(lambda pos: self.section_menu(None, self.mapToGlobal(pos)))
        self.rebuild()

    # ---------- building ----------
    def _nav_button(self, route, text, ic, key=None):
        b = QPushButton("  " + text)
        b.setObjectName("NavItem")
        b.setCheckable(True)
        b.setIcon(icons.icon(ic, self.ctx.pal.muted, 19, active=self.ctx.pal.accent_ink))
        b.setIconSize(qsize(19))
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setToolTip(text)
        b.clicked.connect(lambda _=False, r=route: self.ctx.go(r))
        b._text = text
        if key:
            b.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            b.customContextMenuRequested.connect(lambda pos, k=key, b=b: self.section_menu(k, b.mapToGlobal(pos)))
        self.group.addButton(b)
        return b

    def rebuild(self):
        """(Re)build the sections in your order."""
        while self.sections.count():
            it = self.sections.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        for b in list(self.group.buttons()):
            if b is not self.settings_btn:
                self.group.removeButton(b)
        self.nav = {"settings": self.settings_btn}
        self.blocks = {}
        plugin_sections(self.ctx.plugins)
        hidden = set(self.ctx.settings.get("navHidden") or [])
        for key in nav_order(self.ctx.settings):
            if key in hidden:
                continue
            title, ic, route = SECTIONS[key]
            if route:
                b = self._nav_button(route, title, ic, key)
                self.nav[route] = b
                self.sections.addWidget(b)
            elif key == "playlists":
                self.sections.addWidget(self._playlists_block())
            elif key == "folders":
                self.sections.addWidget(self._folders_block())
        self.sections.addStretch(1)
        self._tail = self.sections.count() - 1
        self.refresh_playlists()
        self.refresh_tree()
        self._apply_rail()
        if self.route:
            self.set_route(self.route)

    def _playlists_block(self):
        ctx = self.ctx
        self.add_pl = IconButton(ctx, "plus", "New playlist or smart playlist", 15, self._new_menu)
        self.playlists = PlaylistList()
        self.playlists.setObjectName("SideList")
        self.playlists.setIconSize(qsize(17))
        self.playlists.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.playlists.itemClicked.connect(lambda it: ctx.go(it.data(Qt.ItemDataRole.UserRole)))
        self.playlists.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.playlists.customContextMenuRequested.connect(self._pl_menu)
        self.pl_rail = self._rail_button("playlists", "Playlists", "playlist", self._playlists_popup)
        blk = Block(self, "playlists", self.playlists, [self.add_pl])
        self.blocks["playlists"] = blk
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(blk)
        v.addWidget(self.pl_rail)
        w._block = blk
        return w

    def _folders_block(self):
        ctx = self.ctx
        self.tree = FolderTree()
        self.tree.setHeaderHidden(True)
        self.tree.setColumnCount(2)
        self.tree.setIndentation(px(14))
        self.tree.setIconSize(qsize(15))
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.itemClicked.connect(lambda it: ctx.go("folder/" + it.data(0, Qt.ItemDataRole.UserRole)))
        add = IconButton(ctx, "plus", "Add a music folder (or drop one on the window)", 15, self._add_folder)
        rescan = IconButton(ctx, "refresh", "Scan folders for new music", 15, lambda: ctx.rescan())
        self.fold_rail = self._rail_button("folders", "Folders", "folder", self._folders_popup)
        self.empty_tree = label("Add a music folder with + to see it here.", muted=True, wrap=True)
        blk = Block(self, "folders", self.tree, [add, rescan])
        blk.layout().insertWidget(2, self.empty_tree)
        self.blocks["folders"] = blk
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(blk)
        v.addWidget(self.fold_rail)
        w._block = blk
        return w

    def _rail_button(self, key, text, ic, popup):
        b = QPushButton("")
        b.setObjectName("NavItem")
        b.setProperty("rail", True)
        b.setIcon(icons.icon(ic, self.ctx.pal.muted, 19, active=self.ctx.pal.accent_ink))
        b.setIconSize(qsize(19))
        b.setToolTip(text)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.clicked.connect(lambda: popup(b))
        b.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        b.customContextMenuRequested.connect(lambda pos: self.section_menu(key, b.mapToGlobal(pos)))
        b.hide()
        return b

    def update_tail(self):
        """Leftover room goes to the end of the list unless a section (Folders) wants to grow into it."""
        if not hasattr(self, "_tail"):
            return
        grows = not self.rail and any(b.sizePolicy().verticalPolicy() == QSizePolicy.Policy.Expanding and not b.collapsed
                                      for b in self.blocks.values())
        self.sections.setStretch(self._tail, 0 if grows else 1)

    def set_stretch(self, block, n):
        for i in range(self.sections.count()):
            w = self.sections.itemAt(i).widget()
            if w is not None and getattr(w, "_block", None) is block:
                self.sections.setStretch(i, n)

    def sections_height(self):
        return max(px(120), self.scroll.viewport().height() - px(10))

    # ---------- rail (icons only) when narrow ----------
    def resizeEvent(self, e):
        super().resizeEvent(e)
        rail = self.width() < px(RAIL)
        if rail != self.rail:
            self.rail = rail
            self._apply_rail()

    def _apply_rail(self):
        rail = self.rail
        self.brand_name.setVisible(not rail)
        lay = self.layout()
        m = px(6) if rail else px(10)
        lay.setContentsMargins(m, px(14), m, px(10))
        for b in self.group.buttons():
            b.setText("" if rail else "  " + b._text)
            b.setProperty("rail", rail)
            b.style().polish(b)
        for key, blk in self.blocks.items():
            blk.setVisible(not rail)
            if rail:
                self.set_stretch(blk, 0)
            else:
                blk.apply()
        self.update_tail()
        if hasattr(self, "pl_rail") and "playlists" in self.blocks:
            self.pl_rail.setVisible(rail)
        if hasattr(self, "fold_rail") and "folders" in self.blocks:
            self.fold_rail.setVisible(rail)
        self.status.setVisible(not rail and bool(self.status.text()))

    def _playlists_popup(self, b):
        m = QMenu(self)
        m.addSection("Playlists")
        rows = [("smart", s) for s in self.ctx.state.list_smart()] + [("pl", p) for p in self.ctx.state.list_playlists()]
        for kind, p in rows:
            a = QAction(icons.icon("smart" if kind == "smart" else "playlist", self.ctx.pal.text, 16), p["name"], m)
            a.triggered.connect(lambda _=False, r=("smart/" if kind == "smart" else "playlist/") + p["id"]: self.ctx.go(r))
            m.addAction(a)
        if not rows:
            a = m.addAction("No playlists yet")
            a.setEnabled(False)
        m.addSeparator()
        m.addAction("New playlist…", self._new_pl)
        m.addAction("New smart playlist…", lambda: self.ctx.win.edit_smart(None))
        m.exec(b.mapToGlobal(QPoint(b.width(), 0)))

    def _folders_popup(self, b):
        m = QMenu(self)
        m.addSection("Folders")
        tops = build_tree(self.ctx.L, self.ctx.settings.get("roots") or [])

        def add(menu, node, depth):
            if node["kids"] and depth < 2:
                sub = menu.addMenu(icons.icon("folder", self.ctx.pal.text, 16), node["name"])
                sub.addAction("All of %s (%s)" % (node["name"], node["count"]),
                              lambda p=node["path"]: self.ctx.go("folder/" + p))
                sub.addSeparator()
                for k in sorted(node["kids"], key=str.lower):
                    add(sub, node["kids"][k], depth + 1)
            else:
                menu.addAction(icons.icon("folder", self.ctx.pal.text, 16), node["name"],
                               lambda p=node["path"]: self.ctx.go("folder/" + p))
        for n in tops:
            add(m, n, 0)
        if not tops:
            a = m.addAction("No music folders yet")
            a.setEnabled(False)
        m.addSeparator()
        m.addAction(icons.icon("plus", self.ctx.pal.text, 16), "Add a music folder…", self._add_folder)
        m.exec(b.mapToGlobal(QPoint(b.width(), 0)))

    # ---------- folding sections' sizes ----------
    def block_state(self, key):
        return dict(((self.ctx.settings.get("layout") or {}).get("side") or {}).get(key) or {})

    def save_block(self, key, **kw):
        lay = dict(self.ctx.settings.get("layout") or {})
        side = dict(lay.get("side") or {})
        st = dict(side.get(key) or {})
        st.update(kw)
        side[key] = st
        lay["side"] = side
        self.ctx.settings["layout"] = lay

    def _add_folder(self):
        import os
        from PySide6.QtWidgets import QFileDialog
        start = (self.ctx.settings.get("roots") or [os.path.expanduser("~")])[0]
        d = QFileDialog.getExistingDirectory(self, "Add a music folder", os.path.dirname(start) or start)
        if d:
            self.ctx.add_roots([d])

    def fill_block(self, key):
        """A folding section dragged past the fill size: it takes all the room, the others fold."""
        for k, blk in self.blocks.items():
            if k == key:
                blk.manual = None
                blk.collapsed = False
            else:
                blk.collapsed = True
            blk.apply()
            self.save_block(k, h=blk.manual, collapsed=blk.collapsed)
        blk = self.blocks[key]
        blk.body.setMaximumHeight(16777215)
        self.ctx.toast("%s fills the sidebar — click the other headings to open them again" % SECTIONS[key][0])

    # ---------- arranging ----------
    def section_menu(self, key, pos):
        m = QMenu(self)
        order = nav_order(self.ctx.settings)
        if key:
            m.addSection(SECTIONS[key][0])
            vis = [k for k in order if k not in set(self.ctx.settings.get("navHidden") or [])]
            i = vis.index(key) if key in vis else -1
            a = m.addAction(icons.icon("chevronUp", self.ctx.pal.text, 16), "Move up", lambda: self.move(key, -1))
            a.setEnabled(i > 0)
            a = m.addAction(icons.icon("chevronDown", self.ctx.pal.text, 16), "Move down", lambda: self.move(key, 1))
            a.setEnabled(0 <= i < len(vis) - 1)
            m.addAction(icons.icon("close", self.ctx.pal.text, 16), "Hide from the sidebar", lambda: self.hide_section(key))
            if key in self.blocks:
                blk = self.blocks[key]
                m.addAction("Size automatically", blk.set_auto)
            m.addSeparator()
        m.addAction(icons.icon("arrange", self.ctx.pal.text, 16), "Arrange sidebar…", self.arrange)
        hidden = [k for k in order if k in set(self.ctx.settings.get("navHidden") or [])]
        if hidden:
            sub = m.addMenu("Show again")
            for k in hidden:
                sub.addAction(SECTIONS[k][0], lambda k=k: self.unhide_section(k))
        m.addAction(icons.icon("sidebar", self.ctx.pal.text, 16), "Hide the sidebar", lambda: self.ctx.win.toggle_sidebar())
        m.exec(pos)

    def move(self, key, d):
        order = nav_order(self.ctx.settings)
        hidden = set(self.ctx.settings.get("navHidden") or [])
        vis = [k for k in order if k not in hidden]
        i = vis.index(key)
        j = i + d
        if not 0 <= j < len(vis):
            return
        other = vis[j]
        a, b = order.index(key), order.index(other)
        order[a], order[b] = order[b], order[a]
        self.ctx.settings.save(navOrder=order)
        self.rebuild()

    def hide_section(self, key):
        hidden = list(self.ctx.settings.get("navHidden") or [])
        if key not in hidden:
            hidden.append(key)
        self.ctx.settings.save(navHidden=hidden)
        self.rebuild()
        self.ctx.toast("%s hidden — right-click the sidebar to show it again" % SECTIONS[key][0])

    def unhide_section(self, key):
        hidden = [k for k in (self.ctx.settings.get("navHidden") or []) if k != key]
        self.ctx.settings.save(navHidden=hidden)
        self.rebuild()

    def arrange(self):
        if ArrangeDialog(self.ctx, self).exec():
            self.rebuild()

    # ---------- state ----------
    def set_route(self, route):
        self.route = route
        top = route.split("/")[0]
        top = {"group": "browse", "album": "browse", "podcast": "podcasts", "book": "books"}.get(top, top)
        b = self.nav.get(top) or self.nav.get(route)     # (a plugin's page: its own button)
        if b:
            b.setChecked(True)
        else:
            self.group.setExclusive(False)
            for x in self.group.buttons():
                x.setChecked(False)
            self.group.setExclusive(True)
        if "playlists" in self.blocks:
            for i in range(self.playlists.count()):
                it = self.playlists.item(i)
                it.setSelected(it.data(Qt.ItemDataRole.UserRole) == route)
        if "folders" in self.blocks:
            sel = route[7:] if route.startswith("folder/") else None
            self.tree.clearSelection()
            if sel:
                it = self._tree_items.get(sel)
                if it is not None:
                    it.setSelected(True)
                    p = it.parent()
                    while p is not None:
                        p.setExpanded(True)
                        p = p.parent()

    def refresh_playlists(self):
        if "playlists" not in self.blocks:
            return
        st = self.ctx.state
        self.playlists.clear()
        rows = [("smart", s) for s in st.list_smart()] + [("pl", p) for p in st.list_playlists()]
        for kind, p in rows:
            it = QListWidgetItem(icons.icon("smart" if kind == "smart" else "playlist", self.ctx.pal.muted, 17), p["name"])
            it.setData(Qt.ItemDataRole.UserRole, ("smart/" if kind == "smart" else "playlist/") + p["id"])
            it.setToolTip(p.get("q") or plural(len(p.get("items") or []), "song"))
            self.playlists.addItem(it)
        if not rows:
            it = QListWidgetItem("No playlists yet — press +")
            it.setFlags(Qt.ItemFlag.NoItemFlags)
            self.playlists.addItem(it)
        self.blocks["playlists"].apply()

    def refresh_tree(self):
        if "folders" not in self.blocks:
            return
        self.tree.clear()
        self._tree_items = {}
        roots = self.ctx.settings.get("roots") or []
        tops = build_tree(self.ctx.L, roots)
        muted = QColor(self.ctx.pal.faint)

        def add(parent, node, depth):
            it = QTreeWidgetItem([node["name"], str(node["count"]) if node["count"] else ""])
            it.setData(0, Qt.ItemDataRole.UserRole, node["path"])
            it.setIcon(0, icons.icon("folder", self.ctx.pal.muted, 15))
            it.setForeground(1, muted)
            it.setTextAlignment(1, int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter))
            it.setToolTip(0, node["path"] + ("\n%d subfolders" % len(node["kids"]) if node["kids"] else ""))
            self._tree_items[node["path"]] = it
            if parent is None:
                self.tree.addTopLevelItem(it)
            else:
                parent.addChild(it)
            for k in sorted(node["kids"], key=str.lower):
                add(it, node["kids"][k], depth + 1)
            if depth == 0:
                it.setExpanded(True)
        for n in tops:
            add(None, n, 0)
        self.empty_tree.setVisible(not tops and not self.blocks["folders"].collapsed)
        self.tree.setVisible(bool(tops) and not self.blocks["folders"].collapsed)

    def show_progress(self, phase, done, total, info):
        if phase == "done":
            self.progress.hide()
            info = info or {}
            self.status.setText("%s in your library" % plural(info.get("count", 0), "song"))
            self.status.setVisible(not self.rail)
            QTimer.singleShot(6000, lambda: (self.status.setText(""), self.status.hide()))
            return
        if phase == "error":
            self.status.setText(str(info))
            self.status.setVisible(not self.rail)
            return
        self.progress.show()
        self.progress.setRange(0, total or 0)
        self.progress.setValue(done)
        self.status.setText("Looking for music…" if phase == "listing" else "Reading tags %d / %d" % (done, total))
        self.status.setVisible(not self.rail)

    def show_status(self, text):
        if not self.progress.isVisible():
            self.status.setText(text)
            self.status.setVisible(bool(text) and not self.rail)

    # ---------- playlists ----------
    def _new_menu(self):
        m = QMenu(self)
        a = QAction(icons.icon("playlist", self.ctx.pal.text, 17), "New playlist…", m)
        a.triggered.connect(lambda: self._new_pl())
        m.addAction(a)
        a = QAction(icons.icon("smart", self.ctx.pal.text, 17), "New smart playlist…", m)
        a.triggered.connect(lambda: self.ctx.win.edit_smart(None))
        m.addAction(a)
        m.exec(self.add_pl.mapToGlobal(self.add_pl.rect().bottomLeft()))

    def _new_pl(self):
        pl = self.ctx.new_playlist()
        if pl:
            self.ctx.go("playlist/" + pl["id"])

    def _pl_menu(self, pos):
        it = self.playlists.itemAt(pos)
        if not it or not it.data(Qt.ItemDataRole.UserRole):
            self.section_menu("playlists", self.playlists.viewport().mapToGlobal(pos))
            return
        route = it.data(Qt.ItemDataRole.UserRole)
        kind, pid = route.split("/", 1)
        st = self.ctx.state
        p = (st.smart if kind == "smart" else st.playlists).get(pid)
        if not p:
            return
        m = QMenu(self)
        a = QAction("Rename…", m)
        a.triggered.connect(lambda: self.ctx.win.rename_list(kind, p))
        m.addAction(a)
        if kind == "smart":
            a = QAction("Edit filter…", m)
            a.triggered.connect(lambda: self.ctx.win.edit_smart(p))
            m.addAction(a)
        a = QAction(icons.icon("trash", self.ctx.pal.danger, 17), "Delete", m)
        a.triggered.connect(lambda: self.ctx.win.delete_list(kind, p))
        m.addAction(a)
        m.exec(self.playlists.viewport().mapToGlobal(pos))


class ArrangeDialog(QDialog):
    """Put the sidebar sections in any order (drag them, or use the arrows) and tick the ones to show."""

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle("Arrange sidebar")
        fit_dialog(self, 420, 520)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(16), px(14), px(16), px(14))
        lay.addWidget(label("Drag sections into the order you like. Untick the ones you don’t want in the sidebar.",
                            muted=True, wrap=True))
        row = QHBoxLayout()
        self.list = QListWidget()
        self.list.setDragDropMode(QListWidget.DragDropMode.InternalMove)
        self.list.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.list.setIconSize(qsize(18))
        self.list.setSpacing(px(2))
        self.fill(nav_order(ctx.settings), set(ctx.settings.get("navHidden") or []))
        row.addWidget(self.list, 1)
        col = QVBoxLayout()
        up = IconButton(ctx, "chevronUp", "Move up", 18, lambda: self.shift(-1))
        down = IconButton(ctx, "chevronDown", "Move down", 18, lambda: self.shift(1))
        col.addWidget(up)
        col.addWidget(down)
        col.addStretch(1)
        row.addLayout(col)
        lay.addLayout(row, 1)
        bb = QDialogButtonBox()
        bb.addButton("Default order", QDialogButtonBox.ButtonRole.ResetRole).clicked.connect(
            lambda: self.fill(DEFAULT_ORDER, set()))
        ok = bb.addButton("Save", QDialogButtonBox.ButtonRole.AcceptRole)
        ok.setProperty("kind", "primary")
        bb.addButton("Cancel", QDialogButtonBox.ButtonRole.RejectRole)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def fill(self, order, hidden):
        self.list.clear()
        for k in order:
            title, ic, _ = SECTIONS[k]
            it = QListWidgetItem(icons.icon(ic, self.ctx.pal.text, 18), title)
            it.setData(Qt.ItemDataRole.UserRole, k)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsDragEnabled)
            it.setCheckState(Qt.CheckState.Unchecked if k in hidden else Qt.CheckState.Checked)
            it.setSizeHint(QSize(0, px(36)))
            self.list.addItem(it)

    def shift(self, d):
        i = self.list.currentRow()
        j = i + d
        if i < 0 or not 0 <= j < self.list.count():
            return
        it = self.list.takeItem(i)
        self.list.insertItem(j, it)
        self.list.setCurrentRow(j)

    def accept(self):
        order, hidden = [], []
        for i in range(self.list.count()):
            it = self.list.item(i)
            k = it.data(Qt.ItemDataRole.UserRole)
            order.append(k)
            if it.checkState() != Qt.CheckState.Checked:
                hidden.append(k)
        self.ctx.settings.save(navOrder=order, navHidden=hidden)
        super().accept()
