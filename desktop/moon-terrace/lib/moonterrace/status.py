"""The status strip of the game menu (design 3.1): the seal chip on the left; network, Bluetooth, sound, battery and
the clock on the right. Display only for a pad; with a mouse a click on the right side opens quick settings and a
click on the seal chip opens the menu.

The values come from quick settings' own readers (`quickmoon.commands`), run on the menu's worker, never on the
window's thread. What they cost:

  shown and still   one look a minute, in `minute()`, which app.py calls from its one clock timeout. No timer here.
  a change          network and Bluetooth say so themselves (two narrow bus subscriptions); what the signal carries is
                    shown at once, and the value is read again when a minute has passed since its last read (`Fresh`)
  hidden            nothing: `stop()` ends both subscriptions

Everything above `Drawn` is plain Python with no toolkit; the classes take the toolkit as `tk` (CONTRACT.md 9.1).
"""

import time

from quickmoon import commands as C
from quickmoon import icons as I

from . import layout
from . import model as M

NETWORK = "network"
BLUETOOTH = "bluetooth"
SOUND = "sound"
BATTERY = "battery"
NAMES = (NETWORK, BLUETOOTH, SOUND, BATTERY)         # the order on screen

READ_GAP_S = 60.0                                    # at most one read of a value a minute (design 10.1)
GAP_SLACK_S = 1.0                                    # a minute timer that fires a moment early still counts

SEAL_TEXT = "\u7389\u5154"                           # the seal chip, the only Chinese mark on the screen (section 2)

# u sizes (1u = height / 1080) and the px they never go under
ICON_U, ICON_MIN = 20, 16
SEAL_U, SEAL_MIN = 36, 28
SPACE_U, SPACE_MIN = 16, 10
BESIDE_U, BESIDE_MIN = 6, 4                          # between an icon and the words beside it

# Only these two objects are listened to. An access point's signal strength or a device's distance changes many
# times a second and would keep the menu awake; neither is among these properties.
NM_NAME = "org.freedesktop.NetworkManager"
NM_PATH = "/org/freedesktop/NetworkManager"
BLUEZ_NAME = "org.bluez"
BLUEZ_ADAPTER = "org.bluez.Adapter1"
PROPERTIES = "org.freedesktop.DBus.Properties"
CHANGED = "PropertiesChanged"
WIRED_TYPE = "802-3-ethernet"
WIFI_TYPE = "802-11-wireless"


# ---------------------------------------------------------------- pure: words, icons and when to read

def clock_text(now, clock_24h=True):
    """The clock: "21:07", or "9:07 PM" when the look's 24-hour clock is off. `now` is seconds since the epoch."""
    try:
        t = time.localtime(float(now))
    except (TypeError, ValueError, OverflowError, OSError):
        return ""
    if clock_24h:
        return "%02d:%02d" % (t.tm_hour, t.tm_min)
    return "%d:%02d %s" % (t.tm_hour % 12 or 12, t.tm_min, "AM" if t.tm_hour < 12 else "PM")


def battery_steps(percent, charging=False):
    """The battery as drawing steps in the form of quickmoon.icons (24 x 24 units), filled by its charge. Quick
    settings has no battery drawing, so it is made here. Charging shows as a gap for a plus sign in the filling."""
    try:
        p = max(0, min(100, int(percent)))
    except (TypeError, ValueError):
        p = 0
    out = [("M", 2.5, 7.5), ("L", 19, 7.5), ("L", 19, 16.5), ("L", 2.5, 16.5), ("Z",), ("S",),
           ("M", 21.5, 10.5), ("L", 21.5, 13.5), ("S",)]
    if charging:
        return out + [("M", 10.75, 9.5), ("L", 10.75, 14.5), ("M", 8.25, 12), ("L", 13.25, 12), ("S",)]
    if p:
        right = 4.5 + 12.5 * p / 100.0
        out += [("M", 4.5, 9.5), ("L", right, 9.5), ("L", right, 14.5), ("L", 4.5, 14.5), ("Z",), ("F",)]
    return out


def icon_steps(icon):
    """The drawing steps of one strip_items() icon: ("battery", percent, charging) from here, the rest from
    quickmoon.icons."""
    if icon[0] == BATTERY:
        return battery_steps(*icon[1:])
    return I.ops(icon[0], *icon[1:])


def _network_item(n):
    if n.get("wired"):
        return ("wired",), "Wired network"
    if n.get("wifi_blocked"):
        return ("wifi", 0, True), "Airplane mode"
    if not n.get("wifi_device"):
        return ("wifi", 0, True), "No network"
    if not n.get("wifi_on"):
        return ("wifi", 0, True), "Wi-Fi is off"
    name = M.clean_title(n.get("wifi_ssid") or "")
    if name:
        return ("wifi", 100, False), "Wi-Fi: %s" % name
    if n.get("wifi_linked"):                         # a signal said so; its name comes with the next read
        return ("wifi", 100, False), "Wi-Fi is connected"
    return ("wifi", 0, False), "Wi-Fi is not connected"


def strip_items(values):
    """((icon, words), ...) for the strip, in its fixed order. `values` maps NAMES to what the readers gave; None or
    a missing value (no battery, no Bluetooth, a tool that did not answer) is left out. Bluetooth that is off is
    left out too. `words` is the icon's name: what the pointer reads over it and a screen reader says."""
    out = []
    n = values.get(NETWORK)
    if isinstance(n, dict):
        out.append(_network_item(n))
    b = values.get(BLUETOOTH)
    if isinstance(b, dict) and b.get("on"):
        names = [M.clean_title(x) for x in b.get("connected") or ()]
        names = [x for x in names if x]
        out.append((("bluetooth",), "Bluetooth: %s" % ", ".join(names[:3]) if names else "Bluetooth is on"))
    v = values.get(SOUND)
    if v is not None:
        level, muted = min(100, max(0, int(v[0]))), bool(v[1])
        out.append((("volume", level, muted), "Sound is off" if muted else "Sound %d%%" % level))
    p = values.get(BATTERY)
    if isinstance(p, dict):
        out.append(((BATTERY, p["percent"], p.get("state") == "charging"), C.battery_words(p)))
    return tuple(out)


def beside(icon):
    """The words written next to an icon: the battery's charge. "" for the others, which say all with their form."""
    return "%d%%" % icon[1] if icon[0] == BATTERY else ""


def after_signal(name, value, changed):
    """`value` with what a bus signal just said put in, so the strip follows a switch at once without a read.
    `changed` is the signal's {property: value}. Returns `value` itself when it says nothing the strip shows."""
    if not isinstance(value, dict) or not isinstance(changed, dict):
        return value
    out = dict(value)
    if name == BLUETOOTH and isinstance(changed.get("Powered"), bool):
        out["on"] = changed["Powered"]
        if not out["on"]:
            out["connected"] = []
    if name == NETWORK:
        if isinstance(changed.get("WirelessEnabled"), bool):
            out["wifi_on"] = changed["WirelessEnabled"]
            if out["wifi_on"]:
                out["wifi_blocked"] = None
            else:
                out["wifi_ssid"] = None
                out["wifi_linked"] = False
        kind = changed.get("PrimaryConnectionType")
        if isinstance(kind, str):
            out["wired"] = kind == WIRED_TYPE
            out["wifi_linked"] = kind == WIFI_TYPE
            if kind != value.get("primary"):
                out["wifi_ssid"] = None              # another network, or none: the old name is not true any more
            out["primary"] = kind
    return out if out != value else value


def matters(name, changed):
    """True when a signal's changed properties can change what the strip shows (else it is not even noted)."""
    keys = {NETWORK: ("WirelessEnabled", "WirelessHardwareEnabled", "PrimaryConnection", "PrimaryConnectionType",
                      "State"),
            BLUETOOTH: ("Powered",)}.get(name, ())
    return isinstance(changed, dict) and any(k in changed for k in keys)


class Fresh(object):
    """At most one read of a value a minute. `may_read` says yes and notes the time, or says no and notes that the
    value is owed; `owed` is what `minute()` asks. No clock and no timer inside: the caller passes the time."""

    def __init__(self, gap_s=READ_GAP_S, slack_s=GAP_SLACK_S):
        self.gap = float(gap_s) - float(slack_s)
        self._last = {}
        self._owed = set()

    def may_read(self, name, now):
        last = self._last.get(name)
        if last is not None and 0 <= now - last < self.gap:     # a clock set back does not block the strip
            self._owed.add(name)
            return False
        self._last[name] = now
        self._owed.discard(name)
        return True

    def owed(self, name):
        return name in self._owed


def readers(run=None):
    """{name: function} of quick settings' readers. Sound and battery send no signals the menu could wait for, so
    `minute()` reads them; the battery is read from the kernel with no program."""
    run = run or C.Runner()
    return {NETWORK: lambda: C.network_summary(run), BLUETOOTH: lambda: C.bluetooth_state(run),
            SOUND: lambda: C.get_volume(run), BATTERY: C.battery}


def px(units, floor, u):
    return max(int(floor), int(units * u + 0.5))


# ---------------------------------------------------------------- small toolkit helpers (sheets.py uses them too)

class Drawn(object):
    """A line icon drawn in code, in the text colour of the widget around it. It draws only when it changes."""

    def __init__(self, tk, size, steps=()):
        self.steps = list(steps)
        self.widget = tk.Gtk.DrawingArea()
        self.widget.set_can_target(False)
        self.widget.set_halign(tk.Gtk.Align.CENTER)
        self.widget.set_valign(tk.Gtk.Align.CENTER)
        self.resize(size)
        self.widget.set_draw_func(self._draw)

    def resize(self, size):
        self.widget.set_content_width(int(size))
        self.widget.set_content_height(int(size))

    def set(self, steps):
        steps = list(steps)
        if steps != self.steps:
            self.steps = steps
            self.widget.queue_draw()

    def _draw(self, area, cr, w, h, *_data):
        c = area.get_color()
        size = min(w, h)
        cr.translate((w - size) / 2.0, (h - size) / 2.0)
        I.paint(cr, self.steps, size, (c.red, c.green, c.blue, c.alpha))


def on_click(tk, widget, fn, button=1):
    """Call fn() when `widget` is clicked. Plain boxes are used as buttons: they never take the keyboard, which the
    menu's window handles itself, and they have no style but the menu's own."""
    g = tk.Gtk.GestureClick()
    g.set_button(button)
    g.connect("released", lambda _g, _n, _x, _y: fn())
    widget.add_controller(g)
    return g


# ---------------------------------------------------------------- the strip

class Status(object):
    """`.widget` is the whole strip. `worker` is the menu's quickmoon.worker.Worker. `read`, `clock` and `bus` are
    for tests; `bus` is a function that returns the system bus connection or None."""

    def __init__(self, tk, worker, on_settings, on_menu, environ=None, read=None, clock=None, bus=None):
        self.tk = tk
        self.worker = worker
        self.environ = environ
        self.read = read or readers()
        self.clock = clock or time.time
        self._bus_of = bus or self._system_bus
        self._bus = None
        self.running = False
        self.values = {}
        self.fresh = Fresh()
        self.subs = {}                               # name -> subscription id, only while shown
        self.clock_24h = True
        self.items = ()
        self._build(on_settings, on_menu)

    # ------------------------------------------------------------ widgets

    def _build(self, on_settings, on_menu):
        Gtk = self.tk.Gtk
        self.widget = Gtk.CenterBox()
        self.widget.add_css_class("yt-status")       # the theme gives it its side margins and its text
        self.seal = Gtk.Box(accessible_role=Gtk.AccessibleRole.BUTTON, halign=Gtk.Align.START,
                            valign=Gtk.Align.CENTER)
        self.seal.add_css_class("yt-seal")
        self._name(self.seal, M.HINT_MENU)
        mark = Gtk.Label(label=SEAL_TEXT)
        mark.set_hexpand(True)
        self.seal.append(mark)
        on_click(self.tk, self.seal, on_menu)
        self.side = Gtk.Box(halign=Gtk.Align.END, valign=Gtk.Align.CENTER)
        on_click(self.tk, self.side, on_settings)
        self.slots = []                              # one per value, made once and re-used
        for _name in NAMES:
            icon = Drawn(self.tk, ICON_U)
            holder = Gtk.Box(accessible_role=Gtk.AccessibleRole.IMG)      # the pointer can hit it, unlike the icon
            holder.append(icon.widget)
            text = Gtk.Label(label="")
            text.set_visible(False)
            holder.append(text)
            holder.set_visible(False)
            self.side.append(holder)
            self.slots.append((holder, icon, text))
        self.clock_label = Gtk.Label(label="")
        self.clock_label.add_css_class("yt-clock")
        self.side.append(self.clock_label)
        self.widget.set_start_widget(self.seal)
        self.widget.set_end_widget(self.side)
        self.set_metrics(layout.metrics(1920, 1080))

    def _name(self, widget, words):
        """What the pointer reads over `widget`, and what a screen reader calls it."""
        widget.set_tooltip_text(words)
        widget.update_property([self.tk.Gtk.AccessibleProperty.LABEL], [words])

    def set_metrics(self, m):
        """Sizes from layout.metrics(): the strip fills m.status, the theme pads its sides."""
        self.widget.set_size_request(-1, m.status.h)
        seal = px(SEAL_U, SEAL_MIN, m.u)
        self.seal.set_size_request(seal, seal)
        self.side.set_spacing(px(SPACE_U, SPACE_MIN, m.u))
        for holder, icon, _text in self.slots:
            holder.set_spacing(px(BESIDE_U, BESIDE_MIN, m.u))
            icon.resize(px(ICON_U, ICON_MIN, m.u))

    def set_theme(self, theme):
        self.clock_24h = bool(getattr(theme, "clock_24h", True))
        for _holder, icon, _text in self.slots:
            icon.widget.queue_draw()
        if self.running:
            self._show_clock(self.clock())

    # ------------------------------------------------------------ shown and hidden

    def start(self):
        """The menu is shown: the last values at once, then a read of each value that is a minute old."""
        if self.running:
            return
        self.running = True
        now = self.clock()
        self._show_clock(now)
        self._paint()
        self._listen()
        for name in NAMES:
            self._read(name, now)

    def stop(self):
        """The menu hides: both subscriptions end. A read under way still fills `values`; nothing is drawn."""
        self.running = False
        subs, self.subs = self.subs, {}
        for handle in subs.values():
            try:
                self._bus.signal_unsubscribe(handle)
            except Exception:                        # noqa: BLE001 (the bus went away: so did the subscription)
                pass

    def minute(self, now):
        """Called by app.py's clock timeout, on the minute, only while the menu is shown."""
        if not self.running:
            return
        self._show_clock(now)
        for name in NAMES:
            if name not in self.subs or self.fresh.owed(name):
                self._read(name, now)

    def stats(self):
        return {"timers": 0, "watches": len(self.subs)}

    # ------------------------------------------------------------ reading

    def _read(self, name, now):
        if self.fresh.may_read(name, now):
            self.worker.submit(self.read[name], lambda value, name=name: self._got(name, value), key="status-" + name)

    def _got(self, name, value):
        self.values[name] = value
        if self.running:
            self._paint()

    def _show_clock(self, now):
        self.clock_label.set_text(clock_text(now, self.clock_24h))

    def _paint(self):
        items = strip_items(self.values)
        if items == self.items:
            return
        self.items = items
        for i, (holder, icon, text) in enumerate(self.slots):
            if i < len(items):
                icon.set(icon_steps(items[i][0]))
                self._name(holder, items[i][1])
                words = beside(items[i][0])
                text.set_text(words)
                text.set_visible(bool(words))
            holder.set_visible(i < len(items))

    # ------------------------------------------------------------ signals

    def _system_bus(self):
        Gio = self.tk.Gio
        try:
            conn = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            if conn is not None:
                conn.set_exit_on_close(False)        # a bus that goes away must not take the menu with it
            return conn
        except Exception:                            # noqa: BLE001 (no system bus: the minute reads still work)
            return None

    def _listen(self):
        if self._bus is None:
            self._bus = self._bus_of()
        if self._bus is None:
            return
        flags = self.tk.Gio.DBusSignalFlags.NONE
        for name, sender, path, arg0 in ((NETWORK, NM_NAME, NM_PATH, NM_NAME),
                                         (BLUETOOTH, BLUEZ_NAME, None, BLUEZ_ADAPTER)):
            if name in self.subs:
                continue

            def heard(_conn, _sender, _path, _iface, _signal, params, *_data, name=name):
                self._on_signal(name, params)
            try:
                self.subs[name] = self._bus.signal_subscribe(sender, PROPERTIES, CHANGED, path, arg0, flags, heard)
            except Exception:                        # noqa: BLE001 (then `minute()` reads it instead)
                self.subs.pop(name, None)

    def _on_signal(self, name, params):
        if not self.running:
            return
        try:
            changed = params.unpack()[1]
        except Exception:                            # noqa: BLE001 (not the shape a property change has)
            return
        if not matters(name, changed):
            return
        self.values[name] = after_signal(name, self.values.get(name), changed)
        self._paint()
        self._read(name, self.clock())
