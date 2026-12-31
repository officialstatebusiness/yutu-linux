"""Turn a look into config files. Pure functions: no files are written here (apply.py does that).

render(look, game=False, on_battery=False, environ=None) -> Rendered with
    files      {path relative to ~/.config: text}; includes hypr/yutu-screen-<hash>.frag only while
               screen effects are on (apply.py deletes older yutu-screen-*.frag files)
    gsettings  [(schema, key, value)]
    askaroo    {Askaroo settings.json key: value}
    effective  the look after game-mode / always-light drops

All values come from a cleaned look (look.clean), so every colour is #RRGGBB(AA) and every number is in
range; strings that reach Lua, CSS or JSON are still escaped here, never pasted raw.

Sizes, radii, spacing, durations and colours come from tokens.py (docs/DESIGN.md section 2): the surfaces
here only pick roles (canvas, raised, text, primary, ...), never their own numbers or colours. Besides the
program configs, render() writes the files other Yutu parts read to follow the look:
    yutu/look-colors.json      colour roles (quick settings panel, yutu-theme-sync for Qt 5/6 apps)
    yutu/login-colors.css      login screen colours (yutu-greeter; copied to /etc/greetd by yutu-install)
    hypr/yutu-lock-look.conf   lock screen variables (sourced by hyprlock.conf)
"""

import copy
import json
import os
from collections import namedtuple

from . import barstyles as BS
from . import gaze as GZ
from . import look as L
from . import pointerfx as PFX
from . import privacy as PV
from . import screenfx as SFX
from . import tokens as T

Rendered = namedtuple("Rendered", "files gsettings askaroo effective")

HEADER = "Made by Moon Mirror (Yutu). Changes here are replaced; use the Moon Mirror app or `moonmirror set`."


# ---------------------------------------------------------------- helpers

def readable_on(back, *choices):
    """The choice that stands out most against `back` (luminance distance). Looks such as Meihua pair dark
    text with a dark surface; the Yutu label sits on the surface, so it takes the colour that reads."""
    return max(choices, key=lambda c: abs(BS._luma(c) - BS._luma(back)))


def rgba(hex_color, alpha=None):
    """#RRGGBB[AA] -> Hyprland rgba(rrggbbaa)."""
    h = hex_color.lstrip("#").lower()
    if len(h) == 6:
        h += "ff" if alpha is None else "%02x" % round(alpha * 255)
    elif alpha is not None:
        h = h[:6] + "%02x" % round(alpha * 255)
    return "rgba(%s)" % h


def css_rgba(hex_color, alpha=None):
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    a = alpha if alpha is not None else (int(h[6:8], 16) / 255 if len(h) == 8 else 1.0)
    return "rgba(%d, %d, %d, %.3g)" % (r, g, b, a)


def rgb6(hex_color):
    return "#" + hex_color.lstrip("#")[:6].upper()


def hex8(hex_color, alpha=None):
    """fuzzel / mako style rrggbbaa without #."""
    h = hex_color.lstrip("#").lower()
    if len(h) == 6:
        h += "ff" if alpha is None else "%02x" % round(alpha * 255)
    return h


def lighten(hex_color, amount):
    h = hex_color.lstrip("#")
    rgb = [int(h[i:i + 2], 16) for i in (0, 2, 4)]
    rgb = [round(c + (255 - c) * amount) for c in rgb]
    return "#%02X%02X%02X" % tuple(rgb)


def lua_str(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def css_str(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ") + '"'


def num(v):
    return ("%.3f" % v).rstrip("0").rstrip(".") if isinstance(v, float) else str(v)


# ---------------------------------------------------------------- effective look (game mode)

def effective(look, game=False, on_battery=False):
    eff = copy.deepcopy(look)
    drops = set()
    quality = look["performance"].get("quality", "balanced")
    if look["performance"]["lite_desktop"]:
        drops = set(L.DROPPABLE)
    elif game or quality == "light":
        # Quality "light" (performance.quality): always leave out what game mode leaves out (the owner's own
        # performance.drop list); no new effect of its own.
        drops = set(look["performance"]["drop"])
    w = eff["windows"]
    if quality == "rich":
        w["shadow"] = True               # "rich": window shadows on (an existing key; dropped like any shadow)
    if "blur" in drops:
        w["blur"] = False
    if "shadow" in drops:
        w["shadow"] = False
    if "animations" in drops:
        eff["animations"]["style"] = "off"
    if "border_spin" in drops:
        w["border_spin"] = False
    if "dim" in drops:
        w["dim_inactive"] = 0.0
    if "transparency" in drops:
        w["active_opacity"] = 1.0
        w["inactive_opacity"] = 1.0
    if "widgets" in drops:
        eff["widgets"]["show"] = []
    if "animated_wallpaper" in drops and eff["wallpaper"]["kind"] in ("video", "gif", "shader"):
        eff["wallpaper"]["paused"] = True
    if "askaroo" in drops and game:
        eff["askaroo"]["enabled"] = False
    if "pointer_fx" in drops:
        eff["pointer"]["trail"] = "off"
        eff["pointer"]["click"] = "off"
    # Reduced motion (animations.reduce_motion, when a look carries it): no animated pixel anywhere
    # (DESIGN 5.4): compositor animations, bar hover/flash, pointer effects and screen-effect motion stop.
    # The wallpaper is left as the owner set it (wallpaper.animate is its own switch, off by default).
    reduce = eff["animations"].get("reduce_motion") is True
    if reduce:
        eff["animations"]["style"] = "off"
        eff["pointer"]["trail"] = "off"
        eff["pointer"]["click"] = "off"
    # Screen effects: "screen_fx" drops the shader, "screen_fx_motion" only its motion; on battery motion is
    # always off (moving effects repaint the whole screen every frame). bar_motion is read by barstyles.
    eff["screen_fx"] = SFX.effective(eff["screen_fx"], game=bool(drops), on_battery=on_battery or reduce,
                                     drops=drops, lite=look["performance"]["lite_desktop"])
    eff["_drops"] = sorted(drops)
    eff["_game"] = bool(game)
    return eff


# ---------------------------------------------------------------- Hyprland

def animation_lines(eff, tok):
    """Hyprland curves and animation leaves from the motion tokens (DESIGN 2.5): hover-type changes (border
    colour) 120 ms, opening 240 ms, closing 160 ms, one curve ("moonrise"); the feel (animations.style) only
    stretches them and bouncy adds an overshoot for windows opening and moving. Hyprland speed is in tenths of
    a second. Every leaf that the skel hyprland.lua sets is set here too, because a leaf set there explicitly
    does not follow its parent set later. [] when motion is off."""
    m = tok["motion"]
    if not m["on"]:
        return []
    feel = m["feel"]
    out = ["-- Motion: hover %d ms, open %d ms, close %d ms, curve %s (Moon Mirror tokens)." % (
        m["quick"], m["standard"], m["exit"], T.EASE_NAME)]
    out.append('hl.curve(%s, { type = "bezier", points = { {%s, %s}, {%s, %s} } })' % (
        (lua_str(T.EASE_NAME),) + tuple(num(float(x)) for x in T.EASE)))
    open_curve = T.EASE_NAME
    if feel["overshoot"]:
        open_curve = T.OVERSHOOT_NAME
        out.append('hl.curve(%s, { type = "bezier", points = { {%s, %s}, {%s, %s} } })' % (
            (lua_str(T.OVERSHOOT_NAME),) + tuple(num(float(x)) for x in T.OVERSHOOT)))
    window = feel["window"]
    if eff["animations"].get("open_style", "auto") in OPEN_STYLES:
        window = OPEN_STYLES[eff["animations"]["open_style"]]
    q, std, ex, ease = m["quick"], m["standard"], m["exit"], T.EASE_NAME
    leaves = [("global", std, ease, None), ("border", q, ease, None),
              ("windows", std, open_curve, None), ("windowsIn", std, open_curve, window),
              ("windowsOut", ex, ease, window), ("windowsMove", std, open_curve, None),
              ("fade", std, ease, None), ("fadeIn", std, ease, None), ("fadeOut", ex, ease, None),
              ("layers", std, ease, None), ("layersIn", std, ease, "fade"), ("layersOut", ex, ease, "fade"),
              ("workspaces", std, ease, feel["workspace"])]
    for leaf, ms, curve, style in leaves:
        extra = (", style = %s" % lua_str(style)) if style else ""
        out.append("hl.animation({ leaf = %s, enabled = true, speed = %s, bezier = %s%s })" % (
            lua_str(leaf), num(max(0.1, round(ms / 100.0, 2))), lua_str(curve), extra))
    return out


# animations.open_style -> Hyprland windowsIn/windowsOut style (see look.OPEN_STYLES for the source).
OPEN_STYLES = {"pop": "popin 80%", "zoom": "popin 20%", "slide": "slide", "rise": "slide bottom",
               "fold": "gnomed"}


def window_style_lines(style):
    """All floating: every new window floats, centred (extra features, 28 Dec 2026). Windows already open
    are set by apply.restyle_windows. Tiling: nothing, the layout from hyprland.lua stays."""
    if style != "floating":
        return []
    return ["-- Window style: all floating (Appearance > Windows, or SUPER + SHIFT + V).",
            'hl.window_rule({ name = "yutu-style-all-float", match = { class = ".*" }, float = true, center = true })',
            ""]


def hyprland_lua(look, eff, screen_opts=None):
    """screen_opts: screenfx.hypr_options(...) ({} or None when screen effects are off: then neither
    decoration.screen_shader nor debug.damage_tracking is written, and Hyprland keeps its defaults)."""
    w, c, a, perf = eff["windows"], eff["colors"], eff["animations"], eff["performance"]
    tok = T.build(eff)
    screen_opts = screen_opts or {}
    colors = ", ".join(lua_str(rgba(x)) for x in w["border_colors"])
    out = ["-- " + HEADER, "-- Loaded at the end of hyprland.lua, so it wins over the defaults there.",
           "-- Game mode: %s. Dropped now: %s." % ("on" if eff["_game"] else "off",
                                                  ", ".join(eff["_drops"]) or "nothing"), ""]
    out.append("hl.config({")
    out.append("    general = {")
    out.append("        gaps_in = %d, gaps_out = %d, border_size = %d," % (w["gaps_in"], w["gaps_out"],
                                                                          w["border_size"]))
    out.append("        col = {")
    out.append("            active_border = { colors = { %s }, angle = %d }," % (colors, w["border_angle"]))
    out.append("            inactive_border = %s," % lua_str(rgba(w["inactive_border"])))
    out.append("        },")
    out.append("        allow_tearing = %s," % ("true" if perf["allow_tearing"] else "false"))
    out.append("    },")
    out.append("    decoration = {")
    out.append("        rounding = %d, rounding_power = %s," % (w["rounding"], num(w["rounding_power"])))
    out.append("        active_opacity = %s, inactive_opacity = %s," % (num(w["active_opacity"]),
                                                                       num(w["inactive_opacity"])))
    out.append("        dim_inactive = %s, dim_strength = %s," % ("true" if w["dim_inactive"] > 0 else "false",
                                                                 num(w["dim_inactive"])))
    out.append("        shadow = { enabled = %s, range = %d, render_power = 3, color = 0x%s }," % (
        "true" if w["shadow"] else "false", w["shadow_range"], _argb(w["shadow_color"])))
    out.append("        blur = { enabled = %s, size = %d, passes = %d, vibrancy = %s }," % (
        "true" if w["blur"] else "false", w["blur_size"], w["blur_passes"], num(w["blur_vibrancy"])))
    shader = screen_opts.get("decoration", {}).get("screen_shader")
    if shader:
        out.append("        screen_shader = %s," % lua_str(shader))
    out.append("    },")
    damage = screen_opts.get("debug", {}).get("damage_tracking")
    if damage in (0, 1):
        # 1: warping screen effects repaint the whole monitor on any change (still nothing at idle).
        # 0: moving screen effects repaint every frame (the user switched motion on; never in games).
        out.append("    debug = { damage_tracking = %d }," % damage)
    out.append("    animations = { enabled = %s }," % ("true" if tok["motion"]["on"] else "false"))
    # 0xAARRGGBB: without the ff the colour is fully transparent (the "color" wallpaper showed as white).
    # vrr: variable refresh (0 off, 1 always, 2 full-screen windows only).
    out.append("    misc = { background_color = 0xff%s, vrr = %d }," % (
        c["background"].lstrip("#")[:6].lower(), L.ADAPTIVE_SYNC_VRR.get(perf.get("adaptive_sync"), 2)))
    out.append("})")
    out.append("")
    anims = animation_lines(eff, tok)
    if anims:
        out.extend(anims)
        if w["border_spin"]:
            out.append('hl.curve("linear", { type = "bezier", points = { {0, 0}, {1, 1} } })')
            out.append('hl.animation({ leaf = "borderangle", enabled = true, speed = %s, bezier = "linear", '
                       'style = "loop" })' % num(max(5, round(60 / a["speed"]))))
        else:
            out.append('hl.animation({ leaf = "borderangle", enabled = false })')
        out.append("")
    # Cursor and the app font for Hyprland's own children.
    out.append("hl.env(\"XCURSOR_THEME\", %s)" % lua_str(eff["cursor"]["theme"]))
    out.append("hl.env(\"XCURSOR_SIZE\", %s)" % lua_str(str(eff["cursor"]["size"])))
    out.append("hl.env(\"HYPRCURSOR_SIZE\", %s)" % lua_str(str(eff["cursor"]["size"])))
    out.append("")
    # Games: no compositor animation on them, and tearing (lowest latency) only when asked for.
    for i, pattern in enumerate(perf["game_classes"]):
        rule = ["name = %s" % lua_str("yutu-game-%d" % i), "match = { class = %s }" % lua_str(pattern),
                "no_anim = true"]
        if perf["allow_tearing"]:
            rule.append("immediate = true")
        out.append("hl.window_rule({ %s })" % ", ".join(rule))
    out.append("")
    out.extend(window_style_lines(w.get("style", "tiling")))
    # Bar style layer rule (glass: compositor blur behind the bar; nothing when blur is off or dropped).
    out.extend(BS.layer_rules(eff["bar"]["style"], blur_on=eff["windows"]["blur"]))
    # Pointer effects: click binds and the 10 Hz move check; "" when both are off or dropped.
    pointer = PFX.hyprland_lua(PFX.settings(eff))
    if pointer:
        out.append(pointer)
    # Privacy screen: the frost layer's blur rule and SUPER + Escape; "" while the privacy screen is off.
    privacy = PV.hyprland_lua(PV.settings(eff))
    if privacy:
        out.append(privacy)
    out.extend(panic_lines(eff))
    out.append("")
    return "\n".join(out)


# Keys the skel hyprland.lua, its add-ons (yutu-lock/quick/shot/input.lua) and the privacy screen already bind.
# A panic key on one of them is not written (two actions on one key). Normalised by _key_id.
# The game menu's shortcuts (yutu-terrace.lua: show the menu, switch between menu and desktop) and ALT + F4, which
# closes a window (hyprland.lua): new ones, so a look saved earlier may still have its panic key on one of them.
# apply.free_panic_key() clears it at login and says so once.
MENU_KEYS = ("SUPER + H", "SUPER + SHIFT + H", "ALT + F4")
_TAKEN_KEYS = (["SUPER + " + k for k in ("Return", "D", "S", "comma", "A", "G", "Q", "F", "V", "J", "M", "L",
                                          "space", "left", "right", "up", "down")]
               + ["SUPER + %d" % i for i in range(1, 10)] + ["SUPER + SHIFT + %d" % i for i in range(1, 10)]
               + ["SUPER + SHIFT + E", "SUPER + SHIFT + S", "CTRL + ALT + B", "Print", "SHIFT + Print",
                  "ALT + Print", "Caps_Lock", PV.DISMISS_KEY] + list(MENU_KEYS))


def _key_id(text):
    parts = [p.strip() for p in str(text).split("+") if p.strip()]
    if not parts:
        return None
    return (frozenset(p.upper() for p in parts[:-1]), parts[-1].lower())


TAKEN_KEYS = frozenset(_key_id(k) for k in _TAKEN_KEYS)
_MENU_KEY_IDS = frozenset(_key_id(k) for k in MENU_KEYS)


def key_taken(key):
    """True when another Yutu shortcut already has this key ("" = no key, never taken)."""
    return bool(key) and _key_id(key) in TAKEN_KEYS


def key_is_menu_key(key):
    """True when `key` is one of MENU_KEYS."""
    return bool(key) and _key_id(key) in _MENU_KEY_IDS


def key_problem(key, value):
    """Why the setting `key` cannot be `value` although look.py allows it, in plain words; None when it can."""
    if key == "performance.panic_key" and isinstance(value, str) and key_taken(value):
        if _key_id(value) == _key_id("SUPER + M"):           # nothing is on it yet
            return "Super+M is kept free for talking to Askaroo later. Pick another key."
        return "%s already does something else. Pick another key." % "+".join(p.strip() for p in value.split("+"))
    return None


def panic_lines(eff):
    """The panic key (performance.panic_key): one bind that runs `moonmirror panic` (Always light on/off).
    [] when the key is "" or already used by another Yutu bind. The key text passed look.KEY_OK (modifiers,
    letters, digits, underscores only), so nothing else can reach the Lua."""
    key = eff["performance"].get("panic_key", "")
    if not key or not L.KEY_OK.match(key):
        return []
    if key_taken(key):
        return ["-- Panic key %s is already used by another Yutu shortcut, so it is not bound." % key]
    return ["-- Panic key: every effect off, and back on (moonmirror panic).",
            'hl.bind(%s, hl.dsp.exec_cmd("moonmirror panic"), { description = "All effects off or on" })'
            % lua_str(key)]


def _argb(hex_color):
    """#RRGGBBAA -> AARRGGBB for Hyprland's 0x colour numbers."""
    h = hex_color.lstrip("#").lower()
    if len(h) == 6:
        h += "ff"
    return h[6:8] + h[0:6]


def hyprpaper_conf(eff):
    wp = eff["wallpaper"]
    path = wp["file"] if wp["kind"] == "image" else ""
    fit = {"cover": "cover", "contain": "contain", "tile": "tile"}[wp["fit"]]
    lines = ["# " + HEADER, "splash = false", "ipc = true", ""]
    if path:
        lines += ["wallpaper {", "    monitor =", "    path = %s" % path.replace("\n", ""),
                  "    fit_mode = %s" % fit, "}"]
    else:
        lines.append("# The wallpaper is %s: Moon Mirror draws it, hyprpaper is not started." % wp["kind"])
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- dock apps

APP_DIRS = ("~/.local/share/applications", "/usr/local/share/applications", "/usr/share/applications")
ICON_BASES = ("~/.local/share/icons", "/usr/local/share/icons", "/usr/share/icons")
# Searched after the look's own icon theme and the themes it inherits (icon_themes() below).
ICON_THEMES = ("hicolor", "Adwaita")
ICON_SUBDIRS = ("scalable/apps", "256x256/apps", "128x128/apps", "96x96/apps", "64x64/apps", "48x48/apps",
                "32x32/apps")
MAX_INHERIT = 8                # themes read through Inherits=, so a loop in index.theme files cannot run on


def _inherits(theme):
    """The Inherits= list of an icon theme's index.theme (freedesktop Icon Theme Specification), [] if none."""
    for base in ICON_BASES:
        path = os.path.join(os.path.expanduser(base), theme, "index.theme")
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    k, sep, v = line.partition("=")
                    if sep and k.strip() == "Inherits":
                        return [t.strip() for t in v.split(",") if t.strip()]
        except OSError:
            continue
    return []


def icon_themes(eff):
    """Where a dock icon is looked up, in order: the look's icon theme (Papirus-Dark by default), the themes it
    inherits, then hicolor and Adwaita. Build #17 smoke picture look-neon-karst.png: the Terminal entry
    (Icon=utilities-terminal, a theme icon that Papirus has and hicolor does not) showed as the WORD "Terminal"
    because only hicolor and Adwaita were searched. The Icon Theme Specification looks in the user's theme, then
    its parents, then hicolor; this follows the same order, read once while the dock config is written."""
    out, todo = [], [_icon_theme(eff)]
    while todo and len(out) < MAX_INHERIT:
        theme = todo.pop(0)
        if not theme or theme in out or "/" in theme:
            continue
        out.append(theme)
        todo.extend(_inherits(theme))
    return tuple(out) + tuple(t for t in ICON_THEMES if t not in out)


def _desktop_entry(app):
    import os
    for d in APP_DIRS:
        path = os.path.join(os.path.expanduser(d), app + ".desktop")
        if os.path.isfile(path):
            entry = {}
            try:
                with open(path, encoding="utf-8", errors="replace") as fh:
                    in_main = False
                    for line in fh:
                        line = line.strip()
                        if line.startswith("["):
                            in_main = line == "[Desktop Entry]"
                        elif in_main and "=" in line:
                            k, v = line.split("=", 1)
                            entry.setdefault(k.strip(), v.strip())
            except OSError:
                return None
            return entry
    return None


def _icon_file(name, themes=ICON_THEMES):
    import os
    if not name:
        return None
    if os.path.isabs(name):
        return name if os.path.isfile(name) else None
    for theme in themes:
        for base in ICON_BASES:
            for sub in ICON_SUBDIRS:
                for ext in (".svg", ".png"):
                    path = os.path.join(os.path.expanduser(base), theme, sub, name + ext)
                    if os.path.isfile(path):
                        return path
    for ext in (".svg", ".png"):
        path = "/usr/share/pixmaps/" + name + ext
        if os.path.isfile(path):
            return path
    return None


def find_app(app, themes=ICON_THEMES):
    """(installed, icon file or None, display name) for a pinned dock app: its .desktop file, else a command.
    themes: the icon themes to search, best first (icon_themes(eff))."""
    import shutil
    entry = _desktop_entry(app)
    if entry is not None:
        return True, _icon_file(entry.get("Icon", ""), themes), entry.get("Name") or app
    if shutil.which(app):
        return True, _icon_file(app, themes), app
    return False, None, app


# Replaced in tests; reads only .desktop files and icon folders.
APP_FINDER = find_app


def has_backlight(root="/sys/class/backlight"):
    """True when this computer has a screen whose brightness can be set (a laptop panel). One directory read
    while the bar config is written; nothing at run time."""
    try:
        return bool(os.listdir(root))
    except OSError:
        return False


# Replaced in tests.
BACKLIGHT_FINDER = has_backlight


def _label(app):
    tail = app.split(".")[-1]
    return tail[:1].upper() + tail[1:]


# ---------------------------------------------------------------- Waybar (bar + dock)

WORKSPACE_ICONS = {
    "moons": {"1": "🌑", "2": "🌒", "3": "🌓", "4": "🌔", "5": "🌕", "6": "🌖", "7": "🌗", "8": "🌘",
              "9": "🥮", "default": "○"},
    "numbers": {str(i): str(i) for i in range(1, 10)},
    # Clean default: one small dot per workspace in use; the active one is drawn as a pill by the CSS.
    "dots": {"default": T.ICONS["dot"], "active": T.ICONS["dot_active"], "empty": T.ICONS["dot_empty"]},
    "tea": {"1": "茶", "2": "龙", "3": "井", "4": "乌", "5": "月", "6": "白", "7": "红", "8": "普", "9": "饼",
            "default": "·"},
}
WORKSPACE_NAMES = ["New Moon", "Crescent", "First Quarter", "Waxing Gibbous", "Full Moon", "Waning Gibbous",
                   "Last Quarter", "Old Crescent", "Mid-Autumn"]

MODULE_IDS = {
    "yutu": "custom/yutu", "workspaces": "hyprland/workspaces", "window": "hyprland/window",
    "clock": "clock", "moonphase": "custom/moonphase", "power": "power-profiles-daemon",
    "audio": "pulseaudio", "network": "network", "battery": "battery", "tray": "tray", "cpu": "cpu",
    "memory": "memory", "temperature": "temperature", "gpu": "custom/gpu", "media": "mpris",
    "gamemode": "custom/gamemode", "askaroo": "custom/askaroo", "spacer": "custom/spacer",
    "gaze": "custom/gaze",
    "windows": "wlr/taskbar",
    # Quick settings button: the main panel (volume, Do not disturb, Dark style, Game mode, Lock). The other status
    # items open their own page of the same panel.
    "quick": "custom/quick",
    # Everyday controls the bar always carries (first laptop run: Wi-Fi, Bluetooth and the rest
    # one click away, never a terminal). waybar_config adds any that a look leaves out (ALWAYS_RIGHT).
    "bluetooth": "bluetooth", "notify": "custom/notify", "session": "custom/session",
    # Screen brightness (a sun). waybar_config puts it just before the battery when the screen has a backlight.
    "backlight": "backlight",
}
# On every bar, whatever a look or an own bar lists: added at the end of the right side when it is on none of the three
# sides. A look that lists one keeps its own place for it and never gets it twice.
ALWAYS_RIGHT = ("network", "bluetooth", "notify", "quick", "session")
# The bar clock (Waybar strftime): weekday, day, month, two spaces, time.
CLOCK_24H = "{:%a %d %b  %H:%M}"
CLOCK_12H = "{:%a %d %b  %I:%M %p}"
# On a bar at the left or right edge: hours over minutes. One line of date and time made that bar 147 px wide instead
# of 44 (look-ember-tea.png); the date stands in the hover text there.
CLOCK_SIDE_24H = "{:%H\n%M}"
CLOCK_SIDE_12H = "{:%I\n%M}"
# Status items whose glyphs come from the icon font and are drawn 1.2x the bar text (waybar_css).
ICON_MODULES = ("audio", "network", "battery", "backlight", "bluetooth")

# The quick settings panel (desktop/quick-moon). Waybar runs on-click through sh -c, so a missing panel
# falls back to doing nothing (status items) or to wpctl (volume keys on the audio item).
QUICK_PANEL = "yutu-quick panel toggle"
# A click on a status icon opens the panel at that icon's page through yutu-bar-open (desktop/full-moon), which logs
# each click and says so in a notification when the panel cannot open, instead of a click that does nothing.
BAR_OPEN = "yutu-bar-open"
# Space between two status icons' glyphs: each icon's side padding (S2) twice plus the bar's module spacing (S1).
ICON_GAP = 2 * T.S2 + T.S1
# Bar items Waybar hides until their source answers: the power-mode item until the power daemon is on the system
# bus, the tray until an app adds its icon (input method first, Askaroo seconds later). Build #14 pictures 40-43
# and 02-03: they came in up to 15 s after the bar, the icons beside them moved, and early clicks hit the wrong
# icon. Each sits in a plain Waybar group (always shown, the group box keeps its CSS min size) sized for what it
# will hold, so every icon has its final place from the first frame. The tray slot holds TRAY_SLOTS icons.
# The bell is a third one: it shows once its first look at Do not disturb is done.
SLOT_GROUPS = {"power": "slot-power", "tray": "slot-tray", "notify": "slot-notify"}
TRAY_SLOTS = 2                 # the keyboard / input-method icon and Askaroo
# Glyphs drawn from the icon font: the status icons plus the session glyph, which in the text font sat a few
# pixels higher than its neighbours (build #14 picture 24).
GLYPH_MODULES = ICON_MODULES + ("notify", "quick", "session")

# The names of the power modes, the same three words as in the quick settings panel.
POWER_NAMES = {"power-saver": "Quiet", "balanced": "Balanced", "performance": "Full speed"}
# Waybar's own {profile} is the power daemon's raw name ("power-saver"). {icon} is allowed in the hover text too, so
# the words ride in the icon as they do for the sound: the bar shows the first character, the hover the rest.
POWER_BAR_FORMAT = "{icon:.1}"
POWER_TOOLTIP = "<span size='1'>{icon}Click to change</span>"


def _power_icons():
    icons = {}
    for profile, glyph in T.ICONS["power"].items():
        name = POWER_NAMES.get(profile)          # "default": a mode without a name here is not named
        icons[profile] = _audio_icon(glyph, "Power mode: %s. " % name if name else "Power mode. ")
    return icons


# The bell. Do not disturb lives in the notice program (a mode of its own, set by the quick settings panel). It is
# read once when the bar starts and again on this signal, which the panel sends after each change: no polling.
# "timeout" because a notice program that is still starting must not hold the bell back.
DND_SIGNAL = 10                # pkill -RTMIN+10 -x waybar (game mode uses 8, the camera eye 9)
DND_MODE = "do-not-disturb"
NOTIFY_WORDS = "Notifications"
NOTIFY_OFF_WORDS = "Notifications. Do not disturb is on"


def _notify_exec():
    say = "printf '%%s\\n' '%s'"
    on, off = (say % json.dumps({"text": T.ICONS[icon], "tooltip": words}, ensure_ascii=False)
               for icon, words in (("notify", NOTIFY_WORDS), ("notify_off", NOTIFY_OFF_WORDS)))
    return 'case "$(timeout 2 makoctl mode 2>/dev/null)" in *%s*) %s;; *) %s;; esac' % (DND_MODE, off, on)


def _bar_ids(part):
    """Waybar ids for one side of the bar, late items wrapped in their fixed slot group."""
    return ["group/" + SLOT_GROUPS[m] if m in SLOT_GROUPS else MODULE_IDS[m] for m in part]

# The sound icon (Waybar pulseaudio). Waybar has one hover text for every speaker, so the words that depend on the
# speaker ride in the icon: each icon is "<glyph></span><words><span ...>". The bar shows only the first character
# ({icon:.1}, the glyph); the hover wraps it as <span size='1'>{icon}Volume {volume}%</span>, so the glyph is
# shrunk to nothing, the words show, and the closing <span> decides whether "Volume N%" shows (plain span) or is
# shrunk away too (size='1'). Waybar picks "<speaker>-muted", then "<speaker>", then "default-muted"/"default".
AUDIO_BAR_FORMAT = "{icon:.1}"
AUDIO_TOOLTIP = "<span size='1'>{icon}Volume {volume}%</span>"
# The stand-in output PipeWire (and PulseAudio) make when there is no real speaker: "Dummy Output".
NO_SPEAKER_SINKS = ("auto_null",)
_HIDE_REST = "<span size='1'>"


def _audio_icon(glyph, words="", hide_rest=False):
    return glyph + "</span>" + words + (_HIDE_REST if hide_rest else "<span>")


def _audio_icons():
    none = _audio_icon(T.ICONS["audio_none"], "No speakers found", hide_rest=True)
    icons = {"default": [_audio_icon(g) for g in T.ICONS["audio_levels"]],
             "default-muted": _audio_icon(T.ICONS["audio_muted"], "Muted. ")}
    for sink in NO_SPEAKER_SINKS:
        icons[sink] = icons[sink + "-muted"] = none
    return icons


def _quick(fallback=None, section=""):
    if fallback:
        return "yutu-quick %s 2>/dev/null || %s" % (fallback[0], fallback[1])
    cmd = ("%s %s" % (BAR_OPEN, section)).strip()
    return "if command -v %s >/dev/null; then %s; else %s; fi" % (BAR_OPEN, cmd, QUICK_PANEL)


def _module_conf(name, eff):
    tok = T.build(eff)
    ro = tok["roles"]
    ws = eff["bar"]["workspace_style"]
    if name == "yutu":
        # The seal: two characters in the brush font (DESIGN 2.1 / 2.9), nothing Latin next to it. The dock has the
        # same button; this one stays because the dock can be off or hidden.
        return {"format": "玉兔", "tooltip-format": "All apps (Super + D). Right-click for Appearance",
                "on-click": "yutu-dock grid toggle 2>/dev/null || fuzzel", "on-click-right": "moonmirror open"}
    if name == "workspaces":
        conf = {"format": "{icon}", "on-click": "activate", "all-outputs": False,
                "format-icons": WORKSPACE_ICONS[ws], "tooltip": True, "tooltips": {"default": "Workspace {name}"}}
        if ws in ("moons", "tea"):
            # Named glyphs read as a set of nine; dots and numbers show only the workspaces in use.
            conf["persistent-workspaces"] = {"*": 9}
            conf["tooltips"].update({str(i + 1): "Workspace %d (%s)" % (i + 1, n)
                                     for i, n in enumerate(WORKSPACE_NAMES)})
        return conf
    if name == "window":
        return {"format": "{title}", "max-length": 48, "separate-outputs": True}
    if name == "windows":
        # The open windows, one button each (the "one bar at the bottom" layout): a click brings it to the front, a
        # middle click closes it, the name shows on hover. Only this workspace's windows on this screen.
        return {"format": "{icon}", "icon-size": max(16, eff["bar"]["height"] - 12), "on-click": "activate",
                "on-click-middle": "close", "tooltip-format": "{title}", "all-outputs": False}
    if name == "clock":
        # Calendar tooltip (build #12, picture 30). Waybar lines the calendar's columns up with plain spaces
        # ("{:%e}" days, three spaces per empty day), so the grid needs a font whose space is as wide as a digit:
        # in the interface font (Inter: space 0.28 em, digit 0.65 em) the columns drift apart. The grid uses
        # Yutu's own fixed-width font from the look (fonts.mono, the CJK-matched terminal font) by name, not the
        # generic <tt>; the month title is in the interface font, bold. Pango markup: names escaped.
        def font(name, fallback):
            f = "%s, %s" % (name, fallback.replace('"', ""))
            return f.replace("&", "&amp;").replace("'", "&apos;").replace("<", "&lt;").replace(">", "&gt;")
        ui = font(tok["fonts"]["ui"], T.FONT_FALLBACK_UI)
        grid = font(tok["fonts"]["mono"], "Noto Sans Mono CJK SC, monospace")
        # Date next to the time, like the big desktops: "Fri 18 Dec  09:27" (24-hour, the default everywhere,
        # same as the lock and login screens) or "Fri 18 Dec  09:27 AM" (bar.clock_24h off). A click shows the
        # long date. Waybar redraws it once a minute, on the minute.
        h24 = eff["bar"].get("clock_24h", True)
        tip = "<span font_family='%s' font_features='tnum'>{calendar}</span>" % grid
        if _upright(eff):
            # A side bar: two short lines, the long date (and AM or PM) on top of the hover text. A click swaps the time
            # for the day and the month, two short lines again, so the bar never gets wider.
            # The month is a size smaller, and one more where even that is too wide ("May" is 2.1 em).
            month = ("<small>%b</small>" if _side_room(eff) * 1.2 >= 2.1 * tok["bar_type"]["body"]
                     else "<span size='x-small'>%b</span>")
            words = {"format": CLOCK_SIDE_24H if h24 else CLOCK_SIDE_12H, "format-alt": "{:%d\n" + month + "}",
                     "tooltip-format": "<span font_family='%s'><b>%s</b></span>\n%s" % (
                         ui, "{:%A %d %B %Y}" if h24 else "{:%A %d %B %Y, %I:%M %p}", tip)}
        else:
            words = {"format": CLOCK_24H if h24 else CLOCK_12H, "format-alt": "{:%A %d %B %Y}",
                     "tooltip-format": tip}
        return {**words,
                "calendar": {"mode": "month",
                             "format": {"months": "<span font_family='%s'><b>{}</b></span>" % ui,
                                        "weekdays": "<span color='%s'>{}</span>" % ro["muted"],
                                        "today": "<span color='%s'><b>{}</b></span>" % ro["primary"]}}}
    if name == "moonphase":
        return {"exec": "moonmirror moon --bar", "return-type": "json", "interval": 3600}
    # Status items: icon only, the words in the tooltip (DESIGN 2.6); a click opens quick settings.
    if name == "power":
        return {"format": POWER_BAR_FORMAT, "tooltip": True, "tooltip-format": POWER_TOOLTIP,
                "format-icons": _power_icons(), "on-click": _quick(section="power")}
    # Icons from the bar's icon font (tokens.ICON_FONT), drawn 1.2x the bar text (waybar_css); the plain words
    # are the hover label.
    if name == "audio":
        # Speaker with more waves as the volume goes up; a crossed speaker when muted; a speaker with a slash and
        # the words "No speakers found" when the only output is the stand-in Dummy Output (build #13 picture 22:
        # the bar said "Volume 100%" while the Sound page said "No speakers found"). See _audio_icons.
        return {"format": AUDIO_BAR_FORMAT, "format-muted": AUDIO_BAR_FORMAT,
                "format-icons": _audio_icons(),
                "tooltip-format": AUDIO_TOOLTIP,
                "on-click": _quick(section="sound"),
                "on-click-right": _quick(("osd volume mute", "wpctl set-mute @DEFAULT_AUDIO_SINK@ toggle")),
                "on-scroll-up": _quick(("osd volume up", "wpctl set-volume -l 1 @DEFAULT_AUDIO_SINK@ 5%+")),
                "on-scroll-down": _quick(("osd volume down", "wpctl set-volume @DEFAULT_AUDIO_SINK@ 5%-"))}
    if name == "network":
        # Wi-Fi fan whose bars follow {signalStrength}; a network plug when wired; a crossed fan when offline.
        return {"format": "{icon}", "format-wifi": "{icon}", "format-icons": list(T.ICONS["wifi"]),
                "format-ethernet": T.ICONS["ethernet"], "format-linked": T.ICONS["ethernet"],
                "format-disconnected": T.ICONS["offline"], "format-disabled": T.ICONS["wifi_off"],
                "tooltip-format": "Network",
                # Plain words only: never the interface name ("enp0s1", build #13 picture 06-hover-net). And only what
                # the bar knows, which is the link: a network without internet looks the same from here, so the words
                # name the network and promise no connection.
                "tooltip-format-wifi": "Wi-Fi: {essid}, signal {signalStrength}%",
                "tooltip-format-ethernet": "Network cable plugged in",
                "tooltip-format-linked": "Cable plugged in, not connected yet",
                "tooltip-format-disconnected": "Not connected. Click to choose a network",
                "tooltip-format-disabled": "Wi-Fi is off. Click for Wi-Fi settings",
                "on-click": _quick(section="wifi")}
    if name == "battery":
        # A battery that empties with the level, plus the percent; a bolt while charging, a plug on mains.
        level = "{capacity}%"
        return {"format": "{icon} " + level, "format-charging": T.ICONS["charging"] + " " + level,
                "format-plugged": T.ICONS["plugged"] + " " + level,
                "format-not-charging": T.ICONS["plugged"] + " " + level,
                "format-icons": list(T.ICONS["battery"]),
                "tooltip-format": "Battery {capacity}%",
                "tooltip-format-discharging": "Battery {capacity}%, {time} left",
                "tooltip-format-charging": "Battery {capacity}%, charging, full in {time}",
                "tooltip-format-plugged": "Battery {capacity}%, plugged in",
                "tooltip-format-not-charging": "Battery {capacity}%, plugged in",
                "tooltip-format-full": "Battery full, plugged in",
                "states": {"warning": 25, "critical": 10},
                "on-click": _quick(section="power")}
    if name == "bluetooth":
        # Every state Waybar knows gets its own icon entry and its own plain words: the bare {status} showed the
        # raw "Bluetooth no-controller" (build #12, picture 25). "disabled" = switched off by the airplane key or
        # rfkill; "no-controller" = none answers: there is none, or it is still starting or has failed. The bar cannot
        # tell these apart, the page behind the click can.
        icon, off = T.ICONS["bluetooth"], T.ICONS["bluetooth_off"]
        return {"format": icon, "format-on": icon, "format-off": off, "format-disabled": off,
                "format-no-controller": off, "format-connected": T.ICONS["bluetooth_connected"],
                "tooltip-format": "Bluetooth", "tooltip-format-on": "Bluetooth is on. Nothing connected",
                "tooltip-format-off": "Bluetooth is off. Click for Bluetooth settings",
                "tooltip-format-disabled": "Bluetooth is switched off (airplane mode). Click for Bluetooth settings",
                "tooltip-format-no-controller": "Bluetooth is not available. Click to see why",
                "tooltip-format-connected": "Bluetooth: {device_alias}",
                "tooltip-format-connected-battery": "Bluetooth: {device_alias}, battery {device_battery_percentage}%",
                "on-click": _quick(section="bluetooth")}
    if name == "backlight":
        # A sun with fuller rays as the screen gets brighter. Waybar follows the kernel's change events; the
        # minute-long interval is only its fallback wake-up. Scrolling on it sets the brightness.
        return {"format": "{icon}", "format-icons": list(T.ICONS["brightness"]),
                "tooltip-format": "Brightness {percent}%", "scroll-step": 5, "interval": 60,
                "on-click": _quick(section="display")}
    if name == "notify":
        return {"exec": _notify_exec(), "return-type": "json", "signal": DND_SIGNAL, "interval": "once",
                "tooltip": True, "on-click": _quick(section="notifications")}
    if name == "session":
        return {"format": T.ICONS["session"], "tooltip-format": "Shut down, restart, log out or lock",
                "on-click": _quick(section="session")}
    if name == "quick":
        return {"format": T.ICONS["quick"], "tooltip-format": "Quick settings", "on-click": _quick()}
    if name == "tray":
        # Same gap between two tray icons as between two status icons (padding S2 + bar spacing S1 + padding
        # S2), and the same size as the drawn status icons (build #13 picture 05: keyboard and Askaroo touched).
        return {"spacing": 2 * _along_pad(eff) + T.S1, "icon-size": tok["bar_icon_px"]}
    if name == "cpu":
        return {"format": "CPU {usage}%", "interval": 5}
    if name == "memory":
        return {"format": "RAM {percentage}%", "interval": 10}
    if name == "temperature":
        return {"format": "{temperatureC}°C", "critical-threshold": 90, "interval": 10}
    if name == "gpu":
        # Reads only sysfs, so a sleeping laptop graphics card is never woken to show a number.
        return {"exec": "moonmirror gpu --bar", "return-type": "json", "interval": 10}
    if name == "media":
        return {"format": "♪ {title}", "format-paused": "⏸ {title}", "title-len": 32}
    if name == "gamemode":
        # Refreshed by a signal from game mode (no polling): pkill -RTMIN+8 waybar.
        return {"exec": "moonmirror game status --bar", "return-type": "json", "signal": 8, "interval": "once"}
    if name == "gaze":
        # The camera eye (gaze.py). Text is empty (module hidden) unless the camera is open; the tracker
        # refreshes it with SIGRTMIN+9 when the camera opens or closes (no polling). One click: camera off.
        return {"exec": "moonmirror gaze --bar", "return-type": "json", "signal": GZ.BAR_SIGNAL,
                "interval": "once", "hide-empty-text": True, "tooltip": True,
                "on-click": "moonmirror gaze off"}
    if name == "askaroo":
        return {"format": "✦", "tooltip-format": "Askaroo: click to show or hide",
                "on-click": "gdbus call --session --dest org.yutu.Askaroo --object-path /org/yutu/Askaroo "
                            "--method org.yutu.Askaroo1.Toggle"}
    if name == "spacer":
        return {"format": " ", "tooltip": False}
    return {}


def _upright(eff):
    """True for a bar at the left or right edge of the screen."""
    return eff["bar"]["position"] in ("left", "right")


def _along_pad(eff):
    """A status icon's padding along the bar, on each side of the glyph. Less on a side bar: a small screen is short,
    and the desktops, the clock and every icon stand on top of each other there."""
    return T.S1 if _upright(eff) else T.S2


def _side_room(eff):
    """The pixels a side bar has for one item, from edge to edge: its thickness without what its style draws."""
    return max(T.build(eff)["bar_icon_px"], eff["bar"]["height"] - BS.SIDE_FRAME[eff["bar"]["style"]])


def _side_tight(eff):
    """Too narrow for "100%" in the bar's text size (2.8 em in the interface font)? Then a number stands alone, the
    battery's one size smaller; the battery's hover text says "Battery 87%"."""
    return _side_room(eff) < 2.85 * T.build(eff)["bar_type"]["body"]


def _side_format(name, conf, tight):
    """One item's settings for a side bar: words that stand beside each other on a flat bar stand on top of each other,
    so the bar can keep the thickness the look asks for. The clock does this itself (_module_conf)."""
    conf = dict(conf)
    if name == "yutu":
        conf["format"] = "玉\n兔"
    elif name in ("battery", "cpu", "memory"):
        for key, val in conf.items():
            if key.startswith("format") and isinstance(val, str):
                val = val.replace(" {", "\n{")
                conf[key] = val.replace("}%", "}") if tight else val
    elif name == "temperature":
        conf["format"] = "{temperatureC}°"
    elif name == "gpu":
        # The words come from the command ("GPU ●" in one line of JSON): the space becomes JSON's line break.
        conf.update({"exec": conf["exec"] + r" | sed 's/GPU /GPU\\n/'", "justify": "center"})
    elif name == "media":
        conf.update({"format": "♪", "format-paused": "⏸"})      # the title and the artist are in the hover text
    if any("\n" in v for k, v in conf.items() if k.startswith("format") and isinstance(v, str)):
        conf["justify"] = "center"
    return conf


def _small_level(conf, tight=False):
    """The battery's percent in Pango <small> (1/1.2), so the digits stay the bar's text size while the
    module's icon is drawn 1.2x. Added after the bar style's text tweaks, which would upper-case the tag.
    tight (_side_tight): one size smaller again, and _side_format has taken the sign away."""
    level, small = (("{capacity}", "<span size='x-small'>{capacity}</span>") if tight
                    else ("{capacity}%", "<small>{capacity}%</small>"))
    return {k: (v.replace(level, small)
                if k.startswith("format") and isinstance(v, str) else v) for k, v in conf.items()}


def gaze_indicator(eff):
    """Where the camera eye goes while a camera feature (tracking wallpaper or privacy screen) is switched on:
    "bar", "dock" or None (both off). The owner cannot hide it: it is put first on the right of the bar (or on
    the dock when there is no bar) whatever the bar's item lists say. apply.py never starts the camera when
    there is neither (gaze.indicator_place)."""
    return GZ.indicator_place(eff)


def waybar_config(eff):
    bar, dock = eff["bar"], eff["dock"]
    bars = []
    eye = gaze_indicator(eff)
    if bar["enabled"]:
        vertical = _upright(eff)
        tight = vertical and _side_tight(eff)
        left, center, right = list(bar["left"]), list(bar["center"]), list(bar["right"])
        if vertical:
            # A window title is one long line: it would make a side bar as wide as the title.
            left, center, right = ([m for m in part if m != "window"] for part in (left, center, right))
        for m in ALWAYS_RIGHT:
            if m not in left + center + right:
                right.append(m)
        if "backlight" not in left + center + right and BACKLIGHT_FINDER():
            # A laptop screen: the brightness sun goes just before the battery (every look and preset).
            for part in (left, center, right):
                if "battery" in part:
                    part.insert(part.index("battery"), "backlight")
                    break
        if eye == "bar":
            left, center, right = ([m for m in part if m != "gaze"] for part in (left, center, right))
            right.insert(0, "gaze")
        b = {"name": "yutu-bar", "layer": "top", "position": bar["position"],
             ("width" if vertical else "height"): bar["height"], "spacing": T.S1,
             "modules-left": _bar_ids(left), "modules-center": _bar_ids(center),
             "modules-right": _bar_ids(right)}
        for m in SLOT_GROUPS:
            if m in left + center + right:
                # "inherit": the group lies along the bar (Waybar's default turns a group across it).
                b["group/" + SLOT_GROUPS[m]] = {"orientation": "inherit", "modules": [MODULE_IDS[m]]}
        geo = BS.base_style(bar["style"])
        if geo in ("floating", "pill", "islands"):
            # The bar's margin is the windows' outer gap, so its edges line up with the windows below it
            # (DESIGN 2.2); kept between 4 and 32 px so a huge gap never squeezes the bar off the screen.
            gap = max(T.S1, min(T.S8, eff["windows"]["gaps_out"]))
            for side in ("top", "bottom", "left", "right"):
                b["margin-" + side] = 0 if side == _opposite(bar["position"]) else gap
        used = set(left + center + right)
        for m in sorted(used):
            conf = _module_conf(m, eff)
            if vertical:
                conf = _side_format(m, conf, tight)
            conf = BS.module_format(bar["style"], m, conf, vertical)
            if m == "battery":
                conf = _small_level(conf, tight)
            if conf:
                b[MODULE_IDS[m]] = conf
        bars.append(b)
    if dock["enabled"]:
        d = {"name": "yutu-dock", "layer": "top", "position": dock["position"], "exclusive": False,
             "height" if dock["position"] == "bottom" else "width": dock["icon_size"] + T.S4,
             "modules-center": ["wlr/taskbar"],
             "wlr/taskbar": {"format": "{icon}", "icon-size": dock["icon_size"], "on-click": "activate",
                             "on-click-middle": "close", "tooltip-format": "{title}",
                             "app_ids-mapping": {}, "rewrite": {}}}
        pinned = []
        themes = icon_themes(eff)
        for i, app in enumerate(dock["pinned"]):
            installed, icon, name = APP_FINDER(app, themes)
            if not installed:            # e.g. a game store before it is installed: no button that does nothing
                continue
            launch = "gtk-launch %s || %s" % (app, app)
            if icon:
                mid = "image#dock-%d" % i
                d[mid] = {"path": icon, "size": dock["icon_size"], "on-click": launch}
            else:
                mid = "custom/dock-%d" % i
                shown = (name if name != app else _label(app)).replace("{", "{{").replace("}", "}}")  # Waybar formats
                d[mid] = {"format": shown, "tooltip-format": "Open %s" % shown,
                          "on-click": launch}
            pinned.append(mid)
        if pinned:
            d["modules-left"] = pinned
        if eye == "dock":
            d["modules-right"] = [MODULE_IDS["gaze"]]
            d[MODULE_IDS["gaze"]] = _module_conf("gaze", eff)
        # A set width keeps the dock a centred strip instead of the whole screen edge (Waybar grows it
        # if more windows are open than fit).
        cell = dock["icon_size"] + T.S4
        if dock["position"] == "bottom":
            d["width"] = max(4, len(pinned) + 3) * cell + T.S6
        else:
            d["height"] = max(4, len(pinned) + 3) * cell + T.S6
        for side in ("top", "bottom", "left", "right"):
            if side != _opposite(dock["position"]):
                d["margin-" + side] = T.S2
        bars.append(d)
    return "// " + HEADER + "\n" + json.dumps(bars, indent=2, ensure_ascii=False) + "\n"


def _opposite(side):
    return {"top": "bottom", "bottom": "top", "left": "right", "right": "left"}[side]


def _side_css(eff):
    """Rules for a bar at the left or right edge, after every bar style's own. The styles set each item's padding for a
    flat bar (left and right of it); here it belongs above and below, and every item is centred. Waybar lays a custom
    item (seal, bell, sliders, power button) at the start of its cell as narrow as its glyph, so those hung at the
    bar's edge: they get the cell's width, and a label centres its own text. The widest item sets the bar's thickness,
    so nothing beside a desktop's sign, no margin, and words no wider than the cell."""
    ty, room = T.build(eff)["bar_type"], _side_room(eff)
    seal_room = room - BS.SEAL_FRAME.get(eff["bar"]["style"], 0)
    seal_gap = max(0, min(T.S1, (seal_room - ty["heading"]) // 2))
    # "CPU", "RAM", "GPU", "100" and "100°" are at most 2.4 em wide.
    words = min(ty["body"], max(8, int(room / 2.4)))
    custom = ", ".join("%s #%s" % (BS.BAR, i.replace("/", "-")) for m, i in MODULE_IDS.items()
                       if i.startswith("custom/") and m != "yutu")
    return ["%s .modules-left, %s .modules-center, %s .modules-right { padding: %dpx 0; }" % (
                BS.BAR, BS.BAR, BS.BAR, T.S1),
            "%s .module { padding: %dpx 0; margin: 0; }" % (BS.BAR, T.S1),
            "%s #workspaces { padding: 0; margin: 0; }" % BS.BAR,
            "%s #workspaces button { padding: %dpx 0; margin: 0; }" % (BS.BAR, T.S1),
            "%s { font-size: %dpx; }" % (", ".join("%s #%s" % (BS.BAR, i) for i in (
                "cpu", "memory", "temperature", "custom-gpu")), words),
            "%s { min-width: %dpx; }" % (custom, room),
            "%s #custom-yutu { padding: %dpx 0; margin: %dpx %dpx; min-width: %dpx; }" % (
                BS.BAR, T.S1, T.S1, seal_gap, max(0, seal_room - 2 * seal_gap))]


def waybar_css(eff):
    """The shared bar and dock CSS. Every size, radius, duration and colour is a token (tokens.py); the
    seven extra bar styles (barstyles.py) are appended after it and read the same tokens."""
    bar, tok = eff["bar"], T.build(eff)
    ro, ty, fo, m = tok["roles"], tok["bar_type"], tok["fonts"], tok["motion"]
    geo = BS.base_style(bar["style"])          # the new styles reuse one of the four old shapes
    rad = tok["bar_radius"]
    outer = {"floating": rad["card"], "attached": 0, "islands": rad["card"], "pill": T.PILL}[geo]
    # Concentric: the seal and workspace pills sit 4 px inside the bar, so their radius is the bar's - 4.
    inner = {"floating": rad["inner"], "attached": rad["control"], "islands": rad["inner"], "pill": T.PILL}[geo]
    lvl1 = T.ELEVATION[1]
    rim_color = css_rgba(ro["primary"], lvl1["border_alpha"])
    window_bg = "transparent" if geo == "islands" else css_rgba(ro["canvas"], bar["opacity"])
    rim = "none" if geo in ("attached", "islands") else "%dpx solid %s" % (lvl1["border"], rim_color)
    module_ids = ", ".join("#" + MODULE_IDS[m_].replace("/", "-").replace("hyprland-", "")
                           for m_ in MODULE_IDS if m_ not in ("yutu", "workspaces"))
    icon_ids = ("#pulseaudio, #network, #battery, #backlight, #bluetooth, #power-profiles-daemon, #custom-quick,"
                " #custom-notify, #custom-session")
    # The window prefix outranks the bar styles' "* { font }" and ".module { font-size }" rules, so the icons
    # keep the icon font and the same size in every style.
    glyph_ids = ", ".join("window#waybar.yutu-bar #" + MODULE_IDS[m_].replace("/", "-") for m_ in GLYPH_MODULES)
    # Fixed slots (SLOT_GROUPS): every status icon is at least one icon wide along the bar, even before its
    # first text arrives, and the late items' groups hold that size while the item itself is still hidden.
    vertical = _upright(eff)
    along = "min-height" if vertical else "min-width"
    cell, pad = tok["bar_icon_px"], _along_pad(eff)
    # The terminal style wraps the power glyph as "[◑]" (barstyles.module_format): room for two mono brackets.
    brackets = 2 * round(0.6 * ty["body"]) if bar["style"] == "terminal" and not vertical else 0
    slots = {"power": cell + 2 * pad + brackets, "notify": cell + 2 * pad + brackets,
             "tray": TRAY_SLOTS * cell + (TRAY_SLOTS - 1) * (2 * pad + T.S1) + 2 * pad}
    motion_on = m["on"] and "bar_motion" not in eff["_drops"] and bar.get("motion", "hover") != "off"
    hover = T.css_transition(m if motion_on else T.motion("off"))
    out = ["/* %s */" % HEADER,
           "* { font-family: %s, %s; font-size: %dpx; min-height: 0; border: none; border-radius: 0; }" % (
               css_str(fo["ui"]), T.FONT_FALLBACK_UI, ty["body"]),
           # Waybar 0.16 src/bar.cpp: the window is named "waybar" and gets the config "name" as a class.
           "window#waybar.yutu-bar { background: %s; color: %s; border: %s; border-radius: %dpx; }" % (
               window_bg, ro["text"], rim, outer),
           "tooltip { background: %s; color: %s; border: %dpx solid %s; border-radius: %dpx; }" % (
               ro["overlay"], ro["text"], lvl1["border"], rim_color, tok["radius"]["control"]),
           "tooltip label { padding: %dpx %dpx; }" % (T.S1, T.S2),
           # The seal: brush font on two characters, the one highlight chip on the screen (DESIGN 2.9).
           "#custom-yutu { font-family: %s, %s; font-size: %dpx; color: %s; background: %s;"
           " padding: 0 %dpx; margin: %dpx 0 %dpx %dpx; border-radius: %dpx; }" % (
               css_str(fo["title"]), T.FONT_FALLBACK_TITLE, ty["heading"], ro["on_highlight"], ro["highlight"],
               T.S2, T.S1, T.S1, T.S1, inner),
           # The clock: the interface font with tabular figures, never the brush (DESIGN 2.1).
           "#clock { font-family: %s, %s; font-weight: 500; %s }" % (css_str(fo["ui"]), T.FONT_FALLBACK_UI,
                                                                      T.TABULAR),
           "#workspaces { margin: 0 %dpx; }" % T.S1,
           "#workspaces button { color: %s; padding: 0 %dpx; margin: %dpx 0; min-width: 0; border-radius: %dpx;"
           " background: transparent; %s }" % (ro["muted"], T.S1, T.S1, inner, hover),
           "#workspaces button.empty { color: %s; }" % css_rgba(ro["muted"], 0.55),
           "#workspaces button.active { color: %s; background: %s; padding: 0 %dpx; }" % (
               ro["on_primary"], ro["primary"], T.S3),
           "#workspaces button.urgent { color: %s; background: %s; }" % (ro["on_danger"], ro["danger"]),
           "#workspaces button:hover { background: %s; }" % css_rgba(ro["primary"], 0.25),
           "%s { color: %s; padding: 0 %dpx; %s }" % (module_ids, ro["text"], T.S3, hover),
           # Status icons evenly spaced, one padding for all; the drawn ones from the icon font at 1.2x the text.
           "%s { padding: 0 %dpx; margin: 0; %s: %dpx; }" % (icon_ids, T.S2, along, cell),
           " ".join("#%s { %s: %dpx; }" % (SLOT_GROUPS[m_], along, px) for m_, px in slots.items()),
           # The tray's own icons sit ICON_GAP apart (its "spacing"); its edges get the same S2 as the status icons.
           "#tray { padding: 0 %dpx; margin: 0; }" % T.S2,
           "%s { background: %s; border-radius: %dpx; }" % (
               ", ".join(i + ":hover" for i in icon_ids.split(", ")), css_rgba(ro["primary"], 0.18), inner),
           "#pulseaudio.muted { color: %s; }" % ro["disabled"],
           "#power-profiles-daemon.performance { color: %s; }" % ro["highlight"],
           "#power-profiles-daemon.balanced { color: %s; }" % ro["text"],
           "#power-profiles-daemon.power-saver { color: %s; }" % ro["secondary"],
           "#battery.charging { color: %s; }" % ro["secondary"],
           "#battery.warning { color: %s; }" % ro["highlight"],
           "#battery.critical, #temperature.critical { color: %s; }" % ro["danger"],
           "#custom-gamemode.on { color: %s; }" % ro["highlight"],
           # The camera eye: the look's urgent colour so it is never missed.
           "#custom-gaze.on { color: %s; padding: 0 %dpx; }" % (ro["danger"], T.S2)]
    if geo == "islands":
        out.append("window#waybar.yutu-bar .modules-left, window#waybar.yutu-bar .modules-center,"
                   " window#waybar.yutu-bar .modules-right"
                   " { background: %s; border-radius: %dpx;"
                   " border: %dpx solid %s; padding: 0 %dpx; }" % (css_rgba(ro["canvas"], bar["opacity"]),
                                                                   rad["card"], lvl1["border"], rim_color, T.S1))
    style_css = BS.bar_css(bar["style"], eff["colors"], BS.opts_from_look(eff))
    if style_css and bar["enabled"]:
        out.append(style_css.rstrip("\n"))
    # No window open: the title is empty, and its padding, underline or frame would stand beside the desktops with
    # nothing in it. Waybar marks the bar's window "empty" then. After the style's rules and stronger than all of them.
    out.append("%s.empty #window { min-width: 0; padding: 0; margin: 0; border: none; background: transparent;"
               " box-shadow: none; }" % BS.BAR)
    if vertical:
        out.extend(_side_css(eff))
    # Status icons from the icon font at 1.2x the bar text (the battery's digits are put back in <small>).
    # The battery digits fall back to the style's text font: mono in the terminal style, the UI font elsewhere.
    text_font = ("%s, monospace" % css_str(fo["mono"]) if bar["style"] == "terminal"
                 else "%s, %s" % (css_str(fo["ui"]), T.FONT_FALLBACK_UI))
    out.append("%s { font-family: %s, %s; font-size: %dpx; }" % (
        glyph_ids, css_str(T.ICON_FONT), text_font, tok["bar_icon_px"]))
    sheet, control = tok["radius"]["sheet"], tok["radius"]["control"]
    out.append("window#waybar.yutu-dock { background: %s; border-radius: %dpx; border: %dpx solid %s; color: %s; }" % (
        css_rgba(ro["canvas"], dock_alpha(bar["opacity"])), sheet, lvl1["border"], rim_color, ro["text"]))
    out.append("#taskbar button { padding: %dpx; margin: 0; border-radius: %dpx; %s }" % (T.S1, control, hover))
    buttons = ["window#waybar.yutu-dock #image"] + ["window#waybar.yutu-dock #custom-dock-%d" % i
                                             for i in range(len(eff["dock"]["pinned"]))]
    out.append("%s { padding: %dpx %dpx; margin: 0; border-radius: %dpx; }" % (
        ", ".join(buttons), T.S1, T.S2, control))
    out.append("%s { background: %s; }" % (", ".join(b + ":hover" for b in buttons), css_rgba(ro["primary"], 0.25)))
    out.append("#taskbar button.active { background: %s; }" % css_rgba(ro["primary"], 0.35))
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- kitty, fuzzel, mako, GTK

def dock_alpha(bar_opacity):
    """The dock part's solidity: a solid bar has a solid dock; a see-through bar's dock is a little clearer."""
    return 1.0 if bar_opacity >= 1.0 else max(0.5, bar_opacity - 0.1)


def kitty_alpha(eff):
    """kitty's own see-through: solid (1.0) whenever the look's windows are solid (the default look, and any
    look with both window opacities at 1.0) or transparency is dropped; only a see-through look gets the
    level-0 surface alpha. Hyprland's window opacity multiplies on top, so a solid look must be 1.0 here too."""
    w = eff["windows"]
    if "transparency" in eff["_drops"] or (w["active_opacity"] >= 1.0 and w["inactive_opacity"] >= 1.0):
        return 1.0
    return T.SURFACE_ALPHA


def kitty_conf(eff):
    tok = T.build(eff)
    ro = tok["roles"]
    bg, fg = ro["canvas"], ro["text"]
    pairs = [("foreground", fg), ("background", bg), ("selection_foreground", ro["on_primary"]),
             ("selection_background", ro["primary"]), ("cursor", fg), ("cursor_text_color", bg),
             ("url_color", ro["primary"]), ("active_border_color", ro["primary"]),
             ("inactive_border_color", ro["muted"]),
             ("active_tab_foreground", ro["on_primary_strong"]), ("active_tab_background", ro["primary_strong"]),
             ("inactive_tab_foreground", ro["muted"]), ("inactive_tab_background", ro["raised"]),
             ("color0", ro["raised"]), ("color8", ro["disabled"]),
             ("color1", ro["danger"]), ("color9", ro["danger_bright"]),
             ("color2", ro["secondary"]), ("color10", ro["secondary_bright"]),
             ("color3", ro["highlight"]), ("color11", ro["highlight_bright"]),
             ("color4", ro["primary"]), ("color12", ro["primary_bright"]),
             ("color7", ro["muted"]), ("color15", fg)]
    out = ["# " + HEADER, "font_family family=%s" % css_str(tok["fonts"]["mono"]),
           "font_size %s" % T.pt(tok["mono_pt"]),
           "window_padding_width %d" % T.S2,
           "background_opacity %s" % num(kitty_alpha(eff))]
    out += ["%-22s %s" % kv for kv in pairs]
    return "\n".join(out) + "\n"


def fuzzel_ini(eff):
    """The launcher: a level-2 floating surface (DESIGN 2.3), card radius, 16/12 padding."""
    tok = T.build(eff)
    ro, ty, fo = tok["roles"], tok["type"], tok["fonts"]
    lvl2 = T.ELEVATION[2]
    return "\n".join([
        "# " + HEADER, "[main]",
        "font=%s:pixelsize=%d,Noto Sans CJK SC:pixelsize=%d" % (fo["ui"], ty["body"], ty["body"]),
        'prompt="玉兔 › "', "terminal=foot", "layer=overlay", "width=40", "lines=12",
        "horizontal-pad=%d" % T.S4, "vertical-pad=%d" % T.S3, "inner-pad=%d" % T.S2,
        "icons-enabled=yes",
        "icon-theme=%s" % _icon_theme(eff), "",
        "[colors]",
        "background=%s" % hex8(ro["canvas"], T.SURFACE_ALPHA), "text=%s" % hex8(ro["text"]),
        "prompt=%s" % hex8(ro["highlight"]), "placeholder=%s" % hex8(ro["muted"]),
        "input=%s" % hex8(ro["text"]), "match=%s" % hex8(ro["primary"]),
        "selection=%s" % hex8(ro["primary_strong"]), "selection-text=%s" % hex8(ro["on_primary_strong"]),
        "selection-match=%s" % hex8(ro["on_primary_strong"]),
        "border=%s" % hex8(ro["primary"], lvl2["border_alpha"]), "",
        "[border]", "width=%d" % lvl2["border"],
        "radius=%d" % tok["radius"]["card"], ""])


NOTICES_KEPT = 50


def mako_config(eff):
    """Notifications (DESIGN 2.7): app name small and muted, title 14/600, body 14; border muted (urgent is
    the only coloured one); 5 s, urgent 10 s. Modes: yutu-game (game mode) and do-not-disturb (quick settings
    panel) hide everything but urgent ones; the panel needs this section in every rendered config."""
    tok = T.build(eff)
    ro, ty, fo, s = tok["roles"], tok["type"], tok["fonts"], eff["sounds"]
    lvl1 = T.ELEVATION[1]
    # mako expands %a/%s/%b and turns a written backslash-n into a line break; Pango's size is in points
    # (12 px = 9 pt).
    fmt = '<span size="%spt" foreground="%s">%%a</span>\\n<b>%%s</b>\\n%%b' % (T.pt(ty["meta"] * 0.75), ro["muted"])
    out = ["# " + HEADER, "font=%s %dpx" % (fo["ui"], ty["body"]),
           # Fully solid (alpha FF) so a window behind never shows through the words.
           "background-color=#%s" % hex8(ro["raised"]).upper(),
           "text-color=%s" % ro["text"], "border-color=%s" % ro["muted"],
           "progress-color=over %s" % ro["secondary"], "border-size=%d" % lvl1["border"],
           "border-radius=%d" % tok["radius"]["card"], "padding=%d" % T.S4, "margin=%d" % T.S3,
           # Wide enough for two short lines; long text wraps onto more lines (up to height) instead of
           # ending in "...". Same as the skel file desktop/full-moon/skel/.config/mako/config.
           "width=380", "height=240", "max-icon-size=%d" % (2 * T.S6), "max-visible=4", "default-timeout=5000",
           # Notices kept for the list in the quick settings panel (left alone, the notice program keeps 5). The skel
           # file has the same number.
           "max-history=%d" % NOTICES_KEPT,
           "anchor=top-right", "format=%s" % fmt]
    if s["enabled"] and s["notify_file"]:
        out.append("on-notify=exec pw-play %s" % _shell_quote(s["notify_file"]))
    out += ["", "[urgency=low]", "border-color=%s" % ro["disabled"], "",
            "[urgency=high]", "border-color=%s" % ro["danger"], "default-timeout=10000"]
    # Screenshots (yutu-shot): a thumbnail big enough to recognise.
    out += ["", "[app-name=Screenshot]", "max-icon-size=128"]
    # Game mode turns on mako's "yutu-game" mode (makoctl mode -a yutu-game): only urgent ones pop up.
    out += ["", "[mode=yutu-game]", "invisible=1", "", "[mode=yutu-game urgency=high]", "invisible=0"]
    # Do not disturb (quick settings panel: makoctl mode -a do-not-disturb): silent, urgent ones still show.
    out += ["", "[mode=do-not-disturb]", "invisible=1", "on-notify=none", "",
            "[mode=do-not-disturb urgency=high]", "invisible=0"]
    return "\n".join(out) + "\n"


def _shell_quote(s):
    return "'" + s.replace("'", "'\\''") + "'"


def _icon_theme(eff):
    """look.icon_theme_for (a Papirus theme follows light/dark) when look.py has it, else the named theme."""
    fn = getattr(L, "icon_theme_for", None)
    if fn is not None:
        try:
            return fn(eff)
        except Exception:  # noqa: BLE001 - a broken key never stops rendering
            pass
    return eff["icons"]["theme"]


# libadwaita / adw-gtk3 colour names -> role (DESIGN 2.4).
GTK_COLORS = (
    ("accent_color", "primary"), ("accent_bg_color", "primary_strong"), ("accent_fg_color", "on_primary_strong"),
    ("destructive_color", "danger"), ("destructive_bg_color", "danger"), ("destructive_fg_color", "on_danger"),
    ("success_color", "secondary"), ("success_bg_color", "secondary"), ("success_fg_color", "on_secondary"),
    ("warning_color", "highlight"), ("warning_bg_color", "highlight"), ("warning_fg_color", "on_highlight"),
    ("error_color", "danger"), ("error_bg_color", "danger"), ("error_fg_color", "on_danger"),
    ("window_bg_color", "canvas"), ("window_fg_color", "text"),
    ("view_bg_color", "canvas"), ("view_fg_color", "text"),
    ("headerbar_bg_color", "raised"), ("headerbar_fg_color", "text"),
    ("headerbar_backdrop_color", "canvas"),
    ("sidebar_bg_color", "raised"), ("sidebar_fg_color", "text"),
    ("card_bg_color", "raised"), ("card_fg_color", "text"),
    ("dialog_bg_color", "raised"), ("dialog_fg_color", "text"),
    ("popover_bg_color", "overlay"), ("popover_fg_color", "text"),
)
# Role colours under their own names too (yutu_<role>): the quick panel and input window read these.
EXPORT_ROLES = ("canvas", "raised", "overlay", "text", "muted", "disabled", "primary", "primary_strong",
                "on_primary_strong", "secondary", "highlight", "danger")


def gtk_css(eff, version):
    """GTK colours from the roles. GTK 3 (adw-gtk3) and GTK 4 read @define-color; libadwaita 1.6+ widgets read
    CSS variables, so GTK 4 also gets a :root block with the same values (GTK 3 has no custom properties)."""
    ro = T.build(eff)["roles"]
    out = ["/* %s */" % HEADER]
    if version == 3:
        out += ["@define-color theme_selected_bg_color %s;" % ro["primary_strong"],
                "@define-color theme_selected_fg_color %s;" % ro["on_primary_strong"]]
    out += ["@define-color %s %s;" % (name, ro[role]) for name, role in GTK_COLORS]
    out += ["@define-color yutu_%s %s;" % (role, ro[role]) for role in EXPORT_ROLES]
    if version == 4:
        out.append(":root {")
        out += ["    --%s: %s;" % (name.replace("_", "-"), ro[role]) for name, role in GTK_COLORS]
        out.append("}")
    return "\n".join(out) + "\n"


def gtk_settings(eff):
    tok = T.build(eff)
    return "\n".join(["# " + HEADER, "[Settings]", "gtk-application-prefer-dark-theme=%d" % (1 if tok["dark"] else 0),
                      # adw-gtk3: the libadwaita look for GTK 3 apps (adw-gtk-theme package); dark or light
                      # follows the line above.
                      "gtk-theme-name=adw-gtk3",
                      "gtk-icon-theme-name=%s" % _icon_theme(eff), "gtk-cursor-theme-name=%s" % eff["cursor"]["theme"],
                      "gtk-cursor-theme-size=%d" % eff["cursor"]["size"],
                      "gtk-font-name=%s %s" % (tok["fonts"]["ui"], T.pt(tok["gtk_pt"])),
                      "gtk-enable-event-sounds=%d" % (1 if eff["sounds"]["enabled"] else 0),
                      "gtk-sound-theme-name=%s" % eff["sounds"]["theme"],
                      "gtk-enable-animations=%d" % (1 if tok["motion"]["on"] else 0), ""])


def _is_dark(hex_color):
    return T.is_dark(hex_color)


def gsettings(eff):
    tok = T.build(eff)
    iface = "org.gnome.desktop.interface"
    return [
        (iface, "color-scheme", "prefer-dark" if tok["dark"] else "prefer-light"),
        (iface, "gtk-theme", "adw-gtk3"),
        (iface, "cursor-theme", eff["cursor"]["theme"]), (iface, "cursor-size", str(eff["cursor"]["size"])),
        (iface, "icon-theme", _icon_theme(eff)),
        (iface, "font-name", "%s %s" % (tok["fonts"]["ui"], T.pt(tok["gtk_pt"]))),
        (iface, "monospace-font-name", "%s %s" % (tok["fonts"]["mono"], T.pt(tok["mono_pt"]))),
        (iface, "enable-animations", "true" if tok["motion"]["on"] else "false"),
        ("org.gnome.desktop.sound", "event-sounds", "true" if eff["sounds"]["enabled"] else "false"),
        ("org.gnome.desktop.sound", "theme-name", eff["sounds"]["theme"]),
    ]


# ---------------------------------------------------------------- files other Yutu parts read

def look_colors_json(eff):
    """~/.config/yutu/look-colors.json: the colour roles for the quick settings panel (quickmoon/theme.py) and
    yutu-theme-sync (Qt 5/6 colour scheme and icon theme). Format asked for by both: role -> "#RRGGBB" and
    "dark"; "icons" is the icon theme for the look's light/dark side; "note" carries the made-by mark."""
    tok = T.build(eff)
    ro = tok["roles"]
    data = {"note": HEADER}
    for role in ("canvas", "raised", "overlay", "text", "muted", "primary", "primary_strong", "secondary",
                 "highlight", "danger"):
        data[role] = ro[role]
    data["dark"] = tok["dark"]
    data["icons"] = _icon_theme(eff)
    return json.dumps(data, indent=2) + "\n"


def login_colors_css(eff):
    """~/.config/yutu/login-colors.css for the login screen (desktop/full-moon greeter). yutu-install, or a
    later "use my look on the login screen" action, copies it to /etc/greetd/yutu-greeter-colors.css."""
    tok = T.build(eff)
    ro = tok["roles"]
    # the still sky behind the sign-in: a darker top for dark looks, a lighter one for light looks
    sky = (("top", "shade(@window_bg_color, %s)" % (0.6 if tok["dark"] else 1.02)),
           ("mid", "mix(@window_bg_color, @accent_bg_color, 0.3)"),
           ("low", "mix(@window_bg_color, @accent_bg_color, %s)" % (0.4 if tok["dark"] else 0.9)))
    names = (("window_bg_color", "canvas"), ("window_fg_color", "text"), ("accent_color", "primary"),
             ("accent_bg_color", "primary_strong"), ("accent_fg_color", "on_primary_strong"),
             ("destructive_bg_color", "danger"), ("yutu_muted", "muted"), ("yutu_secondary", "secondary"),
             ("yutu_highlight", "highlight"), ("yutu_raised", "raised"), ("yutu_overlay", "overlay"))
    return "\n".join(["/* %s */" % HEADER] + ["@define-color %s %s;" % (n, ro[r]) for n, r in names] +
                     ["@define-color yutu_sky_%s %s;" % s for s in sky]) + "\n"


def _hyprlang_value(text):
    """hyprlang starts a comment at "#"; "##" is a literal one. Newlines never reach here (look.clean)."""
    return text.replace("\n", " ").replace("#", "##")


def lock_look_conf(eff):
    """~/.config/hypr/yutu-lock-look.conf, sourced by hyprlock.conf (desktop/full-moon lock screen). Variable
    names and formats are the ones hyprlock.conf and test_yutu_idle.py LOOK_VARIABLES expect."""
    tok = T.build(eff)
    ro, m = tok["roles"], tok["motion"]
    wp = eff["wallpaper"]
    background = wp["file"] if wp["kind"] == "image" and wp["file"] else "screenshot"
    speed = eff["animations"]["speed"] if m["on"] else 1.0
    quick = max(1, round(1.2 / speed))
    standard = max(2, round(2.4 / speed))
    exit_ = max(1, min(standard - 1, round(1.6 / speed)))
    values = [
        ("yutu_font_ui", _hyprlang_value(tok["fonts"]["ui"])),
        ("yutu_font_title", _hyprlang_value(tok["fonts"]["title"])),
        ("yutu_radius_small", str(tok["radius"]["control"])),
        ("yutu_lock_background", _hyprlang_value(background)),
        ("yutu_canvas", rgba(ro["canvas"])),
        ("yutu_scrim", rgba(ro["canvas"], 0.35)),
        ("yutu_raised", rgba(ro["raised"], 0.85)),
        ("yutu_text", rgba(ro["text"])),
        ("yutu_muted", rgba(ro["muted"])),
        ("yutu_border", rgba(ro["primary"], T.ELEVATION[2]["border_alpha"])),
        ("yutu_primary", rgba(ro["primary"])),
        ("yutu_secondary", rgba(ro["secondary"])),
        ("yutu_danger", rgba(ro["danger"])),
        ("yutu_seal", rgba(ro["highlight"])),
        ("yutu_seal_text", rgba(ro["on_highlight"])),
        ("yutu_shadow", rgba(ro["canvas"], T.ELEVATION[2]["shadow_alpha"])),
        ("yutu_danger_hex", ro["danger"].lstrip("#")),
        ("yutu_motion", "1" if m["on"] else "0"),
        ("yutu_speed_quick", str(quick)),
        ("yutu_speed_standard", str(standard)),
        ("yutu_speed_exit", str(exit_)),
    ]
    return "\n".join(["# " + HEADER] + ["$%s = %s" % kv for kv in values]) + "\n"


def askaroo_settings(eff):
    a = eff["askaroo"]
    size = {"auto": "auto", "small": "small", "medium": "medium", "large": "large", "huge": "huge"}[a["size"]]
    # yutuCorner: Askaroo moves to this corner once each time it changes (dragging him still works after).
    out = {"size": size, "opacity": a["opacity"], "frameRate": a["frame_rate"], "yutuCorner": a["corner"]}
    # Askaroo's own panel theme keys (askaroo/src/askaroo/ui/panels/theme.py: theme.preset, theme.accent,
    # theme.background, theme.tint), filled from the same roles as the rest of the desktop, so his menu and
    # windows stop using a blue that belongs to no look. Skipped when the look says Askaroo keeps his own
    # theme (askaroo.follow_look false), so a theme picked in Askaroo is not replaced on every apply.
    if L.get_key(eff, "askaroo.follow_look", True) is not False:
        ro = T.build(eff)["roles"]
        out.update({"theme.preset": "system", "theme.accent": ro["primary"].lower(),
                    "theme.background": ro["raised"].lower(), "theme.tint": 0.92})
    return out


# ---------------------------------------------------------------- all together

def screen_shader_file(eff):
    """(file name inside ~/.config/hypr, GLSL text) for the screen effects, or (None, None) when they are off
    or a snippet file is missing (then no shader at all)."""
    src = SFX.build_shader(eff["screen_fx"], eff["colors"])
    if src is None:
        return None, None
    return SFX.shader_filename(src), src


def render(look, game=False, on_battery=False, environ=None):
    eff = effective(look, game, on_battery)
    name, shader = screen_shader_file(eff)
    screen_opts = {}
    if name:
        screen_opts = SFX.hypr_options(eff["screen_fx"], os.path.join(L.config_home(environ), "hypr", name))
    files = {
        "hypr/yutu-look.lua": hyprland_lua(look, eff, screen_opts),
        "hypr/hyprpaper.conf": hyprpaper_conf(eff),
        "waybar/config.jsonc": waybar_config(eff),
        "waybar/style.css": waybar_css(eff),
        "kitty/yutu-look.conf": kitty_conf(eff),
        "fuzzel/fuzzel.ini": fuzzel_ini(eff),
        "mako/config": mako_config(eff),
        "gtk-3.0/gtk.css": gtk_css(eff, 3),
        "gtk-4.0/gtk.css": gtk_css(eff, 4),
        "gtk-3.0/settings.ini": gtk_settings(eff),
        "gtk-4.0/settings.ini": gtk_settings(eff),
        "hypr/yutu-lock-look.conf": lock_look_conf(eff),
        "yutu/look-colors.json": look_colors_json(eff),
        "yutu/login-colors.css": login_colors_css(eff),
    }
    if name:
        files["hypr/" + name] = shader
    return Rendered(files, gsettings(eff), askaroo_settings(eff), eff)
