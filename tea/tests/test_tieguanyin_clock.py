#!/usr/bin/env python3
"""tieguanyin stops before updating when the computer's clock is behind the last time packages were installed
(package signatures would look "not valid yet"). Fake pacman database folder and timedatectl."""
import os
import time
import unittest

from test_tieguanyin_undo import Undo


class Clock(Undo):
    def db(self, seconds_from_now):
        d = os.path.join(self.tmp, "local")
        os.makedirs(d, exist_ok=True)
        t = time.time() + seconds_from_now
        os.utime(d, (t, t))
        return d

    def check(self, **extra):
        return self.call("clock_ok && echo GOOD || echo BAD", TIEGUANYIN_PACDB=os.path.join(self.tmp, "local"),
                         **extra)

    def test_normal_clock_goes_on(self):
        self.db(-3600)                                   # last install an hour ago
        p = self.check()
        self.assertIn("GOOD", p.stdout, p.stderr)
        self.assertEqual(p.stderr, "")

    def test_small_slip_is_fine(self):
        self.db(6 * 3600)                                # six hours "in the future": time zone mix-ups
        self.assertIn("GOOD", self.check().stdout)

    def test_clock_far_behind_stops_with_the_fix(self):
        self.db(400 * 86400)                             # the clock went back more than a year
        self.fake("timedatectl", 'echo no')
        p = self.check()
        self.assertIn("BAD", p.stdout)
        self.assertIn("packages were installed here later than that", p.stderr)
        self.assertIn("sudo timedatectl set-ntp true", p.stderr)
        self.assertIn("clock battery", p.stderr)

    def test_automatic_time_on_but_not_caught_up(self):
        self.db(3 * 86400)
        self.fake("timedatectl", 'echo yes')
        p = self.check()
        self.assertIn("BAD", p.stdout)
        self.assertIn("has not caught up yet", p.stderr)
        self.assertNotIn("set-ntp", p.stderr)

    def test_no_database_no_check(self):
        self.assertIn("GOOD", self.check().stdout)

    @unittest.skipUnless(os.geteuid() == 0, "the update itself needs root")
    def test_update_stops_before_pacman(self):
        self.db(400 * 86400)
        self.fake("pacman", "exit 0")
        self.fake("timedatectl", "echo no")
        p = self.call("update_system 0 && echo RC=0", TIEGUANYIN_PACDB=os.path.join(self.tmp, "local"))
        self.assertNotIn("RC=0", p.stdout)
        self.assertIn("nothing was changed", p.stderr)
        self.assertFalse([c for c in open(self.calls).read().splitlines() if c.startswith("pacman -S")])


for _name in [n for n in vars(Undo) if n.startswith("test_")]:
    setattr(Clock, _name, None)

if __name__ == "__main__":
    unittest.main()
