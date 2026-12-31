"""The resident quick-settings app: three GTK 4 layer-shell surfaces, all hidden until asked for.

  panel    (namespace yutu-quick-panel, overlay layer)  quick settings; keyboard "on demand" so Escape and the
           Wi-Fi password field work; closes on Escape, on losing focus, or on a click outside. Pages: main, wifi,
           bluetooth, sound, display, power, session, notifications (`yutu-quick panel open SECTION` opens one)
  catcher  (yutu-quick-catcher, top layer)  a clear sheet under the panel, only while it is open: a click on it
           (empty desktop and the bar included) closes the panel. It covers the bar too (exclusive zone -1), so
           the pointer leaves the bar icon and the bar's hover label goes away instead of sitting on the panel's
           title (build #13, pictures 08, 10, 22); a click on the bar while the panel is open just closes it. It
           draws one fully clear cairo frame: GTK sends no frame at all for a window with nothing to draw, and a
           layer surface without a frame is never mapped (build #12: the catcher never showed up in Hyprland)
  osd      (yutu-quick-osd, overlay layer)  the level pill; never takes keyboard focus, lets clicks through
           (empty input region), hides itself 1.2 s after the last change

Why one resident process and not a start per use (measured/estimated in README.md, "Start-up and cost"):
GTK 4 + libadwaita from Python needs a few hundred ms just to import (1.15 s in the build VM), far too slow for a volume key held down
(25 repeats a second) or a panel that should open within a frame. Resident, it costs memory only (estimate
40-70 MB) and no CPU while hidden: the main loop sleeps in poll() on the socket, two inotify watches and
nothing else; the two worker threads sleep in Condition.wait(). The only timer is the OSD's 1.2 s hide
timer, which exists only while the OSD is on screen. On the system bus it keeps one name watch (bluetoothd)
and one exported object (the Bluetooth pairing agent); NetworkManager, BlueZ and notification signals are
subscribed only while the panel is open, and they give at most one read per short interval (a throttle timer).
The same goes for the watch on the live home state (the "Game menu" tile) and for the pad library (yutupad.reader:
a pad moves the focus, opens and goes back like the keyboard): both start when the panel opens and stop when it
closes.
"""

import os
import re
import signal
import sys
import time
import types

from . import bluez as B
from . import commands as C
from . import early as E
from . import icons as I
from . import proto as P
from . import theme as T
from .worker import Worker

PANEL_NS, OSD_NS, CATCHER_NS = "yutu-quick-panel", "yutu-quick-osd", "yutu-quick-catcher"
OSD_MS = 1200
PANEL_GAP = (8, 12)          # px from the bar side / from the screen side (layer margins, place_panel)
PANEL_WIDTH = 452            # DESIGN 4 px grid; tiles are (452 - 2*17 - 8) / 2 = 205 px, what "Do not disturb" needs
NAME_CHARS = 16              # what a name or a sentence may ask for; it takes the room its row has, and what is
SENTENCE_CHARS = 40          # longer ends in "..." (a name) or goes on the next line, so no text widens the panel
OSD_BOTTOM = 72              # px above the bottom edge (or the bottom bar)

NET_SETTLE_MS = 1000         # at most one Wi-Fi read a second while NetworkManager signals come (only while open)
NM_SERVICE = "org.freedesktop.NetworkManager"
NOTE_SETTLE_MS = 300         # the same for notifications coming and going
NOTE_SERVICE = "org.freedesktop.Notifications"

POWER_WORDS = {"restart": ("Restart now?", "Open apps will close.", "Restart"),
               "shutdown": ("Shut down now?", "Open apps will close.", "Shut down"),
               "logout": ("Log out now?", "Open apps will close. You will come back to the sign-in screen.",
                          "Log out")}

# `yutu-quick panel open SECTION` -> the page that shows it (proto.SECTIONS)
SECTION_PAGES = {"wifi": "wifi", "bluetooth": "bluetooth", "sound": "sound", "display": "display",
                 "power": "power", "session": "session", "notifications": "notifications"}

DND_WORDS = "Only urgent ones show. The rest wait here."
DND_GAME_WORDS = "On while game mode is on"
SOUND_SILENT_WORDS = "Sound is not answering right now"
NO_SPEAKERS_WORDS = "No speakers found"

PROMPT_WORDS = {   # Bluetooth pairing (bluez.Agent prompts): title, note, yes-button or None
    "confirm": ("Pair with %s?", "Check that %s shows this code too.", "Pair"),
    "authorize": ("Pair with %s?", "%s wants to pair with this computer.", "Pair"),
    "show": ("Pairing with %s", "Type this code on %s, then press Enter on it.", None),
    "enter-pin": ("Pair with %s", "Type the PIN shown on %s (often 0000).", "Pair"),
    "enter-passkey": ("Pair with %s", "Type the number shown on %s.", "Pair"),
}

BT_BUSY_WORDS = {"pair": "Pairing", "connect": "Connecting", "disconnect": "Disconnecting", "forget": "Forgetting"}
KIND_ICONS = {"headphones": ("headphones",), "speaker": ("volume", 100, False), "keyboard": ("keyboard",),
              "mouse": ("mouse",), "game": ("game",), "phone": ("phone",), "computer": ("display",),
              "bluetooth": ("bluetooth",)}


def bt_device_line(d, busy=None):
    """The second line under a Bluetooth device's name."""
    if busy:
        return BT_BUSY_WORDS.get(busy, "Working")
    if d["connected"]:
        return "Connected, battery %d%%" % d["battery"] if isinstance(d.get("battery"), int) else "Connected"
    if d["paired"]:
        return "Not connected"
    return "Select to pair"


def internet_words(internet):
    """What to add to "connected" (commands.internet_state()); "" when all is well or the service does not know."""
    return {"limited": "Connected, no internet", "none": "Connected, no internet",
            "portal": "Sign in needed"}.get(internet, "")


def wifi_line(net, internet=None):
    if net["active"]:
        return internet_words(internet) or "Connected"
    if net.get("known"):
        return "Saved"
    return "" if net["secure"] else "Open network"


def date_text(t=None):
    tm = time.localtime(t)
    return "%s %d %s" % (time.strftime("%A", tm), tm.tm_mday, time.strftime("%B", tm))


def osd_view(res):
    """OSD result (commands.osd_action) -> (icon args, level or None, text, muted)."""
    k = res["kind"]
    if k == "volume":
        return ("volume", res["level"], res["muted"]), res["level"], ("Muted" if res["muted"] else "%d" % res["level"]), \
            res["muted"]
    if k == "brightness":
        return ("brightness",), res["level"], "%d" % res["level"], False
    if k == "mic":
        return ("mic", res["muted"]), None, ("Microphone off" if res["muted"] else "Microphone on"), res["muted"]
    if k == "caps":
        return ("caps", res["on"]), None, ("Caps Lock on" if res["on"] else "Caps Lock off"), False
    raise ValueError(k)


# ---------------------------------------------------------------- start-up without the desktop portal
# GTK asks the desktop portal for its settings when it opens the display, and libadwaita asks again when it
# starts. While the portal is itself still starting (first seconds of a session; far longer with software
# drawing) each ask waits up to 25 s: build #12's VM took 57 s to get ready. The panel needs nothing from the
# portal (its colours come from the look files, theme.py), so the daemon starts without it. The variables are
# put back once GTK is up, so programs the panel starts (Moon Mirror, a lock screen) still use the portal.
NO_PORTAL_ENV = {"GDK_DEBUG": "no-portals", "ADW_DISABLE_PORTAL": "1"}


def portal_off(environ):
    """Set NO_PORTAL_ENV in `environ` (GDK_DEBUG keeps any flags already there); returns what to put back."""
    saved = {k: environ.get(k) for k in NO_PORTAL_ENV}
    for k, v in NO_PORTAL_ENV.items():
        old = environ.get(k)
        if k == "GDK_DEBUG" and old and v not in old.split(","):
            environ[k] = old + "," + v
        elif not old or k != "GDK_DEBUG":
            environ[k] = v
    return saved


def restore_env(environ, saved):
    for k, v in saved.items():
        if v is None:
            environ.pop(k, None)
        else:
            environ[k] = v


# ---------------------------------------------------------------- plain words for the pages
def network_page(n, wifi_known=True):
    """What the network page shows. n: commands.network_summary() (None: NetworkManager did not answer).
    -> {"wifi": bool (show the switch and the network list), "title", "note"}."""
    if not wifi_known or (n is not None and n.get("wifi_device")):
        return {"wifi": True, "title": "Wi-Fi", "note": ""}
    if n is None:
        return {"wifi": False, "title": "Wi-Fi", "note": WIFI_FAILED_WORDS}
    if n.get("wired"):
        return {"wifi": False, "title": "Network", "note": "This computer has no Wi-Fi. " + cable_words(n)}
    return {"wifi": False, "title": "Network",
            "note": "This computer has no Wi-Fi, and no network cable is plugged in."}


WIFI_OFF_WORDS = "Wi-Fi is off. Turn it on to see networks."
WIFI_SEARCHING_WORDS = "Looking for networks..."
WIFI_NONE_WORDS = "No Wi-Fi networks in range."
WIFI_FAILED_WORDS = "Wi-Fi isn't answering right now. Try searching again."
CABLE_WORDS = "You're connected by cable."
_NO_INTERNET = "There is no internet right now."
NET_NOTES = {"limited": _NO_INTERNET, "none": _NO_INTERNET, "portal": "This network wants you to sign in first."}


def cable_words(n):
    """The page's line about the cable: plugged in, and what the network service knows about its internet."""
    if not n.get("wired"):
        return ""
    return " ".join(x for x in (CABLE_WORDS, NET_NOTES.get(n.get("internet"))) if x)


def wifi_view(n, search="done", nets=(), wifi_known=True, doing=None):
    """Everything the Wi-Fi page shows, for each state in its own plain words.
    n: commands.network_summary() (with the rfkill switches read when the page opened); search: "searching"
    while a scan runs, "done" after, "failed" when the scan did not answer; nets: the last list; doing: a
    line for a join or forget in progress.
    -> {"title", "note", "switch" (show it), "switch_on", "rescan" (the refresh button in the header),
        "again" (the "Search again" button), "sign_in" (the button that opens the network's sign-in page),
        "spinner", "list" (show the network list), "state"}."""
    base = network_page(n, wifi_known)
    v = {"title": base["title"], "note": base["note"], "switch": False, "switch_on": False, "rescan": False,
         "again": False, "sign_in": bool(n) and n.get("internet") == "portal", "spinner": False, "list": False,
         "state": "no-wifi"}
    if not base["wifi"]:
        if n is None:
            return dict(v, again=True, state="silent")      # the network service did not answer: ask again
        return v                                            # no Wi-Fi chip: the wave-1 words, nothing to switch
    n = n or {}
    blocked = n.get("wifi_blocked")
    if blocked:
        # Airplane mode. A hard block only the key can undo, so no switch that cannot work; a soft block the
        # switch lifts (commands.set_wifi unblocks first).
        return dict(v, note=" ".join(x for x in (C.AIRPLANE_WORDS, cable_words(n)) if x), switch=blocked == "soft",
                    state="airplane-" + blocked)
    if wifi_known and n and not n.get("wifi_answers", True):
        return dict(v, note=WIFI_FAILED_WORDS, again=True, state="silent")     # on or off: nobody said, so no switch
    if wifi_known and n and not n.get("wifi_on"):
        return dict(v, note=" ".join(x for x in (WIFI_OFF_WORDS, cable_words(n)) if x), switch=True, state="off")
    v.update(switch=True, switch_on=True, list=bool(nets))
    if search == "searching":
        return dict(v, note=doing or WIFI_SEARCHING_WORDS, spinner=True, state="searching")
    if search == "failed":
        return dict(v, note=WIFI_FAILED_WORDS, again=True, state="failed")
    if not nets:
        return dict(v, note=WIFI_NONE_WORDS, again=True, state="none")
    connected = any(x.get("active") for x in nets)
    return dict(v, note=doing or ("" if connected else cable_words(n)), spinner=bool(doing), rescan=not doing,
                state="connected" if connected else "list")


def connected_first(nets, ssid=None, seen=()):
    """The network list with the one in use at the top, marked. `ssid`: the connection network_summary()
    reports; used when the scan did not mark one (it can name a saved connection, not always the network,
    so a network the scan marked wins). When the scan missed the network in use, it is put in with the strength
    and the lock of `seen` (the list before), else with none: "signal" and "secure" None, never a made-up one."""
    nets = [dict(x) for x in (nets or [])]
    active = [x for x in nets if x.get("active")]
    if not active and ssid:
        active = [x for x in nets if x["ssid"] == ssid]
        if active:
            active[0]["active"] = True
        else:
            before = [x for x in seen if x["ssid"] == ssid]
            nets.append(dict(before[0], active=True) if before else
                        {"ssid": ssid, "signal": None, "active": True, "security": "", "secure": None,
                         "known": True})
    return sorted(nets, key=lambda x: not x.get("active"))     # stable: the rest keep their order


def bt_absent_note(present, hardware):
    """The Bluetooth page's line when there is no adapter to use. present: bluetoothd runs; hardware: the
    kernel sees a Bluetooth radio (commands.bluetooth_hardware)."""
    if not hardware:
        return "This computer has no Bluetooth."
    if present:     # the kernel has a radio, the Bluetooth service runs, yet it offers no adapter
        return "Bluetooth isn't working right now. Restarting the computer usually helps."
    return "Bluetooth is starting. Try again in a moment."


# Sound devices: what PipeWire calls them -> what a person calls them.
_PLACEHOLDER_SOUND = re.compile(r"^(dummy (output|input)|auto_null.*|null (output|sink|input|source))$", re.I)
_SOUND_NOISE = (
    (re.compile(r"\s+(analog|digital)\s+(stereo|mono|surround(\s+[\d.]+)?)", re.I), ""),
    (re.compile(r"\s+(output|input|sink|source)$", re.I), ""),
    (re.compile(r"\(IEC958\)", re.I), "(optical)"),
)
_HDMI = re.compile(r"\b(HDMI|DisplayPort)\b(\s*/\s*DisplayPort)?\s*(\d*)", re.I)
_CHIP = re.compile(r"(HD Audio Controller|High Definition Audio|HDA Intel|Audio Controller)", re.I)


def sound_name(name, mic=False):
    """A sound device's name without the technical parts, or None for the stand-in device PipeWire makes when
    there is no real one ("Dummy Output")."""
    n = " ".join((name or "").split())
    if not n or _PLACEHOLDER_SOUND.match(n):
        return None
    for pattern, repl in _SOUND_NOISE:
        n = pattern.sub(repl, n)
    hdmi = _HDMI.search(n)
    if hdmi and not mic:                   # sound through the screen's own speakers
        return "Screen speakers" + (" %s" % hdmi.group(3) if hdmi.group(3) else "")
    if _CHIP.search(n) or n.lower() == "built-in audio":
        return "Built-in microphone" if mic else "Built-in speakers"
    n = n.strip(" -/")
    return n or ("Microphone" if mic else "Speakers")


def sound_view(d):
    """commands.sound_devices() -> the same, with friendly names and stand-in devices left out."""
    if d is None:
        return None
    out = {}
    for key, mic in (("sinks", False), ("sources", True)):
        items = []
        for o in d.get(key) or []:
            name = sound_name(o["name"], mic)
            if name is not None:
                items.append(dict(o, name=name, raw_name=o["name"]))
        seen = {}
        for o in items:                    # two devices left with one name: number them
            seen[o["name"]] = seen.get(o["name"], 0) + 1
        count = {}
        for o in items:
            if seen[o["name"]] > 1:
                count[o["name"]] = count.get(o["name"], 0) + 1
                o["name"] = "%s %d" % (o["name"], count[o["name"]])
        out[key] = items
    return out


def boot_offset():
    """Seconds the machine has slept since boot: the boot-time clock counts them, the monotonic clock does not."""
    try:
        return time.clock_gettime(time.CLOCK_BOOTTIME) - time.monotonic()
    except (AttributeError, OSError):
        return 0.0


def process_start(path="/proc/self/stat", offset=None):
    """When this process started, in seconds on the monotonic clock (the same clock as time.monotonic() and the
    journal's monotonic stamps), or None. Read once at start-up. The kernel gives the start on the boot-time
    clock, which also counts sleep, so the time slept is taken off (a restart after a resume stays right)."""
    try:
        with open(path) as f:
            data = f.read()
        ticks = int(data[data.rindex(")") + 2:].split()[19]) / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, IndexError):
        return None
    return ticks - (boot_offset() if offset is None else offset)


class StartLog:
    """One line per start-up step on stderr (systemd puts it in the journal as yutu-quick), so a slow start
    shows which step held the time: `journalctl --user -t yutu-quick -b | grep start-up`. Only during start-up;
    each step is written once, so it costs nothing afterwards."""

    def __init__(self, write=None, clock=time.monotonic, started=None):
        self.write = write or sys.stderr.write
        self.clock = clock
        self.started = process_start() if started is None else started
        self.last = self.started
        self.done = set()

    def step(self, what, note=""):
        if what in self.done:
            return None
        self.done.add(what)
        now = self.clock()
        since = "" if self.started is None else ", %.3f s after the app started" % (now - self.started)
        gap = "" if self.last is None else ", %.3f s after the last step" % (now - self.last)
        self.last = now
        line = "yutu-quick: start-up: %s%s at %.3f s%s%s\n" % (what, note, now, since, gap)
        try:
            self.write(line)
            sys.stderr.flush()
        except (OSError, ValueError):
            pass
        return line


PAD_SLIDE = 5                # percent per press, or per repeat, on a slider: the same step as a volume key


def pad_step(action, on_slider=False):
    """What a pad's action (yutupad.keys.ACT_*) does in the panel -> (what, argument):
    ("move", direction) the focus, ("slide", percent) the slider that has it, ("press", None) the focused control,
    ("back", None) like Esc, ("close", None) the panel (View, the button that opened it), or (None, None)."""
    if action in ("left", "right") and on_slider:
        return "slide", PAD_SLIDE if action == "right" else -PAD_SLIDE
    if action in ("up", "down", "left", "right"):
        return "move", action
    return {"open": ("press", None), "back": ("back", None), "quick": ("close", None)}.get(action, (None, None))


def tile_places(count):
    """(column, row, width) of each tile: two in a row, and an odd last one as wide as the row."""
    return [(i % 2, i // 2, 2 if i == count - 1 and i % 2 == 0 else 1) for i in range(count)]


def load_pad_reader():
    """yutupad.reader.Reader, or None when the pad package is missing (quick settings work without it)."""
    C.add_library("yutupad")
    try:
        from yutupad.reader import Reader
    except ImportError:
        return None
    return Reader


def load_layer_shell():
    """gtk4-layer-shell must be loaded before GTK itself (same rule as Moon Mirror's desk and Askaroo). It links
    GTK, so loading it reads most of GTK from disk: done after READY (main), never before."""
    if not sys.platform.startswith("linux"):
        return False
    import ctypes
    for name in ("libgtk4-layer-shell.so.0", "libgtk4-layer-shell.so"):
        try:
            ctypes.CDLL(name, mode=ctypes.RTLD_GLOBAL)
            return True
        except OSError:
            continue
    return False


def main():
    # Socket and READY first, before a single GTK library is read (quickmoon/early.py): build #13's VM took
    # 52 s to load and start GTK, and every bar click and `systemctl --user start` waited for it.
    steps = StartLog()
    run = C.Runner()
    sock = P.bind_server()
    if sock is None:
        sys.stderr.write("yutu-quick: already running\n")
        P.sd_notify("READY=1")
        return 0
    steps.step("socket bound")
    P.sd_notify("READY=1")
    steps.step("READY sent")
    inbox = E.EarlyInbox(sock, osd=lambda kind, how: C.osd_action(run, kind, how),
                         notify=lambda: E.notify_starting(run)).start()
    steps.step("layer-shell loaded", "" if load_layer_shell() else " (not found)")
    saved_env = portal_off(os.environ)      # before GTK opens the display; put back in do_activate
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Gdk", "4.0")
    gi.require_version("Adw", "1")
    # The import is timed in parts (build #14's VM: 48 s for the whole import on a cold live USB), so the next
    # check shows which library holds the time. The layer-shell typelib pulls in GTK's own typelibs.
    from gi.repository import Gio, GLib
    steps.step("gi: GLib loaded")
    try:
        gi.require_version("Gtk4LayerShell", "1.0")
        from gi.repository import Gtk4LayerShell as LS
    except (ValueError, ImportError):
        LS = None
    import cairo
    try:
        gi.require_foreign("cairo")
    except ImportError:
        pass
    from gi.repository import Gdk, Gtk, Pango
    steps.step("gi: GTK loaded")
    from gi.repository import Adw
    try:                                    # only for warming up the drawing (App.warm_draw); optional
        gi.require_version("Gsk", "4.0")
        gi.require_version("Graphene", "1.0")
        from gi.repository import Graphene, Gsk
    except (ValueError, ImportError, AttributeError):
        Graphene = Gsk = None
    steps.step("gi imported")

    if LS is not None and not LS.is_supported():
        LS = None
    if LS is None:
        sys.stderr.write("yutu-quick: gtk4-layer-shell is not available; windows open as normal windows\n")

    def _deliver(fn, result):
        fn(result)
        return GLib.SOURCE_REMOVE

    def post(fn, result):
        GLib.idle_add(_deliver, fn, result)

    def label(text="", css=None, xalign=0.0, ellipsize=True, max_chars=None, wrap=False, lines=0):
        """A name ends in "..." when its row has no room for it; a sentence (wrap) goes on the next line, up to
        `lines` lines when given. Both have a width limit, so no text can widen the panel."""
        lb = Gtk.Label(label=text, xalign=xalign)
        if css:
            lb.add_css_class(css)
        if wrap:
            lb.set_wrap(True)
            lb.set_wrap_mode(Pango.WrapMode.WORD_CHAR)      # a name without a space is broken, not cut
            if lines:
                lb.set_lines(lines)
        if lines or (ellipsize and not wrap):
            lb.set_ellipsize(Pango.EllipsizeMode.END)
        if wrap or ellipsize:
            lb.set_max_width_chars(max_chars or (SENTENCE_CHARS if wrap else NAME_CHARS))
        return lb

    def clear(box):
        child = box.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            box.remove(child)
            child = nxt

    def layer(win, namespace, lay, edges, keyboard):
        LS.init_for_window(win)
        LS.set_namespace(win, namespace)
        LS.set_layer(win, lay)
        for e in (LS.Edge.TOP, LS.Edge.BOTTOM, LS.Edge.LEFT, LS.Edge.RIGHT):
            LS.set_anchor(win, e, e in edges)
        LS.set_keyboard_mode(win, keyboard)

    class Icon(Gtk.DrawingArea):
        """One of quickmoon.icons, drawn in the widget's own text colour (follows :disabled, .on etc.)."""

        def __init__(self, name, *args, size=20):
            super().__init__()
            self.set_content_width(size)
            self.set_content_height(size)
            self.set_valign(Gtk.Align.CENTER)
            self.set_halign(Gtk.Align.CENTER)
            self.set_can_target(False)
            self.steps = I.ops(name, *args)
            self.set_draw_func(self.draw)

        def set_icon(self, name, *args):
            steps = I.ops(name, *args)
            if steps != self.steps:
                self.steps = steps
                self.queue_draw()

        def draw(self, _area, cr, w, h):
            c = self.get_color() if hasattr(self, "get_color") else self.get_style_context().get_color()
            size = min(w, h)
            cr.translate((w - size) / 2.0, (h - size) / 2.0)
            I.paint(cr, self.steps, size, (c.red, c.green, c.blue, c.alpha))

    def icon_button(icon, tip, cb, size=18):
        b = Gtk.Button()
        b.set_child(Icon(*icon, size=size) if isinstance(icon, tuple) else icon)
        b.set_tooltip_text(tip)
        b.set_valign(Gtk.Align.CENTER)
        b.connect("clicked", lambda *_: cb())
        return b

    def icon_slot(icon, tip):
        """An icon in a button-sized box, for rows where the icon does nothing when clicked."""
        box = Gtk.Box(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        box.set_size_request(32, 32)
        icon.set_hexpand(True)
        box.append(icon)
        box.set_tooltip_text(tip)
        return box

    class Tile(Gtk.Box):
        """A pill toggle: icon, title, one line of state; optional chevron to a detail page."""

        def __init__(self, icon, title, on_click, more=None, more_tip=""):
            super().__init__(orientation=Gtk.Orientation.HORIZONTAL)
            self.add_css_class("yq-tile")
            self.main = Gtk.Button()
            self.main.add_css_class("yq-tile-main")
            self.main.set_hexpand(True)
            row = Gtk.Box(spacing=12)
            self.icon = Icon(*icon, size=20)
            texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
            self.title = label(title, "yq-title", max_chars=12)
            self.sub = label("", "yq-meta", max_chars=12, wrap=True, lines=2)
            texts.append(self.title)
            texts.append(self.sub)
            row.append(self.icon)
            row.append(texts)
            self.main.set_child(row)
            self.main.connect("clicked", lambda *_: on_click())
            self.append(self.main)
            self.more = None
            if more is not None:
                self.more = icon_button(("chevron", "right"), more_tip, more, size=16)
                self.more.add_css_class("yq-tile-more")
                self.append(self.more)

        def show_state(self, on, sub, available=True):
            (self.add_css_class if on else self.remove_css_class)("on")
            (self.remove_css_class if available else self.add_css_class)("off-limits")
            self.sub.set_text(sub)
            self.main.set_sensitive(available)
            self.main.set_tooltip_text("%s: %s" % (self.title.get_text(), sub))

    class App(Adw.Application):
        def __init__(self):
            super().__init__(application_id="org.yutu.QuickMoon", flags=Gio.ApplicationFlags.NON_UNIQUE)
            self.fast = Worker("yutu-quick-fast", post)     # wpctl, brightnessctl, nmcli summary, makoctl
            self.slow = Worker("yutu-quick-slow", post)     # moonphase, moonmirror, Wi-Fi scans and joins
            self.roles = T.load()
            self.provider = Gtk.CssProvider()
            self.sock = None
            self.monitors = []
            self.reload_timer = 0
            self.osd_timer = 0
            self.net_timer = 0
            self.net_watch = None
            self.menu_watch = None        # the file monitor of the live home state, only while the panel is open
            self.pad = None               # yutupad.reader.Reader, open only while the panel is open
            self.panel = self.osd = self.catcher = None
            self.panel_open = False
            self.was_active = False
            self.busy = 0                 # >0 while code (not the user) moves a slider or switch
            self.state = {}
            self.rows = {}                # listbox -> [data per row]
            self.pending_net = None
            self.pending_forget = None
            self.wifi_search = "done"     # "searching" while a scan runs, "done", or "failed" (wifi_view)
            self.wifi_nets = []           # the last network list, connected one first
            self.wifi_doing = None        # "Joining X" / "Forgetting X" while that runs
            self.pending_power = None
            self.sysbus = None            # system D-Bus (Bluetooth, NetworkManager signals); None without one
            self.bt = None                # bluez.BlueZ
            self.pending_bt_forget = None
            self.notebus = None           # session D-Bus (notification signals); None without one
            self.note_watch = None
            self.note_timer = 0
            self.started = False
            self.back_buttons = []        # every page's "<" (header)
            self.has_previous = False     # True once a page was reached from the main page in this opening
            self.warm_left = None         # warm-up steps still to do (on_warm); [] once done
            self.shown_once = False       # the panel has been on screen once
            self.told_starting = False    # "Quick settings is starting" was shown after GTK was up

        # ---------------------------------------------------------------- lifecycle
        def do_activate(self):
            if self.started:
                return
            self.started = True
            steps.step("GTK and Adw init done")
            restore_env(os.environ, saved_env)      # GTK and libadwaita are up: children get the portal again
            # The socket listens and READY went out before GTK loaded (main); the early thread answered keys
            # meanwhile. From here on the main loop owns the socket.
            self.sock = sock
            waiting = inbox.stop()
            self.told_starting = bool(getattr(inbox, "notified", False))   # one notice per start, not two
            self.hold()
            GLib.unix_fd_add_full(GLib.PRIORITY_DEFAULT, self.sock.fileno(), GLib.IOCondition.IN, self.on_socket)
            for sig in (signal.SIGTERM, signal.SIGINT):
                GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, self.on_quit)
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGHUP, self.on_hup)
            Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), self.provider,
                                                      Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)
            self.build_osd()
            self.apply_theme()
            self.watch_files()
            steps.step("first window built", " (the level pill)")
            # The panel (eight pages) is built when the main loop is first idle, or at once by the first
            # `panel` command or pairing request if that comes earlier (ensure_panel).
            GLib.idle_add(self.on_idle_build)
            for cmd in waiting:                     # a bar click (or quit) that came while GTK was loading
                GLib.idle_add(self.on_waiting, cmd)

        def on_waiting(self, cmd):
            self.dispatch(cmd)
            return GLib.SOURCE_REMOVE

        def on_idle_build(self):
            self.ensure_panel()
            if self.warm_left is None and not self.shown_once:
                self.warm_left = [self.warm_realize, self.warm_measure, self.warm_draw]
                GLib.idle_add(self.on_warm)
            return GLib.SOURCE_REMOVE

        # ---------------------------------------------------------------- warm-up (before the first click)
        # Build #14's VM, boot 3: the panel was built 4.4 s before the first click, yet the click took 6.7 s
        # to show it (6.5 s to the "first panel shown" line, then about 1.8 s more until Hyprland had it on
        # screen). The panel already shows at once with placeholders (every fact is read on a worker); what
        # held the time was GTK's own first-show work: the first window ever realized loads the graphics
        # driver and makes its context (software drawing in the VM: Mesa and LLVM, read from the live USB),
        # the first frame lays out all eight pages (the stack measures every page) and loads the fonts, and the
        # first draw compiles the renderer's shaders. All of it now happens once, right after the panel is
        # built, one step per idle moment (a click or key in between is answered first, socket sources come
        # before idle ones). The windows stay hidden: nothing is mapped, nothing is drawn on screen, no input
        # is taken. Cost: the same work the first click paid, done earlier; nothing afterwards.
        def on_warm(self):
            if self.shown_once or not self.warm_left:
                self.warm_left = []
                return GLib.SOURCE_REMOVE
            step = self.warm_left.pop(0)
            try:
                step()
            except Exception as e:      # noqa: BLE001 - a warm-up that fails only means a slower first click
                sys.stderr.write("yutu-quick: warm-up %s failed: %s\n" % (step.__name__, e))
            if self.warm_left:
                GLib.idle_add(self.on_warm)
            else:
                steps.step("panel warmed", " (drawing ready for the first click)")
            return GLib.SOURCE_REMOVE

        def warm_realize(self):
            """Make the surfaces and the renderer (this loads the graphics driver) without showing anything."""
            for win in (self.osd, self.catcher, self.panel):
                if win is not None:
                    win.realize()
            steps.step("drawing set up", " (windows realized, still hidden)")

        def warm_measure(self):
            """Style and lay out every page once (fonts loaded, text shaped); GTK keeps the sizes."""
            # The sheet, not the window: the window is still hidden, and GTK may answer 0 for a hidden widget
            # without measuring anything; the sheet itself is visible.
            sheet = self.panel.get_child() or self.panel
            size = sheet.measure(Gtk.Orientation.HORIZONTAL, -1)          # (minimum, natural, baselines)
            nat = size[1] if isinstance(size, tuple) and isinstance(size[1], int) else PANEL_WIDTH
            sheet.measure(Gtk.Orientation.VERTICAL, max(nat, PANEL_WIDTH))
            theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
            theme.has_icon("process-working-symbolic")              # the Wi-Fi spinner: icon theme read once

        def warm_draw(self):
            """Draw what the panel is made of (solid fill, rounded clip, border, soft shadow, text in two
            weights, a cairo icon) into a small off-screen picture with the panel's own renderer, then drop it:
            the shaders are compiled and the glyphs cached for the first real frame."""
            renderer = self.panel.get_renderer()
            if renderer is None or Graphene is None or Gsk is None:
                return
            fill, ink = Gdk.RGBA(), Gdk.RGBA()
            fill.parse(self.roles["canvas"])
            ink.parse(self.roles["text"])
            box = Graphene.Rect().init(0, 0, 160, 64)
            outline = Gsk.RoundedRect().init_from_rect(box, 16)
            snap = Gtk.Snapshot()
            snap.append_color(fill, box)
            snap.append_outset_shadow(outline, fill, 0, 1, 0, 4)
            snap.push_rounded_clip(outline)
            snap.append_color(ink, Graphene.Rect().init(8, 8, 40, 6))
            layout = self.panel.create_pango_layout(None)
            layout.set_markup("<b>Quick settings</b> Sound 0123456789 %", -1)
            snap.append_layout(layout, ink)
            cr = snap.append_cairo(Graphene.Rect().init(120, 20, 20, 20))
            cr.arc(130, 30, 8, 0, 6.2832)
            cr.fill()
            del cr
            snap.pop()
            try:                        # array arguments: if this binding refuses them, draw the rest anyway
                snap.append_border(outline, [1.0, 1.0, 1.0, 1.0], [ink, ink, ink, ink])
            except (TypeError, ValueError):
                pass
            node = snap.to_node()
            if node is not None:
                renderer.render_texture(node, None)

        def ensure_panel(self):
            if self.panel is not None:
                return
            self.build_catcher()
            self.build_panel()
            self.stack.set_transition_duration(T.duration(self.roles, T.STANDARD_MS))
            self.place_panel()
            steps.step("panel built")
            self.start_bluetooth()
            self.notebus = B.connect_session(Gio, GLib)

        def start_bluetooth(self):
            """BlueZ over D-Bus plus the pairing agent. Costs nothing while idle: one name watch and one
            exported object; signals are only subscribed while the panel is open."""
            self.sysbus = B.connect_system(Gio, GLib)
            if self.sysbus is None:
                return
            self.bt = B.BlueZ(self.sysbus, self.got_bt_view, self.on_bt_prompt, self.unblock_bluetooth)

        def on_quit(self, *_):
            self.close_panel()
            for m in self.monitors:
                m.cancel()
            try:
                os.unlink(P.socket_path())
            except OSError:
                pass
            self.release()
            self.quit()
            return GLib.SOURCE_REMOVE

        def on_hup(self, *_):
            self.apply_theme()
            return GLib.SOURCE_CONTINUE

        # ---------------------------------------------------------------- look
        def apply_theme(self):
            self.roles = T.load()
            css = T.css(self.roles)
            if hasattr(self.provider, "load_from_string"):
                self.provider.load_from_string(css)
            else:
                self.provider.load_from_data(css, -1)
            Adw.StyleManager.get_default().set_color_scheme(
                Adw.ColorScheme.FORCE_DARK if self.roles["dark"] else Adw.ColorScheme.FORCE_LIGHT)
            if self.panel is not None:
                self.stack.set_transition_duration(T.duration(self.roles, T.STANDARD_MS))
                self.place_panel()

        def watch_files(self):
            """inotify on the files Moon Mirror writes (look-colors.json: planned). Their folders are created first: GLib watches a
            missing folder by checking again every few seconds, which is exactly the polling we avoid."""
            for path in (T.gtk_css_path(), T.look_path(), T.roles_path()):
                try:
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                except OSError:
                    continue
                m = Gio.File.new_for_path(path).monitor_file(Gio.FileMonitorFlags.WATCH_MOVES, None)
                m.connect("changed", self.on_file_changed)
                self.monitors.append(m)

        def on_file_changed(self, *_):
            if self.reload_timer:
                GLib.source_remove(self.reload_timer)
            self.reload_timer = GLib.timeout_add(250, self.on_reload_timer)   # one reload per burst of writes

        def on_reload_timer(self):
            self.reload_timer = 0
            self.apply_theme()
            return GLib.SOURCE_REMOVE

        # ---------------------------------------------------------------- socket
        def on_socket(self, _fd, _cond):
            while True:
                try:
                    data = self.sock.recv(P.MAX_BYTES + 1)
                except (BlockingIOError, InterruptedError):
                    break
                except OSError:
                    break
                cmd = P.decode(data)
                if cmd:
                    self.dispatch(cmd)
            return GLib.SOURCE_CONTINUE

        def dispatch(self, cmd):
            if cmd[0] == "panel":
                steps.step("first panel command", " (%s)" % " ".join(cmd[1:]))
                if cmd[1] != "close" and not self.shown_once and self.warm_left != [] \
                        and not self.told_starting:
                    # GTK is up but the first show is not warmed up yet (a click right after the desktop
                    # appears): say so, as the early thread does before GTK, so the click never looks dead.
                    self.told_starting = True
                    self.slow.submit(lambda: E.notify_starting(run))
                self.ensure_panel()
                section = cmd[2] if len(cmd) > 2 else None
                if cmd[1] == "open":
                    self.open_panel(section)
                elif cmd[1] == "toggle":
                    self.toggle_panel(section)
                else:
                    self.close_panel()
            elif cmd[0] == "osd":
                kind, how = cmd[1], (cmd[2] if len(cmd) > 2 else None)
                self.fast.submit(lambda: C.osd_action(run, kind, how), self.show_osd)
            elif cmd[0] == "reload":
                self.apply_theme()
            elif cmd[0] == "quit":
                self.on_quit()

        # ---------------------------------------------------------------- OSD
        def build_osd(self):
            win = Gtk.Window(application=self, title="Level", decorated=False, resizable=False)
            win.add_css_class("yq-window")
            box = Gtk.Box(spacing=12)
            box.add_css_class("yq-osd")
            self.osd_icon = Icon("volume", 50, False, size=20)
            self.osd_bar = Gtk.ProgressBar(valign=Gtk.Align.CENTER, hexpand=True)
            self.osd_bar.set_size_request(160, -1)
            self.osd_text = label("", xalign=1.0, ellipsize=False)
            self.osd_text.set_width_chars(3)
            for w in (self.osd_icon, self.osd_bar, self.osd_text):
                box.append(w)
            win.set_child(box)
            self.osd_box = box
            if LS is not None:
                layer(win, OSD_NS, LS.Layer.OVERLAY, (LS.Edge.BOTTOM,), LS.KeyboardMode.NONE)
                LS.set_margin(win, LS.Edge.BOTTOM, OSD_BOTTOM)
            win.connect("map", self.no_input)
            win.connect("realize", self.no_input)
            self.osd = win

        @staticmethod
        def no_input(win):
            surface = win.get_surface()
            if surface is not None:
                surface.set_input_region(cairo.Region())      # clicks go to whatever is underneath

        def show_osd(self, res):
            if not res:
                return
            icon, level, text, muted = osd_view(res)
            self.osd_icon.set_icon(*icon)
            self.osd_bar.set_visible(level is not None)
            if level is not None:
                self.osd_bar.set_fraction(max(0, min(100, level)) / 100.0)
            self.osd_text.set_text(text)
            (self.osd_box.add_css_class if muted else self.osd_box.remove_css_class)("muted")
            if self.panel_open and self.panel is not None:      # keep the open panel in step with the keys
                if res["kind"] == "volume":
                    self.got_volume((res["level"], res["muted"]))
                elif res["kind"] == "brightness":
                    self.got_brightness(res["level"])
                elif res["kind"] == "mic":
                    self.got_mic(not res["muted"])
            if not self.osd.get_visible():
                self.osd.present()
            if self.osd_timer:
                GLib.source_remove(self.osd_timer)
            self.osd_timer = GLib.timeout_add(OSD_MS, self.hide_osd)

        def hide_osd(self):
            self.osd_timer = 0
            self.osd.set_visible(False)
            return GLib.SOURCE_REMOVE

        # ---------------------------------------------------------------- catcher
        def build_catcher(self):
            if LS is None:
                return
            win = Gtk.Window(application=self, title="Quick settings background", decorated=False)
            win.add_css_class("yq-catcher")
            # A drawing area always gives GTK something to draw (one clear cairo frame), so the surface gets a
            # buffer and Hyprland maps it. An empty, transparent Box draws nothing: GTK then never sends a frame
            # and the layer never appears (build #12, picture 33).
            fill = Gtk.DrawingArea(hexpand=True, vexpand=True)
            fill.set_draw_func(self.draw_clear)
            win.set_child(fill)
            click = Gtk.GestureClick()
            click.set_button(0)
            click.connect("pressed", lambda *_: self.close_panel())
            win.add_controller(click)
            layer(win, CATCHER_NS, LS.Layer.TOP, (LS.Edge.TOP, LS.Edge.BOTTOM, LS.Edge.LEFT, LS.Edge.RIGHT),
                  LS.KeyboardMode.NONE)
            # -1: the whole screen, over the bar too (0 kept it below the bar). The bar is on the same top
            # layer; the catcher is made again each time it opens (a hidden layer window is unmapped), so it is
            # always the newest there and gets the pointer first. The pointer then leaves the bar icon, GTK
            # hides the bar's hover label, and a click on the bar closes the panel (build #13: hover labels
            # sat on the panel's title). Hidden while the panel is closed, so it never blocks the bar.
            LS.set_exclusive_zone(win, -1)
            self.catcher = win

        @staticmethod
        def draw_clear(_area, cr, _w, _h):
            cr.set_source_rgba(0, 0, 0, 0)
            cr.set_operator(cairo.OPERATOR_SOURCE)
            cr.paint()

        # ---------------------------------------------------------------- panel
        def build_panel(self):
            win = Gtk.Window(application=self, title="Quick settings", decorated=False, resizable=False)
            win.add_css_class("yq-window")
            sheet = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            sheet.add_css_class("yq-sheet")
            sheet.set_size_request(PANEL_WIDTH, -1)
            self.stack = Gtk.Stack(vhomogeneous=False, hhomogeneous=True, interpolate_size=True)
            self.stack.set_transition_type(Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
            self.phase_sets = []          # the power-mode buttons on the main page and on the power page
            self.bright_scales = []       # the brightness slider on the main page and on the display page
            self.vol_sets = []            # the volume slider with its mute button, on the main and the sound page
            self.stack.add_named(self.page_main(), "main")
            self.stack.add_named(self.page_wifi(), "wifi")
            self.stack.add_named(self.page_bluetooth(), "bluetooth")
            self.stack.add_named(self.page_sound(), "sound")
            self.stack.add_named(self.page_display(), "display")
            self.stack.add_named(self.page_power(), "power")
            self.stack.add_named(self.page_session(), "session")
            self.stack.add_named(self.page_notifications(), "notifications")
            sheet.append(self.stack)
            win.set_child(sheet)
            keys = Gtk.EventControllerKey()
            keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
            keys.connect("key-pressed", self.on_key)
            win.add_controller(keys)
            win.connect("notify::is-active", self.on_active)
            focus = Gtk.EventControllerFocus()       # second signal for "focus left the panel" (see on_focus)
            focus.connect("enter", lambda *_: self.on_focus(True))
            focus.connect("leave", lambda *_: self.on_focus_leave())
            win.add_controller(focus)
            if LS is not None:
                layer(win, PANEL_NS, LS.Layer.OVERLAY, (), LS.KeyboardMode.ON_DEMAND)
            self.panel = win

        def place_panel(self):
            """Next to the bar: top right for a top bar, bottom right for a bottom bar, left for a left bar."""
            if LS is None or self.panel is None:
                return
            pos = self.roles["bar_position"]
            v = LS.Edge.BOTTOM if pos == "bottom" else LS.Edge.TOP
            h = LS.Edge.LEFT if pos == "left" else LS.Edge.RIGHT
            for e in (LS.Edge.TOP, LS.Edge.BOTTOM, LS.Edge.LEFT, LS.Edge.RIGHT):
                LS.set_anchor(self.panel, e, e in (v, h))
            # The gap to the screen edge is the layer's margin, not CSS: the surface is exactly the size of
            # the rounded sheet, with no see-through band round it (build #14, pictures 42-45: a square dark
            # box 12 px left and 25 px below the panel, its CSS shadow cut off at the surface's square edge).
            LS.set_margin(self.panel, v, PANEL_GAP[0])
            LS.set_margin(self.panel, h, PANEL_GAP[1])
            for e in (LS.Edge.TOP, LS.Edge.BOTTOM, LS.Edge.LEFT, LS.Edge.RIGHT):
                if e not in (v, h):
                    LS.set_margin(self.panel, e, 0)

        def header(self, title, back=True, extra=None):
            row = Gtk.Box(spacing=8)
            if back:
                # Shown only when there is a page to go back to (show_back): not when the bar opened the
                # panel straight on this page (build #13, picture 07).
                b = icon_button(("chevron", "left"), "Back", self.go_main)
                b.set_visible(self.has_previous)
                self.back_buttons.append(b)
                row.append(b)
            row.append(label(title, "yq-heading") if isinstance(title, str) else title)
            spacer = Gtk.Box(hexpand=True)
            row.append(spacer)
            for w in (extra if isinstance(extra, (list, tuple)) else [extra]):
                if w is not None:
                    row.append(w)
            return row

        @staticmethod
        def scroller(child, height=280):
            scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True)
            scroll.set_max_content_height(height)
            scroll.set_child(child)
            return scroll

        @staticmethod
        def two_lines(title, sub="", wrap=False):
            """Name on top, a muted line under it (list rows). wrap: both show whole, on as many lines as needed."""
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER, hexpand=True)
            top = label(title, wrap=wrap)
            low = label(sub, "yq-meta", wrap=wrap)
            low.set_visible(bool(sub))
            box.append(top)
            box.append(low)
            return box

        @staticmethod
        def buttons_row(*pairs):
            """[(text, css or None, callback)] -> a right-aligned row of buttons."""
            row = Gtk.Box(spacing=8, halign=Gtk.Align.END)
            made = []
            for text, css, cb in pairs:
                b = Gtk.Button(label=text)
                if css:
                    b.add_css_class(css)
                b.connect("clicked", lambda *_a, cb=cb: cb())
                row.append(b)
                made.append(b)
            return row, made

        def page_main(self):
            page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
            # header: date + battery, then Appearance, Lock, Power
            top = Gtk.Box(spacing=4)
            texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER, hexpand=True)
            self.date = label(date_text(), "yq-title")
            self.battery = label("", "yq-meta")
            self.battery.set_visible(False)
            texts.append(self.date)
            texts.append(self.battery)
            top.append(texts)
            top.append(icon_button(("settings",), "Appearance", self.on_appearance))
            top.append(icon_button(("lock",), "Lock", self.on_lock))
            top.append(icon_button(("power",), "Power options: shut down, restart, sleep, lock, log out", lambda: self.go("session")))
            page.append(top)

            # sliders
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            card.add_css_class("yq-card")
            self.vol_scale, self.vol_value, self.vol_row, self.vol_icon = self.volume_row(
                icon_button(("chevron", "right"), "Sound outputs and inputs", lambda: self.go("sound"), size=16))
            self.bright_scale, self.bright_value, self.bright_row = self.slider_row(
                icon_slot(Icon("brightness", size=18), "Brightness"), self.on_brightness_changed,
                icon_button(("chevron", "right"), "Display", lambda: self.go("display"), size=16))
            self.bright_scales.append((self.bright_scale, self.bright_value))
            self.bright_row.set_visible(False)
            card.append(self.vol_row)
            card.append(self.bright_row)
            page.append(card)

            # toggles
            grid = Gtk.Grid(row_spacing=8, column_spacing=8, column_homogeneous=True)
            self.t_wifi = Tile(("wifi", 100, False), "Wi-Fi", self.on_wifi_tile, lambda: self.go("wifi"), "Networks")
            self.t_bt = Tile(("bluetooth",), "Bluetooth", self.on_bt_tile, lambda: self.go("bluetooth"), "Devices")
            self.t_dnd = Tile(("dnd",), "Do not disturb", self.on_dnd_tile, lambda: self.go("notifications"),
                              "Notifications")
            self.t_dark = Tile(("contrast",), "Dark style", self.on_dark_tile)
            self.t_game = Tile(("game",), "Game mode", self.on_game_tile)
            self.t_menu = Tile(("display",), "Game menu", self.on_menu_tile)
            self.t_mic = Tile(("mic", False), "Microphone", self.on_mic_tile, lambda: self.go("sound"), "Inputs")
            tiles = [self.t_wifi, self.t_bt, self.t_dnd, self.t_dark, self.t_game, self.t_menu, self.t_mic]
            if not C.game_menu_installed(run):
                tiles.remove(self.t_menu)
            for t, (col, line, width) in zip(tiles, tile_places(len(tiles))):
                t.show_state(False, "")
                grid.attach(t, col, line, width, 1)
            page.append(grid)

            # power mode (moonphase)
            self.power_card, self.phase_desc, self.phase_buttons = self.power_mode_card()
            page.append(self.power_card)
            return page

        def power_mode_card(self):
            pcard = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            pcard.add_css_class("yq-card")
            pcard.append(label("Power mode", "yq-title"))
            seg = Gtk.Box(homogeneous=True, spacing=4)
            seg.add_css_class("yq-segmented")
            buttons = {}
            group = None
            for key, name, _desc in C.PHASES:
                b = Gtk.ToggleButton()
                box = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER)
                box.append(Icon("moon", key, size=16))
                box.append(label(name, ellipsize=False))
                b.set_child(box)
                if group is None:
                    group = b
                else:
                    b.set_group(group)
                b.connect("toggled", self.on_phase, key)
                seg.append(b)
                buttons[key] = b
            pcard.append(seg)
            desc = label("", "yq-meta", wrap=True)
            pcard.append(desc)
            self.phase_sets.append((pcard, desc, buttons))
            return pcard, desc, buttons

        def volume_row(self, tail):
            """The speaker's mute button and volume slider; every one made here stays in step (show_volume)."""
            icon = Icon("volume", 50, False, size=18)
            mute = icon_button(icon, "Mute", self.on_mute)
            scale, value, row = self.slider_row(mute, self.on_volume_changed, tail)
            self.vol_sets.append((scale, value, icon, mute))
            return scale, value, row, icon

        def slider_row(self, lead, on_change, tail):
            row = Gtk.Box(spacing=8)
            row.append(lead)
            scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 1)
            scale.set_draw_value(False)
            scale.set_hexpand(True)
            scale.connect("value-changed", on_change)
            row.append(scale)
            value = label("", "yq-value", xalign=1.0, ellipsize=False)
            value.set_width_chars(3)
            row.append(value)
            if tail is not None:
                row.append(tail)
            return scale, value, row

        # ---- Wi-Fi
        def page_wifi(self):
            page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
            self.wifi_switch = Gtk.Switch(valign=Gtk.Align.CENTER)
            self.wifi_switch.set_tooltip_text("Wi-Fi on or off")
            self.wifi_switch.connect("notify::active", self.on_wifi_switch)
            self.wifi_rescan = icon_button(("refresh",), "Look for networks again", self.on_wifi_rescan, size=16)
            # "Wi-Fi", or "Network" on a computer without Wi-Fi (show_network_page)
            self.wifi_title = label("Wi-Fi", "yq-heading")
            page.append(self.header(self.wifi_title, extra=[self.wifi_rescan, self.wifi_switch]))
            # one plain line for each state (wifi_view); the spinner turns only while a scan runs
            status = Gtk.Box(spacing=8)
            self.wifi_spinner = Gtk.Spinner(valign=Gtk.Align.CENTER)
            self.wifi_spinner.set_visible(False)
            self.wifi_status = label("", "yq-meta", wrap=True)
            self.wifi_status.set_hexpand(True)
            status.append(self.wifi_spinner)
            status.append(self.wifi_status)
            self.wifi_error = label("", "yq-error", wrap=True)
            self.wifi_error.set_visible(False)
            page.append(status)
            page.append(self.wifi_error)
            self.wifi_again, _ = self.buttons_row(("Search again", None, self.on_wifi_rescan))
            self.wifi_again.set_halign(Gtk.Align.START)
            self.wifi_again.set_visible(False)
            page.append(self.wifi_again)
            # a network with a sign-in page (a hotel, a school): the browser shows it
            self.wifi_sign_in, made = self.buttons_row(("Open the sign-in page", "yq-primary", self.on_sign_in))
            made[0].set_tooltip_text("Opens your web browser")
            self.wifi_sign_in.set_halign(Gtk.Align.START)
            self.wifi_sign_in.set_visible(False)
            page.append(self.wifi_sign_in)
            self.wifi_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
            self.wifi_list.connect("row-activated", self.on_network_row)
            self.wifi_scroll = self.scroller(self.wifi_list)
            page.append(self.wifi_scroll)
            # password (or user name + password for a work/school network): only when a network needs one
            self.pw_revealer = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN)
            pw = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            pw.add_css_class("yq-card")
            self.pw_label = label("", "yq-title", wrap=True)
            self.pw_note = label("", "yq-meta", wrap=True)
            self.user_entry = Gtk.Entry(hexpand=True, placeholder_text="User name")
            self.user_entry.set_visible(False)
            self.user_entry.connect("activate", lambda *_: self.pw_entry.grab_focus())
            self.pw_entry = Gtk.PasswordEntry(show_peek_icon=True, hexpand=True, placeholder_text="Password")
            self.pw_entry.connect("activate", lambda *_: self.on_join_password())
            buttons, _ = self.buttons_row(("Cancel", None, self.hide_password),
                                          ("Join", "yq-primary", self.on_join_password))
            for w in (self.pw_label, self.pw_note, self.user_entry, self.pw_entry, buttons):
                pw.append(w)
            self.pw_revealer.set_child(pw)
            page.append(self.pw_revealer)
            # forget: asks first (the password is lost)
            self.forget_revealer, self.forget_title = self.forget_card(
                "Its saved password is removed. You will need it to join again.", self.hide_forget,
                self.on_forget_confirmed)
            page.append(self.forget_revealer)
            return page

        def forget_card(self, note, on_cancel, on_forget):
            """The question before a saved network or a Bluetooth device is forgotten -> (revealer, title)."""
            revealer = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN)
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            box.add_css_class("yq-card")
            title = label("", "yq-title", wrap=True)
            buttons, _ = self.buttons_row(("Cancel", None, on_cancel), ("Forget", "yq-danger", on_forget))
            for w in (title, label(note, "yq-meta", wrap=True), buttons):
                box.append(w)
            revealer.set_child(box)
            return revealer, title

        # ---- Bluetooth
        def page_bluetooth(self):
            page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
            self.bt_switch = Gtk.Switch(valign=Gtk.Align.CENTER)
            self.bt_switch.set_tooltip_text("Bluetooth on or off")
            self.bt_switch.connect("notify::active", self.on_bt_switch)
            page.append(self.header("Bluetooth", extra=self.bt_switch))
            self.bt_status = label("", "yq-meta", wrap=True)
            self.bt_error = label("", "yq-error", wrap=True)
            self.bt_error.set_visible(False)
            page.append(self.bt_status)
            page.append(self.bt_error)
            # pairing prompt from the agent: the code, and Yes / No (or a field to type a code)
            self.bt_prompt = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN)
            pbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            pbox.add_css_class("yq-card")
            self.prompt_title = label("", "yq-title", wrap=True)
            self.prompt_code = label("", "yq-code", xalign=0.5, ellipsize=False)
            self.prompt_note = label("", "yq-meta", wrap=True)
            self.prompt_entry = Gtk.Entry(hexpand=True, placeholder_text="Code")
            self.prompt_entry.connect("activate", lambda *_: self.on_prompt_answer(True))
            pbuttons, made = self.buttons_row(("Cancel", None, lambda: self.on_prompt_answer(False)),
                                              ("Pair", "yq-primary", lambda: self.on_prompt_answer(True)))
            self.prompt_yes = made[1]
            for w in (self.prompt_title, self.prompt_code, self.prompt_note, self.prompt_entry, pbuttons):
                pbox.append(w)
            self.bt_prompt.set_child(pbox)
            page.append(self.bt_prompt)
            self.bt_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
            self.bt_list.connect("row-activated", self.on_bt_row)
            page.append(self.scroller(self.bt_list))
            # forget: the same question as on the Wi-Fi page
            self.bt_forget, self.bt_forget_title = self.forget_card(
                "You will need to pair it again to use it.", self.hide_bt_forget, self.on_bt_forget_confirmed)
            page.append(self.bt_forget)
            self.bt_scan = Gtk.Button(label="Look for devices")
            self.bt_scan.connect("clicked", lambda *_: self.on_bt_scan())
            page.append(self.bt_scan)
            return page

        # ---- Sound
        def page_sound(self):
            page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            page.append(self.header("Sound"))
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)     # how loud: first, it is used most
            card.add_css_class("yq-card")
            card.append(self.volume_row(None)[2])
            page.append(card)
            page.append(label("Output", "yq-title"))
            self.out_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
            self.out_list.connect("row-activated", self.on_output_row)
            page.append(self.scroller(self.out_list, 160))
            self.in_title = label("Input", "yq-title")
            page.append(self.in_title)
            self.mic_icon = Icon("mic", False, size=18)
            self.mic_scale, self.mic_value, self.mic_row = self.slider_row(
                icon_button(self.mic_icon, "Microphone on or off", self.on_mic_tile), self.on_mic_volume_changed,
                None)
            page.append(self.mic_row)
            self.in_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
            self.in_list.connect("row-activated", self.on_input_row)
            self.in_scroll = self.scroller(self.in_list, 160)
            page.append(self.in_scroll)
            return page

        # ---- Display
        def page_display(self):
            page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
            page.append(self.header("Display"))
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            card.add_css_class("yq-card")
            scale, value, self.display_bright_row = self.slider_row(
                icon_slot(Icon("brightness", size=18), "Brightness"), self.on_brightness_changed, None)
            self.bright_scales.append((scale, value))
            self.display_no_backlight = label("This screen's brightness is set with the buttons on the screen.",
                                              "yq-meta", wrap=True)
            self.display_no_backlight.set_visible(False)
            card.append(self.display_bright_row)
            card.append(self.display_no_backlight)
            page.append(card)
            more = Gtk.Button()
            row = Gtk.Box(spacing=12)
            row.append(Icon("settings", size=18))
            row.append(label("Text size and colours", max_chars=24))
            more.set_child(row)
            more.set_tooltip_text("Opens Appearance at text size and colours")
            more.connect("clicked", lambda *_: self.on_display_settings())
            page.append(more)
            return page

        # ---- Power
        def page_power(self):
            page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
            page.append(self.header("Power"))
            self.power_battery = label("", "yq-title")
            self.power_battery.set_visible(False)
            page.append(self.power_battery)
            card, _desc, _buttons = self.power_mode_card()
            page.append(card)
            return page

        # ---- Shut down, restart, sleep, lock, log out
        def page_session(self):
            page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
            page.append(self.header("Power options"))
            lst = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
            self.rows[lst] = []
            for what, icon, text in (("shutdown", ("power",), "Shut down"), ("restart", ("restart",), "Restart"),
                                     ("suspend", ("moon", "crescent"), "Sleep"), ("lock", ("lock",), "Lock"),
                                     ("logout", ("logout",), "Log out")):
                row = Gtk.Box(spacing=12)
                row.append(Icon(*icon, size=18))
                row.append(label(text))
                lst.append(row)
                self.rows[lst].append(what)
            lst.connect("row-activated", self.on_power_row)
            self.power_list = lst
            page.append(lst)
            self.confirm = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN)
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            box.add_css_class("yq-card")
            self.confirm_title = label("", "yq-title", wrap=True)
            self.confirm_note = label("", "yq-meta", wrap=True)
            buttons, made = self.buttons_row(("Cancel", None, lambda: self.confirm.set_reveal_child(False)),
                                             ("", "yq-danger", self.on_power_confirmed))
            self.confirm_go = made[1]
            for w in (self.confirm_title, self.confirm_note, buttons):
                box.append(w)
            self.confirm.set_child(box)
            page.append(self.confirm)
            return page

        # ---- Notifications
        def page_notifications(self):
            page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
            self.dnd_switch = Gtk.Switch(valign=Gtk.Align.CENTER)
            self.dnd_switch.set_tooltip_text("Do not disturb")
            self.dnd_switch.connect("notify::active", self.on_dnd_switch)
            page.append(self.header("Notifications"))
            row = Gtk.Box(spacing=12)
            row.add_css_class("yq-card")
            row.append(Icon("dnd", size=18))
            texts = self.two_lines("Do not disturb", DND_WORDS, wrap=True)
            self.dnd_note = texts.get_last_child()
            row.append(texts)
            row.append(self.dnd_switch)
            page.append(row)
            page.append(label("Recent", "yq-title"))
            self.note_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
            page.append(self.scroller(self.note_list, 240))
            # only while pop-ups are on the screen (got_notes): it closes those, it does not empty this list
            self.clear_row, _ = self.buttons_row(("Clear from screen", None, self.on_dismiss_all))
            self.clear_row.set_visible(False)
            page.append(self.clear_row)
            return page

        # ---------------------------------------------------------------- open / close
        def toggle_panel(self, section=None):
            page = SECTION_PAGES.get(section, "main")
            showing = self.stack.get_visible_child_name() if self.panel_open else None
            if showing is not None and section is None and showing != "main" and not self.has_previous:
                self.open_panel()               # a page the bar opened, with no "<": this is the way to the rest
            elif self.panel_open and (section is None or showing == page):
                self.close_panel()
            elif self.panel_open:
                self.go(page)
            else:
                self.open_panel(section)

        def open_panel(self, section=None):
            self.ensure_panel()
            page = SECTION_PAGES.get(section, "main")
            if self.panel_open:
                if page == "main":              # no section: the main panel, also while a page is showing
                    self.go_main()
                    self.show_back(False)
                elif self.stack.get_visible_child_name() != page:
                    self.go(page)
                return
            self.panel_open = True
            self.was_active = False
            self.go_main(animate=False)
            self.watch_menu(True)               # before the first read, so no switch falls between the two
            self.refresh()
            self.watch_network(True)
            self.watch_notices(True)
            if self.bt is not None:
                self.bt.start()
            if page != "main":
                self.go(page, animate=False)
            self.show_back(False)               # straight from the bar onto a page: nothing to go back to
            if self.catcher is not None:
                self.catcher.present()
            self.panel.present()
            GLib.idle_add(self.start_pad)       # after the panel is on its way: loading the library may take a moment
            steps.step("first panel shown")
            if not self.shown_once:
                self.shown_once = True
                self.watch_first_frame()

        def watch_first_frame(self):
            """One more start-up line once the first frame is drawn (present() only asks for it)."""
            clock = self.panel.get_frame_clock()
            if clock is None:
                return
            ids = []

            def painted(*_):
                steps.step("first panel frame drawn")
                for i in ids:
                    clock.disconnect(i)
                ids.clear()
            ids.append(clock.connect("after-paint", painted))

        def close_panel(self):
            if not self.panel_open or self.panel is None:
                return
            self.panel_open = False
            self.panel.set_visible(False)
            if self.catcher is not None:
                self.catcher.set_visible(False)
            self.hide_questions()
            self.watch_network(False)
            self.watch_notices(False)
            self.watch_menu(False)
            if self.pad is not None:
                self.pad.close()
            if self.bt is not None:
                if self.bt.pending is not None:      # a pairing question left open counts as "no"
                    self.bt.answer(False)
                self.bt.stop()

        def on_key(self, _ctrl, keyval, _code, _state):
            if keyval != Gdk.KEY_Escape:
                return False
            self.go_back()
            return True

        def go_back(self):
            """Esc, and the pad's back button."""
            if self.stack.get_visible_child_name() != "main" and self.has_previous:
                self.go_main()
            else:
                self.close_panel()              # main page, or a page opened straight from the bar

        # ---------------------------------------------------------------- the pad (only while open)
        def start_pad(self):
            """Hyprland does not read pads, so the panel does, through the reader the game menu uses too. Its
            presses become the keyboard's own moves (pad_step). No pad, no library, no package: nothing happens."""
            if not self.panel_open:
                return GLib.SOURCE_REMOVE
            if self.pad is None:
                reader = load_pad_reader()
                if reader is None:
                    return GLib.SOURCE_REMOVE
                # Home closes the panel at once: showing the game menu is the menu's own job.
                self.pad = reader(types.SimpleNamespace(GLib=GLib, Gio=Gio), self.on_pad, self.close_panel,
                                  lambda _count: None, lambda: False, lambda: "hold")
            self.pad.start()
            return GLib.SOURCE_REMOVE

        def on_pad(self, action):
            if not self.panel_open:
                return
            focus = self.panel.get_focus()
            if focus is not None and not focus.get_mapped():
                focus = None                                 # it sits on a page that is not showing
            what, arg = pad_step(action, isinstance(focus, Gtk.Scale))
            if what == "back":
                self.go_back()
            elif what == "close":
                self.close_panel()
            elif what == "slide":
                focus.set_value(focus.get_value() + arg)     # the same signal as a drag: the level follows
            elif what is not None:
                self.panel.set_focus_visible(True)
                if focus is None:                            # nothing has the focus yet: the first control gets it
                    self.panel.child_focus(Gtk.DirectionType.TAB_FORWARD)
                elif what == "press":
                    focus.activate()
                else:
                    self.panel.child_focus({"up": Gtk.DirectionType.UP, "down": Gtk.DirectionType.DOWN,
                                            "left": Gtk.DirectionType.LEFT, "right": Gtk.DirectionType.RIGHT}[arg])

        def on_active(self, win, _pspec):
            self.on_focus(win.is_active())

        def on_focus(self, inside):
            """Keyboard focus moved to a window (a click on a window, or on a fullscreen game where the catcher
            is hidden under it): close. Only after the panel had focus once, so a slow first focus cannot close
            it straight away."""
            if inside:
                self.was_active = True
            elif self.was_active and self.panel_open:
                self.close_panel()

        def on_focus_leave(self):
            """The focus controller's "leave": focus left the panel's widgets. That is also sent while the
            panel keeps the keyboard, when the widget holding focus is hidden (GTK then sets no focus at all).
            Build #16, first click after boot: GTK gave the first show's focus to the Wi-Fi switch, the
            network answer came after the panel had the keyboard and hid the switch (a computer with only a
            cable), and the panel closed itself. Later opens already knew the network, so the switch was
            hidden before the show. Only a real loss counts: the window no longer has the keyboard. (When it
            loses the keyboard GTK marks it inactive first; notify::is-active closes it in any case.)"""
            if self.panel is not None and self.panel.is_active():
                return
            self.on_focus(False)

        def show_page(self, page, animate=True):
            if not animate:
                kind = self.stack.get_transition_type()
                self.stack.set_transition_type(Gtk.StackTransitionType.NONE)
                self.stack.set_visible_child_name(page)
                self.stack.set_transition_type(kind)
            else:
                self.stack.set_visible_child_name(page)

        def show_back(self, on):
            self.has_previous = on
            for b in self.back_buttons:
                b.set_visible(on)

        def go(self, page, animate=True):
            if page != "main" and self.panel_open and self.stack.get_visible_child_name() == "main":
                self.show_back(True)            # the main page is now the page to go back to
            self.show_page(page, animate)
            if page == "wifi":
                self.set_error(self.wifi_error, "")
                if "network" in self.state:     # the airplane switches, read once now (sysfs, no polling)
                    self.state["network"] = C.with_rfkill(self.state["network"], C.rfkill_state("wlan"),
                                                          C.rfkill_state("bluetooth"))
                self.search_wifi()
            elif page == "bluetooth":
                self.hide_bt_forget()
                if self.bt is not None:
                    self.bt.refresh()
            elif page == "sound":
                self.fast.submit(lambda: C.get_volume(run), self.got_volume, key="volume")
                self.fast.submit(lambda: C.sound_devices(run), self.got_sound_devices, key="outputs")
                self.fast.submit(lambda: C.get_volume(run, C.SOURCE), self.got_mic_volume, key="mic-volume")
            elif page == "display":
                self.fast.submit(lambda: C.get_brightness(run), self.got_brightness, key="brightness")
            elif page == "power":
                self.fast.submit(C.battery, self.got_battery, key="battery")
            elif page == "session":
                self.confirm.set_reveal_child(False)
            elif page == "notifications":
                self.read_notices()

        def show_network_page(self):
            """Show the network page for the state we know (wifi_view): no Wi-Fi chip, airplane mode, Wi-Fi
            off, searching, nothing in range, or the list with the network in use on top.
            Returns True when Wi-Fi can be used (on, not blocked): only then is there anything to look for."""
            v = wifi_view(self.state.get("network"), self.wifi_search, self.wifi_nets,
                          wifi_known="network" in self.state, doing=self.wifi_doing)
            self.wifi_title.set_text(v["title"])
            self.wifi_switch.set_visible(v["switch"])
            if v["switch"]:
                self.set_value(self.wifi_switch, v["switch_on"])
            self.wifi_rescan.set_visible(v["rescan"])
            self.wifi_again.set_visible(v["again"])
            self.wifi_sign_in.set_visible(v["sign_in"])
            self.wifi_spinner.set_visible(v["spinner"])
            self.wifi_spinner.set_spinning(v["spinner"])         # stopped (no frames drawn) unless searching
            self.wifi_scroll.set_visible(v["list"])
            self.wifi_status.set_text(v["note"])
            self.wifi_status.set_visible(bool(v["note"]))
            if not v["switch_on"]:
                self.hide_password()
                self.hide_forget()
                if self.wifi_nets:
                    self.wifi_nets = []
                    clear(self.wifi_list)
                    self.rows[self.wifi_list] = []
                if v["state"] == "no-wifi":
                    self.set_error(self.wifi_error, "")
            return v["switch_on"]

        def search_wifi(self, rescan=True):
            """Look for networks now (one scan, nothing repeats), when Wi-Fi is on; else show why not."""
            if self.wifi_search == "searching":
                self.show_network_page()
                return
            self.wifi_search = "searching"
            if not self.show_network_page():
                self.wifi_search = "done"
                self.show_network_page()
                return
            self.slow.submit(lambda: C.wifi_list(run, rescan=rescan), self.got_wifi_list, key="wifi-list")

        def go_main(self, animate=True):
            self.show_page("main", animate)
            self.hide_questions()

        def hide_questions(self):
            """Every open question or password card goes away with the page it was on."""
            self.hide_password()
            self.hide_forget()
            self.hide_bt_forget()
            self.confirm.set_reveal_child(False)

        @staticmethod
        def set_error(lb, text):
            lb.set_text(text or "")
            lb.set_visible(bool(text))

        # ---------------------------------------------------------------- live updates while open
        def watch_network(self, on):
            """NetworkManager's signals, only while the panel is open: the Wi-Fi tile and list follow the real
            state (a network dropping, the airplane key) without any polling. Closed: no subscription at all."""
            if self.sysbus is None:
                return
            if on and self.net_watch is None:
                self.net_watch = self.sysbus.subscribe(NM_SERVICE, self.on_network_signal)
            elif not on and self.net_watch is not None:
                self.sysbus.unsubscribe(self.net_watch)
                self.net_watch = None
                if self.net_timer:
                    GLib.source_remove(self.net_timer)
                    self.net_timer = 0

        def on_network_signal(self, *_):
            # Throttle, not debounce: while scanning, NetworkManager reports signal strengths many times a
            # second, and a timer restarted on every signal would never fire.
            if not self.net_timer:
                self.net_timer = GLib.timeout_add(NET_SETTLE_MS, self.on_network_settled)

        def on_network_settled(self):
            self.net_timer = 0
            if self.panel_open:
                self.fast.submit(lambda: C.network_summary(run), self.got_network, key="network")
                if self.stack.get_visible_child_name() == "wifi" and self.pending_net is None \
                        and self.wifi_search != "searching":     # a scan running will bring the list
                    self.slow.submit(lambda: C.wifi_list(run, rescan=False), self.got_wifi_list, key="wifi-list")
            return GLib.SOURCE_REMOVE

        def watch_notices(self, on):
            """The notification service's signals, only while the panel is open: a pop-up that closes, a mode that
            changes (Do not disturb, game mode) shows here without any polling. Closed: no subscription at all."""
            if self.notebus is None:
                return
            if on and self.note_watch is None:
                self.note_watch = self.notebus.subscribe(NOTE_SERVICE, self.on_note_signal)
            elif not on and self.note_watch is not None:
                self.notebus.unsubscribe(self.note_watch)
                self.note_watch = None
                if self.note_timer:
                    GLib.source_remove(self.note_timer)
                    self.note_timer = 0

        def on_note_signal(self, *_):
            if not self.note_timer:             # a burst gives one read
                self.note_timer = GLib.timeout_add(NOTE_SETTLE_MS, self.on_notes_settled)

        def on_notes_settled(self):
            self.note_timer = 0
            if self.panel_open:
                self.read_notices()
            return GLib.SOURCE_REMOVE

        def read_notices(self):
            """Do not disturb, and on its page both lists. Keys of their own, so a read never takes the place of a
            switch still waiting to be made."""
            self.fast.submit(lambda: C.notice_state(run), self.got_notice_state, key="dnd-read")
            if self.stack.get_visible_child_name() == "notifications":
                self.fast.submit(lambda: C.notification_lists(run), self.got_notes, key="notes")

        def watch_menu(self, on):
            """The live home state, only while the panel is open: the "Game menu" tile follows a switch made with
            a key or in Appearance."""
            if not on:
                if self.menu_watch is not None:
                    self.menu_watch.cancel()
                    self.menu_watch = None
                return
            path = C.live_state_path()
            if self.menu_watch is not None or path is None or not C.game_menu_installed(run):
                return
            try:        # its folder first: GLib watches a missing folder by looking again every few seconds
                os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
                self.menu_watch = Gio.File.new_for_path(path).monitor_file(Gio.FileMonitorFlags.WATCH_MOVES, None)
            except (OSError, GLib.Error) as e:      # the tile is still read each time the panel opens
                sys.stderr.write("yutu-quick: the home state is not watched: %s\n" % e)
                return
            self.menu_watch.connect("changed", lambda *_: self.read_menu())

        def read_menu(self):
            self.fast.submit(lambda: C.game_menu_state(run), self.got_menu, key="menu")

        # ---------------------------------------------------------------- reading state
        def refresh(self):
            self.date.set_text(date_text())
            f, s = self.fast.submit, self.slow.submit
            f(lambda: C.get_volume(run), self.got_volume, key="volume")
            f(lambda: C.get_brightness(run), self.got_brightness, key="brightness")
            f(lambda: C.mic_state(run), self.got_mic, key="mic")
            f(lambda: C.network_summary(run), self.got_network, key="network")
            f(lambda: C.notice_state(run), self.got_notice_state, key="dnd-read")
            f(lambda: C.sound_devices(run), self.got_sound_devices, key="outputs")
            f(lambda: C.battery() or C.battery_label(run), self.got_battery, key="battery")
            s(lambda: C.power_state(run), self.got_power, key="power")
            s(lambda: C.game_state(run), self.got_game, key="game")
            s(lambda: C.dark_state(run), self.got_dark, key="dark-read")      # asks Moon Mirror, so on the slow worker
            self.read_menu()
            if self.bt is None:      # no system bus: the old way, through bluetoothctl (tile only)
                s(lambda: C.bluetooth_state(run), self.got_bt, key="bluetooth")

        def set_value(self, widget, value):
            self.busy += 1
            try:
                if isinstance(widget, Gtk.Switch):
                    widget.set_active(value)
                elif isinstance(widget, Gtk.ToggleButton):
                    widget.set_active(value)
                else:
                    widget.set_value(value)
            finally:
                self.busy -= 1

        def got_volume(self, v):
            self.state["volume"] = v
            self.show_volume()

        def show_volume(self):
            """Every volume slider and mute button, in step. Grey, with no level, when the sound service does not
            answer or there is no real speaker (its stand-in always says 100)."""
            v = self.state.get("volume")
            why = SOUND_SILENT_WORDS if v is None else NO_SPEAKERS_WORDS if self.state.get("no_speakers") else ""
            level, muted = (0, False) if why else (min(v[0], 100), v[1])
            for scale, value, icon, mute in self.vol_sets:
                scale.set_sensitive(not why)
                mute.set_sensitive(not why)
                scale.set_tooltip_text(why or None)
                mute.set_tooltip_text(why or ("Turn the sound on" if muted else "Mute"))
                if int(scale.get_value()) != level:         # never the one under the finger
                    self.set_value(scale, level)
                value.set_text("" if why else "%d" % level)
                icon.set_icon("volume", level, muted)
                (scale.add_css_class if muted else scale.remove_css_class)("muted")

        def got_brightness(self, b):
            self.bright_row.set_visible(b is not None)
            self.display_bright_row.set_visible(b is not None)
            self.display_no_backlight.set_visible(b is None)
            if b is not None:
                for scale, value in self.bright_scales:
                    self.set_value(scale, b)
                    value.set_text("%d" % b)

        def update_mic_row(self):
            """The microphone slider only when there is a microphone to set (build #12, pictures 14/15)."""
            self.mic_row.set_visible(bool(self.state.get("has_mic")) and self.state.get("mic") is not None)

        def got_mic(self, live):
            self.state["mic"] = live
            self.mic_row.set_sensitive(live is not None)
            self.update_mic_row()
            if live is None:
                self.t_mic.show_state(False, "Not available", False)
            else:
                self.t_mic.icon.set_icon("mic", not live)
                self.mic_icon.set_icon("mic", not live)
                self.t_mic.show_state(live, "On" if live else "Muted")

        def got_mic_volume(self, v):
            if v is None:
                self.mic_value.set_text("")
                return
            self.set_value(self.mic_scale, min(v[0], 100))
            self.mic_value.set_text("%d" % min(v[0], 100))
            self.got_mic(not v[1])

        def got_network(self, n):
            before = self.state.get("network")
            was = wifi_view(before, wifi_known="network" in self.state)["switch_on"]
            self.state["network"] = n
            if (before or {}).get("internet") != (n or {}).get("internet"):
                self.fill_networks()            # "Connected" and "Connected, no internet" are written in the rows
            if self.stack.get_visible_child_name() == "wifi":
                now = wifi_view(n)["switch_on"]
                if now and not was:             # Wi-Fi came on (the switch, the airplane key, NetworkManager)
                    self.search_wifi()
                else:
                    self.show_network_page()
            t = self.t_wifi
            if n is None:
                t.title.set_text("Wi-Fi")
                t.more.set_visible(True)        # the page says so too, and can ask again
                t.show_state(False, "Not answering", False)
                return
            internet = internet_words(n.get("internet"))
            if n["wifi_device"]:
                t.title.set_text("Wi-Fi")
                t.icon.set_icon("wifi", 100, not n["wifi_on"])
                t.more.set_visible(True)
                if n.get("wifi_blocked"):
                    sub = "Airplane mode"
                elif not n.get("wifi_answers", True):
                    sub = "Not answering"
                elif not n["wifi_on"]:
                    sub = "Off"
                elif n["wifi_ssid"] or n["wired"]:
                    sub = internet or n["wifi_ssid"] or "Using cable"
                else:
                    sub = "Not connected"
                t.show_state(n["wifi_on"], sub)
                self.set_value(self.wifi_switch, n["wifi_on"])
            else:
                t.title.set_text("Network")
                t.icon.set_icon("wired")
                t.more.set_visible(n.get("internet") == "portal")      # its page has the way to sign in
                t.show_state(n["wired"], (internet or "Wired") if n["wired"] else "Offline")

        # ---- Bluetooth: the tile, the page, the pairing prompt
        def got_bt(self, st):
            """bluetoothctl summary (only used without a system bus)."""
            self.state["bt"] = st
            self.t_bt.more.set_visible(False)
            if st is None:
                self.t_bt.show_state(False, "Not available", False)
            else:
                sub = ", ".join(st["connected"]) if st["connected"] else ("On" if st["on"] else "Off")
                self.t_bt.show_state(st["on"], sub)

        def got_bt_view(self, view):
            self.state["bt_view"] = view
            a = view.get("adapter")
            if not a:
                self.state["bt"] = None
                self.t_bt.more.set_visible(True)
                hardware = C.bluetooth_hardware()
                self.t_bt.show_state(False, "Not available" if hardware else "Not built in", False)
                # Nothing to switch: the switch is hidden, not left there doing nothing (build #12, picture 27).
                self.bt_switch.set_visible(False)
                self.set_error(self.bt_error, "")
                self.bt_status.set_text(bt_absent_note(view.get("present"), hardware))
                self.bt_scan.set_visible(False)
                self.hide_bt_forget()
                clear(self.bt_list)
                self.rows[self.bt_list] = []
                self.state["bt_shown"] = None
                return
            connected = [d["name"] for d in view["devices"] if d["connected"]]
            self.state["bt"] = {"on": a["powered"], "connected": connected}
            self.t_bt.more.set_visible(True)
            self.t_bt.show_state(a["powered"], ", ".join(connected) if connected else ("On" if a["powered"] else "Off"))
            self.bt_switch.set_visible(True)
            self.bt_switch.set_sensitive(True)
            self.set_value(self.bt_switch, a["powered"])
            self.set_error(self.bt_error, view.get("message", ""))
            self.bt_scan.set_visible(a["powered"])
            self.bt_scan.set_label("Looking for devices" if a["discovering"] else "Look for devices")
            self.bt_scan.set_sensitive(not a["discovering"])
            # Rebuild the list only when something shown changed: signal-strength-only updates during a scan
            # would otherwise replace the rows under the pointer several times a second (lost clicks).
            busy = view.get("busy", {})
            shown = (a["powered"], tuple((d["path"], d["name"], d["kind"], d["paired"], d["connected"],
                                          d.get("battery"), busy.get(d["path"])) for d in view["devices"]))
            if shown == self.state.get("bt_shown") and self.rows.get(self.bt_list) is not None:
                return
            self.state["bt_shown"] = shown
            clear(self.bt_list)
            self.rows[self.bt_list] = []
            if self.pending_bt_forget and self.pending_bt_forget["path"] not in [d["path"] for d in view["devices"]]:
                self.hide_bt_forget()           # it is gone already
            if not a["powered"]:
                self.hide_bt_forget()
                self.bt_status.set_text("Bluetooth is off")
                return
            devices = view["devices"]
            if not devices:
                self.bt_status.set_text("Select Look for devices, and put the device in pairing mode")
                return
            self.bt_status.set_text("")
            for d in devices:
                row = Gtk.Box(spacing=12)
                row.append(Icon(*KIND_ICONS.get(d["kind"], ("bluetooth",)), size=18))
                row.append(self.two_lines(d["name"], bt_device_line(d, busy.get(d["path"]))))
                row.set_tooltip_text(d["name"])
                if d["connected"]:              # a named button: a click on the row alone cuts nothing off
                    off = Gtk.Button(label="Disconnect", valign=Gtk.Align.CENTER)
                    off.set_tooltip_text("Disconnect %s" % d["name"])
                    off.set_sensitive(d["path"] not in busy)
                    off.connect("clicked", lambda *_a, path=d["path"]: self.bt.disconnect(path))
                    row.append(off)
                if d["paired"]:
                    row.append(icon_button(("close",), "Forget %s" % d["name"],
                                           lambda d=d: self.ask_bt_forget(d), size=14))
                self.bt_list.append(row)
                self.rows[self.bt_list].append(d)

        def ask_bt_forget(self, d):
            self.pending_bt_forget = d
            self.bt_forget_title.set_text("Forget %s?" % d["name"])
            self.bt_forget.set_reveal_child(True)

        def hide_bt_forget(self):
            self.pending_bt_forget = None
            self.bt_forget.set_reveal_child(False)

        def on_bt_forget_confirmed(self):
            d = self.pending_bt_forget
            self.hide_bt_forget()
            if d is not None and self.bt is not None:
                self.bt.forget(d["path"])

        def on_bt_prompt(self, prompt):
            """The pairing agent asks something (or shows a code). If the panel is closed (a phone started
            pairing), open it at Bluetooth so the question is seen."""
            if prompt is None:
                self.bt_prompt.set_reveal_child(False)
                return
            if not self.panel_open:
                self.open_panel("bluetooth")
            elif self.stack.get_visible_child_name() != "bluetooth":
                self.go("bluetooth")
            title, note, yes = PROMPT_WORDS[prompt["kind"]]
            self.prompt_title.set_text(title % prompt["device"])
            self.prompt_note.set_text(note % prompt["device"])
            self.prompt_code.set_text(prompt["code"])
            self.prompt_code.set_visible(bool(prompt["code"]))
            typing = prompt["kind"] in ("enter-pin", "enter-passkey")
            self.prompt_entry.set_text("")
            self.prompt_entry.set_visible(typing)
            self.prompt_yes.set_visible(yes is not None)
            if yes:
                self.prompt_yes.set_label(yes)
            self.bt_prompt.set_reveal_child(True)
            if typing:
                self.prompt_entry.grab_focus()

        def on_prompt_answer(self, ok):
            if self.bt is not None:
                if self.bt.pending is None:          # only showing a code: Cancel stops the pairing
                    self.bt_prompt.set_reveal_child(False)
                    return
                self.bt.answer(ok, self.prompt_entry.get_text())
            self.prompt_entry.set_text("")

        def unblock_bluetooth(self, retry):
            self.fast.submit(lambda: run(["rfkill", "unblock", "bluetooth"]), lambda _r: retry())

        # ---- the rest
        def got_notice_state(self, st):
            """st: commands.notice_state()."""
            self.state["game_quiet"] = bool(st and st["game"])
            self.got_dnd(None if st is None else st["dnd"])

        def got_dnd(self, on):
            """on: the person's own switch. Game mode holds notifications back too, and that is said in words; the
            switch and the lit tile keep showing (and setting) the person's own choice."""
            self.state["dnd"] = on
            game = self.state.get("game_quiet") and on is False
            sub = "Not available" if on is None else "On" if on else DND_GAME_WORDS if game else "Off"
            self.t_dnd.show_state(bool(on), sub, on is not None)
            self.dnd_note.set_text("%s. %s" % (DND_GAME_WORDS, DND_WORDS) if game else DND_WORDS)
            self.dnd_switch.set_sensitive(on is not None)
            self.set_value(self.dnd_switch, bool(on))

        def got_dark(self, on):
            self.state["dark"] = on
            self.t_dark.show_state(bool(on), "Not available" if on is None else ("On" if on else "Off"), on is not None)

        def got_game(self, on):
            self.state["game"] = on
            self.t_game.show_state(bool(on), "Not available" if on is None else ("On" if on else "Off"), on is not None)

        def got_menu(self, on):
            self.state["menu"] = on
            self.t_menu.set_visible(on is not None)          # no game menu on this computer: no tile
            self.t_menu.show_state(bool(on), "On" if on else "Off", on is not None)

        def got_battery(self, b):
            """b: commands.battery() (a dict), or yutu-idle's label (text) where the kernel gave nothing."""
            text = C.battery_words(b) if isinstance(b, dict) else (b or "")
            self.battery.set_text(text)
            self.battery.set_visible(bool(text))
            self.power_battery.set_text(text)
            self.power_battery.set_visible(bool(text))

        def got_power(self, st):
            self.state["power"] = st
            desc = dict((k, d) for k, _n, d in C.PHASES)
            for card, label_, buttons in self.phase_sets:
                card.set_sensitive(st is not None)
                if st is None:
                    label_.set_text("Not available on this computer")
                    continue
                for key, b in buttons.items():
                    b.set_sensitive(key in st["available"])
                    if key == st["current"]:
                        self.set_value(b, True)
                text = desc.get(st["current"], "")
                if st.get("held"):              # e.g. Full speed on a hot laptop: say why games feel slower
                    text = "%s. Held back right now: %s." % (text, st["held"])
                label_.set_text(text)

        def device_rows(self, listbox, items, empty, icon):
            clear(listbox)
            self.rows[listbox] = []
            if not items:
                listbox.append(label(empty, "yq-meta", wrap=True))
                self.rows[listbox].append(None)
                return
            for o in items:
                row = Gtk.Box(spacing=12)
                row.append(Icon(*icon, size=18))
                name = label(o["name"])
                name.set_hexpand(True)
                row.append(name)
                row.set_tooltip_text(o["name"])
                if o["default"]:
                    row.append(Icon("check", size=18))
                listbox.append(row)
                self.rows[listbox].append(o)

        def got_sound_devices(self, d):
            d = sound_view(d)                 # friendly names; "Dummy Output" and the like left out
            self.state["outputs"] = None if d is None else d["sinks"]
            self.state["has_mic"] = bool(d and d["sources"])
            self.state["no_speakers"] = d is not None and not d["sinks"]
            self.device_rows(self.out_list, None if d is None else d["sinks"],
                             SOUND_SILENT_WORDS if d is None else NO_SPEAKERS_WORDS, ("volume", 100, False))
            self.device_rows(self.in_list, None if d is None else d["sources"], "No microphone found",
                             ("mic", False))
            self.in_title.set_visible(d is not None)        # not answering: said once, under Output
            self.in_scroll.set_visible(d is not None)
            self.show_volume()
            self.update_mic_row()

        def got_outputs(self, outs):          # kept for callers that only have the outputs
            self.got_sound_devices(None if outs is None else {"sinks": outs, "sources": []})

        def got_wifi_list(self, nets):
            n = self.state.get("network") or {}
            self.wifi_search = "failed" if nets is None else "done"
            self.wifi_nets = [] if nets is None else connected_first(nets, n.get("wifi_ssid"), self.wifi_nets)
            self.show_network_page()            # no Wi-Fi, Wi-Fi off or airplane mode: it says which, and no list
            self.fill_networks()

        def fill_networks(self):
            """The rows of the last network list."""
            clear(self.wifi_list)
            self.rows[self.wifi_list] = []
            internet = (self.state.get("network") or {}).get("internet")
            for net in self.wifi_nets:
                row = Gtk.Box(spacing=12)
                row.set_tooltip_text(net["ssid"])
                row.append(Icon("wifi", net["signal"], False, size=18))
                row.append(self.two_lines(net["ssid"], wifi_line(net, internet)))
                if net["secure"]:
                    row.append(Icon("password", size=14))
                if net["active"]:
                    row.append(Icon("check", size=18))
                if net.get("known"):
                    row.append(icon_button(("close",), "Forget %s" % net["ssid"],
                                           lambda net=net: self.ask_forget(net), size=14))
                self.wifi_list.append(row)
                self.rows[self.wifi_list].append(net)

        def got_notes(self, view):
            """view: commands.notification_lists()."""
            notes = None if view is None else view["notes"]
            self.clear_row.set_visible(bool(view and view["on_screen"]))
            clear(self.note_list)
            self.rows[self.note_list] = []
            if not notes:
                self.note_list.append(label("No notifications" if notes is not None
                                            else "Notifications are not running", "yq-meta", wrap=True))
                self.rows[self.note_list].append(None)
                return
            for nt in notes:
                row = Gtk.Box(spacing=12)
                row.append(Icon("bell", size=16))
                texts = self.two_lines(nt["summary"] or nt["app"], nt["body"], wrap=True)
                if nt["summary"] and nt["app"]:
                    texts.append(label(nt["app"], "yq-meta"))
                row.append(texts)
                self.note_list.append(row)
                self.rows[self.note_list].append(nt)

        def row_data(self, listbox, row):
            data = self.rows.get(listbox, [])
            i = row.get_index()
            return data[i] if 0 <= i < len(data) else None

        # ---------------------------------------------------------------- changing state
        def on_volume_changed(self, scale):
            if self.busy:
                return
            v = int(scale.get_value())
            self.got_volume((v, False))         # the other slider and both speaker icons follow at once
            self.fast.submit(lambda: C.set_volume(run, v), None, key="set-volume")

        def on_mic_volume_changed(self, scale):
            if self.busy:
                return
            v = int(scale.get_value())
            self.mic_value.set_text("%d" % v)
            self.fast.submit(lambda: C.set_mic_volume(run, v), None, key="set-mic-volume")

        def on_mute(self):
            self.fast.submit(lambda: (C.step_volume(run, "mute"), C.get_volume(run))[1], self.got_volume, key="mute")

        def on_brightness_changed(self, scale):
            if self.busy:
                return
            v = int(scale.get_value())
            for other, value in self.bright_scales:
                value.set_text("%d" % v)
                if other is not scale:
                    self.set_value(other, v)
            self.fast.submit(lambda: C.set_brightness(run, v), None, key="set-brightness")

        def on_display_settings(self):
            self.close_panel()
            self.fast.submit(lambda: C.open_display_settings(run))

        def on_wifi_tile(self):
            n = self.state.get("network")
            if not n or not n["wifi_device"]:
                return
            if n.get("wifi_blocked") == "hard" or not n.get("wifi_answers", True):
                self.go("wifi")                 # only the airplane key can turn it on, or nobody answers: the page says
                return
            self.switch_wifi(not n["wifi_on"])

        def on_wifi_switch(self, sw, _pspec):
            if not self.busy:
                self.switch_wifi(sw.get_active())

        def switch_wifi(self, on):
            n = self.state.get("network")
            if n and n.get("wifi_blocked") == "hard":
                return                                  # only the airplane key turns it on; the page says so
            self.set_error(self.wifi_error, "")

            def done(res):
                outcome, summary = res if res else ("failed", None)
                if outcome not in ("ok", "hard-blocked"):     # hard-blocked: the page shows airplane mode
                    self.set_error(self.wifi_error, "Wi-Fi could not be switched %s. Try again." % ("on" if on else "off"))
                if on:
                    self.wifi_search = "done"   # the radio is up now: look (a scan before it would find nothing)
                self.got_network(summary)
                if on and self.stack.get_visible_child_name() == "wifi":
                    self.search_wifi()
            if on:
                self.wifi_search = "searching"  # spinner until the switch is done and the scan has answered
            if n:
                # show it at once (set_wifi lifts a soft block first); the real state follows
                n = dict(n, wifi_on=on, wifi_answers=True, wifi_ssid=n["wifi_ssid"] if on else None,
                         internet=n.get("internet") if on or n.get("wired") else None,
                         wifi_blocked=None if on else n.get("wifi_blocked"))
                self.got_network(n)
            self.fast.submit(lambda: (C.set_wifi(run, on), C.network_summary(run)), done, key="wifi")

        def on_wifi_rescan(self):
            self.set_error(self.wifi_error, "")
            n = self.state.get("network")
            if "network" in self.state and (n is None or not n.get("wifi_answers", True)):
                # nobody said if Wi-Fi is on: ask that first; got_network looks for networks once it is
                self.fast.submit(lambda: C.network_summary(run), self.got_network, key="network")
                return
            self.search_wifi()

        def on_sign_in(self):
            def done(opened):
                if opened:
                    self.close_panel()          # the browser comes up where the panel was
                else:
                    self.set_error(self.wifi_error, "Could not open the page. Open your web browser and go to any "
                                                    "website: the sign-in page comes up there.")
            self.set_error(self.wifi_error, "")
            self.fast.submit(lambda: C.open_sign_in(run), done)

        def on_bt_tile(self):
            st = self.state.get("bt")
            if not st:
                return
            on = not st["on"]
            if self.bt is not None:
                self.bt.set_powered(on)
                return
            self.got_bt(dict(st, on=on, connected=st["connected"] if on else []))
            self.slow.submit(lambda: (C.set_bluetooth(run, on), C.bluetooth_state(run))[1], self.got_bt, key="bt")

        def on_bt_switch(self, sw, _pspec):
            if not self.busy and self.bt is not None:
                self.bt.set_powered(sw.get_active())

        def on_bt_scan(self):
            if self.bt is not None:
                self.bt.scan(True)

        def on_bt_row(self, listbox, row):
            d = self.row_data(listbox, row)
            if d and self.bt is not None:
                self.bt.activate(d["path"])

        def on_dnd_tile(self):
            cur = self.state.get("dnd")
            if cur is None:
                return
            self.set_dnd(not cur)

        def on_dnd_switch(self, sw, _pspec):
            if not self.busy and self.state.get("dnd") is not None:
                self.set_dnd(sw.get_active())

        def set_dnd(self, on):
            self.got_dnd(on)
            self.fast.submit(lambda: (C.set_dnd(run, on), C.notice_state(run))[1], self.got_notice_state, key="dnd")

        def on_dismiss_all(self):
            self.fast.submit(lambda: (C.dismiss_notifications(run), C.notification_lists(run))[1], self.got_notes,
                             key="notes-clear")

        def on_dark_tile(self):
            cur = self.state.get("dark")
            if cur is None:
                return
            self.got_dark(not cur)
            self.slow.submit(lambda: (C.set_dark(run, not cur), C.dark_state(run))[1], self.got_dark, key="dark")

        def on_game_tile(self):
            cur = self.state.get("game")
            if cur is None:
                return
            self.got_game(not cur)

            def done(on):
                self.got_game(on)
                self.read_notices()             # game mode holds notifications back: Do not disturb says so
            self.slow.submit(lambda: (C.set_game(run, not cur), C.game_state(run))[1], done, key="game")

        def on_menu_tile(self):
            cur = self.state.get("menu")
            if cur is None:
                return
            self.close_panel()                               # what comes next is the other home itself
            self.fast.submit(lambda: C.set_game_menu(run, not cur))

        def on_mic_tile(self):
            if self.state.get("mic") is None:
                return
            self.got_mic(not self.state["mic"])
            self.fast.submit(lambda: (C.toggle_mic(run), C.mic_state(run))[1], self.got_mic, key="mic")

        def on_phase(self, button, key):
            if self.busy or not button.get_active():
                return
            for _card, desc, buttons in self.phase_sets:
                desc.set_text(dict((k, d) for k, _n, d in C.PHASES)[key])
                if buttons[key] is not button:
                    self.set_value(buttons[key], True)
            self.slow.submit(lambda: (C.set_power(run, key), C.power_state(run))[1], self.got_power, key="power")

        def on_appearance(self):
            self.close_panel()
            self.fast.submit(lambda: C.open_appearance(run))

        def on_lock(self):
            self.close_panel()
            self.fast.submit(lambda: C.lock(run))

        def on_output_row(self, listbox, row):
            o = self.row_data(listbox, row)
            if o and not o["default"]:
                self.fast.submit(lambda: (C.set_output(run, o["id"]), C.sound_devices(run))[1],
                                 self.got_sound_devices, key="outputs")

        def on_input_row(self, listbox, row):
            o = self.row_data(listbox, row)
            if o and not o["default"]:
                self.fast.submit(lambda: (C.set_input(run, o["id"]), C.sound_devices(run))[1],
                                 self.got_sound_devices, key="outputs")
                self.fast.submit(lambda: C.get_volume(run, C.SOURCE), self.got_mic_volume, key="mic-volume")

        # ---- Wi-Fi joining and forgetting
        def on_network_row(self, listbox, row):
            net = self.row_data(listbox, row)
            if net and not net["active"]:
                self.hide_forget()
                self.join(net)

        def join(self, net, password=None, username=None):
            self.set_error(self.wifi_error, "")
            self.wifi_doing = "Joining %s" % net["ssid"]
            self.show_network_page()
            self.slow.submit(lambda: C.wifi_connect(run, net, password, username=username),
                             lambda res: self.joined(net, res))

        def joined(self, net, res):
            self.wifi_doing = None
            if res == "ok":
                self.hide_password()
                self.fast.submit(lambda: C.network_summary(run), self.got_network, key="network")
                self.slow.submit(lambda: C.wifi_list(run, rescan=False), self.got_wifi_list, key="wifi-list")
                return
            self.show_network_page()
            if res in ("needs-password", "needs-login", "wrong-password", "bad-password"):
                login = res == "needs-login" or C.key_mgmt(net.get("security", "")) == "wpa-eap"
                if res == "wrong-password":
                    note = C.join_words("wrong-password", net["ssid"])
                elif res == "bad-password":
                    note = "That password cannot be right for this network."
                elif login:
                    note = "This is a work or school network. Use the name and password you were given."
                else:
                    note = ""
                self.show_password(net, login, note)
                return
            self.set_error(self.wifi_error, C.join_words(res, net["ssid"]))

        def show_password(self, net, login, note):
            self.pending_net = net
            self.pw_label.set_text("Join %s" % net["ssid"])
            self.pw_note.set_text(note)
            self.pw_note.set_visible(bool(note))
            self.user_entry.set_visible(login)
            self.pw_entry.set_text("")
            self.pw_revealer.set_reveal_child(True)
            (self.user_entry if login and not self.user_entry.get_text() else self.pw_entry).grab_focus()

        def on_join_password(self):
            net, pw = self.pending_net, self.pw_entry.get_text()
            if net is None or not pw:
                return
            user = self.user_entry.get_text().strip() if self.user_entry.get_visible() else None
            problem = C.password_problem(net.get("security", ""), pw)
            if problem:                         # say it at once, without a 25 s try
                self.pw_note.set_text(problem)
                self.pw_note.set_visible(True)
                return
            self.pw_entry.set_text("")
            self.pw_revealer.set_reveal_child(False)
            self.pending_net = None
            self.join(net, pw, user)

        def hide_password(self):
            self.pending_net = None
            if hasattr(self, "pw_entry"):
                self.pw_entry.set_text("")
                self.pw_revealer.set_reveal_child(False)

        def ask_forget(self, net):
            self.hide_password()
            self.pending_forget = net
            self.forget_title.set_text("Forget %s?" % net["ssid"])
            self.forget_revealer.set_reveal_child(True)

        def hide_forget(self):
            self.pending_forget = None
            if hasattr(self, "forget_revealer"):
                self.forget_revealer.set_reveal_child(False)

        def on_forget_confirmed(self):
            net = self.pending_forget
            self.hide_forget()
            if net is None:
                return
            self.wifi_doing = "Forgetting %s" % net["ssid"]
            self.show_network_page()

            def done(ok):
                self.wifi_doing = None
                self.show_network_page()
                if not ok:
                    self.set_error(self.wifi_error, "Could not forget %s. Try again." % net["ssid"])
                self.fast.submit(lambda: C.network_summary(run), self.got_network, key="network")
                self.slow.submit(lambda: C.wifi_list(run, rescan=False), self.got_wifi_list, key="wifi-list")
            self.slow.submit(lambda: C.wifi_forget(run, net["ssid"]), done)

        # ---- power
        def on_power_row(self, listbox, row):
            what = self.row_data(listbox, row)
            if what == "lock":
                self.on_lock()
            elif what == "suspend":
                self.close_panel()
                self.fast.submit(lambda: C.power_action(run, "suspend"))
            elif what in POWER_WORDS:
                self.pending_power = what
                title, note, verb = POWER_WORDS[what]
                self.confirm_title.set_text(title)
                self.confirm_note.set_text(note)
                self.confirm_go.set_label(verb)
                self.confirm.set_reveal_child(True)

        def on_power_confirmed(self):
            what, self.pending_power = self.pending_power, None
            if what:
                self.close_panel()
                self.fast.submit(lambda: C.power_action(run, what))

    return App().run([sys.argv[0]])
