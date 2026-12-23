#!/usr/bin/env python3
"""Make a .muzplugin from a plugin's folder (checked first).

    python3 tools/plugins/pack.py examples/plugins/hello            -> hello-1.0.0.muzplugin here
    python3 tools/plugins/pack.py my-plugin -o dist/

The same folder always gives the same file (same order, same dates), so its SHA-256 only changes
when the plugin does."""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "desktop"))

from muziqmd.plugins.package import EXT, PluginError, pack, read_installed, sha256_file  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description="Pack a MuZiqMD plugin folder into a %s file" % EXT)
    ap.add_argument("folder")
    ap.add_argument("-o", "--out", default=".", help="a folder, or the file to write")
    a = ap.parse_args()
    try:
        m = read_installed(a.folder)
    except PluginError as e:
        sys.exit("Not a plugin: %s" % e)
    name = "%s-%s%s" % (m["id"].split(".")[-1], m["version"], EXT)
    out = os.path.join(a.out, name) if os.path.isdir(a.out) or a.out.endswith(os.sep) else a.out
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    pack(a.folder, out)
    print("%s  %s  (%d bytes)" % (out, sha256_file(out), os.path.getsize(out)))


if __name__ == "__main__":
    main()
