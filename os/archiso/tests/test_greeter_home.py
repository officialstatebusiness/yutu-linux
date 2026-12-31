#!/usr/bin/env python3
"""The login screen's "greeter" user gets a real home (install test VM, 26 Dec 2026: home "/" made its
user services look for /.config and /.cache)."""
import os
import shlex
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
YUTU = os.path.join(HERE, "..", "..", "..")
INSTALL = os.path.join(HERE, "..", "airootfs", "usr", "local", "bin", "yutu-install")
SYSUSERS = os.path.join(YUTU, "desktop", "full-moon", "system", "etc", "sysusers.d", "00-yutu-greeter.conf")
TMPFILES = os.path.join(YUTU, "desktop", "full-moon", "system", "etc", "tmpfiles.d", "yutu-greeter.conf")


def body():
    t = open(INSTALL).read()
    start = t.index("\nfix_greeter_home() {\n")
    return t[start:t.index("\n}\n", start) + 3]


def run(passwd, dry=False):
    with tempfile.TemporaryDirectory() as root:
        os.makedirs(os.path.join(root, "etc"))
        with open(os.path.join(root, "etc", "passwd"), "w") as f:
            f.write(passwd)
        script = (
            'TARGET=%s; DRY_RUN=%d\nlog() { echo "LOG $*"; }\nwarn() { echo "WARN $*"; }\n'
            'in_target() { echo "RUN $*"; }\n%s\nfix_greeter_home\n'
        ) % (shlex.quote(root), int(dry), body())
        out = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
        made = os.path.isdir(os.path.join(root, "var", "lib", "yutu-greeter"))
        return out, made


PASSWD = "root:x:0:0::/root:/bin/bash\n"


class GreeterHome(unittest.TestCase):
    def test_home_slash_is_moved(self):
        out, made = run(PASSWD + "greeter:x:964:964:greetd greeter user:/:/usr/bin/nologin\n")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertTrue(made)
        self.assertIn("RUN usermod -d /var/lib/yutu-greeter greeter", out.stdout)
        self.assertIn("RUN chown greeter:greeter /var/lib/yutu-greeter", out.stdout)

    def test_empty_home_is_moved(self):
        out, _ = run(PASSWD + "greeter:x:964:964:::/usr/bin/nologin\n")
        self.assertIn("RUN usermod -d /var/lib/yutu-greeter greeter", out.stdout)

    def test_real_home_is_left(self):
        out, made = run(PASSWD + "greeter:x:964:964::/var/lib/yutu-greeter:/usr/bin/nologin\n")
        self.assertEqual(out.stdout, "")
        self.assertFalse(made)

    def test_no_greeter_user_does_nothing(self):
        out, made = run(PASSWD)
        self.assertEqual(out.stdout, "")
        self.assertFalse(made)

    def test_dry_run_changes_nothing(self):
        out, made = run(PASSWD + "greeter:x:964:964::/:/usr/bin/nologin\n", dry=True)
        self.assertIn("LOG login screen user", out.stdout)
        self.assertNotIn("RUN", out.stdout)
        self.assertFalse(made)

    def test_called_after_the_files_are_copied(self):
        t = open(INSTALL).read()
        self.assertLess(t.index("\ncopy_yutu_files\n"), t.index("\nfix_greeter_home\n"))


class SysusersLine(unittest.TestCase):
    def test_line_gives_the_state_folder_as_home(self):
        lines = [l for l in open(SYSUSERS) if l.strip() and not l.startswith("#")]
        self.assertEqual(len(lines), 1)
        f = shlex.split(lines[0])
        self.assertEqual(f[:3], ["u", "greeter", "-"])
        self.assertEqual(f[4], "/var/lib/yutu-greeter")
        self.assertEqual(len(f), 5)                       # no shell: sysusers' default (no login)

    def test_sorts_before_the_package_file(self):
        self.assertLess(os.path.basename(SYSUSERS), "greetd.conf")

    def test_home_folder_is_made_and_owned_by_greeter(self):
        self.assertIn("d /var/lib/yutu-greeter 0750 greeter greeter", open(TMPFILES).read())


if __name__ == "__main__":
    unittest.main()
