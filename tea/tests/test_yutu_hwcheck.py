#!/usr/bin/env python3
"""Tests for yutu-hwcheck with a fake /proc and /sys tree and made-up pad events."""

import datetime
import importlib.machinery
import importlib.util
import os
import struct
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "bin", "yutu-hwcheck")
loader = importlib.machinery.SourceFileLoader("yutu_hwcheck", SCRIPT)
spec = importlib.util.spec_from_loader("yutu_hwcheck", loader)
H = importlib.util.module_from_spec(spec)
loader.exec_module(H)


def w(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def pad_tree(root, ev="event7", keys="7fff000000000000 0 0 0 0", absb="3003f"):
    dev = os.path.join(root, "class", "input", ev, "device")
    w(os.path.join(dev, "capabilities", "key"), keys + "\n")
    w(os.path.join(dev, "capabilities", "abs"), absb + "\n")
    w(os.path.join(dev, "name"), "Test Pad\n")
    w(os.path.join(dev, "id", "vendor"), "1234\n")
    w(os.path.join(dev, "id", "product"), "abcd\n")


class Startup(unittest.TestCase):
    def test_seconds(self):
        self.assertEqual(H.startup_seconds("Startup finished in 3.1s (kernel) + 40.2s (userspace) = 43.312s"), 43.3)
        self.assertEqual(H.startup_seconds("Startup finished in 1min 3.5s (kernel) + ... = 2min 43.100s\n"
                                           "graphical.target reached"), 163.1)
        self.assertEqual(H.startup_seconds("... = 850ms"), 0.8)
        self.assertIsNone(H.startup_seconds("Bootup is not yet finished"))

    def test_waits_for_boot_to_finish(self):
        calls = []

        def runner(argv, timeout=60):
            calls.append(argv)
            if argv[1] == "time":
                return (1, "Bootup is not yet finished") if len(calls) < 3 else (0, "Startup ... = 10.0s")
            return 0, "graphical.target @10s"
        r = H.startup(runner, sleep=lambda s: None)
        self.assertEqual(r["seconds"], 10.0)


class BrokenReportTool(unittest.TestCase):
    def test_says_that_private_details_stay_in(self):
        with tempfile.TemporaryDirectory() as tmp:
            damaged = os.path.join(tmp, "yutu-report")
            w(damaged, "this is not python (")
            for path in (damaged, os.path.join(tmp, "nothing-here")):
                said = []
                with mock.patch.object(H, "say", said.append):
                    self.assertIsNone(H.load_report_tool(path))
                self.assertEqual(len(said), 1, said)
                self.assertIn("NOT removed", said[0])
                self.assertIn("not copied to a USB stick", said[0])


class Idle(unittest.TestCase):
    def test_meminfo(self):
        m = H.meminfo("MemTotal: 16000000 kB\nMemAvailable: 12000000 kB\nSwapTotal: 4000 kB\nSwapFree: 1952 kB\n")
        self.assertEqual(m, {"total_mb": 15625, "used_mb": 3906, "swap_used_mb": 2})

    def test_busy_percent(self):
        a = H.cpu_times("cpu  100 0 100 700 100 0 0 0 0 0\ncpu0 ...")
        b = H.cpu_times("cpu  110 0 110 1580 100 0 0 0 0 0\n")
        self.assertEqual(H.busy_percent(a, b), 2.2)

    def test_busiest(self):
        before = {1: ("a", 100), 2: ("menu", 50), 3: ("gone", 1)}
        after = {1: ("a", 100), 2: ("menu", 80), 4: ("new", 9)}
        self.assertEqual(H.busiest(before, after, seconds=30, hz=100), [(1.0, "menu", 2)])

    def test_idle_check_with_fake_proc(self):
        with tempfile.TemporaryDirectory() as d:
            w(os.path.join(d, "stat"), "cpu  1 0 1 98 0 0 0 0\n")
            w(os.path.join(d, "meminfo"), "MemTotal: 2048000 kB\nMemAvailable: 1024000 kB\n")
            w(os.path.join(d, "42", "stat"), "42 (yutu terrace) S " + " ".join(["0"] * 9) + " 5 5 0\n")
            r = H.idle_check(show_menu=False, settle=0, seconds=1, runner=lambda a, timeout=60: (0, ""),
                             sleep=lambda s: None, proc=d)
        self.assertEqual(r["mem"]["used_mb"], 1000)
        self.assertEqual(r["busy"], 0.0)
        self.assertIn("as it is", r["notes"][0])


class Pad(unittest.TestCase):
    def test_bits(self):
        self.assertEqual(H.bits("1 0"), {64})
        self.assertEqual(H.bits("3"), {0, 1})

    def test_finds_pad_and_skips_keyboard(self):
        with tempfile.TemporaryDirectory() as d:
            pad_tree(d)                                    # 0x130..0x13e set in word 4 (bits 304..318)
            kb = os.path.join(d, "class", "input", "event2", "device")
            w(os.path.join(kb, "capabilities", "key"), "fffffffffffffffe\n")
            w(os.path.join(kb, "name"), "Keyboard\n")
            pads = H.find_pads(sys_root=d, dev_root="/dev")
        self.assertEqual(len(pads), 1)
        p = pads[0]
        self.assertEqual(p["name"], "Test Pad")
        self.assertEqual(p["node"], "/dev/input/event7")
        self.assertIn(0x130, p["buttons"])
        self.assertIn(0x13e, p["buttons"])
        self.assertEqual(p["axes"], [0, 1, 2, 3, 4, 5, 0x10, 0x11])

    def test_wanted_names_have_no_maker_letters(self):
        want = H.wanted({"buttons": [0x130, 0x13c], "axes": [0, 0x10]})
        self.assertEqual(want[("key", 0x130)], "bottom face button")
        self.assertEqual(want[("hat", 0x10, -1)], "d-pad left")
        self.assertEqual(len(want), 5)

    def test_seen_from_events(self):
        ranges = {0: (-32768, 32767), 2: (0, 255)}
        rest = {0: 0, 2: 0}
        ev = [(1, 0x130, 1), (1, 0x131, 0), (3, 0x11, -1), (3, 0, 4000), (3, 2, 200)]
        seen = H.seen_from(ev, ranges, rest)
        self.assertEqual(seen, {("key", 0x130), ("hat", 0x11, -1), ("axis", 2)})
        self.assertIn(("axis", 0), H.seen_from([(3, 0, -30000)], ranges, rest))

    def test_decode(self):
        data = struct.pack(H.EVENT_FORMAT, 1, 2, 1, 0x130, 1) + struct.pack(H.EVENT_FORMAT, 1, 2, 0, 0, 0)
        self.assertEqual(H.decode(data), [(1, 0x130, 1), (0, 0, 0)])

    def test_open_failure_is_reported(self):
        res = H.pad_check({"node": "/nonexistent/event99", "name": "x", "buttons": [0x130], "axes": []}, seconds=1)
        self.assertIn("could not open", res["error"])


class Health(unittest.TestCase):
    def test_temperatures_hottest_first_and_nonsense_dropped(self):
        with tempfile.TemporaryDirectory() as d:
            hw = os.path.join(d, "class", "hwmon", "hwmon0")
            w(os.path.join(hw, "name"), "k10temp\n")
            w(os.path.join(hw, "temp1_input"), "45500\n")
            w(os.path.join(hw, "temp1_label"), "Tctl\n")
            w(os.path.join(hw, "temp2_input"), "-273000\n")
            tz = os.path.join(d, "class", "thermal", "thermal_zone0")
            w(os.path.join(tz, "type"), "acpitz\n")
            w(os.path.join(tz, "temp"), "51000\n")
            self.assertEqual(H.temperatures(d), [("acpitz (thermal_zone0)", 51.0), ("k10temp Tctl", 45.5)])

    def test_health_lines(self):
        def runner(argv, timeout=60):
            if argv[0] == "journalctl":
                return 0, "[    1.2] kernel: ACPI Error: x\n[    3.4] kernel: nvme: y\n"
            return 0, "systemd-loop@sr0.service loaded failed failed x\n"
        with tempfile.TemporaryDirectory() as d:
            hl = H.health(runner, sys_root=d)
        s = H.summary(None, None, None, hl)
        self.assertIn("Hottest sensor at idle: none readable", s)
        self.assertIn("Kernel errors this start: 2; failed services: systemd-loop@sr0.service", s)
        text = H.build(None, None, None, datetime.datetime(2026, 1, 1), hl)
        self.assertIn("== Health", text)
        self.assertIn("ACPI Error", text)


    def test_disk_health(self):
        from unittest import mock
        with mock.patch.object(H.shutil, "which", return_value="/usr/bin/smartctl"):
            ok = lambda argv, timeout=60: (0, "SMART overall-health self-assessment test result: PASSED\n")
            bad = lambda argv, timeout=60: (8, "SMART overall-health self-assessment test result: FAILED!\n")
            nvme = lambda argv, timeout=60: (0, "SMART Health Status: OK\n")
            self.assertEqual(H.disk_health(ok, "/dev/sda"), "PASSED")
            self.assertEqual(H.disk_health(nvme, "/dev/nvme0n1"), "PASSED")
            self.assertIn("FAILING", H.disk_health(bad, "/dev/sda"))
            perm = lambda argv, timeout=60: (2, "Smartctl open device: /dev/sda failed: Permission denied\n")
            self.assertIn("sudo", H.disk_health(perm, "/dev/sda"))

    def test_disks_skips_zram_and_cd(self):
        def runner(argv, timeout=60):
            if argv[0] == "lsblk":
                return 0, "sda disk 0\nzram0 disk 0\nsr0 rom 1\nsdb disk 1\n"
            return 0, "SMART overall-health self-assessment test result: PASSED\n"
        dk = H.disks(runner, root="/")
        self.assertEqual([n for n, _h in dk["health"]], ["sda", "sdb"])
        self.assertIsNotNone(dk["root_free"])
        hl = {"temps": [], "kernel_errors": [], "failed": [], "disks": dk}
        self.assertTrue(any(l.startswith("Disk: ") and "GB free of" in l for l in H.summary(None, None, None, hl)))


class StartupWaiting(unittest.TestCase):
    def test_waiting_units_running_first(self):
        text = "12 slow.service start waiting\n7 stuck.service start running\n"
        self.assertEqual(H.waiting_units(text), ["stuck.service", "slow.service"])
        self.assertEqual(H.waiting_units("No jobs running.\n"), [])

    def test_waiting_in_report(self):
        start = {"seconds": None, "time": "Bootup is not yet finished", "chain": "c", "history": "",
                 "waiting": ["stuck.service"], "blame": ["1min 2s stuck.service"]}
        self.assertIn("Start-up still waiting on: stuck.service", H.summary(start, None, None))
        text = H.build(start, None, None, datetime.datetime(2026, 1, 1))
        self.assertIn("Longest to start (systemd-analyze blame):", text)

class Report(unittest.TestCase):
    def test_summary_lines(self):
        start = {"seconds": 43.3, "time": "t", "chain": "c", "history": ""}
        idle = {"busy": 1.5, "mem": {"total_mb": 16000, "used_mb": 1800, "swap_used_mb": 0}, "top": [],
                "gpu": [], "notes": ["game menu shown"], "menu_stats": "", "seconds": 30}
        pad = {"name": "Test Pad", "id": "1:2", "node": "/dev/input/event7"}
        res = {"want": {("key", 0x130): "bottom face button", ("key", 0x131): "right face button"},
               "seen": {("key", 0x130)}, "grabbed": True}
        s = H.summary(start, idle, [(pad, res)])
        self.assertEqual(s[0], "Start-up time: 43.3 s")
        self.assertIn("1800 MB of 16000 MB", s[1])
        self.assertIn("1.5 %", s[2])
        self.assertIn("1 of 2 seen; NOT SEEN: right face button", s[3])
        self.assertIn("NONE SEEN", H.summary(None, None, [])[-1])
        text = H.build(start, idle, [(pad, res)], datetime.datetime(2026, 12, 25, 9, 0))
        self.assertIn("  ok   bottom face button", text)
        self.assertIn("  --   right face button", text)

    def test_disconnected_pad_keeps_results(self):
        pad = {"name": "P", "id": "1:2", "node": "/dev/input/event7"}
        res = {"want": {("key", 0x130): "bottom face button"}, "seen": {("key", 0x130)}, "gone": True}
        self.assertIn("1 of 1 seen (the pad disconnected", H.summary(None, None, [(pad, res)])[-1])
        self.assertIn("disconnected during the test", H.build(None, None, [(pad, res)], datetime.datetime(2026, 1, 1)))

    def test_interpreter_shows_script(self):
        with tempfile.TemporaryDirectory() as d:
            w(os.path.join(d, "9", "stat"), "9 (python3) S " + " ".join(["0"] * 9) + " 1 1 0\n")
            w(os.path.join(d, "9", "cmdline"), "python3\0-I\0/usr/local/bin/yutu-bar\0")
            self.assertEqual(H.proc_ticks(d)[9][0], "python3 yutu-bar")

    def test_save_to_folder(self):
        with tempfile.TemporaryDirectory() as d:
            kind, path = H.save("hello\n", "x.txt", os.path.join(d, "out"), None, d)
            with open(path) as f:
                self.assertEqual(f.read(), "hello\n")
        self.assertEqual(kind, "folder")

    def test_out_folder_checked_before_measuring(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            afile = os.path.join(d, "afile")
            w(afile, "x")
            self.assertIsNone(H.folder_problem(d))
            self.assertIsNone(H.folder_problem(os.path.join(d, "new", "deeper")))   # made when saving
            self.assertEqual(H.folder_problem(afile), "%s is a file, not a folder" % afile)
            self.assertEqual(H.folder_problem(os.path.join(afile, "x")), "%s is a file, not a folder" % afile)
            with mock.patch.object(H, "startup") as startup, mock.patch("sys.stderr") as err:
                self.assertEqual(H.main(["--out", afile]), 2)
            startup.assert_not_called()                     # nothing measured, no minutes wasted
            self.assertIn("cannot save the report there", "".join(c.args[0] for c in err.write.call_args_list))

    def test_save_failure_prints_the_report_instead(self):
        from unittest import mock
        import io
        out = io.StringIO()
        with mock.patch.object(H, "startup", return_value={}), \
                mock.patch.object(H, "idle_check", return_value={}), \
                mock.patch.object(H, "health", return_value={}), \
                mock.patch.object(H, "build", return_value="THE REPORT\n"), \
                mock.patch.object(H, "summary", return_value=[]), \
                mock.patch.object(H, "load_report_tool", return_value=None), \
                mock.patch.object(H, "save", side_effect=OSError(28, "No space left on device")), \
                mock.patch("sys.stdout", out):
            self.assertEqual(H.main(["--no-pad", "--no-menu"]), 1)
        self.assertIn("Could not save the report (no space left on device)", out.getvalue())
        self.assertTrue(out.getvalue().endswith("THE REPORT\n"))

    def test_broken_report_tool_is_not_fatal(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            broken = os.path.join(d, "yutu-report")
            w(broken, "raise RuntimeError('half-copied file')\n")
            with mock.patch.object(H, "say") as say:
                self.assertIsNone(H.load_report_tool(broken))
            self.assertIn("could not be loaded (half-copied file)", say.call_args[0][0])

    def test_report_tool_loads_and_scrubs(self):
        rep = H.load_report_tool()
        self.assertIsNotNone(rep)
        self.assertNotIn("aa:bb:cc:dd:ee:ff", H.scrub("addr aa:bb:cc:dd:ee:ff\n", rep))


if __name__ == "__main__":
    unittest.main()
