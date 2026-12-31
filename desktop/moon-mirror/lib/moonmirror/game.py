"""Game mode: while any game runs, drop the heavy desktop effects and raise the power phase; put
everything back when the last game closes.

Who starts a game "hold":
  * `yutu-game <command>` (as a launch option: `yutu-game %command%`) holds for its own process id;
  * `moonmirror watch` (a user service) holds for each open window whose class matches
    performance.game_classes. It listens to Hyprland's event socket, so it uses no CPU between events.

State lives in $XDG_RUNTIME_DIR/moonmirror/game.json (memory only, gone at logout), guarded by a lock file,
so several games and the watcher can hold at once. The desk layer watches that file with inotify and
pauses the animated wallpaper and widgets by itself.
"""

import contextlib
import fcntl
import json
import os
import re
import select
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import time

from . import apply as A
from . import look as L

AC_GLOB = "/sys/class/power_supply"


def runtime_dir(environ=None):
    env = os.environ if environ is None else environ
    base = env.get("XDG_RUNTIME_DIR") or "/tmp/moonmirror-%d" % os.getuid()
    path = os.path.join(base, "moonmirror")
    os.makedirs(path, mode=0o700, exist_ok=True)
    return path


def state_path(environ=None):
    return os.path.join(runtime_dir(environ), "game.json")


@contextlib.contextmanager
def _locked(environ=None):
    lock = os.path.join(runtime_dir(environ), "game.lock")
    fd = os.open(lock, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def read_state(environ=None):
    try:
        with open(state_path(environ), encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and isinstance(data.get("holders"), dict):
            data.setdefault("active", bool(data["holders"]))
            data.setdefault("saved", {})
            return data
    except (OSError, ValueError):
        pass
    return {"active": False, "holders": {}, "saved": {}}


def _write_state(state, environ=None):
    path = state_path(environ)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f)
    os.replace(tmp, path)


def _pid_alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def prune(state):
    """Drop holders whose process has gone (a game killed without cleaning up)."""
    gone = [h for h in state["holders"] if h.startswith("pid:") and not _pid_alive(int(h[4:]))]
    for h in gone:
        del state["holders"][h]
    return gone


# ---------------------------------------------------------------- power phase, Askaroo

# Power supply types that mean "plugged in" when online (kernel ABI sysfs-class-power: type); USB-C chargers
# show up as USB / USB_PD and some laptops have no Mains entry for them. Kept in step with gongfu detect_power.
CHARGER_TYPES = ("Mains", "USB", "USB_C", "USB_PD", "USB_PD_DRP", "USB_DCP", "USB_CDP", "USB_ACA", "Wireless")


def _read_word(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


def on_ac(sys_root=""):
    """True unless the computer runs on its own battery. A battery with scope "Device" belongs to a game pad or
    mouse, not to the computer. A desktop has no system battery and no charger entry and is always on mains; a
    charger entry that says offline with no battery listed counts as on battery (the battery may not be read)."""
    base = sys_root + AC_GLOB
    try:
        entries = os.listdir(base)
    except OSError:
        return True
    battery = saw_charger = False
    for e in entries:
        d = os.path.join(base, e)
        if _read_word(os.path.join(d, "scope")) == "Device":
            continue
        kind = _read_word(os.path.join(d, "type"))
        if kind == "Battery":
            if _read_word(os.path.join(d, "present")) == "0":
                continue
            battery = True
            if _read_word(os.path.join(d, "status")) == "Charging":
                return True
        elif kind == "Mains":
            saw_charger = True
            if _read_word(os.path.join(d, "online")) == "1":
                return True
        elif kind in CHARGER_TYPES and _read_word(os.path.join(d, "online")) == "1":
            return True
    return not battery and not saw_charger


def _ppd(runner, *args):
    if not shutil.which("powerprofilesctl"):
        return None
    try:
        r = subprocess.run(["powerprofilesctl", *args], capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


# sched-ext (kernel 6.12+) through scx_loader's command line (scx-tools): switch to a game scheduler while
# a game runs and back afterwards. Off by default; source: wiki.cachyos.org/configuration/sched-ext.
SCX_ACTION = "org.scx.loader.manage-schedulers"
SCX_RUNNING = re.compile(r"running\s+(?:scx_)?(\w+)(?:\s+in\s+(\w+)\s+mode)?", re.I)


def scx_state(runner):
    """(scheduler, mode) running now, ("", "") for none, None when scxctl is missing or not answering."""
    out = runner.read(["scxctl", "get"])
    if out is None:
        return None
    m = SCX_RUNNING.search(out)
    if not m or "no scx" in out.lower():
        return ("", "")
    return (m.group(1).lower(), (m.group(2) or "auto").lower())


def _this_process():
    """This process the way pkcheck wants it: "pid,start time,uid" (without /proc: the pid alone)."""
    pid = os.getpid()
    try:
        with open("/proc/self/stat") as f:
            started = f.read().rpartition(")")[2].split()[19]
    except (OSError, IndexError):
        return str(pid)
    return "%d,%s,%d" % (pid, started, os.getuid())


def scx_allowed(runner):
    """May this process switch the scheduler without a password? The loader itself would ask for one, on top of
    the game, when the rule 60-yutu-game-scheduler.rules does not cover the person; pkcheck only answers."""
    return runner.run(["pkcheck", "--action-id", SCX_ACTION, "--process", _this_process()]) == 0


def scx_enter(runner, want, saved):
    now = scx_state(runner)
    if now is None or now[0] == want or not scx_allowed(runner):
        return
    verb = "switch" if now[0] else "start"
    if runner.run(["scxctl", verb, "--sched", want, "--mode", "gaming"]) != 0:
        after = scx_state(runner)
        if after is None or after[0] != want:        # refused: there is nothing to put back after the game
            return
    saved["scx"] = list(now)


def scx_leave(runner, saved):
    old = saved.get("scx")
    if old is None or not scx_allowed(runner):
        return
    if old[0]:
        runner.run(["scxctl", "switch", "--sched", old[0], "--mode", old[1] or "auto"])
    else:
        runner.run(["scxctl", "stop"])


def _askaroo_set(runner, on):
    runner.run(["gdbus", "call", "--session", "--dest", "org.yutu.Askaroo", "--object-path", "/org/yutu/Askaroo",
                "--method", "org.yutu.Askaroo1.SetOn", "true" if on else "false"])


class Hooks:
    """The side effects of entering and leaving game mode. Tests replace this."""

    def __init__(self, runner=None, environ=None):
        self.runner = runner or A.Runner()
        self.environ = environ

    def enter(self, look, saved):
        A.apply(look, game=True, runner=self.runner, environ=self.environ)
        phase = look["performance"]["game_phase"]
        if phase != "off":
            old = _ppd(self.runner, "get")
            want = "performance" if phase == "gibbous" and on_ac() else "balanced"
            if want == "performance" and "performance:" not in (_ppd(self.runner, "list") or ""):
                want = "balanced"
            if old and old != want:
                saved["phase"] = old
                self.runner.run(["powerprofilesctl", "set", want])
        if look["performance"].get("game_scheduler", "off") != "off":
            scx_enter(self.runner, look["performance"]["game_scheduler"], saved)
        if "askaroo" in look["performance"]["drop"]:
            if A.askaroo_shown(self.runner) is True:          # never starts him, as a question to his bus name does
                saved["askaroo_on"] = True
                _askaroo_set(self.runner, False)

    def leave(self, look, saved):
        A.apply(look, game=False, runner=self.runner, environ=self.environ)
        if saved.get("phase"):
            self.runner.run(["powerprofilesctl", "set", saved["phase"]])
        scx_leave(self.runner, saved)
        if saved.get("askaroo_on"):
            if A.askaroo_runs(self.runner):
                _askaroo_set(self.runner, True)
            else:                                            # closed during the game: he stays closed
                A.askaroo_back_on(self.environ)


def hold(reason, hooks=None, environ=None):
    hooks = hooks or Hooks(environ=environ)
    with _locked(environ):
        state = read_state(environ)
        prune(state)
        state["holders"][reason] = time.time()
        if not state["active"]:
            state["active"] = True
            state["saved"] = {}
            _write_state(state, environ)        # desk sees "active" at once and pauses
            hooks.enter(L.load(environ=environ), state["saved"])
        _write_state(state, environ)
    return state


def release(reason, hooks=None, environ=None):
    hooks = hooks or Hooks(environ=environ)
    with _locked(environ):
        state = read_state(environ)
        state["holders"].pop(reason, None)
        prune(state)
        if state["active"] and not state["holders"]:
            saved = state.get("saved", {})
            state = {"active": False, "holders": {}, "saved": {}}
            _write_state(state, environ)
            hooks.leave(L.load(environ=environ), saved)
        else:
            _write_state(state, environ)
    return state


def force_off(hooks=None, environ=None):
    """`moonmirror game off`: end game mode whatever holds it."""
    hooks = hooks or Hooks(environ=environ)
    with _locked(environ):
        state = read_state(environ)
        saved = state.get("saved", {})
        _write_state({"active": False, "holders": {}, "saved": {}}, environ)
        if state["active"]:
            hooks.leave(L.load(environ=environ), saved)


def scheduler_name(sys_root=""):
    """The sched-ext scheduler running now ("lavd"), or "" for the kernel's own. Readable without root."""
    try:
        with open(sys_root + "/sys/kernel/sched_ext/state") as f:
            if f.read().strip() != "enabled":
                return ""
        with open(sys_root + "/sys/kernel/sched_ext/root/ops") as f:
            ops = f.read().strip()
    except OSError:
        return ""
    return re.sub(r"^scx_", "", ops.split("_1.")[0]) if ops else ""


def bar_status(environ=None, sys_root=""):
    s = read_state(environ)
    sched = scheduler_name(sys_root)
    extra = "; processor scheduler: %s" % sched if sched else ""
    if s["active"]:
        return {"text": "🎮", "class": "on",
                "tooltip": "Game mode on: effects paused (%d game%s)%s" % (
                    len(s["holders"]), "" if len(s["holders"]) == 1 else "s", extra)}
    return {"text": "", "class": "off", "tooltip": "Game mode off" + extra}


def plan_text(argv, environ=None, sys_root=""):
    """What `yutu-game --dry-run ...` prints: the command and the extra environment, nothing started."""
    look = L.load(environ=environ)
    cmd, extra = game_command(argv, look, sys_root=sys_root)
    perf = look["performance"]
    lines = ["would run: " + " ".join(shlex.quote(c) for c in cmd)]
    lines += ["with: %s=%s" % kv for kv in sorted(extra.items())]
    lines.append("game mode: effects off (%s), power %s, processor scheduler %s" % (
        ", ".join(perf["drop"]) or "none", perf["game_phase"], perf.get("game_scheduler", "off")))
    return "\n".join(lines)


# ---------------------------------------------------------------- graphics card choice

def gpus(sys_root=""):
    """[(card, vendor id)] from /sys/class/drm, without waking any card."""
    base = sys_root + "/sys/class/drm"
    out = []
    try:
        names = sorted(n for n in os.listdir(base) if re.fullmatch(r"card\d+", n))
    except OSError:
        return out
    for n in names:
        try:
            with open(os.path.join(base, n, "device", "vendor")) as f:
                out.append((n, f.read().strip().lower()))
        except OSError:
            continue
    return out


def game_command(argv, look, sys_root="", which=shutil.which):
    """The command line yutu-game runs: [prime-run] [gamemoderun] argv, plus extra environment."""
    perf = look["performance"]
    env = {}
    prefix = []
    cards = gpus(sys_root)
    vendors = [v for _, v in cards]
    hybrid = len(cards) >= 2 and len(set(vendors)) >= 2
    choice = perf["game_gpu"]
    if hybrid and choice in ("auto", "dedicated"):
        if "0x10de" in vendors and which("prime-run"):
            prefix.append("prime-run")
        elif "0x10de" not in vendors:
            env["DRI_PRIME"] = "1"
    elif hybrid and choice == "integrated":
        env["DRI_PRIME"] = "0"
    # The full-screen game wrapper, opt-in: reports of flicker with HDR above 1440p120 on one maker's cards.
    if perf.get("gamescope") and which("gamescope") and "gamescope" not in argv[:1]:
        prefix += ["gamescope", "-f", "--"]
    if perf["use_gamemode"] and which("gamemoderun"):
        prefix.append("gamemoderun")
    # Per game, never system-wide (pipewire-pulse reads it per program; man pipewire-pulse.conf).
    ms = perf.get("audio_latency_ms", 0)
    if ms:
        env["PULSE_LATENCY_MSEC"] = str(int(ms))
    # A/B switch for ntsync in the game layer (its README names this variable; 1 turns ntsync off).
    if not perf.get("ntsync", True):
        env["PROTON_NO_NTSYNC"] = "1"   # brandlint: ok (the game layer's own variable name)
    return prefix + list(argv), env


STOP_SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)


def _at_terminal():
    """True when a terminal is typing to us: it then sends Ctrl+C to us and the game alike."""
    try:
        return os.tcgetpgrp(0) == os.getpgrp()
    except OSError:
        return False


def _signal_name(num):
    try:
        return signal.Signals(num).name
    except ValueError:
        return "signal %d" % num


def _why(code, stopped):
    if stopped == signal.SIGINT:
        return "stopped by Ctrl+C"
    if stopped:
        return "told to stop (%s)" % _signal_name(stopped)
    if code < 0:
        return "the game was ended by %s" % _signal_name(-code)
    return "the game closed (status %d)" % code


def run_game(argv, environ=None, hooks=None):
    """Run a game inside game mode. Returns its exit status, 128+N when signal N ended it or stopped us.

    A stop signal (Ctrl+C, SIGTERM, a closed terminal) is passed to the game, and game mode goes off once
    the game has ended. SIGKILL cannot be caught: the watcher drops the dead hold within a minute."""
    look = L.load(environ=environ)
    cmd, extra = game_command(argv, look)
    env = dict(os.environ)
    env.update(extra)
    reason = "pid:%d" % os.getpid()
    # At a terminal the game stays in our process group (Ctrl+C and typing keep working). Otherwise it gets
    # its own, so a signal sent to us reaches everything it started.
    own_group = not _at_terminal()
    child = None
    stopped = []

    def forward(num):
        if child is None or child.returncode is not None:
            return
        with contextlib.suppress(OSError):
            if own_group:
                os.killpg(child.pid, num)
            elif num != signal.SIGINT:          # Ctrl+C has reached the game already; a second may force it
                child.send_signal(num)

    def on_stop(num, _frame):
        stopped.append(num)
        forward(num)

    old = {}
    state = None
    try:
        for num in STOP_SIGNALS:
            if signal.getsignal(num) != signal.SIG_IGN:        # nohup and the like stay in force
                old[num] = signal.signal(num, on_stop)
        try:
            hold(reason, hooks=hooks, environ=environ)
            code = 0
            if not stopped:
                child = subprocess.Popen(cmd, env=env, preexec_fn=os.setpgrp if own_group else None)
                if stopped:                                    # it came while the game was starting
                    forward(stopped[0])
                code = child.wait()
        except FileNotFoundError:
            sys.stderr.write("yutu-game: %s not found\n" % cmd[0])
            return 127
        finally:
            state = release(reason, hooks=hooks, environ=environ)
        with contextlib.suppress(OSError):                     # the terminal may be gone
            sys.stderr.write("yutu-game: %s; %s\n" % (
                _why(code, stopped[0] if stopped else None),
                "game mode stays on (still held)" if state["active"] else "game mode off"))
    finally:
        for num, handler in old.items():
            signal.signal(num, handler)
    if stopped:
        return 128 + stopped[0]
    return 128 - code if code < 0 else code


# ---------------------------------------------------------------- watcher (Hyprland events)

def is_game_class(cls, patterns):
    for p in patterns:
        try:
            if re.search(p, cls):
                return True
        except re.error:
            continue
    return False


def parse_event(line):
    name, _, data = line.partition(">>")
    return name, data


class Watcher:
    """Turns Hyprland window events into hold/release calls. Fed line by line, so it is testable."""

    def __init__(self, patterns, hold_fn, release_fn):
        self.patterns = patterns
        self.hold = hold_fn
        self.release = release_fn
        self.games = set()

    def seed(self, clients):
        for c in clients:
            addr = str(c.get("address", "")).replace("0x", "")
            if is_game_class(str(c.get("class", "")), self.patterns):
                self._open(addr)

    def _open(self, addr):
        if addr not in self.games:
            self.games.add(addr)
            self.hold("win:" + addr)

    def feed(self, line):
        name, data = parse_event(line.rstrip("\n"))
        if name == "openwindow":
            parts = data.split(",", 3)
            if len(parts) >= 3 and is_game_class(parts[2], self.patterns):
                self._open(parts[0])
        elif name == "closewindow":
            addr = data.strip()
            if addr in self.games:
                self.games.discard(addr)
                self.release("win:" + addr)


PRUNE_EVERY = 60     # seconds between looks for holders whose game run was killed


def drop_dead(environ=None):
    st = read_state(environ)
    if st["active"] and any(h.startswith("pid:") and not _pid_alive(int(h[4:])) for h in st["holders"]):
        release("pid:0", environ=environ)    # release() prunes dead holders


def hypr_socket(environ=None):
    env = os.environ if environ is None else environ
    sig = env.get("HYPRLAND_INSTANCE_SIGNATURE")
    if not sig:
        return None
    base = env.get("XDG_RUNTIME_DIR", "/run/user/%d" % os.getuid())
    return os.path.join(base, "hypr", sig, ".socket2.sock")


def watch(environ=None):
    path = hypr_socket(environ)
    if not path or not os.path.exists(path):
        sys.stderr.write("moonmirror watch: not inside the Full Moon desktop session\n")
        return 1
    look = L.load(environ=environ)
    w = Watcher(look["performance"]["game_classes"],
                lambda r: hold(r, environ=environ), lambda r: release(r, environ=environ))
    try:
        out = subprocess.run(["hyprctl", "clients", "-j"], capture_output=True, text=True, timeout=5).stdout
        w.seed(json.loads(out or "[]"))
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.connect(path)
    buf = b""
    check = time.monotonic() + PRUNE_EVERY
    try:
        while True:
            # Wake at most once a minute without events, only to drop holders of crashed games. The minute
            # runs on through events: a busy desktop is never quiet that long.
            ready, _, _ = select.select([sock], [], [], max(0, check - time.monotonic()))
            if time.monotonic() >= check:
                drop_dead(environ)
                check = time.monotonic() + PRUNE_EVERY
            if not ready:
                continue
            chunk = sock.recv(65536)
            if not chunk:
                return 0       # Hyprland quit
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                w.feed(line.decode("utf-8", "replace"))
    finally:
        sock.close()
        for addr in list(w.games):
            release("win:" + addr, environ=environ)
