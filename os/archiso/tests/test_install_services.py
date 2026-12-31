#!/usr/bin/env python3
"""yutu-install switches on the services an installed Yutu needs (read from the script, nothing is run)."""
import os
import re
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
INSTALL = os.path.join(HERE, "..", "airootfs", "usr", "local", "bin", "yutu-install")


class Services(unittest.TestCase):
    def test_weekly_ssd_trim_is_enabled(self):
        with open(INSTALL) as f:
            text = f.read()
        units = re.findall(r"^\s*enable_unit (\S+)", text, re.M)
        for unit in ("fstrim.timer", "paccache.timer", "earlyoom.service", "power-profiles-daemon.service"):
            self.assertIn(unit, units)

    def test_kept_kernel_modules_after_an_update(self):
        # kernel-modules-hook: devices plugged in after a kernel update (before the restart) still get their
        # driver; its clean-up service must be enabled by hand, so the installer does it.
        with open(INSTALL) as f:
            units = re.findall(r"^\s*enable_unit (\S+)", f.read(), re.M)
        self.assertIn("linux-modules-cleanup.service", units)
        pkgs = os.path.join(HERE, "..", "airootfs", "usr", "local", "share", "yutu", "packages-installed.txt")
        with open(pkgs) as f:
            names = [l.strip() for l in f if l.strip() and not l.startswith("#")]
        self.assertIn("kernel-modules-hook", names)


class GpuSleepHelpers(unittest.TestCase):
    """setup_nvidia_sleep, cut out of yutu-install and run in bash on a fake new system."""
    UNITS = ["nvidia-suspend.service", "nvidia-hibernate.service", "nvidia-resume.service"]

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.target = os.path.join(self.tmp.name, "target")
        os.makedirs(os.path.join(self.target, "usr", "lib", "systemd", "system"))
        with open(INSTALL) as f:
            text = f.read()
        m = re.search(r"^NVIDIA_SLEEP_UNITS=.*\n(setup_nvidia_sleep\(\) \{\n.*?^\}\n)", text, re.M | re.S)
        self.assertIsNotNone(m, "setup_nvidia_sleep is not in yutu-install")
        self.code = m.group(0)
        # the call must come right after the function, in the main flow (not inside an if that could skip it)
        self.assertIn(m.group(0) + "setup_nvidia_sleep\n", text)

    def ship(self, *units):
        """nvidia-utils' unit files on the fake new system."""
        for u in units:
            open(os.path.join(self.target, "usr", "lib", "systemd", "system", u), "w").close()

    def run_setup(self, chosen, dry_run=0, **env):
        script = ('TARGET="$1" NVIDIA_CHOSEN=%d DRY_RUN=%d\n'
                  'log() { echo "log: $*"; }\nwarn() { echo "warn: $*"; }\n'
                  'enable_unit() { echo "enabled: $1"; }\n%s\nsetup_nvidia_sleep\n') % (chosen, dry_run, self.code)
        r = subprocess.run(["bash", "-euc", script, "test", self.target], env=dict(os.environ, **env),
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def dropin(self, unit):
        return os.path.join(self.target, "etc", "systemd", "system", unit + ".d", "yutu.conf")

    def test_driver_chosen_turns_all_three_on_with_the_guard(self):
        self.ship(*self.UNITS)
        out = self.run_setup(chosen=1)
        self.assertEqual([l for l in out.splitlines() if l.startswith("enabled: ")],
                         ["enabled: " + u for u in self.UNITS])
        for u in self.UNITS:
            with open(self.dropin(u)) as f:
                conf = f.read()
            # skipped unless the card maker's driver is loaded right then, and while the off switch exists
            self.assertIn("[Unit]\nConditionPathExists=/proc/driver/nvidia/suspend\n", conf)
            self.assertIn("ConditionPathExists=!/etc/yutu/gpu-sleep-helpers-off\n", conf)
        self.assertIn("sudo touch /etc/yutu/gpu-sleep-helpers-off", out)

    def test_no_driver_chosen_changes_nothing(self):
        # other hardware, an older card left on nouveau, or "skip" at the driver question
        self.ship(*self.UNITS)
        self.assertEqual(self.run_setup(chosen=0), "")
        self.assertFalse(os.path.exists(os.path.join(self.target, "etc")))

    def test_off_at_install_changes_nothing(self):
        self.ship(*self.UNITS)
        out = self.run_setup(chosen=1, YUTU_GPU_SLEEP_HELPERS="off")
        self.assertNotIn("enabled:", out)
        self.assertIn("left off (YUTU_GPU_SLEEP_HELPERS=off)", out)
        self.assertFalse(os.path.exists(os.path.join(self.target, "etc")))

    def test_missing_unit_files_leave_all_three_off(self):
        self.ship("nvidia-suspend.service")                  # a half-installed nvidia-utils
        out = self.run_setup(chosen=1)
        self.assertNotIn("enabled:", out)
        self.assertIn("warn: nvidia-hibernate.service is missing", out)
        self.assertFalse(os.path.exists(os.path.join(self.target, "etc")))

    def test_dry_run_writes_nothing(self):
        out = self.run_setup(chosen=1, dry_run=1)
        self.assertEqual(out.count("enabled: "), 3)          # enable_unit itself only prints in a dry run
        self.assertFalse(os.path.exists(os.path.join(self.target, "etc")))

    def test_the_driver_choice_is_the_only_way_in(self):
        with open(INSTALL) as f:
            text = f.read()
        # NVIDIA_CHOSEN starts at 0 and becomes 1 only in the two driver answers, inside "if has_nvidia"
        self.assertEqual(re.findall(r"NVIDIA_CHOSEN=(\d)", text), ["0", "1", "1"])
        start = text.index("\nif has_nvidia; then\n")
        end = text.index("\nfi\n", start)
        self.assertEqual([m.start() for m in re.finditer(r"NVIDIA_CHOSEN=1", text)],
                         [m.start() + start for m in re.finditer(r"NVIDIA_CHOSEN=1", text[start:end])])
        # nothing else in the installer touches the sleep helpers
        self.assertNotIn("nvidia-suspend", text[:text.index("NVIDIA_SLEEP_UNITS=")])


if __name__ == "__main__":
    unittest.main()
