#!/usr/bin/env python3
"""Tests for the ISO build's zsh cache (os/archiso/airootfs/usr/local/share/yutu/zsh-cache.sh and its
pacman hook): a ready-made completion index for /etc/skel and the live user's home, and a compiled
/etc/zsh/zshrc.

Smoke tests of builds #20-#24: in the live home the first typed command ran 7.6 s after the prompt, while
~/.zshrc.pre's deferred compinit read about 1,000 completion files from the live medium. With an index that
matches, compinit only loads it.

The script runs here against a folder standing in for / (YUTU_ZSH_CACHE_ROOT), with the stand-in system zsh
setup from test_live_shell_start (the real one, grml's, is not in this repository). Skipped without zsh.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "..", "..", ".."))
AIROOTFS = os.path.join(REPO, "os", "archiso", "airootfs")
SCRIPT = os.path.join(AIROOTFS, "usr", "local", "share", "yutu", "zsh-cache.sh")
HOOK = os.path.join(AIROOTFS, "etc", "pacman.d", "hooks", "yutu-zsh-cache.hook")
ZSHRC_PRE = os.path.join(REPO, "desktop", "full-moon", "skel", ".zshrc.pre")
ZSH = shutil.which("zsh")
sys.path.insert(0, HERE)
from test_live_shell_start import FAKE_SYSTEM_RC  # noqa: E402


class Hook(unittest.TestCase):
    def test_hook_runs_the_script_and_leaves_the_image(self):
        with open(HOOK, encoding="utf-8") as f:
            hook = f.read()
        self.assertTrue(hook.startswith("# remove from airootfs!"))   # the build's own hooks are removed after
        self.assertIn("Exec = /bin/sh /usr/local/share/yutu/zsh-cache.sh", hook)
        self.assertIn("Target = zsh", hook)
        self.assertIn("When = PostTransaction", hook)

    def test_script_never_fails_the_build(self):
        with open(SCRIPT, encoding="utf-8") as f:
            text = f.read()
        self.assertNotIn("set -e", text)
        self.assertTrue(text.rstrip().endswith("exit 0"))


@unittest.skipUnless(ZSH, "zsh not installed")
class Script(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        # The stand-in user is the one running the tests; as root (a container, a CI step under sudo) it is
        # 1000, because the script, like the image, gives the index only to accounts from a lowest user id up.
        uid, gid = (os.getuid(), os.getgid()) if os.getuid() else (1000, 1000)
        self.uid = uid
        self.skel = os.path.join(self.root, "etc", "skel")
        self.home = os.path.join(self.root, "home", "tester")
        os.makedirs(self.skel)
        os.makedirs(os.path.join(self.root, "etc", "zsh"))
        shutil.copy(ZSHRC_PRE, os.path.join(self.skel, ".zshrc.pre"))
        with open(os.path.join(self.skel, ".zshrc"), "w") as f:
            f.write(FAKE_SYSTEM_RC)
        shutil.copytree(self.skel, self.home)   # as the ISO build makes the live home, before packages
        with open(os.path.join(self.root, "etc", "zsh", "zshrc"), "w") as f:
            f.write("# system setup\nexport YUTU_TEST_SETUP=1\n")
        with open(os.path.join(self.root, "etc", "passwd"), "w") as f:
            f.write("root:x:0:0:root:/root:/usr/bin/zsh\n"
                    "nobody:x:65534:65534:Nobody:/:/usr/bin/nologin\n"
                    "tester:x:%d:%d:Live user:/home/tester:/usr/bin/zsh\n" % (uid, gid))

    def run_script(self, **extra):
        env = dict(os.environ, YUTU_ZSH_CACHE_ROOT=self.root, YUTU_ZSH_CACHE_MIN_UID=str(min(self.uid, 1000)))
        env.update(extra)
        return subprocess.run(["/bin/sh", SCRIPT], env=env, capture_output=True, text=True, timeout=120)

    def test_index_goes_to_skel_and_the_live_home(self):
        out = self.run_script()
        self.assertEqual(out.returncode, 0, out.stderr)
        skel_dump = os.path.join(self.skel, ".zcompdump")
        home_dump = os.path.join(self.home, ".zcompdump")
        with open(skel_dump) as a, open(home_dump) as b:
            skel_text, home_text = a.read(), b.read()
        self.assertRegex(skel_text, r"^#files: \d+")
        self.assertEqual(skel_text, home_text)
        self.assertIn("zsh completion index for tester", out.stdout)
        self.assertTrue(os.path.exists(os.path.join(self.root, "etc", "zsh", "zshrc.zwc")))

    def test_a_new_shell_loads_the_index_instead_of_building_it(self):
        self.assertEqual(self.run_script().returncode, 0)
        dump = os.path.join(self.home, ".zcompdump")
        with open(dump) as f:
            before = f.read()
        old = 1_000_000_000
        os.utime(dump, (old, old))
        env = dict(os.environ, HOME=self.home, ZDOTDIR=self.home, YUTU_ZSH_EAGER_COMPINIT="1")
        out = subprocess.run([ZSH, "-i", "-c", "exit"], env=env, stdin=subprocess.DEVNULL,
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr)
        with open(dump) as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(int(os.stat(dump).st_mtime), old)   # compinit rewrites the file when it rebuilds

    def test_no_index_when_the_shell_cannot_make_one(self):
        os.remove(os.path.join(self.skel, ".zshrc"))   # no setup that runs compinit
        os.remove(os.path.join(self.skel, ".zshrc.pre"))
        # The shell also reads this computer's own /etc/zsh/zshrc. Arch's zsh has none; Debian's and Ubuntu's
        # (a CI machine) run compinit themselves unless this is set.
        out = self.run_script(skip_global_compinit="1")
        self.assertEqual(out.returncode, 0)
        self.assertFalse(os.path.exists(os.path.join(self.skel, ".zcompdump")))
        self.assertIn("not made", out.stdout)


if __name__ == "__main__":
    unittest.main()
