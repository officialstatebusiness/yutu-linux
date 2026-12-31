"""One-click desktop layouts and the window style (extra features, 28 Dec 2026).

Layouts move only the bar, its middle and right items, and the dock; nothing else in the look changes, so the game
menu's own settings (home.*) and its key and pad button stay as they are (tests/test_layouts.py).

  dock      the bar at the top with the clock in the middle, the dock at the bottom (Yutu's usual desktop)
  taskbar   one bar at the bottom: the open windows in the middle, the clock on the right, no dock

Window style: "tiling" (side by side, the window manager's own layout) or "floating" (every window floats free).
New windows follow the rule render.window_style_lines writes; windows already open are set here, one by one.

NOT YET RUN ON LINUX: the window dispatch form (`window = "address:0x..."`) is checked in the test machine.
"""

import json

from . import look as L

LAYOUTS = ("dock", "taskbar")
LAYOUT_NAMES = {"dock": "Top bar and dock", "taskbar": "One bar at the bottom"}
LAYOUT_KEYS = ("bar.position", "bar.center", "bar.right", "dock.enabled")

# Windows that float by their own rule in hyprland.lua (Yutu's settings and helpers, Askaroo): going
# back to side by side leaves them floating.
OWN_FLOATING = ("org.yutu.", "askaroo")


def layout_changes(look, name):
    """{key: value} that turns the look (and the dock) into one layout. KeyError for an unknown name."""
    if name not in LAYOUTS:
        raise KeyError(name)
    center = [m for m in L.get_key(look, "bar.center", []) if m not in ("clock", "windows")]
    right = [m for m in L.get_key(look, "bar.right", []) if m not in ("clock", "windows")]
    if name == "dock":
        return {"bar.position": "top", "bar.center": ["clock"] + center, "bar.right": right, "dock.enabled": True}
    return {"bar.position": "bottom", "bar.center": ["windows"] + center, "bar.right": right + ["clock"],
            "dock.enabled": False}


def layout_now(look, dock_enabled):
    """The layout the desktop matches now, or None (the person's own arrangement)."""
    for name in LAYOUTS:
        want = layout_changes(look, name)
        have = {k: L.get_key(look, k) for k in LAYOUT_KEYS if k != "dock.enabled"}
        have["dock.enabled"] = dock_enabled
        if all(have[k] == v for k, v in want.items()):
            return name
    return None


def set_words(changes):
    """`moonmirror set` words for layout_changes (lists as JSON, booleans as on/off)."""
    words = []
    for key in sorted(changes):
        value = changes[key]
        words += [key, json.dumps(value) if isinstance(value, list) else ("true" if value is True else "false")
                  if isinstance(value, bool) else str(value)]
    return words


def next_style(style):
    return "tiling" if style == "floating" else "floating"


def restyle_argv(clients_json, style):
    """hyprctl dispatch argument lists that set windows already open to the style. Floating: every window that does
    not float yet. Tiling: every floating window except Yutu's own floating kinds (OWN_FLOATING) and pinned ones.
    Bad JSON gives nothing to do."""
    try:
        clients = json.loads(clients_json or "[]")
    except ValueError:
        return []
    out = []
    for c in clients if isinstance(clients, list) else []:
        if not isinstance(c, dict) or not str(c.get("address", "")).startswith("0x") or not c.get("mapped", True):
            continue
        if (c.get("workspace") or {}).get("id", 1) < 0:          # special (scratch) workspaces keep their own way
            continue
        if c.get("fullscreen") not in (None, 0, False):
            continue
        floating, cls = bool(c.get("floating")), str(c.get("class") or "").lower()
        if style == "floating" and not floating:
            action = "set"
        elif style == "tiling" and floating and not c.get("pinned") and not cls.startswith(OWN_FLOATING):
            action = "unset"
        else:
            continue
        address = "".join(ch for ch in str(c["address"]) if ch in "0123456789abcdefx")
        out.append(["hyprctl", "dispatch", 'hl.dsp.window.float({ action = "%s", window = "address:%s" })' % (action, address)])
    return out


def restyle_windows(style, runner):
    """Set the windows already open to the style. Returns how many were asked."""
    asks = restyle_argv(runner.read(["hyprctl", "clients", "-j"]), style)
    for argv in asks:
        runner.run(argv)
    return len(asks)
