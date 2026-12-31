"""Moon Mirror privacy screen: hides the screen behind frosted glass when someone looks over your shoulder,
and (optionally) when you walk away. Off by default.

A real anti-peek filter narrows the angle the panel can be seen from; software cannot do that. Instead this
listens to Yutu's webcam tracker (gaze.py), which only says HOW MANY faces it sees, never who:

  * Over the shoulder: a second face for SHOULDER_ON seconds (0.4 s) -> the screen frosts at once with a
    short notice. It clears when fewer than two faces have been seen for SHOULDER_OFF seconds (1.5 s).
  * Away: your face (the "main" face: largest, nearest the centre) gone for privacy.away_seconds (default
    20 s) -> the screen frosts. It clears the moment your face is back.
  * Lock (separate opt-in, privacy.lock_when_away): your face gone for privacy.lock_seconds -> the session
    is locked once (`yutu-idle lock`, else hyprlock, else `loginctl lock-session`). Locked once per absence.
  * Dismiss: a click on the frost, or SUPER + Escape, shows the screen for DISMISS_SECONDS (60 s). The
    away and lock timers then count again from the end of that minute.

Contract with the tracker (producer: PresenceSender below, for gaze.py to use):
    datagrams to $XDG_RUNTIME_DIR/yutu-presence.sock, ASCII, one line:  "faces N main M\\n"
    N = faces seen (0..32) after a short debounce, M = 1 if the main user is present (needs N >= 1);
    sent on every change and every HEARTBEAT seconds (2 s) while nothing changes.
This service owns (binds) the socket; the tracker only sends, and silently drops datagrams while nobody
listens.

Fail OPEN on lost heartbeats (decision): if nothing arrives for HEARTBEAT_LOSS seconds (5 s) the tracker is
taken to have stopped (camera unplugged, taken by a video call, tracker crashed or paused) and the frost
clears. Reasons: (1) a frost that cannot clear, because the only thing that can clear it is gone, would
leave the owner staring at glass with no way back but a click every minute; (2) the frost is a courtesy
screen against glances, not a security boundary: anyone at the keyboard can click it away, so failing
closed would add annoyance without adding security. The real boundary is the lock, which is opt-in and,
once taken, is not undone by anything here. The settings window should say this in one line.

Game mode (decision): by default nothing frosts or locks while game mode is on (a friend watching you play
is the normal case, and a frost over a full-screen game costs frames). privacy.in_games = true keeps the
over-the-shoulder frost in games (never the away frost or the lock). Without in_games the tracker stops in
game mode (the camera closes; gaze.Conditions), so this screen clears by itself and the away timer starts
again when the game ends. With in_games the tracker keeps running and the away timer keeps counting during
the game, so if a game closes while you are away the frost comes up at once.

Input (decision): the frost is a full-screen layer-shell surface on the OVERLAY layer that takes pointer
input (clicks do not reach the hidden windows; a click dismisses), but it never takes keyboard focus
(keyboard mode NONE), so typing is never silently redirected; SUPER + Escape dismisses from the keyboard
through a Hyprland bind that posts a custom event (no process is started).

Look: the compositor blurs what is behind the surface (Hyprland layer rule `blur = true` for our
namespace, written by hyprland_lua() into yutu-look.lua), so no shader is compiled. Hyprland only blurs
when window blur is on, and the look's blur can be weak (Full Moon: size 4, 2 passes). In the VM (build
#9) text under the old 0.55 tint stayed readable, so the tint no longer trusts the blur: it is nearly
opaque either way and the blur only softens the last few percent. Tint fades in over FADE_IN (0.15 s) and out
over FADE_OUT (0.6 s); the blur appears with the surface and leaves when it is unmapped.

Privacy rules: this module never sees camera frames (only the two numbers above), logs nothing about
faces, writes nothing to disk (the socket lives in the runtime tmpfs and is removed on exit; settings are
look keys written by Moon Mirror itself).

Cost: disabled -> the service is not started (apply.py), no bind, no layer rule. Enabled and idle -> this
process sleeps on two sockets; one one-shot timer is re-armed per heartbeat (every 2 s, microseconds of
work). Frosted -> a still surface, no redraws except during the short fades. No windows exist while the
screen is clear.

Pure logic (settings, parsing, Guard, fades, PresenceSender) is unit-tested without GTK; main() is the
GTK service.
"""

import os
import re
import socket
import sys
import time

# ---------------------------------------------------------------- settings (look keys)


def _bool(v):
    return isinstance(v, bool)


def _num(lo, hi, integer=False, zero_ok=False):
    def check(v):
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return False
        if integer and int(v) != v:
            return False
        return (zero_ok and v == 0) or lo <= v <= hi
    check.range = (0 if zero_ok else lo, hi, integer)
    return check


# Same shape as look.SCHEMA entries: dotted key -> (default, check, label). look.py can do
# SCHEMA.update(privacy.SCHEMA_ADDITIONS) (this module imports nothing from look: no import loop).
SCHEMA_ADDITIONS = {
    "privacy.enabled": (False, _bool, "Privacy screen (uses the camera)"),
    "privacy.shoulder": (True, _bool, "Hide the screen when someone looks over your shoulder"),
    "privacy.away_seconds": (20, _num(5, 600, integer=True, zero_ok=True),
                             "Hide the screen when you are away (seconds, 0 = never)"),
    "privacy.lock_when_away": (False, _bool, "Also lock when you are away"),
    "privacy.lock_seconds": (60, _num(10, 1800, integer=True), "Lock after you are away for (seconds)"),
    "privacy.in_games": (False, _bool, "Still hide for a second face during games"),
}


def settings(look):
    """The privacy settings of a look, each one checked; anything missing or bad falls back to its default.
    Returns {"enabled", "shoulder", "away_seconds", "lock_when_away", "lock_seconds", "in_games"}."""
    node = look.get("privacy") if isinstance(look, dict) else None
    node = node if isinstance(node, dict) else {}
    out = {}
    for key, (default, check, _label) in SCHEMA_ADDITIONS.items():
        name = key.split(".", 1)[1]
        value = node.get(name, default)
        out[name] = value if check(value) else default
    out["away_seconds"] = int(out["away_seconds"])
    out["lock_seconds"] = int(out["lock_seconds"])
    return out


def enabled(s):
    """True when the service has anything to do (apply.py starts/stops moonmirror-privacy.service on it)."""
    return bool(s["enabled"]) and (s["shoulder"] or s["away_seconds"] > 0 or s["lock_when_away"])


# ---------------------------------------------------------------- Hyprland config snippet

NAMESPACE = "moonmirror-privacy"
EVENT_TAG = "moonmirror-privacy"
DISMISS_KEY = "SUPER + Escape"


def hyprland_lua(s):
    """Lua for hypr/yutu-look.lua (render.py appends it). Empty when the privacy screen is off. No user text
    goes into it. Layer rule fields as in barstyles.layer_rules (Hyprland 0.57 wiki, layer rules)."""
    if not enabled(s):
        return ""
    return "\n".join([
        "-- Moon Mirror privacy screen: blur behind the frost surface; SUPER + Escape shows the screen for a",
        "-- minute (one line on the event socket, no process).",
        'hl.layer_rule({ name = "moonmirror-privacy", match = { namespace = "^%s$" }, blur = true, '
        "no_anim = true })" % NAMESPACE,
        'hl.bind("%s", hl.dsp.event("%s dismiss"))' % (DISMISS_KEY, EVENT_TAG),
        ""])


# ---------------------------------------------------------------- parsing

SOCKET_NAME = "yutu-presence.sock"
MAX_FACES = 32
MAX_DATAGRAM = 64
_PRESENCE = re.compile(r"^faces (\d{1,2}) main ([01])\n?$")


def presence_path(environ=None):
    env = os.environ if environ is None else environ
    base = env.get("XDG_RUNTIME_DIR")
    if not base or not os.path.isabs(base):
        return None
    return os.path.join(base, SOCKET_NAME)


def parse_presence(data):
    """One datagram (bytes or str) -> (faces, main) or None. Strict: anything else is ignored and does not
    count as a heartbeat."""
    if isinstance(data, bytes):
        if len(data) > MAX_DATAGRAM:
            return None
        try:
            data = data.decode("ascii")
        except UnicodeDecodeError:
            return None
    if not isinstance(data, str) or len(data) > MAX_DATAGRAM:
        return None
    m = _PRESENCE.match(data)
    if not m:
        return None
    n, main = int(m.group(1)), m.group(2) == "1"
    if n > MAX_FACES or (main and n < 1):
        return None
    return n, main


def format_presence(faces, main):
    """The producer's line (PresenceSender uses it)."""
    faces = max(0, min(MAX_FACES, int(faces)))
    main = bool(main) and faces >= 1
    return "faces %d main %d\n" % (faces, 1 if main else 0)


def parse_event(line):
    """One line from Hyprland's .socket2.sock -> "dismiss" | "monitors" | None."""
    name, _, data = line.rstrip("\n").partition(">>")
    if name in ("monitoradded", "monitorremoved", "monitoraddedv2", "monitorremovedv2"):
        return "monitors"
    if name == "custom" and data.split() == [EVENT_TAG, "dismiss"]:
        return "dismiss"
    return None


# ---------------------------------------------------------------- decision (pure, time passed in)

SHOULDER_ON = 0.4        # a second face must stay this long before the screen frosts
SHOULDER_OFF = 1.5       # ... and be gone this long before it clears
HEARTBEAT = 2.0          # the producer repeats its state this often
HEARTBEAT_LOSS = 5.0     # nothing for this long = tracker stopped -> clear (fail open)
DISMISS_SECONDS = 60.0

SHOULDER, AWAY = "shoulder", "away"


class Guard:
    """Decides whether the screen is frosted. Feed it presence messages, game state and dismissals with
    the current monotonic time; ask evaluate(now) for (mode, lock_now) and next_wake(now) for when to ask
    again. mode is None, SHOULDER or AWAY (SHOULDER wins when both apply). lock_now is True once per
    absence, at the moment the session should be locked."""

    def __init__(self, s):
        self.s = dict(s)
        self.game = False
        self.snooze_until = float("-inf")
        self._reset_presence()
        self.locked_this_absence = False

    def _reset_presence(self):
        self.last_msg = None          # time of the last valid message
        self.faces = 0
        self.main = True
        self.multi_since = None       # when 2+ faces were first seen (while not frosted for it)
        self.multi_gone_since = None  # when 2+ faces stopped (while frosted for it)
        self.shoulder_on = False
        self.gone_since = None        # when the main face went away

    # ---- inputs
    def configure(self, s):
        self.s = dict(s)

    def set_game(self, active):
        self.game = bool(active)

    def dismiss(self, now):
        self.snooze_until = now + DISMISS_SECONDS

    def feed(self, faces, main, now):
        if not self.alive(now):
            self._reset_presence()
        self.last_msg = now
        if faces >= 2:
            self.multi_gone_since = None
            if self.multi_since is None and not self.shoulder_on:
                self.multi_since = now
        else:
            self.multi_since = None
            if self.shoulder_on and self.multi_gone_since is None:
                self.multi_gone_since = now
        if main:
            self.gone_since = None
            self.locked_this_absence = False
        elif self.gone_since is None:
            self.gone_since = now
        self.faces, self.main = faces, main

    def alive(self, now):
        return self.last_msg is not None and now - self.last_msg < HEARTBEAT_LOSS

    # ---- decision
    def _settle(self, now):
        """Apply the hysteresis timers that have run out."""
        if not self.alive(now):
            if self.last_msg is not None:
                self._reset_presence()        # tracker gone: forget everything, fail open
            return
        if not self.shoulder_on and self.multi_since is not None and now - self.multi_since >= SHOULDER_ON:
            self.shoulder_on, self.multi_since = True, None
        if self.shoulder_on and self.multi_gone_since is not None and \
                now - self.multi_gone_since >= SHOULDER_OFF:
            self.shoulder_on, self.multi_gone_since = False, None

    def _away_from(self):
        """Time the away/lock clocks count from: when the face went, or the end of a dismissal."""
        if self.gone_since is None:
            return None
        return max(self.gone_since, self.snooze_until)

    def evaluate(self, now):
        self._settle(now)
        s = self.s
        if not s["enabled"] or not self.alive(now):
            return None, False
        snoozed = now < self.snooze_until
        start = self._away_from()
        lock_now = False
        if s["lock_when_away"] and not self.game and not snoozed and start is not None and \
                not self.locked_this_absence and now - start >= s["lock_seconds"]:
            self.locked_this_absence = True
            lock_now = True
        if snoozed:
            return None, lock_now
        if s["shoulder"] and self.shoulder_on and (not self.game or s["in_games"]):
            return SHOULDER, lock_now
        if s["away_seconds"] > 0 and not self.game and start is not None and now - start >= s["away_seconds"]:
            return AWAY, lock_now
        return None, lock_now

    def next_wake(self, now):
        """Seconds until evaluate() could give a different answer without new input, or None (sleep)."""
        if not self.s["enabled"] or self.last_msg is None:
            return None
        times = [self.last_msg + HEARTBEAT_LOSS]
        if self.multi_since is not None:
            times.append(self.multi_since + SHOULDER_ON)
        if self.multi_gone_since is not None:
            times.append(self.multi_gone_since + SHOULDER_OFF)
        if now < self.snooze_until:
            times.append(self.snooze_until)
        start = self._away_from()
        if start is not None:
            if self.s["away_seconds"] > 0:
                times.append(start + self.s["away_seconds"])
            if self.s["lock_when_away"] and not self.locked_this_absence:
                times.append(start + self.s["lock_seconds"])
        future = [t - now for t in times if t > now]
        return min(future) if future else None


# ---------------------------------------------------------------- fades (pure)

FADE_IN = 0.15
FADE_OUT = 0.6
FADE_FRAME_MS = 16


def fade_value(start_value, target, started, now, duration):
    """Opacity at `now` of a fade from start_value to target that began at `started` (ease out)."""
    if duration <= 0:
        return target
    t = min(1.0, max(0.0, (now - started) / duration))
    k = 1.0 - (1.0 - t) ** 2
    return start_value + (target - start_value) * k


def tint_alpha(blur_on):
    """Strength of the tint. Nearly opaque with or without compositor blur: with 0.55 over the look's own
    blur, the windows behind stayed readable in the VM (build #9). Slightly lighter with blur, which hides
    the rest."""
    return 0.95 if blur_on else 0.97


NOTICES = {
    SHOULDER: ("Screen hidden: someone else is looking",
               "Click, or press Super + Esc, to show it for a minute"),
    AWAY: ("Screen hidden while you are away",
           "It comes back when the camera sees you. Click to show it for a minute"),
}

_HEX = re.compile(r"^#[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?$")


def tint_css(look, blur_on):
    """CSS for the frost windows from the look's colours (only checked hex values reach the CSS)."""
    colors = look.get("colors", {}) if isinstance(look, dict) else {}
    colors = colors if isinstance(colors, dict) else {}

    def pick(key, fallback):
        v = colors.get(key)
        return v[:7] if isinstance(v, str) and _HEX.match(v) else fallback

    bg, text, accent = pick("background", "#F3F8FD"), pick("text", "#16283C"), pick("accent", "#3A8AC7")

    def rgba(h, a):
        return "rgba(%d, %d, %d, %.2f)" % (int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16), a)

    return ("window.moonmirror-privacy { background: %s; }\n"
            ".moonmirror-privacy-card { background: %s; border-radius: 14px; padding: 14px 22px;"
            " border: 1px solid %s; }\n"
            ".moonmirror-privacy-title { color: %s; font-weight: bold; font-size: 1.15em; }\n"
            ".moonmirror-privacy-hint { color: %s; opacity: 0.75; }\n"
            % (rgba(bg, tint_alpha(blur_on)), rgba(bg, 0.85), rgba(accent, 0.6), rgba(text, 1.0),
               rgba(text, 1.0)))


# ---------------------------------------------------------------- producer (for gaze.py)

class PresenceSender:
    """What the tracker uses to publish presence. Call update(faces, main, now) once per processed camera
    frame (cheap: no syscall unless something is due). A new value is sent only after it has held for
    `hold` seconds (debounce of single-frame misdetections); the current value is repeated every HEARTBEAT
    seconds. Call close() when the tracker stops (then the privacy screen clears 5 s later by itself).
    Sending never blocks and never raises: with nobody listening, datagrams are dropped."""

    def __init__(self, path=None, hold=0.15, sock=None):
        self.path = path if path is not None else presence_path()
        self.hold = hold
        self.sock = sock
        self.sent = None          # last (faces, main) sent
        self.sent_at = None
        self.pending = None       # (value, since) not yet held long enough
        self.pending_since = None

    def update(self, faces, main, now):
        """Returns the line sent, or None (for tests)."""
        value = (max(0, min(MAX_FACES, int(faces))), bool(main) and int(faces) >= 1)
        if value == self.sent:
            self.pending = None
            if self.sent_at is not None and now - self.sent_at >= HEARTBEAT:
                return self._send(value, now)
            return None
        if value != self.pending:
            self.pending, self.pending_since = value, now
        if self.sent is None or now - self.pending_since >= self.hold:
            self.pending = None
            return self._send(value, now)
        if self.sent_at is not None and now - self.sent_at >= HEARTBEAT:
            return self._send(self.sent, now)
        return None

    def _send(self, value, now):
        line = format_presence(*value)
        self.sent, self.sent_at = value, now
        if not self.path:
            return line
        try:
            if self.sock is None:
                self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)   # not inherited (PEP 446)
                self.sock.setblocking(False)
            self.sock.sendto(line.encode("ascii"), self.path)
        except OSError:
            pass                  # nobody listening, or the buffer is full: next heartbeat will try again
        return line

    def close(self):
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None
        self.sent = self.sent_at = self.pending = None


# ---------------------------------------------------------------- locking

def lock_command(which=None):
    """argv that locks the session. Yutu's `yutu-idle lock` first: it locks the same way as SUPER + L
    (through hypridle), never starts a second hyprlock and does not lock an account without a password
    (the live ISO user could never unlock it; seen in the VM, build #9). Else hyprlock, else logind's
    lock-session (works when a locker such as hypridle listens for it). Locked once per absence, so a
    command that returns at once is fine."""
    import shutil
    which = which or shutil.which
    if which("yutu-idle"):
        return ["yutu-idle", "lock"]
    if which("hyprlock"):
        return ["hyprlock"]
    return ["loginctl", "lock-session"]


# ---------------------------------------------------------------- GTK service

def main():
    """moonmirror privacy: the frost overlay service (moonmirror-privacy.service). Linux + Hyprland only."""
    import ctypes
    import signal

    for lib in ("libgtk4-layer-shell.so.0", "libgtk4-layer-shell.so"):
        try:
            ctypes.CDLL(lib, mode=ctypes.RTLD_GLOBAL)    # must load before GTK
            break
        except OSError:
            continue
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Gdk", "4.0")
    try:
        gi.require_version("Gtk4LayerShell", "1.0")
        from gi.repository import Gtk4LayerShell as LS
    except (ValueError, ImportError):
        LS = None
    from gi.repository import Gdk, Gio, GLib, Gtk

    from . import game as G
    from . import look as L
    from . import render as R

    if LS is None:
        sys.stderr.write("moonmirror privacy: gtk4-layer-shell is missing; not starting\n")
        return 1
    sock_path = presence_path()
    if not sock_path:
        sys.stderr.write("moonmirror privacy: XDG_RUNTIME_DIR is not set; not starting\n")
        return 1

    class Privacy(Gtk.Application):
        def __init__(self):
            super().__init__(application_id="org.yutu.MoonMirror.Privacy",
                             flags=Gio.ApplicationFlags.NON_UNIQUE)
            self.look = L.load()
            self.s = settings(self.look)
            self.guard = Guard(self.s)
            self.guard.set_game(G.read_state()["active"])
            self.mode = None
            self.wins = []                 # frost windows (exist only while frosted or fading out)
            self.labels = []               # (title, hint) per window
            self.opacity = 0.0
            self.fade = None               # (from, to, started, duration)
            self.fade_timer = 0
            self.wake_timer = 0
            self.sock = None
            self.sock_watch = 0
            self.conn = None
            self.cancel = Gio.Cancellable()
            self.file_monitors = []
            self.css = Gtk.CssProvider()
            self.lock_proc = None

        def do_activate(self):
            self.hold()
            Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), self.css,
                                                      Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            self.load_css()
            for path, cb in ((L.look_path(), self.on_look), (G.state_path(), self.on_game)):
                m = Gio.File.new_for_path(path).monitor_file(Gio.FileMonitorFlags.WATCH_MOVES, None)
                m.set_rate_limit(300)
                m.connect("changed", cb)
                self.file_monitors.append(m)
            if not self.open_socket():
                self.quit()
                return
            self.connect_events()
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, self.on_quit)
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, self.on_quit)

        def on_quit(self, *_):
            self.shutdown_all()
            self.quit()
            return GLib.SOURCE_REMOVE

        def shutdown_all(self):
            for t in ("fade_timer", "wake_timer", "sock_watch"):
                if getattr(self, t):
                    GLib.source_remove(getattr(self, t))
                    setattr(self, t, 0)
            self.destroy_windows()
            if self.sock is not None:
                self.sock.close()
                self.sock = None
                try:
                    os.unlink(sock_path)
                except OSError:
                    pass
            self.cancel.cancel()
            if self.conn is not None:
                self.conn.close(None)
                self.conn = None
            for m in self.file_monitors:
                m.cancel()
            self.file_monitors = []

        # ---- settings and game mode
        def blur_on(self):
            try:
                return bool(R.effective(self.look, self.guard.game)["windows"]["blur"])
            except (KeyError, TypeError):
                return False

        def load_css(self):
            self.css.load_from_string(tint_css(self.look, self.blur_on()))

        def on_look(self, *_):
            self.look = L.load()
            self.s = settings(self.look)
            self.guard.configure(self.s)
            self.load_css()
            self.update()

        def on_game(self, *_):
            self.guard.set_game(G.read_state()["active"])
            self.load_css()               # game mode may drop blur: tint must get stronger
            self.update()

        # ---- presence socket (datagrams from the tracker)
        def open_socket(self):
            try:
                if os.path.exists(sock_path):
                    os.unlink(sock_path)  # left over from a crash; systemd runs only one of us
                s = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)   # not inherited (PEP 446)
                s.setblocking(False)
                old = os.umask(0o177)
                try:
                    s.bind(sock_path)
                finally:
                    os.umask(old)
            except OSError as e:
                sys.stderr.write("moonmirror privacy: cannot open the presence socket (%s)\n" % e.strerror)
                return False
            self.sock = s
            self.sock_watch = GLib.unix_fd_add_full(GLib.PRIORITY_DEFAULT, s.fileno(), GLib.IOCondition.IN,
                                                    self.on_datagram)
            return True

        def on_datagram(self, _fd, _cond):
            now = time.monotonic()
            for _ in range(32):            # drain what is queued, then sleep again
                try:
                    data = self.sock.recv(MAX_DATAGRAM + 1)
                except (BlockingIOError, InterruptedError):
                    break
                except OSError:
                    break
                msg = parse_presence(data)
                if msg is not None:
                    self.guard.feed(msg[0], msg[1], now)
            self.update()
            return GLib.SOURCE_CONTINUE

        # ---- Hyprland events (SUPER + Escape dismiss, monitor changes)
        def connect_events(self):
            path = G.hypr_socket()
            try:
                self.conn = Gio.SocketClient.new().connect(Gio.UnixSocketAddress.new(path), None)
            except (GLib.Error, TypeError):
                sys.stderr.write("moonmirror privacy: cannot read the window manager's events; keyboard dismiss off\n")
                return
            stream = Gio.DataInputStream.new(self.conn.get_input_stream())
            stream.read_line_async(GLib.PRIORITY_DEFAULT, self.cancel, self.on_line, stream)

        def on_line(self, stream, result, _data):
            try:
                line, _ = stream.read_line_finish_utf8(result)
            except GLib.Error:
                line = None
            if line is None:
                return                     # Hyprland went away or we are stopping
            ev = parse_event(line)
            if ev == "dismiss":
                self.dismiss()
            elif ev == "monitors" and self.wins:
                self.destroy_windows()
                self.show(self.mode)
            stream.read_line_async(GLib.PRIORITY_DEFAULT, self.cancel, self.on_line, stream)

        # ---- the decision loop: no polling, one one-shot timer for the next deadline
        def update(self):
            now = time.monotonic()
            mode, lock_now = self.guard.evaluate(now)
            if lock_now:
                self.lock()
            if mode != self.mode:
                self.mode = mode
                if mode is None:
                    self.start_fade(0.0, FADE_OUT)
                else:
                    self.show(mode)
            if self.wake_timer:
                GLib.source_remove(self.wake_timer)
                self.wake_timer = 0
            wait = self.guard.next_wake(now)
            if wait is not None:
                self.wake_timer = GLib.timeout_add(int(wait * 1000) + 5, self.on_wake)

        def on_wake(self):
            self.wake_timer = 0
            self.update()
            return GLib.SOURCE_REMOVE

        def dismiss(self):
            if self.s["enabled"]:
                self.guard.dismiss(time.monotonic())
                self.update()

        def lock(self):
            if self.lock_proc is not None:
                return
            try:
                self.lock_proc = Gio.Subprocess.new(lock_command(), Gio.SubprocessFlags.NONE)
            except GLib.Error:
                self.lock_proc = None
                return
            self.lock_proc.wait_async(None, self.on_lock_done)   # reaps it: no zombie

        def on_lock_done(self, proc, result):
            try:
                proc.wait_finish(result)
            except GLib.Error:
                pass
            self.lock_proc = None

        # ---- frost windows
        def show(self, mode):
            if not self.wins:
                self.build_windows()
            title, hint = NOTICES[mode]
            for t, h in self.labels:
                t.set_text(title)
                h.set_text(hint)
            self.start_fade(1.0, FADE_IN)

        def build_windows(self):
            mons = Gdk.Display.get_default().get_monitors()
            for i in range(mons.get_n_items()):
                mon = mons.get_item(i)
                win = Gtk.Window(application=self)
                win.add_css_class("moonmirror-privacy")
                win.set_decorated(False)
                LS.init_for_window(win)
                LS.set_namespace(win, NAMESPACE)
                LS.set_layer(win, LS.Layer.OVERLAY)
                LS.set_monitor(win, mon)
                for edge in (LS.Edge.TOP, LS.Edge.BOTTOM, LS.Edge.LEFT, LS.Edge.RIGHT):
                    LS.set_anchor(win, edge, True)
                LS.set_exclusive_zone(win, -1)
                LS.set_keyboard_mode(win, LS.KeyboardMode.NONE)     # never takes keyboard focus
                card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
                card.add_css_class("moonmirror-privacy-card")
                card.set_halign(Gtk.Align.CENTER)
                card.set_valign(Gtk.Align.CENTER)
                title, hint = Gtk.Label(), Gtk.Label()
                title.add_css_class("moonmirror-privacy-title")
                hint.add_css_class("moonmirror-privacy-hint")
                card.append(title)
                card.append(hint)
                win.set_child(card)
                click = Gtk.GestureClick()
                click.set_button(0)
                click.connect("pressed", lambda *_: self.dismiss())
                win.add_controller(click)   # owned by the window: freed with it
                win.set_opacity(self.opacity)
                win.present()
                self.wins.append(win)
                self.labels.append((title, hint))

        def destroy_windows(self):
            for win in self.wins:
                win.destroy()
            self.wins, self.labels = [], []

        def start_fade(self, target, duration):
            if not self.wins:
                self.opacity = 0.0
                return
            self.fade = (self.opacity, target, time.monotonic(), duration)
            if not self.fade_timer:
                self.fade_timer = GLib.timeout_add(FADE_FRAME_MS, self.on_fade)

        def on_fade(self):
            if self.fade is None:
                self.fade_timer = 0
                return GLib.SOURCE_REMOVE
            start, target, started, duration = self.fade
            now = time.monotonic()
            self.opacity = fade_value(start, target, started, now, duration)
            for win in self.wins:
                win.set_opacity(self.opacity)
            if now - started < duration:
                return GLib.SOURCE_CONTINUE
            self.fade = None
            self.fade_timer = 0
            if target == 0.0:
                self.destroy_windows()     # nothing on screen while clear
            return GLib.SOURCE_REMOVE

    return Privacy().run([sys.argv[0]])


if __name__ == "__main__":
    sys.exit(main())
