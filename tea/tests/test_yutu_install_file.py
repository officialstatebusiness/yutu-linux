"""yutu-install-file: double-click to install (docs/ROADMAP.md "Extra features", stage B item 4),
with the rival's failures as tests: every run ends in success or a plain reason; a second install waits.
Run: python3 -m unittest discover -s tea/tests"""

import fcntl
import importlib.machinery
import importlib.util
import os
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.abspath(os.path.join(HERE, "..", "bin", "yutu-install-file"))
loader = importlib.machinery.SourceFileLoader("yutu_install_file", TOOL)
spec = importlib.util.spec_from_loader("yutu_install_file", loader)
I = importlib.util.module_from_spec(spec)
loader.exec_module(I)


class Done:
    def __init__(self, code=0, out="", err=""):
        self.returncode, self.stdout, self.stderr = code, out, err


class Kinds(unittest.TestCase):
    def test_kinds(self):
        for name, kind in (("tea-1-1-x86_64.pkg.tar.zst", "package"), ("a.flatpakref", "bundle"),
                           ("A.flatpak", "bundle"), ("Tool-x86_64.AppImage", "single"), ("x.deb", "other"),
                           ("x.RPM", "other"), ("setup.exe", "other"), ("notes.txt", "unknown")):
            self.assertEqual(I.kind_of(name), kind, name)

    def test_plans(self):
        steps, _ = I.plan("/d/tea-1-1-x86_64.pkg.tar.zst")
        self.assertEqual(steps[:3], ["pkexec", "pacman", "-U"])
        self.assertEqual(steps[-2:], ["--", "/d/tea-1-1-x86_64.pkg.tar.zst"])     # a name can never be an option
        self.assertIn("--user", I.plan("/d/a.flatpakref")[0])
        self.assertIn("--bundle", I.plan("/d/a.flatpak")[0])
        for f in ("x.deb", "x.exe", "notes.txt"):
            steps, reason = I.plan(f)
            self.assertIsNone(steps)
            self.assertTrue(reason.endswith("."))


class Install(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = {"HOME": self.tmp.name, "XDG_RUNTIME_DIR": self.tmp.name}

    def tearDown(self):
        self.tmp.cleanup()

    def file(self, name):
        p = os.path.join(self.tmp.name, name)
        with open(p, "w") as f:
            f.write("x")
        return p

    def test_success_and_plain_reasons(self):
        pkg = self.file("tea-1-1-x86_64.pkg.tar.zst")
        ok, msg = I.install(pkg, run=lambda c, **k: Done(0), environ=self.env)
        self.assertTrue(ok)
        self.assertIn("installed", msg)
        ok, msg = I.install(pkg, run=lambda c, **k: Done(126), environ=self.env)
        self.assertEqual((ok, msg), (False, "Not installed: the password was not given."))
        ok, msg = I.install(pkg, run=lambda c, **k: Done(1, err="error: tea: conflicting files\n\n"),
                            environ=self.env)
        self.assertEqual(msg, "Not installed: error: tea: conflicting files")
        ok, msg = I.install(pkg, run=lambda c, **k: Done(1), environ=self.env)
        self.assertIn("code 1", msg)

        def missing(c, **k):
            raise FileNotFoundError(c[0])
        ok, msg = I.install(self.file("a.flatpak"), run=missing, environ=self.env)
        self.assertIn("not installed", msg)
        ok, msg = I.install(os.path.join(self.tmp.name, "gone.deb"), environ=self.env)
        self.assertIn("not there", msg)
        ok, msg = I.install(self.file("x.deb"), environ=self.env)
        self.assertIn("separate box", msg)

    def test_single_file_app(self):
        src = self.file("Moon_Tool-x86_64.AppImage")
        ok, msg = I.install(src, environ=self.env)
        self.assertTrue(ok, msg)
        dest = os.path.join(self.tmp.name, "Applications", "Moon_Tool-x86_64.AppImage")
        self.assertTrue(os.access(dest, os.X_OK))
        apps = os.path.join(self.tmp.name, ".local", "share", "applications")
        text = open(os.path.join(apps, os.listdir(apps)[0])).read()
        self.assertIn("Name=Moon Tool", text)
        self.assertIn('Exec="%s"' % dest, text)

    def test_second_install_waits_and_says_so(self):
        lock = open(os.path.join(self.tmp.name, "yutu-install-file.lock"), "w")
        fcntl.flock(lock, fcntl.LOCK_EX)
        said, result = [], []
        t = threading.Thread(target=lambda: result.append(I.install(
            self.file("b.pkg.tar.zst"), run=lambda c, **k: Done(0), environ=self.env,
            wait_note=lambda title, body: said.append(body))))
        t.start()
        time.sleep(0.3)
        self.assertEqual(result, [])                      # still waiting, not turned away
        self.assertIn("goes next", said[0])
        fcntl.flock(lock, fcntl.LOCK_UN)
        lock.close()
        t.join(5)
        self.assertTrue(result[0][0])


class OffByDefault(unittest.TestCase):
    def test_no_file_type_opens_with_it(self):
        mime = os.path.join(HERE, "..", "..", "desktop", "full-moon", "skel", ".config", "mimeapps.list")
        with open(mime, encoding="utf-8") as f:
            self.assertNotIn("yutu-install-file", f.read())


if __name__ == "__main__":
    unittest.main()
