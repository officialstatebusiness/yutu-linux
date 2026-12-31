#!/usr/bin/env python3
"""Tests for the live medium's udev rule that stops the boot-disc loop unit
(airootfs/etc/udev/rules.d/90-yutu-live-cd-noloop.rules).

Runs on any computer with Python 3:
    python3 -m unittest discover -s os/archiso/tests

Build #16 VM check: "systemctl is-system-running" said "degraded" because
systemd-loop@...-block-sr0.service failed. systemd's 99-systemd.rules wants that unit for
an optical drive when udev's blkid set ID_PART_GPT_AUTO_ROOT_DISK_NEEDS_LOOP=1 (the UEFI
boot loader started from that disc, and its GPT does not fit the 2048-byte sectors). The
rule clears that value for optical drives only, after blkid ran and before 99-systemd.rules.
"""

import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
RULES_DIR = os.path.normpath(os.path.join(HERE, "..", "airootfs", "etc", "udev", "rules.d"))
NAME = "90-yutu-live-cd-noloop.rules"
RULE = os.path.join(RULES_DIR, NAME)


def rule_lines(path):
    with open(path, encoding="utf-8") as f:
        return [l.strip() for l in f if l.strip() and not l.lstrip().startswith("#")]


def parse(line):
    """[(key, op, value)] of one udev rule line."""
    return re.findall(r'([A-Z_]+(?:\{[^}]*\})?)\s*(==|!=|\+=|-=|:=|=)\s*"([^"]*)"', line)


class LiveCdNoLoop(unittest.TestCase):
    def setUp(self):
        self.assertTrue(os.path.isfile(RULE), "missing " + RULE)
        self.lines = rule_lines(RULE)

    def test_one_rule(self):
        self.assertEqual(len(self.lines), 1, self.lines)

    def test_runs_after_blkid_and_before_systemd_rules(self):
        # udev reads /usr/lib and /etc rules together, sorted by file name.
        self.assertGreater(NAME, "60-persistent-storage.rules")
        self.assertGreater(NAME, "60-cdrom_id.rules")
        self.assertLess(NAME, "99-systemd.rules")

    def test_only_optical_boot_discs(self):
        tokens = parse(self.lines[0])
        matches = {(k, v) for k, op, v in tokens if op == "=="}
        self.assertIn(("SUBSYSTEM", "block"), matches)
        self.assertIn(("ENV{ID_CDROM}", "1"), matches)
        self.assertIn(("ENV{ID_PART_GPT_AUTO_ROOT_DISK_NEEDS_LOOP}", "1"), matches)

    def test_only_clears_the_flag(self):
        tokens = parse(self.lines[0])
        assigns = [(k, op, v) for k, op, v in tokens if op not in ("==", "!=")]
        self.assertEqual(assigns, [("ENV{ID_PART_GPT_AUTO_ROOT_DISK_NEEDS_LOOP}", "=", "")])
        # Nothing that would touch other devices or units.
        self.assertNotIn("SYSTEMD_WANTS", self.lines[0])
        self.assertNotIn("RUN", self.lines[0])
        self.assertNotIn("KERNEL==\"sd", self.lines[0])

    def test_whole_rule_parsed(self):
        # Every comma-separated part is a key/op/value the parser saw (no typo hidden in the line).
        parts = [p.strip() for p in self.lines[0].split(",")]
        self.assertEqual(len(parts), len(parse(self.lines[0])))


if __name__ == "__main__":
    unittest.main()
