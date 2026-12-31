#!/usr/bin/env python3
"""Tests for yutu-firstboot and its service. Runs anywhere (including macOS):
    python3 tea/tests/test_yutu_firstboot.py
The script runs with stand-ins for systemctl and getent; nothing on this computer changes."""

import configparser
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "bin", "yutu-firstboot")
SERVICE = os.path.join(HERE, "..", "systemd", "yutu-firstboot.service")
ROOT_CHECK = "if [[ $EUID -ne 0 ]]; then"
USER = "me:x:1000:1000::/home/me:/bin/bash"
SYSTEM_ONLY = "root:x:0:0::/root:/bin/bash\nnobody:x:65534:65534::/:/usr/bin/nologin"


class TestService(unittest.TestCase):
    def setUp(self):
        self.cp = configparser.ConfigParser(interpolation=None, strict=False)
        self.cp.optionxform = str
        self.cp.read(SERVICE, encoding="utf-8")

    def test_nothing_goes_to_the_text_console(self):
        """D22: without the splash picture the first start printed a banner over the start-up text."""
        self.assertEqual(self.cp["Service"]["StandardOutput"], "journal")
        self.assertEqual(self.cp["Service"]["StandardError"], "journal")

    def test_still_the_first_start_only(self):
        self.assertEqual(self.cp["Unit"]["ConditionFirstBoot"], "yes")
        self.assertEqual(self.cp["Service"]["ExecStart"], "/usr/local/bin/yutu-firstboot")

    def test_a_hang_cannot_keep_the_login_away(self):
        """A oneshot unit has no start time limit by default; the login screen waits for this one."""
        self.assertIn("display-manager.service", self.cp["Unit"]["Before"].split())
        self.assertEqual(self.cp["Service"]["TimeoutStartSec"], "2min")
        self.assertNotIn("Requires", self.cp["Unit"])          # a failure here never stops the login screen
        self.assertNotIn("RequiredBy", self.cp["Install"])

    def test_name_on_the_start_up_text_is_plain(self):
        self.assertEqual(self.cp["Unit"]["Description"], "Yutu first start setup")


class TestScript(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="yutu-firstboot-test-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def run_it(self, accounts, missing=(), refuse="", hang="", env=None):
        with open(SCRIPT, encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(text.count(ROOT_CHECK), 1)
        script = os.path.join(self.tmp, "script")
        with open(script, "w", encoding="utf-8") as f:       # only the root check is taken out
            f.write(text.replace(ROOT_CHECK, "if false; then"))
        log = os.path.join(self.tmp, "calls")
        open(log, "w").close()
        fakes = {"systemctl": 'if [ "$1" = show ]; then case " %s " in *" $5 "*) echo not-found;; *) echo loaded;; esac;\n'
                              'else echo "$*" >> "%s"; [ "$*" = "%s" ] && exit 1; [ "$*" = "%s" ] && exec sleep 20; fi; exit 0'
                              % (" ".join(missing), log, refuse, hang),
                 "getent": "printf '%%s\\n' '%s'" % accounts}
        for name, body in fakes.items():
            path = os.path.join(self.tmp, name)
            with open(path, "w", encoding="utf-8") as f:
                f.write("#!/bin/sh\n" + body + "\n")
            os.chmod(path, 0o755)
        r = subprocess.run(["bash", script], env=dict({"PATH": self.tmp + ":/usr/bin:/bin"}, **(env or {})), stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=30)
        with open(log, encoding="utf-8") as f:
            return r.returncode, r.stdout.decode("utf-8"), f.read().splitlines()

    def test_turns_on_the_services(self):
        rc, _out, calls = self.run_it(USER)
        self.assertEqual(rc, 0)
        self.assertEqual(calls, ["enable NetworkManager.service", "start --no-block NetworkManager.service",
                                 "enable power-profiles-daemon.service",
                                 "start --no-block power-profiles-daemon.service",
                                 "enable greetd.service", "start --no-block greetd.service"])

    def test_login_screen_waits_for_an_account(self):
        rc, out, calls = self.run_it(SYSTEM_ONLY)
        self.assertEqual(rc, 0)
        self.assertIn("enable greetd.service", calls)
        self.assertNotIn("start --no-block greetd.service", calls)
        self.assertIn("no user account yet", out)

    def test_missing_unit_is_skipped(self):
        rc, out, calls = self.run_it(USER, missing=("power-profiles-daemon.service",))
        self.assertEqual(rc, 0)
        self.assertFalse([c for c in calls if "power-profiles" in c])
        self.assertIn("power-profiles-daemon.service is not installed, skipped", out)

    def test_a_service_that_cannot_be_enabled_fails_the_unit(self):
        rc, out, calls = self.run_it(USER, refuse="enable greetd.service")
        self.assertEqual(rc, 1)                      # shows in "systemctl --failed" and in a saved report
        self.assertIn("could not enable greetd.service; fix with: sudo systemctl enable --now greetd.service", out)
        self.assertNotIn("+ greetd.service enabled", out)
        self.assertIn("first start setup did not finish for: greetd.service", out)
        self.assertIn("enable NetworkManager.service", calls)      # the others are still turned on

    def test_a_service_that_cannot_start_fails_the_unit(self):
        rc, out, _calls = self.run_it(USER, refuse="start --no-block NetworkManager.service")
        self.assertEqual(rc, 1)
        self.assertIn("+ NetworkManager.service enabled", out)
        self.assertIn("could not start NetworkManager.service; fix with: sudo systemctl start "
                      "NetworkManager.service", out)
        self.assertTrue(all(ord(c) < 128 for c in out), out)

    def test_a_hanging_call_is_cut_off_and_the_rest_still_run(self):
        rc, out, calls = self.run_it(USER, hang="enable NetworkManager.service", env={"YUTU_FIRSTBOOT_WAIT": "1"})
        self.assertEqual(rc, 1)
        self.assertIn("could not enable NetworkManager.service", out)
        self.assertIn("enable power-profiles-daemon.service", calls)
        self.assertIn("start --no-block greetd.service", calls)       # the login screen is still started
        self.assertIn("first start setup did not finish for: NetworkManager.service", out)

    def test_no_banner_and_only_letters_a_console_can_draw(self):
        for accounts in (USER, SYSTEM_ONLY):
            _rc, out, _calls = self.run_it(accounts)
            self.assertTrue(all(ord(c) < 128 for c in out), out)
            for word in ("tea", "dhp", "tieguanyin", "moonphase", "Da Hong Pao"):
                self.assertNotIn(word, out)
            self.assertLessEqual(len(out.splitlines()), 4, out)

    def test_refuses_without_root(self):
        if os.geteuid() == 0:
            self.skipTest("running as root")
        r = subprocess.run(["bash", SCRIPT], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30)
        self.assertEqual(r.returncode, 1)


if __name__ == "__main__":
    unittest.main()
