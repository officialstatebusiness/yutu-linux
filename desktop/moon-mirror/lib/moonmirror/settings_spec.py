"""What the settings window shows, as plain data (no GTK here, so all of it is tested).

Three layers (docs/DESIGN.md section 4):
  1. OVERVIEW: five calm cards (Look, Wallpaper, Desktop, Effects, Privacy), each a few big choices.
  2. PAGES: one page per area with every setting, grouped, in plain words; rarely needed rows of a group
     sit in a closed "More options" expander.
  3. The "Advanced" page: whole groups closed by default (own shader file, game detection).
Every key in look.SCHEMA has exactly one row on one page (tests walk SCHEMA), or sits in HIDDEN with a reason. A row
with echo=True is a second door to a key that has its own row elsewhere (the plain wallpaper's colour).
A key added to look.SCHEMA later without a row here still shows, under Advanced > "Other settings", so
nothing is ever unreachable; the test then asks for a proper place.

UI words follow DESIGN.md 2.8: plain, short, sentence case, no jokes, no product names, units after
numbers instead of explanations in brackets. look.SCHEMA keeps its own short labels for the command line.
"""

import os
import re
from collections import namedtuple

from . import look as L
from . import render
from . import screenfx
from . import tokens as T

APP_TITLE = "Appearance"

# ---------------------------------------------------------------- rows

# control: switch, segmented (2-4 big choices), dropdown, slider, spin, color, colors, file, modules (an
# ordered list of bar items), multi (a set of switches), text, list, font, theme, key, camera (a list of the cameras
# found, "auto" first). options: the values a dropdown offers when look.SCHEMA only gives a range (see options_for).
Row = namedtuple("Row", "key label hint control unit scale digits marks options requires preview echo")


def row(key, label, hint="", control=None, unit="", scale=1, digits=None, marks=(), options=None,
        requires=None, preview=None, echo=False):
    """requires = (other key, allowed values): the row is greyed out unless that key has one of them."""
    return Row(key, label, hint, control, unit, scale, digits, tuple(marks), options, requires, preview, echo)


Group = namedtuple("Group", "id title description rows more collapsed actions")


def group(gid, title, rows, description="", more=(), collapsed=False, actions=()):
    return Group(gid, title, description, tuple(rows), tuple(more), collapsed, tuple(actions))


Page = namedtuple("Page", "id title subtitle icon groups")

CORE_BAR_STYLES = ("floating", "attached", "islands", "pill")
NEW_BAR_STYLES = tuple(s for s in L.BAR_STYLES if s not in CORE_BAR_STYLES)
PCT = dict(unit="%", scale=100, digits=0)

OPTION_LABELS = {
    "appearance.mode": {"auto": "Automatic", "light": "Light", "dark": "Dark"},
    "wallpaper.kind": {"image": "Picture", "color": "Plain colour", "video": "Video", "gif": "Moving picture",
                       "shader": "Living art"},
    "wallpaper.fit": {"cover": "Fill", "contain": "Fit", "tile": "Tile"},
    "wallpaper.shader": {"moon-tide": "Moon tide", "karst-aurora": "Karst aurora", "ink-stars": "Ink stars",
                         "jade-rain": "Jade rain", "neon-grid": "Neon grid", "shanshui-mist": "Mountain mist",
                         "plum-fall": "Falling plum blossom", "koi-pond": "Koi pond", "neon-rain": "Neon rain", "red-core": "Red core",
                         "gaze-dragon": "Gaze dragon", "gaze-lion": "Gaze lion", "glow-field": "Glow field"},
    "wallpaper.glow_style": {"still": "Still", "spin": "Turning", "breathe": "Breathing", "chase": "Chasing"},
    "bar.position": {"top": "Top", "bottom": "Bottom", "left": "Left", "right": "Right"},
    "windows.style": {"tiling": "Side by side", "floating": "All floating"},
    "bar.style": {"floating": "Floating", "attached": "Attached", "islands": "Islands", "pill": "Pill",
                  "neon": "Neon", "terminal": "Terminal", "glass": "Glass", "lattice": "Lattice",
                  "scroll": "Scroll", "pagoda": "Pagoda", "tactical": "Tactical"},
    "bar.motion": {"off": "Off", "hover": "On hover", "flash": "Short flash"},
    "bar.workspace_style": {"dots": "Dots", "numbers": "Numbers", "moons": "Moon phases", "tea": "Tea characters"},
    "dock.position": {"bottom": "Bottom", "left": "Left", "right": "Right"},      # no row (HIDDEN); for the messages
    "animations.style": {"calm": "Calm", "snappy": "Snappy", "bouncy": "Bouncy", "dramatic": "Slow and grand",
                         "drift": "Drifting", "off": "Off"},
    "animations.open_style": {"auto": "Match the motion feel", "pop": "Pop", "zoom": "Zoom", "slide": "Slide",
                              "rise": "Rise", "fold": "Fold"},
    "widgets.corner": {"top-left": "Top left", "top-right": "Top right", "bottom-left": "Bottom left",
                       "bottom-right": "Bottom right"},
    # Askaroo's own menu has these settings too: the same words as there.
    "askaroo.size": {"auto": "Auto", "small": "Small", "medium": "Medium", "large": "Large", "huge": "Huge"},
    "askaroo.corner": {"top-left": "Top left", "top-right": "Top right", "bottom-left": "Bottom left",
                       "bottom-right": "Bottom right"},
    "askaroo.frame_rate": {"fps30": "30 fps", "fps60": "60 fps", "fps120": "120 fps"},
    "home.start_in": {"menu": "Game menu", "desktop": "Desktop", "last": "Where I left off"},
    "home.pad_home": {"hold": "Hold to show the game menu", "game": "Leave it to the game"},
    "home.backdrop": {"wallpaper": "Wallpaper", "plain": "Plain"},
    "home.material": {"auto": "Automatic", "porcelain": "Porcelain", "lacquer": "Lacquer", "paper": "Paper",
                      "neon": "Neon"},
    "home.depth": {"flat": "Flat", "gentle": "Gentle", "deep": "Deep"},
    "performance.game_phase": {"gibbous": "Full speed", "half-moon": "Balanced", "off": "Leave as it is"},
    "performance.adaptive_sync": {"fullscreen": "Full screen only", "off": "Off",
                                  "always": "Always"},
    "performance.game_gpu": {"auto": "Automatic", "integrated": "Built-in", "dedicated": "Dedicated"},
    "performance.game_scheduler": {"off": "System default", "lavd": "Made for games", "bpfland": "Made for everyday use"},
    "performance.quality": {"light": "Light", "balanced": "Balanced", "rich": "Rich"},
    "screen_fx.edge_glow_style": {"still": "Still", "spin": "Turning", "breathe": "Breathing", "chase": "Chasing"},
    "pointer.trail": {"off": "Off", "comet": "Comet", "sparkle": "Sparkle", "neon": "Neon", "ember": "Ember",
                      "ink": "Ink"},
    "pointer.click": {"off": "Off", "ripple": "Ripple", "shockwave": "Shockwave", "burst": "Burst",
                      "ink-drop": "Ink drop"},
    "pointer.color": {"accent": "Accent", "accent2": "Second accent", "accent3": "Highlight", "text": "Text colour",
                      "cinnabar": "Cinnabar red", "ink": "Ink black"},
}
# Words for the items of lists (bar items, widgets, the game-mode list).
ITEM_LABELS = {
    "yutu": "Seal", "workspaces": "Workspaces", "window": "Window title", "clock": "Clock",
    "moonphase": "Moon phase", "power": "Power mode", "audio": "Sound", "network": "Network",
    "battery": "Battery", "tray": "Background apps", "cpu": "Processor", "memory": "Memory",
    "temperature": "Temperature", "gpu": "Graphics", "media": "Now playing", "gamemode": "Game mode",
    "askaroo": "Askaroo", "spacer": "Space", "gaze": "Camera eye", "windows": "Open windows", "quick": "Quick settings",
    "bluetooth": "Bluetooth", "notify": "Notifications", "session": "Power menu", "backlight": "Brightness",
    "moon": "Moon", "system": "System", "note": "Note",
    "blur": "Blur", "shadow": "Shadows", "animations": "Animations", "animated_wallpaper": "Moving wallpaper",
    "widgets": "Desktop widgets", "border_spin": "Spinning border", "dim": "Dimming",
    "transparency": "See-through windows", "screen_fx": "Screen effects",
    "screen_fx_motion": "Moving screen effects", "pointer_fx": "Pointer effects", "bar_motion": "Bar motion",
}


# How long you are away before the screen hides. look.SCHEMA allows 0 (never) and 5 to 600.
AWAY_SECONDS = (0, 10, 20, 30, 60, 300)


def seconds_label(seconds):
    """0 -> "Never", 20 -> "20 seconds", 60 -> "1 minute", 300 -> "5 minutes", 90 -> "90 seconds"."""
    if not seconds:
        return "Never"
    n, word = (seconds // 60, "minute") if seconds % 60 == 0 else (seconds, "second")
    return "%d %s%s" % (n, word, "" if n == 1 else "s")


def option_label(key, value):
    if key == "privacy.away_seconds":
        return seconds_label(value)
    return OPTION_LABELS.get(key, {}).get(value) or str(value).replace("-", " ").replace("_", " ").capitalize()


def item_label(name):
    return ITEM_LABELS.get(name) or name.replace("_", " ").capitalize()


# ---------------------------------------------------------------- notes (one or two short lines each)

GAZE_NOTE = ("Gaze dragon, Gaze lion and Glow field can turn to look at you and show depth as you move. "
             "For the wallpaper the camera runs only while the desktop shows; an eye on the bar shows when it "
             "is on, and one click on it turns the camera off.")
GAZE_PRIVACY = "Camera pictures stay in memory and are never saved or sent; only where you sit is used."
PRIVACY_NOTE = ("Hides the screen when someone else looks at it or when you step away. If the camera stops, "
                "the screen shows again; a lock stays locked. Click or press Super+Esc to show it for a minute.")
PRIVACY_SUBTITLE = "Uses the camera; counts faces only, saves nothing."
EFFECTS_NOTE = "A look can turn effects on too. In game mode, the ones listed under Advanced pause."
GAMES_NOTE = "In game mode, the effects listed under Advanced pause."
DOCK_NOTE = "Right-click an app in the dock to keep or remove it."
# The bar items render.waybar_config always adds; Brightness only beside Battery, on a screen with a backlight.
ALWAYS_SHOWN = render.ALWAYS_RIGHT
BAR_ITEMS_NOTE = ("%s and %s are always on the bar. On a laptop, Brightness comes with Battery. The camera eye always "
                  "shows while the camera is on. %s does not show on a bar at the left or right."
                  % (", ".join(map(item_label, ALWAYS_SHOWN[:-1])), item_label(ALWAYS_SHOWN[-1]), item_label("window")))
ADVANCED_NOTE = "Rarely needed. Each of these can cost battery or make the desktop busier."

# ---------------------------------------------------------------- the pages (layer 2 and 3)

_SECONDS = dict(unit="s", control="spin")

PAGES = (
    Page("looks", "Looks", "Your own and ready-made looks", "view-grid-symbolic", ()),       # tiles: LOOK_GROUPS
    Page("colors", "Colours and text", "Light or dark, colours, fonts, pointer and icons",
         "applications-graphics-symbolic", (
        group("mode", "Light or dark", [
            row("appearance.mode", "Style", "Automatic follows the look's background", control="segmented"),
        ]),
        group("palette", "Colours", [
            row("colors.accent", "Accent", "Focus, selection, links and the window border"),
        ], more=[
            row("colors.background", "Background", "Windows, the bar and the terminal"),
            row("colors.text", "Text"),
            row("colors.muted", "Quiet text", "Labels, hints and inactive items"),
            row("colors.surface", "Filled buttons", "Main buttons and the seal in the bar"),
            row("colors.accent2", "Second accent", "Switches that are on and success"),
            row("colors.accent3", "Highlight", "One small detail per screen, such as the seal"),
            row("colors.urgent", "Alerts", "Errors and urgent items"),
        ], description="Text and accents are adjusted a little when needed so they stay easy to read."),
        group("text", "Text", [
            row("fonts.size", "Text size", control="slider", unit="pt", marks=((11, "Default"),)),
            row("fonts.ui", "Interface font", control="font"),
            row("fonts.mono", "Terminal font", control="font"),
            row("fonts.title", "Title font", "Only for the seal and look names", control="font"),
        ]),
        group("pointer", "Pointer and icons", [
            row("cursor.theme", "Pointer style", control="theme"),
            row("cursor.size", "Pointer size", control="slider", unit="px", marks=((24, ""), (32, ""), (48, ""))),
            row("icons.theme", "Icon set", "The standard set follows light and dark by itself",
                control="theme"),
        ]),
    )),
    Page("wallpaper", "Wallpaper", "Pictures, videos and living art", "image-x-generic-symbolic", (
        group("picture", "Picture", [
            row("wallpaper.kind", "Type", control="dropdown"),
            row("wallpaper.file", "Picture or video", requires=("wallpaper.kind", ("image", "video", "gif"))),
            row("wallpaper.fit", "Fit", control="segmented", requires=("wallpaper.kind", ("image", "video", "gif"))),
            row("colors.background", "Colour", "Windows, the bar and the terminal use it too", echo=True,
                requires=("wallpaper.kind", ("color",))),
            row("wallpaper.shader", "Living art", control="dropdown", requires=("wallpaper.kind", ("shader",))),
            row("wallpaper.glow_style", "Glow motion", control="segmented",
                requires=("wallpaper.shader", ("glow-field",))),
        ]),
        group("motion", "Motion", [
            row("wallpaper.animate", "Moving wallpaper", "Uses some power. Off keeps one still frame."),
            row("wallpaper.speed", "Speed", control="slider", unit="x", digits=2,
                requires=("wallpaper.animate", (True,))),
            row("wallpaper.pause_when_covered", "Pause when windows cover it"),
        ], more=[
            row("wallpaper.fps", "Frame limit", control="slider", unit="fps", marks=((30, ""), (60, ""))),
            row("wallpaper.live_scale", "Detail while moving", "Lower is lighter for the 3D art", control="slider",
                **PCT),
        ]),
        group("gaze", "Wallpaper that looks at you", [
            row("gaze.enabled", "Use the camera", GAZE_PRIVACY),
        ], description=GAZE_NOTE, more=[
            row("gaze.mirror", "Camera picture is mirrored"),
            row("gaze.fov", "Camera view width", control="slider", unit="°"),
            row("gaze.device", "Camera", control="camera"),
        ]),
    )),
    Page("bar", "Bar and dock", "Position, style and items", "view-continuous-symbolic", (
        group("bar", "Bar", [
            row("bar.enabled", "Show the bar"),
            row("bar.position", "Position", control="segmented", requires=("bar.enabled", (True,))),
            row("bar.height", "Thickness", control="slider", unit="px", requires=("bar.enabled", (True,))),
            row("bar.font_size", "Text size", control="slider", unit="px", requires=("bar.enabled", (True,))),
            row("bar.opacity", "Solidity", "Lower lets the wallpaper show through", control="slider",
                requires=("bar.enabled", (True,)), **PCT),
        ]),
        group("items", "Items", [
            row("bar.left", "Left", control="modules"),
            row("bar.center", "Middle", control="modules"),
            row("bar.right", "Right", control="modules"),
            row("bar.workspace_style", "Workspaces", control="segmented"),
            row("bar.clock_24h", "24-hour clock", "Off shows AM and PM"),
        ], description=BAR_ITEMS_NOTE),
        group("style", "Style", [
            row("bar.style", "Shape", control="dropdown"),
            row("bar.glow", "Glow", control="slider", requires=("bar.style", NEW_BAR_STYLES), **PCT),
            row("bar.motion", "Motion", control="segmented", requires=("bar.style", NEW_BAR_STYLES)),
        ]),
        group("dock", "Dock", [
            row("dock.enabled", "Show the dock"),
            row("dock.icon_size", "Icon size", control="slider", unit="px", requires=("dock.enabled", (True,))),
        ], description=DOCK_NOTE),
    )),
    Page("windows", "Windows and motion", "Corners, borders, spacing, depth and motion", "window-new-symbolic", (
        group("arrange", "How windows open", [
            row("windows.style", "Window style", "Side by side, or every window floats free. Key: SUPER + SHIFT + V",
                control="segmented"),
        ]),
        group("corners", "Corners and borders", [
            row("windows.rounding", "Corner size", control="slider", unit="px", preview="corner"),
            row("windows.rounding_power", "Corner style", "From round to a smoother squircle", control="slider",
                digits=1, marks=((2.0, "Round"), (3.0, "Soft"), (4.0, "Squircle")), preview="corner"),
            row("windows.border_size", "Border width", control="slider", unit="px"),
            row("windows.border_colors", "Border colours", "Up to six; more colours make a rainbow"),
            row("windows.inactive_border", "Border of other windows"),
        ], more=[
            row("windows.border_angle", "Border colour direction", control="slider", unit="°"),
        ]),
        group("spacing", "Spacing", [
            row("windows.gaps_in", "Between windows", control="slider", unit="px"),
            row("windows.gaps_out", "At the screen edge", control="slider", unit="px"),
        ]),
        group("depth", "See-through and depth", [
            row("windows.active_opacity", "Front window", control="slider", **PCT),
            row("windows.inactive_opacity", "Other windows", control="slider", **PCT),
            row("windows.dim_inactive", "Dim other windows", control="slider", **PCT),
            row("windows.blur", "Blur behind see-through windows"),
            row("windows.shadow", "Shadows"),
            row("windows.shadow_range", "Shadow size", control="slider", unit="px",
                requires=("windows.shadow", (True,))),
            row("windows.shadow_color", "Shadow colour", requires=("windows.shadow", (True,))),
        ], more=[
            row("windows.blur_size", "Blur size", control="slider", unit="px", requires=("windows.blur", (True,))),
            row("windows.blur_passes", "Blur smoothness", control="slider", requires=("windows.blur", (True,))),
            row("windows.blur_vibrancy", "Colour behind blur", control="slider", requires=("windows.blur", (True,)),
                **PCT),
        ]),
        group("motion", "Motion", [
            row("animations.style", "Feel", control="dropdown"),
            row("animations.speed", "Speed", control="slider", unit="x", digits=2,
                requires=("animations.style", tuple(s for s in L.ANIMATION_STYLES if s != "off"))),
            row("animations.reduce_motion", "Reduce motion", "Stops window, bar, pointer and screen motion; the "
                "wallpaper has its own switch"),
        ]),
    )),
    Page("effects", "Effects", "Window, screen and pointer effects", "starred-symbolic", (
        group("window-fx", "Windows", [
            row("animations.open_style", "How windows open and close", control="dropdown"),
            row("windows.border_spin", "Turning border", "Redraws the screen while windows show"),
        ], description=EFFECTS_NOTE),
        group("screen", "Screen", [
            row("screen_fx.motion", "Moving screen effects", "Redraws the whole screen. Off on battery."),
            row("screen_fx.warm_night", "Warm evening light", control="slider",
                **PCT),
            row("screen_fx.rice_paper", "Rice paper", control="slider", **PCT),
            row("screen_fx.ink_vignette", "Ink wash edges", control="slider",
                **PCT),
            row("screen_fx.grain", "Film grain", control="slider", **PCT),
        ], actions=("screen-mix",)),
        group("retro", "Neon and retro", [
            row("screen_fx.scanlines", "Scanlines", control="slider", **PCT),
            row("screen_fx.crt_curve", "Curved tube", control="slider",
                **PCT),
            row("screen_fx.chromatic", "Colour split at the edges", control="slider", **PCT),
            row("screen_fx.edge_glow", "Edge glow", control="slider", **PCT),
            row("screen_fx.edge_glow_style", "Edge glow motion", control="segmented"),
            row("screen_fx.holo", "Hologram foil", control="slider", **PCT),
        ], more=[
            row("screen_fx.scanline_gap", "Scanline spacing", control="slider", unit="px"),
            row("screen_fx.edge_glow_width", "Edge glow width", control="slider", unit="px"),
        ]),
        group("pointer", "Pointer", [
            row("pointer.trail", "Trail", control="dropdown"),
            row("pointer.click", "Click effect", control="dropdown"),
            row("pointer.color", "Colour", control="dropdown"),
            row("pointer.size", "Size", control="slider", **PCT),
        ], more=[
            row("pointer.fps", "Frame limit", control="slider", unit="fps"),
        ]),
    )),
    Page("privacy", "Privacy", "Privacy screen and the camera", "security-high-symbolic", (
        group("screen", "Privacy screen", [
            row("privacy.enabled", "Privacy screen", PRIVACY_SUBTITLE),
            row("privacy.shoulder", "Hide when someone looks over your shoulder",
                requires=("privacy.enabled", (True,))),
            row("privacy.away_seconds", "Hide when you are away", control="dropdown", options=AWAY_SECONDS,
                requires=("privacy.enabled", (True,))),
            row("privacy.lock_when_away", "Also lock when away", requires=("privacy.enabled", (True,))),
            row("privacy.lock_seconds", "Lock after", requires=("privacy.lock_when_away", (True,)), **_SECONDS),
            row("privacy.in_games", "Still hide for a second face during games",
                "The camera then stays on in games, where a full-screen game can cover the bar's eye",
                requires=("privacy.enabled", (True,))),
        ], description=PRIVACY_NOTE),
    )),
    Page("sounds", "Sounds and widgets", "Sounds, desktop widgets and Askaroo", "audio-speakers-symbolic", (
        group("sounds", "Sounds", [
            row("sounds.enabled", "Event sounds"),
            row("sounds.theme", "Sound set", control="theme", requires=("sounds.enabled", (True,))),
            row("sounds.notify_file", "Notification sound", requires=("sounds.enabled", (True,))),
        ]),
        group("widgets", "Desktop widgets", [
            row("widgets.show", "Widgets", control="multi"),
            row("widgets.corner", "Corner", control="dropdown"),
            row("widgets.scale", "Size", control="slider", **PCT),
            row("widgets.note", "Note text", "Shown by the note widget", control="text"),
        ]),
        group("askaroo", "Askaroo", [
            row("askaroo.enabled", "Show Askaroo"),
            row("askaroo.corner", "Corner", control="dropdown", requires=("askaroo.enabled", (True,))),
            row("askaroo.size", "Size", control="dropdown", requires=("askaroo.enabled", (True,))),
            row("askaroo.opacity", "Opacity", control="slider", requires=("askaroo.enabled", (True,)), **PCT),
            row("askaroo.follow_look", "Use the look's colours", requires=("askaroo.enabled", (True,))),
        ], more=[
            row("askaroo.frame_rate", "Frame rate", control="dropdown", requires=("askaroo.enabled", (True,))),
        ]),
    )),
    Page("games", "Games and performance", "Quality, game mode and the panic key", "applications-games-symbolic", (
        group("quality", "Quality", [
            row("performance.quality", "Quality",
                "Light turns off what game mode turns off; Rich adds window shadows", control="segmented"),
            row("performance.lite_desktop", "Always light", "Every effect off, for the lightest desktop"),
            row("performance.panic_key", "Panic key",
                "Turns every effect off, and back on. Type it like Super+Ctrl+0, or leave it empty",
                control="key"),
        ]),
        group("games", "Games", [
            row("performance.auto_game_mode", "Game mode when a game opens"),
            row("performance.game_phase", "Power during games", "On battery, Full speed becomes Balanced",
                control="dropdown"),
            row("performance.game_gpu", "Graphics card for games", control="dropdown"),
            row("performance.allow_tearing", "Fastest response", "May show tearing"),
            row("performance.adaptive_sync", "Smooth motion",
                "For screens that can follow the game's speed. Turn it off if the screen flickers",
                control="dropdown"),
        ], description=GAMES_NOTE),
    )),
    Page("game-menu", "Game menu", "Where you start, and how the tiles look", "input-gaming-symbolic", (
        group("start", "Start", [
            row("home.start_in", "Start in", "The next time you log in", control="dropdown"),
            row("home.auto_add_games", "Add new games automatically"),
            row("home.pad_home", "Home button in games", control="dropdown"),
        ]),
        group("menu-hides", "What the game menu hides", [
            row("home.menu_hides_bar", "Bar"),
            row("home.menu_hides_dock", "Dock"),
        ]),
        group("tiles", "Tiles", [
            row("home.backdrop", "Backdrop", control="segmented"),
            row("home.material", "Tile material", "Automatic goes with the look", control="dropdown"),
            row("home.depth", "Depth", control="segmented"),
            row("home.tilt", "Tilt follows the pointer", requires=("home.depth", ("gentle", "deep"))),
        ]),
        group("open-menu", "", [], actions=("link-tiles", "open-game-menu")),
    )),
    Page("advanced", "Advanced", "Rarely needed options", "preferences-other-symbolic", (
        group("own-art", "Your own living art", [
            row("wallpaper.shader_file", "Shader file", "A .frag file; used instead of the built-in art"),
        ], collapsed=True),
        group("game-detect", "Game detection", [
            row("performance.drop", "Paused while a game runs", control="multi"),
            row("performance.game_classes", "Windows that count as games",
                "Window class patterns, separated by commas", control="list"),
            row("performance.use_gamemode", "Also ask the game helper service for speed"),
        ], collapsed=True),
        group("speed-tests", "Speed tests", [
            row("performance.game_scheduler", "Processor scheduler in games",
                "Try one, measure, keep it only if games run better", control="dropdown"),
            row("performance.gamescope", "Full-screen game wrapper",
                "Can flicker on some cards with HDR above 1440p at 120 Hz"),
            row("performance.audio_latency_ms", "Sound delay in games",
                "Lower is snappier but may crackle; 0 leaves the system's choice"),
            row("performance.ntsync", "Fast game sync", "Turn off only to compare"),
        ], collapsed=True),
        group("files", "Look file", [], collapsed=True, actions=("open-look-file",)),
    )),
)
PAGE_IDS = tuple(p.id for p in PAGES)
# The Looks page: its groups of tiles, in order (id, title, line under it). "own" are the looks the person saved; that
# group is left out while there is none.
LOOK_GROUPS = (
    ("own", "Your looks", ""),
    ("shipped", "Ready-made looks", "A look sets colours, wallpaper, bar and windows together. The dock, sounds, text "
                                    "size and camera stay as you set them."),
)
OTHER_GROUP = "other"          # Advanced > "Other settings": keys look.SCHEMA has but this file does not place

# Keys this file already places that look.py does not have yet (render.py reads them with a fallback).
# A row for a key that is not in SCHEMA is left out of the window until look.py adds it.
UPCOMING = {
    "animations.reduce_motion": "render.py and tokens.py read it with a False fallback",
    # Before look.py takes this one: apply.merge_askaroo keeps a theme picked in his own menu also when this is turned
    # off and on again, so the window then has to ask whether the look's colours may replace that theme.
    "askaroo.follow_look": "render.py's Askaroo bridge reads it with a True fallback",
}
# Keys in SCHEMA with deliberately no row: {key: reason}. Everything else is shown.
HIDDEN = {
    "home.drift": "the game menu draws no drift before stage 2, and a switch that does nothing is not shown",
    "name": "the window asks for it when a look is saved",
    "dock.position": "Yutu's dock is always at the bottom",
    "dock.pinned": "apps are kept or removed in the dock itself, with a right-click (DOCK_NOTE)",
    "screen_fx.enabled": "the mix button Off is this switch (screen_changes)",
}

# The page and the overview card about the game menu. The window leaves both out, with their search results, when the
# program is not installed: nothing on them would do anything.
MENU_PAGE = "game-menu"
MENU_MISSING = "The game menu is not installed on this computer"
# Rows that can do nothing while Yutu runs from the USB drive: greyed out there, with this line as their hint.
USB_HINTS = {"home.start_in": "Yutu on the USB drive always starts in the desktop"}

# Buttons that ask the game menu for something: action -> (words on the button, the program and its words).
MENU_PROGRAM = "yutu-terrace"
MENU_ACTIONS = {
    "link-tiles": ("Link tiles", (MENU_PROGRAM, "link")),
    "open-game-menu": ("Open the game menu", (MENU_PROGRAM, "show")),
}


def _all_rows():
    for p in PAGES:
        for g in p.groups:
            for r in g.rows + g.more:
                yield p, g, r


def placed():
    """{key: (page id, group id, Row)} for every row this file defines (SCHEMA keys and UPCOMING ones). An echo row is
    not the key's own place."""
    out = {}
    for p, g, r in _all_rows():
        if not r.echo:
            out[r.key] = (p.id, g.id, r)
    return out


def unplaced(schema=None):
    """SCHEMA keys with no row and not in HIDDEN (shown under Advanced > Other settings)."""
    schema = L.SCHEMA if schema is None else schema
    have = placed()
    return [k for k in schema if k not in have and k not in HIDDEN]


def control_for(key, r=None):
    """The control a key gets: the row's own choice, else from look.SCHEMA's check."""
    if r is not None and r.control:
        return r.control
    kind = L.kind_of(key)
    if kind == "choice":
        opts = L.SCHEMA[key][1].options
        return "segmented" if len(opts) <= 4 and all(len(option_label(key, o)) <= 12 for o in opts) else "dropdown"
    if kind == "number":
        return "slider"
    if kind in ("widgets", "drops"):
        return "multi"
    return kind      # switch, color, colors, file, modules, list, text


VIDEO_EXT = (".mp4", ".webm", ".mkv", ".mov")
MOVING_KINDS = ("video", "gif", "shader")


def kind_of_file(path):
    """The wallpaper type a file is: "gif", "video" or "image"."""
    ext = os.path.splitext(path or "")[1].lower()
    return "gif" if ext == ".gif" else "video" if ext in VIDEO_EXT else "image"


def options_for(r, look):
    """The values a segmented or dropdown row offers now. The file decides between Picture, Video and Moving picture,
    so the type list has only the one that fits; a video or moving picture cannot be tiled. The saved value is always
    in a dropdown's list, so it is shown as it is."""
    kind = L.get_key(look, "wallpaper.kind")
    if r.key == "wallpaper.kind":
        out = (kind_of_file(L.get_key(look, "wallpaper.file")), "color", "shader")
    elif r.key == "wallpaper.fit" and kind in ("video", "gif"):
        return ("cover", "contain")
    else:
        out = tuple(r.options or L.SCHEMA[r.key][1].options)
    now = L.get_key(look, r.key)
    return out if now in out else out + (now,)


def _schema_row(key, schema=None):
    """A plain row for a key this file does not place (Advanced > Other settings)."""
    return row(key, (L.SCHEMA if schema is None else schema)[key][2])


def page(pid, schema=None):
    """The Page with id `pid`, with rows for keys missing from SCHEMA left out and, on Advanced, an
    "Other settings" group for keys nobody placed yet."""
    schema = L.SCHEMA if schema is None else schema
    base = {p.id: p for p in PAGES}[pid]
    groups = []
    for g in base.groups:
        rows = tuple(r for r in g.rows if r.key in schema)
        more = tuple(r for r in g.more if r.key in schema)
        if rows or more or g.actions:
            groups.append(g._replace(rows=rows, more=more))
    if pid == "advanced":
        extra = unplaced(schema)
        if extra:
            groups.append(group(OTHER_GROUP, "Other settings", [_schema_row(k, schema) for k in extra], collapsed=True))
    return base._replace(groups=tuple(groups))


def rows_of(pid, schema=None):
    """Every row on a page, in order (main rows of each group, then its "More options")."""
    return [r for g in page(pid, schema).groups for r in g.rows + g.more]


def find_row(key, schema=None):
    """(page id, group id, Row) for a key, including the Other settings fallback; None if not in SCHEMA."""
    schema = L.SCHEMA if schema is None else schema
    if key not in schema:
        return None
    have = placed().get(key)
    if have:
        return have
    if key in HIDDEN:
        return None
    return ("advanced", OTHER_GROUP, _schema_row(key, schema))


def is_active(r, look, usb=False):
    """False when the row is greyed out: the setting it depends on is off, or (usb) Yutu runs from the USB drive and
    the row can do nothing there."""
    if usb and r.key in USB_HINTS:
        return False
    if r.requires and L.get_key(look, r.requires[0]) not in r.requires[1]:
        if not (r.requires[0] == "windows.shadow" and _rich_shadow(look)):      # a shadow is drawn all the same
            return False
    return not blocked_by(look, r.key)


def label_of(key):
    """The words on the row (short: its group stands above it). See full_label for use outside the page."""
    found = placed().get(key) or find_row(key)
    return found[2].label if found else L.SCHEMA[key][2] if key in L.SCHEMA else key


# Names that say what a row is without its page and group around it: for cards, search results and messages. A row
# that is not here says it with its own label. No two rows share a name (tested).
FULL_LABELS = {
    "appearance.mode": "Light or dark",
    "colors.accent": "Accent colour", "colors.background": "Background colour", "colors.text": "Text colour",
    "colors.muted": "Quiet text colour", "colors.surface": "Filled button colour",
    "colors.accent2": "Second accent colour", "colors.accent3": "Highlight colour", "colors.urgent": "Alert colour",
    "wallpaper.kind": "Wallpaper type", "wallpaper.file": "Wallpaper picture or video",
    "wallpaper.fit": "Wallpaper fit", "wallpaper.shader": "Living art wallpaper", "wallpaper.speed": "Wallpaper speed",
    "wallpaper.pause_when_covered": "Pause the wallpaper when windows cover it",
    "wallpaper.fps": "Wallpaper frame limit", "wallpaper.live_scale": "Wallpaper detail while moving",
    "wallpaper.shader_file": "Your own living art file",
    "gaze.enabled": "Use the camera for the wallpaper", "gaze.device": "Which camera",
    "bar.position": "Bar position", "bar.height": "Bar thickness", "bar.font_size": "Bar text size",
    "bar.opacity": "Bar solidity", "bar.left": "Bar items on the left", "bar.center": "Bar items in the middle",
    "bar.right": "Bar items on the right", "bar.workspace_style": "Workspaces on the bar",
    "bar.clock_24h": "24-hour clock", "bar.style": "Bar shape", "bar.glow": "Bar glow", "bar.motion": "Bar motion",
    "dock.icon_size": "Icon size of the dock",
    "windows.rounding": "Window corner size", "windows.rounding_power": "Window corner style",
    "windows.border_size": "Window border width", "windows.border_colors": "Window border colours",
    "windows.border_angle": "Window border colour direction", "windows.border_spin": "Turning window border",
    "windows.style": "Window style",
    "windows.gaps_in": "Space between windows", "windows.gaps_out": "Space at the screen edge",
    "windows.active_opacity": "Solidity of the front window", "windows.inactive_opacity": "Solidity of other windows",
    "windows.shadow": "Window shadows", "windows.shadow_range": "Window shadow size",
    "windows.shadow_color": "Window shadow colour",
    "animations.style": "Motion feel", "animations.speed": "Motion speed",
    "pointer.trail": "Pointer trail", "pointer.click": "Pointer click effect", "pointer.color": "Pointer effect colour",
    "pointer.size": "Pointer effect size", "pointer.fps": "Pointer effect frame limit",
    "privacy.lock_when_away": "Also lock when you are away", "privacy.lock_seconds": "Lock after you are away for",
    "widgets.show": "Desktop widgets", "widgets.corner": "Desktop widgets corner",
    "widgets.scale": "Desktop widgets size", "widgets.note": "Note widget text",
    "askaroo.corner": "Askaroo's corner", "askaroo.size": "Askaroo's size", "askaroo.opacity": "Askaroo's opacity",
    "askaroo.frame_rate": "Askaroo's frame rate", "askaroo.follow_look": "Askaroo uses the look's colours",
    "performance.allow_tearing": "Fastest response in games",
    "performance.adaptive_sync": "Smooth motion on a variable-refresh screen",
    "performance.drop": "Effects paused while a game runs",
    "home.start_in": "Start in", "home.menu_hides_bar": "Game menu hides the bar",
    "home.menu_hides_dock": "Game menu hides the dock", "home.backdrop": "Game menu backdrop",
    "home.material": "Game menu tile material", "home.depth": "Game menu depth",
}


def full_label(key):
    """One unique plain name for a row, for use outside its group ("Bar position")."""
    return FULL_LABELS.get(key) or label_of(key)


# ---------------------------------------------------------------- why a row has no effect now

# Rows that "Always light" and Quality "Light" switch off, as render.effective does it: key -> (the name in
# performance.drop, what that means). "Light" leaves out what the person listed there; "Always light" leaves out all.
_DROPPED = {}
for _name, _then, _keys in (
        ("blur", "blur is off", ("windows.blur", "windows.blur_size", "windows.blur_passes", "windows.blur_vibrancy")),
        ("shadow", "windows have no shadow", ("windows.shadow", "windows.shadow_range", "windows.shadow_color")),
        ("animations", "windows do not move", ("animations.style", "animations.speed", "animations.open_style")),
        ("border_spin", "the border stands still", ("windows.border_spin",)),
        ("dim", "no window is dimmed", ("windows.dim_inactive",)),
        ("transparency", "windows are solid", ("windows.active_opacity", "windows.inactive_opacity")),
        ("animated_wallpaper", "the wallpaper stands still", ("wallpaper.animate", "wallpaper.speed", "wallpaper.fps")),
        ("widgets", "desktop widgets are hidden", ("widgets.show", "widgets.corner", "widgets.scale", "widgets.note")),
        ("pointer_fx", "pointer effects are off", ("pointer.trail", "pointer.click", "pointer.color", "pointer.size",
                                                   "pointer.fps")),
        ("bar_motion", "the bar does not move", ("bar.motion",))):
    _DROPPED.update((_k, (_name, _then)) for _k in _keys)
_DROPPED.update((_k, ("screen_fx", "screen effects are off")) for _k in L.SCHEMA if _k.startswith("screen_fx."))
del _name, _then, _keys

_KIND_WORDS = {"image": "a still picture", "color": "a plain colour", "video": "a video", "gif": "a moving picture"}


def _light(look, name=None):
    """Which setting leaves effect `name` out now: "Always light is on", "Quality is Light" or "". Without a name:
    anything that goes by the quality alone (the game menu's tiles)."""
    if L.get_key(look, "performance.lite_desktop"):
        return "Always light is on"
    if L.get_key(look, "performance.quality") == "light" and (
            name is None or name in (L.get_key(look, "performance.drop") or ())):
        return "Quality is Light"
    return ""


def _rich_shadow(look):
    """Does Quality "Rich" give windows a shadow whatever the switch says (render.effective)?"""
    return L.get_key(look, "performance.quality") == "rich" and not L.get_key(look, "performance.lite_desktop")


def _no_motion(look):
    if L.get_key(look, "animations.reduce_motion") is True:
        return "Reduce motion is on"
    return "Motion is Off" if L.get_key(look, "animations.style") == "off" else ""


def _wallpaper_blocked(look, key, exists):
    kind = L.get_key(look, "wallpaper.kind")
    if key == "wallpaper.shader":
        own = L.get_key(look, "wallpaper.shader_file")
        if kind == "shader" and own and exists(own):            # as desk.shader_source picks it
            return "Your own shader file is used instead. It is on the Advanced page."
        return ""
    if kind not in MOVING_KINDS:
        return "The wallpaper is %s, so nothing in it moves." % _KIND_WORDS.get(kind, "still")
    if key in ("wallpaper.speed", "wallpaper.live_scale") and kind != "shader":
        return "The wallpaper is %s. This is for living art only." % _KIND_WORDS[kind]
    if key == "wallpaper.fps" and kind == "video":
        return "The wallpaper is a video, which keeps its own frame rate."
    if key != "wallpaper.animate" and not L.get_key(look, "wallpaper.animate"):
        # Living art that follows the camera still moves with you, so these two then keep their use.
        if not (key in ("wallpaper.pause_when_covered", "wallpaper.live_scale") and kind == "shader"
                and L.get_key(look, "gaze.enabled")):
            return "Moving wallpaper is off."
    return ""


def _screen_blocked(look, key):
    on = _screen_effects_on(look)
    if key in SCREEN_STRENGTHS:
        return ""
    if not on:
        return "No screen effect is on."
    if key == "screen_fx.motion" and not (set(on) & {"grain", "holo"} or (
            "edge_glow" in on and L.get_key(look, "screen_fx.edge_glow_style") != "still")):
        return "None of the screen effects that are on can move."
    needs = {"screen_fx.scanline_gap": ("scanlines", "Scanlines are off."),
             "screen_fx.edge_glow_width": ("edge_glow", "Edge glow is off."),
             "screen_fx.edge_glow_style": ("edge_glow", "Edge glow is off.")}.get(key)
    return needs[1] if needs and needs[0] not in on else ""


def blocked_by(look, key, exists=os.path.isfile):
    """Why the row for `key` has no effect now: one sentence that names the setting behind it, or "". The camera
    switches are never blocked: they can always be turned off."""
    if key in ("wallpaper.shader", "wallpaper.animate", "wallpaper.speed", "wallpaper.fps", "wallpaper.live_scale",
               "wallpaper.pause_when_covered"):
        why = _wallpaper_blocked(look, key, exists)
        if why:
            return why
    if key in _DROPPED:
        name, then = _DROPPED[key]
        why = _light(look, name)
        if not why and key == "screen_fx.motion" and _light(look, "screen_fx_motion"):
            why, then = _light(look, "screen_fx_motion"), "screen effects stand still"
        if why:
            return "%s, so %s." % (why, then)
    if key == "windows.shadow" and not L.get_key(look, key) and _rich_shadow(look):
        return "Quality is Rich, so windows have shadows."
    if key in ("animations.open_style", "animations.speed", "windows.border_spin", "bar.motion"):
        # Without window motion the window manager moves nothing, and the bar follows it (render, barstyles).
        why = _light(look, "animations") or _no_motion(look)
        if why:
            return "%s, so %s." % (why, {"windows.border_spin": "the border stands still",
                                         "bar.motion": "the bar does not move"}.get(key, "windows do not move"))
    if L.get_key(look, "animations.reduce_motion") is True:
        then = ("windows do not move" if key == "animations.style" else "pointer effects are off"
                if key.startswith("pointer.") else "screen effects stand still" if key == "screen_fx.motion" else "")
        if then:
            return "Reduce motion is on, so %s." % then
    if key.startswith("screen_fx."):
        return _screen_blocked(look, key)
    if key in ("pointer.color", "pointer.size", "pointer.fps"):
        if L.get_key(look, "pointer.trail") == "off" and L.get_key(look, "pointer.click") == "off":
            return "Trail and Click effect are off."
    if key in ("widgets.corner", "widgets.scale", "widgets.note"):
        shown = L.get_key(look, "widgets.show") or ()
        if not shown:
            return "No desktop widget is on."
        if key == "widgets.note" and "note" not in shown:
            return "The note widget is off."
    if key == "performance.quality" and _light(look) == "Always light is on":
        return "Always light is on, so every effect is off whatever is picked here."
    if key in ("home.depth", "home.tilt"):
        why = _light(look)
        if why:
            return "%s, so tiles are drawn flat and do not tilt." % why
        if key == "home.tilt":
            # The menu's stage leans a tile only with depth and with motion (moonterrace: stage.py).
            why = "Depth is Flat" if L.get_key(look, "home.depth") == "flat" else _no_motion(look)
            if why:
                return "%s, so tiles do not tilt." % why
    return ""


def kept_but_hidden(look, before, keys):
    """One sentence about `keys`, kept from the look `before`, that "Always light" of the new `look` leaves out; "" when
    there are none. A setting that is off or empty, or a window that is solid anyway, loses nothing: it is not named."""
    lost = [full_label(k) for k in keys if L.get_key(look, k) not in (False, "", "off", 0) and L.get_key(look, k) != []
            and not (k in ("windows.active_opacity", "windows.inactive_opacity") and L.get_key(look, k) >= 1.0)
            and blocked_by(look, k).startswith("Always light is on") and not blocked_by(before, k)]
    more = len(lost) - 6
    return "Always light is on in this look, so these have no effect until you turn it off: %s%s." % (
        ", ".join(lost[:6]), " and %d more" % more if more > 0 else "") if lost else ""


# ---------------------------------------------------------------- the sidebar (old section names still work)

SECTIONS = [(p.id, p.title, p.subtitle) for p in PAGES]
OVERVIEW = "overview"
# `moonmirror open <section>` used the old section names: map them to the new pages.
# "displays" is what the quick panel's button asks for: text size is what this window has of it.
OLD_SECTIONS = {"type": "colors", "displays": "colors", "dock": "bar", "animations": "windows", "widgets": "sounds",
                "askaroo": "sounds", "performance": "games", "labs": "advanced", "home": OVERVIEW}


def page_for_section(section):
    if section in PAGE_IDS or section == OVERVIEW:
        return section
    return OLD_SECTIONS.get(section, OVERVIEW)


def keys_for(section):
    """Keys shown for a page id, in order. For a look group name that is not a page ("animations"), the
    keys of that group on the page where most of the group lives."""
    if section in PAGE_IDS:
        return [r.key for r in rows_of(section) if not r.echo]
    keys = [k for k in L.SCHEMA if k.split(".")[0] == section]
    pages = {}
    for k in keys:
        found = find_row(k)
        if found:
            pages.setdefault(found[0], []).append(k)
    if not pages:
        return []
    main = max(pages, key=lambda p: len(pages[p]))
    order = keys_for(main)
    return sorted(pages[main], key=order.index)


# ---------------------------------------------------------------- layer 1: quick choices over several keys

Macro = namedtuple("Macro", "id label hint options")


MACROS = {
    "corners": Macro("corners", "Corners", "", (
        ("sharp", "Sharp", {"windows.rounding": 0}),
        ("soft", "Soft", {"windows.rounding": 6}),
        ("round", "Round", {"windows.rounding": 12}),
    )),
    "spacing": Macro("spacing", "Window spacing", "", (
        ("compact", "Compact", {"windows.gaps_in": 3, "windows.gaps_out": 6}),
        ("comfortable", "Comfortable", {"windows.gaps_in": 6, "windows.gaps_out": 14}),
        ("spacious", "Spacious", {"windows.gaps_in": 12, "windows.gaps_out": 24}),
    )),
    "motion": Macro("motion", "Motion", "", (
        ("calm", "Calm", {"animations.style": "calm"}),
        ("snappy", "Snappy", {"animations.style": "snappy"}),
        ("off", "Off", {"animations.style": "off"}),
    )),
    "see-through": Macro("see-through", "See-through", "", (
        ("off", "Off", {"windows.active_opacity": 1.0, "windows.inactive_opacity": 1.0, "bar.opacity": 1.0}),
        ("light", "Light", {"windows.active_opacity": 1.0, "windows.inactive_opacity": 1.0, "bar.opacity": 0.92}),
        ("strong", "Strong", {"windows.active_opacity": 0.94, "windows.inactive_opacity": 0.85,
                              "bar.opacity": 0.75}),
    )),
}


def macro_keys(name):
    return sorted({k for _, _, values in MACROS[name].options for k in values})


def macro_choice(look, name):
    """The option id the look matches now, or None (shown as no button pressed: the look's own values)."""
    for oid, _label, values in MACROS[name].options:
        if all(L.get_key(look, k) == v for k, v in values.items()):
            return oid
    return None


def macro_changes(name, option):
    """[(key, value)] for one choice; every value passes look.check_value."""
    for oid, _label, values in MACROS[name].options:
        if oid == option:
            return sorted(values.items())
    raise KeyError("no %r choice in %s" % (option, name))


# Accent swatches: the look's own three accents, then calm original hues, each nudged until it reads on the
# look's background (3:1, tokens). Picking one also recolours border colours that used the old accent.
SWATCHES = ("#3FA77A", "#4F8FD6", "#8C6BD6", "#D2803A", "#C8505A", "#2FA3B3", "#B59A3C", "#7C8A99")


def accent_swatches(look, count=8):
    bg = T.clean_colors(look.get("colors", {}))["background"]
    out = []
    own = [L.get_key(look, "colors." + k) for k in ("accent", "accent2", "accent3")]
    for c in own + list(SWATCHES):
        if not isinstance(c, str) or not L.HEX.match(c):
            continue
        c = T.ensure_contrast(T.hex6(c).upper(), [bg], T.MARK_MIN).upper()
        if c not in out:
            out.append(c)
        if len(out) == count:
            break
    return out


def accent_changes(look, colour):
    """[(key, value)] to make `colour` the accent: colors.accent and any border colour equal to the old one."""
    colour = colour.upper()
    old = (L.get_key(look, "colors.accent") or "").upper()
    changes = [("colors.accent", colour)]
    borders = list(L.get_key(look, "windows.border_colors") or [])
    new_borders = [colour if b.upper() == old else b for b in borders]
    if new_borders != borders:
        changes.append(("windows.border_colors", new_borders))
    return changes


# ---------------------------------------------------------------- layer 1: the overview cards

Card = namedtuple("Card", "id title subtitle page controls links note")
# controls: ("key", key) a row from the pages; ("macro", name); ("special", name) drawn by the window:
#   looks-strip (four look tiles and "All looks"), accent (swatches), pick-wallpaper, screen-mix, gaze-hint,
#   panic-hint, link-tiles (a button of the game menu, see MENU_ACTIONS), layout (layouts.py: two one-click layouts).
CARDS = (
    Card("look", "Look", "Pick a look, then make it yours", "looks",
         (("special", "looks-strip"), ("key", "appearance.mode"), ("special", "accent")),
         (("Colours and text", "colors"),), ""),
    Card("wallpaper", "Wallpaper", "", "wallpaper",
         (("special", "pick-wallpaper"), ("key", "wallpaper.animate"), ("key", "gaze.enabled"),
          ("special", "gaze-hint")),
         (("Wallpaper", "wallpaper"),), ""),
    Card("desktop", "Desktop", "Bar, dock and windows", "bar",
         (("special", "layout"), ("key", "bar.position"), ("key", "dock.enabled"), ("macro", "corners"),
          ("macro", "spacing")),
         (("Bar and dock", "bar"), ("Windows and motion", "windows")), ""),
    Card("effects", "Effects", "", "effects",
         (("key", "performance.quality"), ("special", "screen-mix"), ("key", "pointer.trail"),
          ("special", "panic-hint")),
         (("Effects", "effects"), ("Games and performance", "games")), ""),
    Card("privacy", "Privacy", "", "privacy",
         (("key", "privacy.enabled"), ("key", "privacy.shoulder")),
         (("Privacy", "privacy"),), ""),
    Card("home", "Home", "", "game-menu",
         (("key", "home.start_in"), ("key", "home.material"), ("special", "link-tiles")),
         (("Game menu", "game-menu"),), ""),
)


def flat_hint(look):
    """Why the game menu draws its tiles flat whatever Depth and Tilt say (its layout.flat_needed), or None."""
    if not _light(look):
        return None
    return blocked_by(look, "home.depth") + " Games and performance can change that."


def panic_hint(look):
    key = L.get_key(look, "performance.panic_key") or ""
    if not key:
        return "No panic key is set. Games and performance can set one."
    words = [w.strip().capitalize() if len(w.strip()) > 1 else w.strip() for w in key.split("+")]
    return "Press %s to turn every effect off, and again to bring them back." % "+".join(words)


def screen_mix_names():
    return ["Off"] + list(screenfx.MIXES)


SCREEN_STRENGTHS = tuple("screen_fx." + name for name in screenfx.EFFECTS)      # the sliders: 0 = this effect is off
OWN_MIX = "Your own"                                                             # effects that are no ready-made mix


def _screen_effects_on(look):
    """Names of the screen effects the look draws (none while the effects are Off)."""
    return screenfx.active(look.get("screen_fx"))


def shown_value(look, key):
    """The value a row shows. While the screen effects are Off every strength shows 0, whatever is remembered."""
    if key in SCREEN_STRENGTHS and not L.get_key(look, "screen_fx.enabled"):
        return 0.0
    return L.get_key(look, key)


def screen_changes(look, key, value):
    """[(key, value)] to set when the slider of one screen effect moves. The effects have no switch of their own: the
    first slider above 0 turns them on (the others then start at the 0 they showed), and the last one at 0 turns
    them off."""
    others = [(k, shown_value(look, k)) for k in SCREEN_STRENGTHS if k != key]
    out = [(k, v) for k, v in others if v != L.get_key(look, k)] + [(key, value)]
    return out + [("screen_fx.enabled", value > 0 or any(v > 0 for _k, v in others))]


def current_screen_mix(look):
    """The mix the look's screen effects match, "Off" (nothing is drawn), or OWN_MIX."""
    fx = look.get("screen_fx", {})
    if not _screen_effects_on(look):
        return "Off"
    base = screenfx.defaults()
    for name, values in screenfx.MIXES.items():
        want = dict(base, **values)
        if all(fx.get(k) == v for k, v in want.items() if k not in ("motion",)):
            return name
    return OWN_MIX


# ---------------------------------------------------------------- search

# Other words people use for a setting (all lower case).
SYNONYMS = {
    "windows.rounding": "round rounded corner corners radius curve",
    "windows.rounding_power": "squircle round rounded corner corners shape smooth",
    "windows.border_size": "outline frame thickness",
    "windows.border_colors": "gradient rainbow outline frame",
    "windows.gaps_in": "gap gaps spacing padding margin",
    "windows.gaps_out": "gap gaps spacing padding margin edge",
    "windows.active_opacity": "transparent transparency opacity see-through",
    "windows.inactive_opacity": "transparent transparency opacity see-through",
    "windows.dim_inactive": "darken fade",
    "windows.blur": "frosted glass blur",
    "windows.shadow": "drop shadow depth",
    "bar.opacity": "transparent transparency opacity see-through",
    "bar.enabled": "panel taskbar top bar",
    "bar.position": "panel taskbar move",
    "windows.style": "tiling tile floating float free arrange layout side by side",
    "bar.height": "panel taskbar height width",
    "bar.left": "panel taskbar modules widgets items",
    "bar.center": "panel taskbar modules items clock",
    "bar.clock_24h": "clock time hour am pm date 12-hour 24-hour",
    "bar.right": "panel taskbar modules items tray battery volume",
    "bar.style": "panel taskbar theme skin",
    "dock.enabled": "launcher taskbar apps pin pinned favourites favorites",
    "appearance.mode": "dark light night day theme mode",
    "colors.accent": "colour color highlight theme tint",
    "colors.background": "colour color theme",
    "fonts.ui": "typeface font text",
    "fonts.size": "font text bigger smaller zoom scale display screen",
    "fonts.mono": "terminal console code font",
    "cursor.theme": "mouse cursor arrow",
    "cursor.size": "mouse cursor arrow bigger",
    "icons.theme": "icon icons theme",
    "wallpaper.kind": "background desktop picture image photo",
    "wallpaper.file": "background picture image photo video",
    "wallpaper.shader": "background animated live art dragon lion glow",
    "wallpaper.animate": "animated moving live background",
    "gaze.enabled": "camera webcam tracking eye follow dragon lion 3d",
    "gaze.device": "camera webcam",
    "privacy.enabled": "camera webcam privacy screen hide shoulder",
    "privacy.lock_when_away": "lock away screen",
    "animations.style": "animation animations motion speed feel",
    "animations.speed": "animation animations fast slow",
    "animations.open_style": "animation open close window effect",
    "animations.reduce_motion": "animation accessibility still",
    "screen_fx.scanlines": "filter crt retro effect",
    "screen_fx.crt_curve": "filter crt retro effect",
    "screen_fx.warm_night": "night light blue light warm amber display screen brightness filter",
    "pointer.trail": "mouse cursor trail effect",
    "pointer.click": "mouse click ripple effect",
    "performance.quality": "performance fast speed quality battery",
    "performance.lite_desktop": "performance battery effects off",
    "performance.panic_key": "shortcut hotkey keyboard effects off",
    "performance.auto_game_mode": "game games gaming",
    "performance.allow_tearing": "latency vsync tearing",
    "performance.adaptive_sync": "vrr variable adaptive sync stutter flicker smooth",
    "sounds.enabled": "audio sound beep",
    "home.start_in": "login startup boot session game menu desktop home",
    "home.menu_hides_bar": "game menu hide hidden panel",
    "home.menu_hides_dock": "game menu hide hidden",
    "home.auto_add_games": "game menu library tiles install",
    "home.pad_home": "controller gamepad pad guide button",
    "home.backdrop": "game menu background picture",
    "home.material": "game menu tiles porcelain lacquer paper neon style",
    "home.depth": "game menu tiles 3d perspective flat",
    "home.tilt": "game menu tiles 3d lean mouse",
    "widgets.show": "clock note desktop widget",
    "askaroo.enabled": "helper assistant character",
}

Hit = namedtuple("Hit", "key page group label score")
_WORD = re.compile(r"[\w°]+", re.UNICODE)


def _words(text):
    return [w.lower() for w in _WORD.findall(text or "")]


def _is_main(pid, gid, key):
    """True for a row in a group's main list (not under "More options" or in a closed group)."""
    for p in PAGES:
        if p.id == pid:
            for g in p.groups:
                if g.id == gid:
                    return not g.collapsed and any(r.key == key for r in g.rows)
    return False


def search_index(schema=None):
    """[(key, page id, group id, full label, main row?, {field: [words]})] for every reachable key."""
    schema = L.SCHEMA if schema is None else schema
    pages = {p.id: p for p in PAGES}
    out = []
    for key in schema:
        found = find_row(key, schema)
        if not found:
            continue
        pid, gid, r = found
        p = pages[pid]
        gtitle = next((g.title for g in p.groups if g.id == gid), "Other settings")
        options = " ".join(option_label(key, o) for o in getattr(schema[key][1], "options", None) or ())
        name = full_label(key) if key in L.SCHEMA else r.label
        fields = {
            "label": _words(r.label),
            "full": _words(name),
            "synonym": _words(SYNONYMS.get(key, "")),
            "group": _words(gtitle),
            "hint": _words(r.hint) + _words(options),
            "page": _words(p.title),
            "key": _words(key.replace(".", " ").replace("_", " ")),
        }
        out.append((key, pid, gid, name, _is_main(pid, gid, key), fields))
    return out


_WEIGHT = {"label": 10, "full": 8, "synonym": 7, "group": 5, "key": 4, "hint": 3, "page": 2}


def search(query, limit=24, schema=None, skip_pages=()):
    """Settings matching every word of `query` (a word matches the start of any word of a field). Best
    first: label, full label, other words, group, key, hint, page; then main rows before "More options" ones.
    "" -> []. An exact key ("windows.rounding") finds it. Nothing on a page in skip_pages is found."""
    q = (query or "").strip().lower()
    if not q:
        return []
    schema = L.SCHEMA if schema is None else schema
    if q in schema:
        found = find_row(q, schema)
        if found:
            if found[0] in skip_pages:
                return []
            return [Hit(q, found[0], found[1], full_label(q) if q in L.SCHEMA else found[2].label, 100)]
    terms = _words(q)
    if not terms:
        return []
    hits = []
    for key, pid, gid, label, main, fields in search_index(schema):
        if pid in skip_pages:
            continue
        total = 0
        for t in terms:
            best = 0
            for field, words in fields.items():
                if any(w.startswith(t) for w in words):
                    best = max(best, _WEIGHT[field] + (1 if t in words else 0))
            if not best:
                break
            total += best
        else:
            hits.append(Hit(key, pid, gid, label, total + (0.5 if main else 0)))
    hits.sort(key=lambda h: (-h.score, PAGE_IDS.index(h.page), h.label))
    return hits[:limit]


# ---------------------------------------------------------------- installed themes (for the theme lists)

THEME_DIRS = ("~/.local/share/icons", "~/.icons", "/usr/local/share/icons", "/usr/share/icons")
SOUND_DIRS = ("~/.local/share/sounds", "/usr/local/share/sounds", "/usr/share/sounds")


def installed_themes(key, dirs=None, current=None):
    """Theme names for cursor.theme (folders with a cursors folder), icons.theme (folders with an
    index.theme and no cursors-only content) or sounds.theme (folders with index.theme). The current value
    is always in the list, so a theme that is not installed can still be seen and kept. The icon set that follows
    light and dark by itself (look.icon_theme_for) is one entry, whatever the number of its folders."""
    if dirs is None:
        dirs = SOUND_DIRS if key == "sounds.theme" else THEME_DIRS
    names = set()
    for d in dirs:
        d = os.path.expanduser(d)
        try:
            entries = os.listdir(d)
        except OSError:
            continue
        for name in entries:
            if name.startswith(".") or not L.THEME_OK.match(name):
                continue
            p = os.path.join(d, name)
            has_cursors = os.path.isdir(os.path.join(p, "cursors"))
            has_index = os.path.isfile(os.path.join(p, "index.theme"))
            if key == "cursor.theme" and has_cursors:
                names.add(name)
            elif key == "icons.theme" and has_index and not (has_cursors and _only_cursors(p)):
                if name != "default":
                    names.add(name)
            elif key == "sounds.theme" and has_index:
                names.add(name)
    if current:
        names.add(current)
    if key == "icons.theme":
        family = [n for n in L.PAPIRUS if n in names]
        names -= set(family) - {current if current in family else family[0] if family else None}
    return sorted(names, key=str.lower)


def theme_label(key, name):
    """The words for a theme in its list: the icon set that comes in versions goes by its plain name."""
    if key == "icons.theme" and name in L.PAPIRUS:
        return L.PAPIRUS[0]
    return name.replace("_", " ")


def _only_cursors(path):
    try:
        return [e for e in os.listdir(path) if not e.startswith(".")] in (["cursors", "index.theme"],
                                                                          ["index.theme", "cursors"])
    except OSError:
        return False


# ---------------------------------------------------------------- the copy rules (DESIGN 2.8), for tests

BANNED_IN_COPY = ("Moon Mirror", "—", "–", "!", "  ")
# Words that keep their capital inside a label, title or option; every other word after the first is small.
CAPITALS_OK = ("Askaroo", "Askaroo's", "AM", "PM", "I")


def copy_problems():
    """[(where, text, problem)] for UI words that break DESIGN 2.8."""
    bad = []

    def check(where, text, max_len, brackets_ok=False, name=False):
        if not text:
            return
        for b in BANNED_IN_COPY:
            if b in text:
                bad.append((where, text, "contains %r" % b))
        if not brackets_ok and "(" in text:
            bad.append((where, text, "explains in brackets"))
        if len(text) > max_len:
            bad.append((where, text, "longer than %d" % max_len))
        if text[0].isalpha() and not text[0].isupper():
            bad.append((where, text, "not sentence case"))
        if name and any(w[0].isupper() and w not in CAPITALS_OK for w in text.split()[1:]):
            bad.append((where, text, "capitals inside"))

    for p in PAGES:
        check(p.id, p.title, 24, name=True)
        check(p.id, p.subtitle, 60)
        for g in p.groups:
            check(g.id, g.title, 32, name=True)
            check(g.id, g.description, 260)
            for r in g.rows + g.more:
                check(r.key, r.label, 44, name=True)
                check(r.key, full_label(r.key), 44, name=True)
                check(r.key, r.hint, 90)
    for key, text in USB_HINTS.items():
        check(key, text, 90)
    check(MENU_PAGE, MENU_MISSING, 60)
    for key, labels in OPTION_LABELS.items():
        for v, text in labels.items():
            check("%s=%s" % (key, v), text, 26, name=True)          # "Hold to show the game menu" is the design's (8.4)
    for name, text in ITEM_LABELS.items():
        check(name, text, 26, name=True)
    for gid, title, text in LOOK_GROUPS:
        check(gid, title, 32, name=True)
        check(gid, text, 260)
    for c in CARDS:
        check(c.id, c.title, 20, name=True)
        check(c.id, c.subtitle, 60)
    for m in MACROS.values():
        check(m.id, m.label, 24, name=True)
        for _oid, text, _v in m.options:
            check(m.id, text, 14, name=True)
    return bad
