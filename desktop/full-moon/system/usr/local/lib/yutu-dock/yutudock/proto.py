"""The `yutu-dock` command and the running dock talk over one local socket: one short line per request.

  $XDG_RUNTIME_DIR/yutu-dock.sock     (owner-only folder, so only this user can reach it)

Plain Python, no GTK: `yutu-dock grid` from a key or the bar answers in a few ms when the dock is running.
"""

import os
import socket
import subprocess
import sys

COMMANDS = {("grid", "toggle"), ("grid", "open"), ("grid", "close"), ("reload",), ("quit",)}
SERVICE = "yutu-dock.service"
USAGE = """yutu-dock                 open or close the app grid (same as `grid toggle`)
yutu-dock grid [toggle|open|close]
yutu-dock reload          read the pinned apps, size and colours again
yutu-dock open ID         open an app (the dock and the grid use this; says so when it cannot start)
yutu-dock web [LINK...]   open the default web browser (the "Web browser" entry runs this)
yutu-dock quit
yutu-dock daemon          the dock itself (yutu-dock.service runs this)
"""


def sock_path(environ=None):
    env = os.environ if environ is None else environ
    run = env.get("XDG_RUNTIME_DIR") or "/run/user/%d" % os.getuid()
    return os.path.join(run, "yutu-dock.sock")


def parse(argv):
    argv = list(argv) or ["grid"]
    if argv[0] == "grid" and len(argv) == 1:
        argv = ["grid", "toggle"]
    t = tuple(argv)
    return t if t in COMMANDS else None


def send(cmd, environ=None, timeout=1.0):
    """True when the running dock took the command."""
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(sock_path(environ))
        s.sendall((" ".join(cmd) + "\n").encode())
        return s.recv(16).strip() == b"ok"
    except OSError:
        return False
    finally:
        s.close()


def decode(line):
    t = tuple((line or "").split())
    return t if t in COMMANDS else None


FAILED = "failed"


def send_failure(app_id, reason, environ=None, timeout=1.0):
    """`yutu-dock open` tells the running dock that an app could not start: "failed ID reason". True when taken."""
    from . import apps as A
    from . import launch as L
    if not A.SAFE_ID.match(app_id or ""):
        return False
    return send((FAILED, app_id, L.clean(reason)), environ, timeout)


def decode_failure(line):
    """"failed ID reason" -> (ID, reason) with the id checked and the reason cleaned, else None."""
    from . import apps as A
    from . import launch as L
    parts = (line or "").strip().split(None, 2)
    if len(parts) < 2 or parts[0] != FAILED or not A.SAFE_ID.match(parts[1]):
        return None
    return parts[1], L.clean(parts[2] if len(parts) > 2 else "")


def _run(argv, timeout=20):
    try:
        return subprocess.run(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout).returncode
    except (OSError, subprocess.TimeoutExpired):
        return 1


def _spawn(argv):
    try:
        subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return True
    except OSError:
        return False


def open_web(links=(), environ=None, find=None, execvp=os.execvp):
    """`yutu-dock web [LINK...]`: hand the links (or nothing) to the person's default browser through gtk-launch.
    The "Web browser" entry (apps.WEB_ID) runs this, so the dock shows our own icon and name while the browser is
    whichever one the person chose. Returns 1 (with a line on stderr) when no browser is installed."""
    from . import apps as A
    from . import launch as L
    find = find or (lambda d: L.find_entry(d, environ) is not None)
    target = A.pick_browser(find, environ)
    if target is None:
        sys.stderr.write("yutu-dock: no web browser is installed\n")
        return 1
    try:
        execvp("gtk-launch", ["gtk-launch", target] + [u for u in links if u])
    except OSError as e:
        sys.stderr.write("yutu-dock: could not run gtk-launch: %s\n" % e)
        return 1
    return 0


def main(argv=None, send_fn=None, run=_run, spawn=_spawn, environ=None):
    argv = sys.argv[1:] if argv is None else argv
    send_fn = send_fn or (lambda c: send(c, environ))
    if argv and argv[0] in ("-h", "--help", "help"):
        sys.stdout.write(USAGE)
        return 0
    if argv and argv[0] == "daemon":
        from . import app
        return app.main()
    if argv and argv[0] == "open":
        if len(argv) != 2:
            sys.stderr.write("yutu-dock: open needs one app id\n%s" % USAGE)
            return 2
        from . import launch
        return launch.open_app(argv[1], environ)
    if argv and argv[0] == "web":
        return open_web(argv[1:], environ)
    cmd = parse(argv)
    if cmd is None:
        sys.stderr.write("yutu-dock: unknown command: %s\n%s" % (" ".join(argv), USAGE))
        return 2
    if send_fn(cmd):
        return 0
    if cmd in (("grid", "close"), ("reload",), ("quit",)):
        return 0                                     # nothing running: nothing to close or reload
    # The grid was asked for but the dock is not running: start it (Type=notify: returns when it listens).
    if run(["systemctl", "--user", "start", SERVICE]) == 0 and send_fn(cmd):
        return 0
    # Never leave the owner with nothing: the plain launcher list still opens.
    sys.stderr.write("yutu-dock: the dock is not running (systemctl --user status %s); opening the app list\n"
                     % SERVICE)
    return 0 if spawn(["fuzzel"]) else 1
