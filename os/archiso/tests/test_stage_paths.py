#!/usr/bin/env python3
"""Nothing is put under a path that Arch's filesystem package makes a link: a real folder there stops the
image's package install (build #24, 26 Dec: tea man pages in /usr/local/share/man)."""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
# Links in Arch's filesystem package (usr-merge and the old /var names).
LINKS = ("/bin", "/sbin", "/lib", "/lib64", "/usr/sbin", "/usr/lib64", "/usr/local/share/man",
         "/var/run", "/var/lock", "/var/mail")


def under_link(path):
    return [l for l in LINKS if path == l or path.startswith(l + "/")]


def build_sh():
    with open(os.path.join(ROOT, "os", "build.sh"), encoding="utf-8") as f:
        return f.read()


class StagePaths(unittest.TestCase):
    def test_build_stage_targets(self):
        targets = re.findall(r'^\s*stage\s+"[^"]*"\s+(\S+)', build_sh(), re.M)
        self.assertGreater(len(targets), 5)
        self.assertEqual([t for t in targets if under_link(t)], [])

    def test_man_pages_go_where_the_link_points(self):
        self.assertRegex(build_sh(), r'stage "\$YUTU_ROOT/tea/man/man1"\s+/usr/local/man/man1\b')

    def test_airootfs_tree(self):
        base = os.path.join(ROOT, "os", "archiso", "airootfs")
        bad = []
        for d, dirs, files in os.walk(base):
            rel = "/" + os.path.relpath(d, base) if d != base else ""
            for n in dirs + files:
                p = rel.rstrip("/") + "/" + n
                if under_link(p) and not os.path.islink(os.path.join(d, n)):
                    bad.append(p)
        self.assertEqual(bad, [])

    def test_checker_itself(self):
        self.assertTrue(under_link("/usr/local/share/man/man1"))
        self.assertFalse(under_link("/usr/local/man/man1"))
        self.assertFalse(under_link("/usr/local/share/manuals"))


if __name__ == "__main__":
    unittest.main()
