"""Drawn covers ("peak cards"): karst peaks and a cloud scroll with the title, for a tile with no picture (5.4).

The title seeds the shapes, so one title always gives the same card and two titles never share one. Colours
are the look's colour roles (`model.clean_colors`); the title sits on a plain band of the card's background
in a colour with a contrast of 4.5:1 or more. There is no seal on the card.

The shapes are the wallpaper's: `peak()` and `cloud()` below give the same numbers as `peak()` and `cloud()` in
branding/tools/make_wallpaper.py (that folder is not staged into the image, and those functions return SVG
path text). Here they return path operations that cairo draws straight to a PNG, with no SVG step.

Pure apart from `ensure` (the peaks folder) and `draw_png` (cairo, imported inside it). Nothing runs at
import time but definitions.
"""

import hashlib
import json
import math
import os
import random
import re
import stat
import tempfile
import typing

from . import model

CARD_VERSION = 2                 # part of the file name: a change of drawing gives new files
MIN_SIDE = 16
NAME_LINES = 3                   # a long name takes up to three lines, then ends with an ellipsis
TEXT_MIN = 4.5                   # WCAG contrast for text (5.4: "at least 4.5:1")
MAX_PEAKS_PER_LAYER = 24
FONT = "Inter"
_CARD_NAME = re.compile(r"^[0-9a-f]{64}\.png$")


class PathOp(typing.NamedTuple):
    """One path operation: M (move), L (line), C (cubic, three points), Q (quadratic, two points), Z (close)."""
    op: str
    pts: typing.Tuple[typing.Tuple[float, float], ...] = ()


class CardSpec(typing.NamedTuple):
    """Everything `draw_png` paints, back to front: the background, the peak layers ((colour, ops) each, filled),
    the cloud ((colour, line width, ops), stroked), then the title in `text_color` inside `text_box`."""
    title: str
    w: int
    h: int
    background: str
    layers: typing.Tuple[typing.Tuple[str, typing.Tuple[PathOp, ...]], ...]
    cloud: typing.Tuple[str, float, typing.Tuple[PathOp, ...]]
    text_color: str
    text_box: model.Rect
    name_px: int = model.MIN_TEXT_PX             # the title is never smaller than this; 0 = no title on the card


# ---------------------------------------------------------------- the wallpaper's shapes

def peak(x0, x1, base, h, lean=0.0, rng=None):
    """One tower karst between x0 and x1 standing on `base`, `h` tall. With `rng` the sides, the top and an
    optional shoulder vary, drawing from `rng` in the same order as the wallpaper does."""
    w = x1 - x0
    top = base - h
    xc = (x0 + x1) / 2 + lean * w

    def tower(c1, c2):
        return (PathOp("M", ((x0, base),)), PathOp("C", c1), PathOp("C", c2), PathOp("Z"))

    if rng is None:
        return tower(((x0 + w * 0.22, base - h * 0.80), (xc - w * 0.24, top), (xc, top)),
                     ((xc + w * 0.24, top), (x1 - w * 0.22, base - h * 0.80), (x1, base)))
    a1, a2 = rng.uniform(0.08, 0.30), rng.uniform(0.08, 0.30)
    s1, s2 = rng.uniform(0.62, 0.95), rng.uniform(0.62, 0.95)
    t1, t2 = rng.uniform(0.10, 0.30), rng.uniform(0.10, 0.30)
    kind = rng.random()
    if kind < 0.22:
        side = rng.choice((-1, 1))
        sh = h * rng.uniform(0.45, 0.65)
        if side < 0:
            sx = x0 + w * rng.uniform(0.18, 0.28)
            return (PathOp("M", ((x0, base),)),
                    PathOp("C", ((x0 + w * 0.04, base - sh * 0.7), (sx - w * 0.10, base - sh), (sx, base - sh))),
                    PathOp("C", ((sx + w * 0.08, base - sh), (xc - w * t1 - w * 0.06, top + h * 0.10), (xc, top))),
                    PathOp("C", ((xc + w * t2, top), (x1 - w * a2, base - h * s2), (x1, base))),
                    PathOp("Z"))
        sx = x1 - w * rng.uniform(0.18, 0.28)
        return (PathOp("M", ((x0, base),)),
                PathOp("C", ((x0 + w * a1, base - h * s1), (xc - w * t1, top), (xc, top))),
                PathOp("C", ((xc + w * t2 + w * 0.06, top + h * 0.10), (sx - w * 0.08, base - sh), (sx, base - sh))),
                PathOp("C", ((sx + w * 0.10, base - sh), (x1 - w * 0.04, base - sh * 0.7), (x1, base))),
                PathOp("Z"))
    if kind < 0.40:
        tilt = h * rng.uniform(0.04, 0.10) * rng.choice((-1, 1))
        hw = w * rng.uniform(0.10, 0.16)
        return (PathOp("M", ((x0, base),)),
                PathOp("C", ((x0 + w * a1, base - h * s1), (xc - hw - w * 0.10, top + tilt), (xc - hw, top + tilt))),
                PathOp("C", ((xc - hw / 3, top + tilt * 0.4), (xc + hw / 3, top - tilt * 0.4), (xc + hw, top - tilt))),
                PathOp("C", ((xc + hw + w * 0.10, top - tilt), (x1 - w * a2, base - h * s2), (x1, base))),
                PathOp("Z"))
    return tower(((x0 + w * a1, base - h * s1), (xc - w * t1, top), (xc, top)),
                 ((xc + w * t2, top), (x1 - w * a2, base - h * s2), (x1, base)))


def _curl(cx, cy, r0, ccw, turns=1.6, start=math.pi / 2, steps=60):
    """The points of one cloud curl: a spiral whose radius shrinks to 22% of r0."""
    out = []
    sign = -1 if ccw else 1
    for i in range(steps + 1):
        t = i / steps
        a = start + sign * t * turns * 2 * math.pi
        r = r0 * (1 - 0.78 * t)
        out.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return out


def cloud(x, y, s, flip=False):
    """A cloud scroll at (x, y), scale s: a long tail, a big curl on the line, a small curl and an upturned end.
    `flip` mirrors it left to right. Lines only (to be stroked)."""
    k = -1 if flip else 1

    def at(px, py):
        return (x + k * px * s, y + py * s)

    def polyline(points):
        pts = [at(px, py) for px, py in points]
        return [PathOp("M", (pts[0],))] + [PathOp("L", (p,)) for p in pts[1:]]

    ops = [PathOp("M", (at(-420, 0),)), PathOp("C", (at(-200, 0), at(-40, 0), at(0, 0)))]
    ops += polyline(_curl(0, -60, 60, ccw=True))
    joint = at(150, 0)
    ops += [PathOp("M", (at(0, 0),)), PathOp("L", (joint,))]
    ops += polyline(_curl(150, -36, 36, ccw=False))
    end = at(300, 0)
    ops += [PathOp("M", (joint,)), PathOp("Q", (at(230, 0), (end[0], end[1] - 18 * s)))]
    return tuple(ops)


# ---------------------------------------------------------------- colour

def _rgb(hex_color):
    return tuple(int(hex_color[i:i + 2], 16) for i in (1, 3, 5))


def _luminance(hex_color):
    def lin(c):
        c = c / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(c) for c in _rgb(hex_color))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    """The WCAG 2.x contrast ratio of two "#RRGGBB" colours, 1.0 to 21.0."""
    la, lb = _luminance(a), _luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def _mix(a, b, t):
    ca, cb = _rgb(a), _rgb(b)
    return "#%02X%02X%02X" % tuple(int(round(x + (y - x) * t)) for x, y in zip(ca, cb))


def _text_color(colors, back):
    """The look's text colour, else its muted colour, else black or white, whichever reads at 4.5:1 on `back`."""
    for role in ("text", "muted"):
        if contrast(colors[role], back) >= TEXT_MIN:
            return colors[role]
    return "#000000" if contrast("#000000", back) >= contrast("#FFFFFF", back) else "#FFFFFF"


# ---------------------------------------------------------------- the card

def seed(title):
    """The number that seeds a card's shapes: the SHA-256 of the cleaned title, as a whole number."""
    text = model.clean_title(title)
    return int.from_bytes(hashlib.sha256(text.encode("utf-8")).digest(), "big")


def _side(value, name):
    if isinstance(value, bool) or not isinstance(value, int) or not MIN_SIDE <= value <= model.MAX_COVER_SIDE:
        raise ValueError("%s must be a whole number from %d to %d" % (name, MIN_SIDE, model.MAX_COVER_SIDE))
    return value


def _layer(rng, w, base, sky, hmin, hmax, wmin, wmax):
    ops = []
    x = -w * rng.uniform(0.02, 0.12)
    for _ in range(MAX_PEAKS_PER_LAYER):
        if x >= w * 1.02:
            break
        pw = w * rng.uniform(wmin, wmax)
        ph = sky * rng.uniform(hmin, hmax)
        if rng.random() < 0.18:
            ph = min(ph * 1.3, sky * 0.86)          # the odd tall tower
        ops.extend(peak(x, x + pw, base, ph, rng.uniform(-0.08, 0.08), rng))
        x += pw * rng.uniform(0.55, 1.0)
    return tuple(ops)


def spec(title, colors, w, h):
    """The card for `title` at w x h in the colours `colors` (look-colors.json roles; anything missing or bad
    takes the default). Pure. Raises ValueError for a side that is not a whole number from 16 to 4096."""
    w, h = _side(w, "width"), _side(h, "height")
    text = model.clean_title(title)
    c = model.clean_colors(colors)
    rng = random.Random(seed(text))
    back = c["canvas"]
    pad = max(2, int(round(min(w, h) * 0.06)))
    band = max(8, int(round(h * (0.26 if h >= w else 0.32))))
    sky = h - band                                   # peaks stand on the band; the title sits in it
    box = model.Rect(pad, sky + pad // 2, max(1, w - 2 * pad), max(1, band - pad))
    layers = (
        (_mix(back, c["primary"], 0.24), _layer(rng, w, sky, sky, 0.40, 0.70, 0.22, 0.40)),
        (_mix(back, c["primary"], 0.40), _layer(rng, w, sky, sky, 0.26, 0.52, 0.26, 0.46)),
        (_mix(back, c["primary"], 0.58), _layer(rng, w, sky, sky, 0.10, 0.32, 0.34, 0.60)),
    )
    s = w / 720.0 * rng.uniform(0.55, 0.80)
    flip = rng.random() < 0.5
    left, right = (300 * s, 420 * s) if flip else (420 * s, 300 * s)
    lo, hi = left, w - right
    cx = rng.uniform(lo, hi) if lo < hi else w / 2.0
    cy = max(124 * s, sky * rng.uniform(0.10, 0.26))
    scroll = (_mix(back, c["primary"], 0.50), max(1.5, 9.0 * s), cloud(cx, cy, s, flip))
    return CardSpec(text, w, h, back, layers, scroll, _text_color(c, back), box)


def card_path(title, colors, w, h, environ=None, name_px=model.MIN_TEXT_PX):
    """peaks_dir/<sha256 of the title, the colours, the sizes and the card version>.png"""
    c = model.clean_colors(colors)
    key = json.dumps([CARD_VERSION, model.clean_title(title), [c[r] for r in model.COLOR_ROLES], int(w), int(h),
                      int(name_px)],
                     ensure_ascii=True, separators=(",", ":"))
    return os.path.join(model.peaks_dir(environ), hashlib.sha256(key.encode("ascii")).hexdigest() + ".png")


def _safe_dir(path):
    """Make the peaks folder (owner only) when missing; False when it cannot be made, is a link or is not a
    folder."""
    try:
        os.makedirs(path, mode=0o700, exist_ok=True)
        st = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISDIR(st.st_mode)


def _regular(path):
    try:
        return stat.S_ISREG(os.lstat(path).st_mode)
    except OSError:
        return False


def prune(folder, keep=model.MAX_PEAK_CARDS):
    """Delete the oldest cards past `keep`, and temp files left by a crash. Only card-named regular files."""
    cards = []
    try:
        names = os.listdir(folder)
    except OSError:
        return 0
    for name in names:
        full = os.path.join(folder, name)
        try:
            st = os.lstat(full)
        except OSError:
            continue
        if not stat.S_ISREG(st.st_mode):
            continue
        if _CARD_NAME.match(name):
            cards.append((st.st_mtime, name))
        elif name.startswith(".card-") and name.endswith(".tmp"):
            try:
                os.unlink(full)
            except OSError:
                pass
    cards.sort()
    gone = 0
    for _, name in cards[:max(0, len(cards) - keep)]:
        try:
            os.unlink(os.path.join(folder, name))
            gone += 1
        except OSError:
            pass
    return gone


def ensure(title, colors, w, h, environ=None, draw=None, name_px=model.MIN_TEXT_PX):
    """The path of the card's PNG, drawing it first when it is not there yet (atomic: a temp file in the peaks
    folder, then os.replace), then pruning the folder to MAX_PEAK_CARDS. None when it cannot be drawn or
    written (no cairo, no room, a bad folder, a bad size). `name_px`: see CardSpec."""
    try:
        path = card_path(title, colors, w, h, environ, name_px)
        if _regular(path):
            return path
        card = spec(title, colors, w, h)._replace(name_px=int(name_px))
    except (ValueError, TypeError):
        return None
    folder = os.path.dirname(path)
    if os.path.islink(path) or not _safe_dir(folder):
        return None
    draw = draw or draw_png
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(prefix=".card-", suffix=".tmp", dir=folder)
        os.close(fd)
        draw(card, tmp)
        with open(tmp, "rb") as fh:
            os.fsync(fh.fileno())
        os.replace(tmp, path)
        tmp = None
    except Exception:            # cairo missing or failing is the same as no card: the caller shows the plate
        return None
    finally:
        if tmp is not None:
            try:
                os.unlink(tmp)
            except OSError:
                pass
    prune(folder)
    return path


# ---------------------------------------------------------------- drawing (cairo, only here)

def _trace(cr, ops):
    for op in ops:
        if op.op == "M":
            cr.move_to(*op.pts[0])
        elif op.op == "L":
            cr.line_to(*op.pts[0])
        elif op.op == "C":
            (x1, y1), (x2, y2), (x3, y3) = op.pts
            cr.curve_to(x1, y1, x2, y2, x3, y3)
        elif op.op == "Q":
            (qx, qy), (x3, y3) = op.pts
            x0, y0 = cr.get_current_point()
            cr.curve_to(x0 + 2.0 / 3 * (qx - x0), y0 + 2.0 / 3 * (qy - y0),
                        x3 + 2.0 / 3 * (qx - x3), y3 + 2.0 / 3 * (qy - y3), x3, y3)
        elif op.op == "Z":
            cr.close_path()


def _set(cr, hex_color, alpha=1.0):
    r, g, b = _rgb(hex_color)
    cr.set_source_rgba(r / 255.0, g / 255.0, b / 255.0, alpha)


def _wrap(cr, words, width, max_lines):
    """Lines of at most `width`; None when the words need more than `max_lines` lines or one word is too wide."""
    lines, line = [], ""
    for word in words:
        trial = (line + " " + word) if line else word
        if cr.text_extents(trial).x_advance <= width:
            line = trial
            continue
        if not line or cr.text_extents(word).x_advance > width:
            return None
        lines.append(line)
        line = word
    if line:
        lines.append(line)
    return lines if len(lines) <= max_lines else None


def _cut(cr, words, width, max_lines):
    """The same words in at most `max_lines` lines, the last one ending with an ellipsis."""
    lines, rest = [], list(words)
    while rest and len(lines) < max_lines - 1:
        n = 0
        while n < len(rest) and cr.text_extents(" ".join(rest[:n + 1])).x_advance <= width:
            n += 1
        if not n:                                  # one word wider than the card ends the name
            break
        lines.append(" ".join(rest[:n]))
        rest = rest[n:]
    text = " ".join(rest)
    if text and cr.text_extents(text).x_advance > width:
        while text and cr.text_extents(text.rstrip() + "\u2026").x_advance > width:
            text = text[:-1]
        text = text.rstrip() + "\u2026"
    return lines + [text] if text else lines


def _title_lines(cr, words, box, floor):
    """(size, lines) for the title: as large as it fits, never under `floor`; there it is cut."""
    size = max(float(floor), box.h * 0.40)
    while True:
        cr.set_font_size(size)
        lines = _wrap(cr, words, box.w, NAME_LINES)
        if lines and len(lines) * size * 1.2 <= box.h:
            return size, lines
        if size <= floor:
            break
        size = max(float(floor), size - 1.0)
    return size, _cut(cr, words, box.w, max(1, min(NAME_LINES, int(box.h / (size * 1.2)))))


def paint(cr, card):
    """Paint `card` on the cairo context `cr` (0,0 at the card's top left, one unit a pixel)."""
    import cairo
    _set(cr, card.background)
    cr.rectangle(0, 0, card.w, card.h)
    cr.fill()
    box = card.text_box
    cr.save()
    cr.rectangle(0, 0, card.w, box.y)              # the peaks never reach into the title band
    cr.clip()
    color, width, ops = card.cloud
    _set(cr, color)
    cr.set_line_width(width)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    _trace(cr, ops)
    cr.stroke()
    for color, ops in card.layers:
        _set(cr, color)
        _trace(cr, ops)
        cr.fill()
    cr.restore()
    words = card.title.split()
    if not words or card.name_px <= 0:
        return
    cr.select_font_face(FONT, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    size, lines = _title_lines(cr, words, box, card.name_px)
    _set(cr, card.text_color)
    line_h = size * 1.2
    y = box.y + (box.h - line_h * len(lines)) / 2.0 + size
    for line in lines:
        ext = cr.text_extents(line)
        cr.move_to(box.x + (box.w - ext.x_advance) / 2.0, y)
        cr.show_text(line)
        y += line_h


def draw_png(spec, path):
    """Draw the CardSpec `spec` to a PNG file at `path` with cairo (imported here, so the module needs no cairo)."""
    import cairo
    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, spec.w, spec.h)
    cr = cairo.Context(surface)
    paint(cr, spec)
    surface.flush()
    surface.write_to_png(path)
    surface.finish()
