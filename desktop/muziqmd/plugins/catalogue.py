"""The plugin catalogue: a list of plugins kept in a GitHub repository (index.json), to browse and
install from Settings → Plugins → Browse plugins, and to keep them up to date.

index.json:
    {"catalogue": 1, "name": "MuZiqMD plugins",
     "plugins": [{"id", "name", "version", "description", "author", "app" (oldest MuZiqMD),
                  "platforms": ["desktop", "android"], "url" (the .muzplugin, absolute or next to
                  index.json), "sha256", "size", "homepage", "icon"}]}

A plugin from the catalogue is only installed if the file's SHA-256 matches the one listed.
tools/plugins/make_index.py writes index.json from a folder of .muzplugin files."""
import hashlib
import json
import os
import tempfile
import urllib.parse

from .package import ID_RE, PluginError, newer, version_tuple

DEFAULT = "https://raw.githubusercontent.com/cod-ME/MuZiqMD-plugins/main/index.json"


def address(settings):
    return (settings.get("pluginCatalogue") or "").strip() or DEFAULT


def fetch(url, app_version=None):
    """The catalogue's plugins: [entry], each with "fits" (works with this MuZiqMD) and an absolute url."""
    from ..core import online
    try:
        if url.startswith("file://") or os.path.isabs(url):
            path = urllib.parse.unquote(urllib.parse.urlsplit(url).path) if url.startswith("file://") else url
            with open(path, "rb") as fh:
                body = fh.read().decode("utf-8-sig")
            status = 200
        else:
            status, body = online.request(url, headers={"Accept": "application/json"}, timeout=20)
    except (OSError, online.NetError) as e:
        raise PluginError("couldn't reach the plugin catalogue: %s" % e) from e
    if status != 200:
        raise PluginError("the plugin catalogue answered %s" % status)
    try:
        data = json.loads(body)
    except ValueError as e:
        raise PluginError("the plugin catalogue isn't readable: %s" % e) from e
    if not isinstance(data, dict) or not isinstance(data.get("plugins"), list):
        raise PluginError("that address isn't a MuZiqMD plugin catalogue")
    out = []
    for e in data["plugins"]:
        if not isinstance(e, dict) or not ID_RE.match(str(e.get("id") or "")) or not e.get("url"):
            continue
        e = dict(e)
        e["url"] = urllib.parse.urljoin(url, e["url"])
        if e.get("icon"):
            e["icon"] = urllib.parse.urljoin(url, e["icon"])
        need = str(e.get("app") or "").lstrip(">=v ")
        e["fits"] = not (need and app_version and version_tuple(need) > version_tuple(app_version))
        e["platforms"] = [str(p) for p in e.get("platforms") or ["desktop", "android"]]
        out.append(e)
    out.sort(key=lambda e: str(e.get("name") or e["id"]).lower())
    return {"name": str(data.get("name") or "Plugins"), "plugins": out}


def download(entry, progress=None):
    """Download a catalogue entry's file (checked against its sha256): the path of a temporary file."""
    from ..core import online
    url = entry["url"]
    want = str(entry.get("sha256") or "").lower()
    if not want:
        raise PluginError("the catalogue doesn't list a checksum for this plugin, so it won't be installed")
    if url.startswith("file://"):
        with open(urllib.parse.unquote(urllib.parse.urlsplit(url).path), "rb") as fh:
            data = fh.read()
    else:
        try:
            status, data = online.request(url, timeout=60, raw=True, limit=64 << 20)
        except online.NetError as e:
            raise PluginError("couldn't download the plugin: %s" % e) from e
        if status != 200:
            raise PluginError("downloading the plugin failed (%s)" % status)
    got = hashlib.sha256(data).hexdigest()
    if got != want:
        raise PluginError("the downloaded plugin doesn't match the catalogue (its checksum is different), so "
                          "it wasn't installed")
    fd, path = tempfile.mkstemp(prefix="muziqmd-plugin-", suffix=".muzplugin")
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    return path


def updates(entries, installed):
    """Catalogue entries newer than what's installed: installed = {id: version}."""
    return [e for e in entries if e["id"] in installed and e.get("fits") and newer(e.get("version"), installed[e["id"]])]
