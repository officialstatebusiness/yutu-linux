"""Smoke test of app.py without GTK: a stand-in `gi` package records every GTK call, the app is built, the
panel opened, every page visited and every control used with recorded tool output.

This catches mistakes in our own Python (names, arguments, state handling). It cannot prove the GTK calls
exist: `python3 tests/test_app_smoke.py --api` prints the (class, method) pairs used, which are checked against
the real PyGObject in the VM (README "Tests").
"""

import os
import sys
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
sys.path.insert(0, HERE)

from fakes import FakeBus, FakeRunner  # noqa: E402
from test_commands import BT_SHOW_ON, MOONPHASE_LIST, NMCLI_DEVICES, NMCLI_WIFI, WPCTL_STATUS  # noqa: E402

USED = set()      # (namespace.Class, attribute) the app touched


class Sym(str):
    """An enum value or a static function: compares like its name, can be called."""

    def __call__(self, *a, **k):
        USED.add((self.split(":")[0], self.split(":")[1]))
        return W()

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return Sym(str(self) + "." + name)


class Meta(type):
    def __getattr__(cls, name):
        if name.startswith("__"):
            raise AttributeError(name)
        if name.startswith("new"):
            def make(*a, **k):
                USED.add((cls.__qualname__, name))
                return cls()
            return make
        return Sym("%s:%s" % (cls.__qualname__, name))


class RGBA:
    red = green = blue = alpha = 1.0


class W(metaclass=Meta):
    """Any GTK widget or object: remembers the state the app reads back."""
    _ns = "Gtk"

    def __init__(self, *a, **kw):
        self.kw = kw
        for k in kw:                       # constructor properties are checked in the VM too
            USED.add(("%s.%s" % (self._ns, _gtk_base(type(self))), "prop:" + k))
        self.css = set()
        self.children = []
        self.parent = None
        self.signals = {}
        self.visible = not type(self).__name__.endswith("Window")
        self.text = kw.get("label", "")
        self.value = 0
        self.active = False
        self.child_name = None
        self.controllers = []
        self.tip = None                    # tooltip
        self.max_chars = None              # width limit of a label
        self.wrap = self.ellipsize = False
        self.sensitive = True
        self.revealed = False

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        self._use(name)
        return lambda *a, **k: W()

    def _use(self, name):
        USED.add(("%s.%s" % (self._ns, _gtk_base(type(self))), name))

    # state the app reads back
    def connect(self, sig, cb, *extra):
        self._use("connect")
        self.signals.setdefault(sig, []).append((cb, extra))

    def add_controller(self, ctrl):
        self._use("add_controller")
        self.controllers.append(ctrl)

    def emit(self, sig, *args):
        for cb, extra in self.signals.get(sig, []):
            cb(self, *(args + extra))

    def add_css_class(self, c):
        self._use("add_css_class")
        self.css.add(c)

    def remove_css_class(self, c):
        self._use("remove_css_class")
        self.css.discard(c)

    def append(self, child):
        self._use("append")
        child.parent = self
        self.children.append(child)

    def remove(self, child):
        self._use("remove")
        self.children.remove(child)

    def set_child(self, child):
        self._use("set_child")
        self.children = [child]
        child.parent = self

    def attach(self, child, *pos):
        self._use("attach")
        self.append(child)

    def get_first_child(self):
        self._use("get_first_child")
        return self.children[0] if self.children else None

    def get_next_sibling(self):
        self._use("get_next_sibling")
        sib = self.parent.children
        i = sib.index(self)
        return sib[i + 1] if i + 1 < len(sib) else None

    def get_index(self):
        self._use("get_index")
        return self.parent.children.index(self)

    def get_last_child(self):
        self._use("get_last_child")
        return self.children[-1] if self.children else None

    def set_tooltip_text(self, t):
        self._use("set_tooltip_text")
        self.tip = t

    def set_max_width_chars(self, n):
        self._use("set_max_width_chars")
        self.max_chars = n

    def set_wrap(self, v):
        self._use("set_wrap")
        self.wrap = v

    def set_ellipsize(self, _mode):
        self._use("set_ellipsize")
        self.ellipsize = True

    def set_sensitive(self, v):
        self._use("set_sensitive")
        self.sensitive = v

    def set_reveal_child(self, v):
        self._use("set_reveal_child")
        self.revealed = v

    def set_text(self, t):
        self._use("set_text")
        self.text = t

    def get_text(self):
        self._use("get_text")
        return self.text

    def set_label(self, t):
        self._use("set_label")
        self.text = t

    def set_value(self, v):
        self._use("set_value")
        self.value = v

    def get_value(self):
        self._use("get_value")
        return self.value

    def set_active(self, v):
        self._use("set_active")
        self.active = v

    def get_active(self):
        self._use("get_active")
        return self.active

    def set_visible(self, v):
        self._use("set_visible")
        self.visible = v

    def get_visible(self):
        self._use("get_visible")
        return self.visible

    def present(self):
        self._use("present")
        self.visible = True

    def is_active(self):
        self._use("is_active")
        return self.visible

    def add_named(self, child, name):
        self._use("add_named")
        self.append(child)
        if self.child_name is None:
            self.child_name = name

    def set_visible_child_name(self, n):
        self._use("set_visible_child_name")
        self.child_name = n

    def get_visible_child_name(self):
        self._use("get_visible_child_name")
        return self.child_name

    def get_color(self):
        self._use("get_color")
        return RGBA()


def _gtk_base(cls):
    for c in cls.__mro__:
        if c.__module__ == __name__ and c not in (W,):
            return c.__name__
    return cls.__name__


class FakeModule(types.ModuleType):
    def __init__(self, name, ns):
        super().__init__(name)
        self._ns = ns
        self._classes = {}

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        if name.isupper() or name.startswith("KEY_") or name.startswith("STYLE_"):
            return 800
        if name[0].isupper():
            if name not in self._classes:
                self._classes[name] = Meta(name, (W,), {"_ns": self._ns, "__module__": __name__,
                                                        "__qualname__": "%s.%s" % (self._ns, name)})
            return self._classes[name]

        def fn(*a, **k):
            USED.add((self._ns, name))
            return W()
        return fn


class FakeApplication:
    def __init__(self, **kw):
        self.kw = kw

    def hold(self):
        pass

    def release(self):
        pass

    def quit(self):
        self.quit_called = True

    def run(self, argv):
        INSTANCES.append(self)
        self.do_activate()
        return 0


def walk(widget):
    yield widget
    for child in widget.children:
        yield from walk(child)


def texts(widget):
    return [w.text for w in walk(widget) if w.text]


def natural_width(w):
    """About what GTK asks for, in px, from the style sheet's paddings (theme.css) and the letter widths measured in
    build #12's picture 16 ("Do not disturb", 14 px, is 96 px wide). A label asks for its text, up to its limit."""
    kind = type(w).__name__
    if kind == "Label":
        letter, limit = (6.3, 7.5) if "yq-meta" in w.css or "yq-error" in w.css else (6.9, 8.8)
        if "yq-heading" in w.css:
            letter, limit = 9.2, 11.3
        return min(len(w.text) * letter, w.max_chars * limit if w.max_chars else 1e9)
    pad = 24 if "yq-card" in w.css else 28 if "yq-tile-main" in w.css else 8 if "yq-tile-more" in w.css \
        else 34 if "yq-sheet" in w.css else 16 if kind == "Button" else 8 if "yq-segmented" in w.css else 0
    inner = [natural_width(c) for c in w.children]
    if kind == "Icon":
        return 20
    if kind == "Grid":                                 # two columns of one width; the last tile may span both
        return 2 * max(inner[:-1]) + w.kw["column_spacing"]
    if kind == "ListBox":
        return max(inner or [0]) + 16
    if kind in ("Box", "Tile") and "VERTICAL" not in str(w.kw.get("orientation", "")):
        if w.kw.get("homogeneous"):
            return len(inner) * max(inner) + (len(inner) - 1) * w.kw.get("spacing", 0) + pad
        return sum(inner) + max(0, len(inner) - 1) * w.kw.get("spacing", 0) + pad
    width = max([max(inner or [0]), len(w.text) * 6.9 if kind == "Button" else 0]) + pad
    return max(width, 40 if "yq-tile-more" in w.css else 32) if kind in ("Button", "ToggleButton") else width


INSTANCES = []
NOTIFIED = []     # (message, no GTK library asked for yet, no app object yet) for each sd_notify
GI_CALLS = []     # every gi.require_version, in order


MAIN_THREAD = None
IDLE = []         # callbacks posted from a worker thread, run on the test thread by drain() (as GLib would)


def idle_add(fn, *a):
    """GLib.idle_add: at once on the main (test) thread; from a worker thread, kept for drain() to run on the
    test thread. Running worker results right there in the worker thread raced with the test thread (test 7d
    failed about one run in two); the real app runs them on the GTK thread."""
    import threading
    if threading.current_thread() is MAIN_THREAD:
        fn(*a)
    else:
        IDLE.append((fn, a))
    return 1


def install_fake_gi():
    global MAIN_THREAD
    import threading
    MAIN_THREAD = threading.current_thread()
    gi = types.ModuleType("gi")
    gi.require_version = lambda *a: GI_CALLS.append(a)
    gi.require_foreign = lambda *a: None
    repo = types.ModuleType("gi.repository")
    Gtk, Gdk, Gio, Pango, LS, Gsk, Graphene = (FakeModule("gi.repository." + n, n) for n in (
        "Gtk", "Gdk", "Gio", "Pango", "Gtk4LayerShell", "Gsk", "Graphene"))
    Adw = FakeModule("gi.repository.Adw", "Adw")
    # an all-capitals name reads as a constant in FakeModule; Gdk.RGBA is a class (App.warm_draw makes two)
    Gdk.RGBA = Meta("RGBA", (W,), {"_ns": "Gdk", "__module__": __name__, "__qualname__": "Gdk.RGBA"})
    Adw._classes["Application"] = FakeApplication
    GLib = types.SimpleNamespace(
        idle_add=idle_add, timeout_add=lambda ms, fn, *a: 7, source_remove=lambda i: None,
        unix_fd_add_full=lambda *a: 1, unix_signal_add=lambda *a: 1, SOURCE_REMOVE=False, SOURCE_CONTINUE=True,
        PRIORITY_DEFAULT=0, IOCondition=types.SimpleNamespace(IN=1))
    for name, mod in (("Gtk", Gtk), ("Gdk", Gdk), ("Gio", Gio), ("Pango", Pango), ("Gtk4LayerShell", LS),
                      ("Adw", Adw), ("GLib", GLib), ("Gsk", Gsk), ("Graphene", Graphene)):
        setattr(repo, name, mod)
    gi.repository = repo
    cairo = types.ModuleType("cairo")
    cairo.Region = lambda: "empty-region"
    cairo.OPERATOR_SOURCE = 1
    sys.modules.update({"gi": gi, "gi.repository": repo, "cairo": cairo})


def recorded_runner():
    return FakeRunner({
        ("wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"): (0, "Volume: 0.40\n"),
        ("wpctl", "get-volume", "@DEFAULT_AUDIO_SOURCE@"): (0, "Volume: 1.00\n"),
        ("wpctl", "status"): (0, WPCTL_STATUS), ("wpctl",): (0, ""),
        ("brightnessctl", "-m"): (0, "intel_backlight,backlight,400,40%,1000\n"), ("brightnessctl",): (0, ""),
        ("nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device"): (0, NMCLI_DEVICES),
        ("nmcli", "-t", "-f", "WIFI", "radio"): (0, "enabled\n"),
        ("nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY"): (0, NMCLI_WIFI),
        ("nmcli", "-t", "-f", "NAME,TYPE", "connection", "show"): (0, ""), ("nmcli",): (0, ""),
        ("bluetoothctl", "show"): (0, BT_SHOW_ON), ("bluetoothctl",): (0, ""),
        ("makoctl", "mode"): (0, "default\n"),
        ("makoctl", "history"): (0, "Notification 3: Tea is ready\n  App name: Tea Timer\n"), ("makoctl",): (0, ""),
        ("rfkill",): (0, ""), ("nmcli", "-t", "-f", "DEVICE,TYPE", "device"): (0, "wlan0:wifi\n"),
        ("gsettings", "get"): (0, "'prefer-dark'\n"), ("gsettings",): (0, ""),
        ("moonmirror", "game", "status"): (0, "game mode off; held by: nobody\n"), ("moonmirror",): (0, ""),
        ("moonphase", "list"): (0, MOONPHASE_LIST), ("moonphase",): (0, ""),
        ("yutu-idle", "battery-label"): (0, "Battery 82%\n"), ("yutu-idle",): (0, ""),
        ("hyprctl",): (0, '{"keyboards": [{"capsLock": true, "main": true}]}'),
        ("systemctl",): (0, ""), ("loginctl",): (0, ""),
    }, installed={"yutu-idle"})


def drain(app):
    """Wait until both worker threads are idle (their results are delivered at once by the fake GLib).

    Results come back through the fake GLib.idle_add and are run here, on the test thread, like GTK's main loop
    would; a result can hand a new job to a worker, so this goes round until nothing is left."""
    import threading
    for _ in range(50):
        for w in (app.fast, app.slow):
            ev = threading.Event()
            w.submit(ev.set)                 # runs after every job given before it
            assert ev.wait(5)
        if not IDLE:
            return
        while IDLE:
            fn, a = IDLE.pop(0)
            fn(*a)
    raise AssertionError("the workers never went idle")


class AppSmoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        install_fake_gi()
        import tempfile
        cls.tmp = tempfile.mkdtemp(dir="/tmp")
        cls.saved_env = {k: os.environ.get(k) for k in ("XDG_RUNTIME_DIR", "XDG_CONFIG_HOME")}
        os.environ["XDG_RUNTIME_DIR"] = cls.tmp
        os.environ["XDG_CONFIG_HOME"] = os.path.join(cls.tmp, "config")
        from quickmoon import app as A
        from quickmoon import commands as C
        cls.run_fake = recorded_runner()
        cls.real_runner = C.Runner
        C.Runner = lambda *a, **k: cls.run_fake
        from quickmoon import bluez as B
        sys.path.insert(0, HERE)
        from test_bluez import objects
        cls.bus = FakeBus(objects())
        cls.real_connect = B.connect_system
        B.connect_system = lambda Gio, GLib: cls.bus
        cls.A = A
        from quickmoon import proto as P
        cls.real_notify = P.sd_notify
        P.sd_notify = lambda msg, environ=None: NOTIFIED.append((msg, not GI_CALLS, not INSTANCES))
        cls.env_before = {k: os.environ.get(k) for k in A.NO_PORTAL_ENV}
        INSTANCES.clear()
        import io
        cls.real_stderr, sys.stderr = sys.stderr, io.StringIO()
        try:
            A.main()
        finally:
            cls.stderr_text, sys.stderr = sys.stderr.getvalue(), cls.real_stderr
        cls.app = INSTANCES[0]
        cls.bus.appeared()                          # bluetoothd is there (Gio calls this from the name watch)

    @classmethod
    def tearDownClass(cls):
        from quickmoon import commands as C
        C.Runner = cls.real_runner                  # other test files use the real one
        from quickmoon import bluez as B
        B.connect_system = cls.real_connect
        from quickmoon import proto as P
        P.sd_notify = cls.real_notify
        for k, v in cls.saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        for name in ("gi", "gi.repository", "cairo"):
            sys.modules.pop(name, None)
        cls.app.sock.close()
        import shutil
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_1_open_panel_reads_everything(self):
        app = self.app
        app.dispatch(("panel", "open"))
        drain(app)
        self.assertTrue(app.panel_open)
        self.assertTrue(app.panel.visible and app.catcher.visible)
        self.assertEqual(app.vol_value.text, "40")
        self.assertEqual(app.bright_value.text, "40")
        self.assertTrue(app.bright_row.visible)
        self.assertIn("on", app.t_wifi.css)
        self.assertEqual(app.t_wifi.sub.text, "Tea House 5G")
        self.assertEqual(app.t_bt.sub.text, "Ink Buds")                  # the connected device
        self.assertTrue(self.bus.subs)                                      # BlueZ + NetworkManager signals
        self.assertEqual(app.t_dark.sub.text, "On")
        self.assertEqual(app.t_dnd.sub.text, "Off")
        self.assertEqual(app.t_game.sub.text, "Off")
        self.assertEqual(app.t_mic.sub.text, "On")
        self.assertEqual(app.battery.text, "Battery 82%")
        self.assertTrue(app.phase_buttons["half"].active)
        self.assertEqual(app.phase_desc.text, "For everyday use")
        app.got_power({"current": "gibbous", "available": ["half", "gibbous"], "held": "the computer is too hot"})
        self.assertEqual(app.phase_desc.text, "For games and heavy work. Held back right now: the computer is too hot.")
        self.assertTrue(all(b["gibbous"].active for _c, _d, b in app.phase_sets))
        app.got_power({"current": "half", "available": ["half", "gibbous"], "held": ""})
        self.assertEqual(app.phase_desc.text, "For everyday use")
        shown = texts(app.panel)                        # one plain set of names, here and on the bar
        for name in ("Quiet", "Balanced", "Full speed"):
            self.assertEqual(shown.count(name), 2, name)                    # main page and power page
        for old in ("Crescent", "Half Moon", "Gibbous"):
            self.assertNotIn(old, shown)

    def test_2_controls(self):
        app, run = self.app, self.run_fake
        app.vol_scale.value = 73
        app.on_volume_changed(app.vol_scale)
        app.on_dnd_tile()
        app.on_dark_tile()
        app.on_game_tile()
        app.on_mic_tile()
        app.on_bt_tile()
        app.on_wifi_tile()
        b = app.phase_buttons["gibbous"]
        b.active = True
        app.on_phase(b, "gibbous")
        drain(app)
        for cmd in (("wpctl", "set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", "73%"),
                    ("makoctl", "mode", "-a", "do-not-disturb"), ("gsettings", "set"), ("moonmirror", "game", "on"),
                    ("wpctl", "set-mute", "@DEFAULT_AUDIO_SOURCE@", "toggle"),
                    ("nmcli", "radio", "wifi", "off"), ("moonphase", "gibbous")):
            self.assertTrue(run.ran(*cmd), cmd)
        self.assertEqual(self.bus.methods("Set")[-1][4], ("org.bluez.Adapter1", "Powered", ("b", False)))
        # both power-mode controls (main page and power page) follow one click
        self.assertTrue(all(b["gibbous"].active for _c, _d, b in app.phase_sets))

    def test_3_pages(self):
        app, run = self.app, self.run_fake
        app.go("wifi")
        drain(app)
        self.assertEqual(len(app.rows[app.wifi_list]), 5)
        row = app.wifi_list.children[2]           # Jade:Garden, secured and unknown -> password
        app.on_network_row(app.wifi_list, row)
        drain(app)
        self.assertTrue(app.pending_net)
        app.pw_entry.text = "tea"                 # too short for WPA2: said at once, nothing tried
        app.on_join_password()
        self.assertIn("8 to 63", app.pw_note.text)
        self.assertFalse(run.ran("nmcli", "connection", "add"))
        app.pw_entry.text = "tea house leaves"
        app.on_join_password()
        drain(app)
        self.assertTrue(run.ran("nmcli", "connection", "add"))
        app.go("sound")
        drain(app)
        app.on_output_row(app.out_list, app.out_list.children[1])
        drain(app)
        self.assertTrue(run.ran("wpctl", "set-default", "60"))
        app.go("session")
        lst = app.power_list
        app.on_power_row(lst, lst.children[1])
        self.assertEqual(app.confirm_go.text, "Restart")
        self.assertFalse(run.ran("systemctl", "reboot"))   # not before the confirm
        app.on_power_row(lst, lst.children[4])
        self.assertEqual(app.confirm_go.text, "Log out")
        self.assertFalse(run.ran("hyprctl", "dispatch"))
        app.on_key(None, 800, 0, 0)                          # Escape: back to the main page
        self.assertEqual(app.stack.child_name, "main")

    def test_3b_sections_and_new_pages(self):
        app, run = self.app, self.run_fake
        app.close_panel()
        for section in ("wifi", "bluetooth", "sound", "display", "power", "session", "notifications"):
            app.dispatch(("panel", "open", section))
            drain(app)
            self.assertTrue(app.panel_open)
            self.assertEqual(app.stack.child_name, section)
            app.dispatch(("panel", "toggle", section))             # same part again: closes
            self.assertFalse(app.panel_open)
        app.dispatch(("panel", "toggle", "wifi"))
        app.dispatch(("panel", "toggle", "sound"))                  # another part while open: switches
        self.assertTrue(app.panel_open)
        self.assertEqual(app.stack.child_name, "sound")
        drain(app)
        self.assertEqual([o["id"] for o in app.rows[app.in_list]], [55])
        self.assertEqual(app.mic_value.text, "100")
        app.mic_scale.value = 30
        app.on_mic_volume_changed(app.mic_scale)
        drain(app)
        self.assertTrue(run.ran("wpctl", "set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SOURCE@", "30%"))
        # notifications
        app.go("notifications")
        drain(app)
        self.assertEqual(app.rows[app.note_list][0]["summary"], "Tea is ready")
        app.dnd_switch.active = True
        app.on_dnd_switch(app.dnd_switch, None)
        app.on_dismiss_all()
        drain(app)
        self.assertTrue(run.ran("makoctl", "dismiss", "--all"))
        # display: both brightness sliders move together; the settings button opens Moon Mirror
        app.go("display")
        drain(app)
        scale, value = app.bright_scales[1]
        scale.value = 64
        app.on_brightness_changed(scale)
        self.assertEqual(app.bright_scales[0][0].value, 64)
        app.on_display_settings()
        drain(app)
        self.assertIn(("moonmirror", "open", "colors"), run.spawned)
        self.assertFalse(app.panel_open)

    def test_3c_bluetooth_page_and_pairing(self):
        app, bus = self.app, self.bus
        app.close_panel()
        self.assertEqual(bus.subs, {})                                # nothing subscribed while closed
        app.dispatch(("panel", "open", "bluetooth"))
        names = [d["name"] for d in app.rows[app.bt_list]]
        self.assertEqual(names, ["Ink Buds", "Jade Mouse", "Moon Phone"])
        phone = app.bt_list.children[2]
        app.on_bt_row(app.bt_list, phone)
        self.assertTrue(bus.methods("Pair"))
        answers = []
        bus.handler("RequestConfirmation", (phone and app.rows[app.bt_list][2]["path"], 123456),
                    lambda sig=None, value=None, error=None: answers.append(error))
        self.assertTrue(app.bt_prompt.kw is not None)
        self.assertEqual(app.prompt_code.text, "123456")
        self.assertIn("Moon Phone", app.prompt_title.text)
        app.on_prompt_answer(True)
        self.assertEqual(answers, [None])
        bus.answer("Pair")
        bus.answer("Connect")
        app.on_bt_scan()
        self.assertTrue(bus.methods("StartDiscovery"))
        # a phone asks to pair while the panel is closed: the panel opens at Bluetooth
        app.close_panel()
        bus.handler("RequestAuthorization", (app.rows[app.bt_list][2]["path"],),
                    lambda sig=None, value=None, error=None: answers.append(error))
        self.assertTrue(app.panel_open)
        self.assertEqual(app.stack.child_name, "bluetooth")
        app.close_panel()                                             # closing without an answer says no
        self.assertEqual(answers[-1], "org.bluez.Error.Rejected")

    def test_3c2_bluetooth_list_kept_when_only_signal_changes(self):
        app = self.app
        app.dispatch(("panel", "open", "bluetooth"))
        view = app.state["bt_view"]
        first = app.bt_list.children[0]
        moved = dict(view, devices=[dict(d, rssi=-30) for d in view["devices"]])
        app.got_bt_view(moved)                                        # only signal strength: rows stay
        self.assertIs(app.bt_list.children[0], first)
        changed = dict(view, devices=[dict(d, connected=not d["connected"]) for d in view["devices"]])
        app.got_bt_view(changed)                                      # something shown changed: rebuilt
        self.assertIsNot(app.bt_list.children[0], first)
        app.got_bt_view(view)
        app.close_panel()

    def test_3d_wifi_errors_and_forget(self):
        app, run = self.app, self.run_fake
        app.dispatch(("panel", "open", "wifi"))
        drain(app)
        net = app.rows[app.wifi_list][0]
        app.ask_forget(dict(net, known=True))
        self.assertIn("Forget", app.forget_title.text)
        app.on_forget_confirmed()
        drain(app)
        self.assertTrue(run.ran("nmcli", "connection", "delete", "id", net["ssid"]))
        app.joined(net, "not-found")
        self.assertTrue(app.wifi_error.visible)
        self.assertIn("out of range", app.wifi_error.text)
        app.joined(dict(net, security="WPA2 802.1X"), "needs-login")
        self.assertTrue(app.user_entry.visible)
        app.got_network({"wifi_device": True, "wifi_on": False, "wifi_ssid": None, "wired": False,
                         "wifi_blocked": "hard"})
        self.assertEqual(app.t_wifi.sub.text, "Airplane mode")
        app.close_panel()

    def test_4_osd_and_close(self):
        app = self.app
        app.dispatch(("osd", "volume", "up"))
        app.dispatch(("osd", "caps"))
        drain(app)
        self.assertTrue(app.osd.visible)
        self.assertEqual(app.osd_text.text, "Caps Lock on")
        self.assertFalse(app.osd_bar.visible)
        app.hide_osd()
        self.assertFalse(app.osd.visible)
        app.on_focus(True)                        # the panel had keyboard focus...
        app.on_focus(False)                       # ...then focus moved to a window
        self.assertFalse(app.panel_open)
        self.assertFalse(app.catcher.visible)
        app.dispatch(("panel", "toggle"))
        self.assertTrue(app.panel_open)
        app.dispatch(("panel", "toggle"))
        self.assertFalse(app.panel_open)

    def test_5_theme_reload(self):
        app = self.app
        app.on_file_changed()
        app.on_reload_timer()
        self.assertFalse(app.roles["dark"])

    # ---------------------------------------------------------------- build #12 click-test fixes
    def test_7a_ready_before_the_windows(self):
        """READY goes out as soon as the socket listens, before GTK is even imported (build #13: 52 s from
        start to ready while GTK loaded), so a bar click never waits on GTK; the portal variables are put back
        for children."""
        self.assertEqual(NOTIFIED[0], ("READY=1", True, True))
        self.assertEqual(len(NOTIFIED), 1)
        self.assertTrue(GI_CALLS)
        for k, v in self.env_before.items():
            self.assertEqual(os.environ.get(k), v, k)
        self.assertIsNotNone(self.app.panel)          # built on the first idle (the fake GLib runs it at once)
        panel = self.app.panel
        self.app.ensure_panel()
        self.assertIs(self.app.panel, panel)          # never built twice

    def test_7b_catcher_draws_a_frame(self):
        """A window with nothing to draw never gets a frame and is never mapped: the catcher has a drawing
        area that paints clear, and the theme gives it a (1/255) background."""
        app = self.app
        fill = app.catcher.children[0]
        self.assertEqual(type(fill).__name__, "DrawingArea")
        painted = []

        class Cr:
            def __getattr__(self, n):
                return lambda *a: painted.append(n)
        app.draw_clear(fill, Cr(), 100, 100)
        self.assertIn("paint", painted)
        from quickmoon import theme as T
        css = T.css(T.load())
        self.assertIn("window.yq-catcher { background: rgba(0, 0, 0, 0.004); }", css)
        app.dispatch(("panel", "open"))
        self.assertTrue(app.catcher.visible)
        app.close_panel()
        self.assertFalse(app.catcher.visible)

    def test_7c_bar_icons_toggle_and_switch(self):
        app = self.app
        app.close_panel()
        app.dispatch(("panel", "toggle", "power"))
        self.assertTrue(app.panel_open)
        app.dispatch(("panel", "toggle", "wifi"))                    # another icon: that section
        self.assertTrue(app.panel_open)
        self.assertEqual(app.stack.child_name, "wifi")
        app.dispatch(("panel", "toggle", "wifi"))                    # the same icon again: closed
        self.assertFalse(app.panel_open)
        drain(app)

    def test_7d_wired_only_network_page(self):
        app, run = self.app, self.run_fake
        key = ("nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device")
        saved = run.answers[key]
        try:
            run.answers[key] = (0, "enp0s1:ethernet:connected:Wired connection 1\nlo:loopback:connected:lo\n")
            app.close_panel()
            app.dispatch(("panel", "toggle", "wifi"))
            drain(app)
            self.assertEqual(app.wifi_title.text, "Network")
            self.assertEqual(app.wifi_status.text, "This computer has no Wi-Fi. You're connected by cable.")
            self.assertFalse(app.wifi_switch.visible)
            self.assertFalse(app.wifi_rescan.visible)
            self.assertFalse(app.wifi_scroll.visible)
            app.got_wifi_list([])                                    # a late list must not say "No networks"
            self.assertNotIn("No networks", app.wifi_status.text)
            self.assertEqual(app.t_wifi.title.text, "Network")
            app.got_network({"wifi_device": False, "wifi_on": False, "wifi_ssid": None, "wired": False,
                             "wifi_blocked": None})
            self.assertIn("no network cable", app.wifi_status.text)
        finally:
            run.answers[key] = saved
        app.close_panel()
        app.dispatch(("panel", "open", "wifi"))                      # a Wi-Fi computer: the list is back
        drain(app)
        self.assertEqual(app.wifi_title.text, "Wi-Fi")
        self.assertTrue(app.wifi_switch.visible and app.wifi_scroll.visible)
        self.assertEqual(len(app.rows[app.wifi_list]), 5)
        app.close_panel()

    def test_7g_wifi_page_states(self):
        """Each Wi-Fi state in the real page: its own words, and only controls that can do something."""
        app, run = self.app, self.run_fake
        from quickmoon import commands as C
        radio = ("nmcli", "-t", "-f", "WIFI", "radio")
        scan = ("nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY")
        saved_rf, saved_radio, saved_scan = C.rfkill_state, run.answers[radio], run.answers[scan]
        reads = []

        def page():
            return {"note": app.wifi_status.text, "switch": app.wifi_switch.visible, "on": app.wifi_switch.active,
                    "again": app.wifi_again.visible, "spinner": app.wifi_spinner.visible,
                    "list": app.wifi_scroll.visible, "rescan": app.wifi_rescan.visible}

        def rf(block):
            def read(kind="wlan", sys_root=""):
                reads.append(kind)
                return {"soft": block == "soft", "hard": block == "hard"}
            return read
        try:
            # hard block (airplane key): read once from rfkill on opening, words, no switch
            C.rfkill_state = rf("hard")
            app.close_panel()
            app.dispatch(("panel", "open", "wifi"))
            drain(app)
            self.assertIn("wlan", reads)
            p = page()
            self.assertTrue(p["note"].startswith("Airplane mode is on. Press the airplane key"))
            self.assertFalse(p["switch"] or p["again"] or p["spinner"] or p["list"] or p["rescan"])
            n_reads = len(reads)
            drain(app)
            self.assertEqual(len(reads), n_reads)                       # read on open, not polled
            app.on_wifi_tile()                                          # the tile cannot help either
            self.assertFalse(run.ran("nmcli", "radio", "wifi", "on"))
            # soft block: same words, the switch is offered and lifts it
            C.rfkill_state = rf("soft")
            app.close_panel()
            app.dispatch(("panel", "open", "wifi"))
            drain(app)
            p = page()
            self.assertTrue(p["note"].startswith("Airplane mode is on."))
            self.assertTrue(p["switch"])
            self.assertFalse(p["on"])
            # Wi-Fi off
            C.rfkill_state = rf(None)
            run.answers[radio] = (0, "disabled\n")
            app.close_panel()
            app.dispatch(("panel", "open", "wifi"))
            drain(app)
            p = page()
            self.assertEqual(p["note"], "Wi-Fi is off. Turn it on to see networks.")
            self.assertTrue(p["switch"])
            self.assertFalse(p["on"] or p["list"] or p["again"] or p["spinner"])
            # the Wi-Fi switch's own soft block (Wi-Fi radio only, Bluetooth free) is "off", not airplane mode
            C.rfkill_state = lambda kind="wlan", sys_root="": {"soft": kind == "wlan", "hard": False}
            app.close_panel()
            app.dispatch(("panel", "open", "wifi"))
            drain(app)
            p = page()
            self.assertEqual(p["note"], "Wi-Fi is off. Turn it on to see networks.")
            self.assertTrue(p["switch"])
            self.assertEqual(app.t_wifi.sub.text, "Off")                 # the tile too
            C.rfkill_state = rf(None)
            # searching: spinner and words until the scan answers
            run.answers[radio] = (0, "enabled\n")
            app.got_network(dict(app.state["network"], wifi_on=True))
            self.assertEqual(app.wifi_search, "searching")
            p = page()
            self.assertEqual(p["note"], "Looking for networks...")
            self.assertTrue(p["spinner"] and p["switch"] and p["on"])
            drain(app)
            self.assertFalse(app.wifi_spinner.visible)                  # stopped once the scan answered
            # connected: the network in use on top, with a tick
            rows = app.rows[app.wifi_list]
            self.assertEqual(rows[0]["ssid"], "Tea House 5G")
            self.assertTrue(rows[0]["active"])
            self.assertTrue(page()["list"])
            self.assertEqual(app.wifi_status.text, "")
            # none in range: words and a "Search again" button that looks again
            run.answers[scan] = (0, "")
            app.on_wifi_rescan()
            drain(app)
            p = page()
            self.assertEqual(p["note"], "No Wi-Fi networks in range.")
            self.assertTrue(p["again"])
            self.assertFalse(p["list"] or p["spinner"])
            run.answers[scan] = saved_scan
            app.on_wifi_rescan()
            drain(app)
            self.assertEqual(len(app.rows[app.wifi_list]), 5)
            self.assertFalse(app.wifi_again.visible)
        finally:
            C.rfkill_state = saved_rf
            run.answers[radio] = saved_radio
            run.answers[scan] = saved_scan
        app.close_panel()

    def test_7e_no_bluetooth_adapter(self):
        app = self.app
        app.dispatch(("panel", "open", "bluetooth"))
        real = app.state["bt_view"]
        from quickmoon import commands as C
        saved = C.bluetooth_hardware
        try:
            C.bluetooth_hardware = lambda sys_root="": False
            app.got_bt_view({"adapter": None, "devices": [], "busy": {}, "message": "", "present": False})
            self.assertEqual(app.bt_status.text, "This computer has no Bluetooth.")
            self.assertFalse(app.bt_switch.visible)                  # nothing to switch: no dead switch
            self.assertFalse(app.bt_scan.visible)
            self.assertEqual(app.t_bt.sub.text, "Not built in")
            C.bluetooth_hardware = lambda sys_root="": True
            app.got_bt_view({"adapter": None, "devices": [], "busy": {}, "message": "", "present": False})
            self.assertIn("starting", app.bt_status.text)
        finally:
            C.bluetooth_hardware = saved
        app.got_bt_view(real)
        self.assertTrue(app.bt_switch.visible)
        app.close_panel()

    def test_7f_sound_friendly_names_and_no_microphone(self):
        app = self.app
        app.dispatch(("panel", "open", "sound"))
        drain(app)
        self.assertEqual([o["name"] for o in app.rows[app.out_list]], ["Built-in speakers", "Screen speakers 1"])
        self.assertEqual([o["name"] for o in app.rows[app.in_list]], ["Built-in microphone"])
        self.assertTrue(app.mic_row.visible)
        app.got_sound_devices({"sinks": [{"id": 30, "name": "Dummy Output", "default": True, "volume": 100}],
                               "sources": []})
        self.assertEqual(app.rows[app.out_list], [None])
        self.assertEqual(app.out_list.children[0].kw.get("label"), "No speakers found")
        self.assertFalse(app.mic_row.visible)
        self.assertEqual(app.in_list.children[0].kw.get("label"), "No microphone found")
        app.close_panel()

    def test_7h_back_only_with_a_page_to_go_back_to(self):
        """Build #13, picture 07: the bar opened the network page straight away and it still showed "<"."""
        app = self.app
        app.close_panel()
        self.assertEqual(len(app.back_buttons), 7)                   # one per page except the main page
        app.dispatch(("panel", "toggle", "wifi"))                    # straight from the bar
        self.assertEqual(app.stack.child_name, "wifi")
        self.assertFalse(any(b.visible for b in app.back_buttons))
        app.dispatch(("panel", "toggle", "sound"))                   # another bar icon: still nothing before
        self.assertFalse(any(b.visible for b in app.back_buttons))
        app.on_key(None, 800, 0, 0)                                  # Escape with no "<": closes
        self.assertFalse(app.panel_open)
        app.dispatch(("panel", "open"))                              # the main page first...
        self.assertFalse(any(b.visible for b in app.back_buttons))
        app.go("bluetooth")                                          # ...then a page: "<" goes back to it
        self.assertTrue(all(b.visible for b in app.back_buttons))
        app.on_key(None, 800, 0, 0)                                  # Escape: back to the main page
        self.assertTrue(app.panel_open)
        self.assertEqual(app.stack.child_name, "main")
        app.close_panel()
        app.dispatch(("panel", "open", "display"))                   # a new opening forgets the old way back
        self.assertFalse(any(b.visible for b in app.back_buttons))
        app.close_panel()
        drain(app)

    def test_7i_catcher_covers_the_bar_while_open(self):
        """Build #13, pictures 08, 10, 22: the bar's hover labels sat on the open panel's title. The catcher now
        covers the whole screen, bar included (exclusive zone -1, all four edges, top layer under the overlay
        panel), so the pointer leaves the bar icon; a click there closes the panel. Closed, it is hidden."""
        LS = sys.modules["gi.repository"].Gtk4LayerShell
        calls = []
        for name in ("set_exclusive_zone", "set_layer", "set_anchor", "set_keyboard_mode"):
            setattr(LS, name, lambda *a, name=name: calls.append((name,) + a[1:]))
        try:
            app = self.app
            app.close_panel()
            app.build_catcher()
            self.assertIn(("set_exclusive_zone", -1), calls)
            self.assertNotIn(("set_exclusive_zone", 0), calls)
            self.assertEqual([str(c[1]) for c in calls if c[0] == "set_layer"], ["Gtk4LayerShell.Layer:TOP"])
            anchors = [c for c in calls if c[0] == "set_anchor"]
            self.assertEqual(len(anchors), 4)
            self.assertTrue(all(c[2] is True for c in anchors))
            self.assertEqual([str(c[1]) for c in calls if c[0] == "set_keyboard_mode"],
                             ["Gtk4LayerShell.KeyboardMode:NONE"])
            catcher = app.catcher
            self.assertFalse(catcher.visible)                     # closed: the bar gets every click
            app.dispatch(("panel", "open", "wifi"))
            self.assertTrue(catcher.visible)
            clicks = [c for c in catcher.controllers if "pressed" in c.signals]
            self.assertEqual(len(clicks), 1)
            clicks[0].emit("pressed", 1, 10.0, 5.0)              # a click on it (over the bar too) closes
            self.assertFalse(app.panel_open)
            self.assertFalse(catcher.visible)
            app.dispatch(("panel", "open"))                       # Escape still closes
            app.on_key(None, 800, 0, 0)
            self.assertFalse(app.panel_open)
            self.assertFalse(catcher.visible)
        finally:
            for name in ("set_exclusive_zone", "set_layer", "set_anchor", "set_keyboard_mode"):
                delattr(LS, name)
            drain(self.app)

    def test_7j_start_up_steps_are_logged_in_order(self):
        """One timed line per start-up step, so the next VM test shows which step holds the time."""
        lines = [l for l in self.stderr_text.splitlines() if "start-up:" in l]
        steps = ["socket bound", "READY sent", "layer-shell loaded", "gi: GLib loaded", "gi: GTK loaded",
                 "gi imported", "GTK and Adw init done", "first window built", "panel built", "drawing set up",
                 "panel warmed"]
        got = [l.split("start-up: ", 1)[1] for l in lines]
        self.assertEqual(len(got), len(steps), got)
        for line, step in zip(got, steps):
            self.assertTrue(line.startswith(step), (line, step))
            self.assertRegex(line, r" at \d+\.\d{3} s")
        app = self.app
        app.close_panel()
        import io
        real, sys.stderr = sys.stderr, io.StringIO()
        try:
            app.dispatch(("panel", "open"))
            app.close_panel()
            app.dispatch(("panel", "open"))                       # the second opening writes nothing
            app.close_panel()
            out = sys.stderr.getvalue()
        finally:
            sys.stderr = real
        drain(app)
        # "first panel shown" is written by whichever test opens the panel first, and never again
        self.assertLessEqual(out.count("start-up:"), 2, out)
        self.assertEqual(out.count("start-up:"), out.count("first panel shown") + out.count("first panel command"),
                         out)

    def test_7k_first_show_is_warmed_up_before_the_first_click(self):
        """Build #14, boot 3: panel built 4.4 s before the click, yet 6.7 s from click to panel. GTK's first-show
        work (driver and renderer, layout of every page, fonts, shaders) is now done once right after the build,
        on hidden windows."""
        self.assertNotIn("warm-up", self.stderr_text)            # every warm-up step ran without an error
        self.assertEqual(self.app.warm_left, [])
        for pair in (("Gtk.Window", "realize"), ("Gtk.Window", "get_child"), ("Gtk.W", "measure"), ("Gtk.Window", "get_renderer"),
                     ("Gtk.Snapshot", "append_layout"), ("Gtk.Snapshot", "append_cairo"),
                     ("Gtk.Snapshot", "push_rounded_clip"), ("Gtk.IconTheme", "get_for_display")):
            self.assertIn(pair, USED)
        app = self.app
        saved = app.warm_left, app.shown_once
        try:                                                     # nothing is done again once it was shown
            app.shown_once, app.warm_left = True, [self.fail]
            app.on_warm()
            self.assertEqual(app.warm_left, [])
        finally:
            app.warm_left, app.shown_once = saved

    def test_7l_click_before_warm_up_tells_the_person(self):
        """A click after GTK is up but before the first show is ready says "Quick settings is starting" (the
        early thread only covers the time before GTK)."""
        app = self.app
        saved = app.warm_left, app.shown_once, app.told_starting
        try:
            app.close_panel()
            drain(app)
            before = len(self.run_fake.ran("notify-send"))
            app.warm_left, app.shown_once, app.told_starting = None, False, False
            app.dispatch(("panel", "toggle"))
            drain(app)
            sent = self.run_fake.ran("notify-send")[before:]
            self.assertEqual(len(sent), 1)
            self.assertIn("Quick settings is starting", sent[0])
            app.close_panel()
            app.dispatch(("panel", "toggle"))                    # only once
            drain(app)
            self.assertEqual(len(self.run_fake.ran("notify-send")), before + 1)
            app.close_panel()
            app.warm_left, app.shown_once, app.told_starting = [], False, False
            app.dispatch(("panel", "toggle"))                    # warmed up: no notice, it opens at once
            drain(app)
            self.assertEqual(len(self.run_fake.ran("notify-send")), before + 1)
        finally:
            app.close_panel()
            app.warm_left, app.shown_once, app.told_starting = saved
            drain(app)

    def test_7m_panel_surface_is_the_sheet(self):
        """Build #14, pictures 42-45: a square dark box round the panel (its 32 px CSS shadow cut off by the
        surface edge in the 12/24 px see-through margin). The gap is now the layer margin; no CSS margin or
        outer shadow on the sheet."""
        LS = sys.modules["gi.repository"].Gtk4LayerShell
        calls = []
        LS.set_margin = lambda win, edge, px: calls.append((str(edge), px))
        try:
            self.app.place_panel()
        finally:
            del LS.set_margin
        self.assertIn(("Gtk4LayerShell.Edge:TOP", 8), calls)
        self.assertIn(("Gtk4LayerShell.Edge:RIGHT", 12), calls)
        self.assertIn(("Gtk4LayerShell.Edge:LEFT", 0), calls)
        self.assertIn(("Gtk4LayerShell.Edge:BOTTOM", 0), calls)

    def test_7n_first_open_survives_a_focused_widget_hidden(self):
        """Build #16: the first bar click after boot opened the panel and it closed by itself within 2 s; every
        later click worked. GTK gave the first show's focus to the Wi-Fi switch; the network answer (cable only)
        came after the panel had the keyboard and hid the switch; GTK then sent the focus controller "leave"
        although the panel still had the keyboard, and that closed it. Only a real loss of the keyboard closes."""
        app = self.app
        focus = [c for c in app.panel.controllers if "leave" in c.signals]
        self.assertEqual(len(focus), 1)
        focus = focus[0]
        try:
            app.close_panel()
            drain(app)
            app.dispatch(("panel", "toggle", "wifi"))         # the first click, network not known yet
            self.assertTrue(app.panel_open)
            app.panel.is_active = lambda: True                # Hyprland gave the mapped panel the keyboard
            focus.emit("enter")
            app.panel.emit("notify::is-active", None)
            self.assertTrue(app.was_active)
            focus.emit("leave")                               # the focused switch was hidden; keyboard stays
            drain(app)
            self.assertTrue(app.panel_open)
            self.assertTrue(app.panel.visible and app.catcher.visible)
            app.panel.is_active = lambda: False               # a click on a window: the keyboard went there
            focus.emit("leave")
            self.assertFalse(app.panel_open)
            app.panel.emit("notify::is-active", None)         # the second signal for the same loss: no harm
            self.assertFalse(app.panel_open)
            app.dispatch(("panel", "toggle", "wifi"))         # opens again, and is-active alone also closes it
            app.panel.is_active = lambda: True
            app.panel.emit("notify::is-active", None)
            app.panel.is_active = lambda: False
            app.panel.emit("notify::is-active", None)
            self.assertFalse(app.panel_open)
        finally:
            app.panel.__dict__.pop("is_active", None)
            app.close_panel()
            drain(app)

    # ---------------------------------------------------------------- the screen check of 22 Dec 2026
    def page(self, name):
        kids = self.app.stack.children
        order = ("main", "wifi", "bluetooth", "sound", "display", "power", "session", "notifications")
        self.assertEqual(len(kids), len(order))
        return kids[order.index(name)]

    def open(self, *section):
        self.app.close_panel()
        self.app.dispatch(("panel", "open") + section)
        drain(self.app)

    def test_8a_volume_first_on_the_sound_page_and_in_step(self):
        app, run = self.app, self.run_fake
        self.open("sound")
        first = self.page("sound").children[1]              # straight under the title
        scale, value, _icon, mute = app.vol_sets[1]
        self.assertTrue({scale, value, mute} <= set(walk(first)))
        self.assertEqual((scale.value, value.text, mute.tip), (40, "40", "Mute"))
        scale.value = 61                                    # a drag on this page moves the main page's too
        app.on_volume_changed(scale)
        self.assertEqual((app.vol_scale.value, app.vol_value.text), (61, "61"))
        app.vol_scale.value = 22
        app.on_volume_changed(app.vol_scale)
        self.assertEqual((scale.value, value.text), (22, "22"))
        drain(app)
        self.assertTrue(run.ran("wpctl", "set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", "22%"))
        app.got_volume((30, True))                          # a volume key, or the mute button of either page
        for s, v, _i, m in app.vol_sets:
            self.assertEqual((s.value, v.text, "muted" in s.css, m.tip), (30, "30", True, "Turn the sound on"))
        before = len(run.ran("wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"))
        mute.emit("clicked")
        drain(app)
        self.assertEqual(len(run.ran("wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle")), before + 1)
        app.close_panel()

    def test_8b_no_sound_service_and_no_speakers_are_told_apart(self):
        app, run = self.app, self.run_fake
        keys = [("wpctl", "status"), ("wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@")]
        saved = [run.answers[k] for k in keys]
        try:
            run.answers[keys[0]] = (0, "Audio\n ├─ Sinks:\n │  *   30. Dummy Output   [vol: 1.00]\n │\n")
            run.answers[keys[1]] = (0, "Volume: 1.00\n")
            self.open("sound")
            self.assertEqual(texts(app.out_list), ["No speakers found"])
            for scale, value, _icon, mute in app.vol_sets:  # the stand-in's 100 is not shown as a level
                self.assertEqual((scale.sensitive, mute.sensitive, scale.value, value.text), (False, False, 0, ""))
                self.assertEqual(scale.tip, "No speakers found")
            self.assertTrue(app.vol_row.sensitive)          # its arrow to the sound page still works
            run.answers[keys[0]] = run.answers[keys[1]] = (1, "")
            self.open("sound")
            shown = texts(self.page("sound"))
            self.assertEqual(shown.count("Sound is not answering right now"), 1)
            self.assertNotIn("No speakers found", shown)
            self.assertFalse(app.in_scroll.visible or app.in_title.visible)
            self.assertFalse(app.vol_scale.sensitive)
        finally:
            for k, v in zip(keys, saved):
                run.answers[k] = v
        self.open("sound")
        self.assertTrue(app.vol_scale.sensitive and app.in_scroll.visible)
        self.assertEqual(app.vol_value.text, "40")
        app.close_panel()

    def test_8c_open_without_a_section_shows_the_main_panel(self):
        app = self.app
        for how in ("open", "toggle"):                      # `toggle` is what the bar's button and SUPER + S send
            self.open("sound")
            app.dispatch(("panel", how))
            self.assertTrue(app.panel_open)
            self.assertEqual(app.stack.child_name, "main")
            self.assertFalse(any(b.visible for b in app.back_buttons))
        app.go("wifi")                                      # reached from the main panel: the same key closes, as before
        app.dispatch(("panel", "toggle"))
        self.assertFalse(app.panel_open)
        drain(app)

    def test_8d_the_appearance_button_promises_what_opens(self):
        button = [w for w in walk(self.page("display")) if type(w).__name__ == "Button" and w.children
                  and texts(w)][-1]
        self.assertEqual(texts(button), ["Text size and colours"])
        for word in ("screens", "night light", "display"):
            self.assertNotIn(word, button.tip.lower())

    def test_8e_notices_show_the_message_and_clear_only_when_there_is_something(self):
        app, run = self.app, self.run_fake
        long = "The kettle has reached 85 degrees and the green tea is ready to be poured into the small cups"
        item = '{"id": %d, "app_name": "Tea Timer", "summary": "Note %d", "body": "%s", "urgency": 1}'
        saved = {k: v for k, v in run.answers.items() if k[0] == "makoctl"}
        try:
            run.answers[("makoctl", "history", "-j")] = (0, "[%s]" % ", ".join(item % (i, i, long)
                                                                               for i in range(20, 0, -1)))
            run.answers[("makoctl", "list", "-j")] = (0, "[]")
            self.open("notifications")
            self.assertEqual(len(app.rows[app.note_list]), 20, "everything that was kept, not the first eight")
            body = [w for w in walk(app.note_list.children[0]) if w.text == long]
            self.assertEqual(len(body), 1)
            self.assertTrue(body[0].wrap and not body[0].ellipsize, "the whole message, on more lines")
            self.assertIn("Tea Timer", texts(app.note_list.children[0]))
            self.assertFalse(app.clear_row.visible, "nothing on the screen: nothing to clear")
            run.answers[("makoctl", "list", "-j")] = (0, "[%s]" % (item % (21, 21, "new")))
            app.on_note_signal()                            # one came; the throttled read shows it
            app.on_notes_settled()
            drain(app)
            self.assertTrue(app.clear_row.visible)
            self.assertEqual(app.rows[app.note_list][0]["summary"], "Note 21")

            def dismiss(_argv, _stdin):
                run.answers[("makoctl", "list", "-j")] = (0, "[]")
                run.answers[("makoctl", "history", "-j")] = (0, "[%s]" % (item % (21, 21, "new")))
                return (0, "")
            run.answers[("makoctl", "dismiss", "--all")] = dismiss
            app.on_dismiss_all()
            drain(app)
            self.assertFalse(app.clear_row.visible)
            self.assertEqual([n["summary"] for n in app.rows[app.note_list]], ["Note 21"], "both lists read again")
        finally:
            for k in [k for k in run.answers if k[0] == "makoctl"]:
                del run.answers[k]
            run.answers.update(saved)
            app.close_panel()
            drain(app)

    def test_8f_notice_signals_only_while_open(self):
        app, bus = self.app, FakeBus()
        app.close_panel()
        self.assertIsNotNone(app.notebus, "connected at start-up")
        saved, app.notebus = app.notebus, bus
        try:
            app.dispatch(("panel", "open"))
            self.assertEqual([s for s, _cb in bus.subs.values()], ["org.freedesktop.Notifications"])
            list(bus.subs.values())[0][1]()
            self.assertTrue(app.note_timer)
            app.close_panel()
            self.assertEqual((bus.subs, app.note_timer, app.note_watch), ({}, 0, None))
        finally:
            app.notebus = saved
            drain(app)

    def test_8g_game_mode_and_do_not_disturb(self):
        app, run = self.app, self.run_fake
        saved = run.answers[("makoctl", "mode")]
        try:
            run.answers[("makoctl", "mode")] = (0, "default\nyutu-game\n")
            self.open("notifications")
            self.assertEqual(app.t_dnd.sub.text, "On while game mode is on")
            self.assertNotIn("on", app.t_dnd.css, "lit only for the person's own switch, which a press turns on")
            self.assertIn("On while game mode is on", app.dnd_note.text)
            self.assertFalse(app.dnd_switch.active, "the person's own switch is still off")
            before = len(run.ran("makoctl", "mode", "-a"))
            app.on_dnd_tile()                               # a press sets the person's own switch
            self.assertEqual(app.t_dnd.sub.text, "On")
            self.assertIn("on", app.t_dnd.css)
            drain(app)
            self.assertEqual(len(run.ran("makoctl", "mode", "-a")), before + 1)
            run.answers[("makoctl", "mode")] = (0, "default\n")
            self.open("notifications")
            self.assertEqual((app.t_dnd.sub.text, app.dnd_note.text), ("Off", self.A.DND_WORDS))
        finally:
            run.answers[("makoctl", "mode")] = saved
            app.close_panel()
            drain(app)

    def test_8h_power_and_session_pages(self):
        app = self.app
        rows = ["Shut down", "Restart", "Sleep", "Lock", "Log out"]
        self.assertEqual(texts(app.power_list), rows)
        self.assertIn(app.power_list, list(walk(self.page("session"))))
        self.assertFalse(set(rows) & set(texts(self.page("power"))))
        self.assertIn("Power mode", texts(self.page("power")))
        self.open()                                         # the main panel's power button still leads to every row
        button = [w for w in walk(self.page("main")) if (w.tip or "").startswith("Power options")]
        self.assertEqual(len(button), 1)
        button[0].emit("clicked")
        self.assertEqual(app.stack.child_name, "session")
        app.on_power_row(app.power_list, app.power_list.children[0])
        self.assertTrue(app.confirm.revealed)
        app.go_main()
        self.assertFalse(app.confirm.revealed, "no question left open behind the main panel")
        app.close_panel()

    def test_8i_bluetooth_forget_asks_and_disconnect_has_a_name(self):
        app, bus = self.app, self.bus
        self.open("bluetooth")
        row = app.bt_list.children[0]                       # Ink Buds, connected
        app.on_bt_row(app.bt_list, row)
        self.assertFalse(bus.methods("Disconnect"), "a click on the row cuts nothing off")
        off = [w for w in walk(row) if type(w).__name__ == "Button" and w.kw.get("label") == "Disconnect"]
        self.assertEqual(len(off), 1)
        off[0].emit("clicked")
        self.assertEqual(len(bus.methods("Disconnect")), 1)
        bus.answer("Disconnect")
        forget = [w for w in walk(app.bt_list.children[1]) if w.tip == "Forget Jade Mouse" and w.signals]
        before = len(bus.methods("RemoveDevice"))
        forget[0].emit("clicked")
        self.assertEqual(len(bus.methods("RemoveDevice")), before, "asks first")
        self.assertTrue(app.bt_forget.revealed)
        self.assertEqual(app.bt_forget_title.text, "Forget Jade Mouse?")
        app.hide_bt_forget()
        app.on_bt_forget_confirmed()                        # after Cancel there is nothing to forget
        self.assertEqual(len(bus.methods("RemoveDevice")), before)
        forget[0].emit("clicked")
        app.on_bt_forget_confirmed()
        self.assertFalse(app.bt_forget.revealed)
        self.assertEqual(len(bus.methods("RemoveDevice")), before + 1)
        bus.answer("RemoveDevice")
        app.close_panel()

    def test_8j_internet_and_sign_in(self):
        app, run = self.app, self.run_fake
        key, uri = ("nmcli", "networking", "connectivity"), ("busctl",)
        run.installed.add("xdg-open")
        try:
            for word, sub in (("full", "Tea House 5G"), ("unknown", "Tea House 5G"),
                              ("limited", "Connected, no internet"), ("none", "Connected, no internet"),
                              ("portal", "Sign in needed")):
                run.answers[key] = (0, word + "\n")
                self.open("wifi")
                self.assertEqual(app.t_wifi.sub.text, sub, word)
                line = "Connected" if word in ("full", "unknown") else sub
                self.assertIn(line, texts(app.wifi_list.children[0]), word)
                self.assertEqual(app.wifi_sign_in.visible, word == "portal", word)
            self.assertFalse(run.ran("nmcli", "networking", "connectivity", "check"), "the stored value only")
            run.answers[uri] = (1, "")                      # no address known: said, and the panel stays
            app.on_sign_in()
            drain(app)
            self.assertTrue(app.panel_open and app.wifi_error.visible)
            run.answers[uri] = (0, 's "http://check.example/now"\n')
            app.on_sign_in()
            drain(app)
            self.assertEqual(run.spawned[-1], ("xdg-open", "http://check.example/now"))
            self.assertFalse(app.panel_open)
        finally:
            run.installed.discard("xdg-open")
            run.answers.pop(key, None)
            run.answers.pop(uri, None)
        self.open("wifi")
        self.assertFalse(app.wifi_sign_in.visible)
        app.close_panel()

    def test_8k_cable_and_a_silent_network_service(self):
        app, run = self.app, self.run_fake
        dev, radio = ("nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device"), ("nmcli", "-t", "-f", "WIFI", "radio")
        saved = run.answers[dev], run.answers[radio]
        try:
            run.answers[dev] = (0, "wlan0:wifi:disconnected:\nenp3s0:ethernet:connected:Wired connection 1\n")
            self.open()
            self.assertEqual(app.t_wifi.sub.text, "Using cable")
            run.answers[radio] = (1, "")                    # on or off: no answer, so neither is claimed
            self.open("wifi")
            self.assertEqual(app.t_wifi.sub.text, "Not answering")
            self.assertEqual(app.wifi_status.text, self.A.WIFI_FAILED_WORDS)
            self.assertTrue(app.wifi_again.visible)
            self.assertFalse(app.wifi_switch.visible)
            run.answers[dev] = (1, "")                      # the whole service is silent
            self.open("wifi")
            self.assertEqual(app.wifi_status.text, self.A.WIFI_FAILED_WORDS)
            self.assertTrue(app.t_wifi.more.visible and app.wifi_again.visible)
            run.answers[dev], run.answers[radio] = saved
            app.on_wifi_rescan()                            # it answers again: "Search again" brings the list
            drain(app)
            self.assertEqual(len(app.rows[app.wifi_list]), 5)
        finally:
            run.answers[dev], run.answers[radio] = saved
            app.close_panel()
            drain(app)

    def test_8l_the_network_in_use_is_never_made_up(self):
        app, run = self.app, self.run_fake
        scan = ("nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY")
        saved = run.answers[scan]
        try:
            self.open("wifi")
            run.answers[scan] = (0, " :Library Free:55:\n")         # this search misses the one in use
            app.on_wifi_rescan()
            drain(app)
            top = app.rows[app.wifi_list][0]
            self.assertEqual((top["ssid"], top["signal"], top["secure"], top["active"]),
                             ("Tea House 5G", 82, True, True))      # as last really read
            app.wifi_nets = []
            run.answers[scan] = (0, "")
            app.on_wifi_rescan()
            drain(app)
            top = app.rows[app.wifi_list][0]
            self.assertEqual((top["ssid"], top["signal"], top["secure"]), ("Tea House 5G", None, None))
        finally:
            run.answers[scan] = saved
            app.close_panel()
            drain(app)

    def test_8m_no_text_widens_the_panel(self):
        """The airplane sentence, 32-letter names and long devices: every page asks for no more than the panel has,
        and what can be cut has its whole name as a tooltip."""
        app, name = self.app, "Pavilion-of-the-Jade-Rabbit-2026"
        self.assertEqual(len(name), 32)
        real_view = app.state.get("bt_view")
        self.open("wifi")
        net = {"wifi_device": True, "wifi_on": True, "wifi_ssid": name, "wired": False, "wifi_blocked": None}
        try:
            app.got_network(net)
            app.got_wifi_list([{"ssid": name, "signal": 50, "active": True, "security": "WPA2", "secure": True,
                                "known": True}])
            self.assertEqual(app.wifi_list.children[0].tip, name)
            app.ask_forget({"ssid": name})
            app.show_password({"ssid": name}, True, "This is a work or school network. Use the name and password "
                                                    "you were given.")
            app.joined({"ssid": name}, "timeout")
            app.got_sound_devices({"sinks": [{"id": 1, "name": name, "default": True, "volume": 5}],
                                   "sources": [{"id": 2, "name": name, "default": True, "volume": 5}]})
            self.assertEqual((app.out_list.children[0].tip, app.in_list.children[0].tip), (name, name))
            device = {"path": "/x", "name": name, "kind": "phone", "paired": True, "connected": True, "battery": 100}
            app.got_bt_view({"adapter": {"powered": True, "discovering": False}, "devices": [device],
                             "message": "%s did not answer. Make sure it is switched on and close by." % name})
            self.assertEqual(app.bt_list.children[0].tip, name)
            app.ask_bt_forget(device)
            app.got_notes({"notes": [{"app": name, "summary": name * 2, "body": name * 9}], "on_screen": 1})
            app.got_notice_state({"dnd": False, "game": True})
            for blocked in (None, "hard"):
                app.got_network(dict(net, wifi_blocked=blocked, wifi_on=blocked is None))
                if blocked:
                    self.assertTrue(app.wifi_status.text.startswith("Airplane mode is on."))
                for page in app.stack.children:
                    self.assertLessEqual(natural_width(page) + 34, self.A.PANEL_WIDTH, texts(page)[:3])
            for w in walk(app.panel):
                if type(w).__name__ == "Label" and (w.wrap or w.ellipsize):
                    self.assertTrue(w.max_chars, w.text)
            for w in (app.t_wifi.sub, app.wifi_status, app.wifi_error, app.pw_label, app.forget_title, app.bt_error,
                      app.bt_status, app.bt_forget_title, app.prompt_title, app.phase_desc):
                self.assertTrue(w.wrap, w.text)
        finally:
            app.close_panel()
            if real_view is not None:
                app.got_bt_view(real_view)
            app.state.pop("network", None)
            app.wifi_nets = []
            drain(app)

    def test_8n_dark_style_goes_through_the_look(self):
        app, run = self.app, self.run_fake
        show = ("moonmirror", "show", "appearance.mode")
        try:
            run.answers[show] = (0, '"dark"\n')
            self.open()
            self.assertEqual(app.t_dark.sub.text, "On")
            app.on_dark_tile()
            drain(app)
            self.assertTrue(run.ran("moonmirror", "set", "appearance.mode", "light"))
        finally:
            run.answers.pop(show, None)
            app.close_panel()
            drain(app)

    def test_6_icon_draws(self):
        class Cr:
            def __getattr__(self, n):
                return lambda *a: None
        icon = self.app.vol_icon
        icon.draw(icon, Cr(), 20, 20)


if __name__ == "__main__":
    if "--api" in sys.argv:
        sys.argv.remove("--api")
        unittest.main(exit=False, argv=[sys.argv[0]])
        for ns_cls, attr in sorted(USED):
            print("%s %s" % (ns_cls, attr))
    else:
        unittest.main()
