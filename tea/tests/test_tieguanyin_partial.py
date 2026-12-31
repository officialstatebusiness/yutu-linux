#!/usr/bin/env python3
"""tieguanyin warns when this computer's package lists are newer than what is installed (refreshed without a
full update): installing anything then is a partial update. Fake pacman and checkupdates."""
import unittest

from test_tieguanyin_undo import Undo

AHEAD = 'if [ "$1" = -Qu ]; then echo "mesa 1:25.3.1-1 -> 1:25.3.2-1"; echo "linux 6.18.1 -> 6.18.2"; exit 0; fi; exit 0'
EVEN = 'if [ "$1" = -Qu ]; then exit 1; fi; exit 0'


class Partial(Undo):
    def test_lists_ahead_of_the_system_warns(self):
        self.fake("pacman", AHEAD)
        p = self.call("partial_notice")
        self.assertIn("newer than 2 installed package(s)", p.stderr)
        self.assertIn('install nothing with "pacman -S"', p.stderr)
        self.assertIn("partial update", p.stderr)

    def test_lists_in_step_are_quiet(self):
        self.fake("pacman", EVEN)
        self.assertEqual(self.call("partial_notice").stderr, "")
        self.assertEqual(self.call("partial_notice").stderr, "")

    def test_check_shows_it_with_the_updates(self):
        self.fake("pacman", AHEAD)
        self.fake("checkupdates", 'echo "mesa 1:25.3.1-1 -> 1:25.3.2-1"; echo "linux 6.18.1 -> 6.18.2"')
        self.fake("curl", "exit 7")
        p = self.call("show_updates")
        self.assertIn("2 update(s) waiting", p.stdout)
        self.assertIn("partial update", p.stderr)

    def test_check_without_it_is_quiet(self):
        self.fake("pacman", EVEN)
        self.fake("checkupdates", 'echo "mesa 1:25.3.1-1 -> 1:25.3.2-1"')
        self.fake("curl", "exit 7")
        p = self.call("show_updates")
        self.assertNotIn("partial update", p.stderr)

    def test_stopped_update_reminds_too(self):
        # e.g. the keyring step refreshed the lists, then "n" at pacman's question
        self.fake("pacman", AHEAD)
        p = self.call("update_failed 1 ''")
        self.assertIn("partial update", p.stderr)


for _name in [n for n in vars(Undo) if n.startswith("test_")]:
    setattr(Partial, _name, None)

if __name__ == "__main__":
    unittest.main()
