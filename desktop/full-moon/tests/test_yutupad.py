"""Tests for yutu-pad, the shared pad reader (design 4.1-4.4, 10.2; 12.1 row "Pad").

Button map, repeat timing, the virtual pad ignored, the Home rule, the exact bytes of the kernel mask, a fake
/sys tree and recorded kernel events. No pad, no device file, no special rights: the /sys and /dev trees are
temporary folders and the mask call is a fake that records what it was given.

Run: python3 -m unittest discover -s desktop/full-moon/tests -p "test_yutupad.py"
"""

import ast
import ctypes
import errno
import os
import shutil
import struct
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
FULL_MOON = os.path.dirname(HERE)
REPO = os.path.dirname(os.path.dirname(FULL_MOON))
LIB = os.path.join(FULL_MOON, "system", "usr", "local", "lib", "yutu-pad")
PKG = os.path.join(LIB, "yutupad")
TERRACE_LIB = os.path.join(REPO, "desktop", "moon-terrace", "lib")
sys.path.insert(0, LIB)
sys.path.insert(0, TERRACE_LIB)

from yutupad import glyphs as G  # noqa: E402
from yutupad import guide as D  # noqa: E402
from yutupad import keys as K  # noqa: E402

try:
    from moonterrace import model as M  # noqa: E402
except ImportError:                       # the shared names are written by another part of the build
    M = None

# A pad's key capabilities as the kernel prints them (64-bit words, highest first): BTN_SOUTH (304) is word 4,
# bit 48, and the face buttons, shoulders, triggers, Start, View and Home are bits 48-62 of that word.
PAD_CAPS = "7fdb000000000000 0 0 0 0\n"
KEYBOARD_CAPS = "1 0 0 0 0 fffffffffffffffe ffffffffffffffff\n"   # letters and the like; word 4 is empty


def event(ev_type, code, value, sec=1700000000, usec=250000):
    return struct.pack("=qqHHi", sec, usec, ev_type, code, value)


# ---------------------------------------------------------------- pure modules

class Pure(unittest.TestCase):
    MODULES = ("__init__.py", "keys.py", "guide.py", "glyphs.py")

    def tree(self, name):
        with open(os.path.join(PKG, name), encoding="utf-8") as fh:
            return ast.parse(fh.read(), name)

    def test_no_drawing_library_and_no_network_imports(self):
        banned = {"gi", "cairo", "socket", "urllib", "http", "subprocess", "threading", "asyncio", "sched"}
        for name in self.MODULES:
            for node in ast.walk(self.tree(name)):
                if isinstance(node, ast.Import):
                    roots = {a.name.split(".")[0] for a in node.names}
                elif isinstance(node, ast.ImportFrom):
                    roots = {(node.module or "").split(".")[0]}
                else:
                    continue
                self.assertFalse(roots & banned, "%s imports %s" % (name, roots & banned))

    def test_nothing_runs_at_import_time(self):
        allowed = (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.ClassDef, ast.Assign, ast.AnnAssign)
        for name in self.MODULES:
            for node in self.tree(name).body:
                if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
                    continue                  # the docstring
                self.assertIsInstance(node, allowed, "%s line %d" % (name, node.lineno))
                if isinstance(node, (ast.Assign, ast.AnnAssign)):
                    for call in ast.walk(node):
                        if isinstance(call, ast.Call):
                            fn = call.func
                            fname = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
                            self.assertIn(fname, ("frozenset", "calcsize", "compile"),
                                          "%s line %d calls %s" % (name, node.lineno, fname))

    def test_no_shell_and_no_code_from_data(self):
        for name in self.MODULES:
            for node in ast.walk(self.tree(name)):
                if isinstance(node, ast.Call):
                    fn = node.func
                    fname = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
                    self.assertNotIn(fname, ("eval", "exec", "system", "popen", "Popen"), name)
                    for kw in node.keywords:
                        self.assertNotEqual(kw.arg, "shell", name)

    def test_no_write_or_grab(self):
        with open(os.path.join(PKG, "guide.py"), encoding="utf-8") as fh:
            text = fh.read()
        for word in ("O_WRONLY", "O_RDWR", "EVIOCGRAB", "os.write", ".write("):
            self.assertNotIn(word, text)


# ---------------------------------------------------------------- button map (4.1)

class ButtonMap(unittest.TestCase):
    def test_kernel_codes(self):
        self.assertEqual((K.EV_KEY, K.EV_ABS), (1, 3))
        self.assertEqual((K.BTN_SOUTH, K.BTN_EAST, K.BTN_NORTH, K.BTN_WEST), (0x130, 0x131, 0x133, 0x134))
        self.assertEqual((K.BTN_TL, K.BTN_TR, K.BTN_TL2, K.BTN_TR2), (0x136, 0x137, 0x138, 0x139))
        self.assertEqual((K.BTN_SELECT, K.BTN_START, K.BTN_MODE), (0x13a, 0x13b, 0x13c))
        self.assertEqual((K.BTN_DPAD_UP, K.BTN_DPAD_DOWN, K.BTN_DPAD_LEFT, K.BTN_DPAD_RIGHT),
                         (0x220, 0x221, 0x222, 0x223))
        self.assertEqual((K.ABS_X, K.ABS_Y, K.ABS_HAT0X, K.ABS_HAT0Y), (0, 1, 0x10, 0x11))

    def test_every_button_of_the_table(self):
        table = {
            0x130: "open", 0x131: "back", 0x134: "options", 0x133: "search", 0x13b: "menu", 0x13a: "quick",
            0x136: "page-back", 0x137: "page-on", 0x138: "letter-back", 0x139: "letter-on", 0x13c: "home",
            0x220: "up", 0x221: "down", 0x222: "left", 0x223: "right",
        }
        for code, action in table.items():
            self.assertEqual(K.action_for_button(code), action, hex(code))
        self.assertEqual(set(K.ACTIONS), set(table.values()))
        self.assertEqual(len(K.ACTIONS), 15)

    def test_other_buttons_do_nothing(self):
        for code in (0x132, 0x135, 0x13d, 0x13e, 0x110, 0, -1, 0x2ff, 10 ** 9, None, "0x130", 304.0, True):
            self.assertIsNone(K.action_for_button(code), repr(code))

    def test_hat(self):
        self.assertEqual(K.action_for_hat(K.ABS_HAT0X, -1), "left")
        self.assertEqual(K.action_for_hat(K.ABS_HAT0X, 1), "right")
        self.assertEqual(K.action_for_hat(K.ABS_HAT0Y, -1), "up")
        self.assertEqual(K.action_for_hat(K.ABS_HAT0Y, 1), "down")
        self.assertIsNone(K.action_for_hat(K.ABS_HAT0X, 0))
        self.assertIsNone(K.action_for_hat(K.ABS_X, 1))
        self.assertIsNone(K.action_for_hat(K.ABS_HAT0Y, None))

    def test_stick_dead_zone_is_half_of_each_half_range(self):
        # 0..255: centre 127.5, half range 127.5, dead zone 63.75 either side
        self.assertIsNone(K.stick_action(127, 128, 0, 255))
        self.assertIsNone(K.stick_action(127.5 + 63.75, 127.5, 0, 255))
        self.assertEqual(K.stick_action(127.5 + 64, 127.5, 0, 255), "right")
        self.assertEqual(K.stick_action(0, 127.5, 0, 255), "left")
        self.assertEqual(K.stick_action(127.5, 0, 0, 255), "up")
        self.assertEqual(K.stick_action(127.5, 255, 0, 255), "down")
        # -32768..32767: the axis pushed further wins
        self.assertEqual(K.stick_action(30000, -20000, -32768, 32767), "right")
        self.assertEqual(K.stick_action(20000, -30000, -32768, 32767), "up")
        self.assertIsNone(K.stick_action(16000, -16000, -32768, 32767))

    def test_stick_with_a_broken_range(self):
        self.assertIsNone(K.stick_action(10, 10, 5, 5))
        self.assertIsNone(K.stick_action(10, 10, 9, 1))
        self.assertIsNone(K.stick_action("x", 0, 0, 255))
        self.assertIsNone(K.stick_action(None, 0, 0, 255))

    def test_only_directions_repeat(self):
        self.assertEqual(K.REPEATING, frozenset(("up", "down", "left", "right")))


# ---------------------------------------------------------------- repeat timing (4.2)

class Repeat(unittest.TestCase):
    def test_numbers(self):
        self.assertEqual([K.repeat_delay_ms(n) for n in range(9)], [380, 110, 95, 80, 65, 50, 50, 50, 50])
        self.assertEqual(K.repeat_delay_ms(10 ** 6), 50)
        self.assertEqual(K.repeat_delay_ms(-3), 380)
        self.assertEqual(K.repeat_delay_ms(None), 380)

    def test_never_below_50_and_never_rising(self):
        last = None
        for n in range(200):
            d = K.repeat_delay_ms(n)
            self.assertGreaterEqual(d, 50)
            if last is not None:
                self.assertLessEqual(d, last)
            last = d

    @unittest.skipIf(M is None, "the shared names are not there yet")
    def test_same_numbers_as_the_game_menu(self):
        self.assertEqual((K.REPEAT_DELAY_MS, K.REPEAT_START_MS, K.REPEAT_MIN_MS, K.REPEAT_STEP_MS),
                         (M.REPEAT_DELAY_MS, M.REPEAT_START_MS, M.REPEAT_MIN_MS, M.REPEAT_STEP_MS))


# ---------------------------------------------------------------- the virtual pad (4.4)

class VirtualPad(unittest.TestCase):
    def test_the_store_clients_virtual_pad_is_ignored(self):
        self.assertTrue(K.ignored(0x28DE, 0x11FF))
        self.assertTrue(K.ignored("28de", "11ff"))
        self.assertTrue(K.ignored("28DE\n", "11FF\n"))

    def test_real_pads_are_not(self):
        self.assertFalse(K.ignored(0x28DE, 0x1102))
        self.assertFalse(K.ignored(0x1234, 0x11FF))
        self.assertFalse(K.ignored(0x045E, 0x0B12))
        self.assertFalse(K.ignored("zz", "11ff"))
        self.assertFalse(K.ignored(None, None))


# ---------------------------------------------------------------- the Home rule (4.1, 4.4, 8.4)

class HomeRule(unittest.TestCase):
    def test_outside_a_game_it_shows_at_once(self):
        for setting in ("hold", "game", "nonsense", None):
            self.assertEqual(K.home_decision(False, setting, 0), "show")

    def test_in_a_game_it_must_be_held_one_second(self):
        self.assertEqual(K.HOME_HOLD_MS, 1000)
        self.assertEqual(K.home_decision(True, "hold", 0), "wait")
        self.assertEqual(K.home_decision(True, "hold", 999), "wait")
        self.assertEqual(K.home_decision(True, "hold", 999.9), "wait")
        self.assertEqual(K.home_decision(True, "hold", 1000), "show")
        self.assertEqual(K.home_decision(True, "hold", 5000), "show")

    def test_leave_it_to_the_game(self):
        for held in (0, 1000, 60000):
            self.assertEqual(K.home_decision(True, "game", held), "ignore")

    def test_unknown_setting_counts_as_hold_and_bad_times_as_zero(self):
        self.assertEqual(K.home_decision(True, "", 200), "wait")
        self.assertEqual(K.home_decision(True, None, 1200), "show")
        self.assertEqual(K.home_decision(True, "hold", None), "wait")
        self.assertEqual(K.home_decision(True, "hold", float("nan")), "wait")

    @unittest.skipIf(M is None, "the shared names are not there yet")
    def test_same_values_as_the_look_key(self):
        self.assertEqual((K.PAD_HOME_HOLD, K.PAD_HOME_GAME), (M.PAD_HOME_HOLD, M.PAD_HOME_GAME))
        self.assertEqual(K.HOME_HOLD_MS, M.HOME_HOLD_MS)
        self.assertEqual(M.HOME_KEYS["home.pad_home"][0], K.PAD_HOME_HOLD)


# ---------------------------------------------------------------- the bytes of the kernel mask

class MaskBytes(unittest.TestCase):
    def test_request_number(self):
        # _IOW('E', 0x93, 16 bytes): direction write (1) << 30, size << 16, type << 8, number
        self.assertEqual(D.EVIOCSMASK, (1 << 30) | (16 << 16) | (ord("E") << 8) | 0x93)
        self.assertEqual(D.EVIOCSMASK, 0x40104593)

    def test_key_bitmap_holds_home_only(self):
        bits = D.key_bitmap([K.BTN_MODE])
        self.assertEqual(len(bits), 96)
        if sys.byteorder == "little":
            want = bytearray(96)
            want[0x13c // 8] = 1 << (0x13c % 8)          # byte 39, bit 4
            self.assertEqual(bits, bytes(want))
            self.assertEqual(bits[39], 0x10)
        self.assertEqual(sum(bin(b).count("1") for b in bits), 1)

    def test_key_bitmap_leaves_out_bad_codes(self):
        self.assertEqual(D.key_bitmap([-1, 0x300, 10 ** 6, "x", None, True]), bytes(96))
        self.assertEqual(sum(bin(b).count("1") for b in D.key_bitmap(range(0x300))), 0x300)

    def test_type_bitmap_lets_key_events_through_only(self):
        bits = D.type_bitmap([K.EV_KEY])
        self.assertEqual(len(bits), 8)
        if sys.byteorder == "little":
            self.assertEqual(bits, b"\x02" + bytes(7))

    def test_mask_struct(self):
        packed = D.mask_struct(1, 96, 0x1122334455667788)
        self.assertEqual(len(packed), 16)
        self.assertEqual(struct.unpack("=IIQ", packed), (1, 96, 0x1122334455667788))
        if sys.byteorder == "little":
            self.assertEqual(packed, b"\x01\x00\x00\x00\x60\x00\x00\x00" + bytes.fromhex("8877665544332211"))

    def test_requests(self):
        reqs = D.mask_requests()
        self.assertEqual([t for t, _b in reqs], [K.EV_KEY, 0])
        self.assertEqual(reqs[0][1], D.key_bitmap([K.BTN_MODE]))
        self.assertEqual(reqs[1][1], D.type_bitmap([K.EV_KEY]))


class OpenMasked(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="yutupad-")
        self.dev = os.path.join(self.tmp, "dev")
        os.makedirs(os.path.join(self.dev, "input"))
        self.node = os.path.join(self.dev, "input", "event5")
        with open(self.node, "wb"):
            pass
        self.opened = []
        self.calls = []

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def opener(self, path, flags):
        fd = os.open(path, flags)
        self.opened.append((path, flags, fd))
        return fd

    def ioctl(self, fd, request, arg):
        ev_type, size, address = struct.unpack("=IIQ", arg)
        self.calls.append((fd, request, ev_type, size, ctypes.string_at(address, size)))
        return 0

    def assertClosed(self, fd):
        with self.assertRaises(OSError) as cm:
            os.fstat(fd)
        self.assertEqual(cm.exception.errno, errno.EBADF)

    def test_sets_both_masks_with_the_exact_bytes(self):
        fd = D.open_masked(self.node, self.opener, self.ioctl, dev_root=self.dev, need_char=False)
        try:
            self.assertEqual([c[1] for c in self.calls], [0x40104593, 0x40104593])
            self.assertEqual([(c[2], c[3]) for c in self.calls], [(1, 96), (0, 8)])
            self.assertEqual(self.calls[0][4], D.key_bitmap([0x13c]))
            self.assertEqual(self.calls[1][4], D.type_bitmap([1]))
            self.assertTrue(all(c[0] == fd for c in self.calls))
            flags = self.opened[0][1]
            self.assertEqual(flags & (os.O_WRONLY | os.O_RDWR), 0)
            self.assertTrue(flags & os.O_NONBLOCK)
            self.assertTrue(flags & os.O_CLOEXEC)
            self.assertTrue(flags & os.O_NOFOLLOW)
        finally:
            os.close(fd)

    def test_a_plain_file_is_not_a_device(self):
        with self.assertRaises(OSError) as cm:
            D.open_masked(self.node, self.opener, self.ioctl, dev_root=self.dev)
        self.assertEqual(cm.exception.errno, errno.ENODEV)
        self.assertEqual(self.calls, [])
        self.assertClosed(self.opened[0][2])

    def test_a_failed_mask_closes_the_file(self):
        def failing(fd, request, arg):
            raise OSError(errno.EINVAL, "no mask here")
        with self.assertRaises(OSError):
            D.open_masked(self.node, self.opener, failing, dev_root=self.dev, need_char=False)
        self.assertClosed(self.opened[0][2])

    def test_paths_outside_the_input_folder_are_refused_before_opening(self):
        outside = os.path.join(self.tmp, "event5")
        with open(outside, "wb"):
            pass
        for path in (outside, os.path.join(self.dev, "input", "..", "event5"),
                     os.path.join(self.dev, "input", "-event5"), os.path.join(self.dev, "input", "mouse0"),
                     os.path.join(self.dev, "input", "event5", ".."), "", None, 5):
            with self.assertRaises(OSError):
                D.open_masked(path, self.opener, self.ioctl, dev_root=self.dev, need_char=False)
        self.assertEqual(self.opened, [])

    def test_a_link_is_not_followed(self):
        link = os.path.join(self.dev, "input", "event6")
        os.symlink(self.node, link)
        with self.assertRaises(OSError):
            D.open_masked(link, self.opener, self.ioctl, dev_root=self.dev, need_char=False)
        self.assertEqual(self.calls, [])


# ---------------------------------------------------------------- a fake /sys tree

class FakeSys(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="yutupad-")
        self.sys = os.path.join(self.tmp, "sys")
        self.dev = os.path.join(self.tmp, "dev")
        os.makedirs(os.path.join(self.sys, "class", "input"))
        os.makedirs(os.path.join(self.dev, "input"))

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def add(self, name, caps=PAD_CAPS, vendor="1234\n", product="5678\n", node=True):
        device = os.path.join(self.sys, "class", "input", name, "device")
        os.makedirs(os.path.join(device, "capabilities"))
        os.makedirs(os.path.join(device, "id"))
        for rel, text in (("capabilities/key", caps), ("id/vendor", vendor), ("id/product", product)):
            if text is not None:
                with open(os.path.join(device, rel), "w", encoding="utf-8") as fh:
                    fh.write(text)
        if node:
            with open(os.path.join(self.dev, "input", name), "wb"):
                pass

    def nodes(self):
        return D.pad_nodes(self.sys, self.dev)

    def test_pads_found_in_number_order(self):
        self.add("event10", vendor="0abc\n", product="00ff\n")
        self.add("event3")
        self.add("event4", caps=KEYBOARD_CAPS)                  # a keyboard: no South button
        self.assertEqual(self.nodes(), [(os.path.join(self.dev, "input", "event3"), 0x1234, 0x5678),
                                        (os.path.join(self.dev, "input", "event10"), 0x0ABC, 0x00FF)])

    def test_the_virtual_pad_is_left_out(self):
        self.add("event7", vendor="28de\n", product="11ff\n")
        self.add("event8", vendor="28de\n", product="1102\n")
        self.assertEqual([n[0] for n in self.nodes()], [os.path.join(self.dev, "input", "event8")])

    def test_broken_and_odd_entries_are_skipped(self):
        self.add("event1", caps="zz top\n")
        self.add("event2", caps=" ".join(["ffffffffffffffff"] * 200))
        self.add("event5", caps=None)
        self.add("event6", vendor=None)
        self.add("event9", product="not hex\n")
        self.add("event11", node=False)                          # no event file
        self.add("-event12")
        self.add("event13x")
        self.add("js0")
        self.add("event14", caps="\xff\xfe binary")
        self.add("event15", caps="")
        os.symlink(os.path.join(self.tmp, "elsewhere"), os.path.join(self.dev, "input", "event16x"))
        self.add("event16", node=False)
        os.symlink(os.path.join(self.tmp, "elsewhere"), os.path.join(self.dev, "input", "event16"))
        self.add("event17")
        self.assertEqual(self.nodes(), [(os.path.join(self.dev, "input", "event17"), 0x1234, 0x5678)])

    def test_a_folder_where_a_file_should_be(self):
        self.add("event2", caps=None)
        os.makedirs(os.path.join(self.sys, "class", "input", "event2", "device", "capabilities", "key"))
        self.assertEqual(self.nodes(), [])

    def test_at_most_sixteen(self):
        for i in range(20):
            self.add("event%d" % i)
        found = self.nodes()
        self.assertEqual(len(found), 16)
        self.assertEqual(found[-1][0], os.path.join(self.dev, "input", "event15"))

    def test_missing_tree(self):
        self.assertEqual(D.pad_nodes(os.path.join(self.tmp, "nothing"), self.dev), [])

    def test_capability_words(self):
        self.assertTrue(D.has_key_capability(PAD_CAPS, K.BTN_SOUTH))
        self.assertTrue(D.has_key_capability(PAD_CAPS, K.BTN_MODE))
        self.assertFalse(D.has_key_capability(PAD_CAPS, 0x132))     # bit 50 of 0x7fdb... is clear
        self.assertFalse(D.has_key_capability(KEYBOARD_CAPS, K.BTN_SOUTH))
        self.assertFalse(D.has_key_capability("1", K.BTN_SOUTH))
        self.assertFalse(D.has_key_capability(None, K.BTN_SOUTH))
        # 32-bit words: BTN_SOUTH is word 9, bit 16
        self.assertTrue(D.has_key_capability("10000 " + " ".join(["0"] * 9), K.BTN_SOUTH, word_bits=32))


# ---------------------------------------------------------------- recorded events

class RecordedEvents(unittest.TestCase):
    RECORD = (event(K.EV_KEY, K.BTN_MODE, 1) + event(0, 0, 0)
              + event(K.EV_ABS, K.ABS_X, 32000) + event(0, 0, 0)
              + event(K.EV_ABS, K.ABS_HAT0Y, -1) + event(K.EV_ABS, K.ABS_HAT0Y, 0)
              + event(K.EV_KEY, K.BTN_SOUTH, 1) + event(K.EV_KEY, K.BTN_SOUTH, 2)
              + event(K.EV_KEY, K.BTN_SOUTH, 0)
              + event(K.EV_KEY, K.BTN_MODE, 0, sec=1700000001, usec=300000) + event(0, 0, 0))

    def test_size(self):
        self.assertEqual(K.EVENT_SIZE, 24)

    def test_decode(self):
        self.assertEqual(D.parse_events(self.RECORD), [
            (1, 0x13c, 1), (0, 0, 0), (3, 0, 32000), (0, 0, 0), (3, 0x11, -1), (3, 0x11, 0),
            (1, 0x130, 1), (1, 0x130, 2), (1, 0x130, 0), (1, 0x13c, 0), (0, 0, 0)])
        self.assertEqual(K.decode_events(bytearray(self.RECORD)), D.parse_events(self.RECORD))

    def test_cut_off_record_is_left_out(self):
        self.assertEqual(D.parse_events(self.RECORD[:24 * 2 + 23]), [(1, 0x13c, 1), (0, 0, 0)])
        self.assertEqual(D.parse_events(b""), [])
        self.assertEqual(D.parse_events(b"\x00" * 23), [])
        self.assertEqual(D.parse_events(None), [])
        self.assertEqual(D.parse_events("text"), [])

    def test_a_huge_read_is_capped(self):
        self.assertEqual(len(K.decode_events(event(0, 0, 0) * (K.MAX_EVENTS + 50))), K.MAX_EVENTS)

    def test_actions(self):
        acts = [K.action_for_event(t, c, v) for t, c, v in D.parse_events(self.RECORD)]
        self.assertEqual([a for a in acts if a], ["home", "up", "open"])

    def test_home_changes_and_hold_time(self):
        events = D.parse_events(self.RECORD)
        self.assertEqual(D.home_changes(events), [True, False])
        self.assertEqual(D.home_changes([(1, 0x13c, 2), (1, 0x130, 1), "junk", (1,)]), [])
        # the record's own times: pressed at .250 s, let go 1.050 s later
        times = [struct.unpack_from("=qq", self.RECORD, i * 24) for i in (0, 9)]
        held_ms = ((times[1][0] - times[0][0]) * 1000000 + times[1][1] - times[0][1]) / 1000.0
        self.assertEqual(held_ms, 1050.0)
        self.assertEqual(K.home_decision(True, "hold", held_ms), "show")
        self.assertEqual(K.home_decision(True, "hold", held_ms - 100), "wait")


# ---------------------------------------------------------------- the diamond hints (3.7, 4.3)

class Glyphs(unittest.TestCase):
    def test_diamond_places_and_fill(self):
        dots = G.diamond("south", 24)
        self.assertEqual(len(dots), 4)
        north, east, south, west = dots
        self.assertEqual([d.filled for d in dots], [False, False, True, False])
        self.assertEqual((north.cx, north.cy), (12.0, 4.0))
        self.assertEqual((east.cx, east.cy), (20.0, 12.0))
        self.assertEqual((south.cx, south.cy), (12.0, 20.0))
        self.assertEqual((west.cx, west.cy), (4.0, 12.0))
        self.assertEqual({d.r for d in dots}, {4.0})

    def test_dots_inside_and_never_touching(self):
        for size in (14, 18, 24, 40):
            dots = G.diamond("north", size)
            for d in dots:
                self.assertGreaterEqual(d.cx - d.r, 0)
                self.assertGreaterEqual(d.cy - d.r, 0)
                self.assertLessEqual(d.cx + d.r, size)
                self.assertLessEqual(d.cy + d.r, size)
            for i in range(4):
                for j in range(i + 1, 4):
                    a, b = dots[i], dots[j]
                    gap = ((a.cx - b.cx) ** 2 + (a.cy - b.cy) ** 2) ** 0.5 - a.r - b.r
                    self.assertGreater(gap, 0.5, (size, i, j))

    def test_each_place_fills_its_own_dot(self):
        for i, place in enumerate(("north", "east", "south", "west")):
            self.assertEqual([d.filled for d in G.diamond(place, 14)], [k == i for k in range(4)])
        self.assertEqual([d.filled for d in G.diamond("centre", 14)], [False] * 4)

    def test_never_under_14_px(self):
        self.assertEqual(G.diamond("east", 6), G.diamond("east", 14))
        self.assertEqual(G.bar("left", -1), G.bar("left", 14))
        self.assertEqual(G.bar("right", "big"), G.bar("right", 14))

    def test_two_small_bars_side_by_side(self):
        for size in (14, 18, 24, 40):
            left, right = G.bar("left", size), G.bar("right", size)
            for b in (left, right):
                self.assertAlmostEqual(b.y + b.h / 2, size / 2)
                self.assertEqual(b.radius, b.h / 2)
                self.assertGreater(b.w, 1.5 * b.h)                  # a bar, not a dot
            self.assertEqual(left.x, 0.0)
            self.assertAlmostEqual(right.x + right.w, size)
            self.assertGreater(right.x - (left.x + left.w), 2.0)    # the gap outlives the outline's line

    def test_a_bar_names_the_one_beside_it(self):
        left, right = G.bar("left", 24), G.bar("right", 24)
        self.assertEqual(left.other, right._replace(other=None))
        self.assertEqual(right.other, left._replace(other=None))

    def test_home_pad_hints(self):
        hints = G.pad_hints("home")
        self.assertEqual([h.word for h in hints], ["Open", "Back", "Options", "Search", "Menu", "Quick settings"])
        filled = [[d.filled for d in h.glyph].index(True) for h in hints[:4]]
        self.assertEqual(filled, [2, 1, 3, 0])                 # south, east, west, north
        self.assertIsInstance(hints[4].glyph, G.Bar)
        self.assertIsInstance(hints[5].glyph, G.Bar)
        self.assertEqual(hints[4].glyph, G.bar("right"))        # Start
        self.assertEqual(hints[5].glyph, G.bar("left"))         # View
        self.assertEqual(G.pad_hints("no such screen"), hints)

    def test_no_two_pad_hints_look_the_same(self):
        for context in G.CONTEXTS:
            # Without .other too: a renderer that draws only the filled bar must still show two different places.
            for plain in (False, True):
                drawn = [h.glyph._replace(other=None) if plain and isinstance(h.glyph, G.Bar) else h.glyph
                         for h in G.pad_hints(context, 24)]
                self.assertEqual(len(set(drawn)), len(drawn), (context, plain))

    def test_other_pad_hints(self):
        self.assertEqual([h.word for h in G.pad_hints("sheet")], ["Open", "Back"])
        self.assertEqual([h.word for h in G.pad_hints("search")], ["Open", "Back", "Options"])
        self.assertEqual([h.word for h in G.pad_hints("move")], ["Drop", "Back"])

    def test_pad_hints_draw_no_letters(self):
        for context in G.CONTEXTS:
            for h in G.pad_hints(context):
                self.assertNotIsInstance(h.glyph, str)

    def test_key_hints(self):
        self.assertEqual(tuple(tuple(h) for h in G.key_hints("home")), G.KEY_HINTS)
        self.assertEqual([tuple(h) for h in G.key_hints("search")], [("Enter", "Open"), ("Esc", "Back")])
        self.assertEqual([tuple(h) for h in G.key_hints("move")], [("Enter", "Drop"), ("Esc", "Back")])

    @unittest.skipIf(M is None, "the shared names are not there yet")
    def test_same_words_as_the_game_menu(self):
        self.assertEqual((G.WORD_OPEN, G.WORD_BACK, G.WORD_OPTIONS, G.WORD_SEARCH, G.WORD_MENU, G.WORD_QUICK),
                         (M.HINT_OPEN, M.HINT_BACK, M.HINT_OPTIONS, M.HINT_SEARCH, M.HINT_MENU, M.HINT_QUICK))
        self.assertEqual(G.KEY_HINTS, M.KEY_HINTS)
        self.assertEqual(G.MIN_SIZE, M.MIN_TEXT_PX)


if __name__ == "__main__":
    unittest.main()
