#!/usr/bin/env python3
"""yutu-install's first part, from the start to "step 2 of 2": the base installer (archinstall) and finding the new
system. Every way it can end early ends with a message that says what happened and what to do; none of them quits
silently. The real start of yutu-install runs here, cut just after "step 2 of 2", with fakes for archinstall,
mountpoint and findmnt. Only these are stood in for: the root check, the share folder, the places the new system is
looked for (/mnt/archinstall, /mnt) and the live USB's markers; each is checked to be there exactly once.
Runs under /bin/bash; nothing here needs bash 4."""
import os
import re
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
INSTALL = os.path.join(HERE, "..", "airootfs", "usr", "local", "bin", "yutu-install")
CUT = 'log "Yutu installer - step 2 of 2, target: $TARGET"\n'


def text():
    with open(INSTALL, encoding="utf-8") as f:
        return f.read()


def swap(t, old, new):
    assert t.count(old) == 1, "yutu-install changed; this test stands in for: %r" % old
    return t.replace(old, new)


FAKES = {
    # archinstall: logs that it ran; ends with $FAKE_AI_RC
    "archinstall": 'echo "archinstall ran" >> "$CALLS"; exit "${FAKE_AI_RC:-0}"\n',
    # mountpoint -q DIR: a mount point only when DIR is listed in $FAKE_MOUNTED (space separated)
    "mountpoint": 'for a; do d=$a; done; case " $FAKE_MOUNTED " in *" $d "*) exit 0;; esac; exit 1\n',
    # findmnt: the new system is /dev/vda2, mounted read-write; the live USB's mount point has nothing mounted
    "findmnt": 'for a; do l=$a; done; [ "$l" = /run/archiso/bootmnt ] && exit 1\n'
               'case "$2" in OPTIONS) echo rw,relatime;; SOURCE) echo /dev/vda2;; esac\n',
    "arch-chroot": "exit 0\n",
    "pacman": "exit 0\n",
}


class Step1(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.t = tmp.name
        self.share = os.path.join(self.t, "share")
        os.makedirs(self.share)
        open(os.path.join(self.share, "packages-installed.txt"), "w").close()
        self.bin = os.path.join(self.t, "bin")
        os.makedirs(self.bin)
        for name, body in FAKES.items():
            p = os.path.join(self.bin, name)
            with open(p, "w") as f:
                f.write("#!/bin/sh\n" + body)
            os.chmod(p, 0o755)
        self.mnt_ai = os.path.join(self.t, "mnt-archinstall")      # stands in for /mnt/archinstall
        self.mnt = os.path.join(self.t, "mnt")                     # and for /mnt
        self.calls = os.path.join(self.t, "calls")

    def new_system(self, where, archinstall_log=True):
        os.makedirs(os.path.join(where, "usr", "bin"))
        os.makedirs(os.path.join(where, "etc"))
        p = os.path.join(where, "usr", "bin", "pacman")
        with open(p, "w") as f:
            f.write("#!/bin/sh\n")
        os.chmod(p, 0o755)
        open(os.path.join(where, "etc", "pacman.conf"), "w").close()
        if archinstall_log:
            os.makedirs(os.path.join(where, "var", "log", "archinstall"))

    def script(self):
        t = text()
        t = t[:t.index(CUT) + len(CUT)] + 'echo "REACHED step 2"\nexit 0\n'
        t = swap(t, "(( EUID == 0 )) || die", "true || die")
        t = swap(t, "SHARE=/usr/local/share/yutu\n", "SHARE=%s\n" % self.share)
        t = swap(t, "for d in /mnt/archinstall /mnt; do", "for d in %s %s; do" % (self.mnt_ai, self.mnt))
        t = swap(t, "LIVE_MARK=/run/archiso\n", "LIVE_MARK=%s/no-live\n" % self.t)
        t = swap(t, "LIVE_KEYS_UNIT=/etc/systemd/system/pacman-init.service\n", "LIVE_KEYS_UNIT=%s/no-unit\n" % self.t)
        p = os.path.join(self.t, "yutu-install")
        with open(p, "w") as f:
            f.write(t)
        return p

    def run_it(self, answers="\n", args=(), mounted=(), **env):
        e = dict(os.environ, PATH=self.bin + os.pathsep + "/usr/bin:/bin", CALLS=self.calls,
                 FAKE_MOUNTED=" ".join(mounted))
        e.update(env)
        r = subprocess.run(["/bin/bash", self.script(), *args], input=answers, env=e, capture_output=True,
                           text=True, timeout=30)
        out = re.sub(r"\x1b\[[0-9;]*m", "", r.stdout + r.stderr)
        return r.returncode, out

    def assert_explained(self, rc, out, message):
        self.assertEqual(rc, 1, out)
        self.assertIn("[yutu] error: " + message, out)
        self.assertNotIn("REACHED step 2", out)
        self.assertNotIn("stopped early", out)               # said once, by the step itself

    # ------------------------------------------------------------ the base installer
    def test_the_base_installer_stops_or_finds_no_disk(self):
        rc, out = self.run_it(FAKE_AI_RC="1")
        self.assert_explained(rc, out, "archinstall did not finish. Nothing Yutu-specific was changed.")

    def test_no_base_installer_on_the_medium(self):
        os.remove(os.path.join(self.bin, "archinstall"))
        rc, out = self.run_it()
        self.assert_explained(rc, out, "archinstall is not installed on this medium.")
        self.assertFalse(os.path.exists(self.calls))

    # ------------------------------------------------------------ finding the new system
    def test_found_where_the_base_installer_leaves_it(self):
        self.new_system(self.mnt_ai)
        rc, out = self.run_it(mounted=[self.mnt_ai])
        self.assertEqual(rc, 0, out)
        self.assertIn("step 2 of 2, target: " + self.mnt_ai, out)
        self.assertNotIn("warning", out)

    def test_cancelled_in_the_base_installer_then_no_answer(self):
        # The base installer can end without an error when it is left from its menu; nothing is mounted then.
        for answers in ("\n\n", "\n"):                     # an empty answer, or the input simply ends (Ctrl+D)
            rc, out = self.run_it(answers=answers)
            self.assertIn("could not find the new system under /mnt/archinstall or /mnt.", out)
            self.assert_explained(rc, out, "stopped. Mount the new system and run: yutu-install --apply-only /mnt")

    def test_the_answer_must_be_a_mounted_installed_system(self):
        os.makedirs(os.path.join(self.t, "empty"))
        cases = [
            ("/", "target must be an absolute path other than / (got '/')"),
            ("mnt", "target must be an absolute path other than / (got 'mnt')"),
            (os.path.join(self.t, "nowhere"), os.path.join(self.t, "nowhere") + " is not a directory"),
            (os.path.join(self.t, "empty"), os.path.join(self.t, "empty") + " is not a mount point"),
        ]
        for answer, message in cases:
            rc, out = self.run_it(answers="\n%s\n" % answer)
            self.assert_explained(rc, out, message)
        rc, out = self.run_it(answers="\n%s\n" % os.path.join(self.t, "empty"), mounted=[os.path.join(self.t, "empty")])
        self.assert_explained(rc, out, os.path.join(self.t, "empty") + " does not look like an installed system")

    def test_a_typed_answer_that_is_right_goes_on(self):
        where = os.path.join(self.t, "elsewhere")
        self.new_system(where)
        rc, out = self.run_it(answers="\n%s/\n" % where, mounted=[where])     # a trailing / is fine
        self.assertEqual(rc, 0, out)
        self.assertIn("step 2 of 2, target: " + where + "\n", out)

    # ------------------------------------------------------------ options
    def test_wrong_options_say_so(self):
        rc, out = self.run_it(args=("--apply-only",))
        self.assert_explained(rc, out, "--apply-only needs a directory")
        rc, out = self.run_it(args=("--bogus",))
        self.assert_explained(rc, out, "unknown option: --bogus")
        self.assertIn("Usage:", out)

    def test_no_package_list_means_not_the_live_medium(self):
        os.remove(os.path.join(self.share, "packages-installed.txt"))
        rc, out = self.run_it()
        self.assert_explained(rc, out, "missing %s/packages-installed.txt (is this the Yutu live medium?)" % self.share)


if __name__ == "__main__":
    unittest.main()
