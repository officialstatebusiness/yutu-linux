"""`yutu-dock open ID`: open an app for the dock and the grid, and say so in plain words when it cannot start.

Hyprland runs this command (hypr.launch_cmd), so the app belongs to the session and not to the dock's service: a
dock restart never closes it. This short helper:

  1. reads the app's menu entry and starts its program (Exec, with the menu field codes left out, in its Path),
     its output going to the system log under the app's id (a log stream, so nothing has to stay behind to read it);
  2. waits at most START_WAIT_S seconds for the program to end (one kernel wait, no polling) and then exits,
     leaving the app running;
  3. only when the program ended with an error in that time: tells the dock ("failed ID reason"), and the dock
     shows a notification such as "Terminal could not start." unless a window of that app has appeared.

Entries this helper does not start itself (D-Bus started apps, Terminal=true tools, anything it cannot read) go to
gtk-launch exactly as before. Pure Python, no GTK.
"""

import os
import re
import select
import shlex
import shutil
import socket
import subprocess
import sys
import time

from . import apps as A

START_WAIT_S = 8.0
JOURNAL_STREAM = "/run/systemd/journal/stdout"
MAX_REASON = 160
# Field codes in Exec (desktop entry spec). %f %F %u %U are files/URLs (none when opened from the dock), the rest
# are deprecated and dropped as the spec says.
_DROP_CODES = {"%f", "%F", "%u", "%U", "%d", "%D", "%n", "%N", "%v", "%m"}


# ---------------------------------------------------------------- the menu entry

def find_entry(app_id, environ=None):
    """(path, {key: value}) of the app's menu entry, or None. Subfolder ids ("kde-foo") are left to gtk-launch."""
    if not A.SAFE_ID.match(app_id or ""):
        return None
    for d in A.app_dirs(environ):
        path = os.path.join(d, app_id + ".desktop")
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                entry = A.parse_desktop(f.read())
        except OSError:
            continue
        return (path, entry) if entry else None
    return None


def exec_argv(entry, path=""):
    """The program and its arguments from Exec, or None when it cannot be read safely."""
    text = entry.get("Exec", "")
    if not text.strip():
        return None
    try:
        words = shlex.split(text, posix=True)
    except ValueError:
        return None
    out = []
    for w in words:
        if w in _DROP_CODES:
            continue
        if w == "%i":
            if entry.get("Icon"):
                out += ["--icon", entry["Icon"]]
            continue
        if w == "%c":
            out.append(entry.get("Name", ""))
            continue
        if w == "%k":
            out.append(path)
            continue
        w = re.sub(r"%(.)", lambda m: "%" if m.group(1) == "%" else "", w)   # "%%" is a plain "%"
        if w:
            out.append(w)
    return out or None


def watchable(entry):
    """True when this helper starts the program itself (see the module text)."""
    if entry.get("Type", "Application") != "Application":
        return False
    if A._truthy(entry.get("DBusActivatable")) or A._truthy(entry.get("Terminal")):
        return False
    return bool(entry.get("Exec", "").strip())


# ---------------------------------------------------------------- plain words

def plain_reason(status, lines=(), program=""):
    """One short sentence for the owner: why the app stopped. status: exit code (> 0) or -signal; lines: what it
    wrote last (may be empty when the log cannot be read)."""
    text = " ".join(lines).lower()
    if re.search(r"\b(opengl|egl|glx|glfw|vulkan|gpu|graphics driver|drm|mesa)\b", text):
        return "The graphics on this computer could not draw its window."
    if re.search(r"cannot open display|failed to connect to (the )?(wayland|display)|no display", text):
        return "It could not reach the screen."
    if status == 127 or "command not found" in text or "no such file" in text:
        return "Its program is missing. It may need to be installed again."
    if status == 126 or "permission denied" in text:
        return "It is not allowed to run."
    if status < 0:
        return "It stopped unexpectedly."
    last = ""
    for ln in reversed([" ".join(x.split()) for x in lines]):
        if ln and not ln.startswith(("Traceback", "File \"")):
            last = ln
            break
    if last:
        return clean(last)
    return "It closed with an error (code %d)." % status


def clean(text):
    """A reason as it may go into a notification: one line, printable, at most MAX_REASON characters."""
    t = "".join(ch if ch.isprintable() else " " for ch in (text or ""))
    t = " ".join(t.split())
    return t if len(t) <= MAX_REASON else t[:MAX_REASON - 1].rstrip() + "\u2026"


# ---------------------------------------------------------------- the system log

def journal_stream(tag, path=JOURNAL_STREAM):
    """A socket the program's output goes to: each line becomes a log entry with identifier `tag`. None when there
    is no system log (then the program writes where this helper writes)."""
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        s.connect(path)
        s.shutdown(socket.SHUT_RD)
        # identifier, unit id, priority, level prefix, to syslog, to kmsg, to console (journald's stream header)
        s.sendall(("%s\n\n6\n0\n0\n0\n0\n" % tag).encode())
        return s
    except OSError:
        s.close()
        return None


def read_log(tag, pid, run=subprocess.run, which=shutil.which, tries=2):
    """The last lines the program wrote (log entries of this one start: pid = this helper, which opened the
    stream), or [] when they cannot be read."""
    if which("journalctl") is None:
        return []
    for i in range(tries):
        try:
            r = run(["journalctl", "-q", "--no-pager", "-o", "cat", "-n", "12",
                     "SYSLOG_IDENTIFIER=%s" % tag, "_PID=%d" % pid],
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=3, text=True)
            lines = [ln for ln in (r.stdout or "").splitlines() if ln.strip()]
        except (OSError, subprocess.SubprocessError):
            return []
        if lines:
            return lines
        if i + 1 < tries:
            time.sleep(0.3)                    # the log may take a moment to write the last lines
    return []


# ---------------------------------------------------------------- waiting (no polling)

def wait_exit(proc, timeout):
    """The program's exit status if it ends within `timeout` s, else None (it keeps running)."""
    if hasattr(os, "pidfd_open"):
        try:
            fd = os.pidfd_open(proc.pid)
        except OSError:
            fd = None
        if fd is not None:
            try:
                ready, _w, _x = select.select([fd], [], [], timeout)
            finally:
                os.close(fd)
            if not ready:
                return None
            return proc.wait()
    try:
        return proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        return None


# ---------------------------------------------------------------- the command

def gtk_launch(app_id):
    try:
        os.execvp("gtk-launch", ["gtk-launch", app_id])
    except OSError as e:
        sys.stderr.write("yutu-dock: could not run gtk-launch: %s\n" % e)
        return 1


def report(app_id, reason, send):
    if not send(app_id, reason):
        sys.stderr.write("yutu-dock: %s could not start: %s\n" % (app_id, reason))


def open_app(app_id, environ=None, send=None, popen=subprocess.Popen, find=find_entry, fallback=gtk_launch,
             logs=read_log, stream=journal_stream, wait=wait_exit, timeout=START_WAIT_S):
    """Run by `yutu-dock open ID`. Returns the exit code of this helper (0 when the app started or was handed to
    gtk-launch, 127 when its program is missing, 126 when it may not run, else 1)."""
    from . import proto as P
    send = send or (lambda i, r: P.send_failure(i, r, environ))
    if not A.SAFE_ID.match(app_id or ""):
        sys.stderr.write("yutu-dock: not an app id: %r\n" % (app_id,))
        return 2
    found = find(app_id, environ)
    if found is None or not watchable(found[1]):
        return fallback(app_id)
    path, entry = found
    argv = exec_argv(entry, path)
    if argv is None:
        return fallback(app_id)
    cwd = entry.get("Path") or None
    if cwd and not os.path.isdir(cwd):
        cwd = None
    log = stream(app_id)
    out = log.fileno() if log is not None else None
    try:
        proc = popen(argv, stdin=subprocess.DEVNULL, stdout=out, stderr=out, cwd=cwd, start_new_session=True,
                     close_fds=True)
    except OSError as e:
        status = 127 if isinstance(e, FileNotFoundError) else 126
        report(app_id, plain_reason(status, [str(e)]), send)
        return status
    finally:
        if log is not None:
            log.close()                        # only the app holds the log stream now
    status = wait(proc, timeout)
    if status is None or status == 0:
        return 0                               # still running (the usual case), or handed to a running copy
    lines = logs(app_id, os.getpid()) if log is not None else []   # log entries carry the pid that opened the stream
    report(app_id, plain_reason(status, lines, argv[0]), send)
    return status if status in (126, 127) else 1
