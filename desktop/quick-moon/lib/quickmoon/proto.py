"""The `yutu-quick` commands and the local socket between a key press and the resident app.

A key bind runs `yutu-quick osd volume up`. That short Python process (no GTK, ~30-60 ms) sends the words
as one datagram to $XDG_RUNTIME_DIR/yutu-quick/sock and exits; the resident app, asleep in its main loop
until the socket is readable, changes the volume and shows the OSD. Only the same user can reach the socket
(folder 0700). Every message is checked against GRAMMAR before anything runs.
"""

import os
import _socket          # the C module: `socket` would also load selectors etc. (~10 ms per key press)

MAX_BYTES = 128

GRAMMAR = {
    ("panel",): ("toggle", "open", "close"),
    ("osd", "volume"): ("up", "down", "mute"),
    ("osd", "brightness"): ("up", "down"),
    ("osd", "mic"): ("mute",),
    ("osd", "caps"): (),
    ("reload",): (),
    ("quit",): (),
}


# `yutu-quick panel open SECTION`: the bar's icons open the panel at their own part.
# "power" is battery and power mode; "session" is shut down, restart, sleep, lock and log out.
SECTIONS = ("wifi", "bluetooth", "sound", "display", "power", "session", "notifications")
SECTION_ALIASES = {"network": "wifi", "wi-fi": "wifi", "bt": "bluetooth", "audio": "sound", "volume": "sound",
                   "brightness": "display", "displays": "display", "battery": "power",
                   "dnd": "notifications", "notification": "notifications"}


def parse(words):
    """List of words -> a valid command tuple, or None. `panel` alone means `panel toggle`;
    `panel open|toggle SECTION` -> ("panel", "open", "wifi") etc. (aliases mapped to the names in SECTIONS)."""
    w = tuple(x.strip().lower() for x in words if x.strip())
    if w == ("panel",):
        return ("panel", "toggle")
    if len(w) == 3 and w[:2] in (("panel", "open"), ("panel", "toggle")):
        section = SECTION_ALIASES.get(w[2], w[2])
        return w[:2] + (section,) if section in SECTIONS else None
    for head, tails in GRAMMAR.items():
        n = len(head)
        if w[:n] != head:
            continue
        rest = w[n:]
        if not tails and not rest:
            return w
        if tails and len(rest) == 1 and rest[0] in tails:
            return w
    return None


def decode(data):
    if not isinstance(data, (bytes, bytearray)) or len(data) > MAX_BYTES:
        return None
    try:
        text = data.decode("ascii")
    except UnicodeDecodeError:
        return None
    return parse(text.split())


def socket_dir(environ=None):
    env = os.environ if environ is None else environ
    base = env.get("XDG_RUNTIME_DIR") or "/tmp/yutu-quick-%d" % os.getuid()     # no tempfile: keeps start-up short
    return os.path.join(base, "yutu-quick")


def socket_path(environ=None):
    return os.path.join(socket_dir(environ), "sock")


def send(cmd, environ=None):
    """True if the resident app took the command; False if it is not running."""
    s = _socket.socket(_socket.AF_UNIX, _socket.SOCK_DGRAM)
    try:
        s.sendto(" ".join(cmd).encode("ascii"), socket_path(environ))
        return True
    except OSError:        # no socket file, or nobody bound to it (ECONNREFUSED)
        return False
    finally:
        s.close()


def bind_server(environ=None):
    """The app's socket (non-blocking). Returns None if another copy already listens there."""
    import socket
    d = socket_dir(environ)
    os.makedirs(d, mode=0o700, exist_ok=True)
    os.chmod(d, 0o700)
    path = socket_path(environ)
    probe = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    try:
        probe.connect(path)
        return None                     # someone answers: already running
    except OSError:
        pass
    finally:
        probe.close()
    try:
        os.unlink(path)                 # stale file from a crash
    except FileNotFoundError:
        pass
    s = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    s.bind(path)
    os.chmod(path, 0o600)
    s.setblocking(False)
    return s


def sd_notify(message, environ=None):
    """Tell systemd (Type=notify) we are ready; nothing outside systemd."""
    env = os.environ if environ is None else environ
    addr = env.get("NOTIFY_SOCKET")
    if not addr:
        return False
    if addr.startswith("@"):
        addr = "\0" + addr[1:]
    import socket
    s = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    try:
        s.connect(addr)
        s.sendall(message.encode("ascii"))
        return True
    except OSError:
        return False
    finally:
        s.close()
