"""Encode a plain-text Android XML file (manifest, adaptive icon...) into the
binary AXML format that Android reads from an APK.

Only what MuZiqMD needs is supported: the android namespace, string / boolean /
integer / flag attributes, and @android:... / @type/name references.
"""
import struct
import xml.etree.ElementTree as ET

ANDROID_NS = "http://schemas.android.com/apk/res/android"

# Framework attribute resource IDs (stable since they were introduced).
ATTR_IDS = {
    "theme": 0x01010000, "label": 0x01010001, "icon": 0x01010002, "name": 0x01010003,
    "exported": 0x01010010, "launchMode": 0x0101001D, "screenOrientation": 0x0101001E,
    "configChanges": 0x0101001F, "drawable": 0x01010199, "minSdkVersion": 0x0101020C,
    "versionCode": 0x0101021B, "versionName": 0x0101021C, "windowSoftInputMode": 0x0101022B,
    "targetSdkVersion": 0x01010270, "maxSdkVersion": 0x01010271, "allowBackup": 0x01010280,
    "hardwareAccelerated": 0x010102D3, "largeHeap": 0x0101035A, "stopWithTask": 0x0101036A,
    "supportsRtl": 0x010103AF, "usesCleartextTraffic": 0x010104EC, "resizeableActivity": 0x010104F6,
    "roundIcon": 0x0101052C, "foregroundServiceType": 0x01010599,
    "requestLegacyExternalStorage": 0x01010603, "enableOnBackInvokedCallback": 0x0101066C,
    # layouts, widgets, drawables
    "id": 0x010100D0, "layout_width": 0x010100F4, "layout_height": 0x010100F5, "orientation": 0x010100C4,
    "gravity": 0x010100AF, "layout_gravity": 0x010100B3, "layout_weight": 0x01010181, "padding": 0x010100D5,
    "paddingStart": 0x010103B3, "paddingEnd": 0x010103B4, "paddingTop": 0x010100D7, "paddingBottom": 0x010100D9,
    "layout_marginStart": 0x010103B5, "layout_marginEnd": 0x010103B6, "layout_margin": 0x010100F6,
    "background": 0x010100D4, "src": 0x01010119, "scaleType": 0x0101011D, "textColor": 0x01010098,
    "textSize": 0x01010095, "textStyle": 0x01010097, "maxLines": 0x01010153, "ellipsize": 0x010100AB,
    "contentDescription": 0x01010273, "minWidth": 0x0101013F, "minHeight": 0x01010140,
    "minResizeWidth": 0x01010395, "minResizeHeight": 0x01010396, "targetCellWidth": 0x01010634,
    "targetCellHeight": 0x01010635, "resizeMode": 0x01010363, "widgetCategory": 0x010103C4,
    "initialLayout": 0x01010251, "previewImage": 0x010102DA, "updatePeriodMillis": 0x01010250,
    "shape": 0x0101019A, "color": 0x010101A5, "radius": 0x010101A8, "width": 0x01010159, "height": 0x01010155,
    "viewportWidth": 0x01010402, "viewportHeight": 0x01010403, "fillColor": 0x01010404, "pathData": 0x01010405,
    "resource": 0x01010025, "tint": 0x01010121, "visibility": 0x010100DC, "description": 0x01010020,
    "includeFontPadding": 0x0101015F, "widgetFeatures": 0x01010579,
}

FRAMEWORK_REFS = {
    "@android:color/transparent": 0x0106000D,
    "@android:style/Theme.Material.NoActionBar": 0x0103022E,
    "@android:style/Theme.DeviceDefault.NoActionBar": 0x01030129,
}

BOOL_ATTRS = {"includeFontPadding", "exported", "usesCleartextTraffic", "requestLegacyExternalStorage",
              "hardwareAccelerated", "allowBackup", "supportsRtl", "largeHeap",
              "resizeableActivity", "stopWithTask", "enableOnBackInvokedCallback"}
INT_ATTRS = {"versionCode", "minSdkVersion", "targetSdkVersion", "maxSdkVersion", "maxLines", "updatePeriodMillis",
             "targetCellWidth", "targetCellHeight"}
FLOAT_ATTRS = {"viewportWidth", "viewportHeight", "layout_weight"}
GRAVITY = {"top": 0x30, "bottom": 0x50, "left": 0x03, "right": 0x05, "center_vertical": 0x10, "center_horizontal": 0x01,
           "center": 0x11, "start": 0x00800003, "end": 0x00800005, "fill": 0x77, "fill_vertical": 0x70, "fill_horizontal": 0x07}
FLAG_ATTRS = {
    "configChanges": {"mcc": 0x1, "mnc": 0x2, "locale": 0x4, "touchscreen": 0x8, "keyboard": 0x10,
                      "keyboardHidden": 0x20, "navigation": 0x40, "orientation": 0x80,
                      "screenLayout": 0x100, "uiMode": 0x200, "screenSize": 0x400,
                      "smallestScreenSize": 0x800, "density": 0x1000, "layoutDirection": 0x2000,
                      "colorMode": 0x4000, "fontScale": 0x40000000},
    "windowSoftInputMode": {"stateUnspecified": 0, "adjustResize": 0x10, "adjustPan": 0x20,
                            "adjustNothing": 0x30, "stateHidden": 0x2},
    "launchMode": {"standard": 0, "singleTop": 1, "singleTask": 2, "singleInstance": 3},
    "foregroundServiceType": {"dataSync": 0x1, "mediaPlayback": 0x2, "phoneCall": 0x4, "location": 0x8,
                              "connectedDevice": 0x10, "mediaProjection": 0x20, "camera": 0x40, "microphone": 0x80},
    "screenOrientation": {"unspecified": -1, "portrait": 1, "landscape": 0, "fullUser": 13},
    "gravity": GRAVITY, "layout_gravity": GRAVITY,
    "orientation": {"horizontal": 0, "vertical": 1},
    "scaleType": {"matrix": 0, "fitXY": 1, "fitStart": 2, "fitCenter": 3, "fitEnd": 4, "center": 5, "centerCrop": 6, "centerInside": 7},
    "ellipsize": {"none": 0, "start": 1, "middle": 2, "end": 3, "marquee": 4},
    "textStyle": {"normal": 0, "bold": 1, "italic": 2},
    "resizeMode": {"none": 0, "horizontal": 1, "vertical": 2},
    "widgetCategory": {"home_screen": 1, "keyguard": 2, "searchbox": 4},
    "widgetFeatures": {"reconfigurable": 1, "hide_from_picker": 2, "configuration_optional": 4},
    "shape": {"rectangle": 0, "oval": 1, "line": 2, "ring": 3},
    "visibility": {"visible": 0, "invisible": 1, "gone": 2},
}
ENUM_DEC = {"launchMode", "screenOrientation", "orientation", "scaleType", "ellipsize", "shape", "visibility"}
SIZE_KEYWORDS = {"match_parent": -1, "fill_parent": -1, "wrap_content": -2}
T_FLOAT, T_DIMENSION, T_COLOR_ARGB8, T_COLOR_RGB8 = 0x04, 0x05, 0x1C, 0x1D


def dimension(value):
    import re
    m = re.fullmatch(r"(-?\d+(?:\.\d+)?)(dp|dip|sp|px)", value)
    if not m:
        return None
    unit = {"px": 0, "dp": 1, "dip": 1, "sp": 2}[m.group(2)]
    v = float(m.group(1))
    if v == int(v):
        return ((int(v) & 0xFFFFFF) << 8) | (0 << 4) | unit
    return ((int(round(v * 128)) & 0xFFFFFF) << 8) | (1 << 4) | unit  # 16p7 fixed point

T_REFERENCE, T_STRING, T_INT_DEC, T_INT_HEX, T_BOOL = 0x01, 0x03, 0x10, 0x11, 0x12


def string_pool(strings):
    """UTF-16 string pool chunk."""
    offsets, data = [], bytearray()
    for s in strings:
        offsets.append(len(data))
        u = s.encode("utf-16-le")
        n = len(s.encode("utf-16-le")) // 2
        if n > 0x7FFF:
            data += struct.pack("<HH", 0x8000 | (n >> 16), n & 0xFFFF)
        else:
            data += struct.pack("<H", n)
        data += u + b"\x00\x00"
    while len(data) % 4:
        data += b"\x00"
    header_size = 28
    strings_start = header_size + 4 * len(strings)
    size = strings_start + len(data)
    out = struct.pack("<HHIIIIII", 0x0001, header_size, size, len(strings), 0, 0, strings_start, 0)
    out += b"".join(struct.pack("<I", o) for o in offsets) + bytes(data)
    return out


class _Pool:
    def __init__(self):
        self.items, self.index = [], {}

    def add(self, s):
        if s not in self.index:
            self.index[s] = len(self.items)
            self.items.append(s)
        return self.index[s]


def encode(xml_text, resolve_ref=None):
    """resolve_ref('@drawable/x') -> int resource id (app resources)."""
    root = ET.fromstring(xml_text)

    # Pass 1: collect android attribute names (they must come first, in the
    # same order as the resource map).
    android_attrs = []

    def walk(el):
        for k in el.attrib:
            if k.startswith("{%s}" % ANDROID_NS):
                n = k.split("}")[1]
                if n not in ATTR_IDS:
                    raise ValueError("unknown android attribute: " + n)
                if n not in android_attrs:
                    android_attrs.append(n)
        for c in el:
            walk(c)
    walk(root)
    android_attrs.sort(key=lambda n: ATTR_IDS[n])

    pool = _Pool()
    for n in android_attrs:
        pool.add(n)
    resmap = [ATTR_IDS[n] for n in android_attrs]
    ns_uri = pool.add(ANDROID_NS)
    ns_prefix = pool.add("android")

    def typed(name, value):
        import re as _re
        import struct as _st
        if value.startswith("@+id/"):
            value = "@id/" + value[5:]
        if value.startswith("@"):
            if value in FRAMEWORK_REFS:
                return -1, T_REFERENCE, FRAMEWORK_REFS[value]
            if resolve_ref is None:
                raise ValueError("no resolver for " + value)
            return -1, T_REFERENCE, resolve_ref(value)
        if name in ("layout_width", "layout_height") and value in SIZE_KEYWORDS:
            return -1, T_INT_DEC, SIZE_KEYWORDS[value] & 0xFFFFFFFF
        d = dimension(value)
        if d is not None:
            return -1, T_DIMENSION, d
        if _re.fullmatch(r"#[0-9a-fA-F]{6}|#[0-9a-fA-F]{8}", value):
            hx = value[1:]
            return -1, (T_COLOR_RGB8 if len(hx) == 6 else T_COLOR_ARGB8), int(("FF" + hx) if len(hx) == 6 else hx, 16)
        if name in FLOAT_ATTRS:
            return -1, T_FLOAT, _st.unpack("<I", _st.pack("<f", float(value)))[0]
        if name in BOOL_ATTRS:
            return -1, T_BOOL, 0xFFFFFFFF if value == "true" else 0
        if name in INT_ATTRS:
            return -1, T_INT_DEC, int(value) & 0xFFFFFFFF
        if name in FLAG_ATTRS:
            v = 0
            for part in value.split("|"):
                v |= FLAG_ATTRS[name][part.strip()]
            return -1, (T_INT_DEC if name in ENUM_DEC else T_INT_HEX), v & 0xFFFFFFFF
        idx = pool.add(value)
        return idx, T_STRING, idx

    body = bytearray()

    def node(chunk_type, payload):
        size = 16 + len(payload)
        return struct.pack("<HHIII", chunk_type, 16, size, 1, 0xFFFFFFFF) + payload

    body += node(0x0100, struct.pack("<II", ns_prefix, ns_uri))

    def emit(el):
        attrs = []
        for k, v in el.attrib.items():
            if k.startswith("{%s}" % ANDROID_NS):
                n = k.split("}")[1]
                raw, t, d = typed(n, v)
                attrs.append((ATTR_IDS[n], ns_uri, pool.index[n], raw, t, d))
            else:
                ni = pool.add(k)
                vi = pool.add(v)
                attrs.append((0xFFFFFFFF, 0xFFFFFFFF, ni, vi, T_STRING, vi))
        attrs.sort(key=lambda a: a[0])
        name_idx = pool.add(el.tag)
        id_index = next((i + 1 for i, a in enumerate(attrs) if a[0] == ATTR_IDS["id"]), 0)
        payload = struct.pack("<IIHHHHHH", 0xFFFFFFFF, name_idx, 20, 20, len(attrs), id_index, 0, 0)
        for _, ns, ni, raw, t, d in attrs:
            payload += struct.pack("<IIIHBBI", ns, ni, raw & 0xFFFFFFFF, 8, 0, t, d)
        out = node(0x0102, payload)
        for c in el:
            out += emit(c)
        out += node(0x0103, struct.pack("<II", 0xFFFFFFFF, name_idx))
        return out

    body += emit(root)
    body += node(0x0101, struct.pack("<II", ns_prefix, ns_uri))

    sp = string_pool(pool.items)
    rm = struct.pack("<HHI", 0x0180, 8, 8 + 4 * len(resmap)) + b"".join(struct.pack("<I", r) for r in resmap)
    total = 8 + len(sp) + len(rm) + len(body)
    return struct.pack("<HHI", 0x0003, 8, total) + sp + rm + bytes(body)
