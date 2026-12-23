"""Plugins in the window: what they add (pages, sources, looks, styles, icons, menu actions), Settings →
Plugins, and adding one (from a file or the catalogue) — always after showing what it says it does,
with a warning that a plugin can do anything MuZiqMD can."""
import os

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QFontDatabase
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
                               QHBoxLayout, QLineEdit, QMessageBox, QTextBrowser, QVBoxLayout, QWidget)

from ..core.util import plural
from ..gui import icons, theme
from ..gui.metrics import px
from ..gui.widgets import Card, FlowLayout, IconButton, Line, ScrollPage, button, dialog_scroll, fit_dialog, label
from . import catalogue
from .host import QtHost
from .package import EXT, USES, PluginError, newer

WARNING = ("Plugins can change anything in MuZiqMD and use your files, your music and the internet, like MuZiqMD "
           "itself. Install only plugins you trust.")


# ---------------- the window's host ----------------
class GuiHost(QtHost):
    def __init__(self, ctx):
        super().__init__(ctx.core, ctx.player)
        self.ctx = ctx
        self.fonts = {}                 # plugin -> [font ids it loaded]
        self.icons_set = set()          # icons plugins added or replaced
        self._pending = set()
        self._apply_timer = QTimer()
        self._apply_timer.setSingleShot(True)
        self._apply_timer.setInterval(60)
        self._apply_timer.timeout.connect(self._apply)
        self.settings_refresh = None    # Settings → Plugins, while it's open

    def attach(self, mgr):
        super().attach(mgr)
        mgr.changed.append(self._changed)

    def toast(self, text, ms=3500):
        self.in_gui(lambda: self.ctx.toast(text, ms))

    def go(self, route):
        self.in_gui(lambda: self.ctx.go(route))

    # ---- looks ----
    def add_theme(self, app, t):
        from .package import _check_theme
        t = dict(t)
        qss_text = t.pop("qss", "") or ""
        css = t.pop("css", None)    # (Android's)
        del css
        tidy = _check_theme(t, 0, None)
        key = "plugin:%s:%s" % (app.id, tidy["id"])
        font = None
        f = tidy.get("font") or {}
        if f.get("file"):
            fid = QFontDatabase.addApplicationFont(app.path(*f["file"].split("/")))
            if fid >= 0:
                self.fonts.setdefault(app.id, []).append(fid)
                fams = QFontDatabase.applicationFontFamilies(fid)
                font = f.get("family") if f.get("family") in fams or not fams else fams[0]
            else:
                app._m.fail(app.id, "theme “%s”" % tidy["label"], ValueError("couldn't load the font " + f["file"]))
        elif f.get("family"):
            font = f["family"]
        if qss_text and qss_text.lower().endswith((".qss", ".css")) and "{" not in qss_text:
            try:
                with open(app.path(*qss_text.split("/")), encoding="utf-8") as fh:
                    qss_text = fh.read()
            except OSError as e:
                app._m.fail(app.id, "theme “%s”" % tidy["label"], e)
                qss_text = ""
        theme.add_theme(key, tidy["label"], tidy["colors"], tidy["light"], font, qss_text, plugin=app.id)
        if tidy.get("accent"):
            theme.THEMES[key]["accent"] = tidy["accent"]
        self._changed("theme")

    def plugin_gone(self, app):
        theme.remove_themes(app.id)
        for fid in self.fonts.pop(app.id, []):
            QFontDatabase.removeApplicationFont(fid)
        self._changed("theme")

    def sync_look(self):
        """Style sheets and icons from the plugins that are on (before a palette is made)."""
        theme.EXTRA_QSS.clear()
        for r in self.mgr.reg["style"].values():
            theme.EXTRA_QSS.setdefault(r.owner, []).append(r.qss)
        for name in list(self.icons_set):
            if name not in self.mgr.reg["icon"]:
                icons.reset_icon(name)
                self.icons_set.discard(name)
        for name, r in self.mgr.reg["icon"].items():
            icons.set_icon(name, r.svg)
            self.icons_set.add(name)

    # ---- keeping the window up to date ----
    def _changed(self, kind):
        self._pending.add(kind)
        if kind in ("style", "icon"):
            self.sync_look()
        self._apply_timer.start()

    def _apply(self):
        kinds, self._pending = self._pending, set()
        win = self.ctx.win
        if win is None:
            return
        route = win.route or "songs"
        gone = route.startswith(("plugin/", "source/")) and route.split("/", 1)[1] not in \
            (self.mgr.reg["page"] if route.startswith("plugin/") else self.mgr.reg["source"])
        cur = self.ctx.settings.get("theme") or "dark"
        want = cur if cur in theme.THEMES else "dark"     # a plugin's look whose plugin is off: Dark till it's back
        look = "theme" in kinds and (want != self.ctx.pal.name or cur.startswith("plugin:") or route == "settings/look")
        if kinds & {"style", "icon"} or look:
            win.retheme("songs" if gone else route)
            return
        if kinds & {"page", "source"}:
            for r in [r for r in list(win.cache) if r.startswith(("plugin/", "source/")) and r != route]:
                w = win.cache.pop(r)
                win.stack.removeWidget(w)
                w.deleteLater()
            win.sidebar.rebuild()
            if gone:
                win.go("songs", push=False)
        if kinds & {"installed", "errors", "page", "source", "action"} and self.settings_refresh:
            self.settings_refresh()


def sidebar_sections(mgr):
    """{nav key: (title, icon, route)} for plugins' pages and sources in the sidebar."""
    out = {}
    if mgr is None:
        return out
    for key, r in mgr.reg["page"].items():
        if r.sidebar:
            out["plugin:" + key] = (r.title, r.icon if r.icon in icons.PATHS else "plugin", "plugin/" + key)
    for key, r in mgr.reg["source"].items():
        out["source:" + key] = (r.name, r.icon if r.icon in icons.PATHS else "cloud", "source/" + key)
    return out


# ---------------- pages ----------------
class PluginPage(ScrollPage):
    """A plugin's own page: what its build(app) returns, under its title."""
    def __init__(self, ctx, arg=None):
        super().__init__()
        self.ctx = ctx
        mgr = getattr(ctx, "plugins", None)
        r = mgr.reg["page"].get(arg or "") if mgr else None
        if r is None:
            self.lay.addWidget(label("Plugin", "PageTitle"))
            self.lay.addWidget(label("This page belongs to a plugin that's off or no longer installed.", muted=True,
                                     wrap=True))
            self.lay.addStretch(1)
            return
        self.lay.addWidget(label(r.title, "PageTitle"))
        w = mgr.call(r.owner, r.build, r.app)
        if isinstance(w, QWidget):
            self.lay.addWidget(w)
        elif w is not None and hasattr(w, "count"):     # a layout
            self.lay.addLayout(w)
        else:
            err = (mgr.errors.get(r.owner) or [{}])[-1].get("msg") or "It didn't make anything to show."
            self.lay.addWidget(label("“%s” couldn't show this page: %s" % (r.app.name, err), error=True, wrap=True))
        self.lay.addStretch(1)


class SourcePage(QWidget):
    """Songs from a plugin's source: a search box above the songs it finds (and what browse() gives
    before you search). They play, queue, like and rate like your own."""
    def __init__(self, ctx, arg=None):
        super().__init__()
        from ..gui.songtable import SongListPanel
        self.ctx = ctx
        self.mgr = mgr = getattr(ctx, "plugins", None)
        self.r = r = mgr.reg["source"].get(arg or "") if mgr else None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        bar = QHBoxLayout()
        bar.setContentsMargins(0, px(4), 0, px(4))
        bar.setSpacing(px(8))
        self.q = QLineEdit()
        self.q.setObjectName("Search")
        self.q.setClearButtonEnabled(True)
        self.q.addAction(icons.icon("search", ctx.pal.faint, 16), QLineEdit.ActionPosition.LeadingPosition)
        self.q.returnPressed.connect(self.search)
        bar.addWidget(self.q, 1)
        self.go_btn = button("Search", "primary", None, ctx, self.search)
        bar.addWidget(self.go_btn)
        name = r.name if r else "Plugin"
        self.panel = SongListPanel(ctx, name, name, show_tools=False, groupable=False)
        self.panel.layout().insertLayout(1, bar)        # the search box under the title
        lay.addWidget(self.panel, 1)
        self._job = 0
        if r is None:
            self.q.setEnabled(False)
            self.go_btn.setEnabled(False)
            self.panel.set_songs([])
            self.panel.set_empty("These songs come from a plugin that's off or no longer installed.")
            return
        self.q.setPlaceholderText("Search %s…" % r.name)
        self.panel.set_songs([])
        if r.browse:
            self._run(r.browse, "Loading…")
        else:
            self.panel.set_empty("Search %s for songs to play." % r.name)

    def search(self):
        text = self.q.text().strip()
        if not text or self.r is None:
            return
        self._run(lambda: self.r.search(text), "Searching %s…" % self.r.name, text)

    def _run(self, fn, busy, text=None):
        self._job += 1
        job = self._job
        self.panel.set_songs([])
        self.panel.set_empty(busy)
        r, mgr = self.r, self.mgr

        def work():
            tracks = fn() or []
            return [mgr.make_song(r.owner, r.id, t) for t in list(tracks)[:2000]]

        def done(songs):
            if job != self._job:
                return
            self.panel.set_songs(songs)
            self.panel.set_empty("Nothing found for “%s”." % text if text else ("Nothing here yet. Search %s for songs."
                                                                               % r.name))

        def error(e):
            if job != self._job:
                return
            mgr.fail(r.owner, "search", e)
            self.panel.set_songs([])
            self.panel.set_empty("%s couldn't search: %s" % (r.name, e))
        self.ctx.run_bg(work, done, error)


# ---------------- Settings → Plugins ----------------
def plugins_section(ctx, lay):
    mgr = getattr(ctx, "plugins", None)
    lay.addWidget(label("Plugins add to MuZiqMD or change it: streaming services, looks, fonts and icons, pages, "
                        "ways to sync playlists… " + WARNING, muted=True, wrap=True))
    if mgr is None:
        return
    if getattr(ctx, "safe_mode", False):
        lay.addWidget(label("MuZiqMD started in safe mode, so plugins are off until it's restarted.", error=True,
                            wrap=True))
    if mgr.notice:
        lay.addWidget(label(mgr.notice, error=True, wrap=True))
    btns = FlowLayout(None, 8)
    btns.addWidget(button("Add from file…", "primary", "plus", ctx, lambda: add_from_file(ctx)))
    btns.addWidget(button("Browse plugins", None, "browse", ctx, lambda: browse_dialog(ctx)))
    btns.addWidget(button("Open plugins folder", "ghost", "folder", ctx, lambda: (
        os.makedirs(mgr.dir, exist_ok=True), QDesktopServices.openUrl(QUrl.fromLocalFile(mgr.dir)))))
    btns.addStretch(1)
    lay.addLayout(btns)
    holder = QWidget()
    rows = QVBoxLayout(holder)
    rows.setContentsMargins(0, 0, 0, 0)
    rows.setSpacing(px(10))
    lay.addWidget(holder)

    def fill():
        while rows.count():
            it = rows.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        info = mgr.info()
        if not info:
            rows.addWidget(label("No plugins yet. Add one from a %s file, or browse the plugins others have made."
                                 % EXT, faint=True, wrap=True))
        for p in info:
            rows.addWidget(_plugin_row(ctx, mgr, p))
    fill()
    host = mgr.host
    host.settings_refresh = fill
    holder.destroyed.connect(lambda *_: setattr(host, "settings_refresh", None)
                             if host.settings_refresh is fill else None)
    lay.addWidget(Line())
    lay.addWidget(label("Plugin catalogue", "SubTitle"))
    lay.addWidget(label("Where Browse plugins looks: the address of a catalogue's index.json (a list of plugins kept "
                        "on GitHub, say). Leave it empty for MuZiqMD's own.", muted=True, wrap=True))
    addr = QLineEdit(ctx.settings.get("pluginCatalogue") or "")
    addr.setPlaceholderText(catalogue.DEFAULT)
    addr.editingFinished.connect(lambda: ctx.settings.save(pluginCatalogue=addr.text().strip()))
    lay.addWidget(addr)


def _plugin_row(ctx, mgr, p):
    m = p["manifest"]
    card = Card()
    v = card.lay
    top = QHBoxLayout()
    top.setSpacing(px(10))
    ic = label("")
    ic.setPixmap(_plugin_pixmap(ctx, mgr, p))
    top.addWidget(ic, 0, Qt.AlignmentFlag.AlignTop)
    text = QVBoxLayout()
    text.setSpacing(px(2))
    if m is None:
        text.addWidget(label(os.path.basename(p["folder"]), "SubTitle"))
        text.addWidget(label("Broken: %s" % p["problem"], error=True, wrap=True))
    else:
        head = m["name"] + "  " + m["version"]
        text.addWidget(label(head, "SubTitle"))
        who = " · ".join(x for x in (m["author"] and "by " + m["author"], m["license"]) if x)
        if who:
            text.addWidget(label(who, faint=True))
        if m["description"]:
            text.addWidget(label(m["description"], muted=True, wrap=True))
        if not p["here"]:
            text.addWidget(label("It has nothing for the computer version: it's for MuZiqMD on Android.", faint=True,
                                 wrap=True))
        if p["problem"]:
            text.addWidget(label(p["problem"], error=True, wrap=True))
        elif p["errors"]:
            text.addWidget(label("Went wrong %s, last: %s" % (plural(len(p["errors"]), "time"), p["errors"][-1]["msg"]),
                                 error=True, wrap=True))
    top.addLayout(text, 1)
    if m is not None and p["here"]:
        sw = QCheckBox()
        sw.setChecked(p["on"])
        sw.setToolTip("On or off")
        sw.setAccessibleName("%s on" % m["name"])
        sw.setCursor(Qt.CursorShape.PointingHandCursor)
        sw.toggled.connect(lambda on, pid=p["id"]: QTimer.singleShot(0, lambda: _toggle(ctx, mgr, pid, on)))
        top.addWidget(sw, 0, Qt.AlignmentFlag.AlignTop)
    v.addLayout(top)
    acts = FlowLayout(None, 6)
    if m is not None and m["settings"]:
        acts.addWidget(button("Settings…", None, "gear", ctx, lambda: settings_dialog(ctx, mgr, m)))
    if p["running"]:
        for r in mgr.owned("action", p["id"]):
            if r.where == "tools":
                acts.addWidget(button(r.title, None, r.icon if r.icon in icons.PATHS else None, ctx,
                                      lambda *_, r=r: mgr.call(r.owner, r.run)))
        for r in mgr.owned("page", p["id"]):
            acts.addWidget(button("Open " + r.title, "ghost", None, ctx,
                                  lambda *_, r=r: ctx.go("plugin/" + r.key)))
    if p["errors"]:
        acts.addWidget(button("What went wrong", "ghost", "warning", ctx, lambda: errors_dialog(ctx, mgr, p["id"])))
    if m is not None and m["homepage"]:
        acts.addWidget(button("Website", "link", None, ctx, lambda: QDesktopServices.openUrl(QUrl(m["homepage"]))))
    acts.addWidget(button("Remove", "ghost", "trash", ctx,
                          lambda: _remove(ctx, mgr, p)))
    acts.addStretch(1)
    v.addLayout(acts)
    return card


def _plugin_pixmap(ctx, mgr, p):
    from PySide6.QtGui import QPixmap
    m = p["manifest"]
    if m and m.get("icon") and m["icon"].lower().endswith(".png"):
        pm = QPixmap(os.path.join(p["folder"], *m["icon"].split("/")))
        if not pm.isNull():
            return pm.scaled(px(36), px(36), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    if m and m.get("icon") and m["icon"].lower().endswith(".svg"):
        from PySide6.QtCore import QByteArray, QRectF
        from PySide6.QtGui import QImage, QPainter
        from PySide6.QtSvg import QSvgRenderer
        try:
            with open(os.path.join(p["folder"], *m["icon"].split("/")), "rb") as fh:
                r = QSvgRenderer(QByteArray(fh.read()))
            img = QImage(px(36) * 2, px(36) * 2, QImage.Format.Format_ARGB32_Premultiplied)
            img.fill(Qt.GlobalColor.transparent)
            pa = QPainter(img)
            r.render(pa, QRectF(0, 0, img.width(), img.height()))
            pa.end()
            pm = QPixmap.fromImage(img)
            pm.setDevicePixelRatio(2.0)
            return pm
        except OSError:
            pass
    return icons.pixmap("plugin", ctx.pal.accent_ink if p.get("running") else ctx.pal.faint, 28)


def _toggle(ctx, mgr, pid, on):
    ok = mgr.set_on(pid, on)
    m = mgr.manifest(pid) or {}
    if on and not ok:
        ctx.toast("“%s” couldn't start: %s" % (m.get("name") or pid, mgr.problems.get(pid) or "see What went wrong"), 7000)
    else:
        ctx.toast("“%s” is %s" % (m.get("name") or pid, "on" if on else "off"))
    mgr._changed("installed")


def _remove(ctx, mgr, p):
    name = (p["manifest"] or {}).get("name") or p["id"]
    if not ctx.confirm("Remove plugin", "Remove “%s”? Its settings and what it kept go too." % name, "Remove",
                       danger=True):
        return
    mgr.remove(p["id"])
    ctx.toast("Removed “%s”" % name)


# ---------------- adding one ----------------
def add_from_file(ctx):
    path, _ = QFileDialog.getOpenFileName(ctx.win, "Add a plugin", os.path.expanduser("~"),
                                          "MuZiqMD plugins (*%s);;Zip files (*.zip);;All files (*)" % EXT)
    if path:
        install_file(ctx, path)


def install_file(ctx, path, entry=None, ask=True):
    """Check a plugin file, show what it is (with the warning), and install it if you say so."""
    mgr = ctx.plugins
    try:
        m = mgr.preview(path)
    except PluginError as e:
        QMessageBox.warning(ctx.win, "Add a plugin", "This plugin can't be added: %s." % e)
        return None
    old = mgr.manifest(m["id"])
    if ask and not confirm_install(ctx, m, old):
        return None
    try:
        m = mgr.install(path)
    except (PluginError, OSError) as e:
        QMessageBox.warning(ctx.win, "Add a plugin", "“%s” couldn't be installed: %s." % (m["name"], e))
        return None
    if entry is not None:
        st = mgr.state()
        st.setdefault(m["id"], {})["catalogue"] = True
        mgr._save_state(st)
    if m["id"] in mgr.problems:
        ctx.toast("“%s” is installed but couldn't start: %s" % (m["name"], mgr.problems[m["id"]]), 8000)
    elif not mgr.runs_here(m):
        ctx.toast("“%s” is installed. It's for MuZiqMD on Android: nothing changes here." % m["name"], 6000)
    else:
        ctx.toast("“%s” %s is %s and on" % (m["name"], m["version"], "updated" if old else "installed"))
    return m


def describe_uses(m):
    out = []
    for u in m["uses"]:
        out.append(USES.get(u, u))
    return out


def confirm_install(ctx, m, old=None, parent=None):
    d = QDialog(parent or ctx.win)
    d.setWindowTitle("Update a plugin" if old else "Add a plugin")
    outer = QVBoxLayout(d)
    outer.setContentsMargins(px(18), px(18), px(18), px(12))
    _, lay = dialog_scroll(outer)
    head = QHBoxLayout()
    ic = label("")
    ic.setPixmap(icons.pixmap("plugin", ctx.pal.accent_ink, 34))
    head.addWidget(ic, 0, Qt.AlignmentFlag.AlignTop)
    t = QVBoxLayout()
    t.addWidget(label(m["name"], "PageTitle"))
    ver = ("%s → %s" % (old["version"], m["version"])) if old else ("Version " + m["version"])
    if old and not newer(m["version"], old["version"]):
        ver += " (not newer than the one you have)"
    t.addWidget(label(" · ".join(x for x in (ver, m["author"] and "by " + m["author"], m["license"]) if x), muted=True,
                      wrap=True))
    head.addLayout(t, 1)
    lay.addLayout(head)
    if m["description"]:
        lay.addWidget(label(m["description"], wrap=True))
    where = []
    if m["desktop"] or m["themes"]:
        where.append("this computer")
    if m["android"] or m["themes"]:
        where.append("Android")
    lay.addWidget(label("Works on: " + " and ".join(where), faint=True))
    if m["homepage"]:
        from urllib.parse import urlsplit
        site = urlsplit(m["homepage"]).hostname or "its website"
        home = button("Website (%s)" % site, "link", None, ctx, lambda: QDesktopServices.openUrl(QUrl(m["homepage"])),
                      tip=m["homepage"])
        row = QHBoxLayout()
        row.addWidget(home)
        row.addStretch(1)
        lay.addLayout(row)
    uses = describe_uses(m)
    lay.addWidget(label("It says it:", "SubTitle"))
    if uses:
        for u in uses:
            lay.addWidget(label("•  " + u, wrap=True))
    else:
        lay.addWidget(label("•  doesn't say what it uses", faint=True))
    extra = []
    if m["themes"]:
        extra.append(plural(len(m["themes"]), "look") + " (Settings → Look)")
    if m["settings"]:
        extra.append(plural(len(m["settings"]), "setting"))
    if extra:
        lay.addWidget(label("Comes with " + " and ".join(extra) + ".", muted=True, wrap=True))
    warn = Card()
    warn.setObjectName("WarnCard")
    wl = QHBoxLayout()
    wi = label("")
    wi.setPixmap(icons.pixmap("warning", ctx.pal.danger, 22))
    wl.addWidget(wi, 0, Qt.AlignmentFlag.AlignTop)
    wl.addWidget(label(WARNING + " What it says above is the author's word: MuZiqMD can't check it.", wrap=True), 1)
    warn.lay.addLayout(wl)
    lay.addWidget(warn)
    lay.addStretch(1)
    bb = QDialogButtonBox()
    ok = bb.addButton("Update" if old else "Install", QDialogButtonBox.ButtonRole.AcceptRole)
    ok.setProperty("kind", "primary")
    bb.addButton("Cancel", QDialogButtonBox.ButtonRole.RejectRole)
    bb.accepted.connect(d.accept)
    bb.rejected.connect(d.reject)
    outer.addWidget(bb)
    fit_dialog(d, 520, 520)
    return d.exec() == QDialog.DialogCode.Accepted


# ---------------- a plugin's settings ----------------
def settings_dialog(ctx, mgr, m):
    d = QDialog(ctx.win)
    d.setWindowTitle("%s — settings" % m["name"])
    outer = QVBoxLayout(d)
    outer.setContentsMargins(px(18), px(18), px(18), px(12))
    _, lay = dialog_scroll(outer)
    getters = {}
    for s in m["settings"]:
        cur = mgr.setting(m["id"], s["key"])
        t = s["type"]
        if t == "toggle":
            from ..gui.widgets import wrap_check
            box = QCheckBox()
            box.setChecked(bool(cur))
            lay.addWidget(wrap_check(box, s["label"]))
            getters[s["key"]] = box.isChecked
        else:
            lay.addWidget(label(s["label"], "SubTitle", wrap=True))
            if t == "choice":
                w = QComboBox()
                for val, text in s.get("options") or []:
                    w.addItem(text, val)
                i = w.findData(str(cur))
                w.setCurrentIndex(max(0, i))
                getters[s["key"]] = w.currentData
            elif t == "number":
                w = QDoubleSpinBox()
                w.setRange(-1e9, 1e9)
                w.setDecimals(0 if float(cur or 0) == int(float(cur or 0)) and isinstance(s["default"], int) else 2)
                w.setValue(float(cur or 0))
                getters[s["key"]] = (lambda w=w, s=s: int(w.value()) if isinstance(s["default"], int) else w.value())
            else:
                w = QLineEdit(str(cur if cur is not None else ""))
                if t == "password":
                    w.setEchoMode(QLineEdit.EchoMode.Password)
                getters[s["key"]] = (lambda w=w: w.text())
            lay.addWidget(w)
        if s["help"]:
            lay.addWidget(label(s["help"], faint=True, wrap=True))
    lay.addStretch(1)
    bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
    bb.accepted.connect(d.accept)
    bb.rejected.connect(d.reject)
    outer.addWidget(bb)
    fit_dialog(d, 480, 420)
    if d.exec() == QDialog.DialogCode.Accepted:
        for k, get in getters.items():
            v = get()
            if v != mgr.setting(m["id"], k):
                mgr.set_setting(m["id"], k, v)
        ctx.toast("Saved")


def errors_dialog(ctx, mgr, pid):
    from PySide6.QtGui import QGuiApplication
    m = mgr.manifest(pid) or {}
    d = QDialog(ctx.win)
    d.setWindowTitle("%s — what went wrong" % (m.get("name") or pid))
    lay = QVBoxLayout(d)
    lay.setContentsMargins(px(16), px(16), px(16), px(12))
    import time as _t
    text = "\n\n".join("%s  %s\n%s" % (_t.strftime("%H:%M:%S", _t.localtime(e["at"])), e["msg"], e["trace"])
                       for e in reversed(mgr.errors.get(pid, [])))
    tb = QTextBrowser()
    tb.setPlainText(text or "Nothing went wrong since MuZiqMD started.")
    lay.addWidget(label("Send this to the plugin's author if it keeps happening.", muted=True, wrap=True))
    lay.addWidget(tb, 1)
    bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
    cp = bb.addButton("Copy", QDialogButtonBox.ButtonRole.ActionRole)
    cp.clicked.connect(lambda: QGuiApplication.clipboard().setText(text))
    bb.rejected.connect(d.reject)
    lay.addWidget(bb)
    fit_dialog(d, 720, 520)
    d.exec()


# ---------------- the catalogue ----------------
def browse_dialog(ctx):
    mgr = ctx.plugins
    d = QDialog(ctx.win)
    d.setWindowTitle("Browse plugins")
    outer = QVBoxLayout(d)
    outer.setContentsMargins(px(18), px(18), px(18), px(12))
    url = catalogue.address(ctx.settings)
    head = label("Plugins", "PageTitle")
    outer.addWidget(head)
    outer.addWidget(label(WARNING, muted=True, wrap=True))
    status = label("Looking at %s…" % url, faint=True, wrap=True)
    outer.addWidget(status)
    _, lay = dialog_scroll(outer)
    top_btns = QHBoxLayout()
    upd_all = button("Update all", "primary", "update", ctx)
    upd_all.hide()
    top_btns.addWidget(upd_all)
    top_btns.addStretch(1)
    outer.insertLayout(3, top_btns)
    bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
    bb.rejected.connect(d.reject)
    outer.addWidget(bb)
    fit_dialog(d, 640, 620)
    data = {"entries": []}

    def installed():
        return {m["id"]: m["version"] for m, _, _ in mgr.installed() if m}

    def get(entry, ask=True):
        def work():
            return catalogue.download(entry)

        def done(path):
            try:
                if install_file(ctx, path, entry, ask=ask):
                    show()
            finally:
                try:
                    os.remove(path)
                except OSError:
                    pass

        def error(e):
            QMessageBox.warning(d, "Browse plugins", "“%s” couldn't be installed: %s." % (entry.get("name"), e))
        ctx.run_bg(work, done, error)

    def show():
        while lay.count():
            it = lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        have = installed()
        here = [e for e in data["entries"] if "desktop" in e["platforms"]]
        for e in here:
            card = Card()
            row = QHBoxLayout()
            text = QVBoxLayout()
            text.setSpacing(px(2))
            text.addWidget(label("%s  %s" % (e.get("name") or e["id"], e.get("version") or ""), "SubTitle"))
            if e.get("author"):
                text.addWidget(label("by " + str(e["author"]), faint=True))
            if e.get("description"):
                text.addWidget(label(str(e["description"]), muted=True, wrap=True))
            if not e["fits"]:
                text.addWidget(label("Needs MuZiqMD %s or newer" % e.get("app"), error=True))
            row.addLayout(text, 1)
            if e["id"] in have and not newer(e.get("version"), have[e["id"]]):
                b = button("Installed", "ghost", None, ctx)
                b.setEnabled(False)
            elif e["id"] in have:
                b = button("Update", "primary", "update", ctx, lambda *_, e=e: get(e))
            else:
                b = button("Install", "primary", "plus", ctx, lambda *_, e=e: get(e))
            b.setEnabled(b.isEnabled() and e["fits"])
            row.addWidget(b, 0, Qt.AlignmentFlag.AlignTop)
            card.lay.addLayout(row)
            lay.addWidget(card)
        if not here:
            lay.addWidget(label("No plugins for the computer version in this catalogue yet.", faint=True, wrap=True))
        lay.addStretch(1)
        ups = catalogue.updates(here, have)
        upd_all.setVisible(bool(ups))
        upd_all.setText("Update all (%d)" % len(ups))
        try:
            upd_all.clicked.disconnect()
        except (RuntimeError, TypeError):
            pass
        upd_all.clicked.connect(lambda: [get(e, ask=False) for e in ups])
        status.setText("%s · %s" % (data.get("name") or "Plugins", plural(len(here), "plugin")))

    def loaded(res):
        data["entries"] = res["plugins"]
        data["name"] = res["name"]
        show()

    def failed(e):
        status.setText(str(e))
        lay.addWidget(label("Check the catalogue address in Settings → Plugins, or your connection.", faint=True,
                            wrap=True))
    ctx.run_bg(lambda: catalogue.fetch(url, mgr.version), loaded, failed)
    d.exec()


def check_plugin_updates(ctx, install=False):
    """At start: plugins installed from the catalogue that have a newer version. install=True (automatic
    updates are on): updated in the background, with a word when done. Otherwise, a word that there are."""
    mgr = getattr(ctx, "plugins", None)
    if mgr is None:
        return
    st = mgr.state()
    mine = {m["id"]: m["version"] for m, _, _ in mgr.installed() if m and st.get(m["id"], {}).get("catalogue")}
    if not mine:
        return
    url = catalogue.address(ctx.settings)

    def work():
        res = catalogue.fetch(url, mgr.version)
        ups = catalogue.updates([e for e in res["plugins"] if "desktop" in e["platforms"]], mine)
        if not install:
            return ups, []
        return ups, [(e, catalogue.download(e)) for e in ups]

    def done(r):
        ups, files = r
        if not ups:
            return
        if not install:
            ctx.toast("Newer versions of %s are in the catalogue" % plural(len(ups), "plugin"), 8000,
                      "Browse", lambda: browse_dialog(ctx))
            return
        names = []
        for e, path in files:
            try:
                mgr.install(path)
                names.append(e.get("name") or e["id"])
            except (PluginError, OSError) as ex:
                mgr.fail(e["id"], "updating", ex)
            finally:
                try:
                    os.remove(path)
                except OSError:
                    pass
        if names:
            ctx.toast("Updated " + ", ".join("“%s”" % n for n in names), 6000)
    ctx.run_bg(work, done, lambda e: None)
