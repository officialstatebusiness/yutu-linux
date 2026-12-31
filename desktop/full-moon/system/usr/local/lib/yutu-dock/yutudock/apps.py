"""Menu entries, the pinned list, window-to-app matching and search. Pure Python (no GTK), so the tests run anywhere.

Menu entries are the freedesktop .desktop files in $XDG_DATA_HOME/applications and each $XDG_DATA_DIRS/applications
(first folder wins for the same id, as the spec says). The grid shows an entry when it is a normal application:
not Hidden, not NoDisplay, allowed on this desktop (OnlyShowIn / NotShowIn), its TryExec program exists, and it is
not a terminal-only tool (Terminal=true): every icon the owner sees must open a real window.
"""

import json
import os
import re
import shutil
import sys

DESKTOP_NAMES = ("Hyprland", "Yutu")
# The dock out of the box, after the app grid button (only the ones that are installed are shown): web, files,
# games (the game library, then Game stores to add more stores), settings, notes, pictures. No terminal: Yutu's
# owner games and does not type commands; Terminal stays in the app grid. These are only the defaults for a
# dock.json that does not exist yet: a saved pinned list (right-click > Keep in dock / Remove from dock) is never
# replaced, so an owner who kept Terminal keeps it.
DEFAULT_PINNED = ["org.yutu.WebBrowser", "org.gnome.Nautilus", "steam", "org.yutu.GameStores", "org.yutu.MoonMirror",
                  "org.gnome.TextEditor", "org.gnome.Loupe"]
# Yutu's own "Web browser" entry (our neutral icon, plain name; coordinator's decision of 20 Dec 2026: what we pin
# shows our icon and "Web browser"; what the system lists from installed apps may keep what it reports). It opens the
# person's default browser (`yutu-dock web`). That browser's own entry is folded into it (fold_browser): left out of
# the grid, a saved pin of it shows as this one, and its windows light up this button, so there is one browser
# button, not two. Every other browser keeps its own entry. FALLBACK_BROWSER: the one Yutu installs, used when no
# default is set (the shipped ~/.config/mimeapps.list sets it).
WEB_ID = "org.yutu.WebBrowser"
FALLBACK_BROWSER = "firefox"
WEB_MIME = ("x-scheme-handler/https", "x-scheme-handler/http", "text/html")
# Window classes that do not match their menu entry's id, and the entry they belong to (used only when that
# entry is installed). The typing-languages settings window names itself after its program, not after the entry
# Yutu shows; the game library's helper windows use the helper's name.
WINDOW_CLASS_ALIASES = {"org.fcitx.fcitx5-config-qt": "fcitx5-configtool", "fcitx5-config-qt": "fcitx5-configtool",
                        "steamwebhelper": "steam", "foot": "kitty"}
# Windows that share a class with another app and are told apart by their fixed title: AI Code opens a terminal
# window titled "Yutu AI" (yutu-ai --window). kitty, Yutu's terminal, keeps a --title whatever runs inside; foot
# and alacritty let the program inside rename the window, so there the rule can miss and the window shows as
# Terminal (a --class/--app-id of its own in yutu-ai would fix that; see the build #13 notes).
TERMINAL_CLASSES = frozenset(("kitty", "foot", "alacritty"))
WINDOW_TITLE_RULES = {"yutu ai": "org.yutu.AiCode"}
# Helper and test tools that packages bring along but that are not everyday apps (seen in the build #11 grid):
# kept out of the grid and the dock so it stays calm. They still run from their own places. The typing-languages
# settings ("Typing Languages", tea/applications) are everyday and stay in the grid; their two helper tools do not.
HIDDEN = frozenset(("kbd-layout-viewer5", "lstopo", "org.fcitx.fcitx5-migrator", "qt5ct", "qt6ct", "qv4l2",
                    "qvidcap", "stoken-gui", "stoken-gui-small", "xgps", "xgpsspeed", "avahi-discover",
                    "bssh", "bvnc", "nm-connection-editor", "cmake-gui", "electron", "htop", "nvtop", "vim",
                    "org.gnome.Settings"))
DEFAULT_ICON_SIZE = 56
MIN_ICON, MAX_ICON = 32, 96
MAX_PINNED = 24
# A desktop id that may go into a command line (gtk-launch ID) and into a Lua string: no quotes, spaces, slashes.
SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,127}$")

DEFAULT_COLORS = {"background": "#F3F8FD", "surface": "#DCEBFA", "text": "#16283C", "muted": "#4C6178",
                  "accent": "#3A8AC7", "accent2": "#2B6FAB", "accent3": "#39739F", "urgent": "#B23A33"}
_HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")


# ---------------------------------------------------------------- places

def config_home(environ=None):
    env = os.environ if environ is None else environ
    return env.get("XDG_CONFIG_HOME") or os.path.join(env.get("HOME", "/"), ".config")


def data_home(environ=None):
    env = os.environ if environ is None else environ
    return env.get("XDG_DATA_HOME") or os.path.join(env.get("HOME", "/"), ".local", "share")


def export_dirs(environ=None):
    """Where sandboxed apps export their menu entries and icons: this person's folder, then the computer's."""
    return [os.path.join(data_home(environ), "flatpak", "exports", "share"), "/var/lib/flatpak/exports/share"]


def app_dirs(environ=None):
    """Every folder of menu entries, first one wins. The two export folders come last, and are there even when
    XDG_DATA_DIRS does not name them (it only does in a session that was started after the sandbox tool came)."""
    env = os.environ if environ is None else environ
    dirs = [data_home(env)] + [d for d in (env.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":") if d]
    dirs += export_dirs(env)
    out = []
    for d in dirs:
        p = os.path.join(d, "applications")
        if p not in out:
            out.append(p)
    return out


def dock_config_path(environ=None):
    return os.path.join(config_home(environ), "yutu", "dock.json")


def look_path(environ=None):
    return os.path.join(config_home(environ), "yutu", "look.json")


def state_path(environ=None):
    env = os.environ if environ is None else environ
    base = env.get("XDG_STATE_HOME") or os.path.join(env.get("HOME", "/"), ".local", "state")
    return os.path.join(base, "yutu-dock", "state.json")


# ---------------------------------------------------------------- .desktop files

def _unescape(v):
    return v.replace("\\s", " ").replace("\\n", "\n").replace("\\t", "\t").replace("\\r", "").replace("\\\\", "\\")


def _list(v):
    return [x.strip() for x in re.split(r"(?<!\\);", v or "") if x.strip()]


def parse_desktop(text):
    """The [Desktop Entry] group of a .desktop file -> {key: value} (unlocalised keys, plus Name[xx] kept as is)."""
    out, in_group = {}, False
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("["):
            in_group = line == "[Desktop Entry]"
            continue
        if not in_group or "=" not in line:
            continue
        k, _, v = line.partition("=")
        k = k.strip()
        if k not in out:
            out[k] = _unescape(v.strip())
    return out


def _truthy(v):
    return (v or "").strip().lower() == "true"


class App:
    __slots__ = ("id", "name", "generic", "comment", "keywords", "icon", "exec", "terminal", "nodisplay", "hidden",
                 "wmclass", "categories", "only", "not_in", "tryexec", "path", "type", "folded_into")

    def __init__(self, app_id, entry, path=""):
        self.id = app_id
        self.name = entry.get("Name", app_id)
        self.generic = entry.get("GenericName", "")
        self.comment = entry.get("Comment", "")
        self.keywords = _list(entry.get("Keywords", ""))
        self.icon = entry.get("Icon", "")
        self.exec = entry.get("Exec", "")
        self.terminal = _truthy(entry.get("Terminal"))
        self.nodisplay = _truthy(entry.get("NoDisplay"))
        self.hidden = _truthy(entry.get("Hidden"))
        self.wmclass = entry.get("StartupWMClass", "")
        self.categories = _list(entry.get("Categories", ""))
        self.only = _list(entry.get("OnlyShowIn", ""))
        self.not_in = _list(entry.get("NotShowIn", ""))
        self.tryexec = entry.get("TryExec", "")
        self.type = entry.get("Type", "Application")
        self.path = path
        self.folded_into = ""          # set by fold_browser(): the id of the entry that stands for this one

    def __repr__(self):
        return "App(%r)" % self.id


def desktop_id(root, path):
    """applications/foo/bar.desktop -> "foo-bar" (spec: subfolders join with "-"), without ".desktop"."""
    rel = os.path.relpath(path, root)
    return rel[:-len(".desktop")].replace(os.sep, "-")


def scan(environ=None, dirs=None):
    """{desktop id: App} from every applications folder; the first folder that has an id wins."""
    apps = {}
    for root in (dirs if dirs is not None else app_dirs(environ)):
        if not os.path.isdir(root):
            continue
        for folder, _subdirs, files in os.walk(root):
            for f in sorted(files):
                if not f.endswith(".desktop"):
                    continue
                path = os.path.join(folder, f)
                app_id = desktop_id(root, path)
                if app_id in apps:
                    continue
                try:
                    with open(path, encoding="utf-8", errors="replace") as fh:
                        entry = parse_desktop(fh.read())
                except OSError:
                    continue
                if entry:
                    apps[app_id] = App(app_id, entry, path)
    fold_browser(apps, environ)
    return apps


# ---------------------------------------------------------------- the default web browser

def mimeapps_files(environ=None):
    """The mimeapps.list files, most important first (freedesktop "Association between MIME types and
    applications": config home, config dirs, then data home and data dirs' applications folders; each with the
    desktop-specific "<desktop>-mimeapps.list" before the plain one)."""
    env = os.environ if environ is None else environ
    desktops = [d.strip().lower() for d in (env.get("XDG_CURRENT_DESKTOP") or "").split(":") if d.strip()]
    folders = [config_home(env)] + [d for d in (env.get("XDG_CONFIG_DIRS") or "/etc/xdg").split(":") if d]
    folders += app_dirs(env)
    out = []
    for folder in folders:
        for name in ["%s-mimeapps.list" % d for d in desktops] + ["mimeapps.list"]:
            path = os.path.join(folder, name)
            if path not in out:
                out.append(path)
    return out


def default_browsers(environ=None):
    """Desktop ids (without ".desktop") set as the default for web links, best first; [] when none is set."""
    out = []
    for path in mimeapps_files(environ):
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError:
            continue
        group = ""
        for raw in text.splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("["):
                group = line
                continue
            if group != "[Default Applications]" or "=" not in line:
                continue
            k, _, v = line.partition("=")
            if k.strip() not in WEB_MIME:
                continue
            for d in _list(v):
                d = d[:-len(".desktop")] if d.endswith(".desktop") else d
                if d and d != WEB_ID and SAFE_ID.match(d) and d not in out:
                    out.append(d)
    return out


def pick_browser(installed, environ=None):
    """The browser `yutu-dock web` opens: the first default that is installed (installed(id) -> bool), else the
    one Yutu ships, else None."""
    for d in default_browsers(environ) + [FALLBACK_BROWSER]:
        if installed(d):
            return d
    return None


def fold_browser(apps, environ=None):
    """Fold the default browser's own entry into Yutu's "Web browser" entry (see WEB_ID). Only while our entry is
    there and not hidden; returns the folded id or None."""
    web = apps.get(WEB_ID)
    if web is None or web.hidden or web.nodisplay:
        return None
    target = pick_browser(lambda d: d in apps and d != WEB_ID, environ)
    if target is None:
        return None
    folded = apps[target]
    folded.folded_into = WEB_ID
    # The folded entry is left out of the grid, so its own words must still find our button: a person who types
    # the browser's name gets "Web browser". Matched only (score() below), never shown; the words are whatever
    # the installed entry reports at run time.
    web.keywords = list(web.keywords) + [w for w in [folded.name, folded.generic, folded.id] + list(folded.keywords)
                                         if w and w not in web.keywords]
    return target


def _on_path(prog, which):
    if not prog:
        return True
    if os.path.isabs(prog):
        return os.access(prog, os.X_OK)
    return which(prog) is not None


def shown(app, which=shutil.which, desktops=DESKTOP_NAMES):
    """True when the grid and the dock may show this entry (see the module text)."""
    if app.id in HIDDEN or app.folded_into:
        return False
    if app.type != "Application" or app.hidden or app.nodisplay or app.terminal or not app.exec:
        return False
    if app.only and not any(d in app.only for d in desktops):
        return False
    if any(d in app.not_in for d in desktops):
        return False
    return _on_path(app.tryexec, which)


# The menu categories that make an entry an everyday app even when it also names System (a file manager, "Save a
# report"). Programming tools and terminals are tools whatever else they name.
EVERYDAY_CATEGORIES = frozenset(("AudioVideo", "Audio", "Video", "Education", "Game", "Graphics", "Network", "Office",
                                 "Science", "Settings", "Utility", "FileManager"))


def is_tool(app):
    """True for developer tools, terminals and system tools, by the entry's own categories."""
    cats = set(app.categories)
    if cats & {"Development", "TerminalEmulator"}:
        return True
    return "System" in cats and not cats & EVERYDAY_CATEGORIES


def grid_apps(apps, which=shutil.which):
    """Every app the grid shows: everyday apps first, then the tools (is_tool), each A to Z by name."""
    return sorted((a for a in apps.values() if shown(a, which)),
                  key=lambda a: (is_tool(a), a.name.casefold(), a.id))


def tile_tip(app):
    """A grid tile's tooltip: the full name (the tile may have to shorten it), then what the app is, when it says."""
    about = next((t for t in (app.generic.strip(), app.comment.strip()) if t and t != app.name), "")
    return app.name + ("\n" + about if about else "")


# ---------------------------------------------------------------- the quick settings panel's pages, for the search

PANEL_COMMAND = "yutu-quick"


class PanelPage(App):
    """A page of the quick settings panel (desktop/quick-moon) as a search result. It is no menu entry: it is not in
    scan() or grid_apps(), and its id is not a SAFE_ID, so it can be neither pinned nor added to the game menu."""
    __slots__ = ("section", "more_icons")

    def __init__(self, section, name, comment, words, icon, more_icons=()):
        super().__init__("panel:" + section, {"Name": name, "Comment": comment, "Keywords": words, "Icon": icon})
        self.section = section
        self.more_icons = tuple(more_icons)


def panel_pages(which=shutil.which):
    """The pages the app grid's search can open, or [] when the panel is not installed. Shown only for a search."""
    if which(PANEL_COMMAND) is None:
        return []
    return [
        PanelPage("wifi", "Wi-Fi", "Networks near you",
                  "settings;wifi;wi fi;internet;network;wireless;", "network-wireless-symbolic"),
        PanelPage("bluetooth", "Bluetooth", "Headphones, mice and other wireless devices",
                  "settings;headphones;devices;pair;wireless;", "bluetooth-active-symbolic", ("bluetooth-symbolic",)),
        PanelPage("sound", "Sound", "Volume, speakers and microphone",
                  "settings;volume;audio;speakers;microphone;mute;louder;", "audio-volume-high-symbolic"),
        PanelPage("display", "Display", "Brightness, text size and colours",
                  "settings;brightness;screen;monitor;brighter;dim;", "video-display-symbolic"),
        PanelPage("session", "Power options", "Shut down, restart, sleep, lock or log out",
                  "shutdown;shut down;turn off;switch off;restart;reboot;sleep;suspend;lock;log out;logout;sign out;",
                  "system-shutdown-symbolic"),
        PanelPage("power", "Power mode", "Battery and power mode",
                  "settings;battery;energy;saver;performance;", "power-profile-balanced-symbolic",
                  ("battery-symbolic",)),
        PanelPage("notifications", "Notifications", "Notices and do not disturb",
                  "settings;notices;messages;do not disturb;quiet;silence;",
                  "preferences-system-notifications-symbolic"),
    ]


def panel_argv(page):
    return [PANEL_COMMAND, "panel", "open", page.section]


def empty_text(query, pages=()):
    """What the grid says when nothing matches, with a next step that works."""
    text = 'No app matches "%s".' % query
    if pages:
        return text + ' Try another word, or type "settings" for Wi-Fi, sound, display and more.'
    return text + " Try another word, or empty the search field to see every app."


# ---------------------------------------------------------------- search

def _words(text):
    return [w for w in re.split(r"[^0-9a-z\u00c0-\uffff]+", text.casefold()) if w]


def _subsequence(q, text):
    i = 0
    for ch in text:
        if i < len(q) and ch == q[i]:
            i += 1
    return i == len(q)


def score(app, query):
    """How well `query` matches an app: 0 = not at all, higher = better."""
    q = query.strip().casefold()
    if not q:
        return 1
    name = app.name.casefold()
    if name == q:
        return 100
    if name.startswith(q):
        return 90
    if any(w.startswith(q) for w in _words(app.name)):
        return 80
    if q in name:
        return 70
    extra = " ".join([app.generic, " ".join(app.keywords), app.id]).casefold()
    if any(w.startswith(q) for w in _words(extra)):
        return 60
    if q in extra or q in app.comment.casefold():
        return 50
    if len(q) >= 2 and _subsequence(q, name):
        return 30
    return 0


def search(apps_list, query):
    """The apps that match, best first (ties keep the order of the list)."""
    scored = [(score(a, query), i, a) for i, a in enumerate(apps_list)]
    return [a for s, _i, a in sorted((t for t in scored if t[0] > 0), key=lambda t: (-t[0], t[1]))]


# ---------------------------------------------------------------- window -> app

def _norm(s):
    return (s or "").strip().casefold()


def class_index(apps):
    """{lower-case window class guess: desktop id}. Stronger keys are added last so they win."""
    idx = {}
    for a in apps.values():
        last = a.id.rsplit(".", 1)[-1]
        idx.setdefault(_norm(last), a.id)
    for a in apps.values():
        exe = os.path.basename((a.exec.split() or [""])[0]) if a.exec else ""
        if exe and exe not in ("env", "sh", "bash", "flatpak", "gtk-launch"):
            idx.setdefault(_norm(exe), a.id)
    for a in apps.values():
        idx[_norm(a.id)] = a.id
    for a in apps.values():
        if a.wmclass:
            idx[_norm(a.wmclass)] = a.id
    for cls, target in WINDOW_CLASS_ALIASES.items():
        if target in apps:
            idx[_norm(cls)] = target
    for key, target in list(idx.items()):
        if apps[target].folded_into:                 # the default browser's windows light up "Web browser"
            idx[key] = apps[target].folded_into
    return idx


def app_for_window(window_class, title, index, apps):
    """The desktop id a window belongs to: a title rule first (a terminal window that is really another app's,
    see WINDOW_TITLE_RULES), else app_for_class()."""
    if _norm(window_class) in TERMINAL_CLASSES:
        target = WINDOW_TITLE_RULES.get(_norm(" ".join((title or "").split())))
        if target and target in apps:
            return target
    return app_for_class(window_class, index)


def app_for_class(window_class, index):
    c = _norm(window_class)
    if not c:
        return None
    if c in index:
        return index[c]
    # A second window of an app often has the app's id plus one more part ("org.yutu.askaroo.welcome"): it
    # belongs to that app. Shorter dotted prefixes are tried first-longest, never below two parts.
    parts = c.split(".")
    for n in range(len(parts) - 1, 1, -1):
        hit = index.get(".".join(parts[:n]))
        if hit is not None:
            return hit
    last = parts[-1]
    return index.get(last)


# Generic icons from the icon theme for a window or entry with no picture of its own, best first.
GENERIC_ICONS = ("application-x-executable", "application-default-icon", "applications-other", "system-run")
MAX_TITLE = 32


def window_name(window_class, title=""):
    """A readable name for a window with no menu entry: its title when short, else the last part of its id,
    capitalised ("org.example.Tool.welcome" -> "Welcome"), never the raw id."""
    t = " ".join((title or "").split())
    if t and len(t) <= MAX_TITLE:
        return t
    parts = [p for p in re.split(r"[.\-_/\s]+", (window_class or "").strip()) if p]
    words = [p for p in parts if any(ch.isalpha() for ch in p)]     # "game_app_42" -> "App", not "42"
    if words:
        last = words[-1]
        return last[:1].upper() + last[1:]
    if t:
        return t[:MAX_TITLE - 1].rstrip() + "\u2026"
    return "Window"


def window_icons(window_class):
    """Icon names to try for a window with no menu entry: its class, the class's last part, then generic ones."""
    c = _norm(window_class)
    out = []
    for name in (c, c.rsplit(".", 1)[-1] if c else ""):
        if name and name not in out:
            out.append(name)
    return out + list(GENERIC_ICONS)


# ---------------------------------------------------------------- settings

def _clamp_size(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return DEFAULT_ICON_SIZE
    return int(max(MIN_ICON, min(MAX_ICON, v)))


def load_config(environ=None):
    """~/.config/yutu/dock.json -> {"enabled", "pinned", "icon_size", "hint_shown"}; bad or missing keys = defaults."""
    out = {"enabled": True, "pinned": list(DEFAULT_PINNED), "icon_size": DEFAULT_ICON_SIZE}
    try:
        with open(dock_config_path(environ), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return out
    if not isinstance(data, dict):
        return out
    if isinstance(data.get("enabled"), bool):
        out["enabled"] = data["enabled"]
    pinned = data.get("pinned")
    if isinstance(pinned, list):
        seen = []
        for p in pinned:
            if isinstance(p, str) and SAFE_ID.match(p) and p not in seen:
                seen.append(p)
        out["pinned"] = seen[:MAX_PINNED]
    if "icon_size" in data:
        out["icon_size"] = _clamp_size(data["icon_size"])
    return out


def save_config(cfg, environ=None):
    path = dock_config_path(environ)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = {"enabled": bool(cfg.get("enabled", True)), "pinned": list(cfg.get("pinned", []))[:MAX_PINNED],
            "icon_size": _clamp_size(cfg.get("icon_size", DEFAULT_ICON_SIZE))}
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    os.replace(tmp, path)
    return path


def pin(cfg, app_id):
    if SAFE_ID.match(app_id or "") and app_id not in cfg["pinned"] and len(cfg["pinned"]) < MAX_PINNED:
        cfg["pinned"].append(app_id)
    return cfg


def unpin(cfg, app_id, apps=None):
    """Remove app_id, and any saved pin that shows as it (a browser folded into "Web browser")."""
    folded = {a.id for a in (apps or {}).values() if a.folded_into == app_id}
    cfg["pinned"] = [p for p in cfg["pinned"] if p != app_id and p not in folded]
    return cfg


def read_look(environ=None):
    try:
        with open(look_path(environ), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def other_dock_on(look):
    """Moon Mirror's own dock (look "dock.enabled") is switched on: then this dock stays hidden, so there are
    never two docks. Moon Mirror leaves it off by default."""
    dock = look.get("dock") if isinstance(look, dict) else None
    return isinstance(dock, dict) and dock.get("enabled") is True


# ---------------------------------------------------------------- the game menu (desktop/moon-terrace)

# The game menu's own command, and the words its design uses. The dock does not import that package; a test compares
# these with moonterrace/model.py.
MENU_COMMAND = "yutu-terrace"
TEXT_ADD_TO_MENU = "Add to game menu"
TEXT_ADDED = "%s is in the game menu."
TEXT_NOT_ADDED = "%s could not be added to the game menu."

_LIB = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))          # .../yutu-dock
MOONMIRROR_LIBS = ("/usr/local/lib/moonmirror",                             # installed; else the source folders
                   os.path.normpath(os.path.join(_LIB, *[".."] * 6, "moon-mirror", "lib")))


def home_module():
    """moonmirror.home, the one reader of the live home state (standard library only), or None when it is not
    there. Its folder goes to the end of sys.path, so it can never hide a module of the dock's."""
    for folder in MOONMIRROR_LIBS:
        if folder not in sys.path and os.path.isfile(os.path.join(folder, "moonmirror", "home.py")):
            sys.path.append(folder)
            break
    try:
        from moonmirror import home
    except ImportError:
        return None
    return home


def read_live(environ=None):
    """The live home state (mode, menu, covering), or None when it cannot be read at all."""
    home = home_module()
    return home.read_live(environ) if home is not None else None


def live_path(environ=None):
    """The file the dock watches, or None (no home.py, or no runtime folder)."""
    home = home_module()
    return home.live_path(environ) if home is not None else None


def grace_ms():
    """How long a menu that is starting may keep the dock hidden at login (home.GRACE_S)."""
    home = home_module()
    return int(home.GRACE_S * 1000) if home is not None else 0


def _menu_starting(live):
    return live.mode == "menu" and live.menu == "starting"


def menu_hides(look, live, waited):
    """The game menu is on screen over the whole desktop (or about to be, at login): then this dock stays hidden,
    unless the owner keeps it ("What the game menu hides", home.menu_hides_dock).

    waited: menu_wait's answer. A missing or broken live file shows the dock."""
    if live is None:
        return False
    group = look.get("home") if isinstance(look, dict) else None
    if isinstance(group, dict) and group.get("menu_hides_dock") is False:
        return False
    return live.covering or (_menu_starting(live) and not waited)


def menu_wait(live, waited, waiting):
    """-> (waited, waiting): has the dock done its one wait for a starting menu, and should the one-shot run now?

    The wait is for a login into the game menu only. It begins with the first "starting" in game-menu mode and ends
    for good at the first "shown" or "hidden", when the session is on the desktop, or when the one-shot fires (the
    caller then passes waited=True). So the dock does not flash before the menu at login, comes up when the menu is
    slow, and later goes only once the menu has drawn. No mode yet (no live file) leaves the wait open."""
    if waited or live is None:
        return bool(waited), False
    if live.mode == "desktop" or live.menu in ("shown", "hidden"):
        return True, False
    return False, bool(waiting) or _menu_starting(live)


def grid_is_search(live, grid_visible, want):
    """True when `grid toggle` / `grid open` belongs to the game menu's search: in game-menu mode there is one
    full-screen launcher, never one on top of the other. An open grid still closes."""
    if want is False or (want is None and grid_visible):
        return False
    return live is not None and live.mode == "menu"


def search_argv():
    return [MENU_COMMAND, "search"]


def can_add_to_menu(app_id, which=shutil.which):
    """The "Add to game menu" entry is there only when it can work: a real menu entry, and the menu installed."""
    return bool(app_id and SAFE_ID.match(app_id) and which(MENU_COMMAND))


def add_to_menu_argv(app_id):
    return [MENU_COMMAND, "link", "app:" + app_id]


def look_colors(look):
    """The look's colour roles (Moon Mirror look.json "colors"), Full Moon defaults for anything missing or bad."""
    out = dict(DEFAULT_COLORS)
    cols = look.get("colors") if isinstance(look, dict) else None
    if isinstance(cols, dict):
        for k in out:
            v = cols.get(k)
            if isinstance(v, str) and _HEX.match(v):
                out[k] = v.upper()
    return out


# ---------------------------------------------------------------- what the dock shows

def dock_items(pinned, apps, clients, active_address=None, which=shutil.which):
    """The dock's buttons, left to right.

    pinned:  desktop ids in the owner's order (only installed, showable ones become buttons)
    apps:    {id: App}
    clients: Hyprland windows [{"address", "class", "title", "workspace": {"id"}, ...}] (hyprctl clients -j)
    Returns [{"key", "app_id" (or None), "name", "icon", "pinned", "windows": [address...], "focused"}].
    Running apps that are not pinned follow the pinned ones, in the order their first window opened; a window
    with no menu entry gets a button of its own class (named by apps.window_name, the theme's generic app icon
    when its class has none), so every open window can be reached.
    """
    index = class_index(apps)
    items, by_key = [], {}

    def add(key, app_id, name, icon, is_pinned):
        it = {"key": key, "app_id": app_id, "name": name, "icon": icon, "pinned": is_pinned, "windows": [],
              "focused": False}
        items.append(it)
        by_key[key] = it
        return it

    for pid in pinned:
        a = apps.get(pid)
        if a is not None and a.folded_into:          # a saved pin of the default browser shows as "Web browser"
            pid, a = a.folded_into, apps.get(a.folded_into)
        if a is None or not shown(a, which) or pid in by_key:
            continue
        add(pid, pid, a.name, a.icon, True)
    for c in clients or []:
        if not isinstance(c, dict):
            continue
        addr, cls = c.get("address"), c.get("class") or c.get("initialClass") or ""
        if not addr or (c.get("workspace") or {}).get("id", 1) < 0 and not c.get("mapped", True):
            continue
        if not cls and not c.get("title"):
            continue                     # helper surfaces with no name (e.g. XWayland drag windows)
        app_id = app_for_window(cls, c.get("title"), index, apps)
        key = app_id or ("class:" + _norm(cls))
        it = by_key.get(key)
        if it is None:
            a = apps.get(app_id) if app_id else None
            it = add(key, app_id, a.name if a else window_name(cls, c.get("title")),
                     a.icon if a else _norm(cls), False)
        it["windows"].append(addr)
        if active_address and addr == active_address:
            it["focused"] = True
    return items


def dock_tip(item):
    """The words above a dock icon: the app's name, how many windows it has, and what a right-click offers. Close is
    named only while there is a window to close (the menu has no Close otherwise)."""
    n = len(item["windows"])
    if not n:
        return item["name"] + "\nRight-click for more"
    return "%s  (%s)\nRight-click for Close and more" % (item["name"], "open" if n == 1 else "%d windows" % n)


# The dock's measures around the icons (style.css and app.py use the same numbers; a test compares them), in px:
# one button is the icon plus DOCK_SLOT wide, DOCK_GAP lies between two children of the shelf, DOCK_SEP is the thin
# line after the grid button with its margins, DOCK_ENDS the shelf's padding, rim and margins at both ends.
DOCK_SLOT, DOCK_GAP, DOCK_SEP, DOCK_ENDS = 16, 4, 13, 38


def dock_width(count, size):
    """How wide the dock is with the grid button and `count` app icons of `size` px."""
    return DOCK_ENDS + DOCK_SEP + (count + 1) * (size + DOCK_SLOT + DOCK_GAP)


def fit_icon_size(size, count, screen):
    """The icon size to draw so the dock with `count` apps fits a screen `screen` px wide: the chosen `size`, or
    smaller, never under MIN_ICON. The saved size is not changed. An unknown screen width changes nothing."""
    if not isinstance(screen, int) or screen <= 0 or dock_width(count, size) <= screen:
        return size
    room = (screen - DOCK_ENDS - DOCK_SEP) // (count + 1) - DOCK_SLOT - DOCK_GAP
    return max(MIN_ICON, min(size, room))


def next_window(item, active_address):
    """Which window a click on a running app focuses: the first one, or the one after the focused one (so
    clicking again walks through that app's windows)."""
    wins = item["windows"]
    if not wins:
        return None
    if active_address in wins:
        return wins[(wins.index(active_address) + 1) % len(wins)]
    return wins[0]


# ---------------------------------------------------------------- the first-run hint

HINT_TITLE = "Closing apps"
HINT_BODY = ("Right-click an app in the dock and choose Close. "
             "Or press Super + Q to close the window you are using.")


def hint_due(environ=None):
    try:
        with open(state_path(environ), encoding="utf-8") as f:
            return not json.load(f).get("close_hint_shown")
    except (OSError, ValueError, AttributeError):
        return True


def mark_hint_shown(environ=None):
    path = state_path(environ)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"close_hint_shown": True}, f)


# ---------------------------------------------------------------- the grid's rows

GRID_TILE, GRID_GAP, GRID_MARGIN = 136, 8, 64     # tile width, gap between tiles, side margin (px)
GRID_MIN_COLS, GRID_MAX_COLS = 3, 8


def grid_columns(width, tile=GRID_TILE, gap=GRID_GAP, margin=GRID_MARGIN, lo=GRID_MIN_COLS, hi=GRID_MAX_COLS):
    """How many tiles fit side by side on a screen `width` px wide (between lo and hi; hi when the width is not
    known yet)."""
    if not isinstance(width, int) or width <= 0:
        return hi
    return max(lo, min(hi, (width - 2 * margin + gap) // (tile + gap)))


def grid_rows(items, columns):
    """Split the tiles into rows of `columns`; each row is centred on screen, so a short last row is too."""
    columns = max(1, int(columns))
    items = list(items)
    return [items[i:i + columns] for i in range(0, len(items), columns)]
