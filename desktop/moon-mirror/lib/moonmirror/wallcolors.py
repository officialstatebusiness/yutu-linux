"""Colours from the wallpaper (feature list, 28 Dec 2026, item 6; docs/ROADMAP.md "Extra
features", stage A).

    moonmirror colors-from-wallpaper [FILE] [--light|--dark] [--apply]

Reads the wallpaper picture (or FILE), finds its main colours and turns them into the eight look colours. Without
--apply it only prints them: nothing changes until the owner asks. Every colour is checked against the same
contrast rules the rest of Moon Mirror uses (tokens.TEXT_MIN for text, tokens.MARK_MIN for marks), so a busy or
pale wallpaper can never give unreadable text.

palette(pixels, dark=None) is plain Python and is what the tests check; read_pixels() needs GdkPixbuf (on the
image) and is only imported when a file is read.
"""

import colorsys

from . import tokens as T

KEYS = ("background", "surface", "text", "muted", "accent", "accent2", "accent3", "urgent")
DARK_BASE, LIGHT_BASE = "#0E1016", "#F6F3EE"
URGENT = "#D8453B"          # cinnabar, nudged until it reads on the background
SAMPLE = 64                 # the picture is scaled to at most 64 x 64 before counting
MIN_HUE_GAP = 40.0          # degrees between two accents, so they are not three shades of one colour


def _hsv(h):
    r, g, b = T.rgb(h)
    return colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)


def _bucket(r, g, b):
    """16 levels a channel: close colours count together. The bucket's middle is what is kept."""
    return T.to_hex(*((c // 16) * 16 + 8 for c in (r, g, b)))


def count_colors(pixels):
    """{#RRGGBB: count} from (r, g, b) or (r, g, b, a) tuples; see-through pixels (a < 128) are skipped."""
    counts = {}
    for p in pixels:
        if len(p) > 3 and p[3] < 128:
            continue
        k = _bucket(p[0], p[1], p[2])
        counts[k] = counts.get(k, 0) + 1
    return counts


def _hue_gap(a, b):
    d = abs(a - b) * 360.0
    return min(d, 360.0 - d)


def pick_accents(counts, n=3):
    """The n colours that are both common and colourful, at least MIN_HUE_GAP apart. Grey pictures get
    fewer (or none); the caller fills the rest."""
    total = float(sum(counts.values())) or 1.0
    scored = []
    for c, k in counts.items():
        h, s, v = _hsv(c)
        if s < 0.25 or v < 0.2:            # greys, near-black: not an accent
            continue
        scored.append(((k / total) ** 0.5 * s * v, c, h))
    scored.sort(reverse=True)
    out = []
    for _, c, h in scored:
        if all(_hue_gap(h, _hsv(o)[0]) >= MIN_HUE_GAP for o in out):
            out.append(c)
        if len(out) == n:
            break
    return out


def _rotate(h, degrees):
    hh, s, v = _hsv(h)
    r, g, b = colorsys.hsv_to_rgb((hh + degrees / 360.0) % 1.0, max(s, 0.45), max(v, 0.7))
    return T.to_hex(r * 255, g * 255, b * 255)


def palette(pixels, dark=None):
    """The eight look colours (KEYS) for these pixels. dark: True/False, or None to follow the picture."""
    counts = count_colors(pixels)
    if not counts:
        raise ValueError("the picture has no visible pixels")
    total = float(sum(counts.values()))
    avg = T.to_hex(*(sum(T.rgb(c)[i] * k for c, k in counts.items()) / total for i in range(3)))
    if dark is None:
        dark = T.is_dark(avg)
    main = max(counts, key=counts.get)
    background = T.mix(main, DARK_BASE if dark else LIGHT_BASE, 0.85)   # a hint of the picture, mostly calm
    accents = pick_accents(counts)
    if not accents:
        accents = ["#4FA3A5"]                          # a grey picture: Yutu's jade
    while len(accents) < 3:
        accents.append(_rotate(accents[0], 120 * len(accents)))
    accents = [T.ensure_contrast(a, background, T.MARK_MIN) for a in accents]
    text = T.ensure_contrast(T.mix(background, T.WHITE if dark else T.BLACK, 0.9), background, 7.0)
    muted = T.ensure_contrast(T.mix(text, background, 0.4), background, T.TEXT_MIN)
    surface = T.mix(background, accents[0], 0.3)
    surface = T.ensure_contrast(surface, text, T.TEXT_MIN) if T.contrast(text, surface) < T.TEXT_MIN else surface
    urgent = T.ensure_contrast(URGENT, background, T.MARK_MIN)
    return {"background": background, "surface": surface, "text": text, "muted": muted,
            "accent": accents[0], "accent2": accents[1], "accent3": accents[2], "urgent": urgent}


def read_pixels(path):
    """(r, g, b, a) tuples of the picture at `path`, scaled down to SAMPLE. Pictures and the first frame of a
    GIF; OSError when it cannot be read."""
    import gi
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf, GLib
    try:
        pb = GdkPixbuf.Pixbuf.new_from_file(path)
    except GLib.Error as e:
        raise OSError("cannot read %s: %s" % (path, e.message))
    w, h = pb.get_width(), pb.get_height()
    scale = min(1.0, SAMPLE / float(max(w, h)))
    if scale < 1.0:
        pb = pb.scale_simple(max(1, int(w * scale)), max(1, int(h * scale)), GdkPixbuf.InterpType.BILINEAR)
    data, n, stride = pb.get_pixels(), pb.get_n_channels(), pb.get_rowstride()
    out = []
    for y in range(pb.get_height()):
        row = y * stride
        for x in range(pb.get_width()):
            i = row + x * n
            out.append(tuple(data[i:i + n]) if n == 4 else tuple(data[i:i + 3]) + (255,))
    return out


def main(words, look, update, apply_now, out=print, reader=read_pixels):
    """`moonmirror colors-from-wallpaper`. look: the current look; update({key: value}) saves flat keys; apply_now() applies."""
    flags = [w for w in words if w.startswith("--")]
    files = [w for w in words if not w.startswith("--")]
    bad = [f for f in flags if f not in ("--apply", "--light", "--dark")]
    if bad or len(files) > 1 or ("--light" in flags and "--dark" in flags):
        out("usage: moonmirror colors-from-wallpaper [FILE] [--light|--dark] [--apply]")
        return 2
    if files:
        path = files[0]
    else:
        kind = (look.get("wallpaper") or {}).get("kind", "image")
        if kind not in ("image", "gif"):
            out("The wallpaper is a %s, not a picture. Name a picture: "
                "moonmirror colors-from-wallpaper FILE" % kind)
            return 1
        path = (look.get("wallpaper") or {}).get("file", "")
    dark = True if "--dark" in flags else False if "--light" in flags else None
    try:
        colors = palette(reader(path), dark)
    except (OSError, ValueError) as e:
        out("No colours from %s: %s" % (path, e))
        return 1
    for k in KEYS:
        out("colors.%-11s %s" % (k, colors[k]))
    if "--apply" not in flags:
        out("Nothing changed. Add --apply to use these colours.")
        return 0
    old = look.get("colors") or {}
    update({"colors." + k: colors[k] for k in KEYS})
    apply_now()
    out("Colours applied. The ones before, to put back with moonmirror set:")
    out("  " + " ".join("colors.%s %s" % (k, old[k]) for k in KEYS if k in old))
    return 0
