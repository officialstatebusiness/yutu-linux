#!/usr/bin/env python3
"""Plymouth layout mock-ups for renders/ (not screenshots of real Plymouth).

Places the theme PNGs the way plymouth/yutu/yutu.script does: the rabbit mark in the middle, the
progress moon (or the password box) under it, and Askaroo in the bottom-right corner at 0.9
opacity. Plain python3, nothing to install (uses the PNG kit in make_plymouth_assets.py).
Text drawn by Plymouth at boot (prompt, Caps Lock, keyboard layout) is not mocked up.

Usage: make_plymouth_preview.py THEME_DIR OUT.png WIDTH HEIGHT [pw]
"""
import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import make_plymouth_assets as kit  # noqa: E402

NIGHT_INK = (0x0E, 0x14, 0x20)


def layout(W, H, pw, sizes):
    """Where each image goes, as (name, x, y, size or None, opacity); same maths as yutu.script."""
    scale = min(1.0, H / 900.0)
    out = []
    ls = int(256 * scale)
    lx, ly = W / 2 - ls / 2, H * 0.42 - ls / 2
    out.append(("yutu-mark.png", lx, ly, ls, 1.0))
    ms = int(80 * scale)
    if not pw:
        out.append(("moon-9.png", W / 2 - ms / 2, ly + ls + 40 * scale, ms, 1.0))
    a = int(kit.ASKAROO_SIZE * scale)
    out.append(("askaroo.png", W - a - 32 * scale, H - a - 24 * scale, a, 0.9))
    if pw:
        bw, bh = sizes["box.png"]
        bx, by = W / 2 - bw / 2, ly + ls + 28 * scale
        out.append(("box.png", bx, by, None, 1.0))
        lw, lh = sizes["lock.png"]
        ew, eh = sizes["entry.png"]
        rw = lw + 12 + ew
        mid = by + bh * 0.64
        lx2 = bx + bw / 2 - rw / 2
        out.append(("lock.png", lx2, mid - lh / 2, None, 1.0))
        ex, ey = lx2 + lw + 12, mid - eh / 2
        out.append(("entry.png", ex, ey, None, 1.0))
        for i in range(6):
            out.append(("bullet.png", ex + 8 + i * 24, ey + eh / 2 - 12, None, 1.0))
    return out


def render(theme, out, W, H, pw=False):
    names = ("box.png", "lock.png", "entry.png")
    sizes = {n: kit.png_size(os.path.join(theme, n)) for n in names}
    canvas = kit.solid(W, H, NIGHT_INK)
    cache = {}
    for name, x, y, size, op in layout(W, H, pw, sizes):
        img = cache.get((name, size))
        if img is None:
            img = kit.read_png(os.path.join(theme, name))
            if size and (img[0], img[1]) != (size, size):
                img = kit.scale(img, size, size)
            cache[(name, size)] = img
        kit.place(canvas, img, x, y, op)
    kit.write_png(out, *canvas)
    return out


if __name__ == "__main__":
    if len(sys.argv) < 5:
        sys.exit(__doc__)
    render(sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), len(sys.argv) > 5)
    print("wrote", sys.argv[2])
