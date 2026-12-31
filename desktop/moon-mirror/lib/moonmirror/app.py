"""The settings window (GTK 4 + libadwaita), shown to the owner as "Appearance".

Layout (docs/DESIGN.md section 4): a sidebar with a search box and the pages; on the right a live preview of
the desktop that stays in view (on the side away from Askaroo's corner, so he never covers it), and under it
the page. The first page is an overview of six calm cards; each card leads to a page with every setting of
its area; the Advanced page keeps rarely needed ones closed. "Undo changes" in the header puts everything
back to how it was when the window opened; risky changes also offer Undo in a short message. Made narrow, the
sidebar and the page take turns (NARROW).

What the window shows is data in settings_spec.py (pages, rows, words, quick choices, search) and
preview_scene.py (the preview), both tested without GTK. This file only turns that data into widgets.
Changes are saved and applied 350 ms after the last edit (and at once when the window closes), so dragging
a slider does not reload the desktop sixty times. Only what was changed here is written; what another program
writes meanwhile is shown (a file monitor on look.json). Nothing runs while the window sits still.
"""

import colorsys
import contextlib
import copy
import os
import re
import sys
import threading

from . import apply as A
from . import game as G
from . import layouts as LY
from . import look as L
from . import preview_scene as PS
from . import render as R
from . import settings_spec as S
from . import settings_state as ST

# Kept for older callers and tests: the sidebar pages and the keys each one shows.
SECTIONS = S.SECTIONS
keys_for = S.keys_for
GAZE_NOTE = S.GAZE_NOTE
GAZE_PRIVACY = S.GAZE_PRIVACY
EFFECTS_NOTE = S.EFFECTS_NOTE
CAMERA_KEYS = ("gaze.enabled", "gaze.device", "privacy.enabled")
ELSEWHERE = ST.Elsewhere.KEYS           # rows whose setting is not in look.json (the dock, Askaroo)
COMMIT_MS = 350
PREVIEW_HEIGHT = 220
TOAST_SECONDS = 15
MENU_FAILED = "The game menu could not be opened"
SAVE_FAILED = "This change could not be saved."
IMAGE_CACHE = 16
FILE_KINDS = ("image", "video", "gif")  # wallpaper types that show the picked file
NARROW = "max-width: 860sp"             # below this the sidebar becomes a page of its own
SMALLEST = (460, 400)                   # what the window can be made to

NOTES_TEXT = {"own": "Some settings in your look could not be used",         # see tell_notes()
              "import": "Some settings in this look could not be used"}
SAVE_BODY = "It keeps the colours, wallpaper, bar and windows as they are now."
NAME_TAKEN = "That name is taken. Pick another one."
# What a typed setting takes, said when the text is refused (and the earlier text is put back).
TYPED_RULE = {
    "performance.panic_key": "This key cannot be used. Type it like Super+Ctrl+0.",
    "widgets.note": "A note can have up to 280 characters.",
    "performance.game_classes": "Up to 32 patterns, separated by commas.",
}


# Why the camera cannot be used, in plain words: what the owner sees, then what the feature does instead.
CAMERA_WHY = {
    "missing": "No camera found.",
    "busy": "The camera is in use by another program.",
    "denied": "There is no permission to use the camera.",
    "format": "The camera sends pictures in a form that cannot be read.",
    "failed": "The camera stopped working.",
    "plugin": "The part of Yutu that finds faces is not installed.",
    "cascade": "The part of Yutu that finds faces is not complete.",
}
CAMERA_THEN = {
    "gaze": "The wallpaper stays still and faces forward.",
    "privacy": "The privacy screen cannot see anyone, so it never hides the screen.",
}


def camera_problem(look, sys_root="", state_file=None):
    """None if a camera is there, else why not: "missing" (no capture node now) or the reason the tracker
    gave when it last stopped ($XDG_RUNTIME_DIR/yutu-gaze.state). Cheap and never opens the camera: it lists
    /sys/class/video4linux the way the tracker does (gaze.pick_device) and reads one small file. The window
    calls it when a page is shown or a camera setting changes, never on a timer."""
    from . import gaze as GZ
    setting = L.get_key(look, "gaze.device") or "auto"
    device = GZ.pick_device(setting, sys_root)
    if device is None or (setting != "auto" and not os.path.exists(sys_root + device)):
        return "missing"
    st = GZ.read_state(state_file or GZ.state_path())
    reason = st.get("reason") if st.get("camera") == "off" else None
    # "missing" in the file is old news: a camera is there now (plugged in after the tracker stopped).
    return reason if reason in CAMERA_WHY and reason != "missing" else None


def menu_installed():
    """Is the game menu there? Its page, card, buttons and search results are left out without it."""
    return A.menu_installed()


def live_usb():
    """Does Yutu run from the USB drive? Then "Start in" cannot do anything (apply.session_start)."""
    return A.live_usb()


def camera_text(kind, problem):
    """The line under a camera switch ("gaze" or "privacy") for a camera_problem() result."""
    return "%s %s" % (CAMERA_WHY.get(problem, CAMERA_WHY["failed"]), CAMERA_THEN[kind])


def camera_line(kind, look, problem):
    """The camera line to show under a switch, or None. No camera is said whether the switch is on or off
    (so nobody turns it on for nothing); a reason from the last run only while that switch is on."""
    if not problem:
        return None
    key = "gaze.enabled" if kind == "gaze" else "privacy.enabled"
    if problem == "missing" or L.get_key(look, key) is True:
        return camera_text(kind, problem)
    return None


def gaze_hint(look, camera=None):
    """One line under the camera switch when it cannot do anything yet (or None). camera: a
    camera_problem() result (None = a camera is there)."""
    from . import gaze as GZ
    from . import render as R
    line = camera_line("gaze", look, camera)
    if line:
        return line
    eff = R.effective(look, False)
    if look["performance"]["lite_desktop"]:
        return "Always light is on, so the camera stays off. It is under Games and performance."
    if not GZ.tracking_wallpaper(look):
        return "Pick living art that follows you, such as Gaze Dragon, Gaze Lion or Glow Field."
    if R.gaze_indicator(dict(eff, gaze=dict(eff["gaze"], enabled=True))) is None:
        return "Turn on the bar: the camera only runs while its eye can be shown there."
    return None


def privacy_hint(look, camera=None, menu=None):
    """One line under the privacy switch when it is on but cannot work, or not everywhere (or None). camera: as
    gaze_hint. menu: is the game menu installed (None = look)? In its mode the camera rests (apply.needs_gaze)."""
    from . import gaze as GZ
    line = camera_line("privacy", look, camera)
    if line:
        return line
    if not GZ.privacy_wanted(look):
        return None
    if GZ.indicator_place(look) is None:
        return "Turn on the bar: the camera only runs while its eye can be shown there."
    if menu_installed() if menu is None else menu:
        return ("It guards the desktop only. While the game menu is your home it rests, "
                "because the camera's eye is hidden there.")
    return None


def camera_switch_for_save(look, on_disk, last_saved):
    """The wallpaper camera switch only (older callers): see settings_state.camera_switches_for_save, which
    the window uses for both camera switches. Returns the gaze.enabled value being saved."""
    saved = ST.camera_switches_for_save(
        look, on_disk, {"gaze.enabled": bool(last_saved),
                        "privacy.enabled": L.get_key(look, "privacy.enabled") is True})
    return saved["gaze.enabled"]


def preview_side(look):
    """Where the preview sits: "top", or "bottom" when Askaroo sits in a top corner (he would cover it)."""
    a = look.get("askaroo", {}) if isinstance(look, dict) else {}
    if a.get("enabled") and str(a.get("corner", "")).startswith("top"):
        return "bottom"
    return "top"


# ---------------------------------------------------------------- numbers shown in rows

def slider_range(r):
    """(lowest, highest, step, digits) in the units the row shows (a 0..1 key shown as % is 0..100)."""
    lo, hi, integer = L.SCHEMA[r.key][1].range
    if r.key == "dock.icon_size":
        lo, hi = A.DOCK_ICON_RANGE              # what the dock on the screen can draw
    k = r.scale or 1
    lo, hi = lo * k, hi * k
    if integer and k == 1:
        step, digits = 1, 0
    elif r.digits is not None:
        digits = r.digits
        step = 1 if digits == 0 else 10 ** -digits
    else:
        digits = 0 if (hi - lo) >= 20 else 2
        step = 1 if digits == 0 else 0.05
    return lo, hi, step, digits


def to_display(r, value):
    return value * (r.scale or 1)


def from_display(r, shown):
    """A shown number back to the key's value, rounded the way the key stores it."""
    _lo, _hi, integer = L.SCHEMA[r.key][1].range
    v = shown / float(r.scale or 1)
    if integer:
        return int(round(v))
    return round(v, 3)


def format_value(r, value):
    """The text beside a slider: "12 px", "92%", or a mark's name when the value sits on it ("Squircle")."""
    for mark, name in r.marks:
        if name and abs(value - mark) < 1e-9:
            return name
    _lo, _hi, step, digits = slider_range(r)
    shown = to_display(r, value)
    text = ("%d" % round(shown)) if digits == 0 else ("%.*f" % (digits, shown))
    if not r.unit:
        return text
    return text + ("" if r.unit in ("%", "°", "x") else " ") + r.unit


def nearest_allowed(key, value):
    """The closest value the key accepts (a spin row's 3 s where 0 or 5..600 s are allowed -> 5)."""
    check = L.SCHEMA[key][1]
    if check(value):
        return value
    rng = getattr(check, "range", None)
    if not rng:
        return None
    lo, hi, integer = rng
    v = min(max(value, lo), hi)
    if check(v):
        return v
    if integer:
        for d in range(1, 64):
            for c in (int(v) + d, int(v) - d):
                if lo <= c <= hi and check(c):
                    return c
    return None


# ---------------------------------------------------------------- ordered lists (bar items)

def bar_items(look):
    return [m for side in ("left", "center", "right") for m in look["bar"][side]]


def always_shown(item, look):
    """Does render.py put this item on the bar whatever the lists say? The brightness only on a screen that has it."""
    if item == "backlight":
        return "battery" in bar_items(look) and bool(R.BACKLIGHT_FINDER())
    return item in R.ALWAYS_RIGHT


def locked_items(key, look):
    """Items render.py adds to this side by itself, shown as rows that cannot be moved."""
    on_bar = bar_items(look)
    out = [m for m in R.ALWAYS_RIGHT if m not in on_bar] if key == "bar.right" else []
    if "backlight" not in on_bar and "battery" in L.get_key(look, key) and always_shown("backlight", look):
        out.insert(0, "backlight")
    return out


def move_item(items, i, delta):
    out = list(items)
    j = i + delta
    if 0 <= i < len(out) and 0 <= j < len(out):
        out[i], out[j] = out[j], out[i]
    return out


def addable_items(key, look):
    """Bar items that can still be added to this side: those that are on no side yet. A space may be on every side.
    A bar at the left or right has no room for the window title (render.waybar_config leaves it out)."""
    here, on_bar = L.get_key(look, key), bar_items(look)
    if len(here) >= 12:                                      # look.py allows no more on one side
        return []
    return [m for m in L.BAR_MODULES if m not in (here if m == "spacer" else on_bar)
            and m != "gaze" and not always_shown(m, look)
            and not (m == "window" and look["bar"]["position"] in ("left", "right"))]


# ---------------------------------------------------------------- names people can read

def readable_name(text):
    """"full-moon_karst" -> "Full moon karst"."""
    text = " ".join(re.split(r"[-_\s]+", text)).strip()
    return text[:1].upper() + text[1:]


def file_subtitle(value):
    """A file as a name: no folder, no ending, no dashes."""
    if not value:
        return "None"
    return readable_name(os.path.splitext(os.path.basename(value))[0]) or os.path.basename(value)


_HUES = ((15, "Red"), (40, "Orange"), (65, "Yellow"), (165, "Green"), (195, "Teal"), (250, "Blue"), (290, "Purple"),
         (340, "Pink"), (361, "Red"))


def colour_name(value):
    """A plain name for "#RRGGBB": "Green", "Dark blue", "Light grey"."""
    red, green, blue = (int(value[i:i + 2], 16) / 255.0 for i in (1, 3, 5))
    hue, light, strength = colorsys.rgb_to_hls(red, green, blue)
    if light > 0.94:
        return "White"
    if light < 0.06:
        return "Black"
    name = "Grey" if strength < 0.16 else next(n for top, n in _HUES if hue * 360 < top)
    shade = "Dark " if light < 0.3 else "Light " if light > 0.75 else ""
    return shade + name.lower() if shade else name


def numbered(names):
    """The same names, the second "Blue" as "Blue 2"."""
    seen, out = {}, []
    for n in names:
        seen[n] = seen.get(n, 0) + 1
        out.append(n if seen[n] == 1 else "%s %d" % (n, seen[n]))
    return out


def theme_names(key, folders, dirs=None):
    """The names of installed themes as their own index files give them, else a tidy folder name. Two themes that
    share a name keep their folder names, so they can be told apart."""
    dirs = dirs or (S.SOUND_DIRS if key == "sounds.theme" else S.THEME_DIRS)
    names = []
    for folder in folders:
        name = None
        for d in dirs:
            try:
                with open(os.path.join(os.path.expanduser(d), folder, "index.theme"), encoding="utf-8",
                          errors="replace") as f:
                    found = re.search(r"^Name\s*=\s*(\S.*)$", f.read(65536), re.MULTILINE)
            except OSError:
                continue
            name = found.group(1).strip() if found else None
            break
        tidy = S.theme_label(key, folder)           # its own word where a set has light and dark folders
        names.append(name if name and tidy == folder.replace("_", " ") else readable_name(tidy))
    return [n if names.count(n) == 1 else readable_name(f) for n, f in zip(names, folders)]


def cameras(sys_root=""):
    """[(device, name)] of the cameras that are there now, by the names the system gives them. It lists
    /sys/class/video4linux and opens no camera."""
    base = sys_root + "/sys/class/video4linux"

    def read(node, name):
        try:
            with open(os.path.join(base, node, name), encoding="utf-8", errors="replace") as f:
                return f.read(256).strip()
        except OSError:
            return ""
    try:
        nodes = [n for n in os.listdir(base) if re.match(r"^video[0-9]{1,3}$", n)]
    except OSError:
        return []
    nodes = sorted((n for n in nodes if read(n, "index") in ("", "0")), key=lambda n: int(n[5:]))
    names = numbered([read(n, "name") or "Camera" for n in nodes])
    return [("/dev/" + n, name) for n, name in zip(nodes, names)]


# ---------------------------------------------------------------- files the owner picks

def file_filters(key):
    """[(name, endings)] for the file window of a row; the first one is used until the person picks another."""
    every = L.ASSET_EXT.get(key)
    if key == "wallpaper.file":
        moving = tuple(e for e in every if S.kind_of_file("x" + e) != "image")
        return [("Pictures and videos", every), ("Pictures", tuple(e for e in every if e not in moving)),
                ("Moving pictures and videos", moving)]
    if key == "wallpaper.shader_file":
        return [("Living art files", every)]
    if key == "sounds.notify_file":
        return [("Sounds", every)]
    return []


# ---------------------------------------------------------------- rows that do nothing now, and what is in the way

# The settings that can stand in the way of others: (key, is this value in the way?, the value that frees them, the
# words on the button). Reduce motion has its row once look.py takes the key (S.UPCOMING); until then it is never on.
IN_THE_WAY = (("performance.lite_desktop", lambda v: v is True, False, "Turn off"),
              ("performance.quality", lambda v: v != "balanced", "balanced", "Use Balanced"),
              ("animations.reduce_motion", lambda v: v is True, False, "Turn off"),
              ("animations.style", lambda v: v == "off", "calm", "Turn on"),
              ("wallpaper.animate", lambda v: v is False, True, "Turn on"),
              ("wallpaper.shader_file", bool, "", "Use the list"))


def way_out(look, key):
    """(key, value, button) of the change that takes away what S.blocked_by(look, key) names; None when there is no
    single setting to change."""
    why = S.blocked_by(look, key)
    for other, in_the_way, good, words in IN_THE_WAY:
        if why and other != key and in_the_way(L.get_key(look, other)):
            trial = copy.deepcopy(look)
            L.set_key(trial, other, good)
            if S.blocked_by(trial, key) != why:
                return other, good, words
    return None


def keep_question(name, keys):
    """The text that asks before the look `name` replaces what the person changed (at most six are named)."""
    labels = [S.full_label(k) for k in keys]
    more = len(labels) - 6
    listed = ", ".join(labels[:6]) + (" and %d more" % more if more > 0 else "")
    return "%s would replace what you changed yourself: %s." % (name, listed)


def change_words(key, value):
    """What a message says about a change: "Bar position: Bottom", "Show the dock: Off", "Text colour changed"."""
    if isinstance(value, bool):
        words = "On" if value else "Off"
    elif L.kind_of(key) == "choice":
        words = S.option_label(key, value)
    else:
        return "%s changed" % S.full_label(key)
    return "%s: %s" % (S.full_label(key), words)


def detail(text):
    """The exact words, for the log; the window says it in one plain sentence."""
    print("moonmirror: %s" % text, file=sys.stderr)


# ---------------------------------------------------------------- GTK

def _classes():
    """The GTK classes, built on first use (importing this module needs no GTK; tests replace gi)."""
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango

    CENTER = Gtk.Align.CENTER
    PLAIN, SUGGESTED, DANGER = (Adw.ResponseAppearance.DEFAULT, Adw.ResponseAppearance.SUGGESTED,
                                Adw.ResponseAppearance.DESTRUCTIVE)

    def cairo_module():
        import cairo
        return cairo

    class Preview(Gtk.DrawingArea):
        """The miniature desktop (preview_scene.py). look_ref() gives the look; game_ref() game mode."""

        def __init__(self, look_ref, game_ref=lambda: False, image_source=None, height=PREVIEW_HEIGHT):
            super().__init__()
            self.look_ref, self.game_ref, self.image_source = look_ref, game_ref, image_source
            self.set_content_height(height)
            self.set_hexpand(True)
            self.set_draw_func(self.draw)

        def draw(self, _area, cr, width, height):
            ops = PS.scene(self.look_ref(), width, height, game=self.game_ref())
            PS.paint(cr, ops, cairo_module(), self.image_source)

    class CornerPreview(Gtk.DrawingArea):
        """One big window corner for the corner rows."""

        def __init__(self, look_ref):
            super().__init__(content_width=40, content_height=40, valign=CENTER)
            self.look_ref = look_ref
            self.set_draw_func(self.draw)

        def draw(self, _area, cr, width, height):
            from . import tokens as T
            look = self.look_ref()
            roles = T.roles(look["colors"], L.is_dark(look))
            ops = PS.corner_scene(look["windows"]["rounding"], look["windows"]["rounding_power"],
                                  min(width, height), roles)
            PS.paint(cr, ops, cairo_module())

    class Swatch(Gtk.DrawingArea):
        def __init__(self, colour, selected):
            super().__init__(content_width=24, content_height=24)
            self.colour, self.selected = colour, selected
            self.set_draw_func(self.draw)

        def draw(self, _area, cr, width, height):
            ops = [("circle", width / 2.0, height / 2.0, min(width, height) / 2.0 - 3, self.colour, 1.0)]
            PS.paint(cr, ops, cairo_module())
            if self.selected:                       # a ring in the same colour around the chosen one
                ops = [("stroke", 0.5, 0.5, width - 1.0, height - 1.0, width / 2.0, 2.0, self.colour, 1.0, 1.5)]
                PS.paint(cr, ops, cairo_module())

    class Window(Adw.ApplicationWindow):
        def __init__(self, app, section=None):
            super().__init__(application=app, title=S.APP_TITLE)
            self.set_default_size(1040, 760)
            self.set_size_request(*SMALLEST)
            self.notes = []
            self.look = L.load(notes=self.notes)
            self.disk = copy.deepcopy(self.look)        # the look file as this window last read or wrote it
            self.session = ST.Session(self.look)
            self.elsewhere = ST.Elsewhere(A)            # the dock and Askaroo: see ask_system()
            self.elsewhere.read_dock()
            self.askaroo_busy = None                    # True or False while he is being started or stopped
            self.closed = False
            self.menu_there, self.usb = menu_installed(), live_usb()       # neither changes while the window is open
            self.pending = 0
            self.loading = False                # True while code (not the owner) sets widget values
            self.current = S.OVERVIEW           # select_sidebar() below opens the page that was asked for
            self.game_preview = False           # only the small picture (see on_game_toggle)
            self.expanded = set()               # expanders the owner opened (kept across page rebuilds)
            self.built = {}                     # key -> (Row, widget, setter or None, reset button)
            self.live_rows = []                 # (kind, widget): hint rows refreshed after each change
            self.updaters = []                  # functions that bring other parts of the page up to date
            self.mine = None                    # L.own_changes(), asked once per update (see own_changes)
            self.camera = False                 # camera_problem() result; False = not checked on this page
            self.corner_previews = []
            self.images = {}                    # wallpaper path -> small picture for the previews (see image_source)
            self._undo_toast = None

            self.toasts = Adw.ToastOverlay()
            self.split = Adw.NavigationSplitView(min_sidebar_width=220, max_sidebar_width=280)
            self.split.set_sidebar(self.build_sidebar())
            self.split.set_content(self.build_content())
            self.toasts.set_child(self.split)
            self.set_content(self.toasts)
            narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse(NARROW))
            narrow.add_setter(self.split, "collapsed", True)
            self.add_breakpoint(narrow)
            self.split.connect("notify::collapsed", self.on_narrow)
            self.install_actions()
            self.connect("close-request", self.on_close)
            self.follow_scheme()
            self.watch_look_file()
            self.select_sidebar(S.page_for_section(section or S.OVERVIEW))
            if self.notes:
                self.tell_notes(self.notes, "own")

        # ---------------------------------------------------------------- frame
        def build_sidebar(self):
            page = Adw.NavigationPage(title=S.APP_TITLE)
            tb = Adw.ToolbarView()
            header = Adw.HeaderBar()
            menu = Gio.Menu()
            looks = Gio.Menu()
            looks.append("Import a look…", "win.import-look")
            looks.append("Export this look…", "win.export-look")
            menu.append_section(None, looks)
            reset = Gio.Menu()
            reset.append("Reset to the standard look…", "win.reset-all")
            menu.append_section(None, reset)
            header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu,
                                           tooltip_text="Main menu"))
            tb.add_top_bar(header)
            self.search = Gtk.SearchEntry(placeholder_text="Search settings", margin_start=12, margin_end=12,
                                          margin_bottom=8)
            self.search.connect("search-changed", self.on_search)
            self.search.connect("activate", lambda _e: self.split.set_show_content(True))
            self.search.set_key_capture_widget(self)        # typing anywhere starts a search
            tb.add_top_bar(self.search)
            # In a narrow window the results are on the other page: this says how many there are and leads to them.
            self.results = Gtk.Button(visible=False, margin_start=12, margin_end=12, margin_bottom=8)
            self.results.connect("clicked", lambda _b: self.split.set_show_content(True))
            tb.add_top_bar(self.results)
            self.sidebar = Gtk.ListBox(css_classes=["navigation-sidebar"])
            entries = [(S.OVERVIEW, "Overview", "go-home-symbolic")] + [
                (p.id, p.title, p.icon) for p in S.PAGES if p.id not in self.missing_pages()]
            for pid, title, icon in entries:
                r = Adw.ActionRow(title=title, activatable=True)
                r.add_prefix(Gtk.Image(icon_name=icon))
                r.page_id = pid
                self.sidebar.append(r)
            self.sidebar.connect("row-selected", self.on_sidebar)
            self.sidebar.connect("row-activated", lambda _lb, _row: self.split.set_show_content(True))
            tb.set_content(Gtk.ScrolledWindow(child=self.sidebar, vexpand=True))
            page.set_child(tb)
            return page

        def build_content(self):
            self.content_page = Adw.NavigationPage(title="Overview")
            tb = Adw.ToolbarView()
            header = Adw.HeaderBar()
            self.undo_btn = Gtk.Button(sensitive=False)
            self.undo_btn.connect("clicked", self.on_undo_all)
            header.pack_start(self.undo_btn)
            self.game_btn = Gtk.ToggleButton()
            self.game_btn.connect("toggled", self.on_game_toggle)
            header.pack_end(self.game_btn)
            self.fit_header()
            tb.add_top_bar(header)
            body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            self.preview = Preview(self.shown, lambda: self.game_preview, self.image_source)
            self.preview.set_hexpand(False)
            self.preview.set_content_width(PREVIEW_HEIGHT * 16 // 9)
            frame = Gtk.Box(css_classes=["card"], overflow=Gtk.Overflow.HIDDEN, halign=CENTER)
            frame.append(self.preview)
            self.preview_clamp = Adw.Clamp(maximum_size=760, child=frame, margin_start=24, margin_end=24,
                                           margin_top=12, margin_bottom=12)
            self.scroller = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
            if preview_side(self.shown()) == "bottom":
                body.append(self.scroller)
                body.append(self.preview_clamp)
            else:
                body.append(self.preview_clamp)
                body.append(self.scroller)
            tb.set_content(body)
            self.content_page.set_child(tb)
            return self.content_page

        def install_actions(self):
            for name, cb in (("import-look", self.do_import), ("export-look", self.do_export),
                             ("reset-all", self.ask_reset_all)):
                act = Gio.SimpleAction.new(name, None)
                act.connect("activate", lambda _a, _p, cb=cb: cb())
                self.add_action(act)

        def follow_scheme(self):
            """The window follows the look: dark look = dark window, light look = light window."""
            Adw.StyleManager.get_default().set_color_scheme(
                Adw.ColorScheme.FORCE_DARK if L.is_dark(self.look) else Adw.ColorScheme.FORCE_LIGHT)

        def say(self, text, urgent=False):
            """A short message. urgent = a refusal or an error: it does not wait behind another message."""
            self.toasts.add_toast(self.toast(text, 4, urgent))

        def toast(self, text, seconds, urgent, button=None):
            more = {"button_label": button} if button else {}
            return Adw.Toast(title=GLib.markup_escape_text(text), timeout=seconds,
                             priority=Adw.ToastPriority.HIGH if urgent else Adw.ToastPriority.NORMAL, **more)

        def tell_notes(self, notes, kind):
            """What look.py noted while reading a look: one sentence here, the details in the log."""
            for n in notes:
                detail(n)
            named = [n for n in notes if n.startswith("you already have a look")]
            for n in named:
                self.say(n[:1].upper() + n[1:])
            if len(named) < len(notes):
                self.say(NOTES_TEXT[kind])

        def ask(self, heading, body, answers, then, default="cancel", extra=None):
            """A question over the window. answers = [(id, words, appearance)] beside Cancel; `then` gets the id."""
            dlg = Adw.AlertDialog(heading=heading, body=body)
            for rid, words, look in (("cancel", "Cancel", PLAIN),) + tuple(answers):
                dlg.add_response(rid, words)
                dlg.set_response_appearance(rid, look)
            if extra is not None:
                dlg.set_extra_child(extra)
            dlg.set_default_response(default)
            dlg.set_close_response("cancel")
            dlg.connect("response", lambda _d, rid: then(rid))
            dlg.present(self)
            return dlg

        @contextlib.contextmanager
        def quiet(self):
            """While code sets widgets: their signals are not the owner's changes."""
            was, self.loading = self.loading, True
            try:
                yield
            finally:
                self.loading = was

        # ---------------------------------------------------------------- narrow windows
        def narrow(self):
            return self.split.get_collapsed() is True

        def on_narrow(self, *_a):
            """The window became narrow or wide: rows are built for the new width once GTK has laid it out."""
            GLib.idle_add(self.fit_width)

        def fit_width(self):
            if not self.closed:
                self.fit_header()
                self.refresh()
            return False

        def fit_header(self):
            """The two header buttons: words in a wide window. A narrow one has no room for them beside the title and
            the close button: icons then, which give their name when pointed at."""
            for b, name, icon, does in (
                    (self.undo_btn, "Undo changes", "edit-undo-symbolic",
                     "Put everything back to how it was when this window opened"),
                    (self.game_btn, "Preview game mode", "applications-games-symbolic",
                     "Shows in the small picture what pauses while a game runs")):
                if self.narrow():
                    b.set_icon_name(icon)
                    b.set_tooltip_text("%s. %s" % (name, does))
                else:
                    b.set_label(name)
                    b.set_tooltip_text(does)

        def show_results_button(self, hits):
            self.results.set_visible(self.narrow() and bool(self.search.get_text()))
            self.results.set_label("Show 1 result" if hits == 1 else "Show %d results" % hits if hits else
                                   "No matching settings")
            self.results.set_sensitive(bool(hits))

        # ---------------------------------------------------------------- what the system says
        def shown(self, look=None):
            """The look with the dock and Askaroo as they really are (they are not in the look file)."""
            return self.elsewhere.over(self.look if look is None else look)

        def value_of(self, key):
            return self.elsewhere.values.get(key) if key in ELSEWHERE else S.shown_value(self.look, key)

        def row_value(self, key):
            """What the row of a setting shows. Askaroo's switch is Off while nobody can say that he is on."""
            value = self.value_of(key)
            return False if value is None and key == ST.Elsewhere.ASKAROO else value

        def work(self, job, done):
            """Run a job that may take seconds beside the window; `done` gets its answer here. Not a daemon: a switch
            pressed just before the window closes is still carried out."""
            def run():
                try:
                    answer = job()
                except Exception as e:          # noqa: BLE001 - no answer is an answer: None
                    detail(e)
                    answer = None
                GLib.idle_add(lambda: (None if self.closed else done(answer), False)[1])
            threading.Thread(target=run, name="appearance-askaroo").start()

        def ask_system(self):
            """Read the dock's file again and ask Askaroo whether he is on (a page with their rows has opened)."""
            self.elsewhere.read_dock()
            if self.askaroo_busy is None:
                self.work(A.askaroo_shown, self.on_askaroo)

        def on_askaroo(self, shown):
            if self.askaroo_busy is None:
                self.elsewhere.heard(shown)
                self.sync_widgets([ST.Elsewhere.ASKAROO])
                self.preview.queue_draw()

        def switch_askaroo(self, on):
            """Hand him the state the switch asks for; the switch rests until he has it or it failed."""
            self.askaroo_busy = on
            self.update_states()

            def done(answer):
                took, shown = answer or (False, None)
                self.askaroo_busy = None
                again = self.elsewhere.take_askaroo()
                self.on_askaroo(on if took else shown)
                if again is not None and again != on:           # an undo while he was still starting
                    self.elsewhere.set(ST.Elsewhere.ASKAROO, again)
                    self.switch_askaroo(self.elsewhere.take_askaroo())
                elif not took:
                    self.trouble("Askaroo could not be %s." % ("shown" if on else "hidden"),
                                 {ST.Elsewhere.ASKAROO: on})
            self.work(lambda: (A.show_askaroo(on), A.askaroo_shown()), done)

        def askaroo_line(self):
            """The line under his switch when it is not simply on or off; "" when it is."""
            if self.askaroo_busy is not None:
                return "Askaroo is starting" if self.askaroo_busy else "Askaroo is closing"
            if ST.Elsewhere.ASKAROO not in self.elsewhere.values:
                return "Checking whether Askaroo is on"
            if self.elsewhere.values[ST.Elsewhere.ASKAROO] is None:
                return "Askaroo is not installed, or he does not answer"
            return ""

        def watch_look_file(self):
            """The panic key, the quick panel and the bar write the look file too. inotify, no timer: the folder is made
            first, because GLib looks for a missing folder again every few seconds. Stopped in on_close."""
            self.monitor = None
            path = L.look_path()
            try:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                self.monitor = Gio.File.new_for_path(path).monitor_file(Gio.FileMonitorFlags.WATCH_MOVES, None)
            except (OSError, GLib.Error) as e:
                detail(e)
                return
            self.monitor.connect("changed", self.on_file_changed)

        def on_file_changed(self, *_a):
            moved = self.from_disk()
            if moved:
                self.show_moved(moved)

        def from_disk(self):
            """Take over what other programs changed in the look file. Returns the keys that moved here."""
            if not ST.readable(L.look_path()):
                return []
            fresh = L.load()
            moved = ST.take_over(self.look, self.disk, fresh, self.session.start)
            self.disk = fresh
            return moved

        def show_moved(self, keys):
            if set(keys) & set(CAMERA_KEYS):
                self.camera = False
            self.follow_scheme()
            self.redraw()
            self.show_values(keys)

        def show_values(self, keys):
            """New values on the page. The wallpaper's type and file and the bar's place decide what other rows offer: a
            new page then."""
            if set(keys) & {"wallpaper.kind", "wallpaper.file", "bar.position"}:
                self.refresh()
            else:
                self.sync_widgets(keys)

        def missing_pages(self):
            """Pages this computer has no use for: they are not in the sidebar, the overview or the search."""
            return () if self.menu_there else (S.MENU_PAGE,)

        # ---------------------------------------------------------------- navigation
        def select_sidebar(self, pid):
            if pid in self.missing_pages():             # asked for by name (`moonmirror open game-menu`)
                self.say(S.MENU_MISSING)
                pid = S.OVERVIEW
            self.split.set_show_content(True)          # in a narrow window: the page, not the list
            sel = self.sidebar.get_selected_row()
            if sel is not None and getattr(sel, "page_id", None) == pid:
                self.on_sidebar(self.sidebar, sel)          # already selected: no signal, so show it here
                return
            i = 0
            row = self.sidebar.get_row_at_index(0)
            while row is not None:
                if getattr(row, "page_id", None) == pid:
                    self.sidebar.select_row(row)
                    return
                i += 1
                row = self.sidebar.get_row_at_index(i)
            self.show_page(pid)

        def on_sidebar(self, _lb, row):
            if row is None:
                return
            if self.search.get_text():
                self.loading = True
                try:
                    self.search.set_text("")
                finally:
                    self.loading = False
            self.results.set_visible(False)
            self.show_page(row.page_id)

        def set_body(self, widget, keep_scroll=False):
            adj = self.scroller.get_vadjustment()
            where = adj.get_value() if keep_scroll else 0
            self.scroller.set_child(Adw.Clamp(maximum_size=760,
                                              child=widget, margin_start=24, margin_end=24,
                                              margin_bottom=24))
            if keep_scroll:
                GLib.idle_add(lambda: (adj.set_value(where), False)[1])

        def show_page(self, pid, keep_scroll=False):
            self.current = pid
            self.clear_page()
            self.camera = False                 # look again (once) if this page has a camera switch
            if not keep_scroll and (pid == S.OVERVIEW or set(ELSEWHERE) & set(S.keys_for(pid))):
                self.ask_system()
            if pid == S.OVERVIEW:
                self.content_page.set_title("Overview")
                body = self.overview_page()
            else:
                spec = S.page(pid)
                self.content_page.set_title(spec.title)
                body = self.settings_page(spec)
            self.set_body(body, keep_scroll)
            self.update_states()

        def clear_page(self):
            self.built, self.live_rows, self.updaters, self.corner_previews = {}, [], [], []

        def refresh(self):
            """Rebuild the page on screen (after undo, a look change or a list edit), keeping its scroll."""
            if self.search.get_text():
                self.on_search(self.search)
            else:
                self.show_page(self.current, keep_scroll=True)

        # ---------------------------------------------------------------- pages
        def vbox(self, spacing=24):
            return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)

        def settings_page(self, spec):
            box = self.vbox()
            if spec.id == "advanced":
                box.append(Gtk.Label(label=S.ADVANCED_NOTE, wrap=True, xalign=0, css_classes=["dim-label"],
                                     margin_top=12))
            if spec.id == "looks":
                box.append(self.looks_gallery())
            for g in spec.groups:
                grp = self.build_group(g)
                if grp is not None:
                    box.append(grp)
            return box

        def build_group(self, g):
            """The widget of one group; None when nothing of it can be shown here."""
            actions = [w for w in map(self.action_row, g.actions) if w is not None]
            if not (actions or g.rows or g.more):
                return None
            if g.collapsed:
                # A closed group (Advanced page): one expander row named after the group.
                grp = Adw.PreferencesGroup()
                target = Adw.ExpanderRow(title=g.title, subtitle=g.description or "",
                                         expanded=("group:" + g.id) in self.expanded)
                target.connect("notify::expanded", self.on_expander, "group:" + g.id)
                grp.add(target)
            else:
                grp = Adw.PreferencesGroup(title=g.title or "", description=g.description or None)
                target = grp
            add = target.add_row if g.collapsed else target.add
            for w in self.notices([r.key for r in g.rows]):
                add(w)
            for w in actions:
                add(w)
            for r in g.rows:
                add(self.build_row(r))
                if r.key in ("gaze.enabled", "privacy.enabled"):
                    add(self.hint_row(r.key.split(".")[0]))
                elif r.key == "wallpaper.file":
                    add(self.moving_off_row())
            if g.id == "tiles":
                add(self.hint_row("tiles"))
            if g.more:
                more = Adw.ExpanderRow(title="More options", expanded=("more:" + g.id) in self.expanded)
                more.connect("notify::expanded", self.on_expander, "more:" + g.id)
                for w in self.notices([r.key for r in g.more], above=[r.key for r in g.rows]):
                    more.add_row(w)
                for r in g.more:
                    more.add_row(self.build_row(r))
                add(more)
            return grp

        def on_expander(self, exp, _p, name):
            (self.expanded.add if exp.get_expanded() else self.expanded.discard)(name)

        def notices(self, keys, above=()):
            """Lines that say why rows among `keys` do nothing now (S.blocked_by), each reason once, with a button for
            the setting that is in the way. Hidden while everything works. above = rows whose reasons stand higher up
            in the same group already."""
            rows = []
            for _slot in range(min(3, len(keys))):
                r = Adw.ActionRow(css_classes=["dim-label"], visible=False)
                b = Gtk.Button(valign=CENTER, visible=False)
                r.add_suffix(b)
                rows.append((r, b, {}))
            for _r, b, way in rows:
                b.connect("clicked", lambda _b, way=way: way.get("out") and self.clear_the_way(*way["out"]))

            def update():
                look, whys = self.shown(), []
                said = [S.blocked_by(look, k) for k in above]
                for key in keys:
                    why = S.blocked_by(look, key)
                    if why and why not in said and why not in [w for w, _k in whys]:
                        whys.append((why, key))
                for i, (r, b, way) in enumerate(rows):
                    why, key = whys[i] if i < len(whys) else ("", None)
                    way["out"] = way_out(look, key) if why else None
                    r.set_title(GLib.markup_escape_text(why))
                    r.set_visible(bool(why))
                    b.set_visible(bool(way["out"]))
                    if way["out"]:
                        b.set_label(way["out"][2])
                        b.set_tooltip_text("%s: %s" % (S.full_label(way["out"][0]), way["out"][2]))
            self.updaters.append(update)
            return [r for r, _b, _way in rows]

        def clear_the_way(self, key, value, _words):
            self.change(key, value)
            self.sync_widgets([key])

        def moving_off_row(self):
            """Under the picture row: a video or moving picture was picked, and Moving wallpaper is off."""
            r = Adw.ActionRow(css_classes=["dim-label"], title="Moving wallpaper is off, so this stands still.")
            b = Gtk.Button(label="Turn on", valign=CENTER, tooltip_text="Turn on Moving wallpaper")
            b.connect("clicked", lambda _b: self.clear_the_way("wallpaper.animate", True, ""))
            r.add_suffix(b)

            def update():
                w = self.look["wallpaper"]
                r.set_visible(w["kind"] in ("video", "gif") and not w["animate"]
                              and not S.blocked_by(self.look, "wallpaper.animate"))
            update()
            self.updaters.append(update)
            return r

        def hint_row(self, kind):
            r = Adw.ActionRow(css_classes=["dim-label"])
            self.live_rows.append((kind, r))
            self.update_hint(kind, r)
            return r

        def camera_check(self):
            """camera_problem() once per page shown or camera setting changed (see change())."""
            if self.camera is False:
                try:
                    self.camera = camera_problem(self.look)
                except Exception:               # a check must never break the window
                    self.camera = None
            return self.camera

        def update_hint(self, kind, r):
            if kind == "wallpaper-name":
                w = self.look["wallpaper"]
                a_file = w["kind"] in ("image", "video", "gif")
                r.set_subtitle(GLib.markup_escape_text(file_subtitle(w["file"]) if a_file else
                                                       S.option_label("wallpaper.kind", w["kind"])))
                return
            if kind in ("gaze", "privacy"):
                text = (gaze_hint if kind == "gaze" else privacy_hint)(self.look, self.camera_check())
            elif kind == "tiles":
                text = S.flat_hint(self.look)
            else:
                text = S.panic_hint(self.look)
            r.set_visible(bool(text))
            r.set_title(GLib.markup_escape_text(text or ""))

        def action_row(self, action):
            if action == "screen-mix":
                r = Adw.ActionRow(title="Ready-made mixes")
                flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=6,
                                   valign=CENTER, column_spacing=4, row_spacing=4)
                buttons = {}
                for name in S.screen_mix_names():
                    buttons[name] = Gtk.Button(label=name)
                    buttons[name].connect("clicked", lambda _b, name=name: self.use_mix(name))
                    flow.append(buttons[name])
                own = Gtk.Label(label=S.OWN_MIX, css_classes=["dim-label"], margin_start=8, valign=CENTER)
                r.add_suffix(own)
                r.add_suffix(flow)

                def update():
                    now = S.current_screen_mix(self.look)
                    for name, b in buttons.items():
                        b.set_css_classes(["suggested-action"] if name == now else [])
                    own.set_visible(now not in buttons)
                    r.set_sensitive(not S.blocked_by(self.look, S.SCREEN_STRENGTHS[0]))
                self.updaters.append(update)
                return r
            if action == "open-look-file":
                r = Adw.ActionRow(title="Open the look file", subtitle=L.look_path())
                b = Gtk.Button(label="Open", valign=CENTER)
                b.connect("clicked", lambda _b: self.open_look_file())
                r.add_suffix(b)
                return r
            if action in S.MENU_ACTIONS:
                return self.menu_button(action)
            raise KeyError(action)

        def menu_button(self, action):
            """A button that asks the game menu for something; None (no button) when the menu is not installed."""
            label, argv = S.MENU_ACTIONS[action]
            if not self.menu_there:
                return None
            r = Adw.PreferencesRow(activatable=False)
            b = Gtk.Button(label=label, halign=Gtk.Align.START, margin_top=8, margin_bottom=8, margin_start=12,
                           margin_end=12)
            b.connect("clicked", lambda _b: self.ask_menu(argv))
            r.set_child(b)
            return r

        def ask_menu(self, argv):
            """Run a word of the menu's command without waiting for it. It ends with 0 only when the menu took the
            request, so every press either opens the menu or says that it could not be opened."""
            def ended(proc, res):
                try:
                    proc.wait_check_finish(res)
                except GLib.Error:
                    self.say(MENU_FAILED, urgent=True)
            try:
                child = Gio.Subprocess.new(list(argv), Gio.SubprocessFlags.STDOUT_SILENCE
                                           | Gio.SubprocessFlags.STDERR_SILENCE)
            except GLib.Error:                          # the program is gone
                self.say(MENU_FAILED, urgent=True)
                return
            child.wait_check_async(None, ended)

        # ---------------------------------------------------------------- overview (layer 1)
        def overview_page(self):
            flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=2,
                               min_children_per_line=1, column_spacing=24, row_spacing=24, homogeneous=False,
                               valign=Gtk.Align.START)
            for card in S.CARDS:
                if card.page not in self.missing_pages():
                    flow.append(self.card(card))
            return flow

        def card(self, card):
            grp = Adw.PreferencesGroup(title=card.title, description=card.subtitle or None, width_request=340)
            links = Gtk.Box(spacing=4)
            for label, pid in card.links:
                b = Gtk.Button(label=label, css_classes=["flat"], tooltip_text="Open %s" % label)
                b.connect("clicked", lambda _b, pid=pid: self.select_sidebar(pid))
                links.append(b)
            grp.set_header_suffix(links)
            keys = []
            for kind, name in card.controls:
                if kind == "key" and name in L.SCHEMA:
                    keys.append(name)
                elif kind == "macro":
                    keys += S.macro_keys(name)
                elif name == "screen-mix":
                    keys.append(S.SCREEN_STRENGTHS[0])
            for w in self.notices(keys):
                grp.add(w)
            for kind, name in card.controls:
                if kind == "key":
                    if name in L.SCHEMA:
                        grp.add(self.build_row(self.named(name)))
                elif kind == "macro":
                    grp.add(self.macro_row(name))
                else:
                    w = self.special(name)
                    if w is not None:
                        grp.add(w)
                    if name == "pick-wallpaper":
                        grp.add(self.moving_off_row())
            return grp

        @staticmethod
        def named(key):
            """A setting's row for a place without its group above it: with its full name."""
            return S.find_row(key)[2]._replace(label=S.full_label(key))

        def macro_row(self, name):
            m = S.MACROS[name]
            r = Adw.ActionRow(title=m.label)
            box, setter = self.segmented([(oid, label) for oid, label, _ in m.options], S.macro_choice(self.look, name),
                                         lambda oid: self.change_many(S.macro_changes(name, oid)))
            r.add_suffix(box)
            keys = S.macro_keys(name)

            def update():
                now = S.macro_choice(self.look, name)
                setter(now)
                by_owner = now is None and any(k in self.own_changes() for k in keys)
                r.set_subtitle("" if now is not None else "Set by you" if by_owner else "Set by the look")
                r.set_sensitive(not all(S.blocked_by(self.look, k) for k in keys))
            self.updaters.append(update)
            return r

        def special(self, name):
            if name == "looks-strip":
                return self.looks_strip()
            if name == "accent":
                return self.accent_row()
            if name == "pick-wallpaper":
                r = Adw.ActionRow(title="Picture")
                b = Gtk.Button(label="Choose…", valign=CENTER)
                b.connect("clicked", lambda _b: self.pick_file("wallpaper.file"))
                r.add_suffix(b)
                self.live_rows.append(("wallpaper-name", r))
                self.update_hint("wallpaper-name", r)
                return r
            if name == "screen-mix":
                names = S.screen_mix_names()
                model = Gtk.StringList.new(names)
                r = Adw.ComboRow(title="Screen effect", model=model)
                own = []                    # holds the "Your own" entry while the effects are no ready-made mix

                def update():
                    now = S.current_screen_mix(self.look)
                    with self.quiet():
                        if now not in names and not own:
                            own.append(now)
                            model.append(now)
                        r.set_selected((names + own).index(now))
                        if now in names and own:
                            own.clear()
                            model.remove(len(names))
                    r.set_sensitive(not S.blocked_by(self.look, S.SCREEN_STRENGTHS[0]))
                update()
                self.updaters.append(update)
                r.connect("notify::selected", lambda w, _p: (not self.loading and w.get_selected() < len(names)
                                                             and self.use_mix(names[w.get_selected()])))
                return r
            if name == "layout":
                return self.layout_row()
            if name == "gaze-hint":
                return self.hint_row("gaze")
            if name == "panic-hint":
                return self.hint_row("panic")
            if name in S.MENU_ACTIONS:
                return self.menu_button(name)
            return None

        def layout_row(self):
            """One click: the bar at the top and the dock, or one bar at the bottom with the open windows
            (layouts.py). Neither button is pressed while the desktop is arranged some other way."""
            r = Adw.ActionRow(title="Layout")
            box, setter = self.segmented([(n, LY.LAYOUT_NAMES[n]) for n in LY.LAYOUTS], None,
                                         lambda n: self.change_many(sorted(LY.layout_changes(self.look, n).items())))
            r.add_suffix(box)

            def update():
                now = LY.layout_now(self.look, self.value_of("dock.enabled"))
                setter(now)
                r.set_subtitle("" if now else "Your own arrangement")
            update()
            self.updaters.append(update)
            return r

        def looks_strip(self):
            r = Adw.PreferencesRow(activatable=False)
            box = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=4,
                              min_children_per_line=1, column_spacing=12, row_spacing=12, margin_top=12,
                              margin_bottom=12, margin_start=12, margin_end=12)
            standard = L.SCHEMA["name"][0]
            looks = sorted(L.list_presets().items(),
                           key=lambda kv: (kv[0] != self.look["name"], kv[0] != standard, kv[0]))
            for name, path in looks[:3]:                        # the look in use, the standard one, then the others
                box.append(self.look_tile(name, path, 96))
            more = Gtk.Button(label="All looks", valign=CENTER, css_classes=["flat"])
            more.connect("clicked", lambda _b: self.select_sidebar("looks"))
            box.append(more)
            r.set_child(box)
            return r

        def own_changes(self):
            """L.own_changes() of the look in use, asked once per update."""
            if self.mine is None:
                self.mine = L.own_changes(self.look)
            return self.mine

        def look_tile(self, name, path, height, own=False):
            look = L.load(path)
            tile = Gtk.Button(css_classes=["flat"])
            inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            frame = Gtk.Box(css_classes=["card"], overflow=Gtk.Overflow.HIDDEN, halign=CENTER)
            pv = Preview(lambda: self.shown(look), height=height, image_source=self.image_source)
            pv.set_hexpand(False)
            pv.set_content_width(int(height * 16 / 9))
            frame.append(pv)
            inner.append(frame)
            title = Gtk.Box(spacing=6, halign=CENTER)
            tick = Gtk.Image(icon_name="object-select-symbolic")
            title.append(tick)
            title.append(Gtk.Label(label=name, ellipsize=Pango.EllipsizeMode.END))
            inner.append(title)
            state = Gtk.Label(css_classes=["caption", "dim-label"])
            inner.append(state)
            tile.set_child(inner)
            tile.connect("clicked", lambda _b: self.use_look(look))

            def update():
                used = name == self.look["name"]
                words = "" if not used else "In use, changed" if self.own_changes() else "In use"
                tick.set_visible(used)
                state.set_label(words)                      # the empty line stays, so all tiles are as high
                tile.set_tooltip_text("%s: %s" % (name, words.lower()) if used else "Use %s" % name)
            update()
            self.updaters.append(update)
            if not own:
                return tile
            cell = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            cell.append(tile)
            bin_ = Gtk.Button(icon_name="user-trash-symbolic", css_classes=["flat"], halign=CENTER,
                              tooltip_text="Delete %s" % name)
            bin_.connect("clicked", lambda _b: self.ask_delete(name))
            cell.append(bin_)
            return cell

        def looks_gallery(self):
            box = self.vbox()
            own = L.own_looks()
            shipped = {n: p for n, p in L.list_presets().items() if n not in own}
            save = Gtk.Button(label="Save as my look", valign=CENTER)
            save.connect("clicked", lambda _b: self.save_mine())
            for gid, title, text in S.LOOK_GROUPS:
                looks = own if gid == "own" else shipped
                if not looks:
                    continue
                grp = Adw.PreferencesGroup(title=title, description=text or None)
                if save is not None:                        # once, beside the first heading
                    grp.set_header_suffix(save)
                    save = None
                flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=4,
                                   min_children_per_line=1, row_spacing=12, column_spacing=12, homogeneous=True)
                for name, path in sorted(looks.items(), key=lambda kv: (kv[0] != self.look["name"], kv[0])):
                    flow.append(self.look_tile(name, path, 108, own=gid == "own"))
                grp.add(flow)
                box.append(grp)
            return box

        def accent_row(self):
            r = Adw.ActionRow(title="Accent")
            box = Gtk.Box(spacing=2, valign=CENTER)
            cur = (self.look["colors"]["accent"] or "").upper()
            colours = S.accent_swatches(self.look)
            for colour, name in zip(colours, numbered([colour_name(c) for c in colours])):
                b = Gtk.Button(css_classes=["flat", "circular"],
                               tooltip_text=name + (" (in use)" if colour == cur else ""))
                b.set_child(Swatch(colour, colour == cur))
                b.connect("clicked", lambda _b, c=colour: self.pick_accent(c))
                box.append(b)
            r.add_suffix(box)
            return r

        def pick_accent(self, colour):
            self.change_many(S.accent_changes(self.look, colour))
            self.refresh()

        # ---------------------------------------------------------------- one row per setting (layer 2)
        def build_row(self, r):
            key = r.key
            control = S.control_for(key, r)
            value = self.row_value(key)
            if value is None:                       # the system cannot say (update_states)
                value = L.get_key(self.look, key)
            builder = getattr(self, "row_" + control, None) or self.row_text
            widget, setter = builder(r, value)
            hint = S.USB_HINTS.get(key, r.hint) if self.usb else r.hint
            if hint:
                if control in ("text", "list", "key", "file", "modules", "multi", "camera"):
                    widget.set_tooltip_text(hint)           # their subtitle shows the value
                else:
                    widget.set_subtitle(GLib.markup_escape_text(hint))
            elif control == "spin" and r.unit == "s":
                widget.set_subtitle("In seconds")
            reset = None
            if key not in L.CAMERA_SWITCHES:
                reset = Gtk.Button(icon_name="edit-undo-symbolic", css_classes=["flat"], valign=CENTER,
                                   tooltip_text="Undo this change")
                reset.connect("clicked", lambda _b: self.revert_key(key))
                widget.add_suffix(reset)
            self.built[key] = (r, widget, setter, reset)
            return widget

        def row_switch(self, r, value):
            w = Adw.SwitchRow(title=r.label, active=bool(value))
            w.connect("notify::active", lambda s, _p: self.change(r.key, s.get_active()))

            def setter(v):
                w.set_active(bool(v))
            return w, setter

        def segmented(self, options, current, on_pick):
            box = Gtk.Box(css_classes=["linked"], valign=CENTER)
            buttons = {}
            first = None
            for value, label in options:
                b = Gtk.ToggleButton(label=label)
                if first is None:
                    first = b
                else:
                    b.set_group(first)
                b.set_active(value == current)
                b.connect("toggled", self.on_segment, value, on_pick)
                box.append(b)
                buttons[value] = b

            def setter(v):
                was = self.loading
                self.loading = True
                try:
                    for val, b in buttons.items():
                        b.set_active(val == v)
                finally:
                    self.loading = was
            return box, setter

        def on_segment(self, button, value, on_pick):
            if self.loading or not button.get_active():
                return
            on_pick(value)

        def row_segmented(self, r, value):
            opts = list(S.options_for(r, self.look))
            if self.narrow() and len(opts) > 2:                 # no room for the buttons beside the name
                return self.row_dropdown(r, value)
            w = Adw.ActionRow(title=r.label)
            box, setter = self.segmented([(o, S.option_label(r.key, o)) for o in opts], value,
                                         lambda v: self.change(r.key, v))
            w.add_suffix(box)
            return w, setter

        def listed(self, r, value, options, words):
            """A list row. options = the values it stores, words(value) = what it shows. A value that is not in the
            list (typed earlier, or set by another program) gets an entry of its own."""
            opts = list(options)
            if value not in opts:
                opts.append(value)
            model = Gtk.StringList.new([words(o) for o in opts])
            w = Adw.ComboRow(title=r.label, model=model)
            w.set_selected(opts.index(value))
            w.connect("notify::selected", lambda c, _p: self.change(r.key, opts[c.get_selected()]))

            def setter(v):
                if v not in opts:
                    opts.append(v)
                    model.append(words(v))
                w.set_selected(opts.index(v))
            return w, setter

        def row_dropdown(self, r, value):
            return self.listed(r, value, S.options_for(r, self.look), lambda v: S.option_label(r.key, v))

        def row_theme(self, r, value):
            folders = S.installed_themes(r.key, current=value)
            names = dict(zip(folders, theme_names(r.key, folders)))
            return self.listed(r, value, folders, lambda v: names.get(v) or readable_name(v))

        def row_camera(self, r, value):
            found = dict(cameras())                 # read once, now; no camera is opened for it
            names = dict(found, auto="Automatic")
            return self.listed(r, value, ["auto"] + list(found), lambda v: names.get(v, "Not connected"))

        def row_slider(self, r, value):
            lo, hi, step, digits = slider_range(r)
            w = Adw.ActionRow(title=r.label)
            adj = Gtk.Adjustment(value=to_display(r, value), lower=lo, upper=hi, step_increment=step,
                                 page_increment=step * 10)
            scale = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=adj, digits=digits,
                              draw_value=False, width_request=140 if self.narrow() else 240, valign=CENTER)
            for mark, _name in r.marks:                 # ticks only; the name shows beside it (format_value)
                scale.add_mark(to_display(r, mark), Gtk.PositionType.BOTTOM, None)
            shown = Gtk.Label(label=format_value(r, value), width_chars=8, xalign=1,
                              css_classes=["dim-label", "numeric"])

            def moved(s):
                v = from_display(r, s.get_value())
                shown.set_label(format_value(r, v))
                self.change(r.key, v)
            scale.connect("value-changed", moved)
            if r.preview == "corner":
                cp = CornerPreview(lambda: self.look)
                self.corner_previews.append(cp)
                w.add_suffix(cp)
            w.add_suffix(scale)
            w.add_suffix(shown)

            def setter(v):
                scale.set_value(to_display(r, v))
                shown.set_label(format_value(r, v))
            return w, setter

        def row_spin(self, r, value):
            lo, hi, step, _digits = slider_range(r)
            w = Adw.SpinRow.new_with_range(lo, hi, step)
            w.set_title(r.label)
            w.set_digits(0)
            w.set_value(value)

            def changed(s, _p):
                v = nearest_allowed(r.key, int(round(s.get_value())))
                if v is not None and v != s.get_value() and not self.loading:
                    self.loading = True
                    try:
                        s.set_value(v)
                    finally:
                        self.loading = False
                if v is not None:
                    self.change(r.key, v)
            w.connect("notify::value", changed)

            def setter(v):
                w.set_value(v)
            return w, setter

        def row_color(self, r, value):
            w = Adw.ActionRow(title=r.label)
            alpha = len(value) == 9
            btn = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog(with_alpha=alpha), valign=CENTER,
                                        tooltip_text=S.full_label(r.key))
            btn.set_rgba(self.rgba(value))
            btn.connect("notify::rgba", lambda b, _p: self.change(r.key, self.to_hex(b.get_rgba(), alpha)))
            w.add_suffix(btn)

            def setter(v):
                btn.set_rgba(self.rgba(v))
            return w, setter

        def row_colors(self, r, value):
            w = Adw.ActionRow(title=r.label)
            box = Gtk.Box(spacing=4, valign=CENTER)
            for i, col in enumerate(value):
                b = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog(),
                                          tooltip_text="Border colour %d: %s" % (i + 1, colour_name(col).lower()))
                b.set_rgba(self.rgba(col))
                b.connect("notify::rgba", lambda bb, _p, i=i: self.on_color_list(r.key, i, bb))
                box.append(b)
            plus = Gtk.Button(icon_name="list-add-symbolic", tooltip_text="Add a colour", css_classes=["flat"],
                              sensitive=len(value) < 6)
            plus.connect("clicked", lambda _b: self.grow_colors(r.key, 1))
            minus = Gtk.Button(icon_name="list-remove-symbolic", tooltip_text="Remove the last colour",
                               css_classes=["flat"], sensitive=len(value) > 1)
            minus.connect("clicked", lambda _b: self.grow_colors(r.key, -1))
            box.append(plus)
            box.append(minus)
            w.add_suffix(box)
            return w, None

        def row_file(self, r, value):
            w = Adw.ActionRow(title=r.label, subtitle=GLib.markup_escape_text(file_subtitle(value)))
            b = Gtk.Button(label="Choose…", valign=CENTER)
            # Handlers never hold their own row (that would keep every rebuilt page alive): the row is
            # updated through its setter in self.built.
            b.connect("clicked", lambda _b: self.pick_file(r.key))
            w.add_suffix(b)
            if L.check_value(r.key, ""):
                clear = Gtk.Button(icon_name="edit-clear-symbolic", valign=CENTER, css_classes=["flat"],
                                   tooltip_text="Use none")
                clear.connect("clicked", lambda _b: self.set_file(r.key, ""))
                w.add_suffix(clear)

            def setter(v):
                w.set_subtitle(GLib.markup_escape_text(file_subtitle(v)))
            return w, setter

        def row_modules(self, r, value):
            locked = locked_items(r.key, self.look)
            names = ", ".join(S.item_label(m) for m in list(value) + locked) or "None"
            exp = Adw.ExpanderRow(title=r.label, subtitle=names, expanded=("list:" + r.key) in self.expanded)
            exp.connect("notify::expanded", self.on_expander, "list:" + r.key)
            for i, item in enumerate(value):
                stays = always_shown(item, self.look)
                line = Adw.ActionRow(title=S.item_label(item), subtitle="Always shown" if stays else "")
                for icon, tip, delta in (("go-up-symbolic", "Move earlier", -1),
                                         ("go-down-symbolic", "Move later", 1)):
                    b = Gtk.Button(icon_name=icon, tooltip_text=tip, css_classes=["flat"], valign=CENTER,
                                   sensitive=0 <= i + delta < len(value))
                    b.connect("clicked", lambda _b, i=i, d=delta: self.set_list(r.key, move_item(
                        L.get_key(self.look, r.key), i, d)))
                    line.add_suffix(b)
                if not stays:                           # taking it away would only put it back at the right
                    rm = Gtk.Button(icon_name="list-remove-symbolic", tooltip_text="Remove", css_classes=["flat"],
                                    valign=CENTER)
                    rm.connect("clicked", lambda _b, item=item: self.set_list(r.key, [
                        m for m in L.get_key(self.look, r.key) if m != item]))
                    line.add_suffix(rm)
                exp.add_row(line)
            for item in locked:
                exp.add_row(Adw.ActionRow(title=S.item_label(item), subtitle="Always shown",
                                          css_classes=["dim-label"]))
            can_add = addable_items(r.key, self.look)
            if can_add:
                add = Adw.ComboRow(title="Add an item",
                                   model=Gtk.StringList.new(["Choose…"] + [S.item_label(m) for m in can_add]))
                add.connect("notify::selected", lambda c, _p: c.get_selected() > 0 and self.set_list(
                    r.key, list(L.get_key(self.look, r.key)) + [can_add[c.get_selected() - 1]]))
                exp.add_row(add)
            return exp, None

        def set_list(self, key, items):
            if self.loading:
                return
            self.change(key, items)
            self.refresh()

        def row_multi(self, r, value):
            options = {"widgets": L.WIDGETS, "drops": L.DROPPABLE}[L.kind_of(r.key)]
            names = ", ".join(S.item_label(v) for v in value) or "None"
            exp = Adw.ExpanderRow(title=r.label, subtitle=names, expanded=("list:" + r.key) in self.expanded)
            exp.connect("notify::expanded", self.on_expander, "list:" + r.key)
            switches = {}
            for opt in options:
                sw = switches[opt] = Adw.SwitchRow(title=S.item_label(opt), active=opt in value)
                sw.connect("notify::active", lambda s, _p, opt=opt: self.toggle_in_list(r.key, opt, s.get_active()))
                exp.add_row(sw)

            def setter(v):
                with self.quiet():
                    for opt, sw in switches.items():
                        sw.set_active(opt in v)
                exp.set_subtitle(", ".join(S.item_label(x) for x in v) or "None")
            return exp, setter

        def toggle_in_list(self, key, opt, on):
            if self.loading:
                return
            cur = list(L.get_key(self.look, key))
            if on and opt not in cur:
                cur.append(opt)
            elif not on and opt in cur:
                cur.remove(opt)
            self.change(key, cur)
            built = self.built.get(key)
            if built and built[2]:
                built[2](cur)

        def row_font(self, r, value):
            w = Adw.ActionRow(title=r.label)
            btn = Gtk.FontDialogButton(dialog=Gtk.FontDialog(), level=Gtk.FontLevel.FAMILY, use_font=True,
                                       valign=CENTER)
            btn.set_font_desc(Pango.FontDescription.from_string(value))

            def picked(b, _p):
                desc = b.get_font_desc()
                family = desc.get_family() if desc is not None else None
                if family:
                    self.change(r.key, family)
            btn.connect("notify::font-desc", picked)
            w.add_suffix(btn)

            def setter(v):
                btn.set_font_desc(Pango.FontDescription.from_string(v))
            return w, setter

        def row_text(self, r, value):
            w = Adw.EntryRow(title=r.label, show_apply_button=True)
            w.set_text(value if isinstance(value, str) else ", ".join(value))
            w.connect("apply", lambda e: self.on_text(r.key, e))

            def setter(v):
                w.set_text(v if isinstance(v, str) else ", ".join(v))
            return w, setter

        row_list = row_text
        row_key = row_text

        # ---------------------------------------------------------------- search
        def on_search(self, entry):
            if self.loading:
                return
            text = entry.get_text().strip()
            if not text:
                self.results.set_visible(False)
                self.show_page(self.current)
                return
            self.clear_page()
            hits = S.search(text, skip_pages=self.missing_pages())
            self.content_page.set_title("Search")
            self.show_results_button(len(hits))
            if not hits:
                body = Adw.StatusPage(icon_name="system-search-symbolic", title="No matching settings",
                                      description="Try another word, such as corners, bar or camera.")
                self.set_body(body)
                return
            box = self.vbox()
            titles = {p.id: p.title for p in S.PAGES}
            groups = {}
            keys = {}
            for h in hits:
                keys.setdefault(h.page, []).append(h.key)
            if set(ELSEWHERE) & {h.key for h in hits}:
                self.ask_system()
            for h in hits:
                if h.page not in groups:
                    groups[h.page] = Adw.PreferencesGroup(title=titles[h.page])
                    go = Gtk.Button(label="Open page", css_classes=["flat"])
                    go.connect("clicked", lambda _b, pid=h.page: self.select_sidebar(pid))
                    groups[h.page].set_header_suffix(go)
                    box.append(groups[h.page])
                    for w in self.notices(keys[h.page]):
                        groups[h.page].add(w)
                groups[h.page].add(self.build_row(self.named(h.key)))
            self.set_body(box)
            self.update_states()

        # ---------------------------------------------------------------- edits
        def change(self, key, value, offer_undo=True):
            """The person changed one setting. False when it was refused (said, and the row shows the old value)."""
            if self.loading:
                return False
            why = self.refusal(key, value)
            if why:
                self.refuse(key, why)
                return False
            old = copy.deepcopy(self.value_of(key))
            if old == value:
                return True
            # The screen effects have no switch: their first slider above 0 turns them on (settings_spec).
            for k, v in S.screen_changes(self.look, key, value) if key in S.SCREEN_STRENGTHS else [(key, value)]:
                self.put(k, v)
            self.after_change()
            if key in ("wallpaper.kind", "bar.position"):       # the other rows then offer something else
                GLib.idle_add(self.fit_width)
            if offer_undo and ST.is_risky(key):
                self.offer_undo(change_words(key, value), lambda: self.put_back({key: old}))
            return True

        def refusal(self, key, value):
            """Why this value cannot be set, in one sentence; None when it can."""
            if not L.check_value(key, value):
                return TYPED_RULE.get(key) or "%s cannot be set to that." % S.full_label(key)
            return R.key_problem(key, value)

        def refuse(self, key, why):
            self.say(why, urgent=True)
            self.sync_widgets([key])                # the row shows what is still set

        def put(self, key, value):
            """Set one value here; after_change() then saves and applies it."""
            if key in ELSEWHERE:
                self.elsewhere.set(key, value)
            else:
                L.set_key(self.look, key, copy.deepcopy(value))
            if key in CAMERA_KEYS:
                self.camera = False                 # switched on or off, or another camera: look again

        def change_many(self, changes):
            if self.loading:
                return
            for key, value in changes:
                why = self.refusal(key, value)
                if why:
                    self.refuse(key, why)
                    return
            for key, value in changes:
                self.put(key, value)
            self.after_change()
            self.sync_widgets([k for k, _ in changes])

        def offer_undo(self, text, undo):
            """One toast with an Undo button at a time (a newer change replaces the older offer)."""
            if self._undo_toast is not None:
                self._undo_toast.dismiss()
            self._undo_toast = self.toast(text, TOAST_SECONDS, False, "Undo")
            self._undo_toast.connect("button-clicked", lambda _t: undo())
            self._undo_toast.connect("dismissed", self.on_toast_gone)
            self.toasts.add_toast(self._undo_toast)

        def on_toast_gone(self, toast):
            if toast is self._undo_toast:
                self._undo_toast = None

        def put_back(self, values):
            for key, value in values.items():
                self.put(key, value)
            self.after_change()
            self.refresh()

        def redraw(self):
            self.preview.queue_draw()
            for cp in self.corner_previews:
                cp.queue_draw()

        def after_change(self):
            self.redraw()
            self.update_states()
            if self.pending:
                GLib.source_remove(self.pending)
            self.pending = GLib.timeout_add(COMMIT_MS, self.commit)

        def update_states(self):
            """Greyed-out rows, undo arrows, the Undo changes button, the hint lines and the marks on the page."""
            self.mine = None
            look = self.shown()
            for key, (r, widget, _setter, reset) in self.built.items():
                active = S.is_active(r, look, self.usb)
                if key in ELSEWHERE:
                    active = active and self.value_of(key) is not None
                    if key == ST.Elsewhere.ASKAROO:
                        active = active and self.askaroo_busy is None
                        widget.set_subtitle(self.askaroo_line() or r.hint)
                widget.set_sensitive(active)
                if r.echo:                          # a second door to a setting: only while it leads somewhere
                    widget.set_visible(active)
                if reset is not None:
                    reset.set_visible(key in self.elsewhere.changed() or self.session.can_revert(key, self.look))
            self.undo_btn.set_sensitive(self.session.has_changes(self.look) or bool(self.elsewhere.changed()))
            for kind, item in self.live_rows:
                self.update_hint(kind, item)
            for update in self.updaters:
                update()

        def sync_widgets(self, keys):
            """Show new values in the rows on screen; rows without a setter rebuild the page."""
            rebuild = False
            with self.quiet():
                for key in keys:
                    built = self.built.get(key)
                    value = self.row_value(key)
                    if built is None or value is None:
                        continue
                    if built[2] is None:
                        rebuild = True
                    else:
                        built[2](value)
            if rebuild:
                self.refresh()
            self.update_states()

        def revert_key(self, key):
            """The small arrow of one row: back to how it was when the window opened."""
            if key in L.CAMERA_SWITCHES:
                return                              # only changed by its own switch
            before = (self.elsewhere.changed().get(key) if key in ELSEWHERE
                      else S.shown_value(self.session.start, key))
            if before is None:
                return
            before = copy.deepcopy(before)
            also = self.picture_and_type(key)
            for k, v in S.screen_changes(self.look, key, before) if key in S.SCREEN_STRENGTHS else [(key, before)]:
                self.put(k, v)
            for k, v in also:
                self.put(k, v)
            self.after_change()
            self.show_values([key])

        def picture_and_type(self, key):
            """[(key, value)] that goes back together with `key`. Picking a wallpaper sets its file and its type
            (set_file), so the arrow of one never leaves the other behind: a still picture is no video."""
            now, start = self.look["wallpaper"], self.session.start["wallpaper"]
            if key == "wallpaper.file" and now["kind"] in FILE_KINDS:
                return [("wallpaper.kind", start["kind"])]
            if (key == "wallpaper.kind" and start["kind"] in FILE_KINDS
                    and S.kind_of_file(now["file"]) != start["kind"]):
                return [("wallpaper.file", start["file"])]
            return []

        def commit(self):
            self.pending = 0
            self.write()
            return GLib.SOURCE_REMOVE

        def write(self, again=False):
            """Hand over every change made here, and only those: the panic key, the quick panel and the bar's one-click
            "camera off" write the same file, and nothing of theirs is undone. True when all of it was taken; else the
            rows show what the system has, and a message says so and can try again. again = apply although nothing is
            left to save."""
            failed = self.elsewhere.write_dock()
            why, half = SAVE_FAILED if failed else "", ""       # half = saved, but not everything took it
            moved = self.from_disk()
            changes = ST.unsaved(self.look, self.disk) if ST.readable(L.look_path()) else L.flat(self.look)
            if changes or again:
                was = self.disk
                try:
                    if changes:
                        self.disk = L.update(changes)
                        self.look = copy.deepcopy(self.disk)
                except (OSError, ValueError) as e:
                    detail(e)
                    self.look = copy.deepcopy(self.disk)
                    failed.update(changes)
                    why = SAVE_FAILED
                else:
                    half = A.try_apply(self.look, game=G.read_state()["active"], was=was)
            self.follow_scheme()
            if self.askaroo_busy is None:               # else done() in switch_askaroo hands it over
                askaroo = self.elsewhere.take_askaroo()
                if askaroo is not None:
                    self.switch_askaroo(askaroo)
            if moved or failed:
                self.show_moved(moved + list(failed))
            if failed and self._undo_toast is not None:
                self._undo_toast.dismiss()                  # there is nothing to undo
            if why or half:
                self.trouble(" ".join(t for t in (why, half) if t), failed, bool(half))
            return not (why or half)

        def trouble(self, why, values, apply_again=False):
            """Say what did not work, with a way to try it again. values = what the person asked for and did not get;
            apply_again = something is saved and has to be applied once more."""
            def again(_t):
                for key, value in values.items():
                    self.put(key, value)
                self.write(again=apply_again)
                self.refresh()
            toast = self.toast(why, TOAST_SECONDS, True, "Try again")
            toast.connect("button-clicked", again)
            self.toasts.add_toast(toast)

        def on_close(self, _win):
            if self.pending:
                GLib.source_remove(self.pending)
                self.pending = 0
                if not self.write():
                    return True                     # stay, so that the message can be read; the next click closes
            self.closed = True
            if self.monitor is not None:
                self.monitor.cancel()
                self.monitor = None
            return False

        def on_undo_all(self, _b):
            camera = self.session.camera_moved(self.look)
            self.look = self.session.undo_all(self.look)
            for key, value in self.elsewhere.changed().items():
                self.elsewhere.set(key, value)
            self.after_change()
            self.refresh()
            self.say("Back to how it was when this window opened" + (
                ". The camera switches stay as they are." if camera else ""))

        @staticmethod
        def rgba(value):
            c = Gdk.RGBA()
            c.parse(value[:7])
            if len(value) == 9:
                c.alpha = int(value[7:9], 16) / 255.0
            return c

        @staticmethod
        def to_hex(rgba, alpha):
            s = "#%02X%02X%02X" % (round(rgba.red * 255), round(rgba.green * 255), round(rgba.blue * 255))
            return s + ("%02X" % round(rgba.alpha * 255) if alpha else "")

        def on_color_list(self, key, i, btn):
            if self.loading:
                return
            cols = list(L.get_key(self.look, key))
            cols[i] = self.to_hex(btn.get_rgba(), False)
            self.change(key, cols)

        def grow_colors(self, key, delta):
            cols = list(L.get_key(self.look, key))
            if delta > 0 and len(cols) < 6:
                cols.append(self.look["colors"]["accent"])
            elif delta < 0 and len(cols) > 1:
                cols.pop()
            self.change(key, cols)
            self.refresh()

        def on_text(self, key, row):
            try:
                value = L.parse_value(key, row.get_text().strip())
            except ValueError as e:
                detail(e)
                self.refuse(key, TYPED_RULE.get(key) or "%s cannot be set to that." % S.full_label(key))
                return
            if self.change(key, value):
                self.sync_widgets([key])            # "super+ctrl+0" is shown the way it is stored

        def set_file(self, key, path):
            if key == "wallpaper.file" and path:
                if os.path.splitext(path)[1].lower() not in L.ASSET_EXT[key]:
                    self.say("This file cannot be used as a wallpaper.", urgent=True)
                    return
                self.change_many([(key, path), ("wallpaper.kind", S.kind_of_file(path))])
                self.refresh()                      # the type and fit rows go by the file
            elif key == "wallpaper.shader_file" and path:
                self.change_many([(key, path), ("wallpaper.kind", "shader")])       # picked to be seen
            elif self.change(key, path):
                self.sync_widgets([key])

        def pick_file(self, key):
            dlg = Gtk.FileDialog(title=S.full_label(key))
            store = Gio.ListStore.new(Gtk.FileFilter)
            for name, endings in file_filters(key):
                filt = Gtk.FileFilter(name=name)
                for ext in endings:
                    filt.add_suffix(ext[1:])        # any capitals
                store.append(filt)
            dlg.set_filters(store)

            def done(d, res):
                try:
                    f = d.open_finish(res)
                except GLib.Error:
                    return
                path = f.get_path()
                if path:
                    self.set_file(key, path)
            dlg.open(self, None, done)

        def use_mix(self, name):
            from . import cli
            before = copy.deepcopy(self.look["screen_fx"])
            cli.set_screen_mix(self.look, name)
            if self.look["screen_fx"] == before:
                return
            self.after_change()
            self.refresh()
            self.offer_undo("Screen effect: %s" % name, lambda: self.put_back({"screen_fx": before}))

        def on_game_toggle(self, btn):
            """Only the small picture: the real game mode belongs to games, Super+G and the quick panel."""
            self.game_preview = btn.get_active()
            if self.game_preview:
                self.say("The small picture shows game mode. Your desktop stays as it is.")
            self.preview.queue_draw()

        def image_source(self, cr, path, x, y, w, h):
            """The wallpaper picture, cover-fitted. Pictures are read once at 480x270 (about 0.4 MB each) and
            kept while the window is open; at most IMAGE_CACHE of them (the look tiles share them)."""
            from gi.repository import GdkPixbuf
            if path not in self.images:
                if len(self.images) >= IMAGE_CACHE:
                    self.images.pop(next(iter(self.images)))
                try:
                    self.images[path] = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, 480, 270, True)
                except GLib.Error:
                    self.images[path] = None
            pb = self.images[path]
            if pb is None or not hasattr(Gdk, "cairo_set_source_pixbuf"):
                return False
            k = max(w / float(pb.get_width()), h / float(pb.get_height()))
            cr.translate(x + (w - pb.get_width() * k) / 2.0, y + (h - pb.get_height() * k) / 2.0)
            cr.scale(k, k)
            Gdk.cairo_set_source_pixbuf(cr, pb, 0, 0)
            return True

        def open_look_file(self):
            try:
                Gio.AppInfo.launch_default_for_uri(Gio.File.new_for_path(L.look_path()).get_uri(), None)
            except GLib.Error as e:
                detail(e)
                self.say("The look file could not be opened", urgent=True)

        # ---------------------------------------------------------------- looks
        def use_look(self, look):
            """Put a look on. What the person changed in the look of now, and this one would replace, is asked first;
            so is a look of now that is saved nowhere, because nothing could bring it back later."""
            new = L.merge_preset(look, self.look)          # the owner's own settings (and the camera) stay
            if not self.look_is_saved() and any(k != "name" for k in ST.unsaved(new, self.look)):
                def unsaved(rid):
                    if rid == "look":
                        self.put_on(L.merge_preset(look, self.look))
                    elif rid == "save":
                        self.save_mine(then=lambda: self.use_look(look))
                self.ask("Save the look you have now?",
                         "%s replaces the look you have now, which is not saved." % look["name"],
                         (("look", "Use the look", PLAIN), ("save", "Save it first", SUGGESTED)),
                         unsaved, default="save")
                return
            mine = [k for k in L.own_changes(self.look) if L.get_key(new, k) != L.get_key(self.look, k)]
            if not mine:
                self.put_on(new)
                return

            def answered(rid):
                if rid == "keep":
                    self.put_on(L.merge_preset(look, self.look, keep=mine))
                elif rid == "look":
                    self.put_on(L.merge_preset(look, self.look))
            hidden = S.kept_but_hidden(L.merge_preset(look, self.look, keep=mine), self.look, mine)
            self.ask("Keep your changes?", " ".join(t for t in (keep_question(look["name"], mine), hidden) if t),
                     (("look", "Use the look's", PLAIN), ("keep", "Keep mine", SUGGESTED)), answered, default="keep")

        def look_is_saved(self):
            """Is there a look with the name of the one in use? Not after it was deleted, or when only its name was
            ever typed. L.own_changes() then has nothing to compare with and says {}."""
            return L.free_look_name(self.look["name"]) != self.look["name"].strip()

        def put_on(self, new, words=None):
            before, self.look = self.look, new
            undo = ST.unsaved(before, new)                 # the values from before, for the keys that moved
            if not undo:
                self.say("%s is on already" % new["name"])
                return
            self.after_change()
            self.refresh()
            self.offer_undo(words or "%s is on" % new["name"], lambda: self.put_back(undo))

        def save_mine(self, name=None, then=None):
            """Ask for a name and save the look of now as an own look. The dialog itself says when a name cannot be
            used, so nothing typed is lost. then = what to do once it is saved."""
            entry = Gtk.Entry(text=name or L.free_look_name(self.look["name"]), max_length=48,
                              activates_default=True, placeholder_text="Name")
            handlers = []

            def answered(rid):
                entry.disconnect(handlers.pop())
                if rid == "save":
                    self.save_as(entry.get_text().strip(), then)
            dlg = self.ask("Save as my look", SAVE_BODY, (("save", "Save", SUGGESTED),), answered, default="save",
                           extra=entry)

            def check(*_a):
                problem = self.name_problem(entry.get_text().strip())
                dlg.set_body(problem or SAVE_BODY)
                dlg.set_response_enabled("save", not problem)
            handlers.append(entry.connect("changed", check))
            check()

        @staticmethod
        def own_name(name):
            """The own look that has this name, capitals ignored, or None."""
            return {n.casefold(): n for n in L.own_looks()}.get(name.casefold())

        def name_problem(self, name):
            if not L.check_value("name", name):
                return L.NAME_RULE + "."
            if not self.own_name(name) and L.free_look_name(name) != name:
                return NAME_TAKEN                   # a ready-made look has it
            return ""

        def save_as(self, name, then=None):
            taken = self.own_name(name)
            if not taken:
                self.store_look(name, then=then)
                return

            def answered(rid):
                if rid == "replace":
                    self.store_look(taken, replace=True, then=then)
                elif rid == "other":
                    self.save_mine(L.free_look_name(name), then)
            self.ask("Replace %s?" % taken, "You already have a look with that name. Replacing it cannot be undone.",
                     (("other", "Use another name", PLAIN), ("replace", "Replace", DANGER)), answered, default="other")

        def store_look(self, name, replace=False, then=None):
            try:
                L.save_own(self.look, name, replace=replace)
            except (OSError, ValueError) as e:              # FileExistsError too: taken since the question
                detail(e)
                self.say(NAME_TAKEN if isinstance(e, FileExistsError) else "The look could not be saved.", urgent=True)
                return
            self.put("name", name)                          # the look in use is this one now
            self.after_change()
            self.refresh()
            self.say("Saved as %s" % name)
            if then is not None:
                then()

        def ask_delete(self, name):
            used = name == self.look["name"]
            self.ask("Delete %s?" % name, "This cannot be undone." + (
                " Your desktop keeps looking the way it does now." if used else ""),
                (("delete", "Delete", DANGER),), lambda rid: rid == "delete" and self.delete_look(name))

        def delete_look(self, name):
            gone = L.delete_own(name)
            self.refresh()
            if gone:
                self.say("%s is deleted" % name)
            else:
                self.say("%s could not be deleted" % name, urgent=True)

        def do_export(self):
            dlg = Gtk.FileDialog(title="Export this look", initial_name=L.slug(self.look["name"]) + ".yutulook")

            def done(d, res):
                try:
                    path = d.save_finish(res).get_path()
                    L.export_look(self.look, path)
                    self.say("Exported as %s" % os.path.basename(path))
                except GLib.Error:
                    return
                except (OSError, ValueError) as e:
                    detail(e)
                    self.say("The look could not be saved there" if isinstance(e, OSError) else
                             "A picture, video or sound of this look is too large to export", urgent=True)
            dlg.save(self, None, done)

        def do_import(self):
            dlg = Gtk.FileDialog(title="Import a look")
            filt = Gtk.FileFilter(name="Looks")
            filt.add_pattern("*.yutulook")
            filt.add_pattern("*.json")
            store = Gio.ListStore.new(Gtk.FileFilter)
            store.append(filt)
            dlg.set_filters(store)

            def done(d, res):
                try:
                    notes = []
                    _name, look = L.import_look(d.open_finish(res).get_path(), notes=notes)
                except GLib.Error:
                    return
                except (OSError, ValueError, KeyError) as e:
                    detail(e)
                    self.say("This file could not be read" if isinstance(e, OSError) else
                             "This file is not a look, or it is damaged", urgent=True)
                    return
                self.tell_notes(notes, "import")
                self.refresh()                      # it is among "Your looks" now, whatever is answered next
                self.use_look(look)
            dlg.open(self, None, done)

        def ask_reset_all(self):
            self.ask("Reset to the standard look?",
                     "Colours, wallpaper, bar, windows and effects go back to %s. The dock, sounds, text size, "
                     "Askaroo, game, camera and privacy settings stay as you set them, and so do your saved looks."
                     % L.SCHEMA["name"][0], (("reset", "Reset", DANGER),),
                     lambda rid: rid == "reset" and self.reset_all())

        def reset_all(self):
            """The standard look, put on the normal way: saved and applied at once, and Undo brings the old one back."""
            self.put_on(L.merge_preset(L.defaults(), self.look), "Back to the standard look")
            if self.pending:
                GLib.source_remove(self.pending)
                self.commit()

    class App(Adw.Application):
        # HANDLES_COMMAND_LINE: a second `moonmirror open SECTION` while the window is open hands its
        # SECTION to this (first) process, which then shows that page. With plain activation the
        # running window only came to the front and stayed on its old page (seen in the VM, build #9).
        def __init__(self, section=None):
            super().__init__(application_id="org.yutu.MoonMirror",
                             flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
            self.section = section

        def open_section(self, section):
            win = self.props.active_window
            if win is None:
                win = Window(self, section)
            elif section:
                win.select_sidebar(S.page_for_section(section))
            win.present()

        def do_command_line(self, cmdline):
            self.open_section(section_from_args(cmdline.get_arguments()))
            return 0

        def do_activate(self):
            self.open_section(self.section)

    return App, Window, Preview


def section_from_args(argv):
    """argv as GApplication passes it ([program, SECTION?]) -> SECTION or None."""
    rest = [a for a in list(argv or [])[1:] if a and not a.startswith("-")]
    return rest[0] if rest else None


def main(section=None):
    App = _classes()[0]
    return App(section).run([sys.argv[0]] + ([section] if section else []))
