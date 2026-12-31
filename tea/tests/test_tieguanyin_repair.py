#!/usr/bin/env python3
"""tieguanyin after an update was cut off (power loss): the lock pacman left behind, and packages the update was
replacing when it stopped (missing files). Fake pacman, pgrep and pacman.log; nothing real is touched."""
import os
import subprocess
import unittest

from test_tieguanyin_undo import LAST, OLDER, Undo

QK_OK = '%s: 1200 total files, 0 missing files'
QK_BAD = 'warning: %s: /usr/lib/missing.so (No such file or directory)\n%s: 1200 total files, 3 missing files'


class Repair(Undo):
    def lock(self):
        open(os.path.join(self.tmp, "db.lck"), "w").close()
        return os.path.join(self.tmp, "db.lck")

    def pacman_qk(self, bad=()):
        """pacman -Qk NAME answers 'missing files' for the names in bad; -S records and succeeds."""
        cases = "".join('    %s) printf "%%s\\n" "%s"; exit 1 ;;\n' % (n, QK_BAD.replace("%s", n).replace("\n", "\\n"))
                        for n in bad)
        self.fake("pacman", 'if [ "$1" = -Qk ]; then\n  case "$2" in\n%s'
                            '    *) printf "%%s\\n" "$2: 1200 total files, 0 missing files" ;;\n  esac\n  exit 0\nfi\n'
                            'case "$1" in -Q) exit 1 ;; esac\nexit 0' % cases)

    # ---- the lock
    def test_no_lock_is_free(self):
        self.assertIn("FREE", self.call("lock_free && echo FREE").stdout)

    def test_busy_lock_waits(self):
        self.lock()
        self.fake("pgrep", "exit 0")
        p = self.call("lock_free remove || echo BUSY")
        self.assertIn("BUSY", p.stdout)
        self.assertIn("pacman is busy", p.stderr)
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "db.lck")))   # never removed while in use

    def test_stale_lock_points_to_repair(self):
        self.lock()
        self.fake("pgrep", "exit 1")
        p = self.call("lock_free || echo STALE")
        self.assertIn("STALE", p.stdout)
        self.assertIn("cut off", p.stderr)
        self.assertIn("sudo tieguanyin --repair", p.stderr)
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "db.lck")))

    def test_stale_lock_is_removed_by_repair(self):
        lock = self.lock()
        self.fake("pgrep", "exit 1")
        p = self.call("lock_free remove && echo FREE")
        self.assertIn("FREE", p.stdout)
        self.assertFalse(os.path.exists(lock))

    def test_the_process_check_does_not_see_itself(self):
        # a real pgrep, with tieguanyin's own text in this shell's command line: no false "busy"
        if subprocess.run(["pgrep", "-x", "pacman|packagekitd|pamac-daemon"], capture_output=True).returncode == 0:
            self.skipTest("a package tool really is running here (GitHub's test machines run packagekitd)")
        self.lock()
        p = self.call("pacman_running && echo RUNNING || echo IDLE")
        self.assertIn("IDLE", p.stdout)

    # ---- the packages
    def test_finds_packages_with_missing_files(self):
        self.log(OLDER, LAST)
        self.pacman_qk(bad=("linux", "fuzzel"))
        self.assertEqual(self.call("damaged_packages").stdout.split(), ["linux", "fuzzel"])

    def test_whole_packages_are_quiet(self):
        self.log(OLDER, LAST)
        self.pacman_qk()
        self.assertEqual(self.call("damaged_packages").stdout, "")

    @unittest.skipUnless(os.geteuid() == 0, "the repair itself needs root")
    def test_repair_after_power_loss(self):
        cut = LAST.split("[2026-12-20T10:00:07")[0]            # no "transaction completed"
        self.log(OLDER, cut)
        lock = self.lock()
        self.fake("pgrep", "exit 1")
        self.pacman_qk(bad=("lib32-mesa",))
        p = self.call("repair_update && echo RC=0")
        self.assertIn("RC=0", p.stdout, p.stderr)
        self.assertFalse(os.path.exists(lock))
        self.assertIn("lib32-mesa", p.stderr)
        calls = [c for c in open(self.calls).read().splitlines() if c.startswith("pacman -S")]
        self.assertEqual(calls, ["pacman -S lib32-mesa"])
        self.assertIn("finish the update: sudo tieguanyin", p.stdout)

    @unittest.skipUnless(os.geteuid() == 0, "the repair itself needs root")
    def test_repair_with_nothing_wrong_changes_nothing(self):
        self.log(OLDER, LAST)
        self.fake("pgrep", "exit 1")
        self.pacman_qk()
        p = self.call("repair_update && echo RC=0")
        self.assertIn("RC=0", p.stdout, p.stderr)
        self.assertIn("is whole", p.stdout)
        self.assertFalse([c for c in open(self.calls).read().splitlines() if c.startswith("pacman -S")])

    @unittest.skipUnless(os.geteuid() == 0, "the repair itself needs root")
    def test_repair_offline_points_to_undo(self):
        self.log(LAST)
        self.fake("pgrep", "exit 1")
        self.pacman_qk(bad=("linux",))
        self.fake("pacman", open(os.path.join(self.bin, "pacman")).read().split("\n", 2)[2]
                  .replace("case \"$1\" in -Q) exit 1 ;; esac\nexit 0", "case \"$1\" in -Q) exit 1 ;; esac\nexit 1"))
        p = self.call("repair_update || echo RC=$?")
        self.assertIn("RC=1", p.stdout, p.stderr)
        self.assertIn("tieguanyin --undo", p.stderr)

    @unittest.skipUnless(os.geteuid() == 0, "the update itself needs root")
    def test_update_with_a_stale_lock_points_to_repair(self):
        self.lock()
        self.fake("pgrep", "exit 1")
        self.fake("pacman", "exit 0")
        p = self.call("update_system 0 && echo RC=0")
        self.assertNotIn("RC=0", p.stdout)
        self.assertIn("sudo tieguanyin --repair", p.stderr)
        self.assertFalse([c for c in open(self.calls).read().splitlines() if c.startswith("pacman -S")])

    def test_option_is_listed(self):
        import subprocess
        from test_tieguanyin_undo import BASH, SCRIPT
        self.assertIn("--repair", subprocess.run([BASH, SCRIPT, "--help"], capture_output=True, text=True).stdout)


# the base class's own tests run in test_tieguanyin_undo.py
for _name in [n for n in vars(Undo) if n.startswith("test_")]:
    setattr(Repair, _name, None)

if __name__ == "__main__":
    unittest.main()
