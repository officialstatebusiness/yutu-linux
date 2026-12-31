"""The computer behind the menu.

LinuxSystem is the real one for Yutu. For Wi-Fi, Bluetooth, sound, brightness, power mode, game mode and the
power buttons it calls Yutu's own, already tested quick-settings code (quickmoon.commands) instead of a second
copy of the same commands. Where that code is not installed, those parts are simply left out of the menu.

MacSystem is the test stand on a Mac: real apps, real games, real sound level and battery; Wi-Fi,
Bluetooth, power mode and game mode are stand-ins, and Sleep / Restart / Shut down only pretend.

Programs are always started from an argument list, never a shell line, and only ones this file found itself:
the page can ask to open an item by its id, never to run a command.
"""

import concurrent.futures
import hashlib
import os
import plistlib
import re
import shutil
import subprocess
import sys
import threading
import time
from urllib.parse import quote

from . import desktopfiles, games, loading, prefs

MAX_TITLE = 80


def _title(text, fallback=""):
    text = " ".join(str(text or "").split())
    return (text or fallback)[:MAX_TITLE]


class Spawner:
    """Starts programs that outlive the menu, and says so plainly when one does not start."""

    def __init__(self):
        self._children = []
        self._lock = threading.Lock()

    def start(self, argv, cwd=None, settle=0.35, wait_exit=False):
        """(ok, words). `wait_exit`: the program is a short helper that hands the work on and exits (the Mac's
        "open"); its exit code is the answer. Otherwise a program that is gone again with an error inside
        `settle` seconds counts as not started."""
        if not argv or not shutil.which(argv[0]):
            return False, "%s is not installed." % (os.path.basename(argv[0]) if argv else "The program")
        try:
            child = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     start_new_session=True, close_fds=True, cwd=cwd or os.path.expanduser("~"))
        except OSError as e:
            return False, "It could not be started: %s." % (e.strerror or e)
        if wait_exit:
            try:
                rc = child.wait(timeout=8)
            except subprocess.TimeoutExpired:
                rc = 0
            return (True, "") if rc == 0 else (False, "The computer could not open it.")
        deadline = time.time() + settle
        while time.time() < deadline:
            rc = child.poll()
            if rc is not None:
                return (True, "") if rc == 0 else (False, "It stopped right away (code %d)." % rc)
            time.sleep(0.05)
        with self._lock:
            self._children = [c for c in self._children if c.poll() is None] + [child]
        return True, ""


BUSY_PRESSURE = 30.0      # percent of the last 10 s in which some task waited for the processor (/proc/pressure/cpu)
BUSY_LOAD = 0.9           # without that file: the 1-minute load per core


def machine_busy(read=None, cores=None):
    """True when the computer is working hard: the red menu's moving background then stands still (Yutu trial,
    28 Dec 2026: "smooth on the slower laptop"). Cheap: two small files, no programs started."""
    read = read or _read_small
    text = read("/proc/pressure/cpu")
    if text:
        for line in text.splitlines():
            if line.startswith("some "):
                for part in line.split():
                    if part.startswith("avg10="):
                        try:
                            return float(part[6:]) >= BUSY_PRESSURE
                        except ValueError:
                            break
    text = read("/proc/loadavg")
    try:
        return float(text.split()[0]) / max(1, cores or os.cpu_count() or 1) >= BUSY_LOAD
    except (AttributeError, IndexError, ValueError):
        return False


def _read_small(path):
    try:
        with open(path, encoding="ascii") as fh:
            return fh.read(512)
    except (OSError, ValueError):
        return ""


class BaseSystem:
    mode = "linux"
    note = ""

    def __init__(self, environ=None):
        self.env = dict(os.environ if environ is None else environ)
        self.spawner = Spawner()
        self.items = {}            # id -> the item the page sees
        self._open = {}            # id -> how to open it
        self._icons = {}           # id -> picture file
        self._covers = {}          # id -> picture file
        self.on_hide = None        # set by the window keeper: called when the menu should step aside
        self._scan_lock = threading.Lock()

    # ---- what the page asks ------------------------------------------------------------------
    def state(self):
        with self._scan_lock:
            self.scan()
        items = sorted(self.items.values(), key=lambda i: (i["kind"] != "game", i["title"].casefold()))
        return {"mode": self.mode, "note": self.note, "items": items, "starter": self.starter(),
                "prefs": prefs.load(self.env), "status": self.status(), "features": self.features()}

    def busy(self):
        return machine_busy()

    def icon_file(self, item_id):
        return self._icons.get(item_id)

    def cover_file(self, item_id):
        return self._covers.get(item_id)

    def add(self, item, how, icon=None, cover=None):
        item_id = item["id"]
        self.items[item_id] = item
        self._open[item_id] = how
        item["icon"] = None
        item["cover"] = None
        if icon:
            self._icons[item_id] = icon
            item["icon"] = "/api/icon?id=" + quote(item_id, safe="")
        if cover:
            self._covers[item_id] = cover
            item["cover"] = "/api/cover?id=" + quote(item_id, safe="")

    def reset(self):
        self.items, self._open, self._icons, self._covers = {}, {}, {}, {}

    def op_senses_log(self, args):
        """Numbers and errors from camera tracking, kept on this computer so a fault can be found. No pictures."""
        line = str(args.get("line") or "")[:600].replace("\n", " ")
        folder = os.path.dirname(prefs.path(self.env))
        path = os.path.join(folder, "senses-log.txt")
        try:
            os.makedirs(folder, mode=0o700, exist_ok=True)
            fresh = os.path.exists(path) and os.path.getsize(path) > 200 * 1024
            with open(path, "w" if fresh else "a", encoding="utf-8") as fh:
                fh.write("%s %s\n" % (time.strftime("%H:%M:%S"), line))
        except OSError:
            return {"ok": False}
        return {"ok": True}

    def act(self, op, args):
        handler = getattr(self, "op_" + op.replace("-", "_"), None)
        if handler is None:
            return {"ok": False, "error": "The menu asked for something this computer does not know."}
        return handler(args if isinstance(args, dict) else {})

    def op_prefs(self, args):
        return {"ok": prefs.save(args.get("prefs"), self.env)}

    def op_launch(self, args):
        item_id = args.get("id")
        how = self._open.get(item_id) if isinstance(item_id, str) else None
        if how is None:
            return {"ok": False, "error": "That tile points at something that is no longer on this computer."}
        ok, words = self.spawner.start(how["argv"], cwd=how.get("cwd"), wait_exit=how.get("wait_exit", False))
        # a launcher that reports how far the game has got (loading.py): the menu stays up and the cup follows it;
        # the page asks "care-loaded" to step aside when the game is ready, or the reports stop
        if ok and args.get("follow") is True and loading.path(self.env):
            mark = loading.start(self.env)
            if self.on_hide:                         # the backstop: never left over the game if the page stops asking
                hide = self.on_hide
                timer = threading.Timer(loading.LONGEST + 5, lambda: loading.still(mark) and hide(0.15))
                timer.daemon = True
                timer.start()
            return {"ok": True, "error": "", "follow": True}
        if ok and self.on_hide:
            self.on_hide(0.5)
        return {"ok": ok, "error": "" if ok else words}

    def op_desktop(self, args):
        if self.on_hide:
            self.on_hide(0.15)
            return {"ok": True}
        return {"ok": True, "simulated": True}


# ============================================================================================ Linux

def load_quickmoon(environ=None):
    """Yutu's quick-settings commands (desktop/quick-moon), or None where they are not installed."""
    env = os.environ if environ is None else environ
    for candidate in (env.get("QUICKMOON_LIB"), "/usr/local/lib/quickmoon"):
        if candidate and os.path.isfile(os.path.join(candidate, "quickmoon", "__init__.py")):
            if candidate not in sys.path:
                sys.path.insert(0, candidate)
            break
    try:
        from quickmoon import commands
        return commands
    except Exception:            # not installed, or too old to import: the menu runs without those parts
        return None


def band_of(freq_text):
    """'5180 MHz' -> '5 GHz'."""
    m = re.match(r"\s*(\d+)", freq_text or "")
    if not m:
        return ""
    mhz = int(m.group(1))
    return "2.4 GHz" if mhz < 3000 else "5 GHz" if mhz < 5925 else "6 GHz"


class LinuxSystem(BaseSystem):
    mode = "linux"

    def __init__(self, environ=None, commands=None, run=None, which=shutil.which):
        BaseSystem.__init__(self, environ)
        self.quick = load_quickmoon(self.env) if commands is None else commands
        self.run = run if run is not None else (self.quick.Runner() if self.quick else None)
        self.which = which
        self._nets = []

    # ---- apps and games ----------------------------------------------------------------------
    def scan(self):
        self.reset()
        self._roles = {}
        linked_games = set()
        for g in games.find("linux", self.env):
            item_id = "client:" + g["game_id"]
            linked_games.add(g["game_id"])
            self.add({"id": item_id, "kind": "game", "title": _title(g["title"]), "info": "Game"},
                     {"argv": games.launch_argv("linux", g["game_id"])}, cover=g["cover"])
        home = self.env.get("HOME") or os.path.expanduser("~")
        for app_id, (entry, path) in desktopfiles.scan(desktopfiles.app_dirs(self.env)).items():
            if not desktopfiles.shown(entry, self.which) or desktopfiles.truthy(entry.get("Terminal")):
                continue
            argv = desktopfiles.exec_argv(entry, path)
            if not argv:
                continue
            m = re.search(r"rungameid/(\d+)", entry.get("Exec", ""))
            if m and m.group(1) in linked_games:          # the store client's own shortcut to a game already listed
                continue
            cats = desktopfiles.words(entry.get("Categories"))
            is_game = "Game" in cats
            if is_game and self.which("yutu-game"):       # Yutu's game wrapper: game mode and the strong graphics card
                argv = ["yutu-game"] + argv
            cwd = entry.get("Path") if entry.get("Path") and os.path.isdir(entry.get("Path")) else home
            item = {"id": "app:" + app_id, "kind": "game" if is_game else "app", "title": _title(entry.get("Name"), app_id),
                    "zh": _title(desktopfiles.zh_name(entry)), "info": "Game" if is_game else _title(entry.get("Comment") or entry.get("GenericName"), "App"),
                    "categories": cats[:12]}
            self.add(item, {"argv": argv, "cwd": cwd}, icon=desktopfiles.find_icon(entry.get("Icon"), self.env))
            low = app_id.lower()
            for role, test in (("files", "FileManager" in cats), ("browser", "WebBrowser" in cats), ("terminal", "TerminalEmulator" in cats),
                               ("askaroo", "askaroo" in low), ("stores", low == "org.yutu.gamestores"), ("ai", low == "org.yutu.aicode")):
                if test and role not in self._roles:
                    self._roles[role] = item["id"]
                    item["role"] = role
            if low == "org.yutu.webbrowser":              # Yutu's own "Web browser" entry opens the person's default one
                self._roles["browser"] = item["id"]
                item["role"] = "browser"

    def starter(self):
        play = [i["id"] for i in sorted(self.items.values(), key=lambda i: i["title"].casefold()) if i["kind"] == "game"][:12]
        apps = [self._roles[r] for r in ("files", "browser", "terminal", "askaroo", "stores") if r in self._roles]
        apps.append("action:appearance")
        if "ai" in self._roles:
            apps.append(self._roles["ai"])
        apps.append("action:desktop")
        return {"play": play, "apps": apps}

    def features(self):
        return {"wifi": bool(self.quick), "bluetooth": bool(self.quick), "brightness": bool(self.quick), "gameMode": bool(self.quick),
                "realPower": True, "realDesktop": self.on_hide is not None}

    # ---- status --------------------------------------------------------------------------------
    def status(self):
        out = {"wifi": None, "bluetooth": None, "volume": None, "brightness": None, "battery": None,
               "profile": None, "profiles": [], "gameMode": None}
        cmd, run = self.quick, self.run
        if not cmd:
            return out
        jobs = {"net": lambda: cmd.network_summary(run), "bt": lambda: cmd.bluetooth_state(run), "vol": lambda: cmd.get_volume(run),
                "bright": lambda: cmd.get_brightness(run), "bat": cmd.battery, "power": lambda: cmd.power_state(run),
                "game": lambda: cmd.game_state(run)}
        got = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(jobs)) as pool:
            futures = {name: pool.submit(job) for name, job in jobs.items()}
            for name, fut in futures.items():
                try:
                    got[name] = fut.result(timeout=12)
                except Exception:        # one tool that hangs or is missing must not empty the whole corner
                    got[name] = None
        net = got["net"]
        if net:
            signal = None
            for n in self._nets:
                if n.get("active"):
                    signal = n.get("signal")
            out["wifi"] = {"device": bool(net.get("wifi_device")), "on": bool(net.get("wifi_on")), "ssid": net.get("wifi_ssid"),
                           "signal": signal, "wired": bool(net.get("wired")), "blocked": net.get("wifi_blocked")}
        if got["bt"]:
            out["bluetooth"] = {"on": bool(got["bt"].get("on")), "connected": [_title(n) for n in got["bt"].get("connected", [])][:6]}
        if got["vol"]:
            out["volume"] = {"level": max(0, min(100, int(got["vol"][0]))), "muted": bool(got["vol"][1])}
        if got["bright"] is not None:
            out["brightness"] = int(got["bright"])
        if got["bat"]:
            out["battery"] = {"percent": got["bat"]["percent"], "state": got["bat"]["state"], "words": cmd.battery_words(got["bat"])}
        if got["power"]:
            out["profile"] = got["power"].get("current")
            out["profiles"] = list(got["power"].get("available") or [])
        if got["game"] is not None:
            out["gameMode"] = bool(got["game"])
        return out

    # ---- Wi-Fi ---------------------------------------------------------------------------------
    def wifi(self, rescan=False):
        cmd, run = self.quick, self.run
        if not cmd:
            return {"on": False, "networks": [], "error": True}
        net = cmd.network_summary(run)
        if not net:
            return {"on": False, "networks": [], "error": True}
        if not net.get("wifi_on"):
            self._nets = []
            return {"on": False, "networks": [], "blocked": net.get("wifi_blocked")}
        r = run(["nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY,FREQ", "device", "wifi", "list",
                 "--rescan", "auto" if rescan else "no"], timeout=15)
        if r.rc != 0:
            return {"on": True, "networks": [], "error": True}
        nets = cmd.parse_wifi_list(r.out, cmd.known_wifi(run))
        bands, best = {}, {}
        for line in r.out.splitlines():
            f = cmd.split_terse(line)
            if len(f) >= 5 and f[1]:
                try:
                    strength = int(f[2])
                except ValueError:
                    strength = 0
                if f[0].strip() == "*":
                    strength += 1000
                if strength >= best.get(f[1], -1):
                    best[f[1]] = strength
                    bands[f[1]] = band_of(f[4])
        for n in nets:
            n["band"] = bands.get(n["ssid"], "")
        self._nets = nets
        return {"on": True, "networks": nets, "blocked": net.get("wifi_blocked")}

    def op_wifi_power(self, args):
        if not self.quick:
            return {"ok": False, "error": "Wi-Fi control is not installed here."}
        result = self.quick.set_wifi(self.run, bool(args.get("on")))
        if result == "ok":
            return {"ok": True}
        return {"ok": False, "error": self.quick.AIRPLANE_WORDS if result == "hard-blocked" else "Wi-Fi did not switch. Try again in a moment."}

    def op_wifi_join(self, args):
        cmd, ssid, password = self.quick, args.get("ssid"), args.get("password") or None
        if not cmd or not isinstance(ssid, str) or not ssid or (password is not None and not isinstance(password, str)):
            return {"ok": False, "result": "failed", "words": "Could not join that network."}
        net = next((n for n in self._nets if n["ssid"] == ssid), None)
        if net is None:
            self.wifi(False)
            net = next((n for n in self._nets if n["ssid"] == ssid), None)
        if net is None:
            return {"ok": False, "result": "not-found", "words": cmd.join_words("not-found", ssid)}
        result = cmd.wifi_connect(self.run, net, password, runtime_dir=self.env.get("XDG_RUNTIME_DIR"))
        if result == "ok":
            return {"ok": True, "result": "ok", "words": "Joined %s." % ssid}
        if result == "needs-password":
            return {"ok": False, "result": result, "words": ""}
        if result == "needs-login":
            return {"ok": False, "result": result, "words": "%s is a work or school network that needs a user name too. Join it once from quick settings on the desktop." % ssid}
        if result == "bad-password":
            return {"ok": False, "result": result, "words": cmd.password_problem(net.get("security", ""), password or "") or "That password cannot be right."}
        return {"ok": False, "result": result, "words": cmd.join_words(result, ssid)}

    def op_wifi_leave(self, args):
        return {"ok": bool(self.quick and self.quick.wifi_disconnect(self.run))}

    # ---- switches ------------------------------------------------------------------------------
    def _level(self, args):
        level = args.get("level")
        if isinstance(level, bool) or not isinstance(level, (int, float)):
            return None
        return max(0, min(100, int(level)))

    def op_bluetooth(self, args):
        return {"ok": bool(self.quick and self.quick.set_bluetooth(self.run, bool(args.get("on"))))}

    def op_volume(self, args):
        level = self._level(args)
        if not self.quick or level is None:
            return {"ok": False}
        self.quick.set_volume(self.run, level)
        return {"ok": True}

    def op_mute(self, args):
        if not self.quick:
            return {"ok": False}
        self.quick.set_mute(self.run, bool(args.get("muted")))
        return {"ok": True}

    def op_brightness(self, args):
        level = self._level(args)
        if not self.quick or level is None:
            return {"ok": False}
        self.quick.set_brightness(self.run, max(5, level))
        return {"ok": True}

    def op_profile(self, args):
        key = args.get("key")
        if not self.quick or key not in ("crescent", "half", "gibbous"):
            return {"ok": False}
        return {"ok": bool(self.quick.set_power(self.run, key))}

    def op_game_mode(self, args):
        return {"ok": bool(self.quick and self.quick.set_game(self.run, bool(args.get("on"))))}

    def op_power(self, args):
        what = {"sleep": "suspend", "restart": "restart", "shutdown": "shutdown"}.get(args.get("what"))
        if what is None:
            return {"ok": False, "error": "Unknown power action."}
        if self.quick:
            ok = bool(self.quick.power_action(self.run, what))
        else:
            argv = {"suspend": ["systemctl", "suspend"], "restart": ["systemctl", "reboot"], "shutdown": ["systemctl", "poweroff"]}[what]
            ok, _words = self.spawner.start(argv, wait_exit=True)
        return {"ok": ok, "error": "" if ok else "The computer did not answer."}


# ============================================================================================ the Mac test stand

_JXA_ICON = r"""
ObjC.import('AppKit');
function run(argv) {
  var img = $.NSWorkspace.sharedWorkspace.iconForFile(argv[0]);
  var size = $.NSMakeSize(256, 256), out = $.NSImage.alloc.initWithSize(size);
  out.lockFocus;
  img.drawInRectFromRectOperationFraction($.NSMakeRect(0, 0, 256, 256), $.NSZeroRect, $.NSCompositingOperationCopy, 1.0);
  out.unlockFocus;
  var rep = $.NSBitmapImageRep.imageRepWithData(out.TIFFRepresentation);
  var png = rep.representationUsingTypeProperties($.NSBitmapImageFileTypePNG, $());
  return png.writeToFileAtomically(argv[1], true) ? 'ok' : 'failed';
}
"""
_JXA_BROWSER = r"""
ObjC.import('AppKit');
function run() {
  var url = $.NSWorkspace.sharedWorkspace.URLForApplicationToOpenURL($.NSURL.URLWithString('https://example.org/'));
  return url.isNil() ? '' : ObjC.unwrap(url.path);
}
"""
# Words in an app's own name -> the role it plays in the starter row. Plain words only.
_MAC_ROLE_WORDS = (("terminal", "terminal"), ("music", "music"), ("photos", "photos"), ("notes", "notes"),
                   ("calculator", "calc"), ("settings", "settings"))


class MacSystem(BaseSystem):
    mode = "mac"
    note = "Test computer"

    def __init__(self, environ=None):
        BaseSystem.__init__(self, environ)
        home = self.env.get("HOME") or os.path.expanduser("~")
        self.home = home
        self.cache = os.path.join(home, "Library", "Caches", "yutu-menu-test", "icons")
        self._icon_lock = threading.Lock()
        self._app_paths = {}
        self._browser = None
        self.sim = {"wifi_on": True, "bluetooth": True, "profile": "half", "game": False,
                    "nets": [{"ssid": "Moon Gate", "signal": 88, "secure": True, "band": "5 GHz", "known": True, "active": True},
                             {"ssid": "Tea House", "signal": 74, "secure": True, "band": "5 GHz", "known": False, "active": False},
                             {"ssid": "Jade Rabbit Guest", "signal": 61, "secure": False, "band": "2.4 GHz", "known": False, "active": False},
                             {"ssid": "Karst Valley", "signal": 47, "secure": True, "band": "6 GHz", "known": False, "active": False},
                             {"ssid": "Courtyard", "signal": 33, "secure": True, "band": "2.4 GHz", "known": True, "active": False},
                             {"ssid": "Night River", "signal": 18, "secure": True, "band": "2.4 GHz", "known": False, "active": False}]}

    def _osascript(self, script, args=(), jxa=True, timeout=10):
        try:
            p = subprocess.run(["osascript"] + (["-l", "JavaScript"] if jxa else []) + ["-e", script] + list(args),
                               capture_output=True, text=True, timeout=timeout, check=False)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return p.stdout.strip() if p.returncode == 0 else None

    # ---- apps and games ----------------------------------------------------------------------
    def scan(self):
        self.reset()
        self._app_paths, self._roles = {}, {}
        if self._browser is None:
            self._browser = self._osascript(_JXA_BROWSER) or ""
        for g in games.find("mac", self.env):
            self.add({"id": "client:" + g["game_id"], "kind": "game", "title": _title(g["title"]), "info": "Game"},
                     {"argv": games.launch_argv("mac", g["game_id"]), "wait_exit": True}, cover=g["cover"])
        folders = ["/Applications", "/System/Applications", "/System/Applications/Utilities", os.path.join(self.home, "Applications")]
        seen = set()
        for folder in folders:
            try:
                names = sorted(os.listdir(folder))
            except OSError:
                continue
            for name in names:
                if not name.endswith(".app") or name.startswith("."):
                    continue
                path = os.path.join(folder, name)
                real = os.path.realpath(path)
                if real in seen:
                    continue
                seen.add(real)
                info = {}
                try:
                    with open(os.path.join(real, "Contents", "Info.plist"), "rb") as fh:
                        info = plistlib.load(fh)
                except Exception:
                    info = {}
                if info.get("LSUIElement") in (True, 1, "1") or info.get("LSBackgroundOnly") in (True, 1, "1"):
                    continue
                title = _title(name[:-4])
                category = str(info.get("LSApplicationCategoryType") or "").rsplit(".", 1)[-1].replace("app-category.", "")
                is_game = "game" in category
                item_id = "mac:" + hashlib.sha1(real.encode("utf-8")).hexdigest()[:14]
                item = {"id": item_id, "kind": "game" if is_game else "app", "title": title, "info": "Game" if is_game else "App",
                        "categories": [category] if category else []}
                self._app_paths[item_id] = real
                self.add(item, {"argv": ["open", "-a", real], "wait_exit": True})
                item["icon"] = "/api/icon?id=" + quote(item_id, safe="")           # made on first use (icon_file)
                low = title.lower()
                if self._browser and real == os.path.realpath(self._browser):
                    self._roles.setdefault("browser", item_id)
                    item["role"] = "browser"
                for word, role in _MAC_ROLE_WORDS:
                    if low == word or (role == "settings" and low.endswith(" settings")):
                        self._roles.setdefault(role, item_id)
                        item.setdefault("role", role)
        for label, sub in (("Home", ""), ("Documents", "Documents"), ("Downloads", "Downloads")):
            path = os.path.join(self.home, sub) if sub else self.home
            if os.path.isdir(path):
                item_id = "place:" + (sub or "home")
                self.add({"id": item_id, "kind": "place", "title": "Files" if not sub else label, "info": "Folder", "glyph": "folder", "role": "files"},
                         {"argv": ["open", path], "wait_exit": True})

    def starter(self):
        play = [i["id"] for i in sorted(self.items.values(), key=lambda i: i["title"].casefold()) if i["kind"] == "game"][:12]
        apps = ["place:home"] + [self._roles[r] for r in ("browser", "terminal", "music", "photos", "notes", "calc", "settings") if r in self._roles]
        apps += ["action:appearance", "action:desktop"]
        return {"play": play, "apps": [a for a in apps if a in self.items or a.startswith("action:")]}

    def icon_file(self, item_id):
        path = self._app_paths.get(item_id)
        if not path:
            return None
        out = os.path.join(self.cache, item_id.replace(":", "-") + ".png")
        if os.path.isfile(out) and os.path.getsize(out) > 0:
            return out
        with self._icon_lock:
            if os.path.isfile(out) and os.path.getsize(out) > 0:
                return out
            try:
                os.makedirs(self.cache, exist_ok=True)
            except OSError:
                return None
            self._osascript(_JXA_ICON, [path, out], timeout=15)
        return out if os.path.isfile(out) and os.path.getsize(out) > 0 else None

    def features(self):
        return {"wifi": True, "bluetooth": True, "brightness": False, "gameMode": True, "realPower": False, "realDesktop": False}

    # ---- status: sound and battery are real, the rest stands in ---------------------------------
    def _volume(self):
        text = self._osascript("get volume settings", jxa=False, timeout=4) or ""
        m, muted = re.search(r"output volume:(\d+)", text), re.search(r"output muted:(true|false)", text)
        if not m:
            return None
        return {"level": int(m.group(1)), "muted": bool(muted and muted.group(1) == "true")}

    def _battery(self):
        try:
            text = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True, timeout=4, check=False).stdout
        except (OSError, subprocess.TimeoutExpired):
            return None
        m = re.search(r"(\d+)%;\s*([a-zA-Z ]+);(?:\s*(\d+):(\d+) remaining)?", text)
        if not m:
            return None
        pct, word = int(m.group(1)), m.group(2).strip().lower()
        state = "charging" if word == "charging" else "discharging" if word == "discharging" else "full" if word in ("charged", "finishing charge") else "plugged"
        words = "%d%%" % pct
        if m.group(3) is not None:
            mins = int(m.group(3)) * 60 + int(m.group(4))
            if 0 < mins < 48 * 60:
                h, mm = divmod(mins, 60)
                span = ("%d h %d min" % (h, mm)) if h and mm else ("%d h" % h if h else "%d min" % mm)
                words = "%d%%, %s" % (pct, ("charging, full in %s" if state == "charging" else "about %s left") % span)
        elif state != "discharging":
            words = "%d%%, %s" % (pct, {"charging": "charging", "full": "fully charged", "plugged": "plugged in"}[state])
        return {"percent": pct, "state": state, "words": words}

    def status(self):
        sim = self.sim
        active = next((n for n in sim["nets"] if n["active"]), None)
        return {"wifi": {"device": True, "on": sim["wifi_on"], "ssid": active["ssid"] if sim["wifi_on"] and active else None,
                         "signal": active["signal"] if active else None, "wired": False, "blocked": None},
                "bluetooth": {"on": sim["bluetooth"], "connected": ["Game pad"] if sim["bluetooth"] else []},
                "volume": self._volume(), "brightness": None, "battery": self._battery(),
                "profile": sim["profile"], "profiles": ["crescent", "half", "gibbous"], "gameMode": sim["game"]}

    def wifi(self, rescan=False):
        if rescan:
            time.sleep(0.8)
        nets = sorted(self.sim["nets"], key=lambda n: (not n["active"], -n["signal"]))
        return {"on": self.sim["wifi_on"], "networks": nets if self.sim["wifi_on"] else [], "simulated": True}

    def op_wifi_power(self, args):
        self.sim["wifi_on"] = bool(args.get("on"))
        return {"ok": True, "simulated": True}

    def op_wifi_join(self, args):
        ssid, password = args.get("ssid"), args.get("password") or ""
        net = next((n for n in self.sim["nets"] if n["ssid"] == ssid), None)
        if net is None:
            return {"ok": False, "result": "not-found", "words": "That network is out of reach now."}
        if net["secure"] and not net["known"]:
            if not password:
                return {"ok": False, "result": "needs-password", "words": ""}
            if not 8 <= len(password) <= 63:
                return {"ok": False, "result": "bad-password", "words": "Wi-Fi passwords are 8 to 63 characters long."}
        time.sleep(1.5)
        for n in self.sim["nets"]:
            n["active"] = False
        net["active"], net["known"] = True, True
        return {"ok": True, "result": "ok", "words": "Joined %s. (Test stand-in: this computer's real Wi-Fi was not touched.)" % ssid, "simulated": True}

    def op_wifi_leave(self, args):
        for n in self.sim["nets"]:
            n["active"] = False
        return {"ok": True, "simulated": True}

    def op_bluetooth(self, args):
        self.sim["bluetooth"] = bool(args.get("on"))
        return {"ok": True, "simulated": True}

    def op_volume(self, args):
        level = args.get("level")
        if isinstance(level, bool) or not isinstance(level, (int, float)):
            return {"ok": False}
        level = max(0, min(100, int(level)))
        self._osascript("set volume output volume %d" % level, jxa=False, timeout=4)
        if level > 0:
            self._osascript("set volume output muted false", jxa=False, timeout=4)
        return {"ok": True}

    def op_mute(self, args):
        self._osascript("set volume output muted %s" % ("true" if args.get("muted") else "false"), jxa=False, timeout=4)
        return {"ok": True}

    def op_brightness(self, args):
        return {"ok": False}

    def op_profile(self, args):
        if args.get("key") in ("crescent", "half", "gibbous"):
            self.sim["profile"] = args["key"]
        return {"ok": True, "simulated": True}

    def op_game_mode(self, args):
        self.sim["game"] = bool(args.get("on"))
        if self.sim["game"]:
            self.sim["profile"] = "gibbous"
        return {"ok": True, "simulated": True}

    def op_power(self, args):
        return {"ok": True, "simulated": True}       # never sleeps, restarts or shuts down the Mac


def make(environ=None):
    """The right system for this computer."""
    return MacSystem(environ) if sys.platform == "darwin" else LinuxSystem(environ)
