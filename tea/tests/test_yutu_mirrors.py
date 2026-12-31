#!/usr/bin/env python3
"""yutu-mirrors with a fake reflector: the download list is only ever replaced by a good one."""
import os
import stat
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "bin", "yutu-mirrors")
UNITS = os.path.join(HERE, "..", "systemd")
OLD = "## old list\nServer = https://old.example/$repo/os/$arch\n"


def servers(n):
    return "# fresh\n" + "".join("Server = https://m%d.example/$repo/os/$arch\n" % i for i in range(n))


class Mirrors(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.bin = os.path.join(self.tmp.name, "bin")
        self.etc = os.path.join(self.tmp.name, "pacman.d")
        os.makedirs(self.bin)
        os.makedirs(self.etc)
        self.list = os.path.join(self.etc, "mirrorlist")
        with open(self.list, "w") as f:
            f.write(OLD)
        self.args_file = os.path.join(self.tmp.name, "args")
        self.manual = os.path.join(self.tmp.name, "mirrors-manual")

    def tearDown(self):
        self.tmp.cleanup()

    def fake(self, body, rc=0):
        """A reflector that writes `body` to the --save file and exits with `rc`."""
        path = os.path.join(self.bin, "reflector")
        body_file = os.path.join(self.tmp.name, "body")
        with open(body_file, "w") as f:
            f.write(body)
        with open(path, "w") as f:
            f.write('#!/bin/sh\nprintf "%%s\\n" "$@" > "%s"\nout=""\n'
                    'while [ $# -gt 0 ]; do [ "$1" = --save ] && out=$2; shift; done\n'
                    '[ -n "$out" ] && cat "%s" > "$out"\nexit %d\n' % (self.args_file, body_file, rc))
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)

    def run_it(self, reflector=None):
        env = dict(os.environ, PATH=self.bin + ":/usr/bin:/bin", YUTU_MIRRORLIST=self.list,
                   YUTU_MIRRORS_MANUAL=self.manual)
        if reflector:
            env["YUTU_REFLECTOR"] = reflector
        return subprocess.run(["bash", SCRIPT], capture_output=True, text=True, env=env)

    def read(self, path=None):
        with open(path or self.list) as f:
            return f.read()

    def leftovers(self):
        return [n for n in os.listdir(self.etc) if n.startswith(".mirrorlist")]

    def test_good_list_replaces_the_old_one_and_keeps_a_backup(self):
        self.fake(servers(10))
        r = self.run_it()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.read(), servers(10))
        self.assertEqual(self.read(self.list + ".yutu-old"), OLD)
        self.assertIn("10 servers", r.stdout)
        self.assertEqual(oct(os.stat(self.list).st_mode & 0o777), "0o644")
        self.assertEqual(self.leftovers(), [])
        with open(self.args_file) as f:
            args = f.read().split()
        self.assertEqual(args[:2], ["--protocol", "https"])
        self.assertIn("--fastest", args)

    def test_reflector_failing_keeps_the_old_list(self):
        self.fake(servers(10), rc=1)
        r = self.run_it()
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.read(), OLD)
        self.assertIn("old one is kept", r.stdout)
        self.assertFalse(os.path.exists(self.list + ".yutu-old"))
        self.assertEqual(self.leftovers(), [])

    def test_empty_or_short_list_keeps_the_old_list(self):
        for body in ("", "# no servers found\n", servers(2),
                     "Server = http://plain.example/$repo/os/$arch\n" * 5):
            self.fake(body)
            r = self.run_it()
            self.assertEqual(r.returncode, 1, body)
            self.assertEqual(self.read(), OLD, body)
            self.assertEqual(self.leftovers(), [])

    def broken(self, tool):
        path = os.path.join(self.bin, tool)
        with open(path, "w") as f:
            f.write("#!/bin/sh\necho \"%s: No space left on device\" >&2\nexit 1\n" % tool)
        os.chmod(path, 0o755)

    def test_old_list_cannot_be_kept_so_nothing_changes(self):
        self.fake(servers(10))
        self.broken("cp")
        r = self.run_it()
        self.assertEqual(r.returncode, 1)
        self.assertIn("could not keep a copy of the old list (disk full?); nothing changed.", r.stdout)
        self.assertEqual(self.read(), OLD)
        self.assertEqual(self.leftovers(), [])

    def test_failed_move_is_not_called_an_update(self):
        self.fake(servers(10))
        self.broken("mv")
        r = self.run_it()
        self.assertEqual(r.returncode, 1)
        self.assertIn("could not put the fresh list in place; the old one is kept.", r.stdout)
        self.assertNotIn("download list updated", r.stdout)
        self.assertEqual(self.read(), OLD)
        self.assertEqual(self.leftovers(), [])

    def test_manual_list_is_left_alone(self):
        self.fake(servers(10))
        open(self.manual, "w").close()
        r = self.run_it()
        self.assertEqual(r.returncode, 0)
        self.assertEqual(self.read(), OLD)
        self.assertFalse(os.path.exists(self.args_file))      # reflector was not even run

    def test_no_reflector_changes_nothing(self):
        r = self.run_it(reflector="yutu-no-such-reflector")
        self.assertEqual(r.returncode, 0)
        self.assertIn("not installed", r.stdout)
        self.assertEqual(self.read(), OLD)

    def test_units(self):
        with open(os.path.join(UNITS, "yutu-mirrors.timer")) as f:
            timer = f.read()
        with open(os.path.join(UNITS, "yutu-mirrors.service")) as f:
            service = f.read()
        self.assertIn("WantedBy=timers.target", timer)
        self.assertIn("Persistent=true", timer)
        self.assertNotIn("[Install]", service)                    # started by the timer only
        for line in ("ExecStart=/usr/local/bin/yutu-mirrors", "ConditionPathExists=!/run/archiso",
                     "After=network-online.target", "ReadWritePaths=/etc/pacman.d", "ConditionACPower=true"):
            self.assertIn(line, service)

    def test_installed_system_gets_reflector(self):
        path = os.path.join(HERE, "..", "..", "os", "archiso", "airootfs", "usr", "local", "share", "yutu",
                            "packages-installed.txt")
        with open(path) as f:
            pkgs = [l.strip() for l in f if l.strip() and not l.startswith("#")]
        self.assertIn("reflector", pkgs)


if __name__ == "__main__":
    unittest.main()
