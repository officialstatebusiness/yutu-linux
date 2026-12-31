#!/usr/bin/env python3
"""Tests for the live medium's keyring setup (pacman-init.service) running after the desktop.

Runs on any computer with Python 3:
    python3 -m unittest discover -s os/archiso/tests

Build #16 VM check: pacman-init took 1 min 39 s and sat on the critical chain to
multi-user.target and graphical.target (a target waits for every unit it wants unless
that unit is ordered after it), and the desktop's services all finished just after it.
The drop-in orders it after both targets and runs it at low priority.
"""

import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PROFILE = os.path.normpath(os.path.join(HERE, ".."))
UNITS = os.path.join(PROFILE, "airootfs", "etc", "systemd", "system")
DROPIN_DIR = os.path.join(UNITS, "pacman-init.service.d")
DROPIN = os.path.join(DROPIN_DIR, "yutu-after-desktop.conf")
INSTALLER = os.path.join(PROFILE, "airootfs", "usr", "local", "bin", "yutu-install")


def unit(path):
    """A unit file as {section: {key: [values...]}} (repeated keys and space-separated lists merged)."""
    out = {}
    section = None
    with open(path, encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith(("#", ";")):
                continue
            m = re.match(r"^\[(.+)\]$", line)
            if m:
                section = out.setdefault(m.group(1), {})
                continue
            key, _, value = line.partition("=")
            section.setdefault(key.strip(), []).extend(value.split())
    return out


class PacmanInitAfterDesktop(unittest.TestCase):
    def setUp(self):
        self.assertTrue(os.path.isfile(DROPIN), "missing drop-in " + DROPIN)
        self.drop = unit(DROPIN)

    def test_ordered_after_both_targets(self):
        after = self.drop["Unit"]["After"]
        self.assertIn("multi-user.target", after)   # this is what stops multi-user.target waiting for it
        self.assertIn("graphical.target", after)

    def test_keeps_default_dependencies(self):
        # DefaultDependencies=no would also drop sysinit/basic and the shutdown conflict.
        self.assertNotIn("DefaultDependencies", self.drop.get("Unit", {}))

    def test_runs_at_low_priority(self):
        svc = self.drop["Service"]
        # Not the idle CPU class: the installer and tieguanyin wait for this unit with a
        # blocking "systemctl start", and an idle-class task can crawl for minutes under load.
        self.assertNotIn("CPUSchedulingPolicy", svc)
        self.assertEqual(svc["IOSchedulingClass"], ["idle"])
        self.assertEqual(svc["Nice"], ["19"])
        self.assertLessEqual(int(svc["CPUWeight"][0]), 20)
        self.assertLessEqual(int(svc["IOWeight"][0]), 20)

    def test_still_runs_on_every_live_boot(self):
        link = os.path.join(UNITS, "multi-user.target.wants", "pacman-init.service")
        self.assertTrue(os.path.islink(link))
        main = unit(os.path.join(UNITS, "pacman-init.service"))
        self.assertIn("multi-user.target", main["Install"]["WantedBy"])
        # The weekly keyring sync must still wait for the keys.
        self.assertIn("archlinux-keyring-wkd-sync.service", main["Unit"]["Before"])

    def test_no_ordering_loop(self):
        # Nothing may be ordered after pacman-init and before the targets it now follows,
        # and the unit itself must not be ordered before them.
        main = unit(os.path.join(UNITS, "pacman-init.service"))
        for d in (main, self.drop):
            for t in ("multi-user.target", "graphical.target"):
                self.assertNotIn(t, d.get("Unit", {}).get("Before", []))
        for name in os.listdir(UNITS):
            path = os.path.join(UNITS, name)
            if not os.path.isfile(path) or os.path.islink(path) or name.startswith("pacman-init"):
                continue
            u = unit(path).get("Unit", {})
            if "pacman-init.service" in u.get("After", []) + u.get("Requires", []):
                self.assertFalse(set(u.get("Before", [])) & {"multi-user.target", "graphical.target"}, name)

    def test_live_only(self):
        # The installed system keeps its own keyring on disk; yutu-install must not copy this
        # drop-in (it may still run "systemctl start pacman-init.service" to wait for the keys).
        with open(INSTALLER, encoding="utf-8") as f:
            text = f.read()
        self.assertNotIn("pacman-init.service.d", text)
        self.assertNotIn("yutu-after-desktop", text)
        with open(os.path.join(PROFILE, "..", "build.sh"), encoding="utf-8") as f:
            self.assertNotIn("pacman-init.service.d", f.read())  # never staged into the manifest


if __name__ == "__main__":
    unittest.main()
