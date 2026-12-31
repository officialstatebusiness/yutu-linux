#!/usr/bin/env python3
"""Tests for how os/build.sh puts the game menu (desktop/moon-terrace) into the image.

Runs on any computer with Python 3 and bash:
    python3 -m unittest discover -s os/archiso/tests

The build itself needs an Arch host, so nothing is built here. The stage lines are cut out of os/build.sh and run by
bash with a stand-in for its stage(): the stand-in only writes down what it was asked to copy. The files such a line
would bring are then listed from the source folder with the rules of stage_list() (no clutter, no byte-code).
"""

import os
import re
import shutil
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "..", "..", ".."))
BUILD = os.path.join(REPO, "os", "build.sh")
MENU = os.path.join(REPO, "desktop", "moon-terrace")
QUICK = os.path.join(REPO, "desktop", "quick-moon")
BASH = shutil.which("bash")

LIB, BIN, UNITS = "/usr/local/lib/moonterrace", "/usr/local/bin", "/etc/systemd/user"


def build_text():
    with open(BUILD, encoding="utf-8") as f:
        return f.read()


def stage_calls(text, root):
    """[(source, place in the image, label)] of every stage line of build.sh, as bash expands them. Askaroo's own
    line is left out (its folder only exists while the image is being built)."""
    keep = []
    for line in text.splitlines():
        if re.match(r"^[A-Z]+=\"\$YUTU_ROOT/[^\"]*\"$", line) or re.match(r"^stage \"", line):
            keep.append(line)
    script = "set -eu\nYUTU_ROOT=$1\nstage() { printf '%s\\t%s\\t%s\\n' \"$1\" \"$2\" \"$3\"; }\n" + "\n".join(keep) + "\n"
    done = subprocess.run([BASH, "-c", script, "bash", root], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          universal_newlines=True, timeout=30)
    if done.returncode:
        raise AssertionError("the stage lines do not run: " + done.stderr)
    return [tuple(line.split("\t")) for line in done.stdout.splitlines()]


def brought(source, place):
    """{path in the image: source file} for one stage line."""
    out = {}
    for folder, dirs, files in os.walk(source):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for name in files:
            if name in (".DS_Store", ".gitkeep") or name.startswith("._") or name.endswith(".pyc"):
                continue
            full = os.path.join(folder, name)
            out[place.rstrip("/") + "/" + os.path.relpath(full, source)] = full
    return out


@unittest.skipUnless(BASH, "bash is not on this computer")
class GameMenuStaging(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.calls = stage_calls(build_text(), REPO)
        cls.menu = [(s, d) for s, d, _label in cls.calls if s == MENU or s.startswith(MENU + os.sep)]
        cls.files = {}
        for source, place in cls.menu:
            cls.files.update(brought(source, place))

    def test_three_folders_go_to_their_places(self):
        self.assertEqual(sorted(self.menu), sorted([(os.path.join(MENU, "lib"), LIB), (os.path.join(MENU, "bin"), BIN),
                                                    (os.path.join(MENU, "systemd"), UNITS)]))

    def test_same_shape_as_quick_settings(self):
        def shape(top, package):
            return sorted((os.path.relpath(s, top), d.replace(package, "PACKAGE")) for s, d, _label in self.calls
                          if s.startswith(top + os.sep))
        self.assertEqual(shape(MENU, "moonterrace"), shape(QUICK, "quickmoon"))

    def test_package_lands_where_the_launcher_looks(self):
        self.assertEqual(self.files.get(LIB + "/moonterrace/__init__.py"),
                         os.path.join(MENU, "lib", "moonterrace", "__init__.py"))
        for name in ("model", "layout", "nav", "links", "library", "stores", "covers", "launch", "actions"):
            self.assertIn("%s/moonterrace/%s.py" % (LIB, name), self.files)

    def test_papers_and_tests_stay_out(self):
        for path in self.files:
            self.assertNotRegex(path, r"(?i)\.md$|/tests/|/test_[^/]*\.py$|/vm_")
        # and no other line of the script copies one of them by hand
        for line in build_text().splitlines():
            if line.startswith("#"):
                continue
            self.assertNotRegex(line, r"(?:\$MT|moon-terrace)/(?:CONTRACT|README|tests)")
            self.assertNotRegex(line, r"^\s*(?:cp|install|rsync)\b.*(?:\$MT|moon-terrace)")

    def test_no_file_lands_on_another_packages_file(self):
        others = {}
        for source, place, label in self.calls:
            if not source.startswith(MENU + os.sep) and os.path.isdir(source):
                others.update((p, label) for p in brought(source, place))
        self.assertGreater(len(others), 100)            # the comparison really had something to compare with
        self.assertEqual({p: others[p] for p in self.files if p in others}, {})

    def test_the_two_units_and_the_launcher(self):
        """A missing folder is only a warning in a build: the image would have menu keys that start nothing."""
        for name in ("lib", "bin", "systemd"):
            self.assertTrue(os.path.isdir(os.path.join(MENU, name)), "desktop/moon-terrace/%s is missing" % name)
        self.assertEqual(sorted(p for p in self.files if p.startswith(UNITS)),
                         [UNITS + "/yutu-terrace-fallback.service", UNITS + "/yutu-terrace.service"])
        self.assertEqual([p for p in self.files if p.startswith(BIN)], [BIN + "/yutu-terrace"])
        # the image keeps the executable bit only of files that have it in the source (end of build.sh)
        self.assertTrue(os.access(os.path.join(MENU, "bin", "yutu-terrace"), os.X_OK), "bin/yutu-terrace is not executable")


if __name__ == "__main__":
    unittest.main()
