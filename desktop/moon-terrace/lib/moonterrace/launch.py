"""From a tile to what runs (5.6), the `run` helper, and the watch behind the "Starting" card (3.6).

Pure: standard library and the menu's own pure modules; no GTK, nothing runs at import time but definitions.
`stores` and `library` are imported only when a game or a menu entry needs them (`_stores()`, `_library()`).

  plan(tile)          what opening a tile runs, as an argument list, with its card and time limit
  exec_request(id)    the one line the menu sends the compositor: `yutu-terrace run TARGET`, nothing else
  run_tile(target)    the `run` command: plan, start in its own session, note the time, report an early failure
  StartWatch          the state of the "Starting" card; it holds no timer (the visible part owns the one timeout)

Never: a shell or one command string; `yutu-game` around a store link; the menu or a store under the strong-card
wrapper; a program that asks the graphics cards anything.
"""

import json
import os
import stat
import subprocess
import sys
import time

from . import actions as A
from . import links as L
from . import model as M

WATCH_WAITING = "waiting"
WATCH_SEEN = "seen"
WATCH_FAILED = "failed"
WATCH_TIMEOUT = "timeout"
WATCH_STATES = (WATCH_WAITING, WATCH_SEEN, WATCH_FAILED, WATCH_TIMEOUT)

GAME_WRAPPER = "yutu-game"
MAX_REASON = 160
MAX_EXPECT = 16
MAX_EVENT_LINE = 4096
OPEN_WINDOW_EVENT = "openwindow"

# Programs a plan may never start: shells (5.6 "never a shell line"; 12.1 "no shell anywhere") and the
# strong-card wrapper (the menu and the stores must never run under it). DECIDED: a menu entry whose own Exec is
# a shell line is refused with a true reason (REASON_SHELL), not started; the check looks through `env` and its
# settings, and a shell given a command line ("-c") anywhere in the list is refused too.
_SHELLS = frozenset(("sh", "bash", "dash", "zsh", "fish", "ksh", "mksh", "csh", "tcsh", "busybox", "ash", "rbash",
                     "yash", "oksh", "loksh", "pwsh", "nu", "xonsh", "elvish"))
_WRAPPER = "prime-run"
_ENV = "env"
_ENV_WITH_VALUE = frozenset(("-u", "--unset", "-C", "--chdir", "-a", "--argv0"))

# Plain words for the "Starting" card (3.6).
REASON_GONE = "What this tile opens is no longer on this computer."
REASON_SHELL = "Its menu entry starts a shell command, which the game menu never runs. Link the program itself."
REASON_WRAPPER = "Its menu entry asks for the graphics card in a way the game menu never uses."
REASON_NOT_YET = "This kind of tile cannot be opened yet."
REASON_BROKEN = "This tile's link is broken. Choose Change link to fix it."
REASON_MISSING = "Its program is missing. It may need to be installed again."
REASON_NOT_ALLOWED = "It is not allowed to run."
REASON_STOPPED = "It stopped unexpectedly."
REASON_ENDED = "It closed right after it started."
REASON_NOT_RUN = "This computer cannot run it."
REASON_REFUSED = "The computer refused. An update or another person who is logged in may be holding it."
REASON_NO_TILE = "This tile is not in the game menu any more."
REASON_TALK = "Askaroo cannot understand speech yet."


def _stores():
    from . import stores
    return stores


def _library():
    from . import library
    return library


# ---------------------------------------------------------------- small helpers

def clean_reason(text):
    """One printable line of at most MAX_REASON characters."""
    if not isinstance(text, str):
        return ""
    t = "".join(ch if ch.isprintable() else " " for ch in text)
    t = " ".join(t.split())
    return t if len(t) <= MAX_REASON else t[:MAX_REASON - 1].rstrip() + "\u2026"


def _program_index(argv):
    """The index of the program `argv` really starts: past any `env` and its options and NAME=VALUE settings.
    None when there is none; -1 when `env` is told to split a string into words (-S), which is a command line."""
    i = 0
    n = len(argv)
    while i < n and os.path.basename(argv[i]) == _ENV:
        i += 1
        while i < n:
            a = argv[i]
            if a == "--":
                i += 1
                break
            if a in _ENV_WITH_VALUE:
                i += 2
                continue
            if a.startswith("--split-string") or (a.startswith("-") and not a.startswith("--") and "S" in a):
                return -1
            if a.startswith("-") or "=" in a:
                i += 1
                continue
            break
        while i < n and "=" in argv[i]:
            i += 1                                        # settings after "--" (env reads any NAME=VALUE so)
    return i if i < n else None


def _shell_line_anywhere(argv):
    """True when a shell in the list is handed a command line: `sh -c ...`, `bash -lc ...` and the like."""
    for k in range(len(argv) - 1):
        if os.path.basename(argv[k]) in _SHELLS:
            flag = argv[k + 1]
            if flag.startswith("-") and not flag.startswith("--") and "c" in flag[1:]:
                return True
    return False


def _check_argv(argv):
    """(tuple of str, "") when `argv` is a valid program list that starts nothing refused; else (None, reason):
    REASON_SHELL for a shell, REASON_WRAPPER for the strong-card wrapper, REASON_GONE for anything not valid."""
    if not M.valid_command(argv):
        return None, REASON_GONE
    argv = tuple(argv)
    start = 1 if os.path.basename(argv[0]) == GAME_WRAPPER and len(argv) > 1 else 0   # an entry already wrapped
    at = _program_index(argv[start:])
    if at is None:
        return None, REASON_GONE
    if at < 0:
        return None, REASON_SHELL
    programs = (os.path.basename(argv[0]), os.path.basename(argv[start]), os.path.basename(argv[start + at]))
    if any(p in _SHELLS for p in programs) or _shell_line_anywhere(argv):
        return None, REASON_SHELL
    if _WRAPPER in programs:
        return None, REASON_WRAPPER
    return argv, ""


def menu_game_argv(exec_argv):
    """What a menu entry marked as a game runs, from its Exec arguments: (argv, "") or (None, reason). The library
    asks this too, so no game gets a tile that could not be opened."""
    argv, why = _check_argv(exec_argv)
    if argv is None:
        return None, why                                      # a shell line in the entry: refused, and said so
    if os.path.basename(argv[0]) != GAME_WRAPPER:             # else its own entry wraps it already: not twice
        argv = (GAME_WRAPPER,) + argv
    return (argv, "") if M.valid_command(argv) else (None, REASON_GONE)


def _clean_expect(classes):
    out = []
    if not isinstance(classes, (list, tuple)):
        return ()
    for c in classes:
        if isinstance(c, str):
            c = c.strip().lower()
            if c and len(c) <= 128 and not any(ch in c for ch in ",\n\r\x00") and c not in out:
                out.append(c)
        if len(out) >= MAX_EXPECT:
            break
    return tuple(out)


def _entry_parts(entry):
    """`entry` as (path, dict), or a bare dict -> (path, dict); (\"\", None) for anything else."""
    if isinstance(entry, dict):
        return "", entry
    if isinstance(entry, (list, tuple)) and len(entry) == 2 and isinstance(entry[1], dict):
        return (entry[0] if isinstance(entry[0], str) else ""), entry[1]
    return "", None


def _entry_name(entry):
    _path, data = _entry_parts(entry)
    name = data.get("Name", "") if data else ""
    return name if isinstance(name, str) else ""


def read_game_active(environ=None):
    """True when Moon Mirror's game.json says game mode is on. Missing, broken or odd files read as off."""
    path = M.game_state_path(environ)
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0)
    try:
        fd = os.open(path, flags)
    except (OSError, ValueError):
        return False
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > M.MAX_SMALL_FILE_BYTES:
            return False
        data = os.read(fd, M.MAX_SMALL_FILE_BYTES + 1)
    except OSError:
        return False
    finally:
        os.close(fd)
    if len(data) > M.MAX_SMALL_FILE_BYTES:
        return False
    try:
        state = json.loads(data.decode("utf-8", errors="replace"))
    except (ValueError, RecursionError):
        return False
    return isinstance(state, dict) and state.get("active") is True


# ---------------------------------------------------------------- the plan (5.6)

def _broken(tile, title, problem):
    return M.LaunchPlan(tile_id=tile.id, title=title, argv=(), timeout_s=M.START_APP_S, card=True,
                        problem=problem)


def plan(tile, game=None, environ=None, game_active=False, entry=None):
    """What opening `tile` runs, as a model.LaunchPlan. argv () with `problem` set means a broken link.

    game (client, launcher)  the store's own link from stores.launch_argv, as it is, never wrapped     45 s, card
    game (menu entry)        ("yutu-game",) + the entry's Exec arguments                              45 s, card
    app                      ("yutu-dock", "open", ID)                                                 8 s, card
    place                    ("gio", "open", PATH)                                                     8 s, card
    action                   actions.argv_for(name, game_active)                                       8 s, no card
    """
    title = L.tile_title(tile, game, _entry_name(entry))
    if tile.raw is not None or M.tile_problem(tile):
        return _broken(tile, title, REASON_BROKEN)
    if not M.openable(tile):
        return _broken(tile, title, REASON_NOT_YET)

    if tile.kind == M.KIND_GAME and tile.source in (M.SOURCE_CLIENT, M.SOURCE_LAUNCHER):
        try:
            stores = _stores()
            argv = stores.launch_argv(tile.source, tile.runner, tile.ref, environ)
            expect = stores.expected_windows(tile.source, tile.runner, tile.ref)
        except ImportError:
            return _broken(tile, title, REASON_GONE)
        argv, why = _check_argv(argv)
        if argv is None:
            return _broken(tile, title, why)
        if os.path.basename(argv[0]) == GAME_WRAPPER:
            return _broken(tile, title, REASON_GONE)          # a store link is never wrapped (5.6)
        return M.LaunchPlan(tile.id, title, argv, M.START_GAME_S, _clean_expect(expect), True)

    if tile.kind == M.KIND_GAME:                              # a menu entry marked as a game
        path, data = _entry_parts(entry)
        try:
            library = _library()
            if data is None:
                found = library.find_menu_entry(tile.ref, environ)
                path, data = _entry_parts(found)
            exec_argv = library.menu_exec_argv(data, path) if data is not None else None
        except ImportError:
            return _broken(tile, title, REASON_GONE)
        if not tile.title and game is None and M.clean_title(_entry_name((path, data))):
            title = M.clean_title(_entry_name((path, data)))
        argv, why = menu_game_argv(exec_argv)
        if argv is None:
            return _broken(tile, title, why)
        window = getattr(game, "window", "") if game is not None else ""
        if not window and data is not None:
            window = data.get("StartupWMClass", "")
        expect = _clean_expect((window,)) if isinstance(window, str) and window else ()
        return M.LaunchPlan(tile.id, title, tuple(argv), M.START_GAME_S, expect, True)

    if tile.kind == M.KIND_APP:
        return M.LaunchPlan(tile.id, title, ("yutu-dock", "open", tile.ref), M.START_APP_S, (), True)

    if tile.kind == M.KIND_PLACE:
        if not os.path.isdir(tile.ref):
            return _broken(tile, title, REASON_GONE)
        return M.LaunchPlan(tile.id, title, ("gio", "open", tile.ref), M.START_APP_S, (), True)

    if tile.kind == M.KIND_ACTION:
        argv = A.argv_for(tile.ref, game_active is True)
        if argv is None:
            return _broken(tile, title, REASON_TALK if tile.ref == M.ACTION_TALK else REASON_BROKEN)
        return M.LaunchPlan(tile.id, title, tuple(argv), M.START_APP_S, (), False)

    return _broken(tile, title, REASON_NOT_YET)


def plan_target(target, environ=None, game_active=False):
    """`@NAME`: a built-in action or a power item of the menu, as a LaunchPlan with no card. Anything else gives a
    plan with `problem` set."""
    if not isinstance(target, str) or not target.startswith(M.RUN_ACTION_PREFIX) or not M.valid_run_target(target):
        return M.LaunchPlan(tile_id="", title="", argv=(), card=False, problem=REASON_BROKEN)
    name = target[len(M.RUN_ACTION_PREFIX):]
    argv = A.argv_for(name, game_active is True)
    if argv is None:
        argv = A.power_argv(name)
    if argv is None:
        return M.LaunchPlan(tile_id=target, title=A.title_for(name), argv=(), card=False,
                            problem=REASON_TALK if name == M.ACTION_TALK else REASON_BROKEN)
    return M.LaunchPlan(tile_id=target, title=A.title_for(name), argv=tuple(argv), timeout_s=M.START_APP_S,
                        expect=(), card=False)


def _good_target(target):
    """valid_run_target, and never a word the command line could read as an option."""
    return (M.valid_run_target(target) and not target.startswith("-")
            and not any(ch.isspace() for ch in target))        # model's "$" lets one trailing newline through


def exec_request(target):
    """The one compositor request the menu sends to open something: it runs `yutu-terrace run TARGET`, so only a
    tile id (or @NAME) ever reaches the compositor. Same form as the dock's launch request. Raises ValueError for
    anything that is not a run target."""
    if not isinstance(target, str) or not _good_target(target):
        raise ValueError("not a run target: %r" % (target,))
    return 'dispatch hl.dsp.exec_cmd("%s %s %s")' % (M.PROGRAM, M.COMMAND_RUN, target)  # brandlint: ok (API name)


# ---------------------------------------------------------------- the `run` helper

def failed_request(tile_id, reason):
    """The socket line "failed TARGET REASON" (a tile id, or @NAME), never over MAX_REQUEST_BYTES in UTF-8 (newline included)."""
    reason = clean_reason(reason)
    head = "%s %s " % (M.REQUEST_FAILED, tile_id)
    while len((head + reason + "\n").encode("utf-8")) > M.MAX_REQUEST_BYTES and reason:
        reason = reason[:-1]
    return head + reason


def send_failed(tile_id, reason, environ=None, timeout=1.0):
    """Tell the running menu that a tile or an @NAME could not start. True when the menu answered "ok"."""
    path = M.socket_path(environ)
    if not path or not M.valid_run_target(tile_id):
        return False
    import socket
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(path)
        s.sendall((failed_request(tile_id, reason) + "\n").encode("utf-8"))
        return s.recv(16).strip() == M.REPLY_OK.encode()
    except OSError:
        return False
    finally:
        s.close()


def spawn_default(argv, cwd=None):
    """Start `argv` in its own session with stdin, stdout and stderr on the null device. Raises OSError."""
    return subprocess.Popen(list(argv), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, cwd=cwd, start_new_session=True, close_fds=True)


def wait_exit(proc, timeout):
    """The exit status when the child ends within `timeout` s, else None. One blocking wait on a process file
    descriptor where the kernel has them; otherwise the child's own wait with a time limit."""
    if isinstance(proc, subprocess.Popen) and hasattr(os, "pidfd_open"):
        try:
            fd = os.pidfd_open(proc.pid)
        except OSError:
            fd = None
        if fd is not None:
            import select
            try:
                ready, _w, _x = select.select([fd], [], [], timeout)
            finally:
                os.close(fd)
            return proc.wait() if ready else None
    try:
        return proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        return None


def _log(target, text):
    """What helps to find a fault but no person needs to read: codes and the system's own words."""
    sys.stderr.write("%s: %s: %s\n" % (M.PROGRAM, target, clean_reason(text)))


def reason_for_status(status, target=""):
    """One plain sentence for a program that ended with `status` (never 0) right after its start."""
    _log(target, "ended with code %d" % status)
    if target[len(M.RUN_ACTION_PREFIX):] in M.POWER_ACTIONS and target.startswith(M.RUN_ACTION_PREFIX):
        return REASON_REFUSED
    if status == 127:
        return REASON_MISSING
    if status == 126:
        return REASON_NOT_ALLOWED
    if status < 0:
        return REASON_STOPPED
    return REASON_ENDED


def reason_for_error(error, target=""):
    _log(target, str(error))
    if isinstance(error, FileNotFoundError):
        return REASON_MISSING
    if isinstance(error, PermissionError):
        return REASON_NOT_ALLOWED
    return REASON_NOT_RUN


def _cwd_for(tile, environ):
    """The menu entry's Path for a menu game, when it is a folder; else None."""
    if tile.kind != M.KIND_GAME or tile.source != M.SOURCE_MENU:
        return None
    try:
        found = _library().find_menu_entry(tile.ref, environ)
    except ImportError:
        return None
    _path, data = _entry_parts(found)
    cwd = data.get("Path", "") if data else ""
    if isinstance(cwd, str) and M.valid_place(cwd) and os.path.isdir(cwd):
        return cwd
    return None


def run_tile(target, environ=None, spawn=None, send=None, now=None):
    """`yutu-terrace run TARGET`. Returns 0 when started, 1 when not, 2 for a bad target."""
    spawn = spawn or spawn_default
    send = send or (lambda tid, reason: send_failed(tid, reason, environ))
    if not isinstance(target, str) or not _good_target(target):
        sys.stderr.write("%s: not a tile: %r\n" % (M.PROGRAM, target))
        return 2
    game_active = read_game_active(environ)

    def report(tid, reason):
        if send(tid, clean_reason(reason)):
            return
        sys.stderr.write("%s: %s could not start: %s\n" % (M.PROGRAM, tid, clean_reason(reason)))

    tile = None
    cwd = None
    if target.startswith(M.RUN_ACTION_PREFIX):
        the_plan = plan_target(target, environ, game_active)
    else:
        doc, _where, _notes = L.load(environ)
        if doc is None or target not in doc.tiles or not any(target in r.tiles for r in doc.rows):
            report(target, REASON_NO_TILE)
            return 1
        tile = doc.tiles[target]
        the_plan = plan(tile, environ=environ, game_active=game_active)
        if the_plan.argv:
            cwd = _cwd_for(tile, environ)
    if not the_plan.argv:
        report(target, the_plan.problem or REASON_BROKEN)
        return 1
    when = time.time() if now is None else now
    try:
        proc = spawn(the_plan.argv, cwd)
    except OSError as e:
        report(target, reason_for_error(e, target))
        return 1
    status = wait_exit(proc, M.RUN_WAIT_S)
    if status:
        report(target, reason_for_status(status, target))
        return 1
    if tile is not None:                                  # noted only now: what failed at once was not played
        try:
            L.edit(lambda d: L.mark_opened(d, target, when) if target in d.tiles else d, environ)
        except (OSError, KeyError):
            pass                                          # started all the same; only the time is not noted
    return 0                                              # still running, or handed to a copy already running


# ---------------------------------------------------------------- the "Starting" card (3.6)

def parse_open_window(line):
    """"openwindow>>ADDRESS,WORKSPACE,CLASS,TITLE" -> the lower-case class, or None for any other line."""
    if not isinstance(line, str) or len(line) > MAX_EVENT_LINE:
        return None
    name, sep, data = line.rstrip("\n").partition(">>")
    if not sep or name != OPEN_WINDOW_EVENT:
        return None
    parts = data.split(",", 3)
    if len(parts) < 3:
        return None
    return parts[2].strip().lower()


def class_matches(window_class, expect):
    """True when `window_class` is one of `expect` (a trailing "*" is a prefix); any class when expect is ()."""
    if window_class is None:
        return False
    if not expect:
        return True
    for want in expect:
        if want.endswith("*"):
            if window_class.startswith(want[:-1]):
                return True
        elif window_class == want:
            return True
    return False


class StartWatch(object):
    """The state behind the "Starting" card: waiting until the program's window appears, at most plan.timeout_s
    (45 s for a game, 8 s for an app). It holds no timer: the caller feeds it compositor event lines and asks
    expired(now) when its own single timeout fires. A plan with a problem starts out failed."""

    def __init__(self, plan, started_at):
        self.plan = plan
        self.started_at = float(started_at)
        self.deadline = self.started_at + float(plan.timeout_s)
        self.reason = ""
        self.state = WATCH_WAITING
        if plan.problem or not plan.argv:
            self.state = WATCH_FAILED
            self.reason = clean_reason(plan.problem) or REASON_BROKEN

    def remaining(self, now):
        """Seconds left before the card gives up (0 when it has)."""
        return max(0.0, self.deadline - now) if self.state == WATCH_WAITING else 0.0

    def expired(self, now):
        """True when the time ran out while waiting (the state becomes "timeout")."""
        if self.state == WATCH_WAITING and now >= self.deadline:
            self.state = WATCH_TIMEOUT
        return self.state == WATCH_TIMEOUT

    def feed(self, event_line, now):
        """One compositor event line; returns the state."""
        if self.state != WATCH_WAITING:
            return self.state
        if self.expired(now):
            return self.state
        if class_matches(parse_open_window(event_line), self.plan.expect):
            self.state = WATCH_SEEN
        return self.state

    def wait_on(self):
        """The time is up, but the caller goes on waiting, for as long as it likes."""
        if self.state in (WATCH_WAITING, WATCH_TIMEOUT):
            self.state, self.deadline = WATCH_WAITING, float("inf")

    def fail(self, reason):
        """The program could not start (the `failed` request); returns the state."""
        if self.state == WATCH_WAITING:
            self.state = WATCH_FAILED
            self.reason = clean_reason(reason) or REASON_STOPPED
        return self.state
