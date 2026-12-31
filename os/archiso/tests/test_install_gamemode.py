#!/usr/bin/env python3
"""The game helper service (gamemode) only speeds up games for members of its "gamemode" group (Arch Wiki:
GameMode): yutu-install adds every login user of the new system, and the live user is in it too."""
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
AIRO = os.path.join(HERE, "..", "airootfs")
INSTALL = os.path.join(AIRO, "usr", "local", "bin", "yutu-install")
BASH = shutil.which("bash") or "/bin/bash"


def function(name):
    with open(INSTALL) as f:
        t = f.read()
    start = t.index("\n%s() {\n" % name)
    return t[start + 1:t.index("\n}\n", start) + 3]


class GameGroup(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="yutu-gm-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        os.makedirs(os.path.join(self.tmp, "etc"))

    def target(self, passwd, group):
        for name, text in (("passwd", passwd), ("group", group)):
            with open(os.path.join(self.tmp, "etc", name), "w") as f:
                f.write(text)

    def calls(self, in_target_rc=0):
        script = ('set -euo pipefail\nlog() { :; }\nwarn() { echo "WARN $*"; }\n'
                  'in_target() { echo "CALL $*"; return %d; }\n' % in_target_rc) + function("add_game_groups") + \
                 "add_game_groups\necho DONE\n"
        p = subprocess.run([BASH, "-c", script], env={"PATH": "/usr/bin:/bin", "TARGET": self.tmp},
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("DONE", p.stdout)
        return p.stdout.splitlines()

    PASSWD = ("root:x:0:0::/root:/bin/bash\n"
              "moon:x:1000:1000:Moon:/home/moon:/usr/bin/zsh\n"
              "jade:x:1001:1001::/home/jade:/bin/bash\n"
              "builder:x:1002:1002::/home/builder:/usr/bin/nologin\n"
              "nobody:x:65534:65534:Kernel Overflow User:/:/usr/bin/nologin\n"
              "gamemode-daemon:x:960:960::/:/usr/bin/nologin\n")

    def test_every_login_user_joins(self):
        self.target(self.PASSWD, "root:x:0:\nwheel:x:998:moon\ngamemode:x:961:\n")
        calls = [c for c in self.calls() if c.startswith("CALL")]
        self.assertEqual(calls, ["CALL usermod -aG gamemode moon", "CALL usermod -aG gamemode jade"])

    def test_no_group_no_change(self):
        self.target(self.PASSWD, "root:x:0:\nwheel:x:998:moon\n")       # gamemode not installed
        self.assertEqual([c for c in self.calls() if c.startswith("CALL")], [])

    def test_a_failure_only_warns(self):
        self.target(self.PASSWD, "gamemode:x:961:\n")
        out = self.calls(in_target_rc=1)
        self.assertIn("WARN could not add moon to the gamemode group", out)

    def test_runs_after_the_packages(self):
        with open(INSTALL) as f:
            t = f.read()
        self.assertLess(t.index('in_target pacman -Syu --needed --noconfirm "${PKGS[@]}"'),
                        t.index("\nadd_game_groups\n"))
        with open(os.path.join(AIRO, "usr", "local", "share", "yutu", "packages-installed.txt")) as f:
            self.assertIn("gamemode", f.read().split())

    def test_live_user_is_in_the_group(self):
        with open(os.path.join(AIRO, "etc", "sysusers.d", "yutu-live.conf")) as f:
            self.assertIn("m yutu gamemode", [line.strip() for line in f])


if __name__ == "__main__":
    unittest.main()
