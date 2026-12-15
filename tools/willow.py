"""Draw the MuZiqMD logo: a weeping willow (wood-brown trunk, leaves in the
accent colour) with music notes drifting out of its crown.

Writes one SVG template used by every app, with colour placeholders:
  {A}  accent   {AD} darker accent   {AL} lighter accent
  desktop/muziqmd/gui/willow.svg.tmpl   (desktop app, launcher icons)
  ui/js/willow.js                       (Android app)
The drawing is deterministic (fixed random seed), so rebuilding gives the same logo.
"""
import math
import os
import random

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
rnd = random.Random(20261208)

WOOD, WOOD_DARK, WOOD_LIGHT = "#7b5436", "#55371f", "#9a6c47"


def f(x):
    return ("%.1f" % x).rstrip("0").rstrip(".")


def bezier(p0, p1, p2, p3, t):
    u = 1 - t
    return tuple(u ** 3 * a + 3 * u * u * t * b + 3 * u * t * t * c + t ** 3 * d for a, b, c, d in zip(p0, p1, p2, p3))


def tangent(p0, p1, p2, p3, t):
    u = 1 - t
    return tuple(3 * u * u * (b - a) + 6 * u * t * (c - b) + 3 * t * t * (d - c) for a, b, c, d in zip(p0, p1, p2, p3))


def trunk():
    # Gnarled trunk with root flare, splitting into three limbs that reach into the crown.
    body = ("M170 470 C196 462 210 444 216 410 C222 372 220 332 214 300 C204 262 186 222 160 186 "
            "C182 192 202 214 216 240 C216 206 212 176 202 146 C220 160 232 196 236 232 "
            "C248 200 266 176 294 156 C290 190 270 226 252 258 C246 296 246 338 252 378 "
            "C258 420 278 450 322 470 C280 477 214 477 170 470 Z")
    bark = []
    for x0, y0, x1, y1, x2, y2 in ((226, 462, 236, 380, 230, 300), (246, 456, 248, 392, 240, 330),
                                   (206, 456, 222, 400, 220, 340)):
        bark.append('<path d="M%d %d Q%d %d %d %d" fill="none" stroke="%s" stroke-width="5" stroke-linecap="round" opacity=".55"/>'
                    % (x0, y0, x1, y1, x2, y2, WOOD_DARK))
    light = ('<path d="M232 450 C238 400 236 340 230 296" fill="none" stroke="%s" stroke-width="4" '
             'stroke-linecap="round" opacity=".5"/>' % WOOD_LIGHT)
    return '<path d="%s" fill="%s"/>' % (body, WOOD) + "".join(bark) + light


def strand(x0, y0, side, length, layer):
    """A hanging branch: arcs out of the crown, then falls in a curtain of leaves."""
    reach = side * rnd.uniform(26, 60)
    p0 = (x0, y0)
    p1 = (x0 + reach * 0.7, y0 - rnd.uniform(18, 34))
    p2 = (x0 + reach * 1.05, y0 + length * 0.25)
    p3 = (x0 + reach * 1.0 + side * rnd.uniform(-6, 16), y0 + length)
    twig = '<path d="M%s %s C%s %s %s %s %s %s" fill="none" stroke="{AD}" stroke-width="%s" opacity="%s"/>' % (
        f(p0[0]), f(p0[1]), f(p1[0]), f(p1[1]), f(p2[0]), f(p2[1]), f(p3[0]), f(p3[1]),
        "2.2" if layer else "1.6", ".7" if layer else ".45")
    leaves = []
    n = int(length / 9)
    for i in range(n):
        t = 0.12 + 0.88 * i / max(1, n - 1)
        x, y = bezier(p0, p1, p2, p3, t)
        dx, dy = tangent(p0, p1, p2, p3, t)
        ang = math.degrees(math.atan2(dy, dx)) - 90
        for s in (-1, 1):
            if rnd.random() < 0.18:
                continue
            lx = x + s * rnd.uniform(2.5, 6)
            ly = y + rnd.uniform(-2, 2)
            rot = ang + s * rnd.uniform(14, 32)
            rx, ry = rnd.uniform(2.2, 3.2), rnd.uniform(7.5, 11)
            shade = rnd.random()
            fill = "{AL}" if (layer and shade > 0.72) else ("{AD}" if shade < (0.45 if not layer else 0.22) else "{A}")
            op = ("%.2f" % rnd.uniform(0.82, 1.0)) if layer else ("%.2f" % rnd.uniform(0.55, 0.8))
            leaves.append('<ellipse cx="%s" cy="%s" rx="%s" ry="%s" transform="rotate(%s %s %s)" fill="%s" opacity="%s"/>' % (
                f(lx), f(ly), f(rx), f(ry), f(rot), f(lx), f(ly), fill, op))
    return twig + "".join(leaves)


def crown_tufts():
    # Leaf clusters across the top of the dome, so the crown reads as foliage, not wire.
    out = []
    for _ in range(260):
        a = rnd.uniform(math.pi * 1.04, math.pi * 1.96)
        r = rnd.uniform(0.35, 1.0)
        x = 236 + math.cos(a) * 150 * r
        y = 196 + math.sin(a) * 112 * r
        rot = rnd.uniform(0, 180)
        shade = rnd.random()
        fill = "{AL}" if shade > 0.7 else ("{AD}" if shade < 0.3 else "{A}")
        out.append('<ellipse cx="%s" cy="%s" rx="%s" ry="%s" transform="rotate(%s %s %s)" fill="%s" opacity="%.2f"/>' % (
            f(x), f(y), f(rnd.uniform(2.4, 3.4)), f(rnd.uniform(7, 10)), f(rot), f(x), f(y), fill, rnd.uniform(0.75, 1)))
    return "".join(out)


def inner_canopy():
    # Shadowed leaves deep in the crown, behind the limbs: gives the tree depth without a hard edge.
    out = []
    for _ in range(170):
        a = rnd.uniform(math.pi * 1.0, math.pi * 2.0)
        r = rnd.uniform(0.2, 1.0) ** 0.7
        x = 236 + math.cos(a) * 138 * r
        y = 214 + math.sin(a) * 96 * r + rnd.uniform(0, 26)
        rot = rnd.uniform(-30, 30)
        out.append('<ellipse cx="%s" cy="%s" rx="%s" ry="%s" transform="rotate(%s %s %s)" fill="{AD}" opacity="%.2f"/>' % (
            f(x), f(y), f(rnd.uniform(2.4, 3.4)), f(rnd.uniform(8, 11)), f(rot), f(x), f(y), rnd.uniform(0.45, 0.8)))
    return "".join(out)


def notes():
    def eighth(x, y, s, rot):
        return ('<g transform="translate(%s %s) rotate(%s) scale(%s)">'
                '<ellipse cx="0" cy="0" rx="25" ry="18" transform="rotate(-22)"/>'
                '<rect x="17" y="-92" width="10" height="92" rx="5"/>'
                '<path d="M22 -92 C40 -78 64 -66 60 -32 C58 -20 52 -12 46 -6 C52 -24 48 -44 22 -56 Z"/></g>') % (x, y, rot, s)

    def beamed(x, y, s, rot):
        return ('<g transform="translate(%s %s) rotate(%s) scale(%s)">'
                '<ellipse cx="0" cy="0" rx="24" ry="17" transform="rotate(-22)"/>'
                '<ellipse cx="62" cy="-12" rx="24" ry="17" transform="rotate(-22 62 -12)"/>'
                '<rect x="16" y="-96" width="9" height="96" rx="4.5"/><rect x="78" y="-108" width="9" height="96" rx="4.5"/>'
                '<path d="M16 -96 L87 -108 L87 -86 L16 -74 Z"/></g>') % (x, y, rot, s)
    return ('<g fill="{A}" stroke="{BG}" stroke-width="6" paint-order="stroke">' + eighth(392, 150, 0.62, -10)
            + beamed(418, 72, 0.5, 8) + eighth(352, 64, 0.36, -4) + '</g>')


def build():
    back, front = [], []
    # back curtain: wider, darker; front curtain: brighter, with the gap that shows the trunk
    for i in range(16):
        x = 110 + i * 17 + rnd.uniform(-5, 5)
        y = 150 - math.sin(math.pi * (x - 96) / 290) * 66 + rnd.uniform(-6, 6)
        side = -1 if x < 236 else 1
        back.append(strand(x, y, side, rnd.uniform(210, 280) - abs(x - 236) * 0.35, False))
    for i in range(14):
        x = 104 + i * 21 + rnd.uniform(-5, 5)
        if 206 < x < 262:
            continue  # leave the trunk visible
        y = 160 - math.sin(math.pi * (x - 90) / 300) * 60 + rnd.uniform(-6, 6)
        side = -1 if x < 236 else 1
        front.append(strand(x, y, side, rnd.uniform(190, 260) - abs(x - 236) * 0.3, True))
    ground = ('<ellipse cx="250" cy="472" rx="170" ry="12" fill="{AD}" opacity=".28"/>'
              + inner_canopy())
    body = ground + "".join(back) + trunk() + crown_tufts() + "".join(front) + notes()
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512">{TILE}<g transform="translate(-8 4)">'
            + body + '</g></svg>')


if __name__ == "__main__":
    svg = build()
    with open(os.path.join(ROOT, "desktop", "muziqmd", "gui", "willow.svg.tmpl"), "w") as fh:
        fh.write(svg)
    with open(os.path.join(ROOT, "ui", "js", "willow.js"), "w") as fh:
        fh.write("// Generated by tools/willow.py — the weeping-willow logo. {A} accent, {AD} darker, {AL} lighter,\n"
                 "// {BG} background behind the notes, {TILE} optional rounded tile.\n"
                 "export const WILLOW = %s;\n" % ("`" + svg + "`"))
    print("willow logo: %d bytes" % len(svg))
