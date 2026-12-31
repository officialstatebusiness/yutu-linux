#!/usr/bin/env python3
"""Make the PNG images for the Plymouth theme in plymouth/yutu/.

Images made:
  askaroo.png          Askaroo, 112 px, transparent (the WP02 still from the Mac's own stage)
  yutu-mark.png        the rabbit mark, 256 px                    (needs resvg-py)
  moon-0.png..moon-15.png  the progress moon, crescent (0) to full (15), 80 px   (needs resvg-py)
  box.png, entry.png, lock.png, bullet.png   password dialog parts            (needs resvg-py)

Usage:
  make_plymouth_assets.py              everything (needs: pip install resvg-py)
  make_plymouth_assets.py --askaroo    only askaroo.png; plain python3, nothing to install

The Askaroo picture is not drawn here. It is the transparent "happy" still made by the Mac bake
(askaroo/generated/stills/, see docs/ASKAROO-LINUX-DESIGN.md section 5.1). It is copied as is when it
is already 112 px, and scaled down with an area filter otherwise. ASKAROO_STILL overrides the source.

This file also holds a small PNG kit (read, write, scale, place) in plain Python, used by
make_plymouth_preview.py and make_wallpaper.py so they need no Pillow on this Mac.
"""
import os
import struct
import sys
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
BRAND = os.path.dirname(HERE)
YUTU = os.path.dirname(BRAND)
OUT = os.path.join(BRAND, "plymouth", "yutu")
STILLS = os.path.join(YUTU, "askaroo", "generated", "stills")

FRAMES = 16          # must match moon_frames in yutu.script
ASKAROO_SIZE = 112   # must match the corner size in yutu.script and make_plymouth_preview.py


# ---------------------------------------------------------------- PNG kit (stdlib only)
# Images are (width, height, bytearray of straight-alpha RGBA, 4 bytes per pixel).

_SIG = b"\x89PNG\r\n\x1a\n"


def _paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def _add_bytes(x, y):
    """Bytewise (x + y) mod 256 of two equal-length rows, done on big ints (fast in pure Python)."""
    n = len(x)
    lo, hi = int.from_bytes(b"\x7f" * n, "big"), int.from_bytes(b"\x80" * n, "big")
    a, b = int.from_bytes(x, "big"), int.from_bytes(y, "big")
    return ((((a & lo) + (b & lo)) ^ ((a ^ b) & hi))).to_bytes(n, "big")


def _sub_bytes(x, y):
    """Bytewise (x - y) mod 256 of two equal-length rows."""
    n = len(x)
    lo, hi = int.from_bytes(b"\x7f" * n, "big"), int.from_bytes(b"\x80" * n, "big")
    a, b = int.from_bytes(x, "big"), int.from_bytes(y, "big")
    return ((((a | hi) - (b & lo)) ^ ((a ^ ~b) & hi)) & (lo | hi)).to_bytes(n, "big")


def read_png(path):
    """8-bit, non-interlaced PNG (grey, grey+alpha, RGB, RGBA, palette) -> (w, h, RGBA bytearray)."""
    with open(path, "rb") as fh:
        data = fh.read()
    if data[:8] != _SIG:
        raise ValueError("%s: not a PNG" % path)
    pos, idat, plte, trns = 8, [], None, None
    w = h = depth = ctype = interlace = None
    while pos < len(data):
        n, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + n]
        pos += 12 + n
        if kind == b"IHDR":
            w, h, depth, ctype, _, _, interlace = struct.unpack(">IIBBBBB", body)
        elif kind == b"PLTE":
            plte = body
        elif kind == b"tRNS":
            trns = body
        elif kind == b"IDAT":
            idat.append(body)
        elif kind == b"IEND":
            break
    if depth != 8 or interlace:
        raise ValueError("%s: only 8-bit non-interlaced PNGs are supported" % path)
    chans = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ctype]
    stride = w * chans
    raw = zlib.decompress(b"".join(idat))
    rows, prev, i = [], bytes(stride), 0
    for _ in range(h):
        ftype, line = raw[i], bytearray(raw[i + 1:i + 1 + stride])
        i += 1 + stride
        if ftype == 1:
            for k in range(chans, stride):
                line[k] = (line[k] + line[k - chans]) & 255
        elif ftype == 2:
            line = bytearray(_add_bytes(line, prev))
        elif ftype == 3:
            for k in range(stride):
                left = line[k - chans] if k >= chans else 0
                line[k] = (line[k] + ((left + prev[k]) >> 1)) & 255
        elif ftype == 4:
            for k in range(stride):
                if k >= chans:
                    line[k] = (line[k] + _paeth(line[k - chans], prev[k], prev[k - chans])) & 255
                else:
                    line[k] = (line[k] + prev[k]) & 255
        elif ftype != 0:
            raise ValueError("%s: bad filter %d" % (path, ftype))
        rows.append(bytes(line))
        prev = line
    flat = b"".join(rows)
    if ctype == 6:
        return w, h, bytearray(flat)
    out = bytearray(w * h * 4)
    if ctype == 2:
        out[0::4], out[1::4], out[2::4] = flat[0::3], flat[1::3], flat[2::3]
        out[3::4] = b"\xff" * (w * h)
    elif ctype == 0:
        out[0::4] = out[1::4] = out[2::4] = flat
        out[3::4] = b"\xff" * (w * h)
    elif ctype == 4:
        out[0::4] = out[1::4] = out[2::4] = flat[0::2]
        out[3::4] = flat[1::2]
    else:  # palette
        alpha = trns or b""
        for p, idx in enumerate(flat):
            out[p * 4:p * 4 + 3] = plte[idx * 3:idx * 3 + 3]
            out[p * 4 + 3] = alpha[idx] if idx < len(alpha) else 255
    return w, h, out


def write_png(path, w, h, rgba, level=9):
    """Write straight-alpha RGBA as an 8-bit PNG (every row "Up"-filtered)."""
    stride = w * 4
    if len(rgba) != stride * h:
        raise ValueError("pixel buffer does not match %dx%d" % (w, h))
    parts, prev = [], bytes(stride)
    for y in range(h):
        row = bytes(rgba[y * stride:(y + 1) * stride])
        parts.append(b"\x02" + _sub_bytes(row, prev))
        prev = row

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)

    blob = (_SIG + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"".join(parts), level)) + chunk(b"IEND", b""))
    tmp = path + ".part"
    with open(tmp, "wb") as fh:
        fh.write(blob)
    os.replace(tmp, path)


def png_size(path):
    with open(path, "rb") as fh:
        head = fh.read(26)
    if head[:8] != _SIG or head[12:16] != b"IHDR":
        raise ValueError("%s: not a PNG" % path)
    return struct.unpack(">II", head[16:24])


def scale(img, nw, nh):
    """Area-average resample in premultiplied alpha (good for shrinking; plain box when growing)."""
    w, h, px = img
    if (nw, nh) == (w, h):
        return w, h, bytearray(px)
    out = bytearray(nw * nh * 4)
    # source span of each target column/row, as (start, end) in source pixels
    xs = [(x * w / nw, (x + 1) * w / nw) for x in range(nw)]
    ys = [(y * h / nh, (y + 1) * h / nh) for y in range(nh)]

    def taps(a, b, limit):
        res, i = [], int(a)
        while i < b and i < limit:
            cover = min(b, i + 1) - max(a, i)
            if cover > 1e-9:
                res.append((i, cover))
            i += 1
        return res

    xt = [taps(a, b, w) for a, b in xs]
    yt = [taps(a, b, h) for a, b in ys]
    for ty, ytaps in enumerate(yt):
        for tx, xtaps in enumerate(xt):
            r = g = b = a = wt = 0.0
            for sy, cy in ytaps:
                base = sy * w
                for sx, cx in xtaps:
                    k = cy * cx
                    o = (base + sx) * 4
                    al = px[o + 3] * k
                    r += px[o] * al
                    g += px[o + 1] * al
                    b += px[o + 2] * al
                    a += al
                    wt += k
            o = (ty * nw + tx) * 4
            if a > 0:
                out[o] = min(255, int(r / a + 0.5))
                out[o + 1] = min(255, int(g / a + 0.5))
                out[o + 2] = min(255, int(b / a + 0.5))
                out[o + 3] = min(255, int(a / wt + 0.5))
    return nw, nh, out


def place(dst, src, x, y, opacity=1.0):
    """Draw src over dst (both straight alpha) with its top-left at whole pixel (x, y)."""
    dw, dh, dp = dst
    sw, sh, sp = src
    x, y = int(round(x)), int(round(y))
    for sy in range(max(0, -y), min(sh, dh - y)):
        so = sy * sw * 4
        do = ((y + sy) * dw) * 4
        for sx in range(max(0, -x), min(sw, dw - x)):
            s = so + sx * 4
            sa = sp[s + 3] * opacity / 255.0
            if sa <= 0:
                continue
            d = do + (x + sx) * 4
            da = dp[d + 3] / 255.0
            oa = sa + da * (1 - sa)
            for c in range(3):
                dp[d + c] = int((sp[s + c] * sa + dp[d + c] * da * (1 - sa)) / oa + 0.5)
            dp[d + 3] = int(oa * 255 + 0.5)


def solid(w, h, rgb, alpha=255):
    return w, h, bytearray(bytes((rgb[0], rgb[1], rgb[2], alpha)) * (w * h))


def alpha_box(img, threshold=8):
    """(x0, y0, x1, y1) of pixels with alpha above threshold, x1/y1 exclusive."""
    w, h, px = img
    x0, y0, x1, y1 = w, h, 0, 0
    for y in range(h):
        row = px[y * w * 4 + 3:(y + 1) * w * 4:4]
        hits = [i for i, a in enumerate(row) if a > threshold]
        if hits:
            y0, y1 = min(y0, y), y + 1
            x0, x1 = min(x0, hits[0]), max(x1, hits[-1] + 1)
    return x0, y0, x1, y1


# ---------------------------------------------------------------- Askaroo

def askaroo_still(size=ASKAROO_SIZE, pose="happy"):
    """Path of the baked transparent still; prefers the exact size."""
    env = os.environ.get("ASKAROO_STILL")
    if env:
        return env
    exact = os.path.join(STILLS, "askaroo-%s-%d.png" % (pose, size))
    if os.path.exists(exact):
        return exact
    for s in (256, 512, 1080):
        p = os.path.join(STILLS, "askaroo-%s-%d.png" % (pose, s))
        if os.path.exists(p) and s >= size:
            return p
    raise SystemExit("no Askaroo still in %s: run askaroo/sync/askaroo-sync first (WP02)" % STILLS)


def make_askaroo(out_dir=OUT, size=ASKAROO_SIZE):
    src = askaroo_still(size)
    dst = os.path.join(out_dir, "askaroo.png")
    img = read_png(src)
    if (img[0], img[1]) != (size, size):
        img = scale(img, size, size)
    write_png(dst, *img)
    return dst


# ---------------------------------------------------------------- vector parts (resvg)

def _resvg():
    import resvg_py  # only the vector parts need it
    return resvg_py


def png_from_string(svg, dst, w=None, h=None):
    kw = {"svg_string": svg}
    if w:
        kw["width"] = int(w)
    if h:
        kw["height"] = int(h)
    with open(dst, "wb") as fh:
        fh.write(bytes(_resvg().svg_to_bytes(**kw)))


def png_from_file(src, dst, w=None, h=None):
    kw = {"svg_path": src}
    if w:
        kw["width"] = int(w)
    if h:
        kw["height"] = int(h)
    with open(dst, "wb") as fh:
        fh.write(bytes(_resvg().svg_to_bytes(**kw)))


def moon_svg(k):
    """Waxing moon, k = lit fraction 0..1 (lit on the right, as seen from the north)."""
    c, r = 50, 44
    rx = abs(1 - 2 * k) * r
    sweep = 0 if k < 0.5 else 1
    lit = (f"M {c} {c - r} A {r} {r} 0 0 1 {c} {c + r} "
           f"A {rx:.2f} {r} 0 0 {sweep} {c} {c - r} Z")
    if k >= 0.999:
        lit = f"M {c - r} {c} A {r} {r} 0 1 1 {c + r} {c} A {r} {r} 0 1 1 {c - r} {c} Z"
    craters = "".join(
        f'<circle cx="{x}" cy="{y}" r="{rr}" fill="#B9C3D0" fill-opacity="0.55" stroke="#A3AEBE" stroke-opacity="0.6" stroke-width="1.2"/>'
        for x, y, rr in ((38, 36, 8), (62, 58, 10), (44, 66, 5), (64, 30, 4), (30, 56, 4)))
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="100" height="100">
  <defs><clipPath id="lit"><path d="{lit}"/></clipPath></defs>
  <circle cx="{c}" cy="{c}" r="{r + 4}" fill="#6E9BD1" fill-opacity="0.10"/>
  <circle cx="{c}" cy="{c}" r="{r}" fill="#C9CED6" fill-opacity="0.12" stroke="#6E9BD1" stroke-opacity="0.35" stroke-width="1.5"/>
  <g clip-path="url(#lit)">
    <circle cx="{c}" cy="{c}" r="{r}" fill="#F4F1EA"/>
    {craters}
  </g>
</svg>"""


BOX = """<svg xmlns="http://www.w3.org/2000/svg" width="520" height="150" viewBox="0 0 520 150">
  <rect x="3" y="3" width="514" height="144" rx="22" fill="#16233A" fill-opacity="0.94" stroke="#1F4E8C" stroke-width="5"/>
  <rect x="12" y="12" width="496" height="126" rx="15" fill="none" stroke="#6E9BD1" stroke-opacity="0.35" stroke-width="2"/>
</svg>"""

ENTRY = """<svg xmlns="http://www.w3.org/2000/svg" width="360" height="48" viewBox="0 0 360 48">
  <rect x="2" y="2" width="356" height="44" rx="10" fill="#F4F1EA" fill-opacity="0.10" stroke="#6E9BD1" stroke-opacity="0.7" stroke-width="2.5"/>
</svg>"""

LOCK = """<svg xmlns="http://www.w3.org/2000/svg" width="48" height="48" viewBox="0 0 48 48">
  <path d="M 15 22 V 15 A 9 9 0 0 1 33 15 V 22" fill="none" stroke="#C9CED6" stroke-width="4.5" stroke-linecap="round"/>
  <rect x="9" y="21" width="30" height="22" rx="5" fill="#F4F1EA"/>
  <circle cx="24" cy="30" r="3.5" fill="#1F4E8C"/>
  <rect x="22.5" y="31" width="3" height="7" rx="1.5" fill="#1F4E8C"/>
</svg>"""

# a jade bead for each typed character
BULLET = """<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24">
  <circle cx="12" cy="12" r="8" fill="#5FA37E" stroke="#2F6B4F" stroke-width="2"/>
  <circle cx="9.5" cy="9" r="2.6" fill="#F4F1EA" fill-opacity="0.75"/>
</svg>"""


def main(argv):
    os.makedirs(OUT, exist_ok=True)
    print("wrote", make_askaroo())
    if "--askaroo" in argv:
        return 0
    png_from_file(os.path.join(BRAND, "logo", "yutu-mark.svg"), os.path.join(OUT, "yutu-mark.png"), 256, 256)
    for i in range(FRAMES):
        k = 0.07 + (1 - 0.07) * i / (FRAMES - 1)
        png_from_string(moon_svg(k), os.path.join(OUT, "moon-%d.png" % i), 80, 80)
    png_from_string(BOX, os.path.join(OUT, "box.png"))
    png_from_string(ENTRY, os.path.join(OUT, "entry.png"))
    png_from_string(LOCK, os.path.join(OUT, "lock.png"))
    png_from_string(BULLET, os.path.join(OUT, "bullet.png"))
    print("wrote images to", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
