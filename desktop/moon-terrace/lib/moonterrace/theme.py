"""How the game menu looks (design 6.1 and 6.3, CONTRACT.md 10.1 and 12): the look's colours, the four materials as
numbers, one style sheet for every class of the menu, and the backdrop picture.

Everything is solid: no surface has an alpha under 1, nothing is blurred, and the style sheet holds no transition and
no animation, so the toolkit never draws a frame by itself (the stage and the sheets move things, once, and stop).

Pure but for two functions: `compose` (the picture library, imported inside) and `ensure_backdrop` (files). No toolkit
is loaded by importing this module. File work belongs on the stage's decoder thread; `load` reads two tiny files.
"""

import hashlib
import json
import math
import os
import re
import stat
import tempfile
import typing

from . import layout as L
from . import model as M
from . import peakcard as P

BLACK = "#000000"
WHITE = "#FFFFFF"
FONT = '"Inter", "Noto Sans CJK SC", sans-serif'
BRUSH = '"Ma Shan Zheng", "Noto Serif CJK SC", serif'      # the seal's two characters only

# ---------------------------------------------------------------- sizes, in u unless the name says px

RADIUS_U = 12                 # a tile (the token radius)
SHEET_RADIUS_U = 16
ROW_RADIUS_U = 10
EDGE_U = 6                    # the hard lower edge of a plate, and the rim of plate round a cover (6.1)
COVER_RADIUS_U = 6            # the plate's radius less that rim
FOCUS_RIM_PX = 2              # the accent rim of the lifted tile (6.1)
RESULT_RING_U = 3             # ... and the line outside it round a search result, which does not grow
DOT_U = 12
RING_U = 3                    # how thick the ring of a new tile is
CORNER_U = 30                 # how far Neon's two bright corners reach along each side
SEAL_U = 36

WASH = 0.45                   # how much of the look's background colour is laid over the wallpaper (6.1)
MAX_WALLPAPER_BYTES = 64 * 1024 * 1024
MAX_WALLPAPER_PIXELS = 36 * 1000 * 1000                    # an 8K picture is 33 million
MIN_SPEED, MAX_SPEED = 0.25, 4.0                           # the range of animations.speed in Moon Mirror
DEFAULT_WALLPAPER = {"kind": "image", "file": "/usr/local/share/moonmirror/wallpapers/moonglow.png",
                     "fit": "cover"}                       # Moon Mirror's own default, for a missing look file
QUALITIES = ("light", "balanced", "rich")
FITS = ("cover", "contain")
GLINT_HIGHLIGHT, GLINT_SCAN, GLINT_NONE = "highlight", "scan", "none"
_BACKDROP_VERSION = 1         # part of the file name: a change of drawing gives new files
_BACKDROP_NAME = re.compile(r"^[0-9a-f]{64}\.png\Z")


class Theme(typing.NamedTuple):
    colors: dict              # the ten COLOR_ROLES
    dark: bool
    material: str             # never "auto"
    tokens: dict              # material_tokens(material, colors)
    depth: str
    tilt: bool
    motion: bool
    speed: float
    quality: str
    always_light: bool
    backdrop: str
    clock_24h: bool

# ---------------------------------------------------------------- colours


def _rgb(hex_color):
    h = hex_color.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def mix(a, b, t):
    """a to b by the share t: round(a*(1-t) + b*t) per channel, upper-case hex (CONTRACT.md 12.2)."""
    return "#%02X%02X%02X" % tuple(max(0, min(255, int(round(x * (1.0 - t) + y * t))))
                                   for x, y in zip(_rgb(a), _rgb(b)))


def _brightness(color):
    """Grows with the colour's luminance, so it can only be used to compare two colours."""
    return P.contrast(color, BLACK)


def readable(back, *choices):
    """The first of `choices` with a contrast of 4.5:1 or more on `back`; else the best of them, black and white."""
    for c in choices:
        if P.contrast(c, back) >= P.TEXT_MIN:
            return c
    return max(tuple(choices) + (BLACK, WHITE), key=lambda c: P.contrast(c, back))


def material_tokens(material, colors):
    """The table of CONTRACT.md 12.2 for one material: plate edge rim rim_px plate_text corner glint. An unknown
    name gives porcelain, as in Moon Mirror's copy."""
    c = M.clean_colors(colors)
    corner, rim_px, glint = "", 2, GLINT_HIGHLIGHT
    if material == M.MATERIAL_LACQUER:
        plate = mix(c["primary_strong"], BLACK, 0.25)
        edge = mix(c["primary_strong"], BLACK, 0.47)
        rim = c["highlight"]
    elif material == M.MATERIAL_PAPER:
        plate = c["raised"]
        edge = mix(plate, BLACK, 0.28)
        rim, rim_px, glint = mix(plate, c["text"], 0.35), 1, GLINT_NONE
    elif material == M.MATERIAL_NEON:
        plate = c["raised"]
        edge = mix(plate, BLACK, 0.30)
        rim, corner, glint = c["primary"], c["highlight"], GLINT_SCAN
    else:
        plate = max((c["text"], c["canvas"]), key=_brightness)
        edge = mix(plate, BLACK, 0.18)
        rim = c["primary_strong"]
    text = max((c["text"], c["canvas"]), key=lambda x: P.contrast(x, plate))
    return {"plate": plate, "edge": edge, "rim": rim, "rim_px": rim_px, "plate_text": text, "corner": corner,
            "glint": glint}


def broken_tokens(colors):
    """The grey plate of a broken link (3.6): plate, edge, rim, text."""
    c = M.clean_colors(colors)
    plate = mix(c["raised"], c["text"], 0.16)
    return {"plate": plate, "edge": mix(plate, BLACK, 0.32), "rim": mix(c["raised"], c["text"], 0.35),
            "plate_text": readable(plate, c["text"], c["canvas"])}


def look_material(name, setting):
    """model.material_for, with the look's name as it is in the look file: nine shipped looks carry their Chinese
    name after the plain one ("Qiqi" and two characters), and the table of 6.3 holds the plain one only."""
    text = name if isinstance(name, str) else ""
    if text not in M.MATERIAL_FOR_LOOK:
        for known in sorted(M.MATERIAL_FOR_LOOK, key=len, reverse=True):
            tail = text[len(known):]
            if text.startswith(known + " ") and not tail.isascii():
                text = known
                break
    return M.material_for(text, setting)

# ---------------------------------------------------------------- reading the look


def _read_json(path):
    """The JSON object in a small regular file, else {} (missing, too big, not JSON, not an object)."""
    try:
        with open(path, "rb") as fh:
            st = os.fstat(fh.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_size > M.MAX_SMALL_FILE_BYTES:
                return {}
            data = json.loads(fh.read(M.MAX_SMALL_FILE_BYTES + 1).decode("utf-8", "replace"))
    except (OSError, ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def read_colors(environ=None):
    """The ten colour roles of look-colors.json plus `dark`. A missing or bad value is the default one."""
    data = _read_json(M.look_colors_path(environ))
    out = M.clean_colors(data)
    dark = data.get("dark")
    out["dark"] = dark if isinstance(dark, bool) else _brightness(out["text"]) > _brightness(out["canvas"])
    return out


def read_look(environ=None):
    """look.json as it is, {} when it is missing or broken."""
    return _read_json(M.look_path(environ))


def _get(look, key, default):
    group, name = key.split(".", 1)
    data = look.get(group) if isinstance(look, dict) else None
    value = data.get(name) if isinstance(data, dict) else None
    return default if value is None else value


def _flag(look, key, default):
    value = _get(look, key, default)
    return value if isinstance(value, bool) else default


def make(colors, look):
    """Theme from read_colors() and read_look() (pure)."""
    roles = M.clean_colors(colors)
    material = look_material(look.get("name") if isinstance(look, dict) else "",
                             M.home_setting(look, "home.material"))
    speed = _get(look, "animations.speed", 1.0)
    if isinstance(speed, bool) or not isinstance(speed, (int, float)) or not math.isfinite(speed):
        speed = 1.0
    quality = _get(look, "performance.quality", "balanced")
    return Theme(colors=roles, dark=bool(colors.get("dark", True)), material=material,
                 tokens=material_tokens(material, roles), depth=M.home_setting(look, "home.depth"),
                 tilt=M.home_setting(look, "home.tilt"),
                 motion=_get(look, "animations.style", "calm") != "off"
                 and not _flag(look, "animations.reduce_motion", False),
                 speed=min(MAX_SPEED, max(MIN_SPEED, float(speed))),
                 quality=quality if quality in QUALITIES else "balanced",
                 always_light=_flag(look, "performance.lite_desktop", False),
                 backdrop=M.home_setting(look, "home.backdrop"), clock_24h=_flag(look, "bar.clock_24h", True))


def text_factor(look):
    """How much larger the menu's words are, from the look's text size."""
    return L.text_factor(_get(look, "fonts.size", L.DEFAULT_TEXT_PT))


def load(environ=None):
    """The Theme of the active look."""
    return make(read_colors(environ), read_look(environ))

# ---------------------------------------------------------------- the style sheet


def _px(value_u, u, least=1):
    return max(least, int(math.floor(value_u * u + 0.5)))


def css(theme, metrics):
    """One style sheet for every class of CONTRACT.md 12.1, sizes in px for this screen. Solid colours only."""
    c, t, u = theme.colors, theme.tokens, metrics.u
    broken = broken_tokens(c)
    line = mix(c["raised"], c["text"], 0.24)
    text = readable(c["canvas"], c["text"])
    muted = readable(c["canvas"], c["muted"], c["text"])
    on_raised = readable(c["raised"], c["text"], c["canvas"])
    muted_raised = readable(c["raised"], c["muted"], on_raised)
    on_overlay = readable(c["overlay"], c["text"], c["canvas"])
    px = lambda v: _px(v, u)                                                          # noqa: E731
    text_px = lambda step: L.text_px(step, u, metrics.text)                                         # noqa: E731

    def plate(edge, rim, rim_px):
        # the rim is a line inside the plate; the lower edge is a second plate shape, moved down, with no blur
        return "box-shadow: inset 0 0 0 %dpx %s, 0 %dpx 0 %s;" % (rim_px, rim, px(EDGE_U), edge)

    out = ["@define-color yt_%s %s;" % (role, c[role]) for role in M.COLOR_ROLES]
    out += ["@define-color yt_plate %s;" % t["plate"], "@define-color yt_plate_edge %s;" % t["edge"],
            "@define-color yt_rim %s;" % t["rim"], "@define-color yt_plate_text %s;" % t["plate_text"]]
    out += [
        # The menu never moves by style sheet: no transition may keep the toolkit drawing after the stage has settled.
        ".yt-window, .yt-window * { transition: none; animation: none; text-shadow: none; }",
        ".yt-window { background: @yt_canvas; color: %s; font-family: %s; font-size: %dpx; }" % (
            text, FONT, text_px(14)),
        ".yt-backdrop { background: @yt_canvas; }",
        ".yt-terrace { background: %s; min-height: 1px; }" % line,
        ".yt-shadow { background: none; }",
        # ---- tiles
        ".yt-tile { background: none; padding: 0; margin: 0; }",
        ".yt-plate { background: @yt_plate; color: @yt_plate_text; border-radius: %dpx; padding: %dpx; %s }" % (
            px(RADIUS_U), px(EDGE_U), plate("@yt_plate_edge", "@yt_rim", t["rim_px"])),
        ".yt-tile.broken .yt-plate { background: %s; color: %s; %s }" % (
            broken["plate"], broken["plate_text"], plate(broken["edge"], broken["rim"], 1)),
        ".yt-tile.lifted .yt-plate { %s }" % plate("@yt_plate_edge", "@yt_primary", FOCUS_RIM_PX),
        ".yt-tile.lifted.broken .yt-plate { %s }" % plate(broken["edge"], "@yt_primary", FOCUS_RIM_PX),
        ".yt-cover { background: none; border-radius: %dpx; }" % px(COVER_RADIUS_U),
        ".yt-glint { background: none; border-radius: %dpx; }" % px(RADIUS_U),
        ".yt-name { font-size: %dpx; font-weight: 600; }" % metrics.rows[0].name_px,
        ".yt-dot { min-width: %dpx; min-height: %dpx; border-radius: %dpx; margin: %dpx; background: @yt_muted;"
        " box-shadow: 0 0 0 %dpx @yt_plate; }" % (px(DOT_U), px(DOT_U), px(DOT_U), px(16), px(2)),
        # two shapes, so the colour alone tells nothing: a full dot is running, a ring is new
        ".yt-dot.running { background: @yt_secondary; }",
        ".yt-dot.new { background: @yt_plate; box-shadow: inset 0 0 0 %dpx @yt_highlight, 0 0 0 %dpx @yt_plate; }" % (
            px(RING_U), px(2)),
        ".yt-corner { min-width: %dpx; min-height: %dpx; background: none; }" % (px(CORNER_U), px(CORNER_U)),
    ]
    if t["corner"]:
        out += [".yt-corner.first { border-style: solid; border-color: %s; border-width: 2px 0 0 2px;"
                " border-top-left-radius: %dpx; }" % (t["corner"], px(RADIUS_U)),
                ".yt-corner.last { border-style: solid; border-color: %s; border-width: 0 2px 2px 0;"
                " border-bottom-right-radius: %dpx; }" % (t["corner"], px(RADIUS_U))]
    ring = "box-shadow: inset 0 0 0 %dpx @yt_primary;" % FOCUS_RIM_PX
    out += [
        # ---- the lines round the rows
        ".yt-title { font-size: %dpx; font-weight: 600; color: %s; }" % (metrics.title_px, text),
        ".yt-info { font-size: %dpx; color: %s; }" % (metrics.info_px, muted),
        ".yt-status { font-size: %dpx; color: %s; padding: 0 %dpx; }" % (text_px(18), text, metrics.margin),
        ".yt-seal { background: @yt_highlight; color: %s; font-family: %s; font-size: %dpx; border-radius: %dpx;"
        " min-width: %dpx; min-height: %dpx; padding: 0; border: none; box-shadow: none; }" % (
            readable(c["highlight"], c["canvas"], c["text"]), BRUSH, text_px(18), px(8), px(SEAL_U), px(SEAL_U)),
        ".yt-clock { font-weight: 500; font-feature-settings: \"tnum\"; }",
        ".yt-hint { font-size: %dpx; color: %s; }" % (metrics.hint_px, muted),
        # ---- sheets, menus, search, cards, toast
        ".yt-sheet { background: @yt_raised; color: %s; border: 1px solid %s; border-radius: %dpx; padding: %dpx; }" % (
            on_raised, line, px(SHEET_RADIUS_U), px(16)),
        ".yt-tab { background: none; color: %s; font-size: %dpx; font-weight: 600; border: none; box-shadow: none;"
        " border-radius: %dpx; padding: %dpx %dpx; }" % (
            muted_raised, text_px(18), px(ROW_RADIUS_U), px(8), px(14)),
        ".yt-tab.on { background: @yt_overlay; color: %s; }" % on_overlay,
        ".yt-row { background: none; color: %s; min-height: %dpx; border: none; box-shadow: none;"
        " border-radius: %dpx; padding: 0 %dpx; }" % (on_raised, metrics.sheet_row_h, px(ROW_RADIUS_U), px(12)),
        ".yt-row-name { font-size: %dpx; }" % text_px(18),
        ".yt-row-kind { font-size: %dpx; color: %s; }" % (text_px(14), muted_raised),
        ".yt-row.linked .yt-row-kind { color: %s; }" % readable(c["raised"], c["secondary"], on_raised),
        ".yt-search { font-size: %dpx; font-weight: 600; color: %s; background: none; border: none;"
        " box-shadow: none; }" % (metrics.title_px, text),
        ".yt-result { background: @yt_plate; color: @yt_plate_text; border-radius: %dpx; padding: %dpx; %s }" % (
            px(RADIUS_U), px(EDGE_U), plate("@yt_plate_edge", "@yt_rim", t["rim_px"])),
        # A result does not grow as a tile does, so the one in use has a second line round it.
        ".yt-result.lifted { box-shadow: inset 0 0 0 %dpx @yt_primary, 0 0 0 %dpx @yt_primary, 0 %dpx 0 @yt_plate_edge;"
        " }" % (FOCUS_RIM_PX, px(RESULT_RING_U), px(EDGE_U + RESULT_RING_U)),
        ".yt-card { background: @yt_raised; color: %s; border: 1px solid %s; border-radius: %dpx;"
        " padding: %dpx %dpx; font-size: %dpx; }" % (
            on_raised, line, px(SHEET_RADIUS_U), px(28), px(32), text_px(18)),
        ".yt-toast { background: @yt_raised; color: %s; border: 1px solid %s; border-radius: %dpx;"
        " padding: %dpx %dpx; font-size: %dpx; }" % (
            on_raised, line, px(SHEET_RADIUS_U), px(12), px(20), text_px(18)),
        ".yt-button { background: @yt_overlay; color: %s; border: none; box-shadow: none; border-radius: %dpx;"
        " padding: %dpx %dpx; font-size: %dpx; font-weight: 600; }" % (
            on_overlay, px(ROW_RADIUS_U), px(10), px(20), text_px(18)),
        ".yt-button.primary { background: @yt_primary_strong; color: %s; }" % readable(
            c["primary_strong"], c["text"], c["canvas"]),
        ".yt-button.danger { background: @yt_danger; color: %s; }" % readable(c["danger"], c["text"], c["canvas"]),
        # The words over the status icons. They have a window of their own, outside .yt-window, and the toolkit's own
        # style for it is see-through black.
        "tooltip, tooltip.background { background: @yt_overlay; color: %s; border: 1px solid %s;"
        " border-radius: %dpx; box-shadow: none; text-shadow: none; }" % (on_overlay, line, px(8)),
        "tooltip * { background: none; color: %s; font-family: %s; font-size: %dpx; text-shadow: none; }" % (
            on_overlay, FONT, text_px(14)),
        "tooltip, tooltip * { transition: none; animation: none; }",
        # the row, tab or button in use; last, so it wins over the plain rules above
        ".yt-row.lifted, .yt-tab.lifted { background: @yt_overlay; color: %s; %s }" % (on_overlay, ring),
        ".yt-button.lifted { box-shadow: inset 0 0 0 %dpx %s; }" % (
            FOCUS_RIM_PX, mix(c["primary"], c["text"], 0.5)),
        "",
    ]
    return "\n".join(out)

# ---------------------------------------------------------------- the backdrop picture (6.1)


def wallpaper_source(look, environ=None):
    """The still picture that stands for the look's wallpaper: its own file, or the frame Moon Mirror saved of a
    moving one. "" for a plain colour or a picture that is not there (then the background colour is used)."""
    wallpaper = look.get("wallpaper") if isinstance(look, dict) else None
    if not isinstance(wallpaper, dict):
        wallpaper = DEFAULT_WALLPAPER
    if wallpaper.get("kind", "image") == "image":
        path = wallpaper.get("file") or ""
    else:
        path = M.desk_frame_path(wallpaper, environ) or ""
    if not isinstance(path, str) or not os.path.isabs(path) or "\x00" in path:
        return ""
    try:
        st = os.stat(path)
    except (OSError, ValueError):
        return ""
    return path if stat.S_ISREG(st.st_mode) and 0 < st.st_size <= MAX_WALLPAPER_BYTES else ""


def _fit(look):
    wallpaper = look.get("wallpaper") if isinstance(look, dict) else None
    fit = wallpaper.get("fit") if isinstance(wallpaper, dict) else None
    return fit if fit in FITS else FITS[0]                    # a tiled picture is shown filling the screen


def fit_box(src_w, src_h, w, h, fit):
    """(x, y, width, height) of a picture of src_w x src_h laid on a w x h screen: `cover` fills it and is cut,
    `contain` shows all of it. Whole pixels, centred, never under 1."""
    if min(src_w, src_h, w, h) < 1:
        raise ValueError("a side is under 1")
    ratios = (w / float(src_w), h / float(src_h))
    k = min(ratios) if fit == "contain" else max(ratios)
    bw = max(1, int(math.floor(src_w * k + 0.5)))
    bh = max(1, int(math.floor(src_h * k + 0.5)))
    if fit != "contain":
        bw, bh = max(bw, w), max(bh, h)
    return int(math.floor((w - bw) / 2.0)), int(math.floor((h - bh) / 2.0)), bw, bh


def backdrop_path(theme, look, w, h, environ=None):
    """Where the backdrop of this look and screen size is kept; "" when it is the background colour alone."""
    if theme.backdrop == M.BACKDROP_PLAIN:
        return ""
    source = wallpaper_source(look, environ)
    if not source:
        return ""
    try:
        st = os.stat(source)
    except OSError:
        return ""
    key = json.dumps([_BACKDROP_VERSION, source, st.st_mtime_ns, st.st_size, theme.colors["canvas"], _fit(look),
                      int(w), int(h), WASH], ensure_ascii=True, separators=(",", ":"))
    return os.path.join(M.backdrop_dir(environ), hashlib.sha256(key.encode("ascii")).hexdigest() + ".png")


def prune_backdrops(folder, keep=M.MAX_BACKDROPS):
    """Delete the oldest backdrops past `keep`, and temp files left by a crash. Only this module's own names."""
    found = []
    try:
        names = os.listdir(folder)
    except OSError:
        return 0
    gone = 0
    for name in names:
        full = os.path.join(folder, name)
        ours = _BACKDROP_NAME.match(name)
        if not ours and not (name.startswith(".backdrop-") and name.endswith(".tmp")):
            continue
        try:
            st = os.lstat(full)
            if not stat.S_ISREG(st.st_mode):
                continue
            if ours:
                found.append((st.st_mtime, name))
            else:
                os.unlink(full)
        except OSError:
            continue
    found.sort()
    for _mtime, name in found[:max(0, len(found) - keep)]:
        try:
            os.unlink(os.path.join(folder, name))
            gone += 1
        except OSError:
            pass
    return gone


def compose(source, w, h, canvas, wash, fit):
    """The picture `source` on a w x h sheet of the colour `canvas`, with `wash` of that colour over it; always
    opaque. None when it cannot be read or is too large. The picture library is imported here only."""
    import gi
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf
    info = GdkPixbuf.Pixbuf.get_file_info(source)
    src_w, src_h = info[1], info[2]
    if info[0] is None or src_w < 1 or src_h < 1 or src_w * src_h > MAX_WALLPAPER_PIXELS:
        return None
    x, y, bw, bh = fit_box(src_w, src_h, w, h, fit)
    picture = GdkPixbuf.Pixbuf.new_from_file_at_scale(source, bw, bh, False)
    sheet = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, w, h)
    if picture is None or sheet is None:
        return None
    sheet.fill((int(canvas.lstrip("#"), 16) << 8) | 0xFF)
    left, top = max(0, x), max(0, y)
    right, bottom = min(w, x + bw), min(h, y + bh)
    picture.composite(sheet, left, top, right - left, bottom - top, x, y, 1.0, 1.0, GdkPixbuf.InterpType.NEAREST,
                      int(round(255 * (1.0 - wash))))
    return sheet


def _draw_backdrop(source, path, w, h, canvas, wash, fit):
    sheet = compose(source, w, h, canvas, wash, fit)
    if sheet is None:
        raise ValueError("the wallpaper cannot be read")
    sheet.savev(path, "png", ["compression"], ["1"])


def ensure_backdrop(theme, look, w, h, environ=None, draw=None):
    """The path of the ready backdrop, made first when it is not there yet (atomic, then pruned to MAX_BACKDROPS).
    None = the background colour alone, also when anything goes wrong. `draw(source, path, w, h, canvas, wash, fit)`
    writes the PNG. Runs on the stage's decoder thread."""
    path = backdrop_path(theme, look, w, h, environ)
    if not path:
        return None
    try:
        if stat.S_ISREG(os.lstat(path).st_mode):
            os.utime(path, None)                          # in use: the last one to be pruned
            return path
        return None
    except OSError:
        pass
    folder = os.path.dirname(path)
    source = wallpaper_source(look, environ)
    tmp = None
    try:
        os.makedirs(folder, mode=0o700, exist_ok=True)
        if not stat.S_ISDIR(os.lstat(folder).st_mode):
            return None
        fd, tmp = tempfile.mkstemp(prefix=".backdrop-", suffix=".tmp", dir=folder)
        os.close(fd)
        (draw or _draw_backdrop)(source, tmp, int(w), int(h), theme.colors["canvas"], WASH, _fit(look))
        with open(tmp, "rb") as fh:
            os.fsync(fh.fileno())
        os.replace(tmp, path)
        tmp = None
    except Exception:            # no picture library, a broken picture, no room: the colour alone
        return None
    finally:
        if tmp is not None:
            try:
                os.unlink(tmp)
            except OSError:
                pass
    prune_backdrops(folder)
    return path


def plain_picture(look, colors, w, h, environ=None):
    """The wallpaper without the wash, for the last frame before the menu goes (CONTRACT.md 5, `leave`); None when
    the desktop shows a plain colour or the picture cannot be read. Runs on the stage's decoder thread."""
    source = wallpaper_source(look, environ)
    if not source:
        return None
    return compose(source, int(w), int(h), M.clean_colors(colors)["canvas"], 0.0, _fit(look))
