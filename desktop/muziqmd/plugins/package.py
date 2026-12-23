"""A MuZiqMD plugin as a file: a .muzplugin is a zip with plugin.json at the top (or inside one folder).

    plugin.json        the manifest (below)
    desktop/…          the Linux / Windows part, in Python (entry: "desktop", e.g. desktop/main.py)
    android/…          the Android part, in JavaScript (entry: "android", e.g. android/main.js)
    anything else      icons, fonts, style sheets, sounds… (the plugin finds them in its folder)

The manifest:
    id          unique, lower case: letters, digits and . _ - (say "com.you.lastfm")
    name        what you see
    version     1.0, 1.2.3…
    api         the plugin API it was written for (this MuZiqMD runs 1)
    app         oldest MuZiqMD it works with (optional, e.g. "3.0")
    description, author, license, homepage     (optional)
    desktop     the Python entry file (optional)
    android     the JavaScript entry module (optional)
    tui         true: also load it in the terminal player (its desktop part; no windows there)
    uses        what it says it uses: network, files, microphone, playback, library, interface,
                notifications (shown before it's installed; plugins can do anything, so this is
                the author's word)
    themes      looks it adds (no code needed): [{id, label, light, colors{bg, bg2, surface, surface2,
                line, text, muted, faint}, accent, font{family, file}, qss, css}]
    settings    its settings, drawn by MuZiqMD on both platforms: [{key, type (text, password, toggle,
                number, choice), label, help, default, options [[value, label], …]}]

Nothing here needs Qt: the terminal player, the tests and the tools use it too."""
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import zipfile

API_VERSION = 1
EXT = ".muzplugin"
MAX_ZIP = 64 << 20          # a plugin file at most this big
MAX_UNPACKED = 256 << 20    # and this big unpacked
MAX_FILES = 4000
ID_RE = re.compile(r"^[a-z0-9](?:[a-z0-9._-]{0,62}[a-z0-9])?$")
VER_RE = re.compile(r"^\d+(?:\.\d+){0,3}(?:[-+][0-9A-Za-z.-]+)?$")
COLOR_RE = re.compile(r"^(#[0-9a-fA-F]{6}|rgba?\([0-9.,\s%]+\))$")
USES = {
    "network": "Goes on the internet",
    "files": "Reads or writes files on this device",
    "microphone": "Listens through the microphone",
    "playback": "Controls what plays",
    "library": "Reads or changes your library, likes, ratings and playlists",
    "interface": "Changes how MuZiqMD looks or adds to its screens",
    "notifications": "Shows notifications",
}
SETTING_TYPES = {"text", "password", "toggle", "number", "choice"}
THEME_COLORS = ("bg", "bg2", "surface", "surface2", "line", "text", "muted", "faint")


class PluginError(Exception):
    """Something wrong with a plugin file, in words for the person installing it."""


def version_tuple(v):
    """'1.2.3-beta' -> (1, 2, 3): suffixes don't count."""
    out = []
    for part in re.split(r"[.]", re.split(r"[-+]", str(v or "0"))[0]):
        try:
            out.append(int(part))
        except ValueError:
            out.append(0)
    while len(out) < 3:
        out.append(0)
    return tuple(out)


def newer(a, b):
    """Is version a newer than version b?"""
    return version_tuple(a) > version_tuple(b)


def _text(m, key, limit, required=False):
    v = m.get(key)
    if v is None or v == "":
        if required:
            raise PluginError("plugin.json has no “%s”" % key)
        return ""
    if not isinstance(v, str):
        raise PluginError("“%s” in plugin.json must be text" % key)
    return v.strip()[:limit]


def _rel(m, key, files, exts):
    """A path inside the plugin (checked: inside it, the right kind of file, really there)."""
    v = m.get(key)
    if not v:
        return ""
    if not isinstance(v, str) or not _safe_rel(v):
        raise PluginError("“%s” in plugin.json isn't a path inside the plugin" % key)
    if exts and not v.lower().endswith(exts):
        raise PluginError("“%s” in plugin.json should be a %s file" % (key, " or ".join(exts)))
    if files is not None and v not in files:
        raise PluginError("the plugin has no %s (its “%s”)" % (v, key))
    return v


def _safe_rel(p):
    if not p or p.startswith(("/", "\\")) or "\\" in p or re.match(r"^[A-Za-z]:", p):
        return False
    parts = p.split("/")
    return all(x not in ("", ".", "..") for x in parts)


def check_manifest(m, files=None, app_version=None):
    """plugin.json, checked and tidied. files: the plugin's files (relative paths) to check entries
    against. app_version: this MuZiqMD, for the plugin's oldest-version line."""
    if not isinstance(m, dict):
        raise PluginError("plugin.json isn't a JSON object")
    out = {}
    pid = _text(m, "id", 64, True).lower()
    if not ID_RE.match(pid):
        raise PluginError("“%s” can't be a plugin id: lower-case letters, digits and . _ - only" % pid)
    out["id"] = pid
    out["name"] = _text(m, "name", 60, True)
    ver = _text(m, "version", 32, True)
    if not VER_RE.match(ver):
        raise PluginError("“%s” isn't a version number (like 1.0 or 1.2.3)" % ver)
    out["version"] = ver
    api = m.get("api", 1)
    if not isinstance(api, int) or api < 1:
        raise PluginError("“api” in plugin.json must be a whole number (1)")
    out["api"] = api
    if api > API_VERSION:
        raise PluginError("it needs a newer MuZiqMD (plugin API %d; this MuZiqMD has %d)" % (api, API_VERSION))
    out["app"] = _text(m, "app", 32)
    if out["app"] and app_version and version_tuple(out["app"].lstrip(">=v ")) > version_tuple(app_version):
        raise PluginError("it needs MuZiqMD %s or newer (this is %s)" % (out["app"].lstrip(">=v "), app_version))
    for k, n in (("description", 600), ("author", 80), ("license", 60), ("homepage", 300)):
        out[k] = _text(m, k, n)
    if out["homepage"] and not out["homepage"].startswith(("https://", "http://")):
        out["homepage"] = ""
    out["desktop"] = _rel(m, "desktop", files, (".py",))
    out["android"] = _rel(m, "android", files, (".js", ".mjs"))
    out["icon"] = _rel(m, "icon", files, (".svg", ".png"))
    out["tui"] = bool(m.get("tui"))
    uses = m.get("uses") or []
    if not isinstance(uses, list):
        raise PluginError("“uses” in plugin.json must be a list")
    out["uses"] = [str(u)[:40] for u in uses][:20]
    out["themes"] = [_check_theme(t, i, files) for i, t in enumerate(_list(m, "themes"))]
    out["settings"] = [_check_setting(s) for s in _list(m, "settings")]
    if not (out["desktop"] or out["android"] or out["themes"]):
        raise PluginError("the plugin has nothing in it: no “desktop”, “android” or “themes”")
    return out


def _list(m, key):
    v = m.get(key) or []
    if not isinstance(v, list):
        raise PluginError("“%s” in plugin.json must be a list" % key)
    return v[:40]


def _check_theme(t, i, files):
    if not isinstance(t, dict):
        raise PluginError("theme %d in plugin.json isn't an object" % (i + 1))
    out = {"id": str(t.get("id") or "theme%d" % (i + 1))[:40], "label": str(t.get("label") or "Theme %d" % (i + 1))[:40],
           "light": bool(t.get("light")), "colors": {}}
    if not re.match(r"^[A-Za-z0-9_-]+$", out["id"]):
        raise PluginError("theme id “%s” may only have letters, digits, _ and -" % out["id"])
    cols = t.get("colors") or {}
    if not isinstance(cols, dict):
        raise PluginError("the colours of theme “%s” must be an object" % out["label"])
    for k, v in cols.items():
        if k in THEME_COLORS + ("scrim",) and isinstance(v, str) and COLOR_RE.match(v.strip()):
            out["colors"][k] = v.strip().lower()
    acc = t.get("accent")
    out["accent"] = acc.lower() if isinstance(acc, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", acc) else ""
    font = t.get("font") or {}
    out["font"] = {}
    if isinstance(font, dict) and font.get("family"):
        out["font"]["family"] = str(font["family"])[:60]
        if font.get("file"):
            out["font"]["file"] = _rel({"f": font["file"]}, "f", files, (".ttf", ".otf", ".woff", ".woff2"))
    out["qss"] = _rel(t, "qss", files, (".qss", ".css")) if t.get("qss") else ""
    out["css"] = _rel(t, "css", files, (".css",)) if t.get("css") else ""
    return out


def _check_setting(s):
    if not isinstance(s, dict) or not s.get("key"):
        raise PluginError("each of the plugin's settings needs a “key”")
    t = s.get("type") or "text"
    if t not in SETTING_TYPES:
        raise PluginError("setting “%s” has a type MuZiqMD doesn't know: %s" % (s.get("key"), t))
    out = {"key": str(s["key"])[:40], "type": t, "label": str(s.get("label") or s["key"])[:120],
           "help": str(s.get("help") or "")[:300], "default": s.get("default")}
    if t == "choice":
        opts = s.get("options") or []
        out["options"] = [[str(o[0]), str(o[1])] if isinstance(o, (list, tuple)) and len(o) == 2 else [str(o), str(o)]
                          for o in opts][:50]
    if out["default"] is None:
        out["default"] = {"toggle": False, "number": 0, "choice": (out.get("options") or [["", ""]])[0][0]}.get(t, "")
    return out


# ---------------- the file ----------------
def open_zip(path):
    """The plugin file opened and checked: (manifest dict as written, prefix inside the zip, ZipFile).
    Raises PluginError with what's wrong."""
    try:
        if os.path.getsize(path) > MAX_ZIP:
            raise PluginError("the file is too big for a plugin (over %d MB)" % (MAX_ZIP >> 20))
        z = zipfile.ZipFile(path)
    except PluginError:
        raise
    except (OSError, zipfile.BadZipFile) as e:
        raise PluginError("it isn't a MuZiqMD plugin (not a .muzplugin file): %s" % e) from e
    names = [i for i in z.infolist() if not i.is_dir()]
    if len(names) > MAX_FILES:
        raise PluginError("the plugin has too many files")
    if sum(i.file_size for i in names) > MAX_UNPACKED:
        raise PluginError("the plugin is too big unpacked")
    for i in names:
        if not _safe_rel(i.filename):
            raise PluginError("the plugin has a file outside itself: %s" % i.filename)
        if stat.S_ISLNK(i.external_attr >> 16):
            raise PluginError("the plugin has a link in it (%s): not allowed" % i.filename)
    prefix = ""
    if not any(i.filename == "plugin.json" for i in names):
        tops = {i.filename.split("/")[0] for i in names}
        if len(tops) == 1 and any(i.filename == next(iter(tops)) + "/plugin.json" for i in names):
            prefix = next(iter(tops)) + "/"
        else:
            raise PluginError("it isn't a MuZiqMD plugin: no plugin.json in it")
    try:
        manifest = json.loads(z.read(prefix + "plugin.json").decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError) as e:
        raise PluginError("plugin.json can't be read: %s" % e) from e
    return manifest, prefix, z


def read_file(path, app_version=None):
    """Check a plugin file without installing it: its manifest (tidied), or PluginError."""
    raw, prefix, z = open_zip(path)
    with z:
        files = {i.filename[len(prefix):] for i in z.infolist() if not i.is_dir()}
        return check_manifest(raw, files, app_version)


def install(path, plugins_dir, app_version=None):
    """Unpack a plugin file into plugins_dir/<id> (replacing the copy there, all at once). Its manifest."""
    raw, prefix, z = open_zip(path)
    with z:
        files = {i.filename[len(prefix):] for i in z.infolist() if not i.is_dir()}
        m = check_manifest(raw, files, app_version)
        os.makedirs(plugins_dir, exist_ok=True)
        tmp = tempfile.mkdtemp(prefix=".new-" + m["id"] + "-", dir=plugins_dir)
        try:
            for i in z.infolist():
                if i.is_dir() or not i.filename.startswith(prefix):
                    continue
                rel = i.filename[len(prefix):]
                dest = os.path.join(tmp, *rel.split("/"))
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with z.open(i) as src, open(dest, "wb") as out:
                    shutil.copyfileobj(src, out, 1 << 20)
            with open(os.path.join(tmp, ".installed.json"), "w", encoding="utf-8") as fh:
                json.dump({"from": os.path.basename(path), "sha256": sha256_file(path)}, fh)
            final = os.path.join(plugins_dir, m["id"])
            old = None
            if os.path.exists(final):
                old = final + ".old"
                shutil.rmtree(old, ignore_errors=True)
                os.replace(final, old)
            os.replace(tmp, final)
            if old:
                shutil.rmtree(old, ignore_errors=True)
        except BaseException:
            shutil.rmtree(tmp, ignore_errors=True)
            raise
    return m


def read_installed(folder, app_version=None):
    """The manifest of an installed plugin (its folder), checked; PluginError if it's broken."""
    try:
        with open(os.path.join(folder, "plugin.json"), encoding="utf-8-sig") as fh:
            raw = json.load(fh)
    except (OSError, ValueError) as e:
        raise PluginError("its plugin.json can't be read: %s" % e) from e
    files = set()
    for root, _, names in os.walk(folder):
        for n in names:
            files.add(os.path.relpath(os.path.join(root, n), folder).replace(os.sep, "/"))
    return check_manifest(raw, files, app_version)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def pack(folder, out_path):
    """Make a .muzplugin from a plugin's folder (checked first). Same files, same order, same times:
    the same folder always gives the same file."""
    m = read_installed(folder)
    names = []
    for root, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d != "__pycache__")
        for n in sorted(files):
            if n.startswith(".") or n.endswith((".pyc", ".pyo")):
                continue
            names.append(os.path.relpath(os.path.join(root, n), folder).replace(os.sep, "/"))
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as z:
        for n in sorted(names):
            zi = zipfile.ZipInfo(n, date_time=(2020, 1, 1, 0, 0, 0))
            zi.external_attr = 0o644 << 16
            zi.compress_type = zipfile.ZIP_DEFLATED
            with open(os.path.join(folder, *n.split("/")), "rb") as fh:
                z.writestr(zi, fh.read())
    return m
