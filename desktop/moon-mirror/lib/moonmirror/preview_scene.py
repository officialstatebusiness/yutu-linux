"""The settings window's live preview, as plain data.

scene(look, width, height) turns a look into a short list of drawing steps for a miniature desktop: the
wallpaper (the real picture when there is one), the bar with its real items, two windows with the look's
corners, borders, shadows and see-through, Yutu's dock (solid, always at the bottom), desktop widgets, the
camera eye when a camera feature is switched on, and the screen effects. Every colour comes from the design tokens (tokens.roles), so the
preview shows what the token contrast guard really produces, not the raw look keys.

paint(cr, ops, cairo) draws the steps with any cairo context (the settings window's DrawingArea), and
to_svg(ops) writes the same steps as SVG (tests, and to look at a preview without a desktop). Neither keeps
any state: a redraw costs one pass over about a hundred steps, and nothing runs while the window is still.

Steps are tuples, all coordinates already in output pixels:
    ("rect", x, y, w, h, radius, power, paint, alpha)        filled rounded rect (power 2 = circle corners)
    ("stroke", x, y, w, h, radius, power, paint, alpha, width)
    ("circle", cx, cy, r, paint, alpha)
    ("text", x, y, text, size, colour, alpha, font, weight)  x, y = left end of the baseline
    ("image", x, y, w, h, path)                               the wallpaper picture, cover-fitted
    ("clip", x, y, w, h, radius)                              clip everything after it
paint is "#RRGGBB" or ("linear", x0, y0, x1, y1, [(offset, "#RRGGBB", alpha), ...]).
"""

import math
import os

from . import barstyles as BS
from . import look as L
from . import tokens as T

SCREEN_W, SCREEN_H = 1920, 1080      # the desktop the miniature stands for
SEAL = "玉兔"
CLOCK = "12:30"
MIN_TEXT = 5                          # text smaller than this (output px) is drawn as a bar instead
ROOMS = ("yutu", "workspaces", "window", "clock", "spacer")
# Bar items drawn as one glyph (tokens.ICONS where it has one; the rest are plain geometric text glyphs).
GLYPHS = {
    "audio": T.ICONS["audio"], "network": T.ICONS["wifi"][2], "battery": T.ICONS["battery"][5],
    "power": T.ICONS["power"]["default"], "moonphase": "◐", "tray": T.ICONS["dot"], "cpu": "▤",
    "memory": "▥", "temperature": "°", "gpu": "▦", "media": "▶", "gamemode": "◆", "askaroo": "◎",
    "quick": T.ICONS["quick"], "gaze": "◉",
}
EYE = "◉"
# Yutu's dock in screen px, from its own CSS (yutudock/style.py, app.py): the shelf's side and top padding, what one
# app takes beyond its icon, the space between apps, the thin line with its margins, and the gap under the shelf.
DOCK_ICON, DOCK_PAD_X, DOCK_PAD_Y, DOCK_CELL_PAD, DOCK_GAP, DOCK_SEP = 56, 10, 10, 16, 4, 17
DOCK_THICK, DOCK_MARGIN, DOCK_RADIUS, DOCK_APPS_MAX = 28, 8, 22, 10
WORKSPACE_GLYPHS = {"numbers": "1234", "tea": "茶龙井乌", "moons": "○◔◑◕"}


def _f(v, default):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else default


def _get(look, key):
    v = L.get_key(look, key, None)
    return L.SCHEMA[key][0] if v is None else v


def wallpaper_picture(look, exists=os.path.isfile):
    """The picture file to show behind the miniature, or None (then the look's colours are drawn)."""
    if _get(look, "wallpaper.kind") != "image":
        return None
    path = _get(look, "wallpaper.file")
    try:
        return path if path and exists(path) else None
    except (OSError, ValueError):
        return None


def _fit(w, h, out_w, out_h):
    """The 16:9 screen placed in the middle of the output area: (x, y, k)."""
    k = min(out_w / float(w), out_h / float(h))
    return (out_w - w * k) / 2.0, (out_h - h * k) / 2.0, k


class _Scene(object):
    def __init__(self, ox, oy, k):
        self.ox, self.oy, self.k, self.ops = ox, oy, k, []

    def X(self, x):
        return self.ox + x * self.k

    def Y(self, y):
        return self.oy + y * self.k

    def rect(self, x, y, w, h, radius, paint, alpha=1.0, power=2.0):
        if w <= 0 or h <= 0:
            return
        self.ops.append(("rect", self.X(x), self.Y(y), w * self.k, h * self.k, radius * self.k, power,
                         paint, alpha))

    def stroke(self, x, y, w, h, radius, paint, alpha, width, power=2.0):
        if w <= 0 or h <= 0 or width <= 0:
            return
        self.ops.append(("stroke", self.X(x), self.Y(y), w * self.k, h * self.k, radius * self.k, power,
                         paint, alpha, max(0.75, width * self.k)))

    def circle(self, cx, cy, r, paint, alpha=1.0):
        self.ops.append(("circle", self.X(cx), self.Y(cy), r * self.k, paint, alpha))

    def text(self, x, y, text, size, colour, alpha=1.0, font="sans-serif", weight=400, bar_w=None):
        """Real text when it is big enough to read in the miniature, else a soft bar of the same width."""
        px = size * self.k
        if px >= MIN_TEXT:
            self.ops.append(("text", self.X(x), self.Y(y), text, px, colour, alpha, font, weight))
        else:
            w = bar_w if bar_w is not None else size * 0.6 * len(text)
            self.rect(x, y - size * 0.7, w, size * 0.6, size * 0.3, colour, alpha * 0.8)

    def lin(self, x0, y0, x1, y1, stops):
        return ("linear", self.X(x0), self.Y(y0), self.X(x1), self.Y(y1), stops)


def _wallpaper(s, look, eff, r, picture):
    kind = _get(look, "wallpaper.kind")
    if picture:
        s.rect(0, 0, SCREEN_W, SCREEN_H, 0, r["canvas"])          # shows if the picture cannot be read
        s.ops.append(("image", s.X(0), s.Y(0), SCREEN_W * s.k, SCREEN_H * s.k, picture))
        return
    if kind == "color":
        s.rect(0, 0, SCREEN_W, SCREEN_H, 0, r["canvas"])
        return
    # Shader, video, GIF or a picture that is not on this computer: the look's own colours, as a calm sky
    # with a moon (it cannot run the real art here).
    s.rect(0, 0, SCREEN_W, SCREEN_H, 0, s.lin(0, 0, SCREEN_W * 0.4, SCREEN_H, [
        (0.0, T.mix(r["canvas"], r["primary"], 0.28), 1.0),
        (0.55, r["canvas"], 1.0),
        (1.0, T.mix(r["canvas"], r["secondary"], 0.22), 1.0)]))
    s.circle(SCREEN_W * 0.78, SCREEN_H * 0.26, 92, r["highlight"], 0.55)
    s.circle(SCREEN_W * 0.78 - 22, SCREEN_H * 0.26 - 14, 80, T.mix(r["canvas"], r["primary"], 0.28), 0.35)


def _bar_items(eff):
    bar = eff["bar"]
    eye = None
    try:
        from . import gaze as GZ
        eye = GZ.indicator_place(eff)
    except Exception:  # noqa: BLE001 - the preview never fails because of the camera code
        eye = None
    right = list(bar["right"])
    if eye == "bar":
        right = ["gaze"] + [m for m in right if m != "gaze"]
    else:
        right = [m for m in right if m != "gaze"]
    return list(bar["left"]), list(bar["center"]), right, eye


def _item_width(item, eff, size):
    ws = eff["bar"]["workspace_style"]
    if item == "yutu":
        return size * 2.6
    if item == "workspaces":
        return size * (4.6 if ws == "dots" else 5.4)
    if item == "clock":
        return size * 3.0
    if item == "window":
        return size * 5.0
    if item == "spacer":
        return size
    return size * 1.3


def _draw_item(s, item, x, cy, size, eff, r, tok, horizontal=True):
    """One bar item at (x, centre y); returns its width (or height on a side bar)."""
    w = _item_width(item, eff, size) if horizontal else size * 1.6
    font_ui, font_title = tok["fonts"]["ui"], tok["fonts"]["title"]
    if item == "yutu":
        chip_h = size * 1.6
        cw = w if horizontal else size * 1.6
        s.rect(x, cy - chip_h / 2, cw, chip_h, tok["radius"]["control"] * 0.8, r["highlight"])
        if horizontal:
            s.text(x + size * 0.3, cy + size * 0.38, SEAL, size, r["on_highlight"], 1.0, font_title)
    elif item == "workspaces":
        style = eff["bar"]["workspace_style"]
        if style == "dots":
            d = size * 0.42
            px = x
            for i in range(4):
                if i == 0:
                    s.rect(px, cy - d, d * 3.2, d * 2, d, r["primary"])
                    px += d * 3.2 + d
                else:
                    s.circle(px + d, cy, d * 0.8, r["muted"], 0.8)
                    px += d * 2.6
        else:
            chars = WORKSPACE_GLYPHS.get(style, "1234")
            for i, ch in enumerate(chars):
                colour = r["text"] if i == 0 else r["muted"]
                if horizontal:
                    s.text(x + i * size * 1.3, cy + size * 0.38, ch, size, colour, 1.0 if i == 0 else 0.8, font_ui)
                else:
                    s.text(x, cy + size * 0.38 + i * size * 1.4, ch, size, colour, 1.0, font_ui)
            if not horizontal:
                w = size * 1.4 * len(chars)
    elif item == "clock":
        s.text(x, cy + size * 0.38, CLOCK, size, r["text"], 1.0, font_ui, 500, bar_w=w * 0.85)
    elif item == "window":
        s.text(x, cy + size * 0.38, "Files", size, r["muted"], 1.0, font_ui, 400, bar_w=w * 0.7)
    elif item == "spacer":
        pass
    else:
        colour = r["primary"] if item == "gaze" else r["text"]
        s.text(x, cy + size * 0.38, GLYPHS.get(item, T.ICONS["dot"]), size, colour, 0.9, font_ui)
    return w


def _bar(s, eff, r, tok):
    """Draws the bar; returns the screen edges it takes (top, bottom, left, right) in screen px."""
    bar = eff["bar"]
    taken = {"top": 0, "bottom": 0, "left": 0, "right": 0}
    if not bar["enabled"]:
        return taken
    geo = BS.base_style(bar["style"])
    pos = bar["position"]
    h = _f(bar["height"], 34)
    margin = 0 if geo == "attached" else max(T.S1, min(T.S8, _f(eff["windows"]["gaps_out"], 14)))
    radius = 0 if geo == "attached" else (h / 2.0 if geo == "pill" else tok["bar_radius"]["card"])
    size = max(8, _f(bar["font_size"], 13))
    horizontal = pos in ("top", "bottom")
    if horizontal:
        rect = (margin, margin if pos == "top" else SCREEN_H - h - margin, SCREEN_W - 2 * margin, h)
    else:
        rect = (margin if pos == "left" else SCREEN_W - h - margin, margin, h, SCREEN_H - 2 * margin)
    x, y, w, hh = rect
    alpha = _f(bar["opacity"], 0.92)
    left, center, right, _eye = _bar_items(eff)
    pad = T.S3
    if geo == "islands" and horizontal:
        # One chip per side, each just wide enough for its items.
        for items, anchor in ((left, "left"), (center, "center"), (right, "right")):
            if not items:
                continue
            width = sum(_item_width(i, eff, size) + T.S2 for i in items) + pad * 2 - T.S2
            ix = x if anchor == "left" else (x + w - width if anchor == "right" else x + (w - width) / 2)
            s.rect(ix, y, width, hh, radius, r["canvas"], alpha)
            s.stroke(ix, y, width, hh, radius, r["primary"], T.ELEVATION[1]["border_alpha"], 1)
    else:
        s.rect(x, y, w, hh, radius, r["canvas"], alpha)
        s.stroke(x, y, w, hh, radius, r["primary"], T.ELEVATION[1]["border_alpha"], 1)
    cy = y + hh / 2.0
    if horizontal:
        px = x + pad
        for item in left:
            px += _draw_item(s, item, px, cy, size, eff, r, tok) + T.S2
        cw = sum(_item_width(i, eff, size) + T.S2 for i in center) - T.S2
        px = x + (w - cw) / 2.0
        for item in center:
            px += _draw_item(s, item, px, cy, size, eff, r, tok) + T.S2
        widths = [_item_width(i, eff, size) for i in right]
        px = x + w - pad - (sum(widths) + T.S2 * max(0, len(right) - 1))
        for item in right:
            px += _draw_item(s, item, px, cy, size, eff, r, tok) + T.S2
    else:
        cx = x + (w - size * 1.2) / 2.0
        py = y + pad + size
        for item in left + center:
            py += _draw_item(s, item, cx, py, size, eff, r, tok, horizontal=False) + T.S2
        py = y + hh - pad - (size * 1.6 + T.S2) * len(right)
        for item in right:
            py += _draw_item(s, item, cx, py + size, size, eff, r, tok, horizontal=False) + T.S2
    taken[pos] = (hh if horizontal else w) + margin
    return taken


def _dock(eff, bar_taken):
    """Where Yutu's dock stands (desktop/full-moon, yutudock/style.py has these sizes): always at the bottom, above a
    bar that is there too. The look given says whether it shows, its icon size and how many apps are kept in it; the
    caller fills in what the dock's own file says."""
    dock = eff["dock"]
    taken = {"top": 0, "bottom": 0, "left": 0, "right": 0}
    if not dock["enabled"]:
        return taken, None
    icon = _f(dock["icon_size"], DOCK_ICON)
    cell = icon + DOCK_CELL_PAD
    n = min(DOCK_APPS_MAX, len(dock["pinned"]))
    length = 2 * DOCK_PAD_X + cell + (DOCK_SEP + n * (cell + DOCK_GAP) if n else 0)
    thick = icon + DOCK_THICK
    y = SCREEN_H - bar_taken["bottom"] - thick - DOCK_MARGIN
    taken["bottom"] = thick + DOCK_MARGIN
    return taken, (((SCREEN_W - length) / 2.0, y, length, thick), n, icon, cell)


def _draw_dock(s, layout, r, tok):
    """The shelf, the app grid button (nine dots), a thin line, then the apps; the first two are open."""
    (x, y, w, h), n, icon, cell = layout
    s.rect(x, y, w, h, DOCK_RADIUS, r["canvas"], 1.0)
    s.stroke(x, y, w, h, DOCK_RADIUS, r["highlight"], 0.45, 1)
    ix, iy = x + DOCK_PAD_X + (cell - icon) / 2.0, y + DOCK_PAD_Y
    for i in range(9):
        s.circle(ix + icon * (0.29 + 0.21 * (i % 3)), iy + icon * (0.29 + 0.21 * (i // 3)), icon * 0.062,
                 r["highlight"])
    if n:
        s.rect(x + DOCK_PAD_X + cell + 10, y + 16, 1, h - 32, 0, r["muted"], 0.3)
    colours = (r["primary"], r["secondary"], r["highlight"], r["primary_strong"])
    for i in range(n):
        ax = ix + cell + DOCK_SEP + i * (cell + DOCK_GAP) + DOCK_GAP
        s.rect(ax, iy, icon, icon, tok["radius"]["control"], colours[i % len(colours)], 0.9)
        if i < 2:
            s.circle(ax + icon / 2.0, iy + icon + 5, 3, r["highlight"] if i == 0 else r["secondary"])


def _window(s, x, y, w, h, eff, r, tok, active):
    win = eff["windows"]
    rad = _f(win["rounding"], 12)
    power = _f(win["rounding_power"], 2.0)
    if win["shadow"]:
        rng = _f(win["shadow_range"], 10)
        shadow = win["shadow_color"]
        base_alpha = int(shadow[7:9], 16) / 255.0 if len(shadow) == 9 else 0.8
        for i, grow in enumerate((rng * 0.25, rng * 0.6, rng)):
            s.rect(x - grow, y - grow + rng * 0.3, w + 2 * grow, h + 2 * grow, rad + grow,
                   shadow[:7], base_alpha * (0.22, 0.14, 0.08)[i], power)
    opacity = _f(win["active_opacity"] if active else win["inactive_opacity"], 1.0)
    s.rect(x, y, w, h, rad, r["canvas"], opacity, power)
    # Header strip and content: a settings-style window (active) and a terminal (inactive).
    head = 46
    font = tok["fonts"]["ui"]
    if active:
        s.rect(x, y, w, head, rad, r["raised"], opacity, power)
        s.rect(x, y + head * 0.5, w, head * 0.5, 0, r["raised"], opacity)
        s.text(x + T.S4, y + head * 0.64, "Appearance", tok["type"]["heading"], r["text"], 1.0, font, 600,
               bar_w=w * 0.25)
        side = w * 0.28
        s.rect(x, y + head, side, h - head, 0, r["raised"], opacity * 0.6)
        for i in range(5):
            ry = y + head + T.S4 + i * 40
            if ry + 28 > y + h - T.S4:
                break
            if i == 1:
                s.rect(x + T.S2, ry - 6, side - T.S4, 34, tok["radius"]["control"], r["primary"], 0.3)
            s.rect(x + T.S4, ry + 4, side * (0.55 - 0.05 * (i % 3)), 10, 5, r["text"] if i == 1 else r["muted"],
                   0.85)
        cx = x + side + T.S6
        cw = w - side - T.S6 * 2
        card_y = y + head + T.S6
        card_h = min(h - head - T.S6 * 2, 260)
        if card_h > 60:
            s.rect(cx, card_y, cw, card_h, tok["radius"]["card"], r["raised"], opacity)
            for i in range(3):
                ly = card_y + T.S4 + i * 56
                if ly + 40 > card_y + card_h:
                    break
                s.rect(cx + T.S4, ly + 8, cw * (0.42 - 0.07 * i), 12, 6, r["text"], 0.85)
                s.rect(cx + T.S4, ly + 28, cw * (0.3 - 0.04 * i), 9, 4, r["muted"], 0.8)
                # A switch on the right, on for the first row (secondary = "on").
                sw_x = cx + cw - T.S4 - 52
                s.rect(sw_x, ly + 10, 52, 28, 14, r["secondary"] if i == 0 else r["overlay"], 1.0)
                s.circle(sw_x + (38 if i == 0 else 14), ly + 24, 10,
                         r["on_secondary"] if i == 0 else r["muted"], 1.0)
            by = card_y + card_h + T.S4
            if by + 40 < y + h - T.S4:
                s.rect(cx + cw - 150, by, 150, 40, tok["radius"]["control"], r["primary_strong"], 1.0)
                s.text(cx + cw - 130, by + 26, "Apply", tok["type"]["body"], r["on_primary_strong"], 1.0, font,
                       500, bar_w=80)
    else:
        line = tok["type"]["body"] * 2.2
        for i in range(min(10, int((h - T.S4 * 2) // line))):
            first = i % 3 == 0            # a prompt line, then output in quiet text
            colour = r["secondary"] if first else r["muted"]
            s.rect(x + T.S4, y + T.S4 + i * line, (w - T.S6 * 2) * (0.25 + 0.4 * ((i * 37) % 10) / 10.0),
                   line * 0.36, 3, colour, 0.8 if first else 0.55)
    dim = _f(win["dim_inactive"], 0.0)
    if not active and dim > 0:
        s.rect(x, y, w, h, rad, "#000000", dim, power)
    bw = _f(win["border_size"], 2)
    if bw > 0:
        if active:
            cols = win["border_colors"] or [r["primary"]]
            ang = math.radians(_f(win["border_angle"], 45))
            dx, dy = math.cos(ang) * w / 2.0, -math.sin(ang) * h / 2.0
            cx0, cy0 = x + w / 2.0, y + h / 2.0
            stops = [(i / float(max(1, len(cols) - 1)), c[:7], 1.0) for i, c in enumerate(cols)]
            paint = s.lin(cx0 - dx, cy0 - dy, cx0 + dx, cy0 + dy, stops) if len(cols) > 1 else cols[0][:7]
            s.stroke(x, y, w, h, rad, paint, 1.0, bw, power)
        else:
            ib = win["inactive_border"]
            s.stroke(x, y, w, h, rad, ib[:7], int(ib[7:9], 16) / 255.0 if len(ib) == 9 else 1.0, bw, power)


def _widgets(s, eff, r, tok, area):
    shown = eff["widgets"]["show"]
    if not shown:
        return
    scale = _f(eff["widgets"]["scale"], 1.0)
    corner = eff["widgets"]["corner"]
    ax, ay, aw, ah = area
    w, h, gap = 220 * scale, 110 * scale, T.S3
    for i, kind in enumerate(shown):
        x = ax + T.S6 if corner.endswith("left") else ax + aw - T.S6 - w
        y = (ay + T.S6 + i * (h + gap)) if corner.startswith("top") else (ay + ah - T.S6 - (i + 1) * h - i * gap)
        s.rect(x, y, w, h, tok["radius"]["card"], r["raised"], 0.85)
        if kind == "clock":
            s.text(x + T.S4, y + h * 0.68, CLOCK, tok["type"]["display_small"] * scale, r["text"], 1.0,
                   tok["fonts"]["ui"], 300, bar_w=w * 0.6)
        elif kind == "moon":
            s.circle(x + w / 2.0, y + h / 2.0, h * 0.3, r["highlight"], 0.9)
        else:
            for j in range(3):
                s.rect(x + T.S4, y + T.S4 + j * 26 * scale, (w - T.S8) * (0.8 - 0.2 * j), 10 * scale, 5,
                       r["secondary"] if (kind == "system" and j == 0) else r["muted"], 0.85)


def _askaroo(s, eff, r, area):
    """Only a small marker for the corner he sits in (he draws himself on the real desktop)."""
    a = eff.get("askaroo", {})
    if not a.get("enabled"):
        return
    ax, ay, aw, ah = area
    size = {"small": 90, "medium": 130, "large": 170, "huge": 220}.get(a.get("size"), 120)
    corner = a.get("corner", "bottom-right")
    x = ax + T.S4 if corner.endswith("left") else ax + aw - T.S4 - size
    y = ay + T.S4 if corner.startswith("top") else ay + ah - T.S4 - size
    s.rect(x, y, size, size, size * 0.3, r["muted"], 0.25 * _f(a.get("opacity"), 1.0))


def _screen_fx(s, eff, r):
    fx = eff.get("screen_fx", {})
    if not fx.get("enabled"):
        return
    warm = _f(fx.get("warm_night"), 0.0)
    if warm > 0:
        s.rect(0, 0, SCREEN_W, SCREEN_H, 0, "#FFB060", 0.22 * warm)
    paper = _f(fx.get("rice_paper"), 0.0)
    if paper > 0:
        s.rect(0, 0, SCREEN_W, SCREEN_H, 0, T.MATERIALS["rice"], 0.12 * paper)
    lines = _f(fx.get("scanlines"), 0.0)
    if lines > 0:
        gap = max(2, _f(fx.get("scanline_gap"), 3)) * 3      # visible at miniature size
        y = 0
        while y < SCREEN_H:
            s.rect(0, y, SCREEN_W, gap / 3.0, 0, "#000000", 0.35 * lines)
            y += gap
    for key in ("ink_vignette", "crt_curve"):
        v = _f(fx.get(key), 0.0)
        if v > 0:
            for i in range(3):
                inset = i * 24
                s.stroke(inset, inset, SCREEN_W - 2 * inset, SCREEN_H - 2 * inset, 40, "#000000",
                         0.25 * v * (3 - i) / 3.0, 48)
    holo = _f(fx.get("holo"), 0.0)
    if holo > 0:
        s.rect(0, 0, SCREEN_W, SCREEN_H, 0, s.lin(0, 0, SCREEN_W, SCREEN_H, [
            (0.0, r["primary"], 0.0), (0.5, r["secondary"], 0.25 * holo), (1.0, r["highlight"], 0.0)]))
    glow = _f(fx.get("edge_glow"), 0.0)
    if glow > 0:
        width = _f(fx.get("edge_glow_width"), 14)
        s.stroke(width / 2.0, width / 2.0, SCREEN_W - width, SCREEN_H - width, 0, r["primary"], 0.7 * glow, width)


def scene(look, width, height, game=False, picture_exists=os.path.isfile):
    """Drawing steps for `look` (a full, cleaned look) in a width x height area. game=True shows it the way
    game mode leaves it (render.effective)."""
    from . import render as R
    if not isinstance(look, dict) or "performance" not in look:
        look = L.clean(look)
    eff = R.effective(look, game)
    tok = T.build(eff)
    r = tok["roles"]
    ox, oy, k = _fit(SCREEN_W, SCREEN_H, max(1, width), max(1, height))
    s = _Scene(ox, oy, k)
    s.ops.append(("clip", ox, oy, SCREEN_W * k, SCREEN_H * k, T.S2))
    _wallpaper(s, look, eff, r, wallpaper_picture(look, picture_exists))
    taken = _bar(s, eff, r, tok)
    dock_taken, dock_layout = _dock(eff, taken)
    edges = {side: taken[side] + dock_taken[side] for side in taken}
    gaps_out = _f(eff["windows"]["gaps_out"], 14)
    gaps_in = _f(eff["windows"]["gaps_in"], 6)
    ax, ay = edges["left"] + gaps_out, edges["top"] + gaps_out
    aw = SCREEN_W - edges["left"] - edges["right"] - 2 * gaps_out
    ah = SCREEN_H - edges["top"] - edges["bottom"] - 2 * gaps_out
    area = (ax, ay, aw, ah)
    _widgets(s, eff, r, tok, area)
    if aw > 80 and ah > 80:
        # Two tiled windows with the lower right quarter left open, so the wallpaper, widgets in the lower
        # corners and Askaroo's corner stay visible in the miniature.
        left_w = (aw - gaps_in) * 0.56
        _window(s, ax, ay, left_w, ah, eff, r, tok, True)
        _window(s, ax + left_w + gaps_in, ay, aw - left_w - gaps_in, (ah - gaps_in) * 0.55, eff, r, tok, False)
    if dock_layout:
        _draw_dock(s, dock_layout, r, tok)
    _askaroo(s, eff, r, area)
    _screen_fx(s, eff, r)
    return s.ops


def corner_scene(rounding, power, size, roles):
    """A single window corner, big, for the corner rows: steps for a size x size square."""
    k = size / 120.0
    rad = max(0, min(40, rounding)) * k * 2.2
    pad = size * 0.12
    return [("rect", pad, pad, size * 1.6, size * 1.6, rad, power, roles["raised"], 1.0),
            ("stroke", pad, pad, size * 1.6, size * 1.6, rad, power, roles["primary"], 1.0, max(1.5, 2 * k))]


# ---------------------------------------------------------------- shapes

def corner_points(cx, cy, r, power, start_deg, steps=10):
    """Points of one superellipse corner (|x|^p + |y|^p = r^p) around centre (cx, cy), a quarter turn from
    start_deg. power 2 = a circle (Hyprland's rounding_power uses the same curve)."""
    pts = []
    e = 2.0 / max(1.0, power)
    for i in range(steps + 1):
        t = math.radians(start_deg + 90.0 * i / steps)
        c, s_ = math.cos(t), math.sin(t)
        pts.append((cx + r * math.copysign(abs(c) ** e, c), cy + r * math.copysign(abs(s_) ** e, s_)))
    return pts


def outline(x, y, w, h, r, power=2.0):
    """The rounded-rect outline as points (clockwise from the top-right corner)."""
    r = max(0.0, min(r, w / 2.0, h / 2.0))
    if r <= 0:
        return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
    pts = []
    pts += corner_points(x + w - r, y + r, r, power, -90)
    pts += corner_points(x + w - r, y + h - r, r, power, 0)
    pts += corner_points(x + r, y + h - r, r, power, 90)
    pts += corner_points(x + r, y + r, r, power, 180)
    return pts


# ---------------------------------------------------------------- cairo

def _rgb(h):
    return tuple(c / 255.0 for c in T.rgb(h))


def _set_paint(cr, cairo, paint, alpha):
    if isinstance(paint, tuple) and paint and paint[0] == "linear":
        _, x0, y0, x1, y1, stops = paint
        g = cairo.LinearGradient(x0, y0, x1, y1)
        for off, colour, a in stops:
            g.add_color_stop_rgba(off, *(_rgb(colour) + (a * alpha,)))
        cr.set_source(g)
    else:
        cr.set_source_rgba(*(_rgb(paint) + (alpha,)))


def _path(cr, x, y, w, h, r, power):
    r = max(0.0, min(r, w / 2.0, h / 2.0))
    cr.new_sub_path()
    if r <= 0:
        cr.rectangle(x, y, w, h)
        return
    if abs(power - 2.0) < 1e-3:
        cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
        cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
        cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
        cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    else:
        pts = outline(x, y, w, h, r, power)
        cr.move_to(*pts[0])
        for p in pts[1:]:
            cr.line_to(*p)
    cr.close_path()


def paint(cr, ops, cairo, image_source=None):
    """Draw `ops` on a cairo context. image_source(cr, path, x, y, w, h) -> True sets the picture as the
    source (the window loads it once and keeps it); without one, or when it fails, the area stays as the
    steps before it painted it."""
    cr.save()
    for op in ops:
        kind = op[0]
        if kind == "clip":
            _, x, y, w, h, r = op
            _path(cr, x, y, w, h, r, 2.0)
            cr.clip()
        elif kind == "rect":
            _, x, y, w, h, r, power, pnt, alpha = op
            _path(cr, x, y, w, h, r, power)
            _set_paint(cr, cairo, pnt, alpha)
            cr.fill()
        elif kind == "stroke":
            _, x, y, w, h, r, power, pnt, alpha, lw = op
            _path(cr, x + lw / 2.0, y + lw / 2.0, w - lw, h - lw, max(0.0, r - lw / 2.0), power)
            _set_paint(cr, cairo, pnt, alpha)
            cr.set_line_width(lw)
            cr.stroke()
        elif kind == "circle":
            _, cx, cy, r, pnt, alpha = op
            cr.new_sub_path()
            cr.arc(cx, cy, r, 0, 2 * math.pi)
            _set_paint(cr, cairo, pnt, alpha)
            cr.fill()
        elif kind == "text":
            _, x, y, text, size, colour, alpha, font, weight = op
            cr.select_font_face(font, cairo.FONT_SLANT_NORMAL,
                                cairo.FONT_WEIGHT_BOLD if weight >= 600 else cairo.FONT_WEIGHT_NORMAL)
            cr.set_font_size(size)
            cr.set_source_rgba(*(_rgb(colour) + (alpha,)))
            cr.move_to(x, y)
            cr.show_text(text)
        elif kind == "image":
            _, x, y, w, h, path = op
            if image_source is not None:
                cr.save()
                cr.rectangle(x, y, w, h)
                cr.clip()
                try:
                    if image_source(cr, path, x, y, w, h):
                        cr.paint()
                finally:
                    cr.restore()
    cr.restore()


# ---------------------------------------------------------------- SVG

def _esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;"))


def _svg_path(x, y, w, h, r, power):
    pts = outline(x, y, w, h, r, power)
    return "M" + " L".join("%.2f %.2f" % p for p in pts) + " Z"


def to_svg(ops, width, height):
    """The same steps as an SVG document (for tests and for looking at a preview without a desktop)."""
    defs, body, n = [], [], [0]

    def fill(paint_, alpha):
        if isinstance(paint_, tuple) and paint_ and paint_[0] == "linear":
            n[0] += 1
            gid = "g%d" % n[0]
            _, x0, y0, x1, y1, stops = paint_
            st = "".join('<stop offset="%.3f" stop-color="%s" stop-opacity="%.3f"/>' % (o, c, a * alpha)
                         for o, c, a in stops)
            defs.append('<linearGradient id="%s" gradientUnits="userSpaceOnUse" x1="%.2f" y1="%.2f" x2="%.2f" '
                        'y2="%.2f">%s</linearGradient>' % (gid, x0, y0, x1, y1, st))
            return 'url(#%s)' % gid, 1.0
        return paint_, alpha

    clip_attr = ""
    for op in ops:
        kind = op[0]
        if kind == "clip":
            _, x, y, w, h, r = op
            defs.append('<clipPath id="screen"><path d="%s"/></clipPath>' % _svg_path(x, y, w, h, r, 2.0))
            clip_attr = ' clip-path="url(#screen)"'
        elif kind == "rect":
            _, x, y, w, h, r, power, pnt, alpha = op
            f, a = fill(pnt, alpha)
            body.append('<path d="%s" fill="%s" fill-opacity="%.3f"/>' % (_svg_path(x, y, w, h, r, power), f, a))
        elif kind == "stroke":
            _, x, y, w, h, r, power, pnt, alpha, lw = op
            f, a = fill(pnt, alpha)
            body.append('<path d="%s" fill="none" stroke="%s" stroke-opacity="%.3f" stroke-width="%.2f"/>' % (
                _svg_path(x + lw / 2.0, y + lw / 2.0, w - lw, h - lw, max(0.0, r - lw / 2.0), power), f, a, lw))
        elif kind == "circle":
            _, cx, cy, r, pnt, alpha = op
            f, a = fill(pnt, alpha)
            body.append('<circle cx="%.2f" cy="%.2f" r="%.2f" fill="%s" fill-opacity="%.3f"/>' % (cx, cy, r, f, a))
        elif kind == "text":
            _, x, y, text, size, colour, alpha, font, weight = op
            body.append('<text x="%.2f" y="%.2f" font-family="%s" font-size="%.2f" font-weight="%d" fill="%s" '
                        'fill-opacity="%.3f">%s</text>' % (x, y, _esc(font), size, weight, colour, alpha, _esc(text)))
        elif kind == "image":
            _, x, y, w, h, path = op
            body.append('<image x="%.2f" y="%.2f" width="%.2f" height="%.2f" preserveAspectRatio="xMidYMid slice" '
                        'href="file://%s"/>' % (x, y, w, h, _esc(path)))
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d"><defs>%s</defs>'
            '<g%s>%s</g></svg>\n' % (width, height, width, height, "".join(defs), clip_attr, "".join(body)))
