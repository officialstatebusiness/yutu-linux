"""Tests for yutupad/reader.py, pad events to actions (design 4.1-4.4, 6.5, 10.2; contract 10.5).

No pad, no toolkit and no pad library: the event loop, the folder watch and the library are small fakes with a hand
clock, the /sys and /dev trees are temporary folders, and a "masked file" is one end of a pipe.

Run: python3 -m unittest discover -s desktop/full-moon/tests -p "test_yutupad_reader.py"
"""

import ast
import errno
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
FULL_MOON = os.path.dirname(HERE)
LIB = os.path.join(FULL_MOON, "system", "usr", "local", "lib", "yutu-pad")
sys.path.insert(0, LIB)

from yutupad import keys as K  # noqa: E402
from yutupad import reader as R  # noqa: E402

PAD_CAPS = "7fdb000000000000 0 0 0 0\n"
KEYBOARD_CAPS = "1 0 0 0 0 fffffffffffffffe ffffffffffffffff\n"


def record(ev_type, code, value):
    return struct.pack("=qqHHi", 1700000000, 0, ev_type, code, value)


HOME_DOWN = record(K.EV_KEY, K.BTN_MODE, 1)
HOME_UP = record(K.EV_KEY, K.BTN_MODE, 0)


# ---------------------------------------------------------------- the fakes

class FakeGLib:
    """A main loop with a hand clock. A callback that returns something true stays, as in the real one."""

    PRIORITY_DEFAULT = 0
    SOURCE_REMOVE = False
    SOURCE_CONTINUE = True

    class IOCondition:
        IN, ERR, HUP = 1, 8, 16

    def __init__(self):
        self.now = 0
        self.next = 1
        self.timers = {}
        self.idles = {}
        self.fds = {}

    def _id(self):
        self.next += 1
        return self.next

    def timeout_add(self, ms, fn):
        i = self._id()
        self.timers[i] = (self.now + ms, ms, fn)
        return i

    def idle_add(self, fn):
        i = self._id()
        self.idles[i] = fn
        return i

    def unix_fd_add_full(self, _priority, fd, _cond, fn):
        i = self._id()
        self.fds[i] = (fd, fn)
        return i

    def source_remove(self, i):
        for table in (self.timers, self.idles, self.fds):
            if i in table:
                del table[i]
                return True
        raise AssertionError("source %r is not alive" % (i,))

    def alive(self):
        return len(self.timers) + len(self.idles) + len(self.fds)

    def advance(self, ms):
        end = self.now + ms
        while True:
            due = [(t[0], i) for i, t in self.timers.items() if t[0] <= end]
            if not due:
                break
            when, i = min(due)
            self.now = when
            _when, every, fn = self.timers[i]
            if fn():
                self.timers[i] = (when + every, every, fn)
            else:
                self.timers.pop(i, None)
        self.now = end

    def run_idle(self):
        for i, fn in list(self.idles.items()):
            if i in self.idles and not fn():
                self.idles.pop(i, None)

    def fd_ready(self, fd, cond=1):
        for i, (known, fn) in list(self.fds.items()):
            if known == fd:
                if not fn(fd, cond):
                    self.fds.pop(i, None)
                return True
        return False


class FakeWatch:
    def __init__(self):
        self.handler = None
        self.cancelled = False

    def connect(self, signal, fn):
        assert signal == "changed"
        self.handler = fn
        return 7

    def disconnect(self, handler):
        assert handler == 7
        self.handler = None

    def cancel(self):
        self.cancelled = True


class FakeGio:
    class FileMonitorFlags:
        NONE = 0

    class FileMonitorEvent:
        CHANGED, CHANGES_DONE_HINT, DELETED, CREATED, ATTRIBUTE_CHANGED = range(5)

    def __init__(self):
        self.watches = []
        gio = self

        class File:
            @staticmethod
            def new_for_path(path):
                def monitor_directory(flags, cancellable):
                    assert flags == 0 and cancellable is None
                    w = FakeWatch()
                    w.path = path
                    gio.watches.append(w)
                    return w
                return types.SimpleNamespace(monitor_directory=monitor_directory)
        self.File = File

    def live(self):
        return [w for w in self.watches if not w.cancelled]

    def tell(self, name, event):
        for w in self.live():
            w.handler(w, types.SimpleNamespace(get_basename=lambda: name), None, event)


class Emitter:
    def __init__(self):
        self.signals = {}
        self.count = 0

    def connect(self, signal, fn):
        self.count += 1
        self.signals[self.count] = (signal, fn)
        return self.count

    def disconnect(self, handler):
        del self.signals[handler]

    def emit(self, signal, *args):
        for name, fn in list(self.signals.values()):
            if name == signal:
                fn(self, *args)


class FakeDevice(Emitter):
    def __init__(self, vendor=0x1234, product=0x0001, name="A pad"):
        super().__init__()
        self.name = name
        self.guid = struct.pack("<HHHHHHHH", 3, 0, vendor, 0, product, 0, 1, 0).hex()

    def get_name(self):
        return self.name

    def get_guid(self):
        return self.guid

    def press(self, button):
        self.emit("button-press-event", types.SimpleNamespace(get_button=lambda: (True, button)))

    def release(self, button):
        self.emit("button-release-event", types.SimpleNamespace(get_button=lambda: (True, button)))

    def tap(self, button):
        self.press(button)
        self.release(button)

    def hat(self, axis, value):
        self.emit("hat-axis-event", types.SimpleNamespace(get_hat=lambda: (True, axis, value)))

    def axis(self, axis, value):
        self.emit("absolute-axis-event", types.SimpleNamespace(get_absolute=lambda: (True, axis, value)))


class OldDevice(FakeDevice):
    """A library that does not tell a pad's ids."""
    get_guid = None

    def __getattribute__(self, name):
        if name == "get_guid":
            raise AttributeError(name)
        return super().__getattribute__(name)


class FakeMonitor(Emitter):
    def __init__(self, devices):
        super().__init__()
        self.devices = devices

    def iterate(self):
        waiting = list(self.devices)
        return types.SimpleNamespace(next=lambda: (True, waiting.pop(0)) if waiting else (False, None))


class FakeLibrary:
    def __init__(self, *devices):
        self.devices = list(devices)
        self.opened = []
        library = self

        class Monitor:
            @staticmethod
            def new():
                m = FakeMonitor(library.devices)
                library.opened.append(m)
                return m
        self.Monitor = Monitor


# ---------------------------------------------------------------- the set-up

class Case(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="yutupad-reader-")
        self.addCleanup(shutil.rmtree, self.root)
        self.sys_root = os.path.join(self.root, "sys")
        self.dev_root = os.path.join(self.root, "dev")
        os.makedirs(os.path.join(self.sys_root, "class", "input"))
        os.makedirs(os.path.join(self.dev_root, "input"))
        self.glib = FakeGLib()
        self.gio = FakeGio()
        self.pad = FakeDevice()
        self.library = FakeLibrary(self.pad)
        self.game = False
        self.setting = K.PAD_HOME_HOLD
        self.log = []               # actions, "HOME", and pad counts, in order
        self.pipes = {}             # node path -> (read end, write end)
        self.denied = set()

    def reader(self, library="given"):
        found = self.library if library == "given" else library
        r = R.Reader(types.SimpleNamespace(GLib=self.glib, Gio=self.gio), self.log.append,
                     lambda: self.log.append("HOME"), self.log.append, lambda: self.game, lambda: self.setting,
                     sys_root=self.sys_root, dev_root=self.dev_root, open_file=self.open_file,
                     library=lambda: found)
        self.addCleanup(r.close)
        return r

    def open_file(self, path, dev_root):
        self.assertEqual(dev_root, self.dev_root)
        if path in self.denied:
            raise OSError(errno.EACCES, "not allowed", path)
        read, write = os.pipe()
        os.set_blocking(read, False)
        self.pipes[path] = (read, write)
        self.addCleanup(self.shut, write)
        return read

    @staticmethod
    def shut(fd):
        try:
            os.close(fd)
        except OSError:
            pass

    def node(self, number, vendor="1234", product="0001", name="A pad", caps=PAD_CAPS):
        event = "event%d" % number
        device = os.path.join(self.sys_root, "class", "input", event, "device")
        for rel, text in (("capabilities/key", caps), ("id/vendor", vendor + "\n"), ("id/product", product + "\n"),
                          ("name", name + "\n")):
            path = os.path.join(device, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)
        path = os.path.join(self.dev_root, "input", event)
        with open(path, "w", encoding="utf-8"):
            pass
        return path

    def unplug(self, path):
        os.unlink(path)
        shutil.rmtree(os.path.join(self.sys_root, "class", "input", os.path.basename(path)))

    def send(self, path, data):
        read, write = self.pipes[path]
        os.write(write, data)
        return self.glib.fd_ready(read)

    def take(self):
        out, self.log[:] = list(self.log), []
        return out

    def assert_nothing_alive(self, r):
        self.assertEqual(self.glib.alive(), 0)
        self.assertEqual(self.gio.live(), [])
        self.assertEqual(r.stats(), {"timers": 0, "watches": 0, "pad_files": 0})
        for d in self.library.devices + self.library.opened:
            self.assertEqual(d.signals, {})

    def started(self):
        r = self.reader()
        r.start()
        self.assertEqual(self.take(), [1])
        return r


# ---------------------------------------------------------------- the file itself

class TheFile(unittest.TestCase):
    PATH = os.path.join(LIB, "yutupad", "reader.py")

    def test_no_toolkit_at_the_top_and_no_threads_children_or_network(self):
        with open(self.PATH, encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        names = set()
        for node in tree.body:
            if isinstance(node, ast.Import):
                names |= {a.name for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                names.add(node.module)
        self.assertEqual(names, {"functools", "os", "re", "struct", "traceback", "yutupad"})

    def test_imports_with_the_toolkit_blocked(self):
        code = ("import sys; sys.modules['gi'] = None; sys.path.insert(0, %r); from yutupad import reader; "
                "assert reader.load_library() is None" % LIB)
        subprocess.run([sys.executable, "-c", code], check=True, timeout=30)

    def test_a_library_of_another_version_counts_as_missing(self):
        gi = types.ModuleType("gi")

        def require_version(name, version):
            self.assertEqual((name, version), ("Manette", "0.2"))
            raise ValueError("another version")
        gi.require_version = require_version
        with mock.patch.dict(sys.modules, {"gi": gi}):
            self.assertIsNone(R.load_library())


# ---------------------------------------------------------------- pure decisions

class Decisions(Case):
    def test_guid_ids(self):
        self.assertEqual(R.guid_ids(FakeDevice(0x28DE, 0x11FF).guid), (0x28DE, 0x11FF))
        for bad in (None, "", "zz" * 16, "00" * 15, 7):
            self.assertIsNone(R.guid_ids(bad))

    def test_axis_value(self):
        self.assertEqual([R.axis_value(v) for v in (0.5, -3, 3, float("nan"), None, "x")],
                         [0.5, -1.0, 1.0, 0.0, 0.0, 0.0])

    def test_stick_starts_past_half_way(self):
        self.assertIsNone(R.stick_step(None, 0.5, 0.0))
        self.assertEqual(R.stick_step(None, 0.51, 0.0), K.ACT_RIGHT)
        self.assertEqual(R.stick_step(None, 0.0, -0.9), K.ACT_UP)

    def test_stick_does_not_stutter_at_the_border(self):
        self.assertEqual(R.stick_step(K.ACT_RIGHT, 0.45, 0.0), K.ACT_RIGHT)
        self.assertIsNone(R.stick_step(K.ACT_RIGHT, 0.4, 0.0))

    def test_stick_does_not_flicker_on_the_diagonal(self):
        self.assertEqual(R.stick_step(K.ACT_RIGHT, 0.70, 0.75), K.ACT_RIGHT)
        self.assertEqual(R.stick_step(K.ACT_DOWN, 0.75, 0.70), K.ACT_DOWN)
        self.assertEqual(R.stick_step(K.ACT_RIGHT, 0.60, 0.75), K.ACT_DOWN)

    def test_stick_thrown_across_turns_at_once(self):
        self.assertEqual(R.stick_step(K.ACT_RIGHT, -0.9, 0.0), K.ACT_LEFT)

    def test_copy_names(self):
        self.node(1, "28de", "11ff", "Copy")
        self.node(2, name="Real")
        self.node(3, "28de", "11ff", "A keyboard", caps=KEYBOARD_CAPS)
        self.assertEqual(R.copy_names(self.sys_root), {"Copy"})
        self.node(4, name="Copy")                       # a real pad with the same name is never thrown out
        self.assertEqual(R.copy_names(self.sys_root), frozenset())
        self.assertEqual(R.copy_names(os.path.join(self.root, "missing")), frozenset())


# ---------------------------------------------------------------- started: the pad library

class Started(Case):
    def test_nothing_is_open_before_start(self):
        r = self.reader()
        self.assertEqual(self.library.opened, [])
        self.assert_nothing_alive(r)

    def test_every_button_gives_its_action_once(self):
        self.started()
        for button, action in K.BUTTON_ACTIONS.items():
            self.pad.tap(button)
            self.assertEqual(self.take(), ["HOME"] if action == K.ACT_HOME else [action])
        self.pad.tap(0x2c0)                             # a button without a job
        self.assertEqual(self.take(), [])
        self.assertEqual(self.glib.alive(), 0)

    def test_a_trigger_that_repeats_its_press_counts_once(self):
        self.started()
        for _ in range(5):
            self.pad.press(K.BTN_TR2)
        self.assertEqual(self.take(), [K.ACT_LETTER_ON])
        self.pad.release(K.BTN_TR2)
        self.pad.press(K.BTN_TR2)
        self.assertEqual(self.take(), [K.ACT_LETTER_ON])

    def test_a_held_direction_repeats_faster_and_stops(self):
        self.started()
        self.pad.press(K.BTN_DPAD_RIGHT)
        self.assertEqual(self.take(), [K.ACT_RIGHT])
        self.glib.advance(379)
        self.assertEqual(self.take(), [])
        for wait in (1, 110, 95, 80, 65, 50, 50):
            self.glib.advance(wait - 1)
            self.assertEqual(self.take(), [])
            self.glib.advance(1)
            self.assertEqual(self.take(), [K.ACT_RIGHT])
        self.pad.release(K.BTN_DPAD_RIGHT)
        self.assertEqual(self.glib.alive(), 0)

    def test_other_buttons_do_not_repeat(self):
        self.started()
        self.pad.press(K.BTN_SOUTH)
        self.glib.advance(5000)
        self.assertEqual(self.take(), [K.ACT_OPEN])

    def test_the_newest_direction_repeats_and_the_older_one_goes_on(self):
        self.started()
        self.pad.press(K.BTN_DPAD_RIGHT)
        self.pad.press(K.BTN_DPAD_DOWN)
        self.take()
        self.glib.advance(380)
        self.assertEqual(self.take(), [K.ACT_DOWN])
        self.pad.release(K.BTN_DPAD_DOWN)
        self.assertEqual(self.take(), [])
        self.glib.advance(380)
        self.assertEqual(self.take(), [K.ACT_RIGHT])
        self.pad.press(K.BTN_DPAD_DOWN)
        self.pad.release(K.BTN_DPAD_RIGHT)              # rolled over: Down is not disturbed
        self.take()
        self.glib.advance(380)
        self.assertEqual(self.take(), [K.ACT_DOWN])

    def test_hat(self):
        self.started()
        self.pad.hat(K.ABS_HAT0X, -1)
        self.pad.hat(K.ABS_HAT0X, -1)
        self.assertEqual(self.take(), [K.ACT_LEFT])
        self.pad.hat(K.ABS_HAT0X, 1)
        self.assertEqual(self.take(), [K.ACT_RIGHT])
        self.pad.hat(K.ABS_HAT0X, 0)
        self.assertEqual(self.glib.alive(), 0)
        self.pad.hat(0x12, 1)
        self.assertEqual(self.take(), [])

    def test_stick(self):
        self.started()
        for x in (0.2, 0.6, 0.9, 0.48, 0.55):
            self.pad.axis(K.ABS_X, x)
        self.assertEqual(self.take(), [K.ACT_RIGHT])
        self.glib.advance(380)
        self.assertEqual(self.take(), [K.ACT_RIGHT])
        self.pad.axis(K.ABS_X, 0.1)
        self.assertEqual(self.glib.alive(), 0)
        self.pad.axis(K.ABS_Y, -1.0)
        self.assertEqual(self.take(), [K.ACT_UP])
        self.pad.axis(5, 1.0)                           # another axis of the pad
        self.assertEqual(self.take(), [])

    def test_the_virtual_pad_is_dropped(self):
        copy = FakeDevice(0x28DE, 0x11FF)
        self.library.devices.append(copy)
        r = self.started()
        self.assertEqual((r.pads, copy.signals), (1, {}))
        self.library.opened[0].emit("device-connected", copy)
        self.assertEqual((r.pads, copy.signals, self.take()), (1, {}, []))

    def test_the_virtual_pad_is_dropped_by_name_too(self):
        self.node(1, "28de", "11ff", "Copy")
        self.library.devices[:] = [OldDevice(name="Copy"), OldDevice(name="Real")]
        r = self.reader()
        r.start()
        self.assertEqual(r.pads, 1)
        self.assertEqual(self.library.devices[0].signals, {})

    def test_pads_come_and_go(self):
        r = self.started()
        other = FakeDevice()
        monitor = self.library.opened[0]
        monitor.emit("device-connected", other)
        monitor.emit("device-connected", other)
        self.assertEqual(self.take(), [2])
        self.game = True
        other.press(K.BTN_DPAD_UP)
        other.press(K.BTN_MODE)
        self.assertEqual(r.stats()["timers"], 2)
        monitor.emit("device-disconnected", other)      # pulled out with two buttons down
        self.assertEqual(self.take(), [K.ACT_UP, 1])
        self.assertEqual((self.glib.alive(), other.signals, r.pads), (0, {}, 1))
        monitor.emit("device-disconnected", FakeDevice())
        self.assertEqual(self.take(), [])

    def test_stop_ends_everything_and_start_works_again(self):
        r = self.started()
        self.game = True
        self.pad.press(K.BTN_DPAD_LEFT)
        self.pad.press(K.BTN_MODE)
        r.stop()
        r.stop()
        self.assert_nothing_alive(r)
        self.take()
        r.start()
        r.start()
        self.assertEqual(len(self.library.opened), 2)
        self.pad.tap(K.BTN_SOUTH)
        self.assertEqual(self.take(), [K.ACT_OPEN])

    def test_a_press_that_closes_the_window(self):
        """The library is inside a call about the pad: it is silenced now and let go right after that call."""
        self.node(1)
        r = self.started()
        calls = []

        def leave(action):
            calls.append(action)
            r.stop()
            r.guard()
            calls.append((r.stats(), self.pad.signals, r._devices != {}))
        r._on_action = leave
        self.pad.press(K.BTN_EAST)
        self.assertEqual(calls, [K.ACT_BACK, ({"timers": 1, "watches": 1, "pad_files": 0}, {}, True)])
        self.glib.run_idle()
        self.assertEqual((r._devices, r._monitor, r.files), ({}, None, 1))
        self.assertEqual(r.stats(), {"timers": 0, "watches": 2, "pad_files": 1})

    def test_stopped_and_started_inside_one_press(self):
        r = self.started()
        r._on_action = lambda action: (r.stop(), r.start())
        self.pad.tap(K.BTN_EAST)
        self.assertEqual(len(self.library.opened), 1)
        self.glib.run_idle()
        self.assertEqual((len(self.library.opened), r.pads), (2, 1))

    def test_an_error_in_the_window_leaves_the_reader_usable(self):
        r = self.started()

        def broken(_action):
            raise RuntimeError("a mistake in the window")
        r._on_action = broken
        with self.assertRaises(RuntimeError):
            self.pad.tap(K.BTN_SOUTH)
        self.assertEqual(r._depth, 0)
        r.stop()
        self.assert_nothing_alive(r)


# ---------------------------------------------------------------- the Home button

class Home(Case):
    def test_in_a_game_it_must_be_held_for_a_second(self):
        self.started()
        self.game = True
        self.pad.press(K.BTN_MODE)
        self.glib.advance(999)
        self.pad.release(K.BTN_MODE)
        self.glib.advance(5000)
        self.assertEqual(self.take(), [])
        self.pad.press(K.BTN_MODE)
        self.glib.advance(1000)
        self.assertEqual(self.take(), ["HOME"])
        self.glib.advance(5000)
        self.pad.release(K.BTN_MODE)
        self.assertEqual((self.take(), self.glib.alive()), ([], 0))

    def test_left_to_the_game(self):
        self.started()
        self.game, self.setting = True, K.PAD_HOME_GAME
        self.pad.press(K.BTN_MODE)
        self.glib.advance(5000)
        self.assertEqual((self.take(), self.glib.alive()), ([], 0))
        self.pad.release(K.BTN_MODE)
        self.game = False
        self.pad.press(K.BTN_MODE)
        self.assertEqual(self.take(), ["HOME"])

    def test_the_setting_is_asked_again_when_the_second_is_over(self):
        self.started()
        self.game = True
        self.pad.press(K.BTN_MODE)
        self.setting = K.PAD_HOME_GAME
        self.glib.advance(1000)
        self.assertEqual(self.take(), [])

    def test_a_second_pad_does_not_end_the_first_ones_hold(self):
        other = FakeDevice()
        self.library.devices.append(other)
        self.reader().start()
        self.take()
        self.game = True
        self.pad.press(K.BTN_MODE)
        other.tap(K.BTN_MODE)
        self.glib.advance(1000)
        self.assertEqual(self.take(), ["HOME"])


# ---------------------------------------------------------------- guarding: the masked files

class Guarding(Case):
    def test_one_file_per_pad_and_one_watch(self):
        self.node(3)
        self.node(5)
        self.node(6, "28de", "11ff")
        self.node(7, caps=KEYBOARD_CAPS)
        r = self.reader()
        r.guard()
        r.guard()
        self.assertEqual((r.files, r.pads, self.take()), (2, 2, [2]))
        self.assertEqual([w.path for w in self.gio.live()], [os.path.join(self.dev_root, "input")])
        self.assertEqual(r.stats(), {"timers": 0, "watches": 3, "pad_files": 2})
        self.assertEqual((self.glib.timers, self.library.opened), ({}, []))
        fds = [pair[0] for pair in self.pipes.values()]
        r.unguard()
        r.unguard()
        self.assert_nothing_alive(r)
        for fd in fds:
            with self.assertRaises(OSError):
                os.fstat(fd)

    def test_the_real_opener_is_the_masked_one(self):
        from yutupad import guide
        r = R.Reader(types.SimpleNamespace(GLib=self.glib, Gio=self.gio), None, None, None, None, None)
        self.assertIs(r._open_file, guide.open_masked)

    def test_home_shows_the_menu(self):
        path = self.node(3)
        r = self.reader()
        r.guard()
        self.take()
        self.assertTrue(self.send(path, HOME_DOWN + record(0, 0, 0)))
        self.assertEqual(self.take(), ["HOME"])
        self.assertTrue(self.send(path, HOME_UP))
        self.assertTrue(self.send(path, record(K.EV_KEY, K.BTN_SOUTH, 1)))
        self.assertEqual((self.take(), r.files), ([], 1))

    def test_home_held_in_a_game(self):
        path = self.node(3)
        self.reader().guard()
        self.take()
        self.game = True
        self.send(path, HOME_DOWN)
        self.glib.advance(400)
        self.send(path, HOME_UP)
        self.glib.advance(5000)
        self.assertEqual(self.take(), [])
        self.send(path, HOME_DOWN)
        self.glib.advance(1000)
        self.assertEqual(self.take(), ["HOME"])

    def test_the_press_that_opens_the_menu_hands_over_to_the_library(self):
        path = self.node(3)
        r = self.reader()
        seen = []

        def show():
            r.start()
            seen.append((r.files, len(self.library.opened), len(self.gio.live())))
        r._on_home = show
        r.guard()
        fd = self.pipes[path][0]
        self.send(path, HOME_DOWN + HOME_UP + HOME_DOWN)
        self.assertEqual(seen, [(0, 1, 0)])             # files closed before the library opened; once
        self.assertEqual(self.glib.alive(), 0)
        with self.assertRaises(OSError):
            os.fstat(fd)

    def test_guard_closes_a_library_that_is_still_open(self):
        self.node(3)
        r = self.started()
        r.guard()
        self.assertEqual((self.pad.signals, r._monitor, r.files), ({}, None, 1))

    def test_a_pad_plugged_in_later(self):
        self.node(3)
        r = self.reader()
        r.guard()
        self.take()
        self.node(4)
        kinds = self.gio.FileMonitorEvent
        for name in ("event4", "js1", "event4"):
            self.gio.tell(name, kinds.CREATED)
        self.assertEqual(len(self.glib.timers), 1)      # one look per burst
        self.glib.advance(R.RESCAN_MS)
        self.assertEqual((r.files, self.take(), self.glib.timers), (2, [2], {}))

    def test_other_folder_events_wake_nothing(self):
        self.node(3)
        self.reader().guard()
        kinds = self.gio.FileMonitorEvent
        self.gio.tell("js0", kinds.CREATED)
        self.gio.tell("event3", kinds.CHANGED)
        self.gio.tell("event3", kinds.CHANGES_DONE_HINT)
        self.assertEqual(self.glib.timers, {})

    def test_a_file_that_becomes_readable_later(self):
        path = self.node(3)
        self.denied.add(path)
        r = self.reader()
        r.guard()
        self.assertEqual((r.files, r.pads, self.glib.alive()), (0, 1, 0))
        self.denied.clear()
        self.gio.tell("event3", self.gio.FileMonitorEvent.ATTRIBUTE_CHANGED)
        self.glib.advance(R.RESCAN_MS)
        self.assertEqual(r.files, 1)

    def test_a_pad_pulled_out(self):
        path = self.node(3)
        r = self.reader()
        r.guard()
        self.take()
        self.game = True
        self.send(path, HOME_DOWN)
        self.unplug(path)
        read, write = self.pipes[path]
        os.close(write)
        self.glib.fd_ready(read, 16)
        self.assertEqual((r.files, self.glib.fds), (0, {}))
        self.glib.advance(5000)
        self.assertEqual((self.take(), self.glib.alive(), r.pads), ([0], 0, 0))

    def test_a_hang_up_with_nothing_to_read_does_not_spin(self):
        path = self.node(3)
        r = self.reader()
        r.guard()
        self.glib.fd_ready(self.pipes[path][0], 1)
        self.assertEqual(r.files, 1)
        self.glib.fd_ready(self.pipes[path][0], 16)
        self.assertEqual((r.files, self.glib.fds), (0, {}))

    def test_an_error_in_the_window_does_not_cost_the_home_button(self):
        path = self.node(3)
        r = self.reader()
        r.guard()

        def broken():
            raise RuntimeError("a mistake in the window")
        good, r._on_home = r._on_home, broken
        with mock.patch.object(R.traceback, "print_exc") as told:
            self.assertTrue(self.send(path, HOME_DOWN))
        self.assertTrue(told.called)
        r._on_home = good
        self.take()
        self.send(path, HOME_DOWN)
        self.assertEqual((self.take(), r.files), (["HOME"], 1))

    def test_no_folder_no_watch(self):
        shutil.rmtree(os.path.join(self.dev_root, "input"))
        r = self.reader()
        r.guard()
        self.assertEqual((self.gio.watches, r.files), ([], 0))

    def test_a_hundred_shows_and_hides_leave_nothing(self):
        self.node(3)
        r = self.reader()
        for _ in range(100):
            r.start()
            r.stop()
            r.guard()
        self.assertEqual(self.take(), [1])              # the count never changed
        self.assertEqual(r.stats(), {"timers": 0, "watches": 2, "pad_files": 1})
        r.close()
        r.close()
        self.assert_nothing_alive(r)


# ---------------------------------------------------------------- without the library

class NoLibrary(Case):
    def test_home_still_works_and_nothing_is_raised(self):
        path = self.node(3)
        r = self.reader(library=None)
        self.assertEqual((r.available, r.pads), (False, 1))
        r.start()
        self.assert_nothing_alive(r)
        r.stop()
        r.guard()
        r.start()                                       # the menu shows: the masked file stays
        self.take()
        self.send(path, HOME_DOWN)
        self.assertEqual((self.take(), r.files), (["HOME"], 1))
        r.close()
        self.assert_nothing_alive(r)

    def test_it_is_looked_for_once_and_not_before_it_is_needed(self):
        asked = []
        r = R.Reader(types.SimpleNamespace(GLib=self.glib, Gio=self.gio), None, None, self.log.append, None, None,
                     sys_root=self.sys_root, dev_root=self.dev_root, library=lambda: asked.append(1))
        r.guard()
        self.assertEqual(asked, [])
        r.start()
        r.start()
        self.assertFalse(r.available)
        self.assertEqual(asked, [1])
        r.close()

    def test_a_library_that_will_not_open_counts_as_missing(self):
        self.node(3)

        class Broken:
            class Monitor:
                @staticmethod
                def new():
                    raise RuntimeError("no")
        r = self.reader(library=Broken)
        r.guard()
        with mock.patch.object(R.traceback, "print_exc"):
            r.start()
        self.assertEqual((r.available, r.files), (False, 1))


if __name__ == "__main__":
    unittest.main()
