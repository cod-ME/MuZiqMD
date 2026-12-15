"""Write a minimal resources.arsc holding file-based resources only
(PNG drawables and an adaptive-icon XML), enough for a launcher icon."""
import struct
from .axml import string_pool

DENSITY = {"mdpi": 160, "hdpi": 240, "xhdpi": 320, "xxhdpi": 480, "xxxhdpi": 640, "anydpi": 0xFFFE, "": 0}


def _config(density=0, sdk=0):
    cfg = bytearray(64)
    struct.pack_into("<I", cfg, 0, 64)
    struct.pack_into("<H", cfg, 14, density)
    struct.pack_into("<H", cfg, 24, sdk)
    return bytes(cfg)


class ResTable:
    """resources: list of (type, name, density, sdk, path_in_apk)."""

    def __init__(self, package, pkg_id=0x7F):
        self.package, self.pkg_id = package, pkg_id
        self.entries = []

    def add(self, rtype, name, path, density="", sdk=0):
        self.entries.append((rtype, name, DENSITY[density], sdk, path))

    def add_id(self, name):
        """A view id (@+id/name): a value entry, no file."""
        if not any(e[0] == "id" and e[1] == name for e in self.entries):
            self.entries.append(("id", name, 0, 0, None))

    def _types(self):
        types = []
        for t, *_ in self.entries:
            if t not in types:
                types.append(t)
        return types

    def _names(self, t):
        names = []
        for tt, n, *_ in self.entries:
            if tt == t and n not in names:
                names.append(n)
        return names

    def res_id(self, ref):
        """'@drawable/ic' -> 0x7fTTEEEE"""
        t, n = ref[1:].split("/")
        types = self._types()
        return (self.pkg_id << 24) | ((types.index(t) + 1) << 16) | self._names(t).index(n)

    def build(self):
        types = self._types()
        values = [e[4] for e in self.entries if e[4] is not None]
        global_pool = string_pool(values)
        keys = []
        for t in types:
            for n in self._names(t):
                if n not in keys:
                    keys.append(n)
        type_pool = string_pool(types)
        key_pool = string_pool(keys)

        chunks = bytearray()
        for ti, t in enumerate(types, start=1):
            names = self._names(t)
            configs = []
            for tt, n, d, s, p in self.entries:
                if tt == t and (d, s) not in configs:
                    configs.append((d, s))
            # typeSpec: flag entries that vary by density / version
            flags = []
            for n in names:
                f = 0
                cs = [(d, s) for tt, nn, d, s, p in self.entries if tt == t and nn == n]
                if len({d for d, s in cs}) > 1:
                    f |= 0x0100
                if len({s for d, s in cs}) > 1:
                    f |= 0x0400
                flags.append(f)
            spec = struct.pack("<HHIBBHI", 0x0202, 16, 16 + 4 * len(names), ti, 0, 0, len(names))
            spec += b"".join(struct.pack("<I", f) for f in flags)
            chunks += spec
            for d, s in configs:
                offsets, data = [], bytearray()
                for n in names:
                    match = [e for e in self.entries if e[0] == t and e[1] == n and e[2] == d and e[3] == s]
                    if not match:
                        offsets.append(0xFFFFFFFF)
                        continue
                    offsets.append(len(data))
                    data += struct.pack("<HHI", 8, 0, keys.index(n))
                    if match[0][4] is None:  # id: boolean false, like aapt2
                        data += struct.pack("<HBBI", 8, 0, 0x12, 0)
                    else:
                        data += struct.pack("<HBBI", 8, 0, 0x03, values.index(match[0][4]))
                header_size = 20 + 64
                entries_start = header_size + 4 * len(names)
                size = entries_start + len(data)
                chunk = struct.pack("<HHIBBHII", 0x0201, header_size, size, ti, 0, 0, len(names), entries_start)
                chunk += _config(d, s)
                chunk += b"".join(struct.pack("<I", o) for o in offsets) + bytes(data)
                chunks += chunk

        name16 = self.package.encode("utf-16-le")[:254].ljust(256, b"\x00")
        pkg_header = 288
        type_off = pkg_header
        key_off = type_off + len(type_pool)
        pkg_size = pkg_header + len(type_pool) + len(key_pool) + len(chunks)
        pkg = struct.pack("<HHII", 0x0200, pkg_header, pkg_size, self.pkg_id) + name16
        pkg += struct.pack("<IIIII", type_off, len(types), key_off, len(keys), 0)
        pkg += type_pool + key_pool + bytes(chunks)
        total = 12 + len(global_pool) + len(pkg)
        return struct.pack("<HHII", 0x0002, 12, total, 1) + global_pool + pkg
