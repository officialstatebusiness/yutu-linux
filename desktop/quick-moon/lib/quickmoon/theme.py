"""Colours and shape of the quick panel, taken from the active look (docs/DESIGN.md section 2).

Where the colours come from (first that has the role wins):
  0. ~/.config/yutu/look-colors.json, the role file DESIGN 2.4 plans for Moon Mirror (also read by
     yutu-theme-sync for Qt): {"canvas", "text", "muted", "primary", "primary_strong", "secondary",
     "highlight", "danger": "#RRGGBB"}. Not written by Moon Mirror yet.
  1. ~/.config/gtk-4.0/gtk.css that Moon Mirror writes (render.py gtk_css): window_bg_color, window_fg_color,
     accent_color, accent_bg_color, accent_fg_color, destructive_bg_color. If Moon Mirror one day also writes
     `@define-color yutu_<role>` lines (yutu_canvas, yutu_text, yutu_muted, yutu_primary, yutu_primary_strong,
     yutu_secondary, yutu_highlight, yutu_danger) those win: that is the hook asked for in the README.
  2. ~/.config/yutu/look.json (Moon Mirror's saved look): the roles gtk.css does not carry today
     (muted, secondary = accent2, highlight = accent3) and the shape knobs (windows.rounding,
     animations.style / speed, bar.position).
  3. The Full Moon defaults below (the same values as Moon Mirror's look.py defaults), only when neither file
     exists (Moon Mirror never ran).

Pure Python, no GTK: tests/test_theme.py checks the parsing, the contrast guard and the CSS.
"""

import json
import os
import re

# Yuehua defaults (desktop/moon-mirror/lib/moonmirror/look.py SCHEMA colors.*) - fallback only.
DEFAULT_LOOK = {"background": "#F3F8FD", "surface": "#DCEBFA", "text": "#16283C", "muted": "#4C6178",
                "accent": "#3A8AC7", "accent2": "#2B6FAB", "accent3": "#39739F", "urgent": "#B23A33"}
DEFAULT_ROUNDING = 14          # DESIGN 2.2 base radius r
TYPE = {"meta": 12, "body": 14, "heading": 18}       # DESIGN 2.1 (px)
QUICK_MS, STANDARD_MS, EXIT_MS = 120, 240, 160      # DESIGN 2.5
MOONRISE = "cubic-bezier(0.22, 1, 0.36, 1)"
# The panel is fully opaque in every look, light and dark: at 0.94 another window (Askaroo's speech bubble in the
# build #9/#10 screenshots) could be read faintly through it. The small volume pill keeps its glass (0.94 + blur).
PANEL_ALPHA = 1.0
OSD_ALPHA = 0.94


def config_home(environ=None):
    env = os.environ if environ is None else environ
    return env.get("XDG_CONFIG_HOME") or os.path.join(env.get("HOME", "/"), ".config")


def gtk_css_path(environ=None):
    return os.path.join(config_home(environ), "gtk-4.0", "gtk.css")


def look_path(environ=None):
    return os.path.join(config_home(environ), "yutu", "look.json")


def roles_path(environ=None):
    return os.path.join(config_home(environ), "yutu", "look-colors.json")


ROLE_NAMES = ("canvas", "text", "muted", "primary", "primary_strong", "secondary", "highlight", "danger")


# ---------------------------------------------------------------- colour helpers

def _hex_ok(s):
    return isinstance(s, str) and re.fullmatch(r"#?[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?", s.strip()) is not None


def norm(hex_color):
    return "#" + hex_color.strip().lstrip("#")[:6].upper()


def rgb(hex_color):
    h = norm(hex_color)[1:]
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def to_hex(r, g, b):
    return "#%02X%02X%02X" % tuple(max(0, min(255, round(c))) for c in (r, g, b))


def mix(a, b, t):
    """t = 0 -> a, 1 -> b."""
    ra, rb = rgb(a), rgb(b)
    return to_hex(*(x + (y - x) * t for x, y in zip(ra, rb)))


def luminance(hex_color):
    def lin(c):
        c /= 255.0
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(c) for c in rgb(hex_color))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def is_dark(hex_color):
    return luminance(hex_color) < 0.18


def readable_on(back, *choices, minimum=4.5):
    """The first choice that reaches `minimum` contrast on `back`; else the best of them or black/white."""
    for c in choices:
        if contrast(c, back) >= minimum:
            return norm(c)
    pool = list(choices) + ["#FFFFFF", "#000000"]
    return norm(max(pool, key=lambda c: contrast(c, back)))


def _css_color(value, defined):
    """A GTK css colour value -> #RRGGBB (hex, rgb()/rgba() and @references); None if not understood."""
    v = value.strip()
    if v.startswith("@"):
        return defined.get(v[1:])
    if _hex_ok(v):
        return norm(v)
    m = re.fullmatch(r"rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*(?:,\s*[\d.]+\s*)?\)", v)
    if m:
        return to_hex(*(float(x) for x in m.groups()))
    return None


def parse_gtk_colors(text):
    """`@define-color name value;` lines -> {name: #RRGGBB}. Comments are ignored."""
    text = re.sub(r"/\*.*?\*/", "", text or "", flags=re.S)
    out = {}
    for name, value in re.findall(r"@define-color\s+([A-Za-z0-9_-]+)\s+([^;]+);", text):
        c = _css_color(value, out)
        if c:
            out[name] = c
    return out


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read(256 * 1024)
    except OSError:
        return None


def read_sources(environ=None):
    """(gtk colours dict, look dict) from the files Moon Mirror writes; missing files give {}."""
    gtk = parse_gtk_colors(_read(gtk_css_path(environ)) or "")
    raw = _read(roles_path(environ))
    if raw:
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        if isinstance(data, dict):            # look-colors.json roles count as yutu_<role> lines
            for k in ROLE_NAMES:
                if _hex_ok(data.get(k)):
                    gtk["yutu_" + k] = norm(data[k])
    look = {}
    raw = _read(look_path(environ))
    if raw:
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                look = data
        except ValueError:
            pass
    return gtk, look


# ---------------------------------------------------------------- roles (DESIGN 2.4)

def roles(gtk, look):
    """Colour roles + shape/motion tokens for the panel."""
    lc = look.get("colors") if isinstance(look.get("colors"), dict) else {}

    def pick(yutu, gtk_name, look_key, fallback=None):
        for c in (gtk.get("yutu_" + yutu), gtk.get(gtk_name) if gtk_name else None, lc.get(look_key)):
            if _hex_ok(c):
                return norm(c)
        return norm(fallback or DEFAULT_LOOK[look_key])

    canvas = pick("canvas", "window_bg_color", "background")
    dark = is_dark(canvas)
    text = readable_on(canvas, pick("text", "window_fg_color", "text"))
    primary = pick("primary", "accent_color", "accent")
    if contrast(primary, canvas) < 3.0:                    # DESIGN 2.4 contrast guard for accents
        primary = mix(primary, text, 0.45)
    muted = pick("muted", None, "muted", mix(text, canvas, 0.35))
    if contrast(muted, canvas) < 3.0:
        muted = mix(muted, text, 0.5)
    strong = pick("primary_strong", "accent_bg_color", "surface")
    secondary = pick("secondary", None, "accent2", primary)
    highlight = pick("highlight", None, "accent3", primary)
    danger = pick("danger", "destructive_bg_color", "urgent")
    toward = "#FFFFFF" if dark else "#000000"            # light looks: raised surfaces darken (DESIGN 2.4)
    r = {
        "canvas": canvas, "raised": mix(canvas, toward, 0.06), "overlay": mix(canvas, toward, 0.10),
        "text": text, "muted": muted, "primary": primary, "primary_strong": strong,
        "on_primary_strong": readable_on(strong, gtk.get("accent_fg_color") or text, canvas),
        "secondary": secondary, "on_secondary": readable_on(secondary, canvas, text),
        "highlight": highlight, "danger": danger, "on_danger": readable_on(danger, text, canvas, minimum=3.0),
        "dark": dark,
    }
    win = look.get("windows") if isinstance(look.get("windows"), dict) else {}
    anim = look.get("animations") if isinstance(look.get("animations"), dict) else {}
    bar = look.get("bar") if isinstance(look.get("bar"), dict) else {}
    rounding = win.get("rounding", DEFAULT_ROUNDING)
    r["radius"] = max(4, min(28, int(rounding))) if isinstance(rounding, (int, float)) else DEFAULT_ROUNDING
    speed = anim.get("speed", 1.0)
    speed = float(speed) if isinstance(speed, (int, float)) and speed > 0 else 1.0
    r["motion"] = anim.get("style") != "off"
    r["speed"] = max(0.25, min(4.0, speed))
    r["bar_position"] = bar.get("position") if bar.get("position") in ("top", "bottom", "left", "right") else "top"
    return r


def load(environ=None):
    return roles(*read_sources(environ))


def duration(r, ms):
    """A motion token scaled by the look's speed (higher speed = shorter); 0 with motion off."""
    return 0 if not r["motion"] else int(round(ms / r["speed"]))


# ---------------------------------------------------------------- CSS

def css(r):
    """The whole stylesheet. Spacing on the 4 px grid, sizes from DESIGN 2.1/2.2, colours only from roles."""
    rad = r["radius"]
    ctl, card, sheet = max(rad - 4, 2), rad, rad + 4
    quick = duration(r, QUICK_MS)
    trans = "none" if quick == 0 else ("background-color %dms %s, color %dms %s, box-shadow %dms %s"
                                       % (quick, MOONRISE, quick, MOONRISE, quick, MOONRISE))
    colors = "\n".join("@define-color qm_%s %s;" % (k, v) for k, v in sorted(r.items())
                       if isinstance(v, str) and v.startswith("#"))
    return colors + """
/* Yutu quick settings: made from the active look (quickmoon/theme.py). Level-2 floating surface (DESIGN 2.3). */
window.yq-window { background: transparent; }
/* The click catcher: as good as clear (1/255), but never "nothing to draw" (a surface GTK sends no frame for
   is never shown, so it could not catch the click). */
window.yq-catcher { background: rgba(0, 0, 0, 0.004); }
/* No margin and no outer shadow: the layer surface is exactly the rounded sheet (the gap to the screen edge is
   the layer's margin, quickmoon/app.py place_panel). Build #14 (pictures 42-45): the old 32 px shadow was cut
   off by the surface's square edge, a dark box 12 px left and 25 px below the panel. The border sets it apart. */
.yq-sheet {
  margin: 0;
  padding: 16px;
  border-radius: %(sheet)dpx;
  background-color: %(panel_bg)s;   /* opaque (PANEL_ALPHA): nothing behind the panel shows through */
  color: @qm_text;
  border: 1px solid alpha(@qm_primary, 0.35);
  font-size: %(body)dpx;
}
.yq-sheet label { color: @qm_text; }
.yq-heading { font-size: %(heading)dpx; font-weight: 600; }
.yq-title { font-size: %(body)dpx; font-weight: 600; }
.yq-meta, .yq-sheet label.yq-meta { font-size: %(meta)dpx; color: @qm_muted; }
.yq-value { font-size: %(meta)dpx; color: @qm_muted; font-feature-settings: "tnum"; min-width: 28px; }
.yq-card {
  background-color: @qm_raised;
  border-radius: %(card)dpx;
  padding: 8px 12px;
}
.yq-sheet button {
  min-height: 32px; min-width: 32px; padding: 0 8px;
  border-radius: %(ctl)dpx;
  background: none; box-shadow: none; border: none;
  color: @qm_text;
  transition: %(trans)s;
}
.yq-sheet button:hover { background-color: alpha(@qm_text, 0.08); }
.yq-sheet button:active { background-color: alpha(@qm_text, 0.14); }
.yq-sheet button:focus-visible { outline: 2px solid @qm_primary; outline-offset: -2px; }
.yq-sheet button:disabled { color: alpha(@qm_muted, 0.55); }

/* Toggle tiles: pill shaped (DESIGN 2.2: 999 only for pills and toggles); on = secondary role. */
.yq-tile { border-radius: 999px; background-color: @qm_raised; min-height: 56px; transition: %(trans)s; }
.yq-tile > button.yq-tile-main { border-radius: 999px; padding: 8px 12px 8px 16px; min-height: 56px; }
.yq-tile > button.yq-tile-more { border-radius: 999px; min-width: 40px; margin: 8px 8px 8px 0; padding: 0; }
.yq-tile.on { background-color: @qm_secondary; }
.yq-tile.on label, .yq-tile.on label.yq-meta, .yq-tile.on button { color: @qm_on_secondary; }
.yq-tile.on > button:hover { background-color: alpha(@qm_on_secondary, 0.10); }
.yq-tile.off-limits label.yq-meta { color: alpha(@qm_muted, 0.75); }

/* Power mode: segmented control, the chosen one filled (primary-strong). */
.yq-segmented { background-color: alpha(@qm_canvas, 0.6); border-radius: %(ctl)dpx; padding: 4px; }
.yq-segmented > button { padding: 4px 8px; min-height: 40px; }
.yq-segmented > button:checked { background-color: @qm_primary_strong; color: @qm_on_primary_strong; }
.yq-segmented > button:checked label { color: @qm_on_primary_strong; }

/* Sliders: progress in primary, thumb in text. */
.yq-sheet scale trough { background-color: alpha(@qm_text, 0.14); min-height: 6px; border-radius: 999px; }
.yq-sheet scale highlight { background-color: @qm_primary; border-radius: 999px; }
.yq-sheet scale slider { background-color: @qm_text; min-width: 16px; min-height: 16px; border-radius: 999px;
  box-shadow: 0 1px 4px alpha(@qm_canvas, 0.45); }
.yq-sheet scale.muted highlight { background-color: alpha(@qm_muted, 0.55); }

/* Lists (Wi-Fi networks, sound outputs, power actions). */
.yq-sheet list { background: none; }
.yq-sheet list > row { border-radius: %(ctl)dpx; padding: 4px 8px; min-height: 40px; transition: %(trans)s; }
.yq-sheet list > row:hover { background-color: alpha(@qm_text, 0.08); }
.yq-sheet list > row:selected { background-color: alpha(@qm_primary, 0.30); }
.yq-sheet entry { border-radius: %(ctl)dpx; background-color: @qm_overlay; color: @qm_text; min-height: 36px; }
.yq-sheet entry:focus-within { outline: 2px solid @qm_primary; outline-offset: -2px; }
.yq-sheet button.yq-primary { background-color: @qm_primary_strong; color: @qm_on_primary_strong; padding: 0 16px; }
.yq-sheet button.yq-danger { background-color: @qm_danger; color: @qm_on_danger; padding: 0 16px; }
.yq-sheet button.yq-danger label, .yq-sheet button.yq-primary label { color: inherit; }
.yq-sheet label.yq-error { color: @qm_danger; font-size: %(meta)dpx; }
/* Bluetooth pairing code: large, spaced digits in the highlight role (gold in the default look). */
.yq-sheet label.yq-code { font-size: %(heading)dpx; font-weight: 700; letter-spacing: 4px; color: @qm_highlight;
  font-feature-settings: "tnum"; padding: 4px 0; }

/* On-screen display: a pill near the bottom of the screen. */
.yq-osd {
  margin: 8px 12px 24px 12px;
  padding: 12px 16px;
  min-width: 240px;
  border-radius: 999px;
  background-color: alpha(@qm_canvas, %(osd_alpha)s);
  color: @qm_text;
  border: 1px solid alpha(@qm_primary, 0.35);
  /* Small enough to fade out inside the margin (8 px blur reaches about 8 px; margin 8/12/24 px): a larger
     shadow is cut off square at the surface's edge (build #14, the panel's dark box). */
  box-shadow: 0 2px 8px alpha(@qm_canvas, 0.45);
}
.yq-osd label { color: @qm_text; font-size: %(meta)dpx; font-feature-settings: "tnum"; }
.yq-osd progressbar trough { background-color: alpha(@qm_text, 0.14); min-height: 6px; border-radius: 999px; }
.yq-osd progressbar progress { background-color: @qm_primary; min-height: 6px; border-radius: 999px; }
.yq-osd.muted progressbar progress { background-color: alpha(@qm_muted, 0.55); }
""" % {"sheet": sheet, "card": card, "ctl": ctl, "trans": trans, "body": TYPE["body"], "meta": TYPE["meta"],
       "heading": TYPE["heading"],
       "panel_bg": "@qm_canvas" if PANEL_ALPHA >= 1.0 else "alpha(@qm_canvas, %s)" % PANEL_ALPHA,
       "osd_alpha": OSD_ALPHA}
