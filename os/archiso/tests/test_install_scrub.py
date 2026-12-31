#!/usr/bin/env python3
"""yutu-install turns on the monthly disk check (btrfs scrub) when the new system's disk is btrfs, and the
check is kept gentle (a read-speed limit) so a game loading at the same time is not starved."""
import configparser
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
INSTALL = os.path.join(HERE, "..", "airootfs", "usr", "local", "bin", "yutu-install")
DROPIN = os.path.join(REPO, "tea", "systemd", "btrfs-scrub@.service.d", "yutu-gentle.conf")
BASH = shutil.which("bash") or "/bin/bash"


def function(name):
    with open(INSTALL) as f:
        t = f.read()
    start = t.index("\n%s() {\n" % name)
    return t[start + 1:t.index("\n}\n", start) + 3]


class Scrub(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="yutu-scrub-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.bin = os.path.join(self.tmp, "bin")
        os.makedirs(self.bin)
        self.target = os.path.join(self.tmp, "target")
        os.makedirs(os.path.join(self.target, "usr", "lib", "systemd", "system"))

    def run_with(self, fstype, timer=True, dry=0):
        with open(os.path.join(self.bin, "findmnt"), "w") as f:
            f.write("#!/bin/sh\necho %s\n" % fstype)
        os.chmod(os.path.join(self.bin, "findmnt"), 0o755)
        if timer:
            open(os.path.join(self.target, "usr", "lib", "systemd", "system", "btrfs-scrub@.timer"), "w").close()
        script = ("set -euo pipefail\nlog() { :; }\nwarn() { echo \"WARN $*\"; }\n"
                  "in_target() { echo \"CALL $*\"; }\n") + function("enable_scrub") + "enable_scrub\necho DONE\n"
        p = subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=30,
                           env={"PATH": self.bin + ":/usr/bin:/bin", "TARGET": self.target, "DRY_RUN": str(dry)})
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("DONE", p.stdout)
        return [line for line in p.stdout.splitlines() if line.startswith("CALL")]

    def test_btrfs_disk_gets_the_monthly_check(self):
        self.assertEqual(self.run_with("btrfs"), ["CALL systemctl enable btrfs-scrub@-.timer"])

    def test_other_disks_do_not(self):
        self.assertEqual(self.run_with("ext4"), [])
        self.assertEqual(self.run_with("xfs"), [])

    def test_no_timer_no_call(self):
        self.assertEqual(self.run_with("btrfs", timer=False), [])
        self.assertEqual(self.run_with("btrfs", timer=False, dry=1), ["CALL systemctl enable btrfs-scrub@-.timer"])

    def test_the_check_is_gentle(self):
        cp = configparser.ConfigParser(strict=False, interpolation=None)
        cp.optionxform = str
        with open(DROPIN) as f:
            cp.read_string(f.read())
        pre = cp["Service"]["ExecStartPre"]
        self.assertTrue(pre.startswith("-/usr/bin/btrfs scrub limit"), pre)   # "-": an older tool never blocks it
        self.assertIn("--all --limit 200m %f", pre)


if __name__ == "__main__":
    unittest.main()
