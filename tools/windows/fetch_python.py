"""Fetch a portable CPython for Windows (x64) from conda-forge and lay it out
as a self-contained folder: python.exe, pythonw.exe, DLLs next to them, Lib/.
usage: fetch_python.py OUT_DIR [VERSION_PREFIX]"""
import io
import json
import os
import shutil
import sys
import tarfile
import urllib.request
import zipfile

import zstandard

BASE = "https://conda.anaconda.org/conda-forge/win-64/"
SKIP = {"tk", "tzdata", "ucrt", "vc", "vs2015_runtime", "python_abi", "pip", "setuptools", "wheel"}


def fetch(url, cache):
    os.makedirs(cache, exist_ok=True)
    path = os.path.join(cache, url.rsplit("/", 1)[1])
    if not os.path.exists(path):
        with urllib.request.urlopen(url, timeout=300) as r, open(path + ".part", "wb") as f:
            shutil.copyfileobj(r, f)
        os.replace(path + ".part", path)
    return path


def extract_conda(path, dest):
    with zipfile.ZipFile(path) as z:
        for n in z.namelist():
            if n.startswith("pkg-") and n.endswith(".tar.zst"):
                data = zstandard.ZstdDecompressor().stream_reader(io.BytesIO(z.read(n)))
                with tarfile.open(fileobj=data, mode="r|") as t:
                    t.extractall(dest, filter="data")


def main(out, prefix="3.12.", cache=None):
    # the downloads are kept beside OUT_DIR, never inside it (it's what gets zipped)
    cache = cache or os.path.join(os.path.dirname(os.path.abspath(out)), ".conda-cache")
    raw = open(fetch(BASE + "repodata.json.zst", cache), "rb").read()
    rd = json.loads(zstandard.ZstdDecompressor().stream_reader(io.BytesIO(raw)).read())
    pk = {**rd.get("packages", {}), **rd.get("packages.conda", {})}

    def best(name, version=None, build=None):
        c = [(k, v) for k, v in pk.items() if v["name"] == name and (version is None or v["version"] == version)
             and (build is None or v["build"] == build)]
        if name == "python":
            c = [x for x in c if x[1]["version"].startswith(prefix) and "cpython" in x[1]["build"]]
        c.sort(key=lambda x: (x[1].get("timestamp", 0)))
        if not c:
            raise SystemExit("not found on conda-forge: %s %s" % (name, version or ""))
        return c[-1]
    todo, done = [best("python")], {}
    while todo:
        k, v = todo.pop()
        if v["name"] in done:
            continue
        done[v["name"]] = k
        for dep in v.get("depends", []):
            parts = dep.split()
            name = parts[0]
            if name in SKIP or name in done:
                continue
            ver = parts[1] if len(parts) > 1 and all(ch not in parts[1] for ch in "<>=*,|") else None
            todo.append(best(name, ver, parts[2] if len(parts) > 2 and ver else None))
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    stage = out + ".stage"
    shutil.rmtree(stage, ignore_errors=True)
    for name, k in sorted(done.items()):
        print("  conda-forge:", k)
        extract_conda(fetch(BASE + k, cache), stage)
    # python.exe, pythonw.exe, python3*.dll, Lib, DLLs + every DLL from Library/bin next to the exe
    for n in os.listdir(stage):
        src = os.path.join(stage, n)
        if n in ("Lib", "DLLs"):
            shutil.copytree(src, os.path.join(out, n))
        elif n.lower().endswith((".exe", ".dll")):
            shutil.copy2(src, out)
    lib_bin = os.path.join(stage, "Library", "bin")
    for n in os.listdir(lib_bin) if os.path.isdir(lib_bin) else []:
        if n.lower().endswith(".dll"):
            shutil.copy2(os.path.join(lib_bin, n), out)
    # trim: tests, idle, tkinter, ensurepip, docs
    for junk in ("Lib/test", "Lib/idlelib", "Lib/tkinter", "Lib/turtledemo", "Lib/ensurepip", "Lib/lib2to3",
                 "Lib/site-packages"):
        shutil.rmtree(os.path.join(out, junk), ignore_errors=True)
    os.makedirs(os.path.join(out, "Lib", "site-packages"))
    for n in os.listdir(os.path.join(out, "DLLs")):
        if n.startswith(("_test", "_ctypes_test", "xxlimited", "_tkinter", "_msi")):
            os.remove(os.path.join(out, "DLLs", n))
    shutil.rmtree(stage)
    print("  python ready in", out)


if __name__ == "__main__":
    main(sys.argv[1], *(sys.argv[2:3] or []))
