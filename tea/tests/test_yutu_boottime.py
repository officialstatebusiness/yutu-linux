#!/usr/bin/env python3
"""yutu-boottime with a fake systemd-analyze."""
import os
import stat
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "bin", "yutu-boottime")
UNITS = os.path.join(HERE, "..", "systemd")


class BootTime(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.bin = os.path.join(self.tmp.name, "bin")
        os.makedirs(self.bin)
        self.log = os.path.join(self.tmp.name, "log", "boottime.log")

    def tearDown(self):
        self.tmp.cleanup()

    def fake(self, text):
        p = os.path.join(self.bin, "systemd-analyze")
        with open(p, "w") as f:
            f.write("#!/bin/sh\nprintf '%s\\n'\n" % text)
        os.chmod(p, os.stat(p).st_mode | stat.S_IXUSR)

    def run_it(self, *args):
        env = dict(os.environ, PATH=self.bin + ":" + os.environ["PATH"], YUTU_BOOTTIME_LOG=self.log,
                   YUTU_BOOTTIME_WAIT="0")
        return subprocess.run(["bash", SCRIPT] + list(args), capture_output=True, text=True, env=env)

    def test_appends_one_line(self):
        self.fake("Startup finished in 3.2s (firmware) + 1.1s (kernel) + 4.0s (userspace) = 8.3s\n"
                  "graphical.target reached after 4.0s in userspace.")
        self.assertEqual(self.run_it().returncode, 0)
        self.run_it()
        with open(self.log) as f:
            lines = f.read().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn(": 3.2s (firmware) + 1.1s (kernel) + 4.0s (userspace) = 8.3s", lines[0])
        self.assertIn(" kernel ", lines[0])
        self.assertIn("3.2s", self.run_it("--show").stdout)

    def test_unfinished_and_cap(self):
        self.fake("Bootup is not yet finished.")
        os.makedirs(os.path.dirname(self.log))
        with open(self.log, "w") as f:
            f.write("".join("old %d\n" % i for i in range(250)))
        self.run_it()
        with open(self.log) as f:
            lines = f.read().splitlines()
        self.assertEqual(len(lines), 200)
        self.assertIn("not finished", lines[-1])

    def test_timer_is_enabled_by_the_image_and_service_is_not(self):
        with open(os.path.join(UNITS, "yutu-boottime.timer")) as f:
            self.assertIn("WantedBy=timers.target", f.read())
        with open(os.path.join(UNITS, "yutu-boottime.service")) as f:
            self.assertNotIn("WantedBy", f.read())

    def test_service_is_not_a_startup_job_while_it_waits(self):
        # A oneshot waiting for "Startup finished" holds start-up open itself (VM, 25 Dec 2026).
        with open(os.path.join(UNITS, "yutu-boottime.service")) as f:
            types = [l.strip() for l in f if l.startswith("Type=")]
        self.assertEqual(types, ["Type=simple"])


if __name__ == "__main__":
    unittest.main()
