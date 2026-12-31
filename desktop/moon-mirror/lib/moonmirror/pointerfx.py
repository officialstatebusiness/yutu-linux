"""Moon Mirror pointer effects: cursor trails and click effects, drawn on a click-through overlay.

Trails: comet, sparkle, neon (a glowing line), ember (warm sparks that drift up), ink (a brush stroke
that thins when you move fast and fades like drying ink).
Clicks: ripple, shockwave, burst, ink-drop (a drop of ink blooming in water, with small splashes).

How the pointer is seen (Hyprland 0.57.2, checked in its source, tag v0.57.2):
  * There is no pointer-motion or button event on Hyprland's event socket and no Lua event for them
    (wiki 0.57.0 "Lua events" list; src/config/lua). A user cannot read libinput, and a plugin is not
    allowed, so the compositor config does the noticing:
  * Clicks: hyprland_lua() writes `hl.bind("mouse:272", fn, { non_consuming = true })` (flag from
    src/config/lua/bindings/LuaBindingsToplevel.cpp; "non_consuming: key/mouse events will be passed to
    the active window", wiki 0.57.0 binds/flags). fn reads hl.get_cursor_pos() (LuaBindingsQuery.cpp)
    and sends hl.dsp.event(...) (ConfigActions.cpp: posts "custom>>DATA" on .socket2.sock). The click
    still reaches the window. No process is started per click.
  * Trails: a 10 Hz hl.timer (LuaBindingsToplevel.cpp, type "repeat") inside Hyprland compares the cursor
    position and sends ONE "move" event when the pointer starts moving after being still. Only then does
    this service ask Hyprland for the position (`cursorpos` on .socket.sock, src/ipc/s1/Commands.cpp) at
    the frame cap (30-60 Hz), and it stops asking 0.5 s after the pointer stops.
    Honest limits: a trail starts up to ~100 ms after the pointer starts moving, and it is built from
    samples at the frame cap (points in between are filled in along straight lines).

Expected cost (to be measured on the real machine; nothing here has run on Linux yet):
  * Both effects off: the service is not started (apply.py), Hyprland gets no extra bind or timer: zero.
  * Clicks only, idle: this process sleeps on the event socket: 0% CPU, ~35-45 MB RSS (Python + GTK).
    Per click: one event line, one overlay map, ~0.4 s of drawing at the frame cap, then the overlay is
    unmapped again (no surface on screen at all while idle).
  * Trails, pointer still: Hyprland runs a ~microsecond Lua check 10 times a second; this process sleeps.
  * Trails, pointer moving: one tiny socket request + particle step + GTK snapshot per frame at the cap
    (default 60). Estimated 2-5% of one core and a little GPU while the mouse moves, 0 within ~1.5 s of
    stopping (0.5 s still + the trail fading out).
  * Particles are capped (MAX_PARTICLES) so a frame never grows without bound.
  * Game mode: render.py drops the binds and the timer (DROPPABLE "pointer_fx"), and this process also
    reads the game state itself and stops all timers and unmaps the overlay. Nothing runs during a game.

The drawing maths (particles, fades, shapes) are pure functions below and unit-tested; the GTK part is
in main() and only turns shapes into GSK render nodes.
"""

import math
import os
import re
import socket
import sys
import time

# ---------------------------------------------------------------- settings (look keys)

TRAILS = ("off", "comet", "sparkle", "neon", "ember", "ink")
CLICKS = ("off", "ripple", "shockwave", "burst", "ink-drop")
# Colour sources: the look's own colours, or two fixed ink colours of Yutu's own.
COLOR_SOURCES = ("accent", "accent2", "accent3", "text", "cinnabar", "ink")
FIXED_COLORS = {"cinnabar": "#D2452F", "ink": "#2A3440"}
_HEX = re.compile(r"^#[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?$")


def _one_of(*options):
    def check(v):
        return isinstance(v, str) and v in options
    check.options = options
    return check


def _num(lo, hi, integer=False):
    def check(v):
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return False
        if integer and int(v) != v:
            return False
        return lo <= v <= hi
    check.range = (lo, hi, integer)
    return check


# Same shape as look.SCHEMA entries: dotted key -> (default, check, label). look.py can do
# SCHEMA.update(pointerfx.SCHEMA_ADDITIONS) (this module imports nothing from look, so no import loop).
SCHEMA_ADDITIONS = {
    "pointer.trail": ("off", _one_of(*TRAILS), "Cursor trail"),
    "pointer.click": ("off", _one_of(*CLICKS), "Click effect"),
    "pointer.color": ("accent", _one_of(*COLOR_SOURCES), "Pointer effect colour"),
    "pointer.size": (1.0, _num(0.5, 2.0), "Pointer effect size"),
    "pointer.fps": (60, _num(30, 60, integer=True), "Pointer effect frame cap"),
}

DROP_NAME = "pointer_fx"       # to add to look.DROPPABLE and the default performance.drop list


def settings(look):
    """The pointer settings of a look, each one checked; anything missing or bad falls back to its default.
    Returns {"trail", "click", "rgba", "size", "fps"} with rgba as floats 0..1."""
    node = look.get("pointer") if isinstance(look, dict) else None
    node = node if isinstance(node, dict) else {}
    out = {}
    for key, (default, check, _label) in SCHEMA_ADDITIONS.items():
        name = key.split(".", 1)[1]
        value = node.get(name, default)
        if isinstance(default, float) and isinstance(value, int) and not isinstance(value, bool):
            value = float(value)
        out[name] = value if check(value) else default
    if isinstance(look, dict) and look.get("performance", {}).get("lite_desktop") is True:
        out["trail"] = out["click"] = "off"
    colors = look.get("colors", {}) if isinstance(look, dict) else {}
    src = out.pop("color")
    hex_color = FIXED_COLORS.get(src) or (colors.get(src) if isinstance(colors, dict) else None)
    if not (isinstance(hex_color, str) and _HEX.match(hex_color)):
        hex_color = "#3A8AC7"
    out["rgba"] = hex_rgba(hex_color)
    return out


def enabled(s):
    return s["trail"] != "off" or s["click"] != "off"


def hex_rgba(h):
    h = h.lstrip("#")
    a = int(h[6:8], 16) / 255.0 if len(h) == 8 else 1.0
    return (int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0, a)


# ---------------------------------------------------------------- Hyprland config snippet

EVENT_TAG = "moonmirror-pointer"
NAMESPACE = "moonmirror-pointer"
MOVE_CHECK_MS = 100            # Hyprland-side "did the pointer start moving" check (10 Hz)
CLICK_BUTTONS = (272, 273)     # left, right (wiki 0.57.0 binds/devices/mouse)


def hyprland_lua(s):
    """Lua for hypr/yutu-look.lua (render.py appends it). Empty when both effects are off, so in game mode
    (pointer_fx dropped) Hyprland has no extra bind or timer at all. No user text goes into it."""
    if not enabled(s):
        return ""
    out = ["-- Moon Mirror pointer effects. Clicks still reach the window (non_consuming); the only extra",
           "-- work is one line on the event socket per click and, for trails, a 10 Hz position check.",
           'hl.layer_rule({ name = "moonmirror-pointer", match = { namespace = "^%s$" }, no_anim = true })'
           % NAMESPACE]
    if s["click"] != "off":
        out += ["local function mmPointerClick(button)",
                "    return function()",
                "        local p = hl.get_cursor_pos()",
                "        if p then",
                '            hl.dispatch(hl.dsp.event(string.format("%s click %%d %%d %%d", button,'
                % EVENT_TAG,
                "                math.floor(p.x), math.floor(p.y))))",
                "        end",
                "    end",
                "end"]
        for b in CLICK_BUTTONS:
            out.append('hl.bind("mouse:%d", mmPointerClick(%d), { non_consuming = true })' % (b, b))
    if s["trail"] != "off":
        out += ["local mmLast, mmStill = nil, true",
                "hl.timer(function()",
                "    local p = hl.get_cursor_pos()",
                "    if not p then return end",
                "    local moved = mmLast ~= nil and (math.abs(p.x - mmLast.x) + math.abs(p.y - mmLast.y)) >= 2",
                '    if moved and mmStill then hl.dispatch(hl.dsp.event("%s move")) end' % EVENT_TAG,
                "    mmStill = not moved",
                "    mmLast = p",
                'end, { timeout = %d, type = "repeat" })' % MOVE_CHECK_MS]
    out.append("")
    return "\n".join(out)


# ---------------------------------------------------------------- parsing (event socket, requests)

_COORD_LIMIT = 1_000_000


def parse_event(line):
    """One line from .socket2.sock -> ("click", button, x, y) | ("move",) | ("monitors",) | None."""
    name, _, data = line.rstrip("\n").partition(">>")
    if name in ("monitoradded", "monitorremoved", "configreloaded"):
        return ("monitors",)
    if name != "custom":
        return None
    parts = data.split()
    if not parts or parts[0] != EVENT_TAG:
        return None
    if parts[1:] == ["move"]:
        return ("move",)
    if len(parts) == 5 and parts[1] == "click":
        try:
            button, x, y = int(parts[2]), int(parts[3]), int(parts[4])
        except ValueError:
            return None
        if button in CLICK_BUTTONS and abs(x) < _COORD_LIMIT and abs(y) < _COORD_LIMIT:
            return ("click", button, x, y)
    return None


def parse_cursorpos(text):
    """`cursorpos` reply "812, 400" -> (812, 400), or None."""
    m = re.match(r"^\s*(-?\d+)\s*,\s*(-?\d+)\s*$", text or "")
    if not m:
        return None
    x, y = int(m.group(1)), int(m.group(2))
    if abs(x) >= _COORD_LIMIT or abs(y) >= _COORD_LIMIT:
        return None
    return (x, y)


def monitor_rects(monitors):
    """`j/monitors` JSON -> [(name, x, y, w, h)] in global layout (logical) coordinates.
    Hyprland reports width/height in pixels of the mode (Commands.cpp: m_pixelSize) and x/y in layout
    coordinates; logical size = pixels / scale, swapped for 90/270 degree transforms (odd values)."""
    out = []
    for m in monitors if isinstance(monitors, list) else []:
        try:
            if m.get("disabled"):
                continue
            scale = float(m.get("scale") or 1.0) or 1.0
            w, h = float(m["width"]) / scale, float(m["height"]) / scale
            if int(m.get("transform", 0)) % 2 == 1:
                w, h = h, w
            out.append((str(m["name"]), float(m["x"]), float(m["y"]), w, h))
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    return out


def locate(rects, x, y):
    """Which monitor a global point is on -> (name, local x, local y), or None."""
    for name, mx, my, w, h in rects:
        if mx <= x < mx + w and my <= y < my + h:
            return name, x - mx, y - my
    return None


def hypr_request_path(environ=None):
    env = os.environ if environ is None else environ
    sig = env.get("HYPRLAND_INSTANCE_SIGNATURE")
    if not sig or "/" in sig:
        return None
    base = env.get("XDG_RUNTIME_DIR", "/run/user/%d" % os.getuid())
    return os.path.join(base, "hypr", sig, ".socket.sock")


def hypr_request(path, command, timeout=0.05):
    """One request on Hyprland's request socket (open, write, read to close; the wiki says never to leave
    it open). `command` is always one of our fixed strings. Returns the reply text or None."""
    if not path:
        return None
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(path)
        s.sendall(command.encode())
        chunks = []
        while True:
            c = s.recv(65536)
            if not c:
                break
            chunks.append(c)
            if sum(len(x) for x in chunks) > 1 << 20:
                break
        return b"".join(chunks).decode("utf-8", "replace")
    except OSError:
        return None
    finally:
        s.close()


# ---------------------------------------------------------------- motion gate

class MotionGate:
    """Decides when to sample the pointer. Asleep until woken by a "move" event; then sampled every frame;
    goes back to sleep STILL_STOP seconds after the last real movement."""

    STILL_STOP = 0.5
    MIN_MOVE = 1.0

    def __init__(self):
        self.active = False
        self.last = None
        self.last_move = 0.0

    def wake(self, now):
        if not self.active:
            self.last = None        # do not draw a line from where the pointer was long ago
        self.active = True
        self.last_move = now

    def feed(self, pos, now):
        """Feed one sample. Returns the previous sample if the pointer moved (draw from it to pos)."""
        if not self.active:
            return None
        prev = self.last
        self.last = pos
        if pos is None:
            self.active = False
            return None
        if prev is not None and math.hypot(pos[0] - prev[0], pos[1] - prev[1]) >= self.MIN_MOVE:
            self.last_move = now
            return prev
        if now - self.last_move >= self.STILL_STOP:
            self.active = False
        return None

    def stop(self):
        self.active = False
        self.last = None


def frame_interval_ms(fps):
    fps = min(60, max(30, int(fps)))
    return max(1, int(round(1000.0 / fps)))


def needs_frames(gate, particles):
    return gate.active or bool(particles)


# ---------------------------------------------------------------- particles (pure)

MAX_PARTICLES = 240
MAX_SEGMENT = 400.0      # longer jumps (monitor change, teleport) are not filled in
MAX_DABS = 24            # points filled in per segment


class P:
    __slots__ = ("kind", "x", "y", "vx", "vy", "born", "life", "size", "seed")

    def __init__(self, kind, x, y, born, life, size, vx=0.0, vy=0.0, seed=0.0):
        self.kind, self.x, self.y, self.vx, self.vy = kind, x, y, vx, vy
        self.born, self.life, self.size, self.seed = born, life, size, seed

    def __repr__(self):
        return "P(%s %.0f,%.0f age-life %.2f)" % (self.kind, self.x, self.y, self.life)


# per kind: (drag per second, upward lift px/s^2)
PHYSICS = {"ember": (1.5, 90.0), "spark": (3.0, 0.0), "shard": (7.0, 0.0), "splat": (9.0, 0.0)}


def ease_out(t):
    t = min(1.0, max(0.0, t))
    return 1.0 - (1.0 - t) ** 3


def fade(t, power=1.0):
    t = min(1.0, max(0.0, t))
    return (1.0 - t) ** power


def lerp_rgba(a, b, t):
    t = min(1.0, max(0.0, t))
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(4))


def _with_alpha(rgba, alpha):
    return (rgba[0], rgba[1], rgba[2], max(0.0, min(1.0, rgba[3] * alpha)))


def _segment_points(prev, cur, spacing):
    """Points from prev (exclusive) to cur (inclusive) every `spacing` px, at most MAX_DABS."""
    dx, dy = cur[0] - prev[0], cur[1] - prev[1]
    dist = math.hypot(dx, dy)
    if dist > MAX_SEGMENT or dist < 1e-6:
        return [cur]
    n = max(1, min(MAX_DABS, int(dist / spacing)))
    return [(prev[0] + dx * i / n, prev[1] + dy * i / n) for i in range(1, n + 1)]


def trail_spawn(style, prev, cur, now, dt, size, rng):
    """New particles for one pointer step from prev to cur (dt seconds apart)."""
    if style == "off" or cur is None:
        return []
    prev = prev or cur
    dist = math.hypot(cur[0] - prev[0], cur[1] - prev[1])
    speed = dist / dt if dt > 0 else 0.0
    out = []
    if style == "comet":
        for x, y in _segment_points(prev, cur, 5.0):
            out.append(P("comet", x, y, now, 0.32, 6.0 * size))
    elif style == "neon":
        for x, y in _segment_points(prev, cur, 3.0):
            out.append(P("neon", x, y, now, 0.24, 3.0 * size))
    elif style == "ink":
        # A brush thins when it moves fast and swells when slow.
        r = size * min(7.0, max(2.0, 7.0 - speed / 300.0))
        for x, y in _segment_points(prev, cur, 2.5):
            out.append(P("ink", x, y, now, 0.9, r, seed=rng.random()))
    elif style == "sparkle":
        for _ in range(1 + int(min(dist, 120) / 40)):
            a = rng.uniform(0, 2 * math.pi)
            v = rng.uniform(20, 70)
            out.append(P("spark", cur[0] + rng.uniform(-6, 6), cur[1] + rng.uniform(-6, 6), now,
                         rng.uniform(0.45, 0.75), rng.uniform(2.0, 4.0) * size,
                         math.cos(a) * v, math.sin(a) * v, rng.random()))
    elif style == "ember":
        for _ in range(1 + int(min(dist, 90) / 45)):
            out.append(P("ember", cur[0] + rng.uniform(-4, 4), cur[1] + rng.uniform(-4, 4), now,
                         rng.uniform(0.6, 1.0), rng.uniform(1.6, 3.2) * size,
                         rng.uniform(-25, 25), rng.uniform(-50, -15), rng.random()))
    return out


def click_spawn(style, x, y, now, size, rng):
    """New particles for one click at (x, y)."""
    out = []
    if style == "ripple":
        out.append(P("ripple", x, y, now, 0.45, 38.0 * size))
        out.append(P("ripple", x, y, now + 0.09, 0.45, 26.0 * size))
    elif style == "shockwave":
        out.append(P("shock", x, y, now, 0.35, 90.0 * size))
        out.append(P("flash", x, y, now, 0.12, 14.0 * size))
    elif style == "burst":
        n = 12
        for i in range(n):
            a = 2 * math.pi * i / n + rng.uniform(-0.15, 0.15)
            v = rng.uniform(260, 420) * size
            out.append(P("shard", x, y, now, rng.uniform(0.38, 0.5), 3.0 * size,
                         math.cos(a) * v, math.sin(a) * v, rng.random()))
    elif style == "ink-drop":
        out.append(P("bloom", x, y, now, 1.0, 24.0 * size, seed=rng.random()))
        for _ in range(rng.randint(5, 7)):
            a = rng.uniform(0, 2 * math.pi)
            d = rng.uniform(12, 30) * size
            out.append(P("splat", x + math.cos(a) * d, y + math.sin(a) * d, now, rng.uniform(0.7, 1.0),
                         rng.uniform(1.5, 4.0) * size, math.cos(a) * 30, math.sin(a) * 30, rng.random()))
    return out


def step(particles, now, dt):
    """Move particles by dt seconds and drop the dead ones. Returns the live list (new list)."""
    live = []
    for p in particles:
        if now - p.born >= p.life:
            continue
        drag, lift = PHYSICS.get(p.kind, (0.0, 0.0))
        if (p.vx or p.vy or lift) and now >= p.born:
            k = math.exp(-drag * dt)
            p.vx *= k
            p.vy = p.vy * k - lift * dt
            p.x += p.vx * dt
            p.y += p.vy * dt
        live.append(p)
    return live


def add_capped(particles, new):
    """Append, then drop the oldest so there are never more than MAX_PARTICLES."""
    particles.extend(new)
    if len(particles) > MAX_PARTICLES:
        del particles[:len(particles) - MAX_PARTICLES]
    return particles


WHITE = (1.0, 1.0, 1.0, 1.0)
EMBER_GOLD = (1.0, 0.77, 0.42, 1.0)


def shapes(particles, now, rgba):
    """Draw list for one frame: ("dot", x, y, r, rgba) | ("ring", x, y, r, width, rgba) |
    ("spark", x, y, half_length, width, rgba). Coordinates are those of the particles."""
    out = []
    for p in particles:
        if now < p.born:
            continue
        t = (now - p.born) / p.life
        if t >= 1.0:
            continue
        k = p.kind
        if k == "comet":
            out.append(("dot", p.x, p.y, max(0.5, p.size * (1.0 - t)), _with_alpha(rgba, fade(t, 1.4) * 0.9)))
        elif k == "neon":
            a = fade(t, 1.2)
            out.append(("dot", p.x, p.y, p.size * 2.4, _with_alpha(rgba, 0.22 * a)))
            out.append(("dot", p.x, p.y, p.size, _with_alpha(lerp_rgba(rgba, WHITE, 0.55), a)))
        elif k == "ink":
            # Dries from the edges: radius shrinks a little, alpha slowly, three bristle dots per dab.
            a = fade(t, 1.6) * 0.85
            r = p.size * (1.0 - 0.25 * t)
            out.append(("dot", p.x, p.y, r, _with_alpha(rgba, a)))
            ang = p.seed * 2 * math.pi
            for j, off in enumerate((0.75, -0.65)):
                bx = p.x + math.cos(ang + j) * r * off
                by = p.y + math.sin(ang + j) * r * off
                out.append(("dot", bx, by, r * 0.45, _with_alpha(rgba, a * 0.6)))
        elif k == "spark":
            tw = 0.55 + 0.45 * math.sin(p.seed * 6.283 + (now - p.born) * 24.0)
            a = fade(t) * tw
            out.append(("spark", p.x, p.y, p.size * 1.6, max(0.8, p.size * 0.35),
                        _with_alpha(lerp_rgba(rgba, WHITE, 0.35), a)))
        elif k == "ember":
            out.append(("dot", p.x, p.y, p.size * (1.0 - 0.4 * t),
                        _with_alpha(lerp_rgba(rgba, EMBER_GOLD, 0.35 + 0.65 * t), fade(t, 1.3))))
        elif k == "ripple":
            out.append(("ring", p.x, p.y, max(1.0, p.size * ease_out(t)), max(0.8, 3.0 * (1.0 - t)),
                        _with_alpha(rgba, fade(t, 1.5))))
        elif k == "shock":
            out.append(("ring", p.x, p.y, max(1.0, p.size * ease_out(t)), max(0.8, 7.0 * (1.0 - t) ** 2),
                        _with_alpha(lerp_rgba(rgba, WHITE, 0.3), fade(t, 1.2))))
        elif k == "flash":
            out.append(("dot", p.x, p.y, p.size * (0.6 + 0.4 * t), _with_alpha(WHITE, 0.7 * fade(t))))
        elif k == "shard":
            out.append(("dot", p.x, p.y, max(0.5, p.size * (1.0 - t)), _with_alpha(rgba, fade(t, 1.2))))
        elif k == "bloom":
            # An ink drop spreading in water: fast swell, soft dark core, pale wet rim.
            r = max(1.0, p.size * ease_out(min(1.0, t * 2.2)))
            a = fade(t, 1.8)
            out.append(("dot", p.x, p.y, r * 1.25, _with_alpha(rgba, 0.18 * a)))
            out.append(("dot", p.x, p.y, r, _with_alpha(rgba, 0.75 * a)))
            out.append(("ring", p.x, p.y, r * 1.25, 1.5, _with_alpha(lerp_rgba(rgba, WHITE, 0.5), 0.35 * a)))
        elif k == "splat":
            out.append(("dot", p.x, p.y, p.size * (1.0 - 0.3 * t), _with_alpha(rgba, 0.8 * fade(t, 1.5))))
    return out


def split_by_monitor(prims, rects, margin=120.0):
    """Global-coordinate draw list -> {monitor name: draw list in that monitor's local coordinates}.
    A shape near an edge goes to both monitors so nothing is cut off at the seam."""
    out = {name: [] for name, *_ in rects}
    for prim in prims:
        x, y = prim[1], prim[2]
        for name, mx, my, w, h in rects:
            if mx - margin <= x < mx + w + margin and my - margin <= y < my + h + margin:
                out[name].append((prim[0], x - mx, y - my) + tuple(prim[3:]))
    return out


# ---------------------------------------------------------------- GTK service

def main():
    """moonmirror pointer: the overlay service (moonmirror-pointer.service). Linux + Hyprland only."""
    import ctypes
    import json
    import random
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
    gi.require_version("Gsk", "4.0")
    gi.require_version("Graphene", "1.0")
    gi.require_foreign("cairo")
    try:
        gi.require_version("Gtk4LayerShell", "1.0")
        from gi.repository import Gtk4LayerShell as LS
    except (ValueError, ImportError):
        LS = None
    import cairo
    from gi.repository import Gdk, Gio, GLib, Graphene, Gsk, Gtk

    from . import game as G
    from . import look as L

    if LS is None:
        sys.stderr.write("moonmirror pointer: gtk4-layer-shell is missing; not starting\n")
        return 1
    req_path = hypr_request_path()
    if not req_path or not os.path.exists(req_path):
        sys.stderr.write("moonmirror pointer: not inside the Full Moon desktop session\n")
        return 1

    def rgba_obj(c):
        o = Gdk.RGBA()
        o.red, o.green, o.blue, o.alpha = c
        return o

    class Canvas(Gtk.Widget):
        __gtype_name__ = "MoonMirrorPointerCanvas"

        def __init__(self):
            super().__init__()
            self.prims = []
            self.set_can_target(False)
            self.set_can_focus(False)
            self.set_hexpand(True)
            self.set_vexpand(True)

        def do_snapshot(self, snap):
            for prim in self.prims:
                kind, x, y = prim[0], prim[1], prim[2]
                if kind == "dot":
                    r, col = prim[3], prim[4]
                    rect = Graphene.Rect().init(x - r, y - r, 2 * r, 2 * r)
                    snap.push_rounded_clip(Gsk.RoundedRect().init_from_rect(rect, r))
                    snap.append_color(rgba_obj(col), rect)
                    snap.pop()
                elif kind == "ring":
                    r, w, col = prim[3], prim[4], prim[5]
                    rect = Graphene.Rect().init(x - r, y - r, 2 * r, 2 * r)
                    c = rgba_obj(col)
                    snap.append_border(Gsk.RoundedRect().init_from_rect(rect, r), [w, w, w, w], [c, c, c, c])
                elif kind == "spark":
                    h, w, col = prim[3], prim[4], prim[5]
                    c = rgba_obj(col)
                    snap.append_color(c, Graphene.Rect().init(x - h, y - w / 2, 2 * h, w))
                    snap.append_color(c, Graphene.Rect().init(x - w / 2, y - h, w, 2 * h))

    class Pointer(Gtk.Application):
        def __init__(self):
            super().__init__(application_id="org.yutu.MoonMirror.Pointer",
                             flags=Gio.ApplicationFlags.NON_UNIQUE)
            self.look = L.load()
            self.s = settings(self.look)
            self.game = G.read_state()["active"]
            self.rng = random.Random()
            self.gate = MotionGate()
            self.particles = []
            self.rects = []
            self.wins = {}          # monitor name -> (window, canvas)
            self.timer = 0
            self.last_tick = 0.0
            self.monitors = []
            self.conn = None

        def do_activate(self):
            self.hold()
            css = Gtk.CssProvider()
            css.load_from_string("window.moonmirror-pointer { background: transparent; }")
            Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                      Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            for path, cb in ((L.look_path(), self.on_look), (G.state_path(), self.on_game)):
                m = Gio.File.new_for_path(path).monitor_file(Gio.FileMonitorFlags.WATCH_MOVES, None)
                m.set_rate_limit(300)
                m.connect("changed", cb)
                self.monitors.append(m)
            self.refresh_monitors()
            self.connect_events()
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, self.on_quit)

        def on_quit(self, *_):
            self.stop()
            self.quit()
            return GLib.SOURCE_REMOVE

        # ---- state
        def on_look(self, *_):
            self.look = L.load()
            self.s = settings(self.look)
            if not enabled(self.s):
                self.stop()

        def on_game(self, *_):
            self.game = G.read_state()["active"]
            if self.game:
                self.stop()

        def stop(self):
            if self.timer:
                GLib.source_remove(self.timer)
                self.timer = 0
            self.gate.stop()
            self.particles = []
            for win, canvas in self.wins.values():
                canvas.prims = []
                win.set_visible(False)

        # ---- monitors and windows (one click-through overlay per monitor, unmapped while idle)
        def refresh_monitors(self):
            try:
                self.rects = monitor_rects(json.loads(hypr_request(req_path, "j/monitors", 1.0) or "[]"))
            except ValueError:
                self.rects = []
            for win, _c in self.wins.values():
                win.destroy()
            self.wins = {}
            mons = Gdk.Display.get_default().get_monitors()
            for i in range(mons.get_n_items()):
                mon = mons.get_item(i)
                name = mon.get_connector()
                if not any(r[0] == name for r in self.rects):
                    continue
                win = Gtk.Window(application=self)
                win.add_css_class("moonmirror-pointer")
                win.set_decorated(False)
                LS.init_for_window(win)
                LS.set_namespace(win, NAMESPACE)
                LS.set_layer(win, LS.Layer.OVERLAY)
                LS.set_monitor(win, mon)
                for edge in (LS.Edge.TOP, LS.Edge.BOTTOM, LS.Edge.LEFT, LS.Edge.RIGHT):
                    LS.set_anchor(win, edge, True)
                LS.set_exclusive_zone(win, -1)
                LS.set_keyboard_mode(win, LS.KeyboardMode.NONE)
                canvas = Canvas()
                win.set_child(canvas)
                win.connect("map", self.click_through)
                self.wins[name] = (win, canvas)

        @staticmethod
        def click_through(win):
            # Empty input region: every click and movement goes to whatever is below.
            surface = win.get_surface()
            if surface is not None:
                surface.set_input_region(cairo.Region())

        # ---- Hyprland events (sleeps here while idle)
        def connect_events(self):
            path = G.hypr_socket()
            try:
                self.conn = Gio.SocketClient.new().connect(Gio.UnixSocketAddress.new(path), None)
            except (GLib.Error, TypeError):
                sys.stderr.write("moonmirror pointer: cannot read the window manager's events\n")
                self.quit()
                return
            stream = Gio.DataInputStream.new(self.conn.get_input_stream())
            stream.read_line_async(GLib.PRIORITY_DEFAULT, None, self.on_line, stream)

        def on_line(self, stream, result, _data):
            try:
                line, _ = stream.read_line_finish_utf8(result)
            except GLib.Error:
                line = None
            if line is None:
                self.quit()          # Hyprland went away; systemd restarts us with the session
                return
            ev = parse_event(line)
            if ev is not None:
                self.handle(ev)
            stream.read_line_async(GLib.PRIORITY_DEFAULT, None, self.on_line, stream)

        def handle(self, ev):
            if ev[0] == "monitors":
                self.stop()
                self.refresh_monitors()
                return
            if self.game or not enabled(self.s):
                return
            now = time.monotonic()
            if ev[0] == "click" and self.s["click"] != "off":
                add_capped(self.particles, click_spawn(self.s["click"], ev[2], ev[3], now, self.s["size"],
                                                       self.rng))
            elif ev[0] == "move" and self.s["trail"] != "off":
                self.gate.wake(now)
            else:
                return
            self.start_ticking()

        # ---- frames (only while something moves or fades)
        def start_ticking(self):
            if not self.timer:
                self.last_tick = time.monotonic()
                self.timer = GLib.timeout_add(frame_interval_ms(self.s["fps"]), self.tick)

        def tick(self):
            now = time.monotonic()
            dt = min(0.1, max(0.0, now - self.last_tick))
            self.last_tick = now
            if self.gate.active:
                pos = parse_cursorpos(hypr_request(req_path, "cursorpos"))
                prev = self.gate.feed(pos, now)
                if prev is not None:
                    add_capped(self.particles, trail_spawn(self.s["trail"], prev, pos, now, dt or 1 / 60,
                                                           self.s["size"], self.rng))
            self.particles = step(self.particles, now, dt)
            per_mon = split_by_monitor(shapes(self.particles, now, self.s["rgba"]), self.rects)
            for name, (win, canvas) in self.wins.items():
                prims = per_mon.get(name, [])
                if prims or canvas.prims:
                    canvas.prims = prims
                    if prims and not win.get_visible():
                        win.set_visible(True)
                    elif not prims and win.get_visible():
                        win.set_visible(False)
                    canvas.queue_draw()
            if needs_frames(self.gate, self.particles):
                return GLib.SOURCE_CONTINUE
            self.timer = 0
            return GLib.SOURCE_REMOVE

    return Pointer().run([sys.argv[0]])


if __name__ == "__main__":
    sys.exit(main())
