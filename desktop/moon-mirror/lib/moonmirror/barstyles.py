"""Extra bar (Waybar) styles for Moon Mirror: neon, terminal, glass, lattice, scroll, pagoda, tactical.

Pure functions, no files written. render.py keeps writing the shared base CSS (fonts, workspace colours,
module colours, the dock) and APPENDS bar_css(...) after it; later rules with a more specific selector win.

    base_style(style)                 -> the old style ("floating"/"attached"/"islands"/"pill") whose
                                         margins/radius the base CSS and waybar_config should use
    bar_css(style, colors, opts)      -> CSS text to append, or "" for the old four styles
    module_format(style, name, conf)  -> a copy of one module's Waybar config with format tweaks
    layer_rules(style, blur_on)       -> Hyprland Lua lines (only "glass" needs one: compositor blur)
    opts_from_look(eff)               -> opts dict built from an effective look, with safe fallbacks

Cost (all styles): zero processes, zero polling. The CSS is parsed once when Waybar starts. Gradients,
borders, box-shadow and text-shadow are drawn only when GTK redraws a module (when its text changes, e.g.
the clock once a minute), so a static style costs the same as the plain bar. Motion is limited to:
  "off"   nothing moves.
  "hover" (default) the desktop's quick transition (tokens.py: 120 ms, "moonrise" curve, scaled by the
          animation speed) when the pointer enters/leaves a button: frames only during the transition.
  "flash" "hover" plus a FINITE glow (3 x 0.6 s) when a workspace becomes active or urgent, then idle.
No style uses an infinite animation, so nothing redraws at rest. Game mode should drop "bar_motion",
which turns motion "off"; glass also loses its blur when game mode drops "blur" (see layer_rules).

What GTK3 CSS can do here (Waybar 0.16 is built on gtkmm-3.0, checked in Waybar's meson.build):
  supported: linear-gradient / repeating-linear-gradient, several background layers with
  background-size/position/repeat, box-shadow (incl. inset), text-shadow, border-style double/dashed/
  dotted, per-corner elliptical border-radius, letter-spacing, font-variant (small-caps), @keyframes,
  transition, :hover / :not().  Not supported: clip-path, transform, text-transform, calc(), ::before/
  ::after.  Source: https://docs.gtk.org/gtk3/css-properties.html and
  https://docs.gtk.org/gtk3/css-overview.html.  So "angled" and "curved" shapes below are faked with
  hard-stop gradients and elliptical radii, and upper-case text is done in module_format instead.

Waybar facts used (read from Waybar master src/bar.cpp and src/ALabel.cpp, Dec 2026):
  the bar window is named "waybar" and gets the config "name" as a CSS class, so the bar is
  "window#waybar.yutu-bar"; the layer-shell namespace is the config "name" ("yutu-bar"); every module
  label has the class "module"; workspace buttons get .active/.empty/.urgent/.visible.

All art here is drawn in code and is original. Colours are the look's colour roles after the contrast
guard (tokens.roles), radii come from windows.rounding (tokens.radii), paddings sit on the 4 px grid and
durations are the motion tokens, so every style agrees with the rest of the desktop. The seal (玉兔) is the
look's highlight colour; the few fixed tints (paper, rice, wood) are tokens.MATERIALS.
"""

import re

from . import look as L
from . import tokens as T

STYLES = ("neon", "terminal", "glass", "lattice", "scroll", "pagoda", "tactical")
MOTIONS = ("off", "hover", "flash")

# Geometry the base renderer should use for each new style (margins, outer radius, islands layout).
_BASE = {"neon": "floating", "terminal": "attached", "glass": "floating", "lattice": "floating",
         "scroll": "floating", "pagoda": "islands", "tactical": "attached"}

BAR = "window#waybar.yutu-bar"

# A bar at the left or right edge: the pixels a style draws beside its items, both sides together, and the frame of
# the seal alone. render._side_css takes them off the thickness the look asks for. Lattice: the bar's own frame and
# the inner one; pagoda: the ridge of its middle island; tactical: the bar's line and the line of each item.
SIDE_FRAME = {"floating": 2, "pill": 2, "islands": 2, "attached": 0, "neon": 1, "terminal": 1, "glass": 2,
              "lattice": 8, "scroll": 0, "pagoda": 4, "tactical": 2}
SEAL_FRAME = {"glass": 2, "lattice": 4, "scroll": 4, "pagoda": 4}
_HEX = re.compile(r"^#[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?$")
_COLOR_KEYS = T.COLOR_KEYS
_FONT_OK = L.FONT_OK


# ---------------------------------------------------------------- small helpers (no render import: no cycle)

def _rgb(hex_color):
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _rgba(hex_color, alpha=1.0):
    r, g, b = _rgb(hex_color)
    return "rgba(%d, %d, %d, %.3g)" % (r, g, b, max(0.0, min(1.0, alpha)))


def _mix(a, b, t):
    """Blend two colours: t=0 -> a, t=1 -> b. Returns #RRGGBB."""
    ra, rb = _rgb(a), _rgb(b)
    return "#%02X%02X%02X" % tuple(round(x + (y - x) * t) for x, y in zip(ra, rb))


def _luma(hex_color):
    r, g, b = _rgb(hex_color)
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255


def _css_str(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ") + '"'


def _font(name, fallback):
    return name if isinstance(name, str) and _FONT_OK.match(name) else fallback


def clean_colors(colors):
    """Every key the styles need, each a valid #RRGGBB; bad or missing values fall back to the defaults."""
    colors = colors if isinstance(colors, dict) else {}
    out = {}
    for k in _COLOR_KEYS:
        v = colors.get(k)
        out[k] = v[:7].upper() if isinstance(v, str) and _HEX.match(v) else L.SCHEMA["colors." + k][0]
    return out


def clean_opts(opts):
    """Fill and range-check opts; anything wrong becomes the default."""
    opts = opts if isinstance(opts, dict) else {}

    def number(key, lo, hi, default, integer=False):
        v = opts.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
            return default
        return int(v) if integer else float(v)

    fonts = opts.get("fonts") if isinstance(opts.get("fonts"), dict) else {}
    dark = opts.get("dark")
    return {
        "opacity": number("opacity", 0.0, 1.0, 0.92),
        "font_size": number("font_size", 8, 24, 13, True),
        "glow": number("glow", 0.0, 1.0, 0.6),
        "motion": opts.get("motion") if opts.get("motion") in MOTIONS else "hover",
        "position": opts.get("position") if opts.get("position") in ("top", "bottom", "left", "right") else "top",
        "fonts": {"ui": _font(fonts.get("ui"), L.SCHEMA["fonts.ui"][0]),
                  "mono": _font(fonts.get("mono"), L.SCHEMA["fonts.mono"][0]),
                  "title": _font(fonts.get("title"), L.SCHEMA["fonts.title"][0])},
        # Shared tokens: windows.rounding (radius scale), animations.speed (durations), light/dark.
        "rounding": number("rounding", 0, 40, T.DEFAULT_ROUNDING, True),
        "speed": number("speed", 0.25, 4.0, 1.0),
        "dark": dark if isinstance(dark, bool) else None,
    }


def opts_from_look(eff):
    """Build opts from an effective look. Works before the new keys exist in look.SCHEMA."""
    bar = eff.get("bar", {})
    motion = bar.get("motion", "hover")
    if "bar_motion" in eff.get("_drops", ()) or eff.get("animations", {}).get("style") == "off":
        motion = "off"
    return clean_opts({"opacity": bar.get("opacity"), "font_size": bar.get("font_size"),
                       "glow": bar.get("glow", 0.6), "motion": motion, "position": bar.get("position"),
                       "fonts": eff.get("fonts", {}), "rounding": eff.get("windows", {}).get("rounding"),
                       "speed": eff.get("animations", {}).get("speed"),
                       "dark": T.look_is_dark(eff) if eff.get("colors") else None})


def base_style(style):
    """Old style whose geometry render.py should use; an old style maps to itself, unknown -> floating."""
    if style in ("floating", "attached", "islands", "pill"):
        return style
    return _BASE.get(style, "floating")


def _vertical(o):
    return o["position"] in ("left", "right")


def _edge(o):
    """The side of each module that faces away from the screen edge (where underlines go)."""
    return {"top": "bottom", "bottom": "top", "left": "right", "right": "left"}[o["position"]]


def _glow(color, strength, radius=6):
    """text-shadow glow; strength 0 -> none. Static: drawn only with the text."""
    if strength <= 0:
        return "none"
    return "0 0 %dpx %s" % (max(1, round(radius * strength)), _rgba(color, 0.35 + 0.55 * strength))


def _motion(o, glow_color, urgent):
    """Shared motion rules (tokens.py motion). Never infinite: hover = transitions only, flash adds 3 finite
    pulses."""
    if o["motion"] == "off":
        return ["%s * { transition: none; animation: none; }" % BAR]
    m = T.motion("calm", o["speed"])
    out = ["%s #workspaces button, %s .module { %s }" % (BAR, BAR, T.css_transition(m))]
    if o["motion"] == "flash":
        flash = max(1, round(T.FLASH_MS / o["speed"]))
        out += ["@keyframes yutu-flash { from { box-shadow: 0 0 %dpx %s; } to { box-shadow: 0 0 0 transparent; } }"
                % (T.S3, _rgba(glow_color, 0.9)),
                "@keyframes yutu-alarm { from { background-color: %s; } to { background-color: transparent; } }"
                % _rgba(urgent, 0.8),
                "%s #workspaces button.active { animation: yutu-flash %dms %s 3; }" % (BAR, flash, T.CSS_EASE),
                "%s #workspaces button.urgent { animation: yutu-alarm %dms %s 3 alternate; }" % (
                    BAR, flash, T.CSS_EASE)]
    return out


def _seal(c, o, title_font):
    """The 玉兔 label as a square seal stamp in the look's highlight colour (Chinese styles)."""
    seal, ink = c["accent3"], c["on_highlight"]
    return ("%s #custom-yutu { background: %s; color: %s; font-family: %s, %s;"
            " border: 2px solid %s; border-radius: %dpx; padding: 0 %dpx; margin: %dpx %dpx;"
            " box-shadow: inset 0 0 0 1px %s; }" % (BAR, seal, ink, _css_str(title_font), T.FONT_FALLBACK_TITLE,
                                                   _mix(seal, T.BLACK, 0.25), o["radius"]["control"], T.S2,
                                                   T.S1, T.S2, _rgba(ink, 0.55)))


# ---------------------------------------------------------------- the styles

def _neon(c, o):
    """Neon HUD: dark smoked bar, module groups as slanted plates (hard-stop gradients at 112 deg fake the
    angled ends), a two-tone glowing underline under each module (accent -> accent2), glowing text.
    Palette is the look's own accent/accent2, not a fixed one."""
    bg = _mix(c["background"], T.BLACK, 0.35)
    plate = _rgba(_mix(c["background"], c["accent"], 0.12), max(0.55, o["opacity"]))
    a1, a2, edge = c["accent"], c["accent2"], _edge(o)
    cut = T.S2
    if _vertical(o):
        plates = ("background-image: linear-gradient(202deg, transparent %dpx, %s %dpx),"
                  " linear-gradient(22deg, transparent %dpx, %s %dpx);"
                  " background-size: 100%% 51%%, 100%% 51%%; background-position: top, bottom;"
                  % (cut, plate, cut, cut, plate, cut))
    else:
        plates = ("background-image: linear-gradient(112deg, transparent %dpx, %s %dpx),"
                  " linear-gradient(292deg, transparent %dpx, %s %dpx);"
                  " background-size: 51%% 100%%, 51%% 100%%; background-position: left, right;"
                  % (cut, plate, cut, cut, plate, cut))
    line = {"bottom": "inset 0 -2px 0 %s", "top": "inset 0 2px 0 %s",
            "right": "inset -2px 0 0 %s", "left": "inset 2px 0 0 %s"}[edge]
    return [
        "%s { background: %s; border: none; border-%s: 1px solid %s; }" % (
            BAR, _rgba(bg, o["opacity"]), edge, _rgba(a1, 0.55)),
        "%s .modules-left, %s .modules-center, %s .modules-right { %s background-repeat: no-repeat;"
        " background-color: transparent; padding: 0 %dpx; }" % (BAR, BAR, BAR, plates, T.S4),
        "%s .module { color: %s; text-shadow: %s; padding: 0 %dpx; margin: %dpx 0; box-shadow: %s; }" % (
            BAR, c["text"], _glow(a1, o["glow"]), T.S2, T.S1, line % _rgba(a2, 0.55)),
        "%s .module:hover { box-shadow: %s, 0 %dpx %dpx -%dpx %s; }" % (BAR, line % a1, T.S1, T.S3, T.S2,
                                                                     _rgba(a1, 0.9)),
        "%s #custom-yutu { background: transparent; color: %s; text-shadow: %s; letter-spacing: 2px; }" % (
            BAR, a1, _glow(a1, o["glow"], 9)),
        "%s #workspaces button { color: %s; background: transparent; border-radius: 0; margin: %dpx 0;"
        " box-shadow: %s; }" % (BAR, c["muted"], T.S1, line % _rgba(c["muted"], 0.25)),
        "%s #workspaces button.active { color: %s; background: %s; text-shadow: %s; box-shadow: %s; }" % (
            BAR, a1, _rgba(a1, 0.14), _glow(a1, o["glow"], 8), line % a1),
        "%s #workspaces button.urgent { color: %s; box-shadow: %s; }" % (BAR, c["urgent"], line % c["urgent"]),
        "%s #workspaces button:hover { background: %s; }" % (BAR, _rgba(a2, 0.18)),
    ]


def _terminal(c, o):
    """Terminal strip: monospace, phosphor text with a soft glow, faint static scanlines, dashed rule.
    Brackets around modules come from module_format."""
    ink = c["accent2"]
    bg = _mix(c["background"], T.BLACK, 0.55)
    scan = _rgba(ink, 0.05)
    dirn = "to right" if _vertical(o) else "to bottom"
    return [
        "%s { background-color: %s; background-image: repeating-linear-gradient(%s, transparent 0px,"
        " transparent 2px, %s 2px, %s 3px); border: none; border-%s: 1px dashed %s; }" % (
            BAR, _rgba(bg, max(0.8, o["opacity"])), dirn, scan, scan, _edge(o), _rgba(ink, 0.5)),
        "%s * { font-family: %s, monospace; }" % (BAR, _css_str(o["fonts"]["mono"])),
        "%s .module, %s #custom-yutu { color: %s; background: transparent; text-shadow: %s; padding: 0 %dpx;"
        " margin: 0; border-radius: 0; font-size: %dpx; }" % (
            BAR, BAR, ink, _glow(ink, o["glow"], 5), T.S2, o["mono_px"]),
        "%s .module:hover { background: %s; }" % (BAR, _rgba(ink, 0.12)),
        "%s #custom-yutu { color: %s; }" % (BAR, c["accent"]),
        "%s #workspaces button { color: %s; background: transparent; border-radius: 0; margin: 0;"
        " padding: 0 %dpx; }" % (BAR, _rgba(ink, 0.5), T.S1),
        "%s #workspaces button.empty { color: %s; }" % (BAR, _rgba(ink, 0.25)),
        "%s #workspaces button.active { color: %s; background: %s; text-shadow: none; }" % (
            BAR, T.readable_on(ink, bg, c["text"]), ink),
        "%s #workspaces button.urgent { color: %s; background: %s; }" % (BAR, c["on_danger"], c["urgent"]),
        "%s #battery.critical, %s #temperature.critical { color: %s; text-shadow: %s; }" % (
            BAR, BAR, c["urgent"], _glow(c["urgent"], o["glow"], 5)),
    ]


def _glass(c, o):
    """Frosted glass: a see-through tint, a bright top rim and an inner highlight. The frost itself is the
    compositor's blur, switched on for this layer by layer_rules() (costs one blur pass of the bar area,
    only when something behind it changes)."""
    tint = _rgba(c["background"], min(o["opacity"], 0.42))
    return [
        "%s { background-color: %s; background-image: linear-gradient(to bottom, %s, transparent 60%%);"
        " border: 1px solid %s; border-top-color: %s;"
        " box-shadow: inset 0 1px 0 %s; }" % (
            BAR, tint, _rgba(c["text"], 0.10), _rgba(c["text"], 0.14), _rgba(c["text"], 0.32),
            _rgba(c["text"], 0.10)),
        "%s .module { color: %s; text-shadow: 0 1px 2px %s; border-radius: %dpx; margin: %dpx 0; }" % (
            BAR, c["text"], _rgba(c["background"], 0.6), o["radius"]["inner"], T.S1),
        "%s .module:hover { background: %s; }" % (BAR, _rgba(c["text"], 0.10)),
        "%s #custom-yutu { background: %s; border: 1px solid %s; }" % (
            BAR, _rgba(c["text"], 0.10), _rgba(c["text"], 0.18)),
        "%s #workspaces button.active { color: %s; background: %s; box-shadow: inset 0 1px 0 %s; }" % (
            BAR, c["text"], _rgba(c["accent"], 0.45), _rgba(c["text"], 0.35)),
    ]


def _lattice(c, o):
    """Window lattice: a carved-wood bar with a lattice border band drawn by two repeating gradients
    (a grid of short posts and rails), double-line module frames, and a cinnabar seal for 玉兔."""
    wood = _mix(c["background"], T.MATERIALS["wood"], 0.35)
    rail = _rgba(_mix(c["accent3"], c["text"], 0.25), 0.75)
    edge = _edge(o)
    if _vertical(o):
        band = ("repeating-linear-gradient(to bottom, %s 0px, %s 2px, transparent 2px, transparent 8px),"
                " linear-gradient(to right, %s, %s)" % (rail, rail, rail, rail))
        size = "5px 100%, 1px 100%"
        pos = "%s, %s" % (edge, edge)
        side, rung = 0, "top"          # no room beside the items; the line between two desktops lies across the bar
    else:
        band = ("repeating-linear-gradient(to right, %s 0px, %s 2px, transparent 2px, transparent 8px),"
                " linear-gradient(to right, %s, %s)" % (rail, rail, rail, rail))
        size = "100% 5px, 100% 1px"
        pos = "%s, %s" % (edge, edge)
        side, rung = T.S1, "left"
    return [
        "%s { background-color: %s; background-image: %s; background-size: %s; background-position: %s;"
        " background-repeat: no-repeat; border: 3px double %s; }" % (
            BAR, _rgba(wood, max(0.75, o["opacity"])), band, size, pos, rail),
        "%s .modules-left, %s .modules-center, %s .modules-right { border: 1px solid %s; border-radius: 0;"
        " margin: %dpx %dpx; padding: 0 %dpx; box-shadow: inset 0 0 0 2px %s, inset 0 0 0 3px %s; }" % (
            BAR, BAR, BAR, rail, T.S1, side, T.S1, _rgba(wood, 1.0), _rgba(c["accent3"], 0.35)),
        "%s .module { color: %s; padding: 0 %dpx; }" % (BAR, _mix(c["text"], T.MATERIALS["lacquer"], 0.2), T.S2),
        "%s .module:hover { background: %s; }" % (BAR, _rgba(c["accent3"], 0.18)),
        _seal(c, o, o["fonts"]["title"]),
        "%s #workspaces button { border-radius: 0; margin: %dpx 0; border-%s: 1px solid %s; }" % (
            BAR, T.S1, rung, _rgba(c["accent3"], 0.3)),
        "%s #workspaces button.active { color: %s; background: %s; }" % (BAR, c["on_highlight"], c["accent3"]),
    ]


def _scroll(c, o):
    """Hand scroll: paper-coloured bar with ink text and a rolled wooden end at each side (shaded
    cylinders from gradients). Paper and ink come from the look's text/background, so dark looks get
    rice paper with black ink."""
    paper = _mix(c["text"], T.MATERIALS["paper"], 0.35)
    ink = T.ensure_contrast(_mix(c["background"], T.BLACK, 0.3), paper, T.TEXT_MIN)
    dark, light = _mix(c["accent3"], T.BLACK, 0.45), _mix(c["accent3"], T.WHITE, 0.25)
    if _vertical(o):
        roll = "linear-gradient(to right, %s, %s 50%%, %s)" % (dark, light, dark)
        bgimg = "%s, %s, linear-gradient(to bottom, %s, %s)" % (roll, roll, _mix(paper, ink, 0.06), paper)
        size, pos, pad = "100%% %dpx, 100%% %dpx, 100%% 100%%" % (T.S3, T.S3), "top, bottom, center", \
            "padding: %dpx 0;" % T.S4
    else:
        roll = "linear-gradient(to bottom, %s, %s 50%%, %s)" % (dark, light, dark)
        bgimg = "%s, %s, linear-gradient(to right, %s, %s 8%%, %s 92%%, %s)" % (
            roll, roll, _mix(paper, ink, 0.08), paper, paper, _mix(paper, ink, 0.08))
        size, pos, pad = "%dpx 100%%, %dpx 100%%, 100%% 100%%" % (T.S3, T.S3), "left, right, center", \
            "padding: 0 %dpx;" % T.S4
    return [
        "%s { background-color: %s; background-image: %s; background-size: %s; background-position: %s;"
        " background-repeat: no-repeat; border: none; border-radius: %dpx; %s"
        " box-shadow: 0 2px %dpx %s; }" % (BAR, paper, bgimg, size, pos, o["radius"]["control"], pad, T.S2,
                                          _rgba(T.BLACK, 0.35)),
        "%s .module { color: %s; text-shadow: none; }" % (BAR, ink),
        "%s .module:hover { background: %s; }" % (BAR, _rgba(ink, 0.08)),
        # The clock keeps the interface font with tabular figures: the brush is for the seal only.
        "%s #clock { font-family: %s, %s; color: %s; %s }" % (
            BAR, _css_str(o["fonts"]["ui"]), T.FONT_FALLBACK_UI, ink, T.TABULAR),
        _seal(c, o, o["fonts"]["title"]),
        "%s #workspaces button { color: %s; background: transparent; }" % (BAR, _rgba(ink, 0.55)),
        "%s #workspaces button.empty { color: %s; }" % (BAR, _rgba(ink, 0.3)),
        "%s #workspaces button.active { color: %s; background: transparent; border-radius: 0;"
        " box-shadow: inset 0 -2px 0 %s; }" % (BAR, ink, c["accent3"]),
        "%s #workspaces button.urgent { color: %s; }" % (BAR, T.ensure_contrast(c["urgent"], paper, T.MARK_MIN)),
    ]


def _pagoda(c, o):
    """Pagoda: transparent bar, three islands. The centre island is a roof: a thick ridge on the outer
    edge and wide, shallow elliptical corners so the ends sweep out like eaves; side islands are lower
    tiled halls with a thin ridge. Uses the islands geometry from the base renderer."""
    roof = _mix(c["background"], c["surface"], 0.35)
    ridge, tile = c["accent"], _rgba(c["accent"], 0.18)
    edge = _edge(o)
    outer = {"bottom": "top", "top": "bottom", "left": "right", "right": "left"}[edge]   # side facing the screen edge
    if _vertical(o):
        eave = "border-radius: %dpx / %dpx;" % (T.S3, T.S6)
        tiles = "repeating-linear-gradient(to bottom, transparent 0px, transparent %dpx, %s %dpx, %s %dpx)" % (
            T.S2, tile, T.S2, tile, T.S2 + 1)
    else:
        eave = "border-radius: %dpx / %dpx;" % (T.S6, T.S3)   # wide, shallow: eaves
        tiles = "repeating-linear-gradient(to right, transparent 0px, transparent %dpx, %s %dpx, %s %dpx)" % (
            T.S2, tile, T.S2, tile, T.S2 + 1)
    return [
        "%s { background: transparent; border: none; }" % BAR,
        "%s .modules-left, %s .modules-right { background-color: %s; background-image: %s;"
        " border: none; border-%s: 2px solid %s; border-radius: %dpx; margin: %dpx 0; padding: 0 %dpx; }" % (
            BAR, BAR, _rgba(roof, o["opacity"]), tiles, outer, _rgba(ridge, 0.7), o["radius"]["control"], T.S1,
            T.S2),
        "%s .modules-center { background-color: %s; background-image: %s; border: none;"
        " border-%s: %dpx solid %s; %s padding: 0 %dpx; box-shadow: 0 %dpx %dpx -%dpx %s; }" % (
            BAR, _rgba(roof, max(0.6, o["opacity"])), tiles, outer, T.S1, ridge, eave, T.S6, T.S1, T.S2, T.S1,
            _rgba(T.BLACK, 0.55)),
        "%s .modules-center .module { color: %s; }" % (BAR, c["text"]),
        "%s .module:hover { background: %s; }" % (BAR, _rgba(ridge, 0.2)),
        _seal(c, o, o["fonts"]["title"]),
        "%s #workspaces button.active { color: %s; background: %s; border-radius: %dpx; }" % (
            BAR, c["on_highlight"], c["accent3"], o["radius"]["inner"]),
    ]


def _tactical(c, o):
    """Tactical: dense attached strip, small caps, letter-spaced, hairline separators and corner ticks
    drawn with gradients. Upper-case labels come from module_format."""
    bg = _mix(c["background"], T.BLACK, 0.25)
    hair = _rgba(c["muted"], 0.35)
    tick = _rgba(c["accent"], 0.9)
    size = max(8, o["font_size"] - 2)
    return [
        "%s { background-color: %s; border: none; border-%s: 1px solid %s; }" % (
            BAR, _rgba(bg, max(0.85, o["opacity"])), _edge(o), hair),
        "%s * { font-size: %dpx; font-variant: small-caps; letter-spacing: 1px; }" % (BAR, size),
        "%s .module { color: %s; padding: 0 %dpx; margin: 0; border-radius: 0; border-left: 1px solid %s;"
        " background-image: linear-gradient(%s, %s), linear-gradient(%s, %s);"
        " background-size: 5px 1px, 1px 5px; background-position: left top, left top;"
        " background-repeat: no-repeat; }" % (BAR, c["text"], T.S2, hair, tick, tick, tick, tick),
        "%s .module:hover { background-color: %s; }" % (BAR, _rgba(c["accent"], 0.14)),
        # "YUTU" is Latin: the interface font, never the brush (DESIGN 2.1).
        "%s #custom-yutu { color: %s; background-color: transparent; margin: 0; font-weight: bold;"
        " font-family: %s, %s; }" % (BAR, c["accent"], _css_str(o["fonts"]["ui"]), T.FONT_FALLBACK_UI),
        "%s #workspaces button { color: %s; padding: 0 %dpx; margin: %dpx 0; border-radius: 0; }" % (
            BAR, c["muted"], T.S1, T.S1),
        "%s #workspaces button.active { color: %s; background: %s; }" % (BAR, c["on_primary"], c["accent"]),
        "%s #workspaces button.urgent { color: %s; background: %s; }" % (BAR, c["on_danger"], c["urgent"]),
        "%s #battery.warning { color: %s; }" % (BAR, c["accent3"]),
        "%s #battery.critical, %s #temperature.critical { color: %s; font-weight: bold; }" % (
            BAR, BAR, c["urgent"]),
    ]


_BUILDERS = {"neon": _neon, "terminal": _terminal, "glass": _glass, "lattice": _lattice,
             "scroll": _scroll, "pagoda": _pagoda, "tactical": _tactical}
_GLOW_OF = {"neon": "accent", "terminal": "accent2", "glass": "text", "lattice": "accent3",
            "scroll": "accent3", "pagoda": "accent", "tactical": "accent"}


def bar_css(style, colors, opts=None):
    """CSS to append after render.waybar_css for one of STYLES; "" for any other style (old styles keep
    the base CSS unchanged). Colours/opts are re-checked here, so bad values fall back to defaults."""
    if style not in _BUILDERS:
        return ""
    o = clean_opts(opts)
    o["radius"] = T.radii(o["rounding"])
    o["mono_px"] = max(8, round(T.MONO_PX * o["font_size"] / float(L.SCHEMA["bar.font_size"][0])))
    ro = T.roles(clean_colors(colors), o["dark"])
    c = T.legacy(ro)
    c.update({k: ro[k] for k in ("on_primary", "on_highlight", "on_danger", "raised")})
    out = ["/* bar style: %s */" % style]
    out += _BUILDERS[style](c, o)
    out += _motion(o, c[_GLOW_OF[style]], c["urgent"])
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- per-module format tweaks

_FORMAT_KEY = re.compile(r"^format(-[a-z0-9-]+)?$")
_SKIP_MODULES = ("tray", "spacer", "workspaces")
_YUTU_LABEL = {"terminal": "yutu:~$", "tactical": "YUTU", "lattice": "玉兔", "scroll": "玉兔", "pagoda": "玉兔",
               "neon": "玉兔"}


def upper_outside_fields(fmt):
    """Upper-case literal text but leave Waybar {fields} (and strftime like {:%H:%M}) exactly as they are.
    "{{" and "}}" are literal braces in Waybar formats and are kept."""
    out, i, n = [], 0, len(fmt)
    while i < n:
        ch = fmt[i]
        if fmt.startswith("{{", i) or fmt.startswith("}}", i):
            out.append(fmt[i:i + 2])
            i += 2
        elif ch == "{":
            j = fmt.find("}", i)
            if j < 0:
                out.append(fmt[i:])
                break
            out.append(fmt[i:j + 1])
            i = j + 1
        else:
            out.append(ch.upper())
            i += 1
    return "".join(out)


def module_format(style, name, conf, upright=False):
    """A copy of one module's Waybar config with this style's text tweaks; conf is never changed in place.
      terminal: every format-like value wrapped as "[ ... ]"; 玉兔 label becomes a prompt.
      tactical: literal words upper-cased (GTK3 CSS has no text-transform); label "YUTU".
      lattice/scroll/pagoda: label is the bare 玉兔 seal.  neon/glass: label only (neon).
    upright (a bar at the left or right edge): no brackets and the seal as given, because both are too wide there.
    The window title gets no brackets either: with no window open they would stand there with nothing in them.
    Waybar fields such as {volume} are never altered. Unknown style -> unchanged copy."""
    new = dict(conf) if isinstance(conf, dict) else {}
    if style not in _BUILDERS or name in _SKIP_MODULES:
        return new
    if name == "yutu" and style in _YUTU_LABEL:
        if not upright:
            new["format"] = _YUTU_LABEL[style]
        return new
    brackets = style == "terminal" and not upright and name != "window"
    for key, val in list(new.items()):
        if not (_FORMAT_KEY.match(key) and isinstance(val, str)):
            continue
        if brackets:
            new[key] = "[" + val + "]"
        elif style == "tactical":
            new[key] = upper_outside_fields(val)
    if brackets and new.get("return-type") == "json" and "format" not in new:
        new["format"] = "[{}]"          # custom JSON modules: {} is their text
    return new


# ---------------------------------------------------------------- compositor rules

def _lua_str(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def layer_rules(style, blur_on=True):
    """Hyprland 0.57 Lua lines for this style. Only glass needs one: blur behind the bar's layer.
    Syntax and the blur / ignore_alpha effects are from https://wiki.hypr.land/0.57.0/configuring/core/
    rules/layer-rules/ ; the namespace is Waybar's config "name" (Waybar src/bar.cpp,
    gtk_layer_set_namespace). ignore_alpha keeps the fully clear rounded corners from being blurred.
    Pass blur_on=False when window blur is off or dropped by game mode: then no rule, no cost."""
    if style != "glass" or not blur_on:
        return []
    return ["hl.layer_rule({ name = %s, match = { namespace = %s }, blur = true, ignore_alpha = 0.05 })"
            % (_lua_str("yutu-bar-glass"), _lua_str("^yutu-bar$"))]
