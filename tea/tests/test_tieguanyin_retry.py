#!/usr/bin/env python3
"""tieguanyin: when pacman -Syu stops only because downloads failed, it gets a fresh download list
(yutu-mirrors) and tries once more. Fake pacman, yutu-mirrors and mirror list."""
import os
import unittest

from test_tieguanyin_undo import Undo

FAIL_DL = ('echo "error: failed retrieving file \'mesa-1-1-x86_64.pkg.tar.zst\' from mirror.example : '
           'The requested URL returned error: 404" >&2\n'
           'echo "error: failed to commit transaction (failed to retrieve some files)" >&2\nexit 1')
FAIL_OTHER = 'echo "error: failed to commit transaction (conflicting files)" >&2\nexit 1'


class Retry(Undo):
    def setUp(self):
        super().setUp()
        self.list = os.path.join(self.tmp, "mirrorlist")
        with open(self.list, "w") as f:
            f.write("Server = https://old.example/$repo/os/$arch\n")
        self.state = os.path.join(self.tmp, "tries")

    def pacman(self, first, second="exit 0"):
        """First -Syu runs FIRST, later ones SECOND."""
        self.fake("pacman", 'if [ "$1" = -Syu ]; then\n  if [ ! -e "%s" ]; then : > "%s"\n%s\n  fi\n%s\nfi\nexit 0'
                  % (self.state, self.state, first, second))

    def mirrors(self, changes=True):
        self.fake("yutu-mirrors", 'echo "Server = https://new.example/$repo/os/$arch" > "%s"' % self.list
                  if changes else "exit 0")

    def run_it(self):
        return self.call("upgrade_with_retry && echo RC=0 || echo RC=$?", TIEGUANYIN_MIRRORLIST=self.list)

    def syu_calls(self):
        with open(self.calls) as f:
            return [c for c in f.read().splitlines() if c == "pacman -Syu"]

    def test_download_failure_gets_fresh_list_and_one_retry(self):
        self.pacman(FAIL_DL)
        self.mirrors()
        p = self.run_it()
        self.assertIn("RC=0", p.stdout, p.stderr)
        self.assertIn("getting a fresh download list", p.stdout)
        self.assertEqual(len(self.syu_calls()), 2)
        self.assertIn("failed retrieving file", p.stderr)          # pacman's own lines still shown

    def test_only_one_retry(self):
        self.pacman(FAIL_DL, FAIL_DL.replace("exit 1", "exit 1"))
        self.mirrors()
        p = self.run_it()
        self.assertIn("RC=1", p.stdout)
        self.assertEqual(len(self.syu_calls()), 2)

    def test_other_failures_are_not_retried(self):
        self.pacman(FAIL_OTHER)
        self.mirrors()
        p = self.run_it()
        self.assertIn("RC=1", p.stdout)
        self.assertEqual(len(self.syu_calls()), 1)
        self.assertNotIn("fresh download list", p.stdout)

    def test_unchanged_list_is_not_retried(self):
        self.pacman(FAIL_DL)
        self.mirrors(changes=False)                                # offline, or a list kept by hand
        p = self.run_it()
        self.assertIn("RC=1", p.stdout)
        self.assertEqual(len(self.syu_calls()), 1)
        self.assertIn("did not change", p.stderr)

    def test_without_yutu_mirrors_nothing_is_retried(self):
        self.pacman(FAIL_DL)
        p = self.run_it()
        self.assertIn("RC=1", p.stdout)
        self.assertEqual(len(self.syu_calls()), 1)

    def test_success_and_its_code_pass_through(self):
        self.pacman("exit 0")
        self.assertIn("RC=0", self.run_it().stdout)
        self.pacman('exit 130')
        os.remove(self.state)
        self.assertIn("RC=130", self.run_it().stdout)

    def test_pacman_output_reaches_the_screen(self):
        self.pacman('echo ":: Starting full system upgrade..."\nprintf ":: Proceed with installation? [Y/n] " >&2\nexit 0')
        p = self.run_it()
        self.assertIn("Starting full system upgrade", p.stdout)      # stdout untouched
        self.assertIn("Proceed with installation? [Y/n]", p.stderr)  # its questions (on stderr) too


for _name in [n for n in vars(Undo) if n.startswith("test_")]:
    setattr(Retry, _name, None)

if __name__ == "__main__":
    unittest.main()
