"""The status strip (design 3.1, 6.5, 10.1). No toolkit: a stand-in records what the strip does with its widgets.
Run: python3 -m unittest discover -s desktop/moon-terrace/tests -p "test_status.py"
     python3 desktop/moon-terrace/tests/test_status.py --api     prints every toolkit call the strip makes, to be
                                                                 compared with the real toolkit on a Yutu machine
"""

import os
import sys
import time
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "..", "..", ".."))
for _p in (os.path.join(HERE, "..", "lib"), os.path.join(REPO, "desktop", "quick-moon", "lib"),
           os.path.join(REPO, "desktop", "full-moon", "system", "usr", "local", "lib", "yutu-pad"),
           os.path.join(REPO, "desktop", "full-moon", "system", "usr", "local", "lib", "yutu-dock")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from moonterrace import layout as L  # noqa: E402
from moonterrace import model as M  # noqa: E402
from moonterrace import status as S  # noqa: E402
from quickmoon import icons as I  # noqa: E402

USED = set()                    # "Gtk.Class.method" of everything asked of the toolkit


# ---------------------------------------------------------------- a stand-in toolkit (test_sheets_plan.py uses it too)

class _Enum(object):
    def __init__(self, name):
        self._name = name

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        USED.add("%s.%s" % (self._name, name))
        return "%s.%s" % (self._name, name)


class Widget(object):
    """Remembers what the tests read back; every other call is noted in USED and does nothing."""
    base = "Widget"

    def __init__(self, **kw):
        for k in kw:
            USED.add("%s:%s" % (self.base, k))
        self.kw = kw
        self.css = set()
        self.children = []
        self.controllers = []
        self.signals = {}
        self.visible = True
        self.text = kw.get("label", "")
        self.tooltip = None
        self.name = None                             # what a screen reader calls it
        self.size = None
        self.reveal = self.revealed = False
        self.duration = None
        self.draws = 0
        self.paintable = None

    def _note(self, name):
        USED.add("%s.%s" % (self.base, name))

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        self._note(name)
        return lambda *a, **k: None

    def add_css_class(self, c):
        self._note("add_css_class")
        self.css.add(c)

    def remove_css_class(self, c):
        self._note("remove_css_class")
        self.css.discard(c)

    def _child(self, name, w):
        self._note(name)
        self.children.append(w)

    def append(self, w):
        self._child("append", w)

    def set_child(self, w):
        self._child("set_child", w)

    def set_start_widget(self, w):
        self._child("set_start_widget", w)

    def set_end_widget(self, w):
        self._child("set_end_widget", w)

    def attach(self, w, *_place):
        self._child("attach", w)

    def add_overlay(self, w):
        self._child("add_overlay", w)

    def remove_overlay(self, w):
        self._note("remove_overlay")
        self.children.remove(w)

    def add_controller(self, c):
        self._note("add_controller")
        self.controllers.append(c)

    def connect(self, signal, fn):
        self._note("connect::" + signal)
        self.signals[signal] = fn

    def set_visible(self, on):
        self._note("set_visible")
        self.visible = on
        if not on:
            self.revealed = self.reveal

    def set_text(self, text):
        self._note("set_text")
        self.text = text

    def set_markup(self, text):
        self._note("set_markup")
        self.text = text

    def update_property(self, props, values):
        self._note("update_property")
        for prop, value in zip(props, values):
            if prop == toolkit_label():
                self.name = value

    def set_tooltip_text(self, text):
        self._note("set_tooltip_text")
        self.tooltip = text

    def set_size_request(self, w, h):
        self._note("set_size_request")
        self.size = (w, h)

    def set_button(self, n):
        self._note("set_button")
        self.button = n

    def queue_draw(self):
        self._note("queue_draw")
        self.draws += 1

    def set_from_gicon(self, icon):
        self._note("set_from_gicon")
        self.gicon = icon

    def set_paintable(self, p):
        self._note("set_paintable")
        self.paintable = p

    # a revealer: with a duration it is under way until settle()
    def set_transition_duration(self, ms):
        self._note("set_transition_duration")
        self.duration = ms

    def set_reveal_child(self, on):
        self._note("set_reveal_child")
        self.reveal = on
        if not self.duration:
            self.settle()

    def settle(self):
        if self.revealed != self.reveal:
            self.revealed = self.reveal
            fn = self.signals.get("notify::child-revealed")
            if fn:
                fn(self, None)

    def get_reveal_child(self):
        self._note("get_reveal_child")
        return self.reveal

    def get_child_revealed(self):
        self._note("get_child_revealed")
        return self.revealed

    def shown(self):
        """The visible widgets under this one."""
        out = []
        for c in self.children:
            if c.visible:
                out += [c] + c.shown()
        return out


def _class(name):
    return type(name, (Widget,), {"base": name})


class _Scroll(Widget):
    base = "EventControllerScroll"

    @classmethod
    def new(cls, _flags):
        USED.add("EventControllerScroll.new")
        return cls()


class FakeGLib(object):
    def __init__(self):
        self.timers = {}
        self.n = 0

    def timeout_add(self, ms, fn):
        self.n += 1
        self.timers[self.n] = (ms, fn)
        return self.n

    def source_remove(self, n):
        del self.timers[n]                      # removing one twice is a fault, as in the real library

    def fire(self):
        for n, (_ms, fn) in list(self.timers.items()):
            if not fn():
                self.timers.pop(n, None)


def toolkit_label():
    return _Enum("AccessibleProperty").LABEL


HAS_ICON = set()                            # the names the stand-in's icon theme knows


def toolkit():
    Gtk = types.SimpleNamespace()
    for name in ("Box", "CenterBox", "Overlay", "Grid", "Label", "DrawingArea", "Picture", "Image", "Revealer",
                 "GestureClick", "EventControllerMotion"):
        setattr(Gtk, name, _class(name))
    Gtk.EventControllerScroll = _Scroll
    for name in ("Align", "Orientation", "ContentFit", "Overflow", "Justification", "RevealerTransitionType",
                 "EventControllerScrollFlags", "AccessibleRole", "AccessibleProperty"):
        setattr(Gtk, name, _Enum(name))
    Gio = types.SimpleNamespace(
        DBusSignalFlags=_Enum("DBusSignalFlags"), BusType=_Enum("BusType"),
        FileIcon=types.SimpleNamespace(new=lambda f: ("file", f)),
        File=types.SimpleNamespace(new_for_path=lambda p: p),
        ThemedIcon=types.SimpleNamespace(new_from_names=lambda names: ("names", tuple(names))))
    Gtk.IconTheme = types.SimpleNamespace(
        get_for_display=lambda _d: types.SimpleNamespace(has_icon=lambda name: name in HAS_ICON))
    Gdk = types.SimpleNamespace(Display=types.SimpleNamespace(get_default=lambda: None))
    return types.SimpleNamespace(Gtk=Gtk, Gdk=Gdk, Gio=Gio, GLib=FakeGLib(),
                                 Pango=types.SimpleNamespace(EllipsizeMode=_Enum("EllipsizeMode")), LS=None)


class FakeWorker(object):
    """Keeps the jobs; run() does them, as the thread would, and hands the answers over."""

    def __init__(self):
        self.jobs = []

    def submit(self, fn, done=None, key=None):
        self.jobs = [j for j in self.jobs if key is None or j[2] != key] + [(fn, done, key)]

    def keys(self):
        return [k for _f, _d, k in self.jobs]

    def run(self):
        jobs, self.jobs = self.jobs, []
        for fn, done, _key in jobs:
            done(fn())


class FakeBus(object):
    def __init__(self):
        self.subs = {}
        self.n = 0

    def signal_subscribe(self, *args):
        self.n += 1
        self.subs[self.n] = args
        return self.n

    def signal_unsubscribe(self, n):
        del self.subs[n]

    def say(self, sender, changed):
        for args in list(self.subs.values()):
            if args[0] == sender:
                args[-1](self, sender, "/", S.PROPERTIES, S.CHANGED,
                         types.SimpleNamespace(unpack=lambda: (args[4], changed, [])))


WIFI = {"wifi_device": True, "wifi_on": True, "wifi_ssid": "Tea House", "wired": False, "wifi_blocked": None}
BT = {"on": True, "connected": []}
BATT = {"percent": 82, "state": "discharging", "minutes": 190}
NOW = 1766300040.0                          # on a minute


# ---------------------------------------------------------------- pure

class Clock(unittest.TestCase):
    def at(self, h, m):
        return time.mktime((2026, 12, 21, h, m, 5, 0, 0, -1))

    def test_24_hours(self):
        self.assertEqual(S.clock_text(self.at(21, 7)), "21:07")
        self.assertEqual(S.clock_text(self.at(0, 0), True), "00:00")

    def test_am_and_pm(self):
        self.assertEqual(S.clock_text(self.at(21, 7), False), "9:07 PM")
        self.assertEqual(S.clock_text(self.at(0, 5), False), "12:05 AM")
        self.assertEqual(S.clock_text(self.at(12, 5), False), "12:05 PM")

    def test_no_time_is_no_text(self):
        self.assertEqual(S.clock_text(None), "")
        self.assertEqual(S.clock_text(float("inf")), "")


class Items(unittest.TestCase):
    def words(self, **values):
        return [w for _i, w in S.strip_items(values)]

    def test_order_is_network_bluetooth_sound_battery(self):
        items = S.strip_items({"battery": BATT, "sound": (45, False), "bluetooth": BT, "network": WIFI})
        self.assertEqual([i[0] for i, _w in items], ["wifi", "bluetooth", "volume", "battery"])
        self.assertEqual([w for _i, w in items],
                         ["Wi-Fi: Tea House", "Bluetooth is on", "Sound 45%", "82%, about 3 h 10 min left"])

    def test_what_is_not_there_is_not_shown(self):
        self.assertEqual(S.strip_items({}), ())
        self.assertEqual(S.strip_items(dict.fromkeys(S.NAMES)), ())
        self.assertEqual(self.words(bluetooth={"on": False, "connected": []}), [])

    def test_network_words(self):
        def net(**kw):
            return self.words(network=dict(WIFI, **kw))[0]
        self.assertEqual(net(wired=True), "Wired network")
        self.assertEqual(net(wifi_blocked="hard", wifi_on=False), "Airplane mode")
        self.assertEqual(net(wifi_device=False), "No network")
        self.assertEqual(net(wifi_on=False, wifi_ssid=None), "Wi-Fi is off")
        self.assertEqual(net(wifi_ssid=None), "Wi-Fi is not connected")

    def test_names_from_the_air_are_cleaned(self):
        self.assertEqual(self.words(network=dict(WIFI, wifi_ssid="a\x1b[1m\nb")), ["Wi-Fi: a [1m b"])
        self.assertEqual(self.words(bluetooth={"on": True, "connected": ["Head\u202eset", "\n"]}),
                         ["Bluetooth: Head set"])

    def test_sound(self):
        self.assertEqual(S.strip_items({"sound": (150, True)}), ((("volume", 100, True), "Sound is off"),))

    def test_every_icon_can_be_drawn_inside_its_grid(self):
        values = [WIFI, dict(WIFI, wired=True), dict(WIFI, wifi_on=False)]
        icons = [S.strip_items({"network": n})[0][0] for n in values] + [("bluetooth",), ("volume", 40, False)]
        icons += [("battery", p, c) for p in (0, 1, 50, 100) for c in (False, True)]
        for icon in icons:
            box = I.bounds(S.icon_steps(icon))
            self.assertGreaterEqual(min(box[:2]), 0, icon)
            self.assertLessEqual(max(box[2:]), 24, icon)

    def test_battery_fills_with_its_charge(self):
        self.assertEqual(S.battery_steps(0), S.battery_steps(-5))
        self.assertLess(len(S.battery_steps(0)), len(S.battery_steps(10)))
        self.assertNotEqual(S.battery_steps(50), S.battery_steps(50, True))
        self.assertEqual(S.battery_steps("x"), S.battery_steps(0))


class Signals(unittest.TestCase):
    def test_a_switch_shows_at_once(self):
        off = S.after_signal("network", WIFI, {"WirelessEnabled": False})
        self.assertEqual(S.strip_items({"network": off})[0][1], "Wi-Fi is off")
        self.assertEqual(WIFI["wifi_ssid"], "Tea House")            # the old value is not changed in place
        self.assertEqual(S.after_signal("bluetooth", BT, {"Powered": False}), {"on": False, "connected": []})

    def test_another_network_never_keeps_the_old_name(self):
        now = S.after_signal("network", WIFI, {"PrimaryConnectionType": S.WIFI_TYPE})
        self.assertEqual(S.strip_items({"network": now})[0][1], "Wi-Fi is connected")
        self.assertTrue(S.after_signal("network", WIFI, {"PrimaryConnectionType": S.WIRED_TYPE})["wired"])
        gone = S.after_signal("network", WIFI, {"PrimaryConnectionType": ""})
        self.assertEqual(S.strip_items({"network": gone})[0][1], "Wi-Fi is not connected")

    def test_nothing_known_stays_nothing(self):
        self.assertIsNone(S.after_signal("bluetooth", None, {"Powered": True}))
        self.assertIs(S.after_signal("network", WIFI, {"Version": "1"}), WIFI)
        self.assertIs(S.after_signal("network", WIFI, None), WIFI)

    def test_noise_does_not_matter(self):
        self.assertFalse(S.matters("bluetooth", {"Discovering": True}))
        self.assertFalse(S.matters("network", {"AllDevices": []}))
        self.assertFalse(S.matters("sound", {"State": 1}))
        self.assertTrue(S.matters("network", {"State": 70}))


class OnceAMinute(unittest.TestCase):
    def test_one_read_a_minute_and_the_rest_is_owed(self):
        f = S.Fresh()
        self.assertTrue(f.may_read("network", NOW))
        self.assertFalse(f.owed("network"))
        for t in range(1, 59):
            self.assertFalse(f.may_read("network", NOW + t))
        self.assertTrue(f.owed("network"))
        self.assertTrue(f.may_read("network", NOW + 60))
        self.assertFalse(f.owed("network"))

    def test_values_do_not_hold_each_other_up(self):
        f = S.Fresh()
        self.assertTrue(f.may_read("network", NOW))
        self.assertTrue(f.may_read("sound", NOW))

    def test_a_minute_timer_that_fires_a_moment_early_counts(self):
        f = S.Fresh()
        f.may_read("sound", NOW + 0.4)
        self.assertTrue(f.may_read("sound", NOW + 60.01))

    def test_a_clock_set_back_does_not_stop_the_reads(self):
        f = S.Fresh()
        f.may_read("sound", NOW)
        self.assertTrue(f.may_read("sound", NOW - 3600))


# ---------------------------------------------------------------- the strip

class Strip(unittest.TestCase):
    def setUp(self):
        self.reads = []
        self.values = {"network": WIFI, "bluetooth": BT, "sound": (45, False), "battery": BATT}
        self.now = NOW
        self.tk, self.worker, self.bus, self.clicks = toolkit(), FakeWorker(), FakeBus(), []
        self.strip = self.make(lambda: self.bus)

    def make(self, bus):
        def reader(name):
            return lambda: (self.reads.append((name, self.now)), self.values[name])[1]
        return S.Status(self.tk, self.worker, lambda: self.clicks.append("settings"),
                        lambda: self.clicks.append("menu"), read={n: reader(n) for n in S.NAMES},
                        clock=lambda: self.now, bus=bus)

    def tips(self):
        return [h.tooltip for h, _i, _t in self.strip.slots if h.visible]

    def test_every_icon_and_the_seal_have_a_name(self):
        self.assertEqual((self.strip.seal.name, self.strip.seal.kw["accessible_role"]),
                         (M.HINT_MENU, self.tk.Gtk.AccessibleRole.BUTTON))
        self.strip.start()
        self.worker.run()
        shown = [h for h, _i, _t in self.strip.slots if h.visible]
        self.assertEqual(len(shown), 4)
        self.assertEqual([h.name for h in shown], self.tips())
        self.assertEqual(set(h.kw["accessible_role"] for h in shown), {self.tk.Gtk.AccessibleRole.IMG})
        self.values["sound"] = (45, True)
        self.now += 60
        self.strip.minute(self.now)
        self.worker.run()
        self.assertIn("Sound is off", [h.name for h in shown])       # the name changes with the value

    def test_the_percent_stands_beside_the_battery(self):
        def texts():
            return [t.text for h, _i, t in self.strip.slots if h.visible and t.visible]
        self.strip.start()
        self.assertEqual(texts(), [])
        self.worker.run()
        self.assertEqual(texts(), ["%d%%" % BATT["percent"]])        # and beside nothing else
        self.values["battery"] = dict(BATT, percent=7)
        self.values["bluetooth"] = None                              # its slot is used by another value now
        self.now += 60
        self.strip.minute(self.now)
        self.strip._got("bluetooth", None)
        self.worker.run()
        self.assertEqual(texts(), ["7%"])
        self.strip._got("battery", None)                             # it cannot be read: left out, not "0%"
        self.assertEqual(texts(), [])

    def test_nothing_runs_before_it_is_shown(self):
        self.strip.minute(NOW)
        self.assertEqual((self.worker.jobs, self.bus.subs, self.strip.stats()), ([], {}, {"timers": 0, "watches": 0}))

    def test_shown_reads_each_value_once_and_shows_it(self):
        self.strip.start()
        self.assertEqual(self.strip.clock_label.text, S.clock_text(NOW))
        self.assertEqual(self.reads, [])                            # nothing is read on the window's thread
        self.worker.run()
        self.assertEqual([n for n, _t in self.reads], list(S.NAMES))
        self.assertEqual(self.tips(), ["Wi-Fi: Tea House", "Bluetooth is on", "Sound 45%",
                                       "82%, about 3 h 10 min left"])
        self.assertEqual(self.strip.stats()["watches"], 2)

    def test_an_hour_of_signals_and_shows_never_reads_twice_a_minute(self):
        for i in range(3600):
            self.now = NOW + i
            if i % 90 == 0:
                self.strip.stop()
                self.strip.start()
            if i % 60 == 0:
                self.strip.minute(self.now)
            self.bus.say(S.NM_NAME, {"State": i})
            self.bus.say(S.BLUEZ_NAME, {"Powered": bool(i % 2)})
            self.worker.run()
        for name in S.NAMES:
            times = [t for n, t in self.reads if n == name]
            self.assertGreater(len(times), 30, name)
            self.assertGreaterEqual(min(b - a for a, b in zip(times, times[1:])), 59.0, name)

    def test_the_minute_reads_what_sends_no_signals(self):
        self.strip.start()
        self.worker.run()
        del self.reads[:]
        self.now += 60
        self.strip.minute(self.now)
        self.assertEqual(self.strip.clock_label.text, S.clock_text(self.now))
        self.worker.run()
        self.assertEqual([n for n, _t in self.reads], ["sound", "battery"])

    def test_a_signal_is_shown_at_once_and_read_at_the_next_minute(self):
        self.strip.start()
        self.worker.run()
        self.now += 5
        self.bus.say(S.NM_NAME, {"WirelessEnabled": False})
        self.assertEqual(self.tips()[0], "Wi-Fi is off")
        self.assertEqual(self.worker.jobs, [])
        self.now = NOW + 60
        self.strip.minute(self.now)
        self.assertIn("status-network", self.worker.keys())

    def test_without_a_bus_the_minute_reads_everything(self):
        self.strip = self.make(lambda: None)
        self.strip.start()
        self.worker.run()
        self.now += 60
        self.strip.minute(self.now)
        self.assertEqual(self.worker.keys(), ["status-" + n for n in S.NAMES])

    def test_hidden_listens_to_nothing(self):
        self.strip.start()
        self.strip.stop()
        self.strip.stop()
        self.assertEqual((self.bus.subs, self.strip.stats()["watches"]), ({}, 0))
        self.worker.run()                                            # an answer that was under way
        self.assertEqual(self.tips(), [])
        del self.reads[:]
        self.strip.start()                                           # kept for the next show, with no new read
        self.assertEqual(len(self.tips()), 4)
        self.assertEqual(self.worker.jobs, [])

    def test_300_shows_leave_one_pair_of_subscriptions(self):
        for _ in range(300):
            self.strip.start()
            self.strip.stop()
        self.strip.start()
        self.strip.start()
        self.assertEqual(len(self.bus.subs), 2)

    def test_the_same_values_draw_nothing(self):
        self.strip.start()
        self.worker.run()
        before = sum(i.widget.draws for _h, i, _t in self.strip.slots)
        for k in range(1, 4):
            self.now = NOW + 60 * k
            self.strip.minute(self.now)
            self.worker.run()
        self.assertEqual(sum(i.widget.draws for _h, i, _t in self.strip.slots), before)

    def test_a_broken_reader_takes_only_its_own_icon_away(self):
        self.values["sound"] = None                                  # the worker gives None for a tool that failed
        self.strip.start()
        self.worker.run()
        self.assertEqual(len(self.tips()), 3)

    def test_clicks(self):
        self.strip.seal.controllers[0].signals["released"](None, 1, 0, 0)
        self.strip.side.controllers[0].signals["released"](None, 1, 0, 0)
        self.assertEqual(self.clicks, ["menu", "settings"])

    def test_the_theme_sets_the_clock(self):
        self.strip.start()
        self.strip.set_theme(types.SimpleNamespace(clock_24h=False))
        self.assertEqual(self.strip.clock_label.text, S.clock_text(NOW, False))

    def test_sizes_follow_the_screen(self):
        for w, h in ((1920, 1080), (1280, 800), (3440, 1440)):
            m = L.metrics(w, h)
            self.strip.set_metrics(m)
            self.assertEqual(self.strip.widget.size, (-1, m.status.h))
            self.assertLess(self.strip.seal.size[1], m.status.h)


class RealReaders(unittest.TestCase):
    def test_they_are_quick_settings_own(self):
        asked = []

        def run(argv, stdin=None, timeout=None):
            asked.append(argv[0])
            return S.C.Result(127, "", "")
        r = S.readers(run)
        self.assertEqual(set(r), set(S.NAMES))
        self.assertEqual([r[n]() for n in ("network", "bluetooth", "sound")], [None, None, None])
        self.assertEqual(asked, ["nmcli", "bluetoothctl", "wpctl"])


if __name__ == "__main__":
    if "--api" in sys.argv:
        unittest.main(argv=sys.argv[:1], exit=False)
        print("\n".join(sorted(USED)))
    else:
        unittest.main()
