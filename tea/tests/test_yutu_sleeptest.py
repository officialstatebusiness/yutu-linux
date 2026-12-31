#!/usr/bin/env python3
"""yutu-sleeptest with a fake rtcwake and journalctl (nothing sleeps)."""

import os
import stat
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "bin", "yutu-sleeptest")


def w(path, text, exe=False):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    if exe:
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)


class SleepTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        self.bin = os.path.join(d, "bin")
        self.drm = os.path.join(d, "drm")
        w(os.path.join(self.drm, "card0/device/vendor"), "0x10de")
        w(os.path.join(self.bin, "rtcwake"), "#!/bin/sh\necho x >> %s/count\n" % d, exe=True)
        w(os.path.join(self.bin, "sleep"), "#!/bin/sh\nexit 0\n", exe=True)
        self.journal("")

    def tearDown(self):
        self.tmp.cleanup()

    def journal(self, text):
        w(os.path.join(self.bin, "journalctl"), "#!/bin/sh\nprintf '%s'\n" % text, exe=True)

    def run_it(self, *args):
        env = dict(os.environ, PATH=self.bin + ":" + os.environ["PATH"], YUTU_SLEEPTEST_FAKE="1",
                   YUTU_SLEEPTEST_LOG=os.path.join(self.tmp.name, "log"), YUTU_SLEEPTEST_DRM=self.drm)
        return subprocess.run(["bash", SCRIPT] + list(args), capture_output=True, text=True, env=env)

    def cycles_run(self):
        try:
            with open(os.path.join(self.tmp.name, "count")) as f:
                return len(f.read().split())
        except OSError:
            return 0

    def test_needs_yes(self):
        p = self.run_it()
        self.assertEqual(p.returncode, 2)
        self.assertEqual(self.cycles_run(), 0)

    def test_clean_cycles(self):
        p = self.run_it("--yes", "--cycles", "3")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(self.cycles_run(), 3)
        self.assertIn("all 3 cycles woke cleanly", p.stdout)

    def test_driver_error_stops(self):
        self.journal("kernel: NVRM: Xid (PCI:0000:01:00): 79, GPU has fallen off the bus.\\n")
        p = self.run_it("--yes", "--cycles", "5")
        self.assertEqual(p.returncode, 1)
        self.assertEqual(self.cycles_run(), 1)
        self.assertIn("cycle 1: FAILED - graphics errors", p.stdout)

    def test_unreadable_kernel_log_is_not_ok(self):
        w(os.path.join(self.bin, "journalctl"), "#!/bin/sh\necho 'Failed to open journal: Permission denied'\nexit 1\n",
          exe=True)
        p = self.run_it("--yes", "--cycles", "3")
        self.assertEqual(p.returncode, 1)
        self.assertEqual(self.cycles_run(), 1)
        self.assertIn("cycle 1: STOPPED - the kernel log could not be read, so graphics errors cannot be checked: "
                      "Failed to open journal: Permission denied", p.stdout)
        self.assertNotIn("cycle 1: ok", p.stdout)

    def test_bad_numbers(self):
        self.assertEqual(self.run_it("--yes", "--cycles", "0").returncode, 2)
        self.assertEqual(self.run_it("--yes", "--sleep", "2").returncode, 2)


if __name__ == "__main__":
    unittest.main()
