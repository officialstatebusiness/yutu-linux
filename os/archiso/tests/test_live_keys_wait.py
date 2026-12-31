#!/usr/bin/env python3
"""yutu-install waits for the live medium's package signing keys before archinstall.

Runs on any computer with Python 3 and bash (systemctl is faked, nothing is started):
    python3 -m unittest discover -s os/archiso/tests

On the live medium pacman-init.service (the keyring setup) now runs after the desktop
(see test_pacman_init_late.py). archinstall's pacstrap checks package signatures with
the live keyring, so yutu-install must run "systemctl start pacman-init.service" (which
returns only when the keys are ready) before archinstall. On an installed system there
is no such unit and the wait must do nothing.
"""

import os
import re
import shutil
import stat
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
INSTALLER = os.path.join(HERE, "..", "airootfs", "usr", "local", "bin", "yutu-install")
FUNC = "wait_for_live_keys"


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def code_lines(text):
    """Script lines without comments, heredoc bodies or the guard's own definition."""
    out, heredoc, in_func = [], None, False
    for n, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if heredoc:
            if s == heredoc:
                heredoc = None
            continue
        if s.startswith(FUNC + "() {"):
            in_func = True
            continue
        if in_func:
            in_func = line != "}"
            continue
        if not s or s.startswith("#"):
            continue
        m = re.search(r"<<-?\s*'?(\w+)'?", line)
        if m:
            heredoc = m.group(1)
        out.append((n, s))
    return out


def unquoted(line):
    """A shell line with the text inside quotes removed (messages are not commands)."""
    return re.sub(r'"(?:[^"\\]|\\.)*"|\'[^\']*\'', '""', line)


def extract_guard(text):
    """The LIVE_* settings and the guard function, as bash source."""
    keep = [l for l in text.splitlines() if re.match(r"^LIVE_\w+=", l)]
    m = re.search(r"^%s\(\) \{\n.*?^\}\n" % FUNC, text, re.S | re.M)
    assert m, "no %s() in the script" % FUNC
    return "\n".join(keep) + "\n" + m.group(0)


class GuardRunner:
    """Runs the guard from a script under bash with a fake systemctl and fake live paths."""

    def __init__(self, test, script, say="log"):
        self.test, self.say = test, say
        self.guard = extract_guard(read(script))
        self.tmp = tempfile.mkdtemp()
        test.addCleanup(shutil.rmtree, self.tmp, True)
        self.bin = os.path.join(self.tmp, "bin")
        os.mkdir(self.bin)
        self.calls = os.path.join(self.tmp, "calls")
        self.mark = os.path.join(self.tmp, "run-archiso")
        self.unit = os.path.join(self.tmp, "pacman-init.service")

    def fake_systemctl(self, active, start_rc=0):
        path = os.path.join(self.bin, "systemctl")
        with open(path, "w") as f:
            f.write('#!/bin/sh\necho "$*" >> "%s"\n' % self.calls)
            f.write('case "$1" in is-active) exit %d ;; start) exit %d ;; esac\nexit 0\n'
                    % (0 if active else 3, start_rc))
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)

    def run(self, live_mark=False, live_unit=False):
        if live_mark:
            os.makedirs(self.mark, exist_ok=True)
        if live_unit:
            open(self.unit, "w").close()
        src = (
            "set -euo pipefail\n"
            "%s() { echo \"SAY: $*\"; }\n"
            "die() { echo \"DIE: $*\"; exit 1; }\n"
            "run() { \"$@\"; }\n"
            "%s\n"
            "LIVE_MARK=%s\nLIVE_KEYS_UNIT=%s\n"
            "%s\necho DONE\n"
        ) % (self.say, self.guard, self.mark, self.unit, FUNC)
        env = {"PATH": self.bin + os.pathsep + "/usr/bin:/bin", "LC_ALL": "C"}
        p = subprocess.run(["/bin/bash", "-c", src], capture_output=True, text=True, env=env)
        calls = read(self.calls).splitlines() if os.path.exists(self.calls) else []
        return p, calls


class InstallerWaitsForKeys(unittest.TestCase):
    def setUp(self):
        self.text = read(INSTALLER)

    def test_guard_before_first_archinstall_or_pacman_run(self):
        lines = code_lines(self.text)
        guard = [n for n, s in lines if s == FUNC]
        self.assertTrue(guard, "yutu-install never calls " + FUNC)
        # The first line that actually runs archinstall / pacstrap / host pacman.
        runs = [n for n, s in lines
                if re.search(r"(^|[\s;(&|])(archinstall|pacstrap|pacman)(\s|$)", unquoted(s))
                and not s.startswith(("command -v", "for tool"))]
        self.assertTrue(runs, "no archinstall/pacman call found")
        self.assertLess(guard[0], min(runs))

    def test_does_not_name_the_live_only_dropin(self):
        # test_pacman_init_late.py: yutu-install must not copy the live-only drop-in.
        self.assertNotIn("pacman-init.service.d", self.text)
        self.assertNotIn("yutu-after-desktop", self.text)

    def test_installed_system_is_a_no_op(self):
        g = GuardRunner(self, INSTALLER)
        g.fake_systemctl(active=False)
        p, calls = g.run()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("DONE", p.stdout)
        self.assertEqual(calls, [])          # systemctl never asked
        self.assertNotIn("SAY:", p.stdout)    # nothing said

    def test_live_keys_already_ready_is_quiet(self):
        g = GuardRunner(self, INSTALLER)
        g.fake_systemctl(active=True)
        p, calls = g.run(live_mark=True)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(calls, ["is-active --quiet pacman-init.service"])
        self.assertNotIn("SAY:", p.stdout)

    def test_live_waits_and_says_so(self):
        for kw in ({"live_mark": True}, {"live_unit": True}):
            g = GuardRunner(self, INSTALLER)
            g.fake_systemctl(active=False)
            p, calls = g.run(**kw)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertIn("start pacman-init.service", calls)
            self.assertIn("SAY: Getting the software keys ready", p.stdout)
            self.assertIn("DONE", p.stdout)

    def test_live_start_failure_stops_plainly(self):
        g = GuardRunner(self, INSTALLER)
        g.fake_systemctl(active=False, start_rc=1)
        p, calls = g.run(live_mark=True)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("DIE: the software keys could not be set up", p.stdout)
        self.assertNotIn("DONE", p.stdout)

    def test_dry_run_prints_instead_of_starting(self):
        m = re.search(r"^%s\(\) \{\n(.*?)^\}" % FUNC, self.text, re.S | re.M)
        self.assertRegex(m.group(1), r"\brun systemctl start pacman-init\.service")


if __name__ == "__main__":
    unittest.main()
