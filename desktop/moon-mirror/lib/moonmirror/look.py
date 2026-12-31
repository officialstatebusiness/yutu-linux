"""The look format.

A look is a nested dict saved as JSON (~/.config/yutu/look.json). Every key, its default and its allowed
values are in SCHEMA below, so the settings window, the command line and imported files are all checked
the same way. Unknown keys are dropped and bad values fall back to the default, with a note, so a broken
or hostile preset can never stop the desktop from starting.

A preset file (.yutulook) is a zip holding look.json plus the files it uses (wallpaper, shader). Import
only ever extracts those files into ~/.local/share/yutu/looks/<name>/, by safe flat names, with size limits.
"""

import copy
import hashlib
import io
import json
import os
import re
import unicodedata
import zipfile

from . import gaze as _gaze
from . import pointerfx as _pointerfx
from . import privacy as _privacy
from . import screenfx as _screenfx

HEX = re.compile(r"^#[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?$")
NAME_OK = re.compile(r"^[\w .'()+-]{1,48}$", re.UNICODE)
FONT_OK = re.compile(r"^[\w .,'+-]{1,64}$", re.UNICODE)
THEME_OK = re.compile(r"^[\w.+-]{1,64}$")
# A Hyprland key combination as hl.bind() takes it ("SUPER + CTRL + 0"): up to four modifiers, then one key
# name (letters, digits, underscores, as in "Escape", "F12", "XF86Tools"). "" = no key.
KEY_OK = re.compile(r"^((SUPER|CTRL|ALT|SHIFT) \+ ){0,4}[A-Za-z0-9_]{1,24}$")
_MODIFIERS = {"super": "SUPER", "ctrl": "CTRL", "control": "CTRL", "alt": "ALT", "shift": "SHIFT"}

BAR_MODULES = (
    "yutu", "workspaces", "window", "clock", "moonphase", "power", "audio", "network", "battery",
    "tray", "cpu", "memory", "temperature", "gpu", "media", "gamemode", "askaroo", "spacer",
    "bluetooth", "notify", "session",   # always added on the right by render.waybar_config
    "backlight",  # screen brightness (a sun); render.py adds it next to the battery on a screen that has a backlight
    "gaze",       # camera eye: shown only while the viewer tracker has the camera open (render.py forces it on)
    "windows",    # the open windows as buttons (a taskbar), for the "one bar at the bottom" layout (layouts.py)
)
WINDOW_STYLES = ("tiling", "floating")
ANIMATION_STYLES = ("calm", "snappy", "bouncy", "dramatic", "drift", "off")
WIDGETS = ("clock", "moon", "system", "note")
CORNERS = ("top-left", "top-right", "bottom-left", "bottom-right")
# screen_fx = the whole screen shader, screen_fx_motion = only its motion (screenfx.py), pointer_fx = cursor
# trail and click effects (pointerfx.py), bar_motion = bar hover fades and flashes (barstyles.py).
DROPPABLE = ("blur", "shadow", "animations", "animated_wallpaper", "widgets", "border_spin", "dim",
             "transparency", "askaroo") + _screenfx.DROPPABLE + (_pointerfx.DROP_NAME, "bar_motion")
# Added in look version 2: old saved drop lists get these added once (see clean()).
NEW_IN_V2_DROPS = _screenfx.DROPPABLE + (_pointerfx.DROP_NAME, "bar_motion")
SHADERS = ("moon-tide", "karst-aurora", "ink-stars", "jade-rain", "neon-grid",
           "shanshui-mist", "plum-fall", "koi-pond", "neon-rain", "red-core",
           # These follow the viewer (they read u_view/u_track; see gaze.py and share/shaders/README.md).
           "gaze-dragon", "gaze-lion", "glow-field")
# Shaders that can follow where the viewer sits. gaze.tracking_wallpaper() decides from the shader's code
# (so an own .frag that reads u_view works too); this list is only for the settings window's wording.
TRACKING_SHADERS = ("gaze-dragon", "gaze-lion", "glow-field")
GLOW_STYLES = ("still", "spin", "breathe", "chase")      # glow-field.frag GLOW_STYLE 0..3
BAR_STYLES = ("floating", "attached", "islands", "pill",
              "neon", "terminal", "glass", "lattice", "scroll", "pagoda", "tactical")   # last 7: barstyles.py
# How windows appear and leave (Hyprland windowsIn/windowsOut style; names checked in Hyprland v0.57.2
# src/animation/AnimationManager.cpp styleValidInConfigVar and WindowAnimationController.cpp:
# "slide [top|bottom|left|right]", "popin N%", "gnomed"). "auto" keeps the animation style's own choice.
OPEN_STYLES = ("auto", "pop", "zoom", "slide", "rise", "fold")
LOOK_VERSION = 2
QUALITY_LEVELS = ("light", "balanced", "rich")
APPEARANCE_MODES = ("auto", "light", "dark")


def _hex(v):
    return isinstance(v, str) and bool(HEX.match(v))


_hex.kind = "color"


def _color_list(v):
    return isinstance(v, list) and 1 <= len(v) <= 6 and all(_hex(c) for c in v)


def _num(lo, hi, integer=False):
    def check(v):
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return False
        if integer and int(v) != v:
            return False
        return lo <= v <= hi
    check.range = (lo, hi, integer)       # read by the settings window
    return check


# Variable refresh modes and the compositor's misc vrr value for each.
ADAPTIVE_SYNC = ("fullscreen", "off", "always")
ADAPTIVE_SYNC_VRR = {"off": 0, "always": 1, "fullscreen": 2}


def _one_of(*options):
    def check(v):
        return v in options
    check.options = options               # read by the settings window
    return check


def _bool(v):
    return isinstance(v, bool)


def _text(pattern, empty_ok=False):
    return lambda v: isinstance(v, str) and ((empty_ok and v == "") or bool(pattern.match(v)))


def _shader_name(v):
    # A shader in share/shaders by name. Any safe name is allowed (desk.py falls back to moon-tide if the
    # file is missing); .options only gives the settings window its list.
    return isinstance(v, str) and bool(re.match(r"^[a-z0-9-]{1,32}$", v))


_shader_name.options = SHADERS


def _path(v):
    # A file path the user chose. Only checked for shape here; render.py never runs it, it is only
    # handed to a wallpaper or image reader.
    return isinstance(v, str) and len(v) < 1024 and "\x00" not in v and "\n" not in v


def _modules(v):
    return isinstance(v, list) and len(v) <= 12 and all(m in BAR_MODULES for m in v)


def _widget_list(v):
    return isinstance(v, list) and len(v) <= len(WIDGETS) and all(w in WIDGETS for w in v) \
        and len(set(v)) == len(v)


def _drops(v):
    return isinstance(v, list) and all(d in DROPPABLE for d in v) and len(set(v)) == len(v)


def _note(v):
    return isinstance(v, str) and len(v) <= 280


def _game_classes(v):
    return isinstance(v, list) and len(v) <= 32 and all(
        isinstance(c, str) and 0 < len(c) <= 80 and "\n" not in c for c in v)


# dotted key -> (default, check, short label for the settings window and errors)
SCHEMA = {
    "name": ("Yuehua 月华", _text(NAME_OK), "Look name"),

    # White with a soft light-blue glow is the default (owner, 31 Dec 2026); every other look, the black and
    # red "Chihe" included, stays one click away in Moon Mirror.
    # Colours. background/surface/text are the base; accent 1-3 colour borders, bar items and the dock.
    "colors.background": ("#F3F8FD", _hex, "Background"),
    "colors.surface": ("#DCEBFA", _hex, "Surface"),
    "colors.text": ("#16283C", _hex, "Text"),
    "colors.muted": ("#4C6178", _hex, "Muted text"),
    "colors.accent": ("#3A8AC7", _hex, "Accent"),
    "colors.accent2": ("#2B6FAB", _hex, "Second accent"),
    "colors.accent3": ("#39739F", _hex, "Third accent"),
    "colors.urgent": ("#B23A33", _hex, "Urgent"),

    # Wallpaper. image = hyprpaper (cheapest). video, gif and shader = Moon Mirror's own background layer,
    # capped at wallpaper.fps and paused in game mode or when a window fully covers it.
    "wallpaper.kind": ("image", _one_of("image", "color", "video", "gif", "shader"), "Wallpaper type"),
    "wallpaper.file": ("/usr/local/share/moonmirror/wallpapers/moonglow.png", _path, "Wallpaper file"),
    "wallpaper.fit": ("cover", _one_of("cover", "contain", "tile"), "Fit"),
    "wallpaper.shader": ("moon-tide", _shader_name, "Shader"),
    "wallpaper.shader_file": ("", _path, "Own shader file"),
    # Off by default (owner, 16 Dec 2026: Yutu should run like a practical everyday Linux box). A shader
    # wallpaper then shows one still frame and costs no CPU; turning this on makes it move.
    "wallpaper.animate": (False, _bool, "Moving wallpaper (uses some CPU/GPU)"),
    "wallpaper.fps": (30, _num(1, 144, True), "Animation frame cap"),
    "wallpaper.speed": (1.0, _num(0.05, 5.0), "Animation speed"),
    "wallpaper.pause_when_covered": (True, _bool, "Pause when covered"),
    # Glow field only: what moves when the wallpaper moves (still = nothing, even with motion on).
    "wallpaper.glow_style": ("still", _one_of(*GLOW_STYLES), "Glow field motion"),
    # Costly 3D wallpapers (those with a QUALITY switch, e.g. the dragon) draw their MOVING frames at this
    # fraction of the screen size with the cheaper quality, then one sharp full-size frame once the picture
    # has been still for SETTLE_MS (desk.py). 1.0 = always full size. Cheap shaders are never scaled.
    "wallpaper.live_scale": (0.5, _num(0.25, 1.0), "Size of moving 3D frames (lower = lighter)"),

    # Top bar (Waybar).
    "bar.enabled": (True, _bool, "Show the bar"),
    "bar.position": ("top", _one_of("top", "bottom", "left", "right"), "Bar position"),
    "bar.style": ("floating", _one_of(*BAR_STYLES), "Bar style"),
    "bar.glow": (0.6, _num(0.0, 1.0), "Bar glow (new styles; 0 = none)"),
    "bar.motion": ("hover", _one_of("off", "hover", "flash"), "Bar motion (new styles)"),
    "bar.height": (32, _num(20, 72, True), "Bar height"),
    "bar.opacity": (1.0, _num(0.0, 1.0), "Bar opacity"),
    "bar.font_size": (13, _num(8, 24, True), "Bar text size"),
    "bar.left": (["yutu", "workspaces"], _modules, "Left items"),
    "bar.center": (["clock"], _modules, "Centre items"),
    "bar.right": (["power", "audio", "network", "battery", "tray"], _modules, "Right items"),
    # The clock in the middle of the bar: "Fri 18 Dec  09:27"; off = 12-hour with AM/PM ("Fri 18 Dec  09:27 AM").
    "bar.clock_24h": (True, _bool, "24-hour clock"),
    "bar.workspace_style": ("moons", _one_of("moons", "numbers", "dots", "tea"), "Workspace labels"),

    # Dock: a second Waybar with a task list and pinned apps.
    "dock.enabled": (False, _bool, "Show the dock"),
    "dock.position": ("bottom", _one_of("bottom", "left", "right"), "Dock position"),
    "dock.icon_size": (40, _num(16, 96, True), "Dock icon size"),
    "dock.pinned": (["kitty", "steam", "org.yutu.MoonMirror"],
                    lambda v: isinstance(v, list) and len(v) <= 16 and all(_text(THEME_OK)(a) for a in v),
                    "Pinned apps"),

    # Windows (Hyprland).
    "windows.gaps_in": (6, _num(0, 60, True), "Gap between windows"),
    "windows.gaps_out": (14, _num(0, 120, True), "Gap at screen edge"),
    "windows.border_size": (2, _num(0, 12, True), "Border width"),
    "windows.rounding": (12, _num(0, 40, True), "Corner rounding"),
    "windows.rounding_power": (2.0, _num(1.0, 10.0), "Corner shape (2 = round, higher = squircle)"),
    "windows.border_colors": (["#BFE0FA", "#3A8AC7", "#BFE0FA"], _color_list, "Active border colours"),
    "windows.border_angle": (45, _num(0, 360, True), "Border gradient angle"),
    "windows.border_spin": (False, _bool, "Spinning border"),
    "windows.style": ("tiling", _one_of(*WINDOW_STYLES), "Window style"),
    "windows.inactive_border": ("#4C617833", _hex, "Inactive border"),
    "windows.active_opacity": (1.0, _num(0.3, 1.0), "Active window opacity"),
    # Solid by default (a design rule): even 0.97 let the bright moon show through dark unfocused windows
    # (+6 levels of 255 on a #242424 terminal, plain to see). Only a named, styled look may go below 1.0.
    "windows.inactive_opacity": (1.0, _num(0.3, 1.0), "Inactive window opacity"),
    "windows.dim_inactive": (0.0, _num(0.0, 0.8), "Dim inactive windows"),
    "windows.blur": (False, _bool, "Blur behind see-through windows"),
    "windows.blur_size": (4, _num(1, 20, True), "Blur size"),
    "windows.blur_passes": (2, _num(1, 6, True), "Blur passes"),
    "windows.blur_vibrancy": (0.15, _num(0.0, 1.0), "Blur colour boost"),
    "windows.shadow": (True, _bool, "Shadows"),
    "windows.shadow_range": (28, _num(1, 60, True), "Shadow size"),
    "windows.shadow_color": ("#5FAEE866", _hex, "Shadow colour"),

    "animations.style": ("calm", _one_of(*ANIMATION_STYLES), "Animation style"),
    "animations.speed": (1.0, _num(0.25, 4.0), "Animation speed"),
    "animations.open_style": ("auto", _one_of(*OPEN_STYLES), "How windows open and close"),

    # Defaults from the app-theming work (desktop/full-moon: yutu-theming.lua, yutu-theme-sync and the
    # GSettings override use the same names): breeze-cursors and papirus-icon-theme are in packages.txt.
    # A Papirus icon theme follows the look's light/dark side (icon_theme_for() below).
    "cursor.theme": ("Breeze_Light", _text(THEME_OK), "Cursor theme"),
    "cursor.size": (24, _num(12, 96, True), "Cursor size"),
    "icons.theme": ("Papirus-Dark", _text(THEME_OK), "Icon theme"),

    "fonts.ui": ("Inter", _text(FONT_OK), "Interface font"),   # DESIGN 2.1; CJK falls back to Noto Sans CJK SC
    "fonts.mono": ("Sarasa Mono SC", _text(FONT_OK), "Terminal font"),
    "fonts.title": ("Ma Shan Zheng", _text(FONT_OK), "Title font (bar label and clock)"),
    "fonts.size": (11, _num(6, 24, True), "Text size"),

    "sounds.enabled": (True, _bool, "Event sounds"),
    "sounds.theme": ("freedesktop", _text(THEME_OK), "Sound theme"),
    "sounds.notify_file": ("", _path, "Notification sound file"),

    "widgets.show": ([], _widget_list, "Desktop widgets"),
    "widgets.corner": ("top-right", _one_of(*CORNERS), "Widget corner"),
    "widgets.note": ("", _note, "Note widget text"),
    "widgets.scale": (1.0, _num(0.5, 3.0), "Widget size"),

    "askaroo.enabled": (True, _bool, "Show Askaroo"),
    "askaroo.size": ("auto", _one_of("auto", "small", "medium", "large", "huge"), "Askaroo size"),
    "askaroo.opacity": (1.0, _num(0.2, 1.0), "Askaroo see-through"),
    "askaroo.corner": ("bottom-right", _one_of(*CORNERS), "Askaroo corner"),
    "askaroo.frame_rate": ("fps60", _one_of("fps30", "fps60", "fps120"), "Askaroo frame rate"),

    # The game menu and the switch between it and the desktop (docs/HOME-AND-DESKTOP-DESIGN.md 8.4). The names
    # and values are the menu's own (model.HOME_KEYS in desktop/moon-terrace; tests/test_home_settings.py
    # compares the two). "Start in" stays "desktop" until the owner picks something else.
    "home.start_in": ("desktop", _one_of("menu", "desktop", "last"), "Start in"),
    "home.menu_hides_bar": (True, _bool, "The game menu hides the bar"),
    "home.menu_hides_dock": (True, _bool, "The game menu hides the dock"),
    "home.auto_add_games": (True, _bool, "Add new games automatically"),
    "home.pad_home": ("hold", _one_of("hold", "game"), "Home button in games"),
    "home.backdrop": ("wallpaper", _one_of("wallpaper", "plain"), "Backdrop"),
    "home.material": ("auto", _one_of("auto", "porcelain", "lacquer", "paper", "neon"), "Tile material"),
    "home.depth": ("deep", _one_of("flat", "gentle", "deep"), "Depth"),
    "home.tilt": (True, _bool, "Tilt follows the pointer"),
    "home.drift": (False, _bool, "Slow drift behind the tiles"),   # stage 2: checked and saved, shown nowhere yet

    # Performance / game mode.
    "performance.auto_game_mode": (True, _bool, "Game mode when a game opens"),
    "performance.drop": (["blur", "shadow", "animations", "animated_wallpaper", "widgets", "border_spin",
                          "dim", "transparency", "askaroo"] + list(NEW_IN_V2_DROPS), _drops,
                         "Turned off in game mode"),
    "performance.game_phase": ("gibbous", _one_of("gibbous", "half-moon", "off"), "Power phase in games"),
    "performance.allow_tearing": (False, _bool, "Lowest latency (allow tearing in games)"),
    # Variable refresh: the screen waits for each frame instead of the other way round (no stutter when a
    # game runs below the screen's rate). "fullscreen" is the compositor's own advice for games.
    "performance.adaptive_sync": ("fullscreen", _one_of(*ADAPTIVE_SYNC), "Smooth motion (variable refresh)"),
    "performance.game_gpu": ("auto", _one_of("auto", "integrated", "dedicated"), "Graphics card for games"),
    "performance.use_gamemode": (True, _bool, "Use the gamemode daemon too"),
    # Speed tests (docs/VRAM-AND-PERFORMANCE.md part E). All off or upstream behaviour by default; each is an
    # A/B switch to measure with yutu-bench before anyone changes a default.
    "performance.game_scheduler": ("off", _one_of("off", "lavd", "bpfland"), "Processor scheduler in games"),
    "performance.gamescope": (False, _bool, "Run games in the full-screen game wrapper"),
    "performance.audio_latency_ms": (0, _num(0, 200, True), "Sound delay in games (ms, 0 = system)"),
    "performance.ntsync": (True, _bool, "Fast game sync (ntsync)"),
    "performance.game_classes": ([r"^steam_app_\d+$", r"^gamescope$", r"^.*\.exe$"], _game_classes,
                                 "Window classes that count as games"),
    "performance.lite_desktop": (False, _bool, "Always light (no effects at all)"),
    # One-click quality (docs/CUSTOMIZATION-PARITY.md 2.4). "balanced" = the look exactly as set; "light" and
    # "rich" are read by render.py as a bundle over existing keys (no new effects of their own).
    "performance.quality": ("balanced", _one_of(*QUALITY_LEVELS), "Quality (light, balanced or rich)"),
    # Panic key (CUSTOMIZATION-PARITY.md 2.4): one key that runs `moonmirror panic` (every effect off, press
    # again to bring them back). render.py writes the bind into yutu-look.lua. "" = no key.
    "performance.panic_key": ("SUPER + CTRL + 0", _text(KEY_OK, empty_ok=True), "Panic key (all effects off)"),

    # Light or dark: "auto" goes by the look's own background colour (as before this key existed).
    "appearance.mode": ("auto", _one_of(*APPEARANCE_MODES), "Light or dark"),
}


def _add_effect_settings():
    """Screen effects (screenfx.SCHEMA, plain data) and pointer effects (pointerfx.SCHEMA_ADDITIONS, already
    in this file's (default, check, label) shape). Every one is off by default."""
    for key, (default, kind, allowed, label) in _screenfx.SCHEMA.items():
        if kind == "bool":
            check = _bool
        elif kind == "one_of":
            check = _one_of(*allowed)
        else:
            check = _num(*allowed)
        SCHEMA[key] = (default, check, label)
    SCHEMA.update(_pointerfx.SCHEMA_ADDITIONS)
    # Viewer tracking (gaze.py): off by default; the camera only runs while it is on, a tracking wallpaper
    # shows and the desktop is visible.
    SCHEMA.update(_gaze.SCHEMA_ADDITIONS)
    default, check, _label = SCHEMA["gaze.enabled"]
    SCHEMA["gaze.enabled"] = (default, check, "Track where I sit (uses the camera)")
    # Privacy screen (privacy.py): off by default; uses the same tracker, so it also needs the camera.
    SCHEMA.update(_privacy.SCHEMA_ADDITIONS)


_add_effect_settings()

GROUPS = ("colors", "wallpaper", "bar", "dock", "windows", "animations", "cursor", "icons", "fonts",
          "sounds", "widgets", "askaroo", "home", "screen_fx", "pointer", "gaze", "privacy", "performance", "appearance")


def defaults():
    """The look of a computer that has no look file yet. It carries the version, so a list the person shortens before
    the first save is not taken for an old look's (see clean())."""
    out = {}
    for key, (default, _, _) in SCHEMA.items():
        set_key(out, key, copy.deepcopy(default))
    out["version"] = LOOK_VERSION
    return out


def get_key(look, key, fallback=None):
    node = look
    for part in key.split("."):
        if not isinstance(node, dict) or part not in node:
            return fallback
        node = node[part]
    return node


def set_key(look, key, value):
    parts = key.split(".")
    node = look
    for part in parts[:-1]:
        node = node.setdefault(part, {})
    node[parts[-1]] = value


def flat(look):
    return {key: get_key(look, key) for key in SCHEMA}


def check_value(key, value):
    if key not in SCHEMA:
        raise KeyError("no such setting: %s" % key)
    return bool(SCHEMA[key][1](value))


def clean(look, notes=None):
    """A full, valid look built from `look`: known keys only, bad values replaced by defaults."""
    notes = notes if notes is not None else []
    out = defaults()
    if not isinstance(look, dict):
        notes.append("not a look; using defaults")
        return out
    for key, (default, check, _) in SCHEMA.items():
        value = get_key(look, key, _MISSING)
        if value is _MISSING:
            continue
        # JSON has one number type; accept 2 where 2.0 is expected.
        if isinstance(default, float) and isinstance(value, int) and not isinstance(value, bool):
            value = float(value)
        if check(value):
            set_key(out, key, copy.deepcopy(value))
        else:
            notes.append("%s: %r is not allowed; kept %r" % (key, value, default))
    known_top = set(GROUPS) | {"name", "version"}
    for top in look:
        if top not in known_top:
            notes.append("unknown section %r dropped" % top)
    # Looks saved before version 2 did not know the new effects: game mode drops them too.
    version = look.get("version")
    if not (isinstance(version, int) and not isinstance(version, bool) and version >= LOOK_VERSION):
        drops = out["performance"]["drop"]
        for d in NEW_IN_V2_DROPS:
            if d not in drops:
                drops.append(d)
    out["version"] = LOOK_VERSION
    return out


class _Missing:
    pass


_MISSING = _Missing()


def tidy_shortcut(text):
    """A shortcut as a person types it ("super+ctrl+0", "Ctrl-Alt-P") in the one form KEY_OK takes ("SUPER + CTRL + 0").
    "" stays "". ValueError, with a sentence, for modifiers without a key and for a letter or digit without a modifier
    (that would take the letter away from typing)."""
    words = [w for w in re.split(r"[\s+-]+", text) if w]
    if not words:
        return ""
    if words[-1].lower() in _MODIFIERS:
        raise ValueError("add a key after %s, for example Super+Ctrl+0" % "+".join(words))
    front = []
    for w in words[:-1]:
        w = _MODIFIERS.get(w.lower(), w)
        if w not in front:
            front.append(w)
    last = words[-1]
    if re.match(r"^([a-z]|f[0-9]{1,2})$", last):
        last = last.upper()
    if not front and len(last) == 1:
        raise ValueError("add Super, Ctrl or Alt before %s, for example Super+Ctrl+%s" % (last, last))
    return " + ".join(front + [last])


def parse_value(key, text):
    """A value typed by a person, as the right type for `key`."""
    default = SCHEMA[key][0]
    if key == "performance.panic_key":
        return tidy_shortcut(text)
    if isinstance(default, bool):
        low = text.strip().lower()
        if low in ("on", "true", "yes", "1"):
            return True
        if low in ("off", "false", "no", "0"):
            return False
        raise ValueError("%s needs on or off" % key)
    if isinstance(default, int):
        return int(text)
    if isinstance(default, float):
        return float(text)
    if isinstance(default, list):
        text = text.strip()
        if text.startswith("["):
            return json.loads(text)
        return [p.strip() for p in text.split(",") if p.strip()]
    return text


# ---------------------------------------------------------------- files

def config_home(environ=None):
    env = os.environ if environ is None else environ
    return env.get("XDG_CONFIG_HOME") or os.path.join(env.get("HOME", "/"), ".config")


def data_home(environ=None):
    env = os.environ if environ is None else environ
    return env.get("XDG_DATA_HOME") or os.path.join(env.get("HOME", "/"), ".local", "share")


def look_path(environ=None):
    return os.path.join(config_home(environ), "yutu", "look.json")


def load(path=None, notes=None, environ=None):
    """The look in `path`, or the person's own look.json. The own file never brings back the second dock that an
    earlier look could switch on: the dock on the screen has its own file (apply.dock_settings)."""
    own = look_path(environ)
    path = path or own
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return defaults()
    except (OSError, ValueError) as e:
        if notes is not None:
            notes.append("could not read %s (%s); using defaults" % (path, e))
        return defaults()
    look = clean(data, notes)
    if path == own:
        set_key(look, "dock.enabled", False)
    return look


def save(look, path=None, environ=None):
    path = path or look_path(environ)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(clean(look), f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)
    return path


def update(changes, environ=None):
    """Set only `changes` ({key: value}) in the person's look as it is on the disk now, so nothing another program
    wrote meanwhile is undone. Returns the saved look. KeyError for a key that does not exist, ValueError for a
    value that is not allowed; then nothing is written."""
    for key, value in changes.items():
        if not check_value(key, value):
            raise ValueError("%s: %r is not allowed" % (key, value))
    look = load(environ=environ)
    for key, value in changes.items():
        set_key(look, key, copy.deepcopy(value))
    look = clean(look)
    save(look, environ=environ)
    return look


# ---------------------------------------------------------------- presets

def preset_dirs(environ=None):
    env = os.environ if environ is None else environ
    dirs = [os.path.join(data_home(env), "yutu", "looks")]
    share = env.get("MOONMIRROR_SHARE") or "/usr/local/share/moonmirror"
    dirs.append(os.path.join(share, "presets"))
    return dirs


def list_presets(environ=None):
    """{name: path}; the user's own looks win over shipped ones with the same name."""
    found = {}
    for d in reversed(preset_dirs(environ)):
        found.update(_looks_in(d))
    return found


def own_looks(environ=None):
    """{name: path} of the looks the person saved or imported."""
    return _looks_in(preset_dirs(environ)[0])


def _looks_in(d):
    found = {}
    if not os.path.isdir(d):
        return found
    for entry in sorted(os.listdir(d)):
        if entry.startswith("."):
            continue          # hidden files (and macOS "._" copies) are never looks
        p = os.path.join(d, entry)
        if entry.endswith(".json") and os.path.isfile(p):
            found[_preset_name(p, entry[:-5])] = p
        elif os.path.isfile(os.path.join(p, "look.json")):
            found[_preset_name(os.path.join(p, "look.json"), entry)] = os.path.join(p, "look.json")
    return found


def _preset_name(path, fallback):
    try:
        with open(path, encoding="utf-8") as f:
            name = json.load(f).get("name")
        if isinstance(name, str) and NAME_OK.match(name):
            return name
    except (OSError, ValueError, AttributeError):
        pass
    return fallback


def _name_id(name):
    """Two names a person would call the same (capitals, spaces around) have the same id."""
    return unicodedata.normalize("NFC", name).strip().casefold()


def _find(looks, name):
    """The path of `name` in a {name: path} dict, capitals ignored when there is no exact match; or None."""
    if name in looks:
        return looks[name]
    return {_name_id(k): v for k, v in looks.items()}.get(_name_id(name))


def load_preset(name, environ=None, notes=None):
    presets = list_presets(environ)
    match = _find(presets, name)
    if match is None:
        raise KeyError("no look called %r (have: %s)" % (name, ", ".join(sorted(presets)) or "none"))
    return load(match, notes)


# Settings that switch the camera on. They belong to the owner, not to a look.
CAMERA_SWITCHES = ("gaze.enabled", "privacy.enabled")
# Not a switch of its own, but it widens when the camera runs (also during games), so a look never sets it.
CAMERA_SCOPE = ("privacy.in_games",)


def keep_camera_switch(new, current):
    """The camera switches (gaze.enabled, privacy.enabled) belong to the owner, not to a look: applying a
    preset, an imported look or a stale copy never turns the camera on (or the privacy screen off). `new`
    takes the values `current` has. Returns `new`."""
    for key in CAMERA_SWITCHES + CAMERA_SCOPE:
        set_key(new, key, get_key(current, key) is True)
    return new


# The settings that belong to the owner, not to a look (docs/HOME-AND-DESKTOP-DESIGN.md 8.2): putting on a look
# never moves the dock, never resizes the text, never switches a sound or the camera, never undoes a privacy or camera
# setting (such as locking the screen when away), never changes the game menu or where the session starts. Everything
# else is the look's; what the person changed there themselves is own_changes().
_OWNER_FAMILIES = ("dock.", "sounds.", "askaroo.", "performance.", "privacy.", "gaze.", "home.")
_LOOK_OWNS = ("performance.quality", "performance.lite_desktop")      # the look's, although their family is not
OWNER_KEYS = tuple(k for k in SCHEMA if k.startswith(_OWNER_FAMILIES) and k not in _LOOK_OWNS) + (
    "fonts.size", "cursor.size", "bar.clock_24h", "widgets.note")
# Which picture is the wallpaper: one choice in several keys, so merge_preset keeps all of them or none.
_WALLPAPER_CHOICE = ("wallpaper.kind", "wallpaper.file", "wallpaper.fit", "wallpaper.shader", "wallpaper.shader_file")


def merge_preset(preset, current, keep=()):
    """The look to save when `preset` (a shipped, own or imported look) is put on over `current`: the preset's,
    with every one of OWNER_KEYS as `current` has it, and the keys in `keep` too (own_changes(current), when the
    person wants to keep what they changed). A new look; neither argument is changed."""
    new, now = clean(preset), clean(current)
    keep = {k for k in keep if k in SCHEMA}
    if keep.intersection(_WALLPAPER_CHOICE):
        keep.update(_WALLPAPER_CHOICE)
    for key in OWNER_KEYS + tuple(sorted(keep.difference(OWNER_KEYS))):
        set_key(new, key, copy.deepcopy(get_key(now, key)))
    return new


def own_changes(look, environ=None):
    """{key: value in `look`}: what the person changed since they put the look on, which another look would replace.
    That is every setting but the name and OWNER_KEYS that differs from the ready-made or own look `look` is named
    after. {} when there is no look of that name any more."""
    look = clean(look)
    path = _find(list_presets(environ), look["name"])
    if path is None:
        return {}
    notes = []
    base = load(path, notes, environ)
    if any(n.startswith("could not read") for n in notes):
        return {}
    return {key: get_key(look, key) for key in SCHEMA
            if key != "name" and key not in OWNER_KEYS and get_key(look, key) != get_key(base, key)}


# ---------------------------------------------------------------- light / dark

def _luma(hex_color):
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def is_dark(look):
    """True if the look should present as dark. appearance.mode "dark"/"light" decide; "auto" (default) goes
    by the background colour, the same test render.py has always used (luma under 128)."""
    mode = get_key(look, "appearance.mode", "auto")
    if mode in ("dark", "light"):
        return mode == "dark"
    bg = get_key(look, "colors.background", SCHEMA["colors.background"][0])
    return _luma(bg if _hex(bg) else SCHEMA["colors.background"][0]) < 128


PAPIRUS = ("Papirus", "Papirus-Dark", "Papirus-Light")


def icon_theme_for(look):
    """The icon theme to hand to GTK/Qt: a Papirus theme turns into the variant for the look's light/dark side
    (dark icons on a light look otherwise vanish); any other theme is used as named."""
    name = get_key(look, "icons.theme", SCHEMA["icons.theme"][0])
    if name in PAPIRUS:
        return "Papirus-Dark" if is_dark(look) else "Papirus-Light"
    return name


# ---------------------------------------------------------------- import / export (.yutulook)

MAX_MEMBER = 64 * 1024 * 1024        # one wallpaper video
MAX_TOTAL = 160 * 1024 * 1024
MAX_MEMBERS = 8
ASSET_KEYS = ("wallpaper.file", "wallpaper.shader_file", "sounds.notify_file")
ASSET_EXT = {
    "wallpaper.file": (".png", ".jpg", ".jpeg", ".webp", ".gif", ".mp4", ".webm", ".mkv", ".mov"),
    "wallpaper.shader_file": (".frag", ".glsl"),
    "sounds.notify_file": (".oga", ".ogg", ".wav", ".flac", ".opus"),
}


def slug(name):
    """A folder or file name for a look. When letters or signs had to go (Chinese signs, "!", a long name), a short mark
    made from the whole name is added, so two names never share one."""
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    if re.match(r"^[a-z0-9]+( [a-z0-9]+)*$", name.lower()) and len(s) <= 40:
        return s
    mark = hashlib.sha256(_name_id(name).encode("utf-8")).hexdigest()[:8]
    return "%s-%s" % (s[:40].strip("-") or "look", mark)


# ---------------------------------------------------------------- the person's own looks

NAME_RULE = "A name can have up to 48 letters, digits, spaces and these signs: . ' ( ) + - _"


def free_look_name(name, environ=None):
    """`name`, or "name 2", "name 3" and so on when a ready-made or own look already has it."""
    taken = {_name_id(n) for n in list_presets(environ)}
    name = name.strip()
    if _name_id(name) not in taken:
        return name
    m = re.match(r"^(.*\S) ([1-9][0-9]?)$", name)          # "Name 2" is followed by "Name 3", not "Name 2 2"
    stem, n = (m.group(1), int(m.group(2)) + 1) if m else (name, 2)
    while True:
        tail = " %d" % n
        out = stem[:48 - len(tail)].rstrip() + tail
        if _name_id(out) not in taken:
            return out
        n += 1


def _own_folder(name, environ=None):
    """A folder for a new own look that no other look uses."""
    base = os.path.join(preset_dirs(environ)[0], slug(name))
    path, n = base, 2
    while os.path.lexists(path):
        path, n = "%s-%d" % (base, n), n + 1
    return path


def ready_made(name, environ=None):
    """Is `name` the name of a look that came with the system?"""
    return _find(_looks_in(preset_dirs(environ)[1]), name) is not None


def save_own(look, name, environ=None, replace=False):
    """Save `look` as the person's own look `name`; returns the path. ValueError for a name that cannot be used,
    FileExistsError when it is taken (its text is a sentence for the person). replace=True writes over an own look of
    that name, never over a ready-made one."""
    name = name.strip()
    if not NAME_OK.match(name):
        raise ValueError(NAME_RULE)
    if ready_made(name, environ):
        raise FileExistsError("%s is a ready-made look. Choose another name for yours." % name)
    path = _find(own_looks(environ), name)
    if path is not None and not replace:
        raise FileExistsError("You already have a look named %s. Choose another name." % name)
    out = clean(look)
    out["name"] = name
    return save(out, path or os.path.join(_own_folder(name, environ), "look.json"))


def _files_in_use(folder, environ=None):
    """Does the look in use, or another own look, show or play a file from this own look's folder?"""
    here = os.path.join(folder, "")
    others = [p for p in own_looks(environ).values() if not p.startswith(here)]
    for path in [look_path(environ)] + others:
        look = load(path, environ=environ)
        if any(str(get_key(look, key)).startswith(here) for key in ASSET_KEYS):
            return True
    return False


def delete_own(name, environ=None):
    """Delete the person's own look `name`; True when it is gone. Only a look right inside the person's looks folder is
    touched, and there only the files this module put there. A picture that the look in use (or another own look) still
    shows stays on the disk."""
    root = preset_dirs(environ)[0]
    path = _find(own_looks(environ), name)
    if path is None:
        return False
    folder = os.path.dirname(path)
    try:
        if folder == root:                    # a single .json file, put there by hand
            os.remove(path)
            return True
        if os.path.dirname(folder) != root or os.path.islink(folder):
            return False
        keep_files = _files_in_use(folder, environ)
        os.remove(path)
    except OSError:
        return False
    if not keep_files:
        _clear_folder(folder)
    return True


def _clear_folder(folder):
    """Remove an own look's files, then its folder. A file of another kind stays, and the folder with it."""
    for key in ASSET_KEYS:
        for ext in ASSET_EXT[key]:
            _quietly(os.remove, os.path.join(folder, key.replace(".", "-") + ext))
    _quietly(os.remove, os.path.join(folder, "look.json"))
    _quietly(os.rmdir, folder)


def _quietly(what, path):
    try:
        what(path)
    except OSError:
        pass


def export_look(look, dest_path):
    """Write a .yutulook zip: look.json plus the wallpaper, shader and sound files it uses."""
    look = clean(look)
    out = copy.deepcopy(look)
    with zipfile.ZipFile(dest_path, "w", zipfile.ZIP_DEFLATED) as z:
        for key in ASSET_KEYS:
            src = get_key(look, key)
            if not src or not os.path.isfile(src):
                continue
            ext = os.path.splitext(src)[1].lower()
            if ext not in ASSET_EXT[key]:
                continue
            if os.path.getsize(src) > MAX_MEMBER:
                raise ValueError("%s is larger than %d MB; pick a smaller file" % (src, MAX_MEMBER >> 20))
            member = "assets/%s%s" % (key.replace(".", "-"), ext)
            z.write(src, member)
            set_key(out, key, member)
        z.writestr("look.json", json.dumps(out, indent=2, ensure_ascii=False) + "\n")
    return dest_path


def import_look(src_path, environ=None, notes=None):
    """Unpack a .yutulook (or a plain look .json) into the user's looks folder, under a name and in a folder no other
    look has. Returns (name, look). ValueError when the file is not a look."""
    notes = notes if notes is not None else []
    if src_path.lower().endswith(".json"):
        with open(src_path, "rb") as f:
            look = _imported(f.read(), environ, notes)[1]
        save_own(look, look["name"], environ)
        return look["name"], look
    try:
        with zipfile.ZipFile(src_path) as z:
            return _import_zip(z, environ, notes)
    except zipfile.BadZipFile:
        raise ValueError("this file is not a look")


def _imported(data, environ, notes):
    """(the file's own dict, the checked look under a free name)."""
    try:
        raw = json.loads(data.decode("utf-8"))
    except ValueError:
        raw = None
    if not isinstance(raw, dict):
        raise ValueError("this file is not a look")
    look = clean(raw, notes)
    name = free_look_name(look["name"], environ)
    if name != look["name"]:
        notes.append("you already have a look named %s, so this one is named %s" % (look["name"], name))
        look["name"] = name
    return raw, look


def _import_zip(z, environ, notes):
    infos = z.infolist()
    if len(infos) > MAX_MEMBERS:
        raise ValueError("too many files in this look (%d)" % len(infos))
    if sum(i.file_size for i in infos) > MAX_TOTAL:
        raise ValueError("this look is too large")
    names = {i.filename: i for i in infos}
    if "look.json" not in names or names["look.json"].file_size > 256 * 1024:
        raise ValueError("no look.json in this file")
    raw, look = _imported(z.read("look.json"), environ, notes)
    dest = _own_folder(look["name"], environ)
    os.makedirs(dest)
    try:
        for key in ASSET_KEYS:
            member = get_key(raw, key)
            if not isinstance(member, str) or not member.startswith("assets/"):
                # A path outside the zip: keep it only if it exists on this machine.
                current = get_key(look, key)
                if current and current != SCHEMA[key][0] and not os.path.isfile(current):
                    notes.append("%s: %s is not on this computer; reset" % (key, current))
                    set_key(look, key, SCHEMA[key][0])
                continue
            info = names.get(member)
            ext = os.path.splitext(member)[1].lower()
            expected = "assets/%s%s" % (key.replace(".", "-"), ext)
            if info is None or member != expected or ext not in ASSET_EXT[key] or info.file_size > MAX_MEMBER:
                notes.append("%s: %s was skipped" % (key, member))
                set_key(look, key, SCHEMA[key][0])
                continue
            target = os.path.join(dest, os.path.basename(member))
            with z.open(info) as src, open(target, "wb") as out:
                copied = 0
                while True:
                    chunk = src.read(1 << 20)
                    if not chunk:
                        break
                    copied += len(chunk)
                    if copied > MAX_MEMBER:
                        raise ValueError("%s is larger than it claims" % member)
                    out.write(chunk)
            set_key(look, key, target)
        save(look, os.path.join(dest, "look.json"))
    except Exception:
        _clear_folder(dest)                   # half an import leaves nothing behind
        raise
    return look["name"], look


def dumps(look):
    buf = io.StringIO()
    json.dump(look, buf, indent=2, ensure_ascii=False)
    return buf.getvalue()


_path.kind = "file"
_color_list.kind = "colors"
_modules.kind = "modules"
_widget_list.kind = "widgets"
_drops.kind = "drops"


def kind_of(key):
    """What sort of control the settings window shows for `key`."""
    default, check, _ = SCHEMA[key]
    if getattr(check, "options", None):
        return "choice"
    if getattr(check, "range", None):
        return "number"
    if getattr(check, "kind", None):
        return check.kind
    if isinstance(default, bool):
        return "switch"
    if isinstance(default, list):
        return "list"
    return "text"
