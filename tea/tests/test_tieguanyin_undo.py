#!/usr/bin/env python3
"""tieguanyin --undo: put back the versions from before the last update, from pacman's log and package cache."""
import os
import shutil
import stat
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "bin", "tieguanyin")
BASH = shutil.which("bash") or "/bin/bash"

OLDER = """\
[2026-12-01T09:00:00+0000] [PACMAN] Running 'pacman -Syu'
[2026-12-01T09:00:05+0000] [ALPM] transaction started
[2026-12-01T09:00:06+0000] [ALPM] upgraded zlib (1:1.3-1 -> 1:1.3.1-1)
[2026-12-01T09:00:07+0000] [ALPM] transaction completed
"""
LAST = """\
[2026-12-20T10:00:00+0000] [PACMAN] Running 'pacman -Syu'
[2026-12-20T10:00:05+0000] [ALPM] transaction started
[2026-12-20T10:00:06+0000] [ALPM] upgraded linux (6.18.1.arch1-1 -> 6.18.2.arch1-1)
[2026-12-20T10:00:06+0000] [ALPM] upgraded lib32-mesa (1:25.3.1-1 -> 1:25.3.2-1)
[2026-12-20T10:00:06+0000] [ALPM] upgraded fuzzel (1.11-1 -> 1.12-1)
[2026-12-20T10:00:06+0000] [ALPM] installed newdep (2.0-1)
[2026-12-20T10:00:06+0000] [ALPM] removed oldtool (0.9-3)
[2026-12-20T10:00:07+0000] [ALPM] running '60-mkinitcpio-remove.hook'...
[2026-12-20T10:00:09+0000] [ALPM] transaction completed
"""
LATER_INSTALL = """\
[2026-12-21T11:00:00+0000] [PACMAN] Running 'pacman -S htop'
[2026-12-21T11:00:01+0000] [ALPM] transaction started
[2026-12-21T11:00:02+0000] [ALPM] installed htop (3.4-1)
[2026-12-21T11:00:03+0000] [ALPM] transaction completed
"""
CACHED = ["linux-6.18.1.arch1-1-x86_64.pkg.tar.zst", "linux-6.18.2.arch1-1-x86_64.pkg.tar.zst",
          "lib32-mesa-1:25.3.1-1-x86_64.pkg.tar.zst", "fuzzel-1.11-1-x86_64.pkg.tar.zst",
          "fuzzel-1.11-1-x86_64.pkg.tar.zst.sig", "oldtool-0.9-3-any.pkg.tar.zst"]


def library():
    with open(SCRIPT, encoding="utf-8") as f:
        text = f.read()
    assert text.rstrip().endswith('main "$@"')
    return text.rstrip()[:-len('main "$@"')]


class Undo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="tieguanyin-undo-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.cache = os.path.join(self.tmp, "cache")
        self.bin = os.path.join(self.tmp, "bin")
        for d in (self.cache, self.bin, os.path.join(self.tmp, "boot"), os.path.join(self.tmp, "modules")):
            os.makedirs(d)
        self.paclog = os.path.join(self.tmp, "pacman.log")
        self.calls = os.path.join(self.tmp, "calls")
        open(self.calls, "w").close()

    def log(self, *parts):
        with open(self.paclog, "w") as f:
            f.write("".join(parts))

    def cached(self, names):
        for n in names:
            open(os.path.join(self.cache, n), "w").close()

    def fake(self, name, body):
        p = os.path.join(self.bin, name)
        with open(p, "w") as f:
            f.write('#!/bin/sh\necho "%s $*" >> "%s"\n%s\n' % (name, self.calls, body))
        os.chmod(p, os.stat(p).st_mode | stat.S_IXUSR)

    def call(self, code, **extra):
        env = {"PATH": self.bin + ":/usr/bin:/bin", "LC_ALL": "C", "NO_COLOR": "1", "TMPDIR": self.tmp,
               "TIEGUANYIN_PACLOG": self.paclog, "TIEGUANYIN_CACHE": self.cache,
               "TIEGUANYIN_BOOT": os.path.join(self.tmp, "boot"),
               "TIEGUANYIN_MODULES": os.path.join(self.tmp, "modules"),
               "TIEGUANYIN_FSTAB": os.path.join(self.tmp, "no-fstab"),
               "TIEGUANYIN_SYSFS": os.path.join(self.tmp, "sys"), "TIEGUANYIN_INHIBIT": "yutu-test-no-inhibit",
               "TIEGUANYIN_DBLOCK": os.path.join(self.tmp, "db.lck"), "TIEGUANYIN_UNAME": "6.18.1-arch1-1"}
        env.update(extra)
        return subprocess.run([BASH, "-c", library() + "\n" + code], env=env, capture_output=True, text=True,
                              timeout=30)

    # ---- reading pacman's record
    def test_finds_the_last_upgrade_not_a_later_install(self):
        self.log(OLDER, LAST, LATER_INSTALL)
        out = self.call("last_update_changes").stdout.splitlines()
        self.assertEqual(out[0], "when 2026-12-20T10:00 - -")
        self.assertEqual(out[1:], ["upgraded linux 6.18.1.arch1-1 6.18.2.arch1-1",
                                   "upgraded lib32-mesa 1:25.3.1-1 1:25.3.2-1",
                                   "upgraded fuzzel 1.11-1 1.12-1",
                                   "installed newdep 2.0-1 -",
                                   "removed oldtool 0.9-3 -"])

    def test_an_update_cut_off_half_way_counts(self):
        cut = LAST.split("[2026-12-20T10:00:07")[0]                      # power lost: no "completed" line
        self.log(OLDER, cut)
        out = self.call("last_update_changes").stdout
        self.assertIn("upgraded linux", out)

    def test_no_log_or_no_update(self):
        self.assertEqual(self.call("last_update_changes").stdout, "")
        self.log(LATER_INSTALL)
        self.assertEqual(self.call("last_update_changes").stdout, "")
        p = self.call("undo_plan || echo NO")
        self.assertIn("NO", p.stdout)
        self.assertIn("nothing to undo", p.stderr)

    # ---- the plan
    def test_plan_puts_back_every_old_version(self):
        self.log(OLDER, LAST, LATER_INSTALL)
        self.cached(CACHED)
        p = self.call('undo_plan && echo "FILES=$UNDO_FILES"')
        self.assertEqual(p.returncode, 0, p.stderr)
        files = p.stdout.split("FILES=")[1].split()
        self.assertEqual([os.path.basename(f) for f in files],
                         ["linux-6.18.1.arch1-1-x86_64.pkg.tar.zst", "lib32-mesa-1:25.3.1-1-x86_64.pkg.tar.zst",
                          "fuzzel-1.11-1-x86_64.pkg.tar.zst", "oldtool-0.9-3-any.pkg.tar.zst"])
        self.assertIn("2026-12-20 10:00", p.stdout)
        self.assertIn("linux 6.18.2.arch1-1 -> 6.18.1.arch1-1", p.stdout)
        self.assertIn("oldtool 0.9-3 (it was removed; it comes back)", p.stdout)
        self.assertIn("Packages it added stay installed: newdep", p.stdout)

    def test_missing_old_version_refuses_the_whole_undo(self):
        self.log(LAST)
        self.cached([n for n in CACHED if not n.startswith("lib32-mesa")])
        p = self.call('undo_plan || echo "NO"')
        self.assertIn("NO", p.stdout)
        self.assertIn("lib32-mesa 1:25.3.1-1", p.stderr)
        self.assertIn("cannot be", p.stderr)
        self.assertIn("snapshot", p.stderr)

    # ---- the whole undo (root only: it checks for admin rights first)
    @unittest.skipUnless(os.geteuid() == 0, "the undo itself needs root")
    def test_undo_runs_pacman_with_the_old_files(self):
        self.log(OLDER, LAST)
        self.cached(CACHED)
        self.fake("pacman", 'case "$1" in -Q) exit 1 ;; esac; exit 0')
        p = self.call("undo_update 0 && echo RC=0")
        self.assertIn("RC=0", p.stdout, p.stderr)
        calls = [c for c in open(self.calls).read().splitlines() if c.startswith("pacman -U")]
        self.assertEqual(len(calls), 1, calls)
        self.assertIn(os.path.join(self.cache, "linux-6.18.1.arch1-1-x86_64.pkg.tar.zst"), calls[0])
        self.assertNotIn(".sig", calls[0])
        self.assertIn("installs the new versions again", p.stdout)

    @unittest.skipUnless(os.geteuid() == 0, "the undo itself needs root")
    def test_undo_changes_nothing_when_it_cannot_be_whole(self):
        self.log(LAST)
        self.cached(["linux-6.18.1.arch1-1-x86_64.pkg.tar.zst"])
        self.fake("pacman", "exit 0")
        p = self.call("undo_update 0 && echo RC=0")
        self.assertNotIn("RC=0", p.stdout)
        self.assertIn("nothing was changed", p.stderr)
        self.assertFalse([c for c in open(self.calls).read().splitlines() if c.startswith("pacman -U")])

    @unittest.skipUnless(os.geteuid() == 0, "the undo itself needs root")
    def test_undo_waits_for_a_busy_pacman(self):
        self.log(LAST)
        self.cached(CACHED)
        open(os.path.join(self.tmp, "db.lck"), "w").close()
        self.fake("pacman", "exit 0")
        self.fake("pgrep", "exit 0")                                     # a package tool is running
        p = self.call("undo_update 0 && echo RC=0")
        self.assertIn("pacman is busy", p.stderr)
        self.assertFalse([c for c in open(self.calls).read().splitlines() if c.startswith("pacman -U")])

    def test_option_is_listed(self):
        p = subprocess.run([BASH, SCRIPT, "--help"], capture_output=True, text=True)
        self.assertIn("--undo", p.stdout)


if __name__ == "__main__":
    unittest.main()
