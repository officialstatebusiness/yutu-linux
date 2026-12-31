#!/usr/bin/env python3
"""Build wallpapers/full-moon-karst.svg (3840x2160) and grub/yutu/background.svg,
and (with --askaroo) the default wallpaper wallpapers/full-moon-karst-askaroo.png.

Original art: night sky, full moon with craters, Guilin-style karst peaks,
the Li River with reflections, faint porcelain-blue cloud scrolls.
Everything is drawn from numbers here, with a fixed random seed, so the
output is the same every run. No inputs, no fonts.

full-moon-karst-askaroo.png is the default wallpaper. Despite its name it is the plain karst
scene, a byte copy of wallpapers/full-moon-karst.png: no Askaroo is painted in, because the live
Askaroo already sits on the desktop. The name is kept because the desktop config points at it.

Usage: make_wallpaper.py            write the two SVGs
       make_wallpaper.py --askaroo  write full-moon-karst-askaroo.png, a copy of the karst PNG (run after it exists)
"""
import math
import os
import random
import re

HERE = os.path.dirname(os.path.abspath(__file__))
BRAND = os.path.dirname(HERE)

W, H = 3840, 2160
WATER = 1560                     # river surface line
MOON = (2620, 700, 380)          # cx, cy, r

INK = "#0E1420"
WHITE = "#F4F1EA"
SILVER = "#C9CED6"
BLUE_LIGHT = "#6E9BD1"
COBALT = "#1F4E8C"
RED = "#B23A33"


def f(v):
    return ("%.1f" % v).rstrip("0").rstrip(".")


# ---------------------------------------------------------------- sky
def stars(rng):
    out = []
    cx, cy, r = MOON
    n = 0
    while n < 260:
        x, y = rng.uniform(0, W), rng.uniform(0, 1350)
        if math.hypot(x - cx, y - cy) < r * 1.6:
            continue
        rad = rng.choice([1.2, 1.5, 1.8, 2.2, 2.8, 3.4])
        op = rng.uniform(0.18, 0.75) * (1 - y / 1700)
        out.append(f'<circle cx="{f(x)}" cy="{f(y)}" r="{rad}" fill="{WHITE}" fill-opacity="{op:.2f}"/>')
        n += 1
    return "\n    ".join(out)


# ---------------------------------------------------------------- moon
def crater(cx, cy, r):
    """A flat, soft crater: a slightly darker disc with a soft darker ring.
    No highlight arcs (they made the craters read as glossy bubbles)."""
    sw = max(2.5, r / 8)
    return (f'<circle cx="{f(cx)}" cy="{f(cy)}" r="{f(r)}" fill="#AEB7C4" fill-opacity="0.38" '
            f'stroke="#97A3B5" stroke-opacity="0.38" stroke-width="{f(sw)}"/>')


def moon():
    cx, cy, r = MOON
    maria = [(-120, -90, 150, 110, -20), (90, 60, 120, 90, 30), (-60, 150, 90, 60, 10), (150, -140, 70, 55, 0)]
    m = "".join(f'<ellipse cx="{cx + dx}" cy="{cy + dy}" rx="{rx}" ry="{ry}" transform="rotate({a} {cx + dx} {cy + dy})" fill="#B7C0CD" fill-opacity="0.26"/>'
                for dx, dy, rx, ry, a in maria)
    craters = [(-200, 120, 46), (60, -210, 34), (210, 170, 58), (-40, 40, 22), (250, -40, 26),
               (-260, -60, 18), (110, 280, 30), (-150, 260, 20), (20, -60, 14), (300, 60, 14)]
    c = "".join(crater(cx + dx, cy + dy, rr) for dx, dy, rr in craters)
    return f"""
  <circle cx="{cx}" cy="{cy}" r="{r * 2.6:.0f}" fill="url(#halo)"/>
  <circle cx="{cx}" cy="{cy}" r="{r}" fill="url(#moonFace)"/>
  <g clip-path="url(#moonClip)">{m}{c}</g>
  <circle cx="{cx}" cy="{cy}" r="{r - 3}" fill="none" stroke="{WHITE}" stroke-opacity="0.35" stroke-width="6"/>"""


# ---------------------------------------------------------------- clouds
def spiral(cx, cy, r0, turns=1.6, start=math.pi / 2, ccw=False, steps=60):
    pts = []
    for i in range(steps + 1):
        t = i / steps
        a = start + (-1 if ccw else 1) * t * turns * 2 * math.pi
        r = r0 * (1 - 0.78 * t)
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def cloud(x, y, s, flip=False):
    """A porcelain 'auspicious cloud' scroll: a long tail with two curls."""
    k = -1 if flip else 1

    def P(px, py):
        return (x + k * px * s, y + py * s)

    d = []
    tail = [P(-420, 0), P(-200, 0), P(-40, 0), P(0, 0)]
    d.append("M %s %s C %s %s, %s %s, %s %s" % tuple(f(v) for p in tail for v in p))
    # big curl sitting on the line
    big = [P(px, py) for px, py in spiral(0, -60, 60, start=math.pi / 2, ccw=True)]
    small = [P(px, py) for px, py in spiral(150, -36, 36, start=math.pi / 2, ccw=False)]
    d.append("M " + " L ".join(f"{f(a)} {f(b)}" for a, b in big))
    a0 = P(0, 0)
    a1 = P(150, 0)
    d.append(f"M {f(a0[0])} {f(a0[1])} L {f(a1[0])} {f(a1[1])}")
    d.append("M " + " L ".join(f"{f(a)} {f(b)}" for a, b in small))
    end = P(300, 0)
    d.append(f"M {f(a1[0])} {f(a1[1])} Q {f(P(230, 0)[0])} {f(P(230, 0)[1])} {f(end[0])} {f(end[1] - 18 * s)}")
    return f'<path d="{" ".join(d)}"/>'


# ---------------------------------------------------------------- karst
def peak(x0, x1, base, h, lean=0.0, rng=None):
    """One tower karst between x0 and x1. With rng, the shape varies a little:
    steeper or softer sides, a rounder or narrower top, a slanted top, or a
    lower shoulder on one side, so the towers are not identical fingers."""
    w = x1 - x0
    top = base - h
    xc = (x0 + x1) / 2 + lean * w
    if rng is None:
        return (f"M {f(x0)} {f(base)} "
                f"C {f(x0 + w * 0.22)} {f(base - h * 0.80)}, {f(xc - w * 0.24)} {f(top)}, {f(xc)} {f(top)} "
                f"C {f(xc + w * 0.24)} {f(top)}, {f(x1 - w * 0.22)} {f(base - h * 0.80)}, {f(x1)} {f(base)} Z")
    a1, a2 = rng.uniform(0.08, 0.30), rng.uniform(0.08, 0.30)     # how far in the sides lean
    s1, s2 = rng.uniform(0.62, 0.95), rng.uniform(0.62, 0.95)     # how high the sides stay steep
    t1, t2 = rng.uniform(0.10, 0.30), rng.uniform(0.10, 0.30)     # top roundness, each side
    kind = rng.random()
    if kind < 0.22:
        # a lower shoulder on one side, like a tower with a small step
        side = rng.choice((-1, 1))
        sh = h * rng.uniform(0.45, 0.65)
        if side < 0:
            sx = x0 + w * rng.uniform(0.18, 0.28)
            return (f"M {f(x0)} {f(base)} "
                    f"C {f(x0 + w * 0.04)} {f(base - sh * 0.7)}, {f(sx - w * 0.10)} {f(base - sh)}, {f(sx)} {f(base - sh)} "
                    f"C {f(sx + w * 0.08)} {f(base - sh)}, {f(xc - w * t1 - w * 0.06)} {f(top + h * 0.10)}, {f(xc)} {f(top)} "
                    f"C {f(xc + w * t2)} {f(top)}, {f(x1 - w * a2)} {f(base - h * s2)}, {f(x1)} {f(base)} Z")
        sx = x1 - w * rng.uniform(0.18, 0.28)
        return (f"M {f(x0)} {f(base)} "
                f"C {f(x0 + w * a1)} {f(base - h * s1)}, {f(xc - w * t1)} {f(top)}, {f(xc)} {f(top)} "
                f"C {f(xc + w * t2 + w * 0.06)} {f(top + h * 0.10)}, {f(sx - w * 0.08)} {f(base - sh)}, {f(sx)} {f(base - sh)} "
                f"C {f(sx + w * 0.10)} {f(base - sh)}, {f(x1 - w * 0.04)} {f(base - sh * 0.7)}, {f(x1)} {f(base)} Z")
    if kind < 0.40:
        # a slightly slanted, broader top
        tilt = h * rng.uniform(0.04, 0.10) * rng.choice((-1, 1))
        hw = w * rng.uniform(0.10, 0.16)
        return (f"M {f(x0)} {f(base)} "
                f"C {f(x0 + w * a1)} {f(base - h * s1)}, {f(xc - hw - w * 0.10)} {f(top + tilt)}, {f(xc - hw)} {f(top + tilt)} "
                f"C {f(xc - hw / 3)} {f(top + tilt * 0.4)}, {f(xc + hw / 3)} {f(top - tilt * 0.4)}, {f(xc + hw)} {f(top - tilt)} "
                f"C {f(xc + hw + w * 0.10)} {f(top - tilt)}, {f(x1 - w * a2)} {f(base - h * s2)}, {f(x1)} {f(base)} Z")
    return (f"M {f(x0)} {f(base)} "
            f"C {f(x0 + w * a1)} {f(base - h * s1)}, {f(xc - w * t1)} {f(top)}, {f(xc)} {f(top)} "
            f"C {f(xc + w * t2)} {f(top)}, {f(x1 - w * a2)} {f(base - h * s2)}, {f(x1)} {f(base)} Z")


def layer(rng, base, n, hmin, hmax, wmin, wmax, avoid_moon):
    d = [f"M -20 {base} L {W + 20} {base} L {W + 20} {base + 30} L -20 {base + 30} Z"]
    x = -200
    cx, cy, r = MOON
    while x < W + 100:
        w = rng.uniform(wmin, wmax)
        h = rng.uniform(hmin, hmax)
        if rng.random() < 0.18:
            h *= 1.35          # the odd tall tower
        mid = x + w / 2
        if avoid_moon and abs(mid - cx) < r * 1.1:
            h = min(h, max(60, base - (cy + r * 0.55)))
        d.append(peak(x, x + w, base + 2, h, rng.uniform(-0.08, 0.08), rng))
        x += w * rng.uniform(0.55, 1.0)
    return " ".join(d)


def karst(rng):
    specs = [
        # base, n, hmin, hmax, wmin, wmax, color, avoid moon
        (WATER - 60, 0, 220, 560, 150, 280, "#22385C", True),
        (WATER - 20, 0, 140, 420, 200, 340, "#1A2D4B", True),
        (WATER + 4, 0, 60, 200, 260, 460, "#13213A", True),
    ]
    out = []
    for b, n, h0, h1, w0, w1, col, av in specs:
        out.append((layer(rng, b, n, h0, h1, w0, w1, av), col))
    # near banks: two big dark masses framing the left and right edges
    left = (f"M -20 {WATER + 6} L -20 {WATER - 760} "
            f"C 120 {WATER - 800}, 230 {WATER - 640}, 260 {WATER - 470} "
            f"C 290 {WATER - 330}, 380 {WATER - 380}, 420 {WATER - 260} "
            f"C 460 {WATER - 150}, 560 {WATER - 120}, 700 {WATER + 6} Z")
    right = (f"M {W + 20} {WATER + 6} L {W + 20} {WATER - 600} "
             f"C {W - 120} {WATER - 640}, {W - 220} {WATER - 500}, {W - 250} {WATER - 360} "
             f"C {W - 280} {WATER - 240}, {W - 380} {WATER - 260}, {W - 430} {WATER - 160} "
             f"C {W - 480} {WATER - 60}, {W - 600} {WATER - 30}, {W - 760} {WATER + 6} Z")
    out.append((left + " " + right, "#0B111C"))
    return out


# ---------------------------------------------------------------- assemble
def build(width=W, height=H, title_mark=False):
    rng = random.Random(1969)
    layers = karst(rng)
    karst_svg = "\n  ".join(
        f'<path d="{d}" fill="{c}"/>' + (
            f'\n  <rect x="0" y="{WATER - 260 + 70 * i}" width="{W}" height="260" fill="url(#mist)"/>' if i < 3 else "")
        for i, (d, c) in enumerate(layers))
    reflect = "\n    ".join(f'<path d="{d}" fill="{c}"/>' for d, c in layers)

    rng2 = random.Random(7)
    # Clouds stay in the open sky: every karst top is below y = 740, so no
    # cloud line is cut by a peak or a bank.
    clouds = "\n    ".join(([] if title_mark else [cloud(820, 520, 1.25)]) + [
        cloud(1700, 300, 0.9, flip=True),
        cloud(3300, 330, 0.85, flip=True),
        cloud(1500, 640, 0.7),
    ])

    # ripples on the water and the moon's broken reflection
    ripples = []
    for i in range(70):
        y = WATER + 40 + i * 8 + rng2.uniform(0, 6)
        x = rng2.uniform(0, W)
        ln = rng2.uniform(120, 520)
        ripples.append(f'<path d="M {f(x)} {f(y)} h {f(ln)}" stroke="{BLUE_LIGHT}" stroke-opacity="{rng2.uniform(0.05, 0.14):.2f}" stroke-width="3" stroke-linecap="round"/>')
    mx = MOON[0]
    glints = []
    y = WATER + 24
    while y < H - 40:
        t = (y - WATER) / (H - WATER)
        half = 300 * (1 - 0.6 * t) * rng2.uniform(0.5, 1.0)
        off = rng2.uniform(-40, 40)
        glints.append(f'<path d="M {f(mx - half + off)} {f(y)} h {f(2 * half)}" stroke="{WHITE}" stroke-opacity="{0.55 * (1 - t) + 0.08:.2f}" stroke-width="{f(6 - 3 * t)}" stroke-linecap="round"/>')
        y += rng2.uniform(14, 26)

    # a tiny bamboo raft with a lantern: the one red accent
    rx, ry = 1460, 1700
    raft = f"""
  <g id="raft">
    <path d="M {rx - 110} {ry} L {rx + 110} {ry} L {rx + 96} {ry + 14} L {rx - 96} {ry + 14} Z" fill="#070B12"/>
    <path d="M {rx - 30} {ry} L {rx - 22} {ry - 58} L {rx - 4} {ry - 58} L {rx + 2} {ry} Z" fill="#070B12"/>
    <circle cx="{rx - 13}" cy="{ry - 72}" r="15" fill="#070B12"/>
    <path d="M {rx - 46} {ry - 80} L {rx + 20} {ry - 80} L {rx - 13} {ry - 98} Z" fill="#070B12"/>
    <path d="M {rx + 10} {ry - 40} L {rx + 150} {ry - 130}" stroke="#070B12" stroke-width="5" stroke-linecap="round"/>
    <circle cx="{rx + 84}" cy="{ry - 30}" r="40" fill="url(#lanternGlow)"/>
    <path d="M {rx + 84} {ry} L {rx + 84} {ry - 22}" stroke="#070B12" stroke-width="4"/>
    <ellipse cx="{rx + 84}" cy="{ry - 32}" rx="11" ry="13" fill="{RED}"/>
    <path d="M {rx - 160} {ry + 22} h 320" stroke="{RED}" stroke-opacity="0.25" stroke-width="4" stroke-linecap="round"/>
  </g>"""

    cx, cy, r = MOON
    extra = ""
    if title_mark:
        extra = title_block()

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{width}" height="{height}">
  <title>Full Moon over the karst (Yutu wallpaper)</title>
  <!-- Original artwork for Yutu OS. GPL-3.0-or-later, CarbonViber. Generated by tools/make_wallpaper.py. -->
  <defs>
    <linearGradient id="sky" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#080C15"/>
      <stop offset="0.45" stop-color="{INK}"/>
      <stop offset="0.72" stop-color="#172741"/>
      <stop offset="1" stop-color="#1B2D4A"/>
    </linearGradient>
    <linearGradient id="water" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#15243C"/>
      <stop offset="1" stop-color="#080C15"/>
    </linearGradient>
    <radialGradient id="halo">
      <stop offset="0" stop-color="{BLUE_LIGHT}" stop-opacity="0.32"/>
      <stop offset="0.35" stop-color="{BLUE_LIGHT}" stop-opacity="0.12"/>
      <stop offset="1" stop-color="{BLUE_LIGHT}" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="moonFace" cx="0.4" cy="0.38" r="0.7">
      <stop offset="0" stop-color="{WHITE}"/>
      <stop offset="0.7" stop-color="#E6E6E2"/>
      <stop offset="1" stop-color="{SILVER}"/>
    </radialGradient>
    <linearGradient id="mist" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="{BLUE_LIGHT}" stop-opacity="0"/>
      <stop offset="0.75" stop-color="{BLUE_LIGHT}" stop-opacity="0.10"/>
      <stop offset="1" stop-color="{BLUE_LIGHT}" stop-opacity="0"/>
    </linearGradient>
    <radialGradient id="lanternGlow">
      <stop offset="0" stop-color="#E07A4F" stop-opacity="0.55"/>
      <stop offset="1" stop-color="#E07A4F" stop-opacity="0"/>
    </radialGradient>
    <clipPath id="moonClip"><circle cx="{cx}" cy="{cy}" r="{r}"/></clipPath>
    <clipPath id="waterClip"><rect x="0" y="{WATER}" width="{W}" height="{H - WATER}"/></clipPath>
  </defs>

  <rect width="{W}" height="{H}" fill="url(#sky)"/>
  <g id="stars">
    {stars(rng)}
  </g>
  {moon()}
  <g id="clouds" fill="none" stroke="{BLUE_LIGHT}" stroke-opacity="0.22" stroke-width="7" stroke-linecap="round" stroke-linejoin="round">
    {clouds}
  </g>

  <rect x="0" y="{WATER}" width="{W}" height="{H - WATER}" fill="url(#water)"/>
  <g id="reflection" clip-path="url(#waterClip)" opacity="0.6" transform="translate(0 {2 * WATER}) scale(1 -1)">
    {reflect}
  </g>
  <g id="moon-reflection" fill="none">
    {"".join(glints)}
  </g>
  <g id="ripples" fill="none">
    {"".join(ripples)}
  </g>
  <g id="karst">
  {karst_svg}
  </g>
  {raft}
  {extra}
</svg>
"""


def title_block():
    """For the GRUB background: small mark + wordmark in the top-left sky."""
    src = open(os.path.join(BRAND, "logo", "yutu-wordmark-dark.svg"), encoding="utf-8").read()
    vb = re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', src)
    ww = float(vb.group(1))
    inner = re.search(r"<svg[^>]*>(.*)</svg>", src, re.S).group(1)
    inner = re.sub(r"<title>.*?</title>", "", inner, flags=re.S)
    inner = inner.replace('id="', 'id="wm-').replace("url(#", "url(#wm-")
    scale = 300 / 512
    # Menu panel. Must match boot_menu in grub/yutu/theme.txt:
    # left 8%, top 36%, width 38%, height 42%  (panel is 1% larger each side)
    px, py, pw, ph = W * 0.07, H * 0.35, W * 0.40, H * 0.44
    panel = (f'<rect x="{f(px)}" y="{f(py)}" width="{f(pw)}" height="{f(ph)}" rx="40" '
             f'fill="{INK}" fill-opacity="0.78" stroke="{BLUE_LIGHT}" stroke-opacity="0.35" stroke-width="4"/>')
    return (f'<g id="title" transform="translate({f(W * 0.07)} 200) scale({scale:.4f})">{inner}</g>'
            f'<!-- wordmark width {ww:.0f} -->\n  {panel}')


# ---------------------------------------------------------------- default wallpaper
def default_wallpaper(base_png=None, out_png=None):
    """Write the default wallpaper, full-moon-karst-askaroo.png, as the plain karst scene.

    It used to have Askaroo painted in on a river stone. The live Askaroo already sits on the
    desktop, so a painted one meant two robots on screen (build #12). The filename stays, because
    hyprpaper.conf and Moon Mirror's default point at it. The bytes are a straight copy of
    full-moon-karst.png: same size, same PNG format, untouched water and reflections."""
    import shutil
    import make_plymouth_assets as kit  # the PNG kit, plain python
    base_png = base_png or os.path.join(BRAND, "wallpapers", "full-moon-karst.png")
    out_png = out_png or os.path.join(BRAND, "wallpapers", "full-moon-karst-askaroo.png")
    w, h, _ = kit.read_png(base_png)
    if (w, h) != (W, H):
        raise SystemExit("%s is %dx%d, expected %dx%d" % (base_png, w, h, W, H))
    shutil.copyfile(base_png, out_png)
    return out_png


def write_if_changed(path, text):
    """Write text to path only if it differs, so an unchanged file keeps its date.

    grub/yutu/background.svg belongs to the GRUB theme; this script only regenerates it.
    Returns True if the file was written."""
    try:
        with open(path, encoding="utf-8") as fh:
            if fh.read() == text:
                return False
    except FileNotFoundError:
        pass
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return True


if __name__ == "__main__":
    import sys
    if "--askaroo" in sys.argv[1:]:
        sys.path.insert(0, HERE)
        sys.dont_write_bytecode = True
        print("wrote", default_wallpaper())
        sys.exit(0)
    for out, text in ((os.path.join(BRAND, "wallpapers", "full-moon-karst.svg"), build()),
                      (os.path.join(BRAND, "grub", "yutu", "background.svg"),
                       build(1920, 1080, title_mark=True))):
        print("wrote" if write_if_changed(out, text) else "unchanged", out)
