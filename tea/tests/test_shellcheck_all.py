"""Every shell script in Yutu passes shellcheck (default severity, style included).

Scripts are found by their first line: #!... sh / bash / ash / dash, or, for a file that is sourced or run with
an explicit "sh FILE" and so has no #! line, the directive "# shellcheck shell=bash" (or sh, dash, ash), which also
tells shellcheck which shell to check for. Every .sh file must have one or the other. Files listed in .shellcheck-skip at
the repository root (one path per line, # comments) are left out: shellcheck cannot read zsh.
Skipped with a note when shellcheck is not installed (pacman -S shellcheck, or pip install shellcheck-py).

Run: python3 -m unittest discover -s tea/tests
"""

import os
import re
import shutil
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SHEBANG = re.compile(rb"^#!\s*\S*/(?:env\s+)?(?:ba|da|a)?sh\b")
DIRECTIVE = re.compile(rb"^#\s*shellcheck\s+shell=(?:ba|da|a)?sh\b")
SKIP_DIRS = {".git", "__pycache__", "node_modules", "out", ".claude"}


def skip_list():
    path = os.path.join(ROOT, ".shellcheck-skip")
    if not os.path.exists(path):
        return set()
    with open(path, encoding="utf-8") as fh:
        return {line.strip() for line in fh if line.strip() and not line.startswith("#")}


def shell_scripts(with_name_only=False):
    """Scripts by their first line; with_name_only: also the .sh files that have neither first line."""
    skip = skip_list()
    found = []
    for root, dirs, files in os.walk(ROOT):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(files):
            path = os.path.join(root, name)
            rel = os.path.relpath(path, ROOT)
            if rel in skip or os.path.islink(path):
                continue
            try:
                with open(path, "rb") as fh:
                    first = fh.readline(200)
            except OSError:
                continue
            if SHEBANG.match(first) or DIRECTIVE.match(first) or (with_name_only and name.endswith(".sh")):
                found.append(rel)
    return found


class ShellcheckAll(unittest.TestCase):
    @unittest.skipUnless(os.path.isdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "vm")),
                         "needs the separate vm folder, which is not in the public copy")
    def test_the_finder_sees_the_main_tools(self):
        scripts = shell_scripts()
        for rel in ("tea/bin/tieguanyin", "os/archiso/airootfs/usr/local/bin/yutu-install", "os/build.sh",
                    "desktop/full-moon/system/usr/local/bin/yutu-idle"):
            self.assertIn(rel, scripts)
        self.assertNotIn("tea/bin/gongfu", scripts)          # Python
        # Sourced or run with "sh FILE", so no #! line: found by their shellcheck directive.
        for rel in ("os/archiso/airootfs/usr/local/share/yutu/report-on-boot-stick.sh",
                    "os/archiso/airootfs/usr/local/share/yutu/boards/hp-omen-laptop/profile.sh",
                    "vm/checks/p1-menu.sh"):
            self.assertIn(rel, scripts)

    def test_no_shell_file_is_left_out(self):
        """A .sh file with neither a #! line nor a directive was silently never checked (four were, until 26 Dec)."""
        missed = sorted(set(shell_scripts(with_name_only=True)) - set(shell_scripts()))
        self.assertEqual(missed, [], "give these a #! line or a '# shellcheck shell=bash' first line")

    def test_every_script_is_clean(self):
        tool = shutil.which("shellcheck")
        if not tool:
            self.skipTest("shellcheck is not installed")
        scripts = shell_scripts()
        p = subprocess.run([tool, "-f", "gcc", *scripts], cwd=ROOT, capture_output=True, text=True, timeout=600)
        self.assertEqual(p.stdout.strip(), "", "shellcheck findings:\n" + p.stdout)
        self.assertEqual(p.returncode, 0, p.stderr)


if __name__ == "__main__":
    unittest.main()
