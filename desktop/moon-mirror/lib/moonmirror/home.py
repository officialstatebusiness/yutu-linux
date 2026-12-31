"""The switch between the two homes: the game menu and the desktop (design section 9).

Four parts, standard library only, so the menu and the dock can import this file with no GTK:

* the state helper: the saved mode in ~/.local/state/yutu/home.json (one writer: `moonmirror home`) and the live
  state in $XDG_RUNTIME_DIR/yutu/home.json (mode in force, the menu's state, `covering`), both written atomically,
  the live file under one lock (the hold and release pattern of game.py);
* plan(now, want, facts): pure. The ordered steps of one switch, with what to do instead when a step fails.
  Every path, failures included, ends with a bar or a menu on screen;
* run(steps, io): carries a plan out through `io` (SystemIO by default: argument lists only, no shell). No step
  reloads the compositor's configuration and no look file is written;
* pieces(eff, live, saved): whether the bar, the dock and the desk process should run.

Nothing here runs at import time but definitions. No timers, threads or polling: the runner's only waits are
single blocking reads with the timeouts the plan gives.
"""

import contextlib
import errno
import fcntl
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time
import typing

# ---------------------------------------------------------------- words and limits (9.1 to 9.5)

MODE_MENU = "menu"
MODE_DESKTOP = "desktop"
MODES = (MODE_MENU, MODE_DESKTOP)

MENU_OFF = "off"
MENU_STARTING = "starting"
MENU_SHOWN = "shown"
MENU_HIDDEN = "hidden"
MENU_STATES = (MENU_OFF, MENU_STARTING, MENU_SHOWN, MENU_HIDDEN)

START_MENU = "menu"          # home.start_in (8.4): the same spellings as the contract's model.HOME_KEYS
START_DESKTOP = "desktop"
START_LAST = "last"

GRACE_S = 4.0                # D11: at login the bar and dock appear only if the menu has not drawn by then
ANSWER_S = 3.0               # 9.5: a menu that does not answer within this is stopped
CRASH_LIMIT = 3              # 9.5: 3 crashes in 60 s
CRASH_WINDOW_S = 60
STOP_S = 1.0                 # 9.5, 12.2: a stopped menu gets this long to exit, then it is killed, so a frozen menu
                             # is gone within 5 s of SUPER + SHIFT + H (3 s ping + the bar's start + this)
NOTICE = "The game menu could not start. You are on the desktop."

MENU_UNIT = "yutu-terrace.service"
DESK_UNIT = "moonmirror-desk.service"
BAR_PROGRAM = "waybar"       # the bar process apply.py starts today
# Its layer's namespace in the compositor's openlayer event: the "name" render.waybar_config() writes, or the program's
# own name for a hand-made bar without one.
BAR_NAMESPACES = ("yutu-bar", BAR_PROGRAM)
LOOK_DOCK_NAMESPACE = "yutu-dock"      # the look's own dock, which the same process draws
# Inside a systemd service (the one-shot fallback unit of 10.1) a child of ours lives in that unit's control group
# and is killed when the unit ends, so there the bar is started as its own transient unit of the user manager.
BAR_UNIT_ARGV = ("systemd-run", "--user", "--collect", "--quiet", "--service-type=exec", "--", BAR_PROGRAM)
NOTICE_APP = "Game menu"

# The menu's socket (CONTRACT.md section 5): one request line, one reply line.
SOCKET_NAME = "yutu-terrace.sock"
REQUEST_SHOW_WAIT = "show wait"
REQUEST_LEAVE = "leave"
REQUEST_PING = "ping"
REPLY_DRAWN = "drawn"
REPLY_DONE = "done"
REPLY_PONG = "pong"

MAX_STATE_BYTES = 4096       # both home files are a few dozen bytes; anything bigger is treated as broken
MAX_REPLY_BYTES = 4096
MAX_REQUEST_BYTES = 512
MAX_EVENT_BUFFER = 64 * 1024
MAX_OUTPUT_CHARS = 64 * 1024

DESK_WALLPAPERS = ("video", "gif", "shader")    # apply.needs_desk: moving wallpapers need the desk process

# ---------------------------------------------------------------- steps (9.3, 9.4)

STEP_SAVE_MODE = "save-mode"
STEP_LIVE_MODE = "live-mode"
STEP_START_MENU = "start-menu"
STEP_SHOW_MENU = "show-menu"     # asks "show wait"; timeout 0 = no limit
STEP_COVER = "cover"
STEP_UNCOVER = "uncover"
STEP_STOP_BAR = "stop-bar"
STEP_START_BAR = "start-bar"     # waits for the bar's layer to open
STEP_STOP_DESK = "stop-desk"
STEP_START_DESK = "start-desk"
STEP_LEAVE_MENU = "leave-menu"   # asks "leave", wants "done" within ANSWER_S
STEP_STOP_MENU = "stop-menu"     # systemctl stop, at most STOP_S, then the unit is killed
STEP_NOTICE = "notice"
STEPS = (STEP_SAVE_MODE, STEP_LIVE_MODE, STEP_START_MENU, STEP_SHOW_MENU, STEP_COVER, STEP_UNCOVER, STEP_STOP_BAR,
         STEP_START_BAR, STEP_STOP_DESK, STEP_START_DESK, STEP_LEAVE_MENU, STEP_STOP_MENU, STEP_NOTICE)

_GRACE_CHAIN = (STEP_START_MENU, STEP_SHOW_MENU)


class Live(typing.NamedTuple):
    """The live file: the mode in force now (None when unknown), the menu's state and `covering`."""
    mode: typing.Optional[str]
    menu: str
    covering: bool


class Pieces(typing.NamedTuple):
    bar: bool
    dock: bool
    desk: bool


class Now(typing.NamedTuple):
    """Where the switch starts: the mode in force, the menu's state, `covering`, and whether the bar is up."""
    mode: typing.Optional[str]
    menu: str
    covering: bool
    bar_up: bool


class Facts(typing.NamedTuple):
    menu_running: bool      # the menu's service is active
    menu_drawn: bool        # it has drawn and is shown
    menu_answers: bool      # it answered "ping" within ANSWER_S (meaningless when it is not running)
    crashes: int            # CRASH_LIMIT or more: it has failed and may not be started again now
    at_login: bool          # the first switch of a session: the GRACE_S rule of D11 applies
    live_only: bool         # --live: the saved mode is left alone
    keep_bar: bool          # home.menu_hides_bar is off
    keep_dock: bool         # home.menu_hides_dock is off
    desk_wanted: bool       # the look wants the desk process on the desktop
    bar_wanted: bool        # the look wants the bar on the desktop (today's want_bar rule)


class Step(typing.NamedTuple):
    """One step. When it fails and `on_fail` is not empty, the runner carries out `on_fail` instead of the rest of
    the plan; when `on_fail` is empty, the failure is noted and the plan goes on."""
    action: str
    arg: str = ""
    timeout_s: float = 0.0
    on_fail: tuple = ()


# ---------------------------------------------------------------- paths

def _env(environ):
    return os.environ if environ is None else environ


def _home_dir(env):
    value = env.get("HOME") or ""
    return value if os.path.isabs(value) else None


def _runtime_dir(env):
    value = env.get("XDG_RUNTIME_DIR") or ""
    return value if os.path.isabs(value) else None


def saved_path(environ=None):
    """~/.local/state/yutu/home.json, exactly where 9.2 puts it; None when HOME is not an absolute path."""
    home = _home_dir(_env(environ))
    return os.path.join(home, ".local", "state", "yutu", "home.json") if home else None


def live_path(environ=None):
    """$XDG_RUNTIME_DIR/yutu/home.json; None without a runtime folder (then the live state is not kept)."""
    run = _runtime_dir(_env(environ))
    return os.path.join(run, "yutu", "home.json") if run else None


def lock_path(environ=None):
    run = _runtime_dir(_env(environ))
    return os.path.join(run, "yutu", "home.lock") if run else None


def socket_path(environ=None):
    run = _runtime_dir(_env(environ))
    return os.path.join(run, SOCKET_NAME) if run else None


# ---------------------------------------------------------------- the state helper (9.2)

def _read_small_json(path):
    """A small JSON object from `path`, or None when it is missing, not a plain file, a link, too big, or not a
    JSON object. Never raises for bad data."""
    if not path:
        return None
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0)
    try:
        fd = os.open(path, flags)
    except OSError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_STATE_BYTES:
            return None
        raw = os.read(fd, MAX_STATE_BYTES + 1)
    except OSError:
        return None
    finally:
        os.close(fd)
    if len(raw) > MAX_STATE_BYTES:
        return None
    try:
        data = json.loads(raw.decode("utf-8", errors="replace"))
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _write_atomic(path, data):
    """Write `data` as JSON to a temporary file in the same folder, flush, fsync, then os.replace it into place
    (mode 0600). The old file stays whole if anything fails."""
    folder = os.path.dirname(path)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".home-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, sort_keys=True)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_saved(environ=None):
    """The saved mode, "menu" or "desktop"; None when missing or not valid."""
    data = _read_small_json(saved_path(environ))
    mode = data.get("mode") if data else None
    return mode if mode in MODES else None


def write_saved(mode, environ=None):
    """Atomic. Raises ValueError for a bad mode, OSError when it cannot write."""
    if mode not in MODES:
        raise ValueError("not a mode: %r" % (mode,))
    path = saved_path(environ)
    if not path:
        raise OSError(errno.ENOENT, "no home folder")
    _write_atomic(path, {"mode": mode})
    return path


DEFAULT_LIVE = Live(mode=None, menu=MENU_OFF, covering=False)


def _live_of(data):
    if not data:
        return DEFAULT_LIVE
    mode = data.get("mode")
    menu = data.get("menu")
    return Live(mode=mode if mode in MODES else None,
                menu=menu if menu in MENU_STATES else MENU_OFF,
                covering=data.get("covering") is True)


def read_live(environ=None):
    """The live state. Missing, unreadable or broken reads as Live(None, "off", False): the dock shows."""
    return _live_of(_read_small_json(live_path(environ)))


@contextlib.contextmanager
def _locked(environ=None):
    path = lock_path(environ)
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    fd = os.open(path, flags, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def update_live(environ=None, mode=None, menu=None, covering=None):
    """Change the given fields of the live state (None = leave it) under the lock, atomically. Returns the new
    Live. Without a runtime folder nothing is written and the default comes back. Raises ValueError for a bad
    value, OSError when it cannot write."""
    if mode is not None and mode not in MODES:
        raise ValueError("not a mode: %r" % (mode,))
    if menu is not None and menu not in MENU_STATES:
        raise ValueError("not a menu state: %r" % (menu,))
    if covering is not None and not isinstance(covering, bool):
        raise ValueError("covering must be True or False")
    path = live_path(environ)
    if not path:
        return DEFAULT_LIVE
    with _locked(environ):
        old = read_live(environ)
        new = Live(mode=old.mode if mode is None else mode,
                   menu=old.menu if menu is None else menu,
                   covering=old.covering if covering is None else covering)
        _write_atomic(path, {"mode": new.mode, "menu": new.menu, "covering": new.covering})
    return new


# ---------------------------------------------------------------- the look's say (8.4) and pieces() (9.3)

def _get(eff, *keys):
    node = eff
    for key in keys:
        if not isinstance(node, dict):
            return None
        node = node.get(key)
    return node


def home_switch(eff, name, default=True):
    """A home.* switch from a look dict, nested {"home": {name: ...}} or flat {"home.name": ...}."""
    value = _get(eff, "home", name)
    if value is None and isinstance(eff, dict):
        value = eff.get("home." + name)
    return value if isinstance(value, bool) else default


def start_in(eff):
    value = _get(eff, "home", "start_in")
    if value is None and isinstance(eff, dict):
        value = eff.get("home.start_in")
    return value if value in (START_MENU, START_DESKTOP, START_LAST) else START_DESKTOP


def bar_wanted(eff):
    """Today's want_bar rule (apply.py): the bar runs when the bar or its dock part is enabled. A look that says
    nothing counts as enabled, so a broken look never leaves the screen bare."""
    def on(group):
        value = _get(eff, group, "enabled")
        return value if isinstance(value, bool) else True
    return on("bar") or on("dock")


def bar_layers(eff):
    """The layer names that show that the bar process is on screen. With the bar off and the look's own dock on, that
    process opens the dock's layer only."""
    if _get(eff, "bar", "enabled") is False and _get(eff, "dock", "enabled") is not False:
        return (LOOK_DOCK_NAMESPACE,)
    return BAR_NAMESPACES


def desk_wanted(eff):
    """apply.needs_desk, repeated here so this file needs nothing but the standard library."""
    return _get(eff, "wallpaper", "kind") in DESK_WALLPAPERS or bool(_get(eff, "widgets", "show"))


def start_mode(start_in, saved):  # the contract's name; it hides start_in() only inside this function
    """Where a login starts: "last" gives the saved mode, the desktop when there is none."""
    if start_in == START_MENU:
        return MODE_MENU
    if start_in == START_LAST and saved in MODES:
        return saved
    return MODE_DESKTOP


def _mode_of(live, saved):
    if live.mode in MODES:
        return live.mode
    return saved if saved in MODES else MODE_DESKTOP


def pieces(eff, live, saved=None):
    """Should the bar, the dock and the desk process run? Desktop mode: today's want_bar rule, the dock shown,
    the desk as the look says. Game-menu mode: the bar only when home.menu_hides_bar is off, the dock shown only
    while the menu is not covering or when home.menu_hides_dock is off, no desk. Pure."""
    if not isinstance(live, Live):
        live = DEFAULT_LIVE
    bar = bar_wanted(eff)
    if _mode_of(live, saved) == MODE_DESKTOP:
        return Pieces(bar=bar, dock=True, desk=desk_wanted(eff))
    return Pieces(bar=bar and not home_switch(eff, "menu_hides_bar"),
                  dock=(not live.covering) or not home_switch(eff, "menu_hides_dock"),
                  desk=False)


# ---------------------------------------------------------------- plan() (9.3, 9.4, 9.5)

def _desk_step(facts):
    return Step(STEP_START_DESK) if facts.desk_wanted else Step(STEP_STOP_DESK)


def _desktop_fallback(facts, stop_menu=False, notice=True):
    """The menu cannot be had: the desktop in the live state only (the saved mode is kept), and the notice."""
    rest = [Step(STEP_LIVE_MODE, MODE_DESKTOP), Step(STEP_UNCOVER)]
    if stop_menu:
        rest.append(Step(STEP_STOP_MENU))
    rest.append(_desk_step(facts))
    if notice:
        rest.append(Step(STEP_NOTICE, NOTICE))
    if not facts.bar_wanted:
        return tuple(rest)
    # The bar is the only cover left here: one more try when the first start fails.
    retry = (Step(STEP_START_BAR, timeout_s=GRACE_S),) + tuple(rest)
    return (Step(STEP_START_BAR, timeout_s=GRACE_S, on_fail=retry),) + tuple(rest)


def _hung(now, facts):
    """9.5: the menu "hangs while it covers the screen": it runs, is on screen (covering, or shown as the launcher)
    and did not answer the ping within ANSWER_S. A menu that is running but not yet on screen and silent is still
    starting (READY goes out before GTK has loaded): a slow first start is not a failure, so it is never stopped."""
    return facts.menu_running and not facts.menu_answers and (now.covering or now.menu == MENU_SHOWN)


def _to_menu(now, facts):
    hung = _hung(now, facts)
    if facts.crashes >= CRASH_LIMIT or hung:
        return _desktop_fallback(facts, stop_menu=True)
    fallback = _desktop_fallback(facts)
    finish = [Step(STEP_COVER)]
    if not facts.keep_bar:
        finish.append(Step(STEP_STOP_BAR))
    finish.append(Step(STEP_STOP_DESK))
    steps = [] if facts.live_only else [Step(STEP_SAVE_MODE, MODE_MENU)]
    steps.append(Step(STEP_LIVE_MODE, MODE_MENU))
    if facts.at_login or not (now.bar_up or facts.menu_drawn):
        # D11: the menu has GRACE_S to draw (counted from its start). If it has not, the bar and dock come up so
        # the screen is usable, and the menu is still waited for with no limit: a slow start is not a failure.
        # The same holds whenever neither the bar nor the menu is on screen (9.3: never longer than the grace).
        slow = []
        if facts.bar_wanted:
            slow.append(Step(STEP_START_BAR, timeout_s=GRACE_S))
        slow += [Step(STEP_UNCOVER),
                 Step(STEP_START_MENU, on_fail=fallback),
                 Step(STEP_SHOW_MENU, REQUEST_SHOW_WAIT, 0.0, on_fail=fallback)]
        slow = tuple(slow + finish)
        if not facts.menu_running:
            steps.append(Step(STEP_START_MENU, timeout_s=GRACE_S, on_fail=slow))
        steps.append(Step(STEP_SHOW_MENU, REQUEST_SHOW_WAIT, GRACE_S, on_fail=slow))
    else:
        if not facts.menu_running:
            steps.append(Step(STEP_START_MENU, on_fail=fallback))
        steps.append(Step(STEP_SHOW_MENU, REQUEST_SHOW_WAIT, 0.0, on_fail=fallback))
    return tuple(steps + finish)


def _keep_menu(now, facts, hung):
    """The bar could not start: keep (or bring back) the menu, and change no mode."""
    steps = []
    if hung:
        steps.append(Step(STEP_STOP_MENU))
    if hung or not facts.menu_running:
        steps.append(Step(STEP_START_MENU, on_fail=(Step(STEP_UNCOVER),)))
    steps.append(Step(STEP_SHOW_MENU, REQUEST_SHOW_WAIT, 0.0, on_fail=(Step(STEP_UNCOVER),)))
    if now.mode == MODE_MENU:
        steps += [Step(STEP_LIVE_MODE, MODE_MENU), Step(STEP_COVER)]
    return tuple(steps)


def _to_desktop(now, facts):
    hung = _hung(now, facts)
    crashed = facts.crashes >= CRASH_LIMIT
    steps = []
    if facts.bar_wanted and not now.bar_up:
        steps.append(Step(STEP_START_BAR, timeout_s=GRACE_S, on_fail=_keep_menu(now, facts, hung)))
    if not facts.live_only:
        steps.append(Step(STEP_SAVE_MODE, MODE_DESKTOP))
    steps += [Step(STEP_LIVE_MODE, MODE_DESKTOP), Step(STEP_UNCOVER)]
    after = [_desk_step(facts)]
    if facts.bar_wanted and now.bar_up:
        # Another press may be on its way to the menu and stop the bar that was up when the facts were read. A bar that
        # still runs is left alone (one look at the processes).
        after.insert(0, Step(STEP_START_BAR, timeout_s=GRACE_S))
    if crashed:
        after.append(Step(STEP_NOTICE, NOTICE))
    if hung or crashed:
        steps.append(Step(STEP_STOP_MENU))       # a failed unit: stopping it marks the live state "off"
    elif facts.menu_running and (now.menu == MENU_SHOWN or now.covering):
        # On screen and silent on "leave": it hangs over the desktop, so it is stopped (9.5).
        steps.append(Step(STEP_LEAVE_MENU, REQUEST_LEAVE, ANSWER_S,
                          on_fail=(Step(STEP_STOP_MENU),) + tuple(after)))
    else:
        # Not on screen, or not even running when the facts were read: it is asked all the same. After a crash systemd
        # may start it again while the bar comes up, and until the mode is written it would show itself. With no menu
        # there the request is refused at once. A silent start is never stopped (9.5).
        steps.append(Step(STEP_LEAVE_MENU, REQUEST_LEAVE, ANSWER_S, on_fail=tuple(after)))
    return tuple(steps + after)


def plan(now, want, facts):
    """The ordered steps from `now` to the mode `want`, given `facts`. Pure: no files, no processes.

    To the menu: start it if needed, "show wait", only then `cover` (the dock hides) and stop the bar and the desk
    beneath it. To the desktop: start the bar and wait for its layer, un-hide the dock, the menu leaves (stopped
    when it does not answer within ANSWER_S), then the desk. A menu that crashed CRASH_LIMIT times or does not
    answer gives the desktop in the live state only, with NOTICE."""
    if want not in MODES:
        raise ValueError("not a mode: %r" % (want,))
    if want == MODE_MENU:
        return _to_menu(now, facts)
    return _to_desktop(now, facts)


def flatten(steps):
    """Every step of a plan, on_fail branches included, depth first."""
    out = []
    for step in steps:
        out.append(step)
        out.extend(flatten(step.on_fail))
    return out


# ---------------------------------------------------------------- the runner

def run(steps, io, environ=None, clock=None):
    """Carry out a plan through `io`, which has service(verb, unit, timeout_s) -> bool, ask_menu(line,
    timeout_s) -> str or None, start_bar(timeout_s) -> bool, stop_bar() -> bool, desk(on) -> bool and
    notice(text) -> bool. Returns True when every step succeeded, a failed step counting as succeeded when its
    on_fail branch did (a slow menu at login is not a failure). A fallback to the desktop also "succeeds": the
    caller compares the live mode with the one it wanted.

    Consecutive start-menu and show-menu steps with a timeout share one clock, so "drawn within GRACE_S" counts
    from the menu's start."""
    state = {"deadline": None, "clock": clock or time.monotonic}
    return _run_steps(tuple(steps), io, environ, state)


def _run_steps(steps, io, environ, state):
    """True when every step went well or a failed step's on_fail branch went well in its place."""
    good = True
    for step in steps:
        if _do(step, io, environ, state):
            continue
        if step.on_fail:
            return _run_steps(tuple(step.on_fail), io, environ, state) and good
        good = False
    return good


def _timeout_for(step, state):
    """The timeout to give this step, or None when its share of the grace is already spent."""
    if step.action in _GRACE_CHAIN and step.timeout_s > 0:
        now = state["clock"]()
        if state["deadline"] is None:
            state["deadline"] = now + step.timeout_s
        left = min(step.timeout_s, state["deadline"] - now)
        return left if left > 0 else None
    state["deadline"] = None
    return step.timeout_s


def _note_live(environ, **fields):
    try:
        update_live(environ, **fields)
    except (OSError, ValueError):
        pass


def _do(step, io, environ, state):
    timeout = _timeout_for(step, state)
    if timeout is None:
        return False
    action = step.action
    try:
        if action == STEP_SAVE_MODE:
            write_saved(step.arg, environ)
            return True
        if action == STEP_LIVE_MODE:
            update_live(environ, mode=step.arg)
            return True
        if action == STEP_COVER:
            update_live(environ, menu=MENU_SHOWN, covering=True)
            return True
        if action == STEP_UNCOVER:
            update_live(environ, covering=False)
            return True
        if action == STEP_START_MENU:
            clear = getattr(io, "clear_old_failure", None)
            if clear:
                clear(MENU_UNIT)
            return bool(io.service("start", MENU_UNIT, timeout))
        if action == STEP_STOP_MENU:
            ok = bool(io.service("stop", MENU_UNIT, step.timeout_s or STOP_S))
            if ok:
                _note_live(environ, menu=MENU_OFF, covering=False)
            return ok
        if action == STEP_SHOW_MENU:
            return io.ask_menu(step.arg or REQUEST_SHOW_WAIT, timeout) == REPLY_DRAWN
        if action == STEP_LEAVE_MENU:
            ok = io.ask_menu(step.arg or REQUEST_LEAVE, timeout or ANSWER_S) == REPLY_DONE
            if ok:
                _note_live(environ, menu=MENU_HIDDEN, covering=False)
            return ok
        if action == STEP_START_BAR:
            return bool(io.start_bar(timeout))
        if action == STEP_STOP_BAR:
            return bool(io.stop_bar())
        if action == STEP_START_DESK:
            return bool(io.desk(True))
        if action == STEP_STOP_DESK:
            return bool(io.desk(False))
        if action == STEP_NOTICE:
            return bool(io.notice(step.arg or NOTICE))
    except Exception:            # one broken step must never stop the rest of a switch
        return False
    return False


# ---------------------------------------------------------------- the real io

_UNIT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9@._-]{0,200}\.service$")
_SERVICE_VERBS = ("start", "stop", "is-active", "is-failed")
CODE_TIMED_OUT = 124
CODE_NOT_FOUND = 127


def subprocess_run(argv, timeout_s=0.0):
    """Run one program from an argument list (never a shell). Returns (exit code, standard output text)."""
    if not argv or not shutil.which(argv[0]):
        return CODE_NOT_FOUND, ""
    try:
        done = subprocess.run(list(argv), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=timeout_s or None, check=False)
    except subprocess.TimeoutExpired:
        return CODE_TIMED_OUT, ""
    except OSError:
        return 126, ""
    out = (done.stdout or b"")[:MAX_OUTPUT_CHARS].decode("utf-8", errors="replace")
    return done.returncode, out


def subprocess_spawn(argv):
    """Start a program from an argument list in its own session, detached. Returns False when it cannot."""
    if not argv or not shutil.which(argv[0]):
        return False
    try:
        subprocess.Popen(list(argv), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        return False
    return True


def _read_line(sock, timeout_s, limit, clock=time.monotonic):
    """One line from `sock` within `timeout_s` (0 = no limit), or None. At most `limit` bytes are kept."""
    deadline = clock() + timeout_s if timeout_s else None
    buf = b""
    while b"\n" not in buf:
        if deadline is not None:
            left = deadline - clock()
            if left <= 0:
                return None
            sock.settimeout(left)
        else:
            sock.settimeout(None)
        try:
            chunk = sock.recv(1024)
        except (OSError, socket.timeout):
            return None
        if not chunk:
            break
        buf += chunk
        if len(buf) > limit:
            return None
    if not buf:
        return None
    return buf.split(b"\n", 1)[0].decode("utf-8", errors="replace").strip()


def wait_for_line(sock, wanted, timeout_s, clock=time.monotonic):
    """Read event lines from `sock` until one is among `wanted` (a collection of lines); False on timeout, close or
    error."""
    deadline = clock() + timeout_s if timeout_s else None
    buf = b""
    want = {line.encode("utf-8") for line in wanted}
    while True:
        while b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            if line.strip() in want:
                return True
        if len(buf) > MAX_EVENT_BUFFER:
            buf = b""
        if deadline is not None:
            left = deadline - clock()
            if left <= 0:
                return False
            sock.settimeout(left)
        else:
            sock.settimeout(None)
        try:
            chunk = sock.recv(4096)
        except (OSError, socket.timeout):
            return False
        if not chunk:
            return False
        buf += chunk


class SystemIO:
    """The real io for run(): systemd user units, the menu's socket, the bar process and one notice. Every program
    is an argument list run through `run(argv, timeout_s) -> (code, out)` and `spawn(argv) -> bool`, which tests
    replace. layers = the names to wait for when the bar starts (bar_layers). Nothing here reloads the compositor's
    configuration."""

    def __init__(self, run=None, spawn=None, environ=None, clock=None, layers=BAR_NAMESPACES):
        self._run = run or subprocess_run
        self._spawn = spawn or subprocess_spawn
        self._environ = environ
        self._clock = clock or time.monotonic
        self._layers = tuple(layers)
        self._old_failure = False      # crashes() saw one that no longer counts

    def service(self, verb, unit, timeout_s=0.0):
        """systemctl --user VERB UNIT. A stop that has not finished within timeout_s (a frozen menu that catches
        the stop signal would otherwise keep covering the screen for the unit's whole stop timeout) is ended by
        killing the unit's processes; the stop job then finishes by itself."""
        if verb not in _SERVICE_VERBS or not _UNIT_RE.match(unit or ""):
            return False
        code, _ = self._run(["systemctl", "--user", verb, unit], timeout_s)
        if code == CODE_TIMED_OUT and verb == "stop" and timeout_s:
            code, _ = self._run(["systemctl", "--user", "kill", "--signal=SIGKILL", unit], ANSWER_S)
        return code == 0

    def crashes(self, unit):
        """CRASH_LIMIT when the unit has failed (systemd's limit of 3 starts in 90 s) within CRASH_WINDOW_S, else 0."""
        if not _UNIT_RE.match(unit or ""):
            return 0
        code, out = self._run(["systemctl", "--user", "show", "-p", "ActiveState",
                               "-p", "StateChangeTimestampMonotonic", unit], ANSWER_S)
        if code != 0:
            return 0
        values = {}
        for line in out.splitlines()[:16]:
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip()
        if values.get("ActiveState") != "failed":
            return 0
        try:
            since_us = int(values.get("StateChangeTimestampMonotonic", ""))
        except ValueError:
            return 0
        age_us = int(self._clock() * 1000000) - since_us
        self._old_failure = since_us > 0 and age_us > CRASH_WINDOW_S * 1000000
        return CRASH_LIMIT if since_us > 0 and 0 <= age_us <= CRASH_WINDOW_S * 1000000 else 0

    def clear_old_failure(self, unit):
        """Before a start of the menu: a failure that crashes() found older than CRASH_WINDOW_S is forgotten, and with it
        systemd's count of starts. That count covers 90 s, so it would still refuse a start that crashes() allows. No
        program runs when there was no such failure."""
        if self._old_failure:
            self._old_failure = False
            self._run(["systemctl", "--user", "reset-failed", unit], ANSWER_S)

    def ask_menu(self, line, timeout_s):
        """Send one request line to the menu and return its one reply line, or None (no menu, no answer in time,
        or anything odd). timeout_s 0 = no limit."""
        path = socket_path(self._environ)
        data = (line or "").encode("utf-8")
        if not path or not data or b"\n" in data or len(data) >= MAX_REQUEST_BYTES:
            return None
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.settimeout(timeout_s or None)
            sock.connect(path)
            sock.sendall(data + b"\n")
            return _read_line(sock, timeout_s, MAX_REPLY_BYTES, self._clock)
        except (OSError, socket.timeout):
            return None
        finally:
            sock.close()

    def bar_up(self):
        code, _ = self._run(["pgrep", "-x", BAR_PROGRAM], ANSWER_S)
        return code == 0

    def _events(self):
        env = _env(self._environ)
        run_dir = _runtime_dir(env)
        sig = env.get("HYPRLAND_INSTANCE_SIGNATURE") or ""
        if not run_dir or not sig or sig != os.path.basename(sig) or sig in (".", ".."):
            return None
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.settimeout(ANSWER_S)
            sock.connect(os.path.join(run_dir, "hypr", sig, ".socket2.sock"))
        except (OSError, socket.timeout):
            sock.close()
            return None
        return sock

    def _spawn_bar(self):
        """Start the bar so that it outlives this process. Inside a systemd service (INVOCATION_ID is set, as in
        the one-shot fallback unit) it becomes its own transient unit: a plain child would sit in the service's
        control group and be killed when the one-shot ends, leaving neither a bar nor a menu."""
        if _env(self._environ).get("INVOCATION_ID"):
            code, _ = self._run(list(BAR_UNIT_ARGV), ANSWER_S)
            if code != CODE_NOT_FOUND:            # no systemd-run at all: the plain start below
                return code == 0
        return bool(self._spawn([BAR_PROGRAM]))

    def start_bar(self, timeout_s):
        """Start the bar unless it runs, then wait for its layer to open (one blocking read, at most
        timeout_s). After the wait the bar counts as up if its process runs."""
        if self.bar_up():
            return True
        events = self._events()
        try:
            if not self._spawn_bar():
                return False
            if events is None:
                return True
            if wait_for_line(events, ["openlayer>>" + n for n in self._layers], timeout_s or GRACE_S, self._clock):
                return True
        finally:
            if events is not None:
                events.close()
        return self.bar_up()

    def stop_bar(self):
        code, _ = self._run(["pkill", "-x", BAR_PROGRAM], ANSWER_S)
        if code not in (0, 1):            # 1: there was none
            return False
        if code == 0:
            # Wait for it to be gone, so a quick switch back never finds a bar that is about to exit.
            self._run(["pidwait", "-x", BAR_PROGRAM], ANSWER_S)
        return True

    def desk(self, on):
        return self.service("start" if on else "stop", DESK_UNIT, 0.0)

    def notice(self, text):
        code, _ = self._run(["notify-send", "-a", NOTICE_APP, "--", text], ANSWER_S)
        return code == 0


# ---------------------------------------------------------------- facts, login and the command

def _bar_up(io):
    probe = getattr(io, "bar_up", None)
    try:
        return bool(probe()) if probe else False
    except Exception:
        return False


def gather(eff, io, environ=None, at_login=False, live_only=False):
    """Now and Facts for a switch, read from the live state and the running system through `io`."""
    live = read_live(environ)
    saved = read_saved(environ)
    running = bool(io.service("is-active", MENU_UNIT, ANSWER_S))
    answers = running and io.ask_menu(REQUEST_PING, ANSWER_S) == REPLY_PONG
    count = getattr(io, "crashes", None)
    crashes = int(count(MENU_UNIT)) if count else 0
    now = Now(mode=_mode_of(live, saved), menu=live.menu, covering=live.covering, bar_up=_bar_up(io))
    facts = Facts(menu_running=running, menu_drawn=running and live.menu == MENU_SHOWN, menu_answers=answers,
                  crashes=crashes, at_login=at_login, live_only=live_only,
                  keep_bar=not home_switch(eff, "menu_hides_bar"), keep_dock=not home_switch(eff, "menu_hides_dock"),
                  desk_wanted=desk_wanted(eff), bar_wanted=bar_wanted(eff))
    return now, facts


def login_start(eff, io=None, environ=None):
    """The first switch of a session: to the mode home.start_in names, with the GRACE_S rule of D11."""
    io = io or SystemIO(environ=environ, layers=bar_layers(eff))
    want = start_mode(start_in(eff), read_saved(environ))
    now, facts = gather(eff, io, environ, at_login=True)
    return _switch(now, want, facts, io, environ)


def _switch(now, want, facts, io, environ):
    """Plan and run; True only when every step went well and the live state shows the wanted mode (a fallback
    to the desktop is not success)."""
    ok = run(plan(now, want, facts), io, environ)
    return ok and read_live(environ).mode in (want, None)


def _effective_look(environ):
    try:
        from . import look as L          # here, not at the top: this file must import with nothing but stdlib
        from . import render as R
        return R.effective(L.load(environ=environ), False)
    except Exception:
        return {}


USAGE = "usage: moonmirror home menu | desktop | toggle | status [--live]"


def main(argv=None, io=None, environ=None, eff=None):
    """`moonmirror home menu|desktop|toggle|status [--live]`. --live changes only the live state."""
    args = list(sys.argv[1:] if argv is None else argv)
    live_only = "--live" in args
    words = [a for a in args if a != "--live"]
    if len(words) != 1 or words[0] not in ("menu", "desktop", "toggle", "status"):
        sys.stderr.write(USAGE + "\n")
        return 2
    word = words[0]
    if word == "status":
        live = read_live(environ)
        print("saved mode: %s" % (read_saved(environ) or "none"))
        print("mode now: %s" % (live.mode or "unknown"))
        print("game menu: %s%s" % (live.menu, ", covering the screen" if live.covering else ""))
        return 0
    if eff is None:
        eff = _effective_look(environ)
    io = io or SystemIO(environ=environ, layers=bar_layers(eff))
    now, facts = gather(eff, io, environ, live_only=live_only)
    if word == "toggle":
        want = MODE_DESKTOP if now.mode == MODE_MENU else MODE_MENU
    else:
        want = word
    return 0 if _switch(now, want, facts, io, environ) else 1
