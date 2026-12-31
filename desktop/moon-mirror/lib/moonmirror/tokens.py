"""Yutu design tokens: the one place for type, spacing, radii, elevation, motion and colour roles.

docs/DESIGN.md section 2 is the source. render.py and barstyles.py read every size, radius, duration and
colour from here, so the bar, notifications, launcher, terminal, GTK, Qt (through look-colors.json), the
lock screen, the login screen and Askaroo agree for every look. A look only changes the role colours and
a few shape knobs (windows.rounding, fonts.size, animations.style/speed); the scales never change.

Pure functions, no files, no imports outside the standard library and look.py (for defaults).

    tile_material(name, roles)   -> the game menu's tile tokens (HOME-AND-DESKTOP-DESIGN.md 7.3)
    build(eff)              -> {"roles", "type", "gtk_pt", "mono_pt", "radius", "space", "motion", "fonts",
                                "dark", "adjusted"}: everything a renderer needs for one effective look
    roles(colors, dark)     -> colour roles (DESIGN 2.4) with the contrast guard applied
    check(roles)            -> [] when every pair passes, else a list of failures (tests use it)
    motion(style, speed, reduce) -> durations in ms (0 = no motion) for quick / standard / exit
    css_transition(m, props)    -> "transition: ..." text for GTK CSS (Waybar, quick panel)
    radii(rounding, height)     -> control / card / sheet / pill radii from one base

Contrast numbers are WCAG 2.x relative-luminance ratios (https://www.w3.org/TR/WCAG21/#dfn-contrast-ratio):
4.5:1 for text, 3:1 for accents and large/non-text marks.
"""

import re

from . import look as L

# ---------------------------------------------------------------- type (DESIGN 2.1)

# px at fonts.size = its default; every surface scales with fonts.size / default.
TYPE = {"meta": 12, "body": 14, "heading": 18, "title": 24, "display_small": 40, "display": 72}
MONO_PX = 13
# GTK, gsettings and kitty take points. DESIGN 2.1: GTK gets "<ui> 10" for the 14 px body.
GTK_PT = 10
MONO_PT = 10
# Font roles: the brush font is only for the seal (2 characters) and look names, never digits or Latin.
FONT_FALLBACK_UI = '"Noto Sans CJK SC", sans-serif'
FONT_FALLBACK_TITLE = '"Noto Serif CJK SC", serif'
TABULAR = 'font-feature-settings: "tnum";'

# ---------------------------------------------------------------- spacing (DESIGN 2.2)

SPACE = (4, 8, 12, 16, 24, 32)        # the 4 px grid: nothing else
S1, S2, S3, S4, S6, S8 = SPACE

# ---------------------------------------------------------------- radii (DESIGN 2.2)

PILL = 999
DEFAULT_ROUNDING = 12


def radii(rounding, height=None):
    """One base r (windows.rounding): controls r-4, cards/bar/notifications/launcher r, dock/sheets r+4.
    With a height (the bar), the card radius never exceeds half of it, and the seal inside it with a 4 px
    margin is concentric (bar radius - 4)."""
    r = rounding if isinstance(rounding, int) and not isinstance(rounding, bool) and 0 <= rounding <= 40 \
        else DEFAULT_ROUNDING
    card = r if height is None else min(r, max(0, height // 2))
    return {"none": 0, "control": max(0, r - S1), "card": card, "sheet": r + S1, "pill": PILL,
            "inner": max(0, card - S1)}


# ---------------------------------------------------------------- elevation (DESIGN 2.3)

# level 1 raised (bar, notification, tooltip), level 2 floating (launcher, quick panel, dialogs).
ELEVATION = {
    1: {"border": 1, "border_alpha": 0.25, "shadow_blur": 16, "shadow_y": 4, "shadow_alpha": 0.45},
    2: {"border": 1, "border_alpha": 0.35, "shadow_blur": 32, "shadow_y": 8, "shadow_alpha": 0.55},
}
# Opacity of surfaces drawn over the desktop (launcher, notifications, terminal) when the look has no own knob.
# Solid: a see-through panel is hard to read over a bright picture, so only a look's own knob goes below 1.
SURFACE_ALPHA = 1.0

# ---------------------------------------------------------------- motion (DESIGN 2.5)

# One rule for the whole desktop: hover 120 ms, open 240 ms, close 160 ms (closes always faster),
# one easing curve. animations.speed divides them; style "off" (or reduced motion) makes them 0.
QUICK_MS, STANDARD_MS, EXIT_MS = 120, 240, 160
FLASH_MS = 600                         # the bar's finite "flash" pulse (3 times, then still)
EASE_NAME = "moonrise"
EASE = (0.22, 1, 0.36, 1)
CSS_EASE = "cubic-bezier(0.22, 1, 0.36, 1)"
# Feel presets (animations.style) only stretch or shrink the same durations; bouncy adds an overshoot curve
# for windows opening and moving (nothing else). The window and workspace styles are Hyprland's names.
OVERSHOOT_NAME = "overshoot"
OVERSHOOT = (0.34, 1.4, 0.64, 1)
FEELS = {
    "calm": {"scale": 1.0, "window": "popin 96%", "workspace": "slidefade 15%", "overshoot": False},
    "snappy": {"scale": 0.6, "window": "popin 96%", "workspace": "slide", "overshoot": False},
    "bouncy": {"scale": 1.0, "window": "popin 80%", "workspace": "slidevert", "overshoot": True},
    "dramatic": {"scale": 1.8, "window": "gnomed", "workspace": "slidefadevert 40%", "overshoot": False},
    "drift": {"scale": 1.4, "window": "slide", "workspace": "slidefade 30%", "overshoot": False},
}


def motion(style, speed=1.0, reduce=False):
    """{"on", "quick", "standard", "exit", "feel"}: durations in ms after the feel and the user's speed.
    Off (style "off" or reduced motion) -> every duration 0. Exit stays shorter than standard."""
    if reduce or style not in FEELS:
        return {"on": False, "quick": 0, "standard": 0, "exit": 0, "feel": FEELS["calm"]}
    feel = FEELS[style]
    sp = speed if isinstance(speed, (int, float)) and not isinstance(speed, bool) and speed > 0 else 1.0
    k = feel["scale"] / sp
    quick = max(1, round(QUICK_MS * k))
    standard = max(2, round(STANDARD_MS * k))
    exit_ = max(1, min(standard - 1, round(EXIT_MS * k)))
    return {"on": True, "quick": quick, "standard": standard, "exit": exit_, "feel": feel}


def css_transition(m, props=("background-color", "color", "box-shadow"), which="quick"):
    """GTK CSS transition declaration for hover-type changes; "transition: none;" with motion off."""
    ms = m[which] if m["on"] else 0
    if not ms:
        return "transition: none;"
    return "transition: %s;" % ", ".join("%s %dms %s" % (p, ms, CSS_EASE) for p in props)


# ---------------------------------------------------------------- icons (DESIGN 2.6)

# Bar status icons. Plain shapes everyone knows (a Wi-Fi fan whose bars follow the signal, a speaker with waves
# by volume, a battery that empties, a sun for brightness), drawn from the symbols-only icon font Yutu ships
# (ICON_FONT; package ttf-nerd-fonts-symbols in desktop/full-moon/packages.txt and os/archiso/packages.x86_64).
# Code points are the font's Material Design set (U+F0000 private use area): never emoji, so they follow the
# role colours. The seal, workspace, power-mode and session glyphs stay Yutu's own text glyphs.
ICON_FONT = "Symbols Nerd Font"
ICON_SCALE = 1.2              # status icons are drawn 1.2x the bar's text size (owner, build #12 picture 17)
ICONS = {
    # Speaker: no wave / one wave / full waves by volume; crossed speaker when muted (also dimmed by .muted).
    "audio_levels": ["\U000F057F", "\U000F0580", "\U000F057E"],
    "audio": "\U000F057E", "audio_muted": "\U000F075F",
    "audio_none": "\U000F04C4",       # speaker with a slash: no speaker at all (only the stand-in output)
    # Wi-Fi fan: empty, then 1-4 bars by signal strength (Waybar picks by {signalStrength}).
    "wifi": ["\U000F092F", "\U000F091F", "\U000F0922", "\U000F0925", "\U000F0928"],
    "ethernet": "\U000F0200",          # network plug: wired
    "offline": "\U000F092E",           # crossed fan: no network
    "wifi_off": "\U000F092E",
    # Battery from empty to full (Waybar picks by {capacity}); a bolt battery while charging, a plug when full
    # on mains.
    "battery": ["\U000F008E", "\U000F007A", "\U000F007B", "\U000F007C", "\U000F007D", "\U000F007E",
                "\U000F007F", "\U000F0080", "\U000F0081", "\U000F0082", "\U000F0079"],
    "charging": "\U000F0084", "plugged": "\U000F06A5",
    # Brightness: a sun, fuller rays as it gets brighter.
    "brightness": ["\U000F00DE", "\U000F00DF", "\U000F00E0"],
    "bluetooth": "\U000F00AF", "bluetooth_off": "\U000F00B2", "bluetooth_connected": "\U000F00B1",
    # Power modes: a moon that fills up from Quiet over Balanced to Full speed (the names, the same as in the quick
    # panel, are render.POWER_NAMES; the keys are the power daemon's own profile names).
    "power": {"power-saver": "◔", "balanced": "◑", "performance": "◕", "default": "◑"},
    "dot": "●", "dot_active": "●", "dot_empty": "○",
    # Quick settings: sliders. A half moon stood here before and looked like the Balanced power mode beside it.
    "quick": "\U000F062E",
    # Notifications: a bell, crossed out while Do not disturb is on.
    "notify": "\U000F009A", "notify_off": "\U000F009B", "session": "⏻",
}

# ---------------------------------------------------------------- colours

_HEX = re.compile(r"^#[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?$")
COLOR_KEYS = ("background", "surface", "text", "muted", "accent", "accent2", "accent3", "urgent")
WHITE, BLACK = "#FFFFFF", "#000000"
# Fixed tints that some bar styles blend into the look's colours (paper, rice, wood, lacquer). They are art,
# kept here so no renderer carries its own colour numbers.
MATERIALS = {"paper": "#F3E7C9", "rice": "#FFF6E6", "wood": "#3A2416", "lacquer": "#FFF1D6"}

# role -> (look key it comes from, minimum contrast against canvas)
TEXT_MIN, MARK_MIN = 4.5, 3.0
GUARDED = {"text": TEXT_MIN, "muted": TEXT_MIN, "primary": MARK_MIN, "secondary": MARK_MIN,
           "highlight": MARK_MIN, "danger": MARK_MIN}
# (foreground role, background role, minimum): text drawn ON a filled role colour.
ON_PAIRS = (("on_primary_strong", "primary_strong", TEXT_MIN), ("on_primary", "primary", TEXT_MIN),
            ("on_secondary", "secondary", TEXT_MIN), ("on_highlight", "highlight", TEXT_MIN),
            ("on_danger", "danger", TEXT_MIN), ("text", "raised", TEXT_MIN), ("text", "overlay", TEXT_MIN))
ROLE_NAMES = ("canvas", "raised", "overlay", "text", "muted", "disabled", "primary", "primary_hover",
              "primary_press", "primary_strong", "secondary", "highlight", "danger", "on_primary",
              "on_primary_strong", "on_secondary", "on_highlight", "on_danger")


def rgb(h):
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def to_hex(r, g, b):
    return "#%02X%02X%02X" % tuple(max(0, min(255, round(v))) for v in (r, g, b))


def hex6(h):
    return "#" + h.lstrip("#")[:6].upper()


def mix(a, b, t):
    """a blended toward b: t=0 -> a, t=1 -> b. #RRGGBB."""
    ra, rb = rgb(a), rgb(b)
    return to_hex(*(x + (y - x) * t for x, y in zip(ra, rb)))


def luminance(h):
    """WCAG relative luminance."""
    def lin(c):
        c /= 255.0
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = rgb(h)
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def contrast(a, b):
    la, lb = luminance(a), luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def luma(h):
    """Perceived brightness 0..255 (the light/dark test Moon Mirror has always used: < 128 is dark)."""
    r, g, b = rgb(h)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def is_dark(h):
    return luma(h) < 128


def shade(h, amount, dark):
    """DESIGN 2.4: raised/overlay lighten on dark looks and darken on light looks."""
    return mix(h, WHITE if dark else BLACK, amount)


def ensure_contrast(fg, bg, minimum):
    """fg unchanged when it already reads on bg (a colour, or a list of colours it must read on at once);
    else moved toward white or black (whichever direction gets there first, in 5 % steps) until it does.
    Hue is kept as far as the minimum allows; if nothing reaches it, the best found is returned."""
    fg = hex6(fg)
    bgs = [hex6(b) for b in (bg if isinstance(bg, (list, tuple)) else [bg])]

    def score(c):
        return min(contrast(c, b) for b in bgs)

    if score(fg) >= minimum:
        return fg
    best = fg
    for step in range(1, 21):
        t = step / 20.0
        for target in (WHITE, BLACK):
            cand = mix(fg, target, t)
            if score(cand) >= minimum:
                return cand
            if score(cand) > score(best):
                best = cand
    return best


def readable_on(back, *choices, minimum=TEXT_MIN):
    """The first choice (in order of contrast) that reads on `back`, nudged until it does."""
    best = max((hex6(c) for c in choices), key=lambda c: contrast(c, back))
    return ensure_contrast(best, back, minimum)


def clean_colors(colors):
    """Every look colour key as #RRGGBB; missing or bad values become the default look's."""
    colors = colors if isinstance(colors, dict) else {}
    out = {}
    for k in COLOR_KEYS:
        v = colors.get(k)
        out[k] = hex6(v) if isinstance(v, str) and _HEX.match(v) else hex6(L.SCHEMA["colors." + k][0])
    return out


def roles(colors, dark=None):
    """Colour roles (DESIGN 2.4) from a look's colours, with the contrast guard. dark=None: by background.
    Returns a dict of #RRGGBB strings plus "dark" (bool) and "adjusted" ([(role, from, to)])."""
    c = clean_colors(colors)
    canvas = c["background"]
    dark = is_dark(canvas) if dark is None else bool(dark)
    r = {"canvas": canvas, "raised": shade(canvas, 0.06, dark), "overlay": shade(canvas, 0.10, dark)}
    # A mid-grey canvas can leave no text colour that reads on it and on surfaces shaded the usual way; then
    # the surfaces shade the other way (toward the side the text is not on).
    for flip in (False, True):
        r["raised"], r["overlay"] = shade(canvas, 0.06, dark != flip), shade(canvas, 0.10, dark != flip)
        backs = [canvas, r["raised"], r["overlay"]]
        if min(contrast(ensure_contrast(c["text"], backs, TEXT_MIN), b) for b in backs) >= TEXT_MIN:
            break
    adjusted = []
    source = {"text": "text", "muted": "muted", "primary": "accent", "secondary": "accent2",
              "highlight": "accent3", "danger": "urgent"}
    for role, key in source.items():
        want = c[key]
        # Text must also read on the raised/overlay surfaces (cards, menus, notifications).
        backs = [canvas, r["raised"], r["overlay"]] if role in ("text", "muted") else [canvas]
        got = ensure_contrast(want, backs, GUARDED[role])
        if got != want:
            adjusted.append((role, want, got))
        r[role] = got
    r["disabled"] = mix(r["muted"], canvas, 0.45)              # muted @ 55 %
    r["primary_strong"] = c["surface"]
    r["primary_hover"] = shade(r["primary"], 0.06, dark)
    r["primary_press"] = shade(r["primary"], 0.06, not dark)
    r["on_primary"] = readable_on(r["primary"], r["text"], canvas)
    r["on_primary_strong"] = readable_on(r["primary_strong"], r["text"], canvas)
    r["on_secondary"] = readable_on(r["secondary"], canvas, r["text"])
    r["on_highlight"] = readable_on(r["highlight"], r["text"], canvas)
    r["on_danger"] = readable_on(r["danger"], r["text"], canvas)
    # Terminal bright colours (kitty color9-12): the role lifted toward the text side.
    for role in ("danger", "secondary", "highlight", "primary"):
        r[role + "_bright"] = mix(r[role], WHITE if dark else BLACK, 0.25)
    r["dark"] = dark
    r["adjusted"] = adjusted
    return r


def check(r):
    """Every guarded pair as [(fg role, bg role, ratio, minimum)] that FAILS; [] = the look passes."""
    bad = []
    for role, minimum in GUARDED.items():
        ratio = contrast(r[role], r["canvas"])
        if ratio + 1e-9 < minimum:
            bad.append((role, "canvas", round(ratio, 2), minimum))
    for fg, bg, minimum in ON_PAIRS:
        ratio = contrast(r[fg], r[bg])
        if ratio + 1e-9 < minimum:
            bad.append((fg, bg, round(ratio, 2), minimum))
    return bad


def legacy(r):
    """The guarded roles under the old look key names, for code that still says c["accent"] (bar styles)."""
    return {"background": r["canvas"], "surface": r["primary_strong"], "text": r["text"], "muted": r["muted"],
            "accent": r["primary"], "accent2": r["secondary"], "accent3": r["highlight"], "urgent": r["danger"]}


def all_colors(r):
    """Every #RRGGBB the roles hold (tests: rendered files may use only these)."""
    return {v for k, v in r.items() if isinstance(v, str) and v.startswith("#")}


# ---------------------------------------------------------------- tile materials (HOME-AND-DESKTOP-DESIGN 7.3)

# What the game menu's tiles are made of. "auto" is not a material: the menu picks one of these for the look.
TILE_MATERIALS = ("porcelain", "lacquer", "paper", "neon")
TILE_KEYS = ("plate", "edge", "rim", "rim_px", "plate_text", "corner", "glint")


def tile_material(material, r):
    """The tokens of one tile material from the colour roles `r`: plate and edge (the body's face and side),
    rim and rim_px (the ring round the face), plate_text (letters on the plate), corner (the ring's bottom
    corners, "" = like the ring) and glint ("highlight" = a light that crosses the plate, "scan" = a thin
    line, "none"). An unknown name gives porcelain."""
    if material == "lacquer":
        plate = mix(r["primary_strong"], BLACK, 0.25)
        t = {"plate": plate, "edge": mix(r["primary_strong"], BLACK, 0.47), "rim": hex6(r["highlight"]),
             "rim_px": 2, "corner": "", "glint": "highlight"}
    elif material == "paper":
        plate = hex6(r["raised"])
        t = {"plate": plate, "edge": mix(plate, BLACK, 0.28), "rim": mix(plate, r["text"], 0.35),
             "rim_px": 1, "corner": "", "glint": "none"}
    elif material == "neon":
        plate = hex6(r["raised"])
        t = {"plate": plate, "edge": mix(plate, BLACK, 0.30), "rim": hex6(r["primary"]),
             "rim_px": 2, "corner": hex6(r["highlight"]), "glint": "scan"}
    else:
        plate = hex6(max((r["text"], r["canvas"]), key=luminance))
        t = {"plate": plate, "edge": mix(plate, BLACK, 0.18), "rim": hex6(r["primary_strong"]),
             "rim_px": 2, "corner": "", "glint": "highlight"}
    t["plate_text"] = hex6(max((r["text"], r["canvas"]), key=lambda c: contrast(c, plate)))
    return {k: t[k] for k in TILE_KEYS}


# ---------------------------------------------------------------- one look -> tokens

def _num(v, default, lo, hi):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi else default


def reduced_motion(eff):
    """True when motion must stop everywhere: animations.style "off", or animations.reduce_motion (a key the
    look may carry; missing = False)."""
    a = eff.get("animations", {}) if isinstance(eff, dict) else {}
    return a.get("style") == "off" or a.get("reduce_motion") is True


def look_is_dark(eff):
    """look.is_dark (appearance.mode) when look.py has it, else by the background colour."""
    fn = getattr(L, "is_dark", None)
    if fn is not None:
        try:
            return bool(fn(eff))
        except Exception:  # noqa: BLE001 - a broken key never stops rendering
            pass
    bg = eff.get("colors", {}).get("background", L.SCHEMA["colors.background"][0])
    return is_dark(bg if isinstance(bg, str) and _HEX.match(bg) else L.SCHEMA["colors.background"][0])


def build(eff):
    """All tokens for one effective look (render.effective output, or a cleaned look)."""
    f = eff.get("fonts", {})
    bar = eff.get("bar", {})
    a = eff.get("animations", {})
    w = eff.get("windows", {})
    default_size = L.SCHEMA["fonts.size"][0]
    scale = _num(f.get("size"), default_size, 6, 24) / float(default_size)
    default_bar = L.SCHEMA["bar.font_size"][0]
    bar_scale = scale * _num(bar.get("font_size"), default_bar, 8, 24) / float(default_bar)
    dark = look_is_dark(eff)
    r = roles(eff.get("colors", {}), dark)
    reduce = reduced_motion(eff)
    m = motion(a.get("style", "calm"), a.get("speed", 1.0), reduce)
    height = _num(bar.get("height"), L.SCHEMA["bar.height"][0], 20, 72)
    return {
        "roles": r, "dark": dark, "adjusted": r["adjusted"],
        "type": {k: max(8, round(v * scale)) for k, v in TYPE.items()},
        "bar_type": {k: max(8, round(v * bar_scale)) for k, v in TYPE.items()},
        "bar_icon_px": max(10, round(TYPE["body"] * bar_scale * ICON_SCALE)),
        "mono_px": max(8, round(MONO_PX * scale)),
        "gtk_pt": round(GTK_PT * scale * 2) / 2.0,
        "mono_pt": round(MONO_PT * scale * 2) / 2.0,
        "radius": radii(w.get("rounding", DEFAULT_ROUNDING)),
        "bar_radius": radii(w.get("rounding", DEFAULT_ROUNDING), int(height)),
        "space": SPACE,
        "motion": m, "reduce_motion": reduce,
        "fonts": {"ui": f.get("ui") or L.SCHEMA["fonts.ui"][0], "mono": f.get("mono") or L.SCHEMA["fonts.mono"][0],
                  "title": f.get("title") or L.SCHEMA["fonts.title"][0]},
    }


def pt(v):
    """10.0 -> "10", 10.5 -> "10.5" (font descriptions)."""
    return ("%.1f" % v).rstrip("0").rstrip(".")
