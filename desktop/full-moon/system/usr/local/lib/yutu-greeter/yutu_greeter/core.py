"""Yutu login screen: everything that is not drawing (greetd talk, users, sessions, settings, clock text).

Kept free of GTK so it is unit-tested anywhere (desktop/full-moon/tests/test_yutu_greeter.py).

greetd protocol (greetd-ipc(7)): each message is a 4-byte length in native byte order, then that many
bytes of UTF-8 JSON. Requests: create_session, post_auth_message_response, start_session, cancel_session.
Replies: success, error (error_type auth_error or error), auth_message (visible, secret, info, error).
"""

from __future__ import annotations

import json
import locale
import os
import pwd
import re
import shlex
import socket
import struct
import syslog
import time

# Where things live on Yutu. Tests pass their own paths.
SESSION_DIRS = ("/usr/share/wayland-sessions", "/usr/local/share/wayland-sessions")
STATE_FILE = "/var/lib/yutu-greeter/state.json"     # made by /etc/tmpfiles.d/yutu-greeter.conf
CONFIG_FILE = "/etc/greetd/yutu-greeter.toml"
BOOT_ID_FILE = "/proc/sys/kernel/random/boot_id"      # changes at every start of the computer
AVATAR_DIRS = ("/var/lib/AccountsService/icons",)     # standard place greeters read; readable before login

# Session names shown on the login screen. Product names stay out of the UI (docs/DESIGN.md 2.8),
# so the desktop entries that carry one get Yutu's own name. Anything else shows its own Name=.
SESSION_NAMES = {
    "hyprland": ("Full Moon", "The Yutu desktop"),
    "yutu-moon-gate": ("Moon Gate", "Full-screen game library for a TV or controller"),
}
NO_LOGIN_SHELLS = ("nologin", "false")

DEFAULTS = {
    "look": {"colors": "/etc/greetd/yutu-greeter-colors.css", "wallpaper": ""},
    "clock": {"format": "24h"},          # same 24-hour HH:MM as the bar and the lock screen
    "session": {"default": "hyprland"},
}


# ---------------------------------------------------------------- journal

def log_detail(text):
    """Technical details of a problem, for the journal (journalctl -t yutu-greeter). The screen gets a plain
    sentence instead. Not stderr: greetd points that at the text console, where a person would see it."""
    try:
        syslog.openlog("yutu-greeter", 0, syslog.LOG_AUTH)
        syslog.syslog(syslog.LOG_WARNING, " ".join(str(text).split()))
    except (OSError, ValueError):
        pass


# ---------------------------------------------------------------- greetd

class GreetdError(Exception):
    pass


class Greetd:
    """Blocking client for greetd's socket. The UI calls it from one worker thread only."""

    def __init__(self, path=None):
        self.path = path or os.environ.get("GREETD_SOCK", "")
        if not self.path:
            raise GreetdError("GREETD_SOCK is not set (the login screen must be started by greetd)")
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.connect(self.path)

    def _recv_exact(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise GreetdError("greetd closed the connection")
            buf += chunk
        return buf

    def request(self, msg):
        data = json.dumps(msg).encode("utf-8")
        self.sock.sendall(struct.pack("=I", len(data)) + data)
        (length,) = struct.unpack("=I", self._recv_exact(4))
        return json.loads(self._recv_exact(length).decode("utf-8"))

    def create_session(self, username):
        return self.request({"type": "create_session", "username": username})

    def answer(self, response):
        """Reply to an auth_message. None for info/error messages (greetd wants null then)."""
        return self.request({"type": "post_auth_message_response", "response": response})

    def start_session(self, cmd, env):
        return self.request({"type": "start_session", "cmd": list(cmd), "env": list(env)})

    def cancel_session(self):
        return self.request({"type": "cancel_session"})

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


class DemoGreetd:
    """Stand-in for greetd (yutu-greeter --demo, and tests). Password is "demo"; nothing is started."""

    def __init__(self, password="demo", passwordless=()):
        self.password = password
        self.passwordless = set(passwordless)
        self.user = None
        self.authed = False
        self.started = None

    def create_session(self, username):
        if self.user is not None:
            return {"type": "error", "error_type": "error", "description": "a session is already being configured"}
        self.user, self.authed = username, username in self.passwordless
        if self.authed:
            return {"type": "success"}
        return {"type": "auth_message", "auth_message_type": "secret", "auth_message": "Password: "}

    def answer(self, response):
        if self.user is None:
            return {"type": "error", "error_type": "error", "description": "no session"}
        if response == self.password:
            self.authed = True
            return {"type": "success"}
        return {"type": "error", "error_type": "auth_error", "description": "pam_authenticate: AUTH_ERR"}

    def start_session(self, cmd, env):
        if not self.authed:
            return {"type": "error", "error_type": "error", "description": "session not authenticated"}
        self.started = (list(cmd), list(env))
        return {"type": "success"}

    def cancel_session(self):
        self.user, self.authed = None, False
        return {"type": "success"}

    def close(self):
        pass


class Login:
    """One login attempt for one user, as a small state machine on top of a greetd client.

    step() results (dicts) tell the UI what to show:
      {"show": "secret"|"visible", "prompt": str}   ask for an answer (password, code ...)
      {"show": "ready"}                             authenticated; wait for the person to press Log in
      {"show": "note", "text": str, "error": bool}  a PAM info/error line; the machine already moved on
                                                    (the next result follows in "then")
      {"show": "failed", "text": str, "auth": bool} wrong answer or an error; session reset, ask again
      {"show": "started"}                           session handed to greetd; quit the login screen
    """

    def __init__(self, client, log=None):
        self.client = client
        self.log = log or log_detail
        self.active = False

    def _cancel(self):
        if self.active:
            try:
                self.client.cancel_session()
            except (GreetdError, OSError):
                pass
        self.active = False

    def _follow(self, reply):
        """Turn one greetd reply into a UI step, answering info/error messages on the way."""
        notes = []
        while reply.get("type") == "auth_message" and reply.get("auth_message_type") in ("info", "error"):
            notes.append({"show": "note", "text": reply.get("auth_message", "").strip(),
                          "error": reply.get("auth_message_type") == "error"})
            reply = self.client.answer(None)
        if reply.get("type") == "auth_message":
            kind = reply.get("auth_message_type")
            step = {"show": "secret" if kind == "secret" else "visible", "prompt": reply.get("auth_message", "")}
        elif reply.get("type") == "success":
            step = {"show": "ready"}
        else:
            auth = reply.get("error_type") == "auth_error"
            if not auth:
                self.log("login failed: %s" % _description(reply))
            self._cancel()
            step = {"show": "failed", "auth": auth, "text": friendly_error(auth)}
        for note in reversed(notes):
            note = dict(note)
            note["then"] = step
            step = note
        return step

    def begin(self, username):
        self._cancel()
        reply = self.client.create_session(username)
        self.active = True
        return self._follow(reply)

    def answer(self, text):
        return self._follow(self.client.answer(text))

    def start(self, cmd, env):
        reply = self.client.start_session(cmd, env)
        if reply.get("type") == "success":
            self.active = False
            return {"show": "started"}
        self.log("session did not start: %s" % _description(reply))
        self._cancel()
        return {"show": "failed", "auth": False, "text": START_FAILED}

    def cancel(self):
        self._cancel()


def _description(reply):
    return (reply.get("description") or "").strip() or "no reason given"


def friendly_error(auth, typed_name=False):
    """Plain words for greetd errors (docs/DESIGN.md 2.8: what happened, what to do). The service's own
    words go to the journal (log_detail), never on the screen. `typed_name`: the person typed the user
    name too, so the mistake can be in either (the service does not say which)."""
    if auth and typed_name:
        return "Wrong user name or password. Try again."
    if auth:
        return "Wrong password. Try again."
    return "Could not log in. Try again, or restart the computer."


START_FAILED = "Could not start this session. Try again, or pick another session."
START_FAILED_ONLY = "Could not start this session. Try again, or restart the computer."   # no other one to pick
SERVICE_GONE = "The login service stopped answering. A plain text login opens next."


_PLAIN_PASSWORD = re.compile(r"^((password|passwort|contraseña|mot de passe)( for \S+)?|\S+'s password)?$")


def is_password_prompt(prompt):
    """True for PAM's ordinary password question ("Password: ", "sofia's password:"), so the field can
    just say "Password". Others ("New password", "Verification code") are shown as PAM wrote them."""
    return bool(_PLAIN_PASSWORD.match(prompt.strip().rstrip(":").strip().lower()))


# ---------------------------------------------------------------- users

class User:
    def __init__(self, name, real_name, home, uid):
        self.name, self.real_name, self.home, self.uid = name, real_name, home, uid

    @property
    def label(self):
        return self.real_name or self.name

    @property
    def initial(self):
        return (self.label[:1] or "?").upper()

    def __repr__(self):
        return "User(%r)" % self.name


def read_uid_range(login_defs="/etc/login.defs"):
    lo, hi = 1000, 60000
    try:
        with open(login_defs, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                parts = line.split()
                if len(parts) >= 2 and parts[0] in ("UID_MIN", "UID_MAX") and parts[1].isdigit():
                    if parts[0] == "UID_MIN":
                        lo = int(parts[1])
                    else:
                        hi = int(parts[1])
    except OSError:
        pass
    return lo, hi


def list_users(entries=None, uid_range=None):
    """People who can log in: normal UID range and a real shell. `entries` = pwd-like tuples (tests)."""
    lo, hi = uid_range or read_uid_range()
    users = []
    for e in (entries if entries is not None else pwd.getpwall()):
        name, uid, gecos, home, shell = e[0], e[2], e[4], e[5], e[6]
        if not (lo <= uid <= hi):
            continue
        if os.path.basename(shell or "") in NO_LOGIN_SHELLS:
            continue
        real = (gecos or "").split(",")[0].strip()
        users.append(User(name, real, home, uid))
    users.sort(key=lambda u: (u.uid, u.name))
    return users


def avatar_path(user, dirs=AVATAR_DIRS):
    """A picture for the avatar circle, or None (then the circle shows the first letter).
    The greeter runs before login as user "greeter", so only world-readable files work: the
    AccountsService icon (yutu-install can copy one there) or ~/.face when the home folder allows it."""
    for path in [os.path.join(d, user.name) for d in dirs] + [os.path.join(user.home or "/nonexistent", ".face")]:
        try:
            if os.path.isfile(path) and os.access(path, os.R_OK) and os.path.getsize(path) < 8 * 1024 * 1024:
                return path
        except OSError:
            continue
    return None


# ---------------------------------------------------------------- sessions

class Session:
    def __init__(self, sid, name, comment, cmd, desktop_names):
        self.id, self.name, self.comment, self.cmd, self.desktop_names = sid, name, comment, cmd, desktop_names

    def env(self):
        env = ["XDG_SESSION_TYPE=wayland", "XDG_SESSION_DESKTOP=%s" % self.id]
        if self.desktop_names:
            env.append("XDG_CURRENT_DESKTOP=%s" % ":".join(self.desktop_names))
        return env

    def __repr__(self):
        return "Session(%r)" % self.id


def _read_desktop_entry(path):
    fields, in_entry = {}, False
    with open(path, encoding="utf-8", errors="replace") as fh:
        for raw in fh:
            line = raw.strip()
            if line.startswith("["):
                in_entry = line == "[Desktop Entry]"
                continue
            if not in_entry or not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            fields.setdefault(key.strip(), value.strip())
    return fields


def _exec_args(exec_line):
    """Desktop Exec= -> argv, without field codes (%f %U ...); %% becomes %."""
    try:
        parts = shlex.split(exec_line)
    except ValueError:
        return []
    out = []
    for p in parts:
        if len(p) == 2 and p[0] == "%" and p[1] != "%":
            continue
        out.append(p.replace("%%", "%"))
    return out


def _on_path(prog, path_env=None):
    if os.sep in prog:
        return os.access(prog, os.X_OK)
    for d in (path_env or os.environ.get("PATH", "/usr/local/bin:/usr/bin")).split(os.pathsep):
        if d and os.access(os.path.join(d, prog), os.X_OK):
            return True
    return False


def list_sessions(dirs=SESSION_DIRS, path_env=None):
    seen, sessions = set(), []
    for d in dirs:
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for fname in names:
            if not fname.endswith(".desktop"):
                continue
            sid = fname[:-len(".desktop")]
            if sid in seen:
                continue
            try:
                f = _read_desktop_entry(os.path.join(d, fname))
            except OSError:
                continue
            if f.get("Hidden", "").lower() == "true" or f.get("NoDisplay", "").lower() == "true":
                continue
            if f.get("TryExec") and not _on_path(f["TryExec"], path_env):
                continue
            cmd = _exec_args(f.get("Exec", ""))
            if not cmd:
                continue
            seen.add(sid)
            name, comment = SESSION_NAMES.get(sid, (f.get("Name") or sid, f.get("Comment", "")))
            names_ = [n for n in f.get("DesktopNames", "").split(";") if n]
            sessions.append(Session(sid, name, comment, cmd, names_))
    # Yutu's own sessions first, in the order of SESSION_NAMES; then the rest by name.
    order = list(SESSION_NAMES)
    sessions.sort(key=lambda s: (order.index(s.id) if s.id in order else len(order), s.name.lower()))
    return sessions


def pick(items, wanted_id, attr="id"):
    for it in items:
        if getattr(it, attr) == wanted_id:
            return it
    return items[0] if items else None


ENDED_AT_ONCE = 15.0      # seconds from login to the next login screen; the game session gives up after 5


def _boot_id(path=BOOT_ID_FILE):
    try:
        with open(path, encoding="ascii") as fh:
            return fh.read().strip()
    except (OSError, ValueError):
        return ""


def start_mark(now=None, boot=None):
    """When a session was started, for save_state: [boot id, seconds since that boot]. Not the time of day,
    which jumps when the clock is set from the internet shortly after start-up."""
    return [_boot_id() if boot is None else boot, time.monotonic() if now is None else now]


def ended_at_once(state, now=None, boot=None):
    """True when the session in `state` started moments ago in this same boot, yet here is the login
    screen again: it did not work (or the person came straight back)."""
    mark = state.get("started")
    boot = _boot_id() if boot is None else boot
    if not (isinstance(mark, list) and len(mark) == 2 and boot and mark[0] == boot):
        return False
    if isinstance(mark[1], bool) or not isinstance(mark[1], (int, float)):
        return False
    return 0 <= (time.monotonic() if now is None else now) - mark[1] < ENDED_AT_ONCE


def choose_session(sessions, state, default, now=None, boot=None):
    """(session to offer, session that just ended at once or None). The last session is remembered,
    except one that ended at once: then the usual one is offered instead."""
    if not ended_at_once(state, now, boot):
        return pick(sessions, state.get("session") or default), None
    failed = state.get("session")
    chosen = pick(sessions, default)
    if chosen is not None and chosen.id == failed:
        chosen = sessions[0]              # the default itself ended: Yutu's desktop is first in the list
    return chosen, next((s for s in sessions if s.id == failed), None)


def ended_text(ended, chosen):
    """What the login screen says after a session that ended at once."""
    if chosen.id == ended.id:
        return "%s closed right after it opened. Try again, or restart the computer." % ended.name
    return "%s closed right after it opened. %s is chosen now." % (ended.name, chosen.name)


# ---------------------------------------------------------------- settings and memory

def load_config(path=CONFIG_FILE):
    cfg = {k: dict(v) for k, v in DEFAULTS.items()}
    try:
        import tomllib  # Python 3.11+ (Arch has 3.13)
    except ImportError:
        return cfg
    try:
        with open(path, "rb") as fh:
            data = tomllib.load(fh)
    except (OSError, ValueError):
        return cfg                     # missing or broken file: defaults, never a blank screen
    for section, values in DEFAULTS.items():
        got = data.get(section)
        if isinstance(got, dict):
            for key, default in values.items():
                if isinstance(got.get(key), type(default)):
                    cfg[section][key] = got[key]
    return cfg


def load_state(path=STATE_FILE):
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(state, path=STATE_FILE):
    """Remember the last user and session (written after a successful login, and once more without the
    session when that one ended at once). "started" is a start_mark(). Best effort."""
    data = {"user": str(state.get("user", "")), "session": str(state.get("session", ""))}
    if state.get("started"):
        data["started"] = list(state["started"])
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.replace(tmp, path)
        return True
    except OSError:
        return False


def is_dark_colors(css_text):
    """Dark or light base for GTK's own bits (tooltips, text selection), from the canvas colour:
    the last "@define-color window_bg_color #RRGGBB" wins, as it does in GTK. Unknown = dark."""
    found = re.findall(r"@define-color\s+window_bg_color\s+#([0-9A-Fa-f]{6})\s*;", css_text)
    if not found:
        return True
    h = found[-1]
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) < 128      # same rule as Moon Mirror render._is_dark


# ---------------------------------------------------------------- clock

def uses_12h(fmt="24h"):
    """True for 12-hour time. "12h" / "24h" are explicit; "auto" asks the locale's time format.
    Anything else (a typo) gives 24-hour time, the desktop's own default."""
    if fmt == "12h":
        return True
    if fmt != "auto":
        return False
    try:
        t_fmt = locale.nl_langinfo(locale.T_FMT)
    except (AttributeError, ValueError):
        return False
    return any(code in t_fmt for code in ("%r", "%I", "%l"))


def clock_text(tm, twelve):
    """Big clock digits, no seconds. 24-hour: "21:05" like the bar and lock screen.
    12-hour: no leading zero and always AM/PM ("9:05 PM"), so the hour is never ambiguous."""
    if twelve:
        h = tm.tm_hour % 12 or 12
        return "%d:%02d %s" % (h, tm.tm_min, "AM" if tm.tm_hour < 12 else "PM")
    return "%02d:%02d" % (tm.tm_hour, tm.tm_min)


def date_text(tm):
    # %-d is glibc; fall back for other libcs (and macOS tests, which also have it).
    try:
        return time.strftime("%A %-d %B", tm)
    except ValueError:
        return time.strftime("%A %d %B", tm)


def ms_to_next_minute(now=None):
    """Milliseconds until just after the next minute starts: the clock wakes once a minute, no polling."""
    now = time.time() if now is None else now
    return int((60 - (now % 60)) * 1000) + 50
