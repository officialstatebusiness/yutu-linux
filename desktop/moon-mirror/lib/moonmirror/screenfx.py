"""Screen FX: whole-screen effects drawn by Hyprland itself (no extra process).

Hyprland runs at most ONE fragment shader over the finished picture (decoration:screen_shader). This module
combines the effects the user picked into one generated shader, with every strength and colour written into
the source as a constant, so the shader has no settings to read at run time.

Facts checked in the Hyprland v0.57.2 source (github.com/hyprwm/Hyprland, tag v0.57.2):
- src/config/values/ConfigValues.cpp: "decoration:screen_shader" (string path, default empty) and
  "debug:damage_tracking" (0 disable, 1 monitor, 2 full; default 2).
- src/render/OpenGL.cpp applyScreenShader(): a shader starting "#version 320 es" gets the 3.20 vertex shader,
  anything else the "#version 300 es" one (src/render/shaders/glsl/tex300.vert, which outputs v_texcoord).
  A relative path is taken relative to the main config file.
- Same file: if the shader uses the uniform `time` while debug:damage_tracking is not 0, Hyprland shows an
  error and feeds time = 0. With damage tracking 0 the WHOLE screen is redrawn every frame at the monitor's
  refresh rate ("will *massively* increase GPU utilization"). There is no way to cap that frame rate from the
  shader. So motion is off by default, is one clear switch, and game mode and battery power turn it off.
- src/render/Shader.cpp: uniforms `tex` (the frame), `fullSize` (monitor size in pixels), `time`.
- src/config/lua/ConfigManager.cpp: every option is reset to its default on reload, so leaving the
  screen_shader / damage_tracking keys out of the generated Lua is how effects are switched off.

Cost (estimated, not measured on the laptop): with damage tracking on, Hyprland only repaints what changed, so
an idle desktop costs exactly nothing. Each repaint gets one extra full-resolution pass over the changed area;
every effect here is a few dozen arithmetic operations per pixel (no loops, no textures except the frame), well
under 1 ms per full 1440p frame on an integrated GPU. The hologram foil is the heaviest (~170 ops per pixel,
~0.5-1 ms per full 1600p repaint), still nothing at idle. Warping effects (CRT curve, chromatic edge) read pixels
from other places, so they ask for damage_tracking = 1 (repaint the whole monitor when anything changes; still
zero at idle). Motion asks for damage_tracking = 0 (full repaint every frame: real GPU and battery cost).

Hologram foil and the viewer position (16 Dec 2026, read in the same v0.57.2 source; nothing run in Hyprland):
- A screen shader can NOT get custom uniforms. src/render/Shader.cpp CShader::getUniformLocations() looks up a
  fixed list of names (the comment there says "this however hardcodes the name now"), and
  src/render/OpenGL.cpp renderScreenShaderInternal() sets only time, wl_output, fullSize and the pointer_*
  values (pointer ones only when damage_tracking is 0). No plugin-free way to add u_view.
- Re-setting the option recompiles. src/config/lua/bindings/LuaBindingsConfigRules.cpp: a value set at run time
  (hyprctl eval 'hl.config({...})') calls scheduleRefresh(refreshBits) every time, even for the same path;
  PropRefresher.cpp then sets m_reloadScreenShader and damages every monitor; on the next frame
  OpenGL.cpp applyScreenShader() destroys the program, re-reads the file and compiles + links it again
  (Shader.cpp createProgram, then ~130 glGetUniformLocation calls), on the compositor's main thread.
- So the only way to follow the viewer is to bake the position in as a constant (build_shader(view=...),
  rounded by holo_view() to VIEW_STEP) and swap the shader. Estimated cost per swap: one compile + link of a
  ~200-line shader, roughly 3-15 ms of compositor CPU when new (Mesa's disk shader cache brings repeats down to
  about 1 ms), plus one full repaint of every monitor (~1-3 ms of iGPU). That is a likely dropped frame per
  swap. Throttled design (not built; the desk process would own it): only while the tracker is live and the
  hologram foil is on, at most 4 swaps a second, only when the rounded position changes, write the new file
  next to the old one, then one `hyprctl eval` setting decoration.screen_shader; when the viewer is still: zero
  swaps, zero cost; when tracking stops: one swap back to the still default. Worst case while the viewer keeps
  moving: ~4 x 15 ms = 60 ms of main-thread time a second (~6% of one core) and 4 hitches a second; typical
  with the cache warm: ~1%. Recommendation: offer it only as a separate opt-in switch, default off, and keep
  the live 3D "looks at you" effect in the tracked wallpaper (cheap: the desk process sets u_view itself).

Nothing here runs user text: names are matched against fixed tables, numbers are range-checked and written
with %.4f, colours must be #RRGGBB(AA). Snippet files come only from Moon Mirror's own share folder.
"""

import hashlib
import math
import os
import re

HEX = re.compile(r"^#[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?$")

GLOW_STYLES = ("still", "spin", "breathe", "chase")

# name -> facts the composer and the integrator need.
#   file      snippet in share/screen-fx
#   label     what the settings window shows
#   warps     reads pixels from elsewhere (wants damage_tracking 1)
#   moves     can animate (only when screen_fx.motion is on)
#   cost      expected cost, for the docs and the settings window
EFFECTS = {
    "crt_curve": {
        "file": "crt-curve.frag", "label": "Tube curve + soft vignette", "warps": True, "moves": False,
        "cost": "~20 ALU ops per pixel; warps, so any change repaints the whole monitor. Hides a sliver of the "
                "corners at high strength.",
    },
    "chromatic": {
        "file": "chromatic-edge.frag", "label": "Colour split at the edges", "warps": True, "moves": False,
        "cost": "2 extra texture reads per pixel; warps, so any change repaints the whole monitor.",
    },
    "warm_night": {
        "file": "warm-night.frag", "label": "Warm night (tea amber)", "warps": False, "moves": False,
        "cost": "1 multiply per pixel. Cheapest effect.",
    },
    "rice_paper": {
        "file": "rice-paper.frag", "label": "Rice paper texture", "warps": False, "moves": False,
        "cost": "4 value-noise lookups (16 integer hashes) per pixel, still.",
    },
    "scanlines": {
        "file": "neon-scanlines.frag", "label": "Neon scanlines", "warps": False, "moves": False,
        "cost": "1 cosine per pixel, still.",
    },
    "grain": {
        "file": "film-grain.frag", "label": "Film grain", "warps": False, "moves": True,
        "cost": "1 integer hash per pixel. Still pattern unless motion is on (then 24 new patterns a second, "
                "but the screen repaints every frame).",
    },
    "ink_vignette": {
        "file": "ink-vignette.frag", "label": "Ink-wash edges", "warps": False, "moves": False,
        "cost": "2 value-noise lookups per pixel, still.",
    },
    "edge_glow": {
        "file": "edge-glow.frag", "label": "Neon edge glow", "warps": False, "moves": True,
        "cost": "1 exp per pixel; only pixels near the edge (about 5%) do more. Still unless motion is on and "
                "the style is spin, breathe or chase.",
    },
    "holo": {
        "file": "holo.frag", "label": "Hologram foil (whole screen)", "warps": False, "moves": True,
        "cost": "About 170 ALU ops per pixel (2 value noises, 7 cosines), no extra texture reads; the most "
                "expensive still effect, still well under 1 ms per full repaint (estimate). Still picture "
                "unless motion is on (then the sheen sweeps slowly, but the screen repaints every frame).",
    },
}

# Order the colour stages run in (warps come first, they decide where pixels are read).
# The hologram foil comes after the paper tints and before the line/grain/edge stages, so scanlines and grain
# sit on top of the foil like on a real printed card.
COLOR_ORDER = ("warm_night", "rice_paper", "holo", "scanlines", "grain", "ink_vignette", "crt_curve", "edge_glow")

# Look schema for these settings, as plain data:
#   key -> (default, kind, allowed, label)
#   kind "num" allowed = (lo, hi, integer); "one_of" allowed = options; "bool" allowed = None.
# Every effect is OFF by default (strength 0) and motion is off.
SCHEMA = {
    "screen_fx.enabled": (False, "bool", None, "Screen effects"),
    "screen_fx.motion": (False, "bool", None,
                         "Moving screen effects (costly: redraws the whole screen every frame)"),
    "screen_fx.scanlines": (0.0, "num", (0.0, 1.0, False), "Neon scanlines"),
    "screen_fx.scanline_gap": (3, "num", (2, 8, True), "Scanline spacing (pixels)"),
    "screen_fx.crt_curve": (0.0, "num", (0.0, 1.0, False), "Tube curve + soft vignette"),
    "screen_fx.chromatic": (0.0, "num", (0.0, 1.0, False), "Colour split at the edges"),
    "screen_fx.edge_glow": (0.0, "num", (0.0, 1.0, False), "Neon edge glow"),
    "screen_fx.edge_glow_style": ("still", "one_of", GLOW_STYLES, "Edge glow style"),
    "screen_fx.edge_glow_width": (14, "num", (2, 64, True), "Edge glow width (pixels)"),
    "screen_fx.grain": (0.0, "num", (0.0, 1.0, False), "Film grain"),
    "screen_fx.warm_night": (0.0, "num", (0.0, 1.0, False), "Warm night (tea amber)"),
    "screen_fx.rice_paper": (0.0, "num", (0.0, 1.0, False), "Rice paper texture"),
    "screen_fx.ink_vignette": (0.0, "num", (0.0, 1.0, False), "Ink-wash edges"),
    "screen_fx.holo": (0.0, "num", (0.0, 1.0, False), "Hologram foil (whole screen)"),
}

# Ready-made mixes the settings window can offer as one-click buttons (only screen_fx.* keys).
MIXES = {
    "Neon Night": {"enabled": True, "scanlines": 0.35, "scanline_gap": 3, "chromatic": 0.4,
                   "edge_glow": 0.55, "edge_glow_style": "still", "grain": 0.25},
    "Old Monitor": {"enabled": True, "crt_curve": 0.45, "scanlines": 0.55, "scanline_gap": 3, "grain": 0.3},
    "Scroll Paper": {"enabled": True, "rice_paper": 0.7, "ink_vignette": 0.55, "warm_night": 0.15},
    "Tea Light": {"enabled": True, "warm_night": 0.6},
    # The whole screen as a holographic card with a still glowing border (owner, 16 Dec 2026).
    "Hologram": {"enabled": True, "holo": 0.6, "edge_glow": 0.4, "edge_glow_style": "still",
                 "edge_glow_width": 18},
}

# Names for look.DROPPABLE: screen_fx drops the whole shader, screen_fx_motion only the motion.
DROPPABLE = ("screen_fx", "screen_fx_motion")

DAMAGE_DEFAULT = 2   # Hyprland's own default ("full")

# Hologram foil viewer position (same units and default as the wallpapers' u_view).
DEFAULT_VIEW = (0.0, 0.0, 2.2)
VIEW_LIMIT_XY = 1.5            # screen heights left/right/up/down of the centre
VIEW_LIMIT_Z = (0.5, 6.0)      # screen heights in front of the glass
VIEW_STEP = (0.1, 0.5)         # rounding for x/y and for z (about 2.6 degrees sideways at the default distance)


# ---------------------------------------------------------------- settings

def _valid(kind, allowed, v):
    if kind == "bool":
        return isinstance(v, bool)
    if kind == "one_of":
        return v in allowed
    lo, hi, integer = allowed
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    if integer and int(v) != v:
        return False
    return lo <= v <= hi


def defaults():
    return {key.split(".", 1)[1]: d for key, (d, _, _, _) in SCHEMA.items()}


def normalize(fx, notes=None):
    """A full, valid settings dict from `fx` (the look's "screen_fx" group, or None). Bad values -> default."""
    notes = notes if notes is not None else []
    out = defaults()
    if not isinstance(fx, dict):
        return out
    for key, (default, kind, allowed, _) in SCHEMA.items():
        leaf = key.split(".", 1)[1]
        if leaf not in fx:
            continue
        v = fx[leaf]
        if isinstance(default, float) and isinstance(v, int) and not isinstance(v, bool):
            v = float(v)
        if _valid(kind, allowed, v):
            out[leaf] = int(v) if kind == "num" and allowed[2] else v
        else:
            notes.append("%s: bad value, using %r" % (key, default))
    return out


def effective(fx, game=False, on_battery=False, drops=(), lite=False):
    """The settings after game mode, battery and "always light". `drops` is look performance.drop."""
    fx = normalize(fx)
    drops = set(drops)
    if lite or (game and "screen_fx" in drops):
        fx["enabled"] = False
    if on_battery or (game and ("screen_fx_motion" in drops or "screen_fx" in drops)):
        fx["motion"] = False
    return fx


def active(fx):
    """Names of the effects that will be drawn, in EFFECTS order."""
    fx = normalize(fx)
    if not fx["enabled"]:
        return []
    return [name for name in EFFECTS if fx[name] > 0]


def _moving(fx, name):
    if name in ("grain", "holo"):
        return True
    if name == "edge_glow":
        return fx["edge_glow_style"] != "still"
    return False


def uses_time(fx):
    """True only when motion is on and an active effect actually moves."""
    fx = normalize(fx)
    return fx["motion"] and any(_moving(fx, n) for n in active(fx))


def damage_tracking(fx):
    """Hyprland debug:damage_tracking these settings need: 2 (default), 1 for warps, 0 for motion."""
    if uses_time(fx):
        return 0
    if any(EFFECTS[n]["warps"] for n in active(fx)):
        return 1
    return DAMAGE_DEFAULT


# ---------------------------------------------------------------- shader

def snippet_dir():
    share = os.environ.get("MOONMIRROR_SHARE") or "/usr/local/share/moonmirror"
    return os.path.join(share, "screen-fx")


def _f(v):
    return "%.4f" % float(v)


def _vec3(hex_color, fallback="#FFFFFF"):
    if not (isinstance(hex_color, str) and HEX.match(hex_color)):
        hex_color = fallback
    h = hex_color.lstrip("#")
    return "vec3(%s, %s, %s)" % tuple(_f(int(h[i:i + 2], 16) / 255.0) for i in (0, 2, 4))


def _read(folder, name):
    with open(os.path.join(folder, name), encoding="utf-8") as f:
        return f.read().rstrip() + "\n"


def holo_view(view=None):
    """The viewer position the hologram foil is drawn for, as a clean (x, y, z) in screen heights from the
    screen centre (x right, y up, z towards the viewer), the same units as the wallpapers' u_view.
    None, bad or non-finite input -> DEFAULT_VIEW (the still, straight-on picture). Values are clamped and
    rounded to VIEW_STEP so that a follow loop (see the module notes) only ever makes a small set of
    different shader texts, which the GL driver's shader cache then recognises."""
    try:
        x, y, z = (float(v) for v in view)
    except (TypeError, ValueError):
        return DEFAULT_VIEW
    if not all(math.isfinite(v) for v in (x, y, z)):
        return DEFAULT_VIEW
    x = min(max(x, -VIEW_LIMIT_XY), VIEW_LIMIT_XY)
    y = min(max(y, -VIEW_LIMIT_XY), VIEW_LIMIT_XY)
    z = min(max(z, VIEW_LIMIT_Z[0]), VIEW_LIMIT_Z[1])
    sx, sz = VIEW_STEP
    return (round(x / sx) * sx + 0.0, round(y / sx) * sx + 0.0, round(z / sz) * sz)


def build_shader(fx, colors, folder=None, view=None):
    """The combined GLSL ES 3.00 screen shader as text, or None when no effect is on (then leave
    decoration.screen_shader out of the Hyprland config). `colors` is the look's "colors" group.
    `view` is the viewer position for the hologram foil (see holo_view); None draws the still straight-on
    picture. It is written into the source as a constant: Hyprland has no way to pass it in at run time.
    Returns None too if a snippet file is missing, so a broken install never breaks the desktop."""
    fx = normalize(fx)
    names = active(fx)
    if not names:
        return None
    folder = folder or snippet_dir()
    colors = colors if isinstance(colors, dict) else {}
    try:
        parts = [_read(folder, "common.frag")] + [_read(folder, EFFECTS[n]["file"]) for n in names]
    except OSError:
        return None
    timed = uses_time(fx)
    s = {n: _f(fx[n]) for n in names}

    out = ["#version 300 es",
           "// Yutu Screen FX, written by Moon Mirror. Do not edit: it is rebuilt from your look.",
           "// Effects: %s. Motion: %s." % (", ".join(names), "on" if timed else "off"),
           "precision highp float;",
           # GLSL ES 3.00 sec. 4.5.4: a fragment shader's default int precision is mediump (can be 16 bit);
           # the uint hash in common.frag needs 32 bits.
           "precision highp int;",
           "in vec2 v_texcoord;",
           "uniform sampler2D tex;",
           "uniform vec2 fullSize;"]
    if timed:
        out.append("uniform float time;")
    out.append("layout(location = 0) out vec4 fragColor;")
    out.append("const vec3 YFX_A1 = %s;" % _vec3(colors.get("accent"), "#3A8AC7"))
    out.append("const vec3 YFX_A2 = %s;" % _vec3(colors.get("accent2"), "#5FA37E"))
    out.append("const vec3 YFX_A3 = %s;" % _vec3(colors.get("accent3"), "#B87333"))
    out.append("const vec3 YFX_BG = %s;" % _vec3(colors.get("background"), "#F3F8FD"))
    if "holo" in names:
        out.append("const vec3 YFX_VIEW = vec3(%s, %s, %s);" % tuple(_f(v) for v in holo_view(view)))
    out.append("")
    out.extend(parts)
    body = ["void main() {",
            "    vec2 size = max(fullSize, vec2(1.0));",
            "    vec2 uv = v_texcoord;",
            "    float T = %s;" % ("time" if timed else "0.0")]
    if "crt_curve" in names:
        body.append("    uv = yfx_curve_uv(uv, %s);" % s["crt_curve"])
        body.append("    float inside = yfx_curve_mask(uv, size);")
    if "chromatic" in names:
        body.append("    vec4 src = yfx_chromatic(tex, uv, size, %s);" % s["chromatic"])
    else:
        body.append("    vec4 src = texture(tex, uv);")
    body.append("    vec3 c = src.rgb;")
    body.append("    vec2 px = uv * size;")
    for n in COLOR_ORDER:
        if n not in names:
            continue
        if n == "warm_night":
            body.append("    c = yfx_warm_night(c, %s);" % s[n])
        elif n == "rice_paper":
            body.append("    c = yfx_rice_paper(c, px, %s, vec3(1.0, 0.95, 0.86));" % s[n])
        elif n == "holo":
            body.append("    c = yfx_holo(c, uv, size, %s, T, YFX_VIEW);" % s[n])
        elif n == "scanlines":
            body.append("    c = yfx_scanlines(c, px, %s, %s, YFX_A1);" % (s[n], _f(fx["scanline_gap"])))
        elif n == "grain":
            body.append("    c = yfx_grain(c, px, %s, T);" % s[n])
        elif n == "ink_vignette":
            body.append("    c = yfx_ink_vignette(c, uv, px, %s, YFX_BG * 0.35);" % s[n])
        elif n == "crt_curve":
            body.append("    c = yfx_soft_vignette(c, uv, %s) * inside;" % s[n])
        elif n == "edge_glow":
            body.append("    c = yfx_edge_glow(c, v_texcoord, size, %s, %s, %d, T, YFX_A1, YFX_A2, YFX_A3);" % (
                s[n], _f(fx["edge_glow_width"]), GLOW_STYLES.index(fx["edge_glow_style"])))
    body.append("    fragColor = vec4(clamp(c, 0.0, 1.0), src.a);")
    body.append("}")
    return "\n".join(out + body) + "\n"


def shader_filename(source):
    """File name for the generated shader inside ~/.config/hypr. The name changes with the content, so Hyprland
    always sees a new path and reloads it (we could not confirm from the source that a config reload re-reads an
    unchanged path). The renderer should delete older yutu-screen-*.frag files."""
    return "yutu-screen-%s.frag" % hashlib.sha256(source.encode("utf-8")).hexdigest()[:10]


def hypr_options(fx, shader_path):
    """Options for hl.config({...}) as {section: {key: value}}. Empty dict when off: leaving the keys out
    restores Hyprland's defaults (no shader, damage_tracking 2) on reload."""
    if not shader_path or not active(fx):
        return {}
    out = {"decoration": {"screen_shader": shader_path}}
    dt = damage_tracking(fx)
    if dt != DAMAGE_DEFAULT:
        out["debug"] = {"damage_tracking": dt}
    return out


def _py(v):
    return '"%s"' % v if isinstance(v, str) else repr(v)


def look_schema_source():
    """SCHEMA as lines in look.py's own style, ready to paste into look.SCHEMA."""
    lines = ["    # Screen FX (screenfx.py): one Hyprland screen shader built from these. All off by default."]
    for key, (default, kind, allowed, label) in SCHEMA.items():
        if kind == "bool":
            check = "_bool"
        elif kind == "one_of":
            check = "_one_of(%s)" % ", ".join(_py(o) for o in allowed)
        else:
            lo, hi, integer = allowed
            check = "_num(%r, %r%s)" % (lo, hi, ", True" if integer else "")
        lines.append("    %s: (%s, %s, %s)," % (_py(key), _py(default), check, _py(label)))
    return "\n".join(lines) + "\n"
