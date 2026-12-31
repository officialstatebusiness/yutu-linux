"""Tests for yutu-moon-gate (the big-screen game session): run for real with fake gamescope, steam and  # brandlint: ok
powerprofilesctl on PATH that only record their arguments, against a fake /sys (YUTU_SYSFS).

Run: python3 -m unittest discover -s desktop/full-moon/tests
"""

import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
GATE = os.path.join(os.path.dirname(HERE), "system", "usr", "local", "bin", "yutu-moon-gate")
BASH = shutil.which("bash") or "/bin/bash"

FAKE = """#!/bin/sh
echo "$(basename "$0") $*" >> "$YUTU_TEST_LOG"
case "$(basename "$0") $*" in
  "powerprofilesctl get") echo "${FAKE_PHASE:-balanced}" ;;
  gamescope\\ *) exit "${FAKE_GAMESCOPE_RC:-0}" ;;
esac
exit 0
"""


class MoonGatePower(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="moon-gate-test-")
        self.addCleanup(shutil.rmtree, self.tmp)
        self.sys = os.path.join(self.tmp, "sys")
        os.makedirs(os.path.join(self.sys, "class", "power_supply"))
        self.bin = os.path.join(self.tmp, "bin")
        os.makedirs(self.bin)
        for name in ("gamescope", "steam", "powerprofilesctl", "gamemoderun"):  # brandlint: ok
            path = os.path.join(self.bin, name)
            with open(path, "w") as fh:
                fh.write(FAKE)
            os.chmod(path, 0o755)
        self.log = os.path.join(self.tmp, "calls.log")
        open(self.log, "w").close()

    def supply(self, name, **files):
        d = os.path.join(self.sys, "class", "power_supply", name)
        os.makedirs(d)
        for key, value in files.items():
            with open(os.path.join(d, key), "w") as fh:
                fh.write(str(value) + "\n")

    def run_gate(self, **env):
        e = {"PATH": self.bin + ":/usr/bin:/bin", "YUTU_SYSFS": self.sys, "YUTU_TEST_LOG": self.log,
             "HOME": self.tmp, "XDG_CONFIG_HOME": os.path.join(self.tmp, "config")}
        e.update(env)
        p = subprocess.run([BASH, GATE], env=e, capture_output=True, text=True, timeout=20)
        with open(self.log) as fh:
            return p, [line.strip() for line in fh if line.strip()]

    def assertPerformance(self, calls, wanted):
        self.assertEqual("powerprofilesctl set performance" in calls, wanted, calls)

    def test_desktop_without_any_power_supply(self):
        _, calls = self.run_gate()
        self.assertPerformance(calls, True)
        self.assertEqual(calls[-1], "powerprofilesctl set balanced")   # put back after the session

    def test_desktop_with_a_wireless_pad_battery(self):
        # The bug: a pad's battery made a desktop look like a laptop on battery, so no Gibbous.
        self.supply("ps-controller-battery-aa:bb", type="Battery", scope="Device", capacity=70,
                    status="Discharging")
        _, calls = self.run_gate()
        self.assertPerformance(calls, True)

    def test_laptop_on_mains(self):
        self.supply("BAT0", type="Battery", capacity=80, status="Charging")
        self.supply("AC", type="Mains", online=1)
        _, calls = self.run_gate()
        self.assertPerformance(calls, True)

    def test_laptop_on_usb_c_charger(self):
        self.supply("BAT0", type="Battery", capacity=80, status="Charging")
        self.supply("ucsi-source-psy-USBC000:001", type="USB", online=1)
        _, calls = self.run_gate()
        self.assertPerformance(calls, True)

    def test_laptop_on_battery_keeps_its_phase(self):
        self.supply("BAT0", type="Battery", capacity=80, status="Discharging")
        self.supply("AC", type="Mains", online=0)
        _, calls = self.run_gate()
        self.assertPerformance(calls, False)

    def test_gamescope_exit_code_is_kept(self):
        p, calls = self.run_gate(FAKE_GAMESCOPE_RC="3")
        self.assertEqual(p.returncode, 3)
        self.assertTrue(any(c.startswith("gamescope -e -f -- ") and c.endswith("steam -gamepadui") for c in calls),  # brandlint: ok
                        calls)

    def test_settings_file_adds_size_and_options(self):
        conf = os.path.join(self.tmp, "config", "yutu")
        os.makedirs(conf)
        with open(os.path.join(conf, "moon-gate.conf"), "w") as fh:
            fh.write('GATE_WIDTH=1920 GATE_HEIGHT=1080 GATE_REFRESH=144\nGATE_EXTRA="--adaptive-sync --hdr-enabled"\n')
        _, calls = self.run_gate()
        gs = [c for c in calls if c.startswith("gamescope ")]
        self.assertEqual(len(gs), 1)
        self.assertIn("-W 1920 -H 1080 -r 144 --adaptive-sync --hdr-enabled --", gs[0])


if __name__ == "__main__":
    unittest.main()
