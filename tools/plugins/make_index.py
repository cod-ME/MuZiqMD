#!/usr/bin/env python3
"""Write a plugin catalogue's index.json from the .muzplugin files in a folder.

    python3 tools/plugins/make_index.py path/to/MuZiqMD-plugins/plugins --name "MuZiqMD plugins"

Each file's entry: its plugin.json (id, name, version, description, author, app, homepage), which
platforms it has a part for, its address (next to index.json: plugins/<file>), size and SHA-256.
MuZiqMD installs a plugin from the catalogue only if the file it downloads has that SHA-256."""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "desktop"))

from muziqmd.plugins.package import EXT, PluginError, newer, read_file, sha256_file  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description="Write index.json for a folder of MuZiqMD plugins")
    ap.add_argument("folder", help="the folder with the .muzplugin files")
    ap.add_argument("--index", help="where to write index.json (default: the folder above it)")
    ap.add_argument("--name", default="MuZiqMD plugins")
    a = ap.parse_args()
    folder = os.path.abspath(a.folder)
    index = os.path.abspath(a.index or os.path.join(folder, "..", "index.json"))
    best = {}
    for f in sorted(os.listdir(folder)):
        if not f.endswith(EXT):
            continue
        path = os.path.join(folder, f)
        try:
            m = read_file(path)
        except PluginError as e:
            print("skipped %s: %s" % (f, e), file=sys.stderr)
            continue
        plats = []
        if m["desktop"] or m["themes"]:
            plats.append("desktop")
        if m["android"] or m["themes"]:
            plats.append("android")
        e = {"id": m["id"], "name": m["name"], "version": m["version"], "description": m["description"],
             "author": m["author"], "app": m["app"], "platforms": plats,
             "url": os.path.relpath(path, os.path.dirname(index)).replace(os.sep, "/"),
             "sha256": sha256_file(path), "size": os.path.getsize(path), "homepage": m["homepage"]}
        if m["id"] not in best or newer(m["version"], best[m["id"]]["version"]):
            best[m["id"]] = e      # the newest version of each plugin
    data = {"catalogue": 1, "name": a.name, "plugins": sorted(best.values(), key=lambda e: e["name"].lower())}
    with open(index, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    print("%s: %d plugin(s)" % (index, len(data["plugins"])))


if __name__ == "__main__":
    main()
