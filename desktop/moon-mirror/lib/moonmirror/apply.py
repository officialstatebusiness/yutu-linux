"""Write a rendered look into ~/.config and ask the running programs to pick it up.

Nothing here needs root. Each program is only poked if it is running, so applying a look from a text
console or a test does nothing harmful. The first time Moon Mirror replaces a file that it did not make,
the original is copied to ~/.config/yutu/before-moonmirror/ (`moonmirror restore` puts them back).
"""

import glob
import json
import os
import shutil
import subprocess
import sys
import traceback

from . import gaze as GZ
from . import home as H
from . import look as L
from . import pointerfx as PFX
from . import privacy as PV
from . import render as R

MARK = "Made by Moon Mirror"


class Runner:
    """Runs helper programs. Tests swap in a recorder."""

    def run(self, argv, env=None):
        if not shutil.which(argv[0]):
            return 127
        try:
            return subprocess.run(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  env=env, timeout=10, check=False).returncode
        except (OSError, subprocess.TimeoutExpired):
            return 1

    def read(self, argv):
        """What a program prints, or None when it is missing or ended badly."""
        if not shutil.which(argv[0]):
            return None
        try:
            r = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=5,
                               check=False)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return None
        return r.stdout if r.returncode == 0 else None

    def spawn(self, argv):
        if not shutil.which(argv[0]):
            return False
        subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return True

    def running(self, name):
        return self.run(["pgrep", "-x", name]) == 0


def backup_dir(environ=None):
    return os.path.join(L.config_home(environ), "yutu", "before-moonmirror")


def write_files(files, environ=None):
    """Write {relative path: text}; returns the list of paths whose content changed."""
    home = L.config_home(environ)
    changed = []
    for rel, text in files.items():
        path = os.path.join(home, rel)
        try:
            with open(path, encoding="utf-8") as f:
                old = f.read()
        except FileNotFoundError:
            old = None
        except (OSError, UnicodeDecodeError):
            old = ""
        if old == text:
            continue
        if old is not None and MARK not in old:
            keep = os.path.join(backup_dir(environ), rel)
            if not os.path.exists(keep):
                os.makedirs(os.path.dirname(keep), exist_ok=True)
                shutil.copy2(path, keep)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".moonmirror-tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
        changed.append(rel)
    return changed


def remove_stale_screen_shaders(files, environ=None):
    """Delete hypr/yutu-screen-*.frag files Moon Mirror made earlier that the new look does not use
    (the shader file name changes with its content). Only that exact pattern is touched."""
    hypr = os.path.join(L.config_home(environ), "hypr")
    removed = []
    for path in glob.glob(os.path.join(hypr, "yutu-screen-*.frag")):
        rel = "hypr/" + os.path.basename(path)
        if rel in files:
            continue
        try:
            os.remove(path)
            removed.append(rel)
        except OSError:
            pass
    return removed


def on_battery():
    """True on a laptop running from its battery (sysfs only; a desktop is never on battery). Read each
    time a look is applied; moving screen effects are left off while this is true."""
    from . import game as G          # imported here: game.py imports this module
    return not G.on_ac()


def restore(environ=None):
    """Put back the files Moon Mirror replaced. Returns the restored relative paths."""
    src = backup_dir(environ)
    home = L.config_home(environ)
    done = []
    for root, _, names in os.walk(src):
        for n in names:
            full = os.path.join(root, n)
            rel = os.path.relpath(full, src)
            os.makedirs(os.path.dirname(os.path.join(home, rel)), exist_ok=True)
            shutil.copy2(full, os.path.join(home, rel))
            done.append(rel)
    look_file = L.look_path(environ)
    for p in (look_file, os.path.join(home, "hypr", "yutu-look.lua"), os.path.join(home, "kitty", "yutu-look.conf")):
        if os.path.exists(p):
            os.replace(p, p + ".off")
    return sorted(done)


ASKED_FILE = "askaroo-asked.json"            # in ~/.config/yutu: what merge_askaroo asked of Askaroo last time


def _read_dict(path):
    """The JSON object in a file; {} when there is no file, None when it is there but cannot be used."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _write_dict(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".moonmirror-tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)


# His menu's colours: also there while his theme stays "system", so a choice of his shows only in the file itself.
HIS_COLOURS = ("theme.accent", "theme.background", "theme.tint")


def _no_colour(key, data):
    """Is this one of his menu's colours, and empty in his file? A tint without a background colours nothing."""
    return key in HIS_COLOURS and not data.get("theme.background" if key == "theme.tint" else key)


def merge_askaroo(values, environ=None, before=None):
    """Hand `values` to Askaroo's settings file: only those that differ from what was asked last time (ASKED_FILE), so
    a look change, a game or the camera button never undoes a choice made in his own menu. Nothing is remembered yet:
    `before` (the values of the look until now) counts as asked; without it only the keys his file does not have are
    written. His menu theme is the look's only while it is "system", and a colour he was given there stays his until
    "system" is picked again. True when his file changed."""
    path = _his_file(environ)
    memory = os.path.join(L.config_home(environ), "yutu", ASKED_FILE)
    data = _read_dict(path)
    if data is None:
        return False          # never overwrite a settings file we could not read
    asked = _read_dict(memory) or None
    if not data:
        last = {}             # a new or emptied file: he gets everything
    elif asked is not None:
        last = asked
    elif before is not None:
        last = dict(before)
    else:
        last = {k: v for k, v in values.items() if k in data}
    last = dict(last)
    if "theme.preset" not in values:
        # "Use the look's colours" is off: switching it on again is a choice, and then he gets them all.
        last = {k: v for k, v in last.items() if not k.startswith("theme.")}
    if data.get("theme.preset", "system") != "system":
        values = {k: v for k, v in values.items() if not k.startswith("theme.")}
    else:
        # "system" picked again in his menu leaves the colours empty: he follows the look, so he gets them again.
        last = {k: v for k, v in last.items() if not _no_colour(k, data)}
    # A colour in his file that is not the one asked last time was picked in his menu.
    his = {k for k in HIS_COLOURS if k in last and data.get(k) != last[k]}
    new = {k: v for k, v in values.items() if k not in his and (k not in last or last[k] != v)}
    changed = any(k not in data or data[k] != v for k, v in new.items())
    if changed:
        data.update(new)
        _write_dict(path, data)
    last.update(values)
    if last != asked:
        _write_dict(memory, last)
    return changed


def _his_file(environ=None):
    return os.path.join(L.config_home(environ), "askaroo", "settings.json")


def askaroo_back_on(environ=None):
    """A game switched him off and he was closed before it ended: his file still says off, which was the game's doing.
    Without this he would be started unseen at the next login. Only the file: a call to him would start him now."""
    data = _read_dict(_his_file(environ))
    if data and data.get("isOn") is False:
        data["isOn"] = True
        _write_dict(_his_file(environ), data)


# ---------------------------------------------------------------- Askaroo on the screen

ASKAROO_UNIT = "askaroo.service"
_BUS = ["gdbus", "call", "--session", "--timeout", "3", "--dest"]
_HIS_BUS = _BUS + ["org.yutu.Askaroo", "--object-path", "/org/yutu/Askaroo", "--method"]
_HIS_NAME = _BUS + ["org.freedesktop.DBus", "--object-path", "/org/freedesktop/DBus", "--method",
                    "org.freedesktop.DBus.NameHasOwner", "org.yutu.Askaroo"]


def _says(runner, argv):
    """True or False as a program on the bus answers, None without an answer."""
    text = runner.read(argv) if hasattr(runner, "read") else None
    if not isinstance(text, str):
        return None
    return True if "true" in text else False if "false" in text else None


def askaroo_runs(runner=None):
    """Does his program run now (also when he is switched off in his own menu)? The question never starts him."""
    return _says(runner or Runner(), _HIS_NAME) is True


def askaroo_shown(runner=None):
    """Is Askaroo on now? Asked of his service at this moment: True, False, or None when it cannot be known (no
    session, or he is not installed). It never starts him."""
    runner = runner or Runner()
    code = runner.run(["systemctl", "--user", "is-active", "--quiet", ASKAROO_UNIT])
    if code == 3 and not _says(runner, _HIS_NAME):          # not by his service, and not started by hand either
        return False
    if code not in (0, 3):
        return None
    if not hasattr(runner, "read"):
        return True
    return _says(runner, _HIS_BUS + ["org.freedesktop.DBus.Properties.Get", "org.yutu.Askaroo1", "On"])


def show_askaroo(on, runner=None):
    """Start or stop Askaroo for the switch "Show Askaroo". True only when he is then on (or off) as asked. His settings
    file and "Open at login" are not touched here. Starting him can take some seconds: not for the drawing thread."""
    runner = runner or Runner()
    code = runner.run(["systemctl", "--user", "start" if on else "stop", ASKAROO_UNIT])
    shown = askaroo_shown(runner)
    if on and shown is False and code == 0:                  # he runs, but was switched off in his own menu
        runner.run(_HIS_BUS + ["org.yutu.Askaroo1.SetOn", "true"])
        shown = askaroo_shown(runner)
    elif not on and shown and code == 0:                     # started by hand, so not his service's to stop
        return runner.run(_HIS_BUS + ["org.yutu.Askaroo1.Quit"]) == 0
    return shown is bool(on)


# ---------------------------------------------------------------- the dock on the screen (yutu-dock)

DOCK_ICON_RANGE = (32, 96)
DOCK_DEFAULTS = {"enabled": True, "icon_size": 56}          # yutudock/apps.py load_config; a test compares them


def dock_path(environ=None):
    return os.path.join(L.config_home(environ), "yutu", "dock.json")


def _icon_size(value):
    lo, hi = DOCK_ICON_RANGE
    return int(max(lo, min(hi, value)))


def dock_settings(environ=None):
    """{"enabled", "icon_size"} of the dock on the screen, as its own file says now."""
    data = _read_dict(dock_path(environ)) or {}
    out = dict(DOCK_DEFAULTS)
    if isinstance(data.get("enabled"), bool):
        out["enabled"] = data["enabled"]
    size = data.get("icon_size")
    if isinstance(size, (int, float)) and not isinstance(size, bool):
        out["icon_size"] = _icon_size(size)
    return out


def set_dock(environ=None, **values):
    """Change enabled and icon_size (kept inside DOCK_ICON_RANGE) in the dock's file; its pinned apps and every other
    key stay. The dock watches that file. Returns dock_settings(). ValueError for another setting or a wrong value."""
    for key, value in values.items():
        number = isinstance(value, (int, float)) and not isinstance(value, bool)
        if not (key == "enabled" and isinstance(value, bool) or key == "icon_size" and number):
            raise ValueError("the dock cannot take %s = %r" % (key, value))
    if "icon_size" in values:
        values["icon_size"] = _icon_size(values["icon_size"])
    data = _read_dict(dock_path(environ)) or {}
    if any(data.get(k) != v for k, v in values.items()):
        data.update(values)
        _write_dict(dock_path(environ), data)
    drop_second_dock(environ)
    return dock_settings(environ)


def drop_second_dock(environ=None):
    """An earlier look could switch on a second dock in look.json, and the real one hides while that is written there.
    look.load() already reads it as off; this makes the file say so too. True when it had to."""
    data = _read_dict(L.look_path(environ))
    if not data or L.get_key(data, "dock.enabled") is not True:
        return False
    L.save(L.load(environ=environ), environ=environ)
    return True


def needs_desk(eff):
    return eff["wallpaper"]["kind"] in ("video", "gif", "shader") or bool(eff["widgets"]["show"])


def needs_gaze(look, game=False, read_source=None, mode=None):
    """Should moonmirror-gaze.service (the camera tracker) run? When some feature wants it
    (gaze.users_wanted) and the bar or dock really shows the camera eye (render.gaze_indicator):
      * the tracking wallpaper: gaze.enabled on and a shader that reads u_view/u_track, never in games;
      * the privacy screen: privacy.enabled on, in games only with privacy.in_games.
    Stopping it ends the process (camera closed, ~71 MB freed); while it runs it still opens the camera only
    when a feature may use it (gaze.Conditions: covered, locked, screen off, ...).
    mode = the session's mode (home.read_live). In game-menu mode the camera rests: the bar that holds the eye is
    away, or, when the owner keeps it, under the menu's full-screen surface, and there is no moving wallpaper. The
    Privacy page says so (app.privacy_hint)."""
    if mode == H.MODE_MENU:
        return False
    eff = R.effective(look, False)
    users = GZ.users_wanted(eff, game, read_source)
    return bool(users) and R.gaze_indicator(eff) is not None


def sync_camera(look, game=False, runner=None, environ=None):
    """After a switch between the game menu and the desktop: start or stop the camera tracker to match what is
    on screen now. Nothing is run while both camera switches are off (the tracker is not running then)."""
    if not GZ.camera_switched_on(look):
        return None
    wanted = needs_gaze(look, game, mode=H.read_live(environ).mode)
    (runner or Runner()).run(["systemctl", "--user", "start" if wanted else "stop", GZ.UNIT])
    return wanted


def needs_privacy(look):
    """Should moonmirror-privacy.service (the frost overlay; it never opens the camera) run? While the privacy
    screen is switched on with something to do. It reads game mode itself, so it stays up in games."""
    return PV.enabled(PV.settings(look))


def keep_bar(eff, live, was=None):
    """May a bar that runs now stay? home.py takes it away when the game menu covers the screen, and brings it back
    BEFORE it writes the new mode, so in game-menu mode a running bar may be the one a switch to the desktop has just
    started. It is stopped here only when the look wants no bar at all, or when the owner has just switched on "What
    the game menu hides: Bar" (was = the look before the change), and then only once the menu is up: while that is
    starting, the bar stands in for it."""
    if not H.bar_wanted(eff):
        return False
    if was is None or H.pieces(eff, live).bar or live.menu not in (H.MENU_SHOWN, H.MENU_HIDDEN):
        return True
    return not H.pieces(R.effective(was, False), live).bar


INPUT_LOOK_FILES = ("gtk-4.0/gtk.css", "gtk-4.0/settings.ini", "hypr/yutu-look.lua")   # what yutu-input-theme reads


def apply(look, game=False, runner=None, environ=None, reload=True, starting=False, was=None):
    """Render, write and reload. was = the look in force until now, given when the owner has changed a setting (see
    keep_bar). Returns a short report (list of lines)."""
    runner = runner or Runner()
    env = os.environ if environ is None else environ
    out = R.render(look, game, on_battery=on_battery(), environ=environ)
    eff = out.effective
    report = []
    changed = write_files(out.files, environ)
    remove_stale_screen_shaders(out.files, environ)
    report.append("files changed: %s" % (", ".join(changed) or "none"))
    try:
        drop_second_dock(environ)
    except OSError as e:
        report.append("the look file could not be written: %s" % e)
    before = R.askaroo_settings(R.effective(was, game)) if was is not None else None
    if merge_askaroo(out.askaroo, environ, before):
        report.append("Askaroo settings updated")
    if not reload:
        return report
    in_hyprland = bool(env.get("HYPRLAND_INSTANCE_SIGNATURE"))
    if not game:
        # gsettings writes to dconf; skip during game mode switches (nothing there changes).
        for schema, key, value in out.gsettings:
            runner.run(["gsettings", "set", schema, key, value])
    if in_hyprland and not starting and "hypr/yutu-look.lua" in changed:
        runner.run(["hyprctl", "reload"])
        report.append("window manager reloaded")
    # Wallpaper: hyprpaper only for still images; Moon Mirror's desk layer for the moving ones.
    if eff["wallpaper"]["kind"] == "image":
        if "hypr/hyprpaper.conf" in changed and runner.running("hyprpaper"):
            runner.run(["pkill", "-x", "hyprpaper"])
        if in_hyprland and not runner.running("hyprpaper"):
            runner.spawn(["hyprpaper"])
    elif runner.running("hyprpaper"):
        runner.run(["pkill", "-x", "hyprpaper"])
    # Bar, dock and desk go by the session's mode too (home.pieces), read again before each step: a switch between
    # the game menu and the desktop may be under way.
    running = runner.running("waybar")
    live = H.read_live(environ)
    if running:
        if not keep_bar(eff, live, was):
            runner.run(["pkill", "-x", "waybar"])
        elif {"waybar/config.jsonc", "waybar/style.css"} & set(changed):
            runner.run(["pkill", "-SIGUSR2", "-x", "waybar"])
        runner.run(["pkill", "-RTMIN+8", "-x", "waybar"])
    elif H.pieces(eff, live).bar and in_hyprland:
        runner.spawn(["waybar"])
    if "kitty/yutu-look.conf" in changed and runner.running("kitty"):
        runner.run(["pkill", "-SIGUSR1", "-x", "kitty"])
    if "mako/config" in changed:
        runner.run(["makoctl", "reload"])
    runner.run(["makoctl", "mode", "-a" if game else "-r", "yutu-game"])
    # The Chinese input window draws its own copy of the look's colours, corners and font (tea/bin/yutu-input-theme);
    # without this it kept the old look until the next login. At session start the login step does it already.
    if not game and not starting and set(INPUT_LOOK_FILES) & set(changed):
        runner.run(["yutu-input-theme", "--reload"])
    # Background helpers run only when needed: no animated wallpaper and no widgets = no process.
    if in_hyprland or starting:
        # In game mode the desk keeps running but paused (it reads the game state itself), so a game
        # ending brings the wallpaper back without a restart.
        plain = R.effective(look, False)
        live = H.read_live(environ)
        units = [("moonmirror-desk.service", H.pieces(plain, live).desk),
                 ("moonmirror-watch.service", look["performance"]["auto_game_mode"]),
                 # Like the desk, it keeps running in game mode but idle (it reads the game state itself).
                 ("moonmirror-pointer.service", PFX.enabled(PFX.settings(plain))),
                 # Like the desk: up while the privacy screen is on, idle until the tracker reports faces.
                 ("moonmirror-privacy.service", needs_privacy(look)),
                 # Unlike the ones above, stopped in game mode unless privacy.in_games (see needs_gaze).
                 (GZ.UNIT, needs_gaze(look, game, mode=live.mode))]
        for unit, wanted in units:
            runner.run(["systemctl", "--user", "start" if wanted else "stop", unit])
    return report


class _Checked:
    """Passes everything on to a runner and notes which programs did not take the change."""

    def __init__(self, runner):
        self.runner = runner
        self.failed = []            # (words for the person, the command, its return code)

    def __getattr__(self, name):
        return getattr(self.runner, name)

    def run(self, argv, *args, **kw):
        code = self.runner.run(argv, *args, **kw)
        part = self.part(argv, code)
        if part:
            self.failed.append((part, argv, code))
        return code

    def part(self, argv, code):
        """What did not change, in plain words; None when all is well. 127 = not installed, which is no failure."""
        if not isinstance(code, int) or code in (0, 127):
            return None
        if argv[0] == "hyprctl":
            return "windows and borders"
        if argv[0] == "gsettings":
            return "text, icons and pointer in apps"
        if argv[0] == "yutu-input-theme":
            return "the Chinese input window"
        if argv[0] == "makoctl" and argv[1] == "reload" and self.runner.running("mako"):
            return "notices"
        if argv[0] == "pkill" and code > 1:                  # 1 = it was not running (any more)
            return {"waybar": "bar", "kitty": "Terminal"}.get(argv[-1], "wallpaper")
        if argv[0] == "systemctl" and code != 5:             # 5 = no such service here
            return _UNIT_WORDS.get(argv[-1], argv[-1])
        return None


_UNIT_WORDS = {"moonmirror-desk.service": "moving wallpaper and widgets", "moonmirror-watch.service": "game mode",
               "moonmirror-pointer.service": "pointer effects", "moonmirror-privacy.service": "privacy screen",
               GZ.UNIT: "camera"}


def try_apply(look, **kw):
    """apply(), for a window: "" when all is well, else one plain sentence for the person (the details go to stderr).
    A program that is not installed is no failure."""
    runner = _Checked(kw.pop("runner", None) or Runner())
    try:
        apply(look, runner=runner, **kw)
    except OSError as e:
        sys.stderr.write("moonmirror: could not write the desktop's files: %s\n" % e)
        return "The change could not be written to the disk."
    except Exception:                    # noqa: BLE001 - whatever it was, the person is told and the window stays
        traceback.print_exc()
        return "The change could not be applied."
    parts = []
    for part, argv, code in runner.failed:
        sys.stderr.write("moonmirror: %s ended with %s\n" % (" ".join(argv), code))
        if part not in parts:
            parts.append(part)
    return "Some parts did not take the change: %s." % ", ".join(parts) if parts else ""


# ---------------------------------------------------------------- login

LIVE_USB_MARK = "/run/archiso"          # there on the live USB only
MENU_PROGRAM = "yutu-terrace"
PAD_LIB = "/usr/local/lib/yutu-pad"     # yutupad, the shared pad reader
LOGIN_ARGV = ("moonmirror", "home", "login")
MENU_UNIT_ARGV = ("systemctl", "--user", "start", "--no-block", H.MENU_UNIT)


def live_usb():
    """Does Yutu run from the USB drive? A session there always starts in the desktop."""
    return os.path.exists(LIVE_USB_MARK)


def menu_installed(environ=None):
    env = os.environ if environ is None else environ
    return shutil.which(MENU_PROGRAM, path=env.get("PATH")) is not None


def has_menu(environ=None):
    """Can a session start in the game menu? Not on the live USB, and not without the program."""
    return menu_installed(environ) and not live_usb()


def pad_connected():
    """Is a game pad plugged in now? Lists the input devices once (yutupad.guide), opens none of them."""
    added = PAD_LIB not in sys.path
    if added:
        sys.path.insert(0, PAD_LIB)
    try:
        from yutupad import guide
        return bool(guide.pad_nodes())
    except Exception:                    # noqa: BLE001 - no reader, no pad: a login never fails here
        return False
    finally:
        if added and PAD_LIB in sys.path:
            sys.path.remove(PAD_LIB)


def free_panic_key(look):
    """The game menu's shortcuts took a few keys. A panic key that sits on one of them is cleared here; returns
    the plain sentence to tell the owner, or None. Said once, because the cleared look is saved."""
    key = look["performance"]["panic_key"]
    if not R.key_is_menu_key(key):
        return None
    look["performance"]["panic_key"] = ""
    return "%s now belongs to the desktop, so the panic key is off. Appearance can set a new one." % (
        "+".join(p.strip() for p in key.split("+")))


def _set_live(environ, **fields):
    """home.update_live() for the login: a state file that cannot be written never stops it (then the desktop's
    own pieces come up, as without the file)."""
    try:
        H.update_live(environ, **fields)
        return True
    except (OSError, ValueError):
        return False


def session_start(runner=None, environ=None):
    """Called once from hyprland.lua when the session starts. It never waits for the game menu: in game-menu mode
    `moonmirror home login` goes on in a session of its own, and brings up the bar if the menu is slow."""
    runner = runner or Runner()
    runner.run(["systemctl", "--user", "import-environment", "WAYLAND_DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE",
                "XDG_CURRENT_DESKTOP", "XDG_SESSION_TYPE", "DISPLAY"])
    notes = []
    current = L.load(notes=notes, environ=environ)
    told = free_panic_key(current)
    if told:
        try:
            L.save(current, environ=environ)
        except OSError:
            told = None                  # still saved with the old key: say it when that can be changed
    menu = has_menu(environ)
    mode = H.start_mode(H.start_in(current), H.read_saved(environ)) if menu else H.MODE_DESKTOP
    # Before anything is started: the dock reads this to know whether to wait for the menu.
    _set_live(environ, mode=mode, menu=H.MENU_STARTING if mode == H.MODE_MENU else H.MENU_OFF, covering=False)
    report = apply(current, game=False, runner=runner, environ=environ, starting=True)
    # A fresh login: hyprland.lua already read the files written above only if they existed before. If
    # yutu-look.lua was just made, reload once so it takes effect.
    if "hypr/yutu-look.lua" in report[0]:
        runner.run(["hyprctl", "reload"])
    if not runner.running("mako"):
        runner.spawn(["mako"])
    if mode == H.MODE_MENU:
        if runner.spawn(list(LOGIN_ARGV)) is False:
            _set_live(environ, mode=H.MODE_DESKTOP, menu=H.MENU_OFF, covering=False)
            report += apply(current, game=False, runner=runner, environ=environ, starting=True)
    elif menu and pad_connected():
        runner.run(list(MENU_UNIT_ARGV))         # ready for the pad's Home button; it stays hidden
    if told:
        runner.spawn(["notify-send", "-a", "Appearance", told])
    return report + notes
