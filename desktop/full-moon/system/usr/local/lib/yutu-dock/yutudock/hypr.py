"""Hyprland requests and events, over its two sockets (no hyprctl process per request).

  $XDG_RUNTIME_DIR/hypr/$HYPRLAND_INSTANCE_SIGNATURE/.socket.sock    requests ("j/clients", "dispatch ...")
  $XDG_RUNTIME_DIR/hypr/$HYPRLAND_INSTANCE_SIGNATURE/.socket2.sock   events, one "name>>data" line each

Hyprland 0.57 with a Lua config takes dispatches as Lua (`dispatch hl.dsp.focus({...})`); the old
"dispatch focuswindow address:..." form is refused there with "your syntax might need to be updated"
(checked in the test VM, 18 Dec 2026). Every dispatch below is built from checked values only (a window address
is hex, a desktop id matches apps.SAFE_ID), so nothing the owner or an app names can end up as Lua code.
"""

import json
import os
import re
import socket

from . import apps as A

ADDRESS = re.compile(r"^0x[0-9a-fA-F]{1,16}$")
# Events after which the dock's list of open windows may have changed.
WINDOW_EVENTS = frozenset(("openwindow", "closewindow", "activewindowv2", "movewindowv2", "windowtitlev2",
                           "configreloaded", "urgent"))


def socket_dir(environ=None):
    env = os.environ if environ is None else environ
    sig = env.get("HYPRLAND_INSTANCE_SIGNATURE")
    if not sig or "/" in sig:
        return None
    run = env.get("XDG_RUNTIME_DIR") or "/run/user/%d" % os.getuid()
    return os.path.join(run, "hypr", sig)


def request(cmd, environ=None, timeout=2.0):
    """One request on .socket.sock -> reply text, or None when Hyprland is not there."""
    d = socket_dir(environ)
    if d is None:
        return None
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(os.path.join(d, ".socket.sock"))
        s.sendall(cmd.encode())
        chunks = []
        while True:
            b = s.recv(65536)
            if not b:
                break
            chunks.append(b)
        return b"".join(chunks).decode("utf-8", "replace")
    except OSError:
        return None
    finally:
        s.close()


def clients(environ=None, req=request):
    reply = req("j/clients", environ)
    try:
        data = json.loads(reply) if reply else []
    except ValueError:
        return []
    return data if isinstance(data, list) else []


def active_address(environ=None, req=request):
    reply = req("j/activewindow", environ)
    try:
        data = json.loads(reply) if reply else {}
    except ValueError:
        return None
    a = data.get("address") if isinstance(data, dict) else None
    return a if isinstance(a, str) and ADDRESS.match(a) else None


def focus_cmd(address):
    if not ADDRESS.match(address or ""):
        raise ValueError("not a window address: %r" % (address,))
    return 'dispatch hl.dsp.focus({ window = "address:%s" })' % address


def close_cmd(address):
    if not ADDRESS.match(address or ""):
        raise ValueError("not a window address: %r" % (address,))
    return 'dispatch hl.dsp.window.close({ window = "address:%s" })' % address


def launch_cmd(app_id):
    """Hyprland starts the app (like a key bind does), so it does not belong to the dock's own service and keeps
    running when the dock restarts. `yutu-dock open` reads the menu entry, starts it and tells the dock when it
    could not start (launch.py); entries it does not start itself go to gtk-launch."""
    if not A.SAFE_ID.match(app_id or ""):
        raise ValueError("not a desktop id: %r" % (app_id,))
    return 'dispatch hl.dsp.exec_cmd("yutu-dock open %s")' % app_id  # brandlint: ok (Hyprland's function name)


def ok(reply):
    return reply is not None and reply.strip() == "ok"


def parse_event(line):
    """One .socket2.sock line -> (name, data)."""
    name, _, data = (line or "").rstrip("\n").partition(">>")
    return name, data


def needs_refresh(line):
    return parse_event(line)[0] in WINDOW_EVENTS


def active_from_event(line):
    """activewindowv2>>ADDR -> "0xADDR" (Hyprland leaves out the 0x here), "" for no window, None for other events."""
    name, data = parse_event(line)
    if name != "activewindowv2":
        return None
    data = data.strip()
    if not data or data == ",":
        return ""
    addr = data if data.startswith("0x") else "0x" + data
    return addr if ADDRESS.match(addr) else ""
