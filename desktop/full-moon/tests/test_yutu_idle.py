"""Tests for the lock screen and idle add-on (Full Moon desktop).

- yutu-idle (system/usr/local/bin): run for real against a fake /sys (YUTU_SYSFS) with fake
  brightnessctl / systemctl / loginctl / pidof / hyprlock / hyprctl on PATH that only record their
  arguments.
- hypridle.conf, hyprlock.conf: parsed with a small hyprlang reader (categories balanced, every
  $variable defined before use, timings in order, colours well formed).
- yutu-lock.lua: static checks (no Lua interpreter on the Mac): balanced blocks, only the API calls
  that hyprland.lua already uses, no polling.

Run: python3 -m unittest discover -s desktop/full-moon/tests
"""

import os
import re
import shutil
import signal
import stat
import subprocess
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
FULL_MOON = os.path.dirname(HERE)
HYPR = os.path.join(FULL_MOON, "skel", ".config", "hypr")
IDLE = os.path.join(FULL_MOON, "system", "usr", "local", "bin", "yutu-idle")
BASH = shutil.which("bash") or "/bin/bash"

FAKE = """#!/bin/sh
echo "$(basename "$0") $*" >> "$YUTU_TEST_LOG"
case "$(basename "$0") $*" in
  "brightnessctl -c backlight get") echo "${FAKE_BRIGHTNESS-1000}" ;;
  pidof\\ *) name="$1"; running=" ${FAKE_RUNNING:-} "
    # FAKE_RUNNING_LATER: names that run from the second question about them on (a newer lock screen)
    if [ -n "${FAKE_RUNNING_LATER:-}" ] && [ "$(grep -c "^pidof $name" "$YUTU_TEST_LOG")" -gt 1 ]; then
      running="$running$FAKE_RUNNING_LATER "
    fi
    case "$running" in *" $name "*) echo 123; exit 0 ;; *) exit 1 ;; esac ;;
  loginctl\\ lock-session) exit "${FAKE_LOGINCTL_RC:-0}" ;;
  busctl\\ *) exit "${FAKE_BUSCTL_RC:-0}" ;;
  passwd\\ -S\\ *) [ -n "${FAKE_PASSWD_S:-}" ] || exit 1; echo "$2 $FAKE_PASSWD_S 2026-12-16 -1 -1 -1 -1" ;;
  flock\\ *) exit "${FAKE_FLOCK_RC:-0}" ;;
  hyprlock\\ *)
    { true >&9; } 2>/dev/null && echo "hyprlock holds the lock file" >> "$YUTU_TEST_LOG"
    if [ -n "${FAKE_HYPRLOCK_SLEEP:-}" ]; then sleep "$FAKE_HYPRLOCK_SLEEP"; echo "hyprlock exits" >> "$YUTU_TEST_LOG"; fi
    if [ -n "${FAKE_HYPRLOCK_SIGNAL:-}" ]; then kill -s "$FAKE_HYPRLOCK_SIGNAL" $$; sleep 5; fi
    exit "${FAKE_HYPRLOCK_RC:-0}" ;;
  hyprctl\\ *)
    { true >&9; } 2>/dev/null && echo "hyprctl holds the lock file" >> "$YUTU_TEST_LOG"
    if [ -n "${FAKE_HYPRCTL_HANG:-}" ]; then echo $$ > "$YUTU_TEST_LOG.hyprctl-pid"; exec sleep "$FAKE_HYPRCTL_HANG"; fi
    printf '%s\\n' "${FAKE_HYPRCTL_OUT-}"
    exit "${FAKE_HYPRCTL_RC:-0}" ;;
esac
exit 0
"""


class IdleScript(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="yutu-idle-test-")
        self.sys = os.path.join(self.tmp, "sys")
        os.makedirs(os.path.join(self.sys, "class", "power_supply"))
        self.bin = os.path.join(self.tmp, "bin")
        os.makedirs(self.bin)
        for name in ("brightnessctl", "systemctl", "loginctl", "pidof", "hyprlock", "passwd", "busctl", "flock",
                     "hyprctl"):
            path = os.path.join(self.bin, name)
            with open(path, "w") as fh:
                fh.write(FAKE)
            os.chmod(path, 0o755)
        self.log = os.path.join(self.tmp, "calls.log")
        open(self.log, "w").close()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def supply(self, name, **files):
        d = os.path.join(self.sys, "class", "power_supply", name)
        os.makedirs(d)
        for key, value in files.items():
            with open(os.path.join(d, key), "w") as fh:
                fh.write(str(value) + "\n")

    def run_idle(self, *args, **env):
        p = subprocess.run([BASH, IDLE] + list(args), env=self.env(**env), capture_output=True, text=True,
                           timeout=20)
        return p, self.calls()

    def env(self, **env):
        e = {"PATH": self.bin + ":/usr/bin:/bin", "YUTU_SYSFS": self.sys, "YUTU_TEST_LOG": self.log,
             "HOME": self.tmp, "XDG_RUNTIME_DIR": self.tmp}
        e.update(env)
        return e

    def calls(self):
        with open(self.log) as fh:
            return [line.strip() for line in fh if line.strip()]

    # ---- executable bit and syntax
    def test_is_executable_and_parses(self):
        self.assertTrue(os.stat(IDLE).st_mode & stat.S_IXUSR)
        subprocess.run([BASH, "-n", IDLE], check=True)

    def test_unknown_command(self):
        p, calls = self.run_idle("nope")
        self.assertEqual(p.returncode, 2)
        self.assertEqual(calls, [])

    def test_help(self):
        p, _ = self.run_idle("--help")
        self.assertEqual(p.returncode, 0)
        self.assertIn("sleep-if-battery", p.stdout)
        # the whole header comment and nothing after it (its line count changes when a command is added)
        self.assertTrue(p.stdout.rstrip("\n").endswith("desktop/full-moon/tests/test_yutu_idle.py."), p.stdout)
        self.assertNotIn("set -u", p.stdout)

    # ---- sleep only on battery
    def test_no_battery_never_suspends(self):
        self.supply("AC", type="Mains", online=0)
        p, calls = self.run_idle("sleep-if-battery")
        self.assertEqual(p.returncode, 0)
        self.assertNotIn("systemctl suspend", calls)

    def test_on_mains_never_suspends(self):
        self.supply("BAT0", type="Battery", present=1, capacity=80, status="Not charging")
        self.supply("ACAD", type="Mains", online=1)
        _, calls = self.run_idle("sleep-if-battery")
        self.assertNotIn("systemctl suspend", calls)

    def test_usb_c_charger_counts_as_mains(self):
        self.supply("BAT0", type="Battery", present=1, capacity=50, status="Discharging")
        self.supply("ucsi-source-psy-USBC000:001", type="USB", online=1)
        _, calls = self.run_idle("sleep-if-battery")
        self.assertNotIn("systemctl suspend", calls)

    def test_charging_status_counts_as_mains(self):
        self.supply("BAT1", type="Battery", present=1, capacity=50, status="Charging")
        _, calls = self.run_idle("sleep-if-battery")
        self.assertNotIn("systemctl suspend", calls)

    def test_on_battery_suspends(self):
        self.supply("BAT0", type="Battery", present=1, capacity=60, status="Discharging")
        self.supply("AC", type="Mains", online=0)
        _, calls = self.run_idle("sleep-if-battery")
        self.assertEqual(calls, ["systemctl suspend"])

    def test_mouse_battery_is_not_a_laptop(self):
        self.supply("hidpp_battery_0", type="Battery", scope="Device", present=1, capacity=40,
                    status="Discharging")
        _, calls = self.run_idle("sleep-if-battery")
        self.assertNotIn("systemctl suspend", calls)

    def test_absent_battery_ignored(self):
        self.supply("BAT0", type="Battery", present=0, capacity=0, status="Unknown")
        _, calls = self.run_idle("sleep-if-battery")
        self.assertNotIn("systemctl suspend", calls)

    # ---- battery label
    def test_label_empty_without_battery(self):
        p, _ = self.run_idle("battery-label", "B23A33")
        self.assertEqual(p.stdout, "")

    def test_label_states(self):
        self.supply("BAT0", type="Battery", present=1, capacity=82, status="Discharging")
        p, _ = self.run_idle("battery-label", "B23A33")
        self.assertEqual(p.stdout.strip(), "Battery 82%")

    def test_label_charging(self):
        self.supply("BAT0", type="Battery", present=1, capacity=64, status="Charging")
        p, _ = self.run_idle("battery-label")
        self.assertEqual(p.stdout.strip(), "Charging 64%")

    def test_label_plugged_in_full(self):
        self.supply("BAT0", type="Battery", present=1, capacity=100, status="Full")
        self.supply("AC", type="Mains", online=1)
        p, _ = self.run_idle("battery-label")
        self.assertEqual(p.stdout.strip(), "Plugged in 100%")

    def test_label_low_uses_danger_colour(self):
        self.supply("BAT0", type="Battery", present=1, capacity=9, status="Discharging")
        p, _ = self.run_idle("battery-label", "B23A33")
        self.assertEqual(p.stdout.strip(), '<span foreground="#B23A33">Battery 9%</span>')

    def test_label_rejects_bad_colour(self):
        self.supply("BAT0", type="Battery", present=1, capacity=9, status="Discharging")
        p, _ = self.run_idle("battery-label", '"><b>x')
        self.assertEqual(p.stdout.strip(), "Battery 9%")

    def test_label_two_batteries_average(self):
        self.supply("BAT0", type="Battery", present=1, capacity=90, status="Discharging")
        self.supply("BAT1", type="Battery", present=1, capacity=50, status="Discharging")
        p, _ = self.run_idle("battery-label")
        self.assertEqual(p.stdout.strip(), "Battery 70%")

    # ---- dim / undim
    def test_dim_is_relative_and_saved(self):
        _, calls = self.run_idle("dim", FAKE_BRIGHTNESS="1000")
        self.assertIn("brightnessctl -q -s -c backlight set 400", calls)
        self.assertIn("brightnessctl -q -s -d *::kbd_backlight set 0", calls)

    def test_dim_never_reaches_zero(self):
        _, calls = self.run_idle("dim", FAKE_BRIGHTNESS="2")
        self.assertIn("brightnessctl -q -s -c backlight set 1", calls)

    def test_dim_skips_when_no_backlight(self):
        _, calls = self.run_idle("dim", FAKE_BRIGHTNESS="")
        self.assertFalse(any("-c backlight set" in c for c in calls))

    def test_undim_restores_both(self):
        _, calls = self.run_idle("undim")
        self.assertEqual(calls, ["brightnessctl -q -r -c backlight", "brightnessctl -q -r -d *::kbd_backlight"])

    def test_dim_without_brightnessctl_is_quiet(self):
        os.remove(os.path.join(self.bin, "brightnessctl"))
        p, calls = self.run_idle("dim", PATH=self.bin)
        self.assertEqual(p.returncode, 0)

    # ---- lock
    def test_lock_through_hypridle(self):
        _, calls = self.run_idle("lock", FAKE_RUNNING="hypridle")
        self.assertEqual(calls, ["pidof hypridle", "loginctl lock-session"])

    def test_lock_without_hypridle_starts_hyprlock(self):
        _, calls = self.run_idle("lock", FAKE_RUNNING="", FAKE_PASSWD_S="P")
        self.assertEqual([c for c in calls if not c.startswith("passwd")],
                         ["pidof hypridle", "pidof hyprlock", self.FLOCK, self.HINT + "true", "hyprlock",
                          self.HINT + "false"])

    # Build #9 in the VM: the passwordless live user was locked out for good after 5 idle minutes,
    # because hyprlock ignores Enter on an empty field. No password: no lock.
    def test_lock_screen_skipped_without_password(self):
        p, calls = self.run_idle("lock-screen", FAKE_RUNNING="", FAKE_PASSWD_S="NP")
        self.assertEqual(p.returncode, 0)
        self.assertNotIn("hyprlock", calls)
        self.assertIn("no password", p.stderr)

    def test_lock_screen_with_password_locks(self):
        _, calls = self.run_idle("lock-screen", FAKE_RUNNING="", FAKE_PASSWD_S="P")
        self.assertEqual(calls[-2:], ["hyprlock", self.HINT + "false"])

    def test_lock_screen_locks_when_password_state_unknown(self):
        # passwd -S failing (no status) must never stop the lock
        _, calls = self.run_idle("lock-screen", FAKE_RUNNING="")
        self.assertEqual(calls[-2:], ["hyprlock", self.HINT + "false"])
        _, calls = self.run_idle("lock-screen", FAKE_RUNNING="", FAKE_PASSWD_S="L")
        self.assertEqual(calls[-2:], ["hyprlock", self.HINT + "false"])

    def test_lock_screen_never_starts_a_second_hyprlock(self):
        _, calls = self.run_idle("lock-screen", FAKE_RUNNING="hyprlock", FAKE_PASSWD_S="P")
        self.assertEqual(calls, ["pidof hyprlock"])

    def test_lock_never_starts_a_second_hyprlock(self):
        _, calls = self.run_idle("lock", FAKE_RUNNING="hyprlock")
        self.assertNotIn("hyprlock", calls)

    def test_lock_falls_back_when_loginctl_fails(self):
        _, calls = self.run_idle("lock", FAKE_RUNNING="hypridle", FAKE_LOGINCTL_RC="1")
        self.assertEqual(calls[-2:], ["hyprlock", self.HINT + "false"])

    # ---- logind's locked hint (hypridle's on-lock / on-unlock hooks)
    HINT = ("busctl --system --quiet --timeout=5 call org.freedesktop.login1 /org/freedesktop/login1/session/auto "
            "org.freedesktop.login1.Session SetLockedHint b ")
    FLOCK = "flock -n -E 75 9"
    ASK = "hyprctl locked"
    RECHECK = "pidof hyprlock"  # after a failed lock screen: is a newer one running?

    def locker_calls(self, calls):
        return [c for c in calls if not c.startswith("passwd")]

    # The hint follows the life of the lock screen: set just before it starts, cleared when it exits, so
    # it cannot stay on when hypridle (whose on-unlock hook also clears it) is dead or was restarted.
    def test_lock_screen_ties_the_hint_to_the_locker(self):
        p, calls = self.run_idle("lock-screen", FAKE_RUNNING="", FAKE_PASSWD_S="P")
        self.assertEqual(p.returncode, 0)
        self.assertEqual(self.locker_calls(calls),
                         ["pidof hyprlock", self.FLOCK, self.HINT + "true", "hyprlock", self.HINT + "false"])

    # hyprlock's own error exits (1, almost always before any lock exists: hyprlock 0.9.8 src/main.cpp,
    # src/core/hyprlock.cpp exit(1)) clear the hint when the compositor gives no answer (the stand-in
    # hyprctl prints nothing here), so a broken lock screen cannot keep alerts quiet.
    def test_locker_error_exit_clears_the_hint(self):
        for rc in ("1", "127"):
            with self.subTest(rc=rc):
                open(self.log, "w").close()
                p, calls = self.run_idle("lock-screen", FAKE_RUNNING="", FAKE_PASSWD_S="P", FAKE_HYPRLOCK_RC=rc)
                self.assertEqual(p.returncode, int(rc))
                self.assertEqual(self.locker_calls(calls),
                                 ["pidof hyprlock", self.FLOCK, self.HINT + "true", "hyprlock", self.ASK,
                                  self.RECHECK, self.HINT + "false"])

    # A lock screen killed by a signal (crash, out-of-memory killer, compositor gone) leaves the session
    # locked (Hyprland 0.57.2 src/protocols/SessionLock.cpp: a dying lock client is only destroyed, lines
    # 118-119; only unlock-and-destroy unlocks, lines 130-147), so the hint must stay on: alerts stay quiet
    # on the locked screen until a lock screen really unlocks and hypridle's on-unlock hook clears it.
    # (Here the stand-in hyprctl prints nothing: no answer from the compositor.)
    def test_locker_killed_by_a_signal_leaves_the_hint_on(self):
        cases = [("KILL", 128 + signal.SIGKILL), ("TERM", 128 + signal.SIGTERM)]
        for name, rc in cases:
            with self.subTest(signal=name):
                open(self.log, "w").close()
                p, calls = self.run_idle("lock-screen", FAKE_RUNNING="", FAKE_PASSWD_S="P",
                                         FAKE_HYPRLOCK_SIGNAL=name)
                self.assertEqual(p.returncode, rc)
                self.assertEqual(self.locker_calls(calls),
                                 ["pidof hyprlock", self.FLOCK, self.HINT + "true", "hyprlock", self.ASK])
        # a crash (SIGSEGV 139, SIGABRT 134) reaches bash as the same status; given as exit codes here so
        # no crash report is made on the machine running the tests
        for rc in ("134", "139"):
            with self.subTest(rc=rc):
                open(self.log, "w").close()
                p, calls = self.run_idle("lock-screen", FAKE_RUNNING="", FAKE_PASSWD_S="P", FAKE_HYPRLOCK_RC=rc)
                self.assertEqual(p.returncode, int(rc))
                self.assertNotIn(self.HINT + "false", calls)

    def test_signal_waits_for_the_locker_then_clears_the_hint(self):
        # TERM, HUP or INT to the wrapper must neither kill the lock screen nor skip clearing the hint.
        for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            with self.subTest(sig=sig.name):
                open(self.log, "w").close()
                proc = subprocess.Popen([BASH, IDLE, "lock-screen"], stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL,
                                        env=self.env(FAKE_RUNNING="", FAKE_PASSWD_S="P", FAKE_HYPRLOCK_SLEEP="1"))
                deadline = time.time() + 10
                while "hyprlock" not in self.calls() and time.time() < deadline:
                    time.sleep(0.02)
                time.sleep(0.1)
                proc.send_signal(sig)
                proc.wait(timeout=20)
                self.assertEqual(self.locker_calls(self.calls()),
                                 ["pidof hyprlock", self.FLOCK, self.HINT + "true", "hyprlock", "hyprlock exits",
                                  self.HINT + "false"])

    # ---- where the exit status alone cannot know: the compositor's own answer (hyprctl locked: Hyprland
    # 0.57.2 src/ipc/s1/Commands.cpp getIsLocked prints true or false), asked once after hyprlock exits.
    # ERROR is an error exit, SIGNAL a status of 128 or more (a crash, given as an exit code so no crash
    # report is made on the machine running the tests).
    ERROR, SIGNAL = "1", "139"

    def lock_and_exit(self, status, **env):
        open(self.log, "w").close()
        base = {"FAKE_RUNNING": "", "FAKE_PASSWD_S": "P", "FAKE_HYPRLOCK_RC": status}
        base.update(env)
        p, calls = self.run_idle("lock-screen", **base)
        self.assertEqual(p.returncode, int(status))
        return self.locker_calls(calls)

    def started(self):
        return ["pidof hyprlock", self.FLOCK, self.HINT + "true", "hyprlock"]

    # Exit 0 is an unlock that the compositor has already handled (hyprlock 0.9.8 releaseSessionLock waits
    # for a round trip after unlock-and-destroy), so it is never asked, whatever it would say.
    def test_unlock_clears_the_hint_without_asking(self):
        calls = self.lock_and_exit("0", FAKE_HYPRCTL_OUT="true")
        self.assertEqual(calls, self.started() + [self.HINT + "false"])

    # Case (d): hyprlock fails after it had locked (src/main.cpp line 95). The session stays locked, so the
    # hint must stay on.
    def test_error_exit_while_still_locked_keeps_the_hint(self):
        for status in ("1", "127"):
            with self.subTest(status=status):
                calls = self.lock_and_exit(status, FAKE_HYPRCTL_OUT="true")
                self.assertEqual(calls, self.started() + [self.ASK])

    def test_error_exit_when_unlocked_clears_the_hint(self):
        calls = self.lock_and_exit(self.ERROR, FAKE_HYPRCTL_OUT="false")
        self.assertEqual(calls, self.started() + [self.ASK, self.RECHECK, self.HINT + "false"])

    # The opposite case: hyprlock killed before it had asked for the lock. The session is not locked, so the
    # hint must not keep alerts quiet at an open desktop.
    def test_signal_before_the_lock_clears_the_hint(self):
        calls = self.lock_and_exit(self.SIGNAL, FAKE_HYPRCTL_OUT="false")
        self.assertEqual(calls, self.started() + [self.ASK, self.RECHECK, self.HINT + "false"])
        open(self.log, "w").close()
        p, calls = self.run_idle("lock-screen", FAKE_RUNNING="", FAKE_PASSWD_S="P", FAKE_HYPRLOCK_SIGNAL="KILL",
                                 FAKE_HYPRCTL_OUT="false")
        self.assertEqual(p.returncode, 128 + signal.SIGKILL)
        self.assertEqual(self.locker_calls(calls), self.started() + [self.ASK, self.RECHECK, self.HINT + "false"])

    def test_signal_while_locked_keeps_the_hint(self):
        calls = self.lock_and_exit(self.SIGNAL, FAKE_HYPRCTL_OUT="true")
        self.assertEqual(calls, self.started() + [self.ASK])

    # No clear answer: the rule of the exit status alone (an error exit clears, a signal leaves the hint on).
    def test_no_control_tool_keeps_the_status_rule(self):
        os.remove(os.path.join(self.bin, "hyprctl"))
        self.assertEqual(self.lock_and_exit(self.ERROR), self.started() + [self.RECHECK, self.HINT + "false"])
        self.assertEqual(self.lock_and_exit(self.SIGNAL), self.started())

    def test_no_time_limit_tool_means_no_question(self):
        # without timeout(1) the question could hang, so it is not asked at all. PATH holds the stand-ins and
        # the two tools they use themselves, but no timeout.
        tools = os.path.join(self.tmp, "tools")
        os.makedirs(tools)
        for name in ("basename", "sleep"):
            os.symlink(shutil.which(name), os.path.join(tools, name))
        path = self.bin + ":" + tools
        calls = self.lock_and_exit(self.ERROR, PATH=path, FAKE_HYPRCTL_OUT="true")
        self.assertEqual(calls, self.started() + [self.RECHECK, self.HINT + "false"])
        calls = self.lock_and_exit(self.SIGNAL, PATH=path, FAKE_HYPRCTL_OUT="false")
        self.assertEqual(calls, self.started())

    def test_control_tool_that_fails_keeps_the_status_rule(self):
        failures = [
            # hyprctl 0.57.2 hyprctl/src/main.cpp: no instance variable (lines 520-525), no compositor (238-240)
            ("HYPRLAND_INSTANCE_SIGNATURE not set! (is hyprland running?)\n", "1"),
            ("Couldn't connect to /run/user/1000/hypr/x/.socket.sock. (4)", "4"),
            # a clear word with a failed status still counts as no answer
            ("true", "7"), ("false", "6"),
        ]
        for out, rc in failures:
            with self.subTest(out=out, rc=rc):
                calls = self.lock_and_exit(self.ERROR, FAKE_HYPRCTL_OUT=out, FAKE_HYPRCTL_RC=rc)
                self.assertEqual(calls, self.started() + [self.ASK, self.RECHECK, self.HINT + "false"])
                calls = self.lock_and_exit(self.SIGNAL, FAKE_HYPRCTL_OUT=out, FAKE_HYPRCTL_RC=rc)
                self.assertEqual(calls, self.started() + [self.ASK])

    def test_control_tool_that_prints_nonsense_keeps_the_status_rule(self):
        # "unknown request" is what a compositor without this request answers (src/ipc/s1/S1.cpp line 107)
        for out in ("", "unknown request", "yes", "True", " true", "true false", "true\ntrue",
                    '{"locked": true}'):
            with self.subTest(out=out):
                calls = self.lock_and_exit(self.ERROR, FAKE_HYPRCTL_OUT=out)
                self.assertEqual(calls, self.started() + [self.ASK, self.RECHECK, self.HINT + "false"])
        for out in ("", "unknown request", "no", "False", "false true", '{"locked": false}'):
            with self.subTest(out=out):
                calls = self.lock_and_exit(self.SIGNAL, FAKE_HYPRCTL_OUT=out)
                self.assertEqual(calls, self.started() + [self.ASK])

    def test_control_tool_that_never_returns_is_cut_short(self):
        pid_file = self.log + ".hyprctl-pid"
        for status, after in ((self.ERROR, [self.RECHECK, self.HINT + "false"]), (self.SIGNAL, [])):
            with self.subTest(status=status):
                start = time.monotonic()
                calls = self.lock_and_exit(status, FAKE_HYPRCTL_HANG="12", FAKE_HYPRCTL_OUT="true")
                self.assertLess(time.monotonic() - start, 8)
                self.assertEqual(calls, self.started() + [self.ASK] + after)
                # and the stalled hyprctl is gone: nothing is left running
                with open(pid_file) as fh:
                    pid = int(fh.read())
                os.remove(pid_file)
                deadline = time.time() + 3
                while time.time() < deadline:
                    try:
                        os.kill(pid, 0)
                    except ProcessLookupError:
                        break
                    time.sleep(0.05)
                with self.assertRaises(ProcessLookupError):
                    os.kill(pid, 0)

    # Item (g) of vm/checks/idle-lock-steps.md: the lock file is let go before Hyprland is asked, so a newer
    # lock request can set the hint and start its own hyprlock while this wrapper waits for the answer.
    # Hyprland still says false until that hyprlock asks for the lock, and this wrapper must not clear the hint
    # the newer one has just set. (The stand-in pidof reports hyprlock from its second question on.)
    def test_newer_lock_screen_keeps_its_hint(self):
        for status, out in ((self.ERROR, "false"), (self.SIGNAL, "false"), (self.ERROR, "")):
            with self.subTest(status=status, out=out):
                calls = self.lock_and_exit(status, FAKE_RUNNING_LATER="hyprlock", FAKE_HYPRCTL_OUT=out)
                self.assertEqual(calls, self.started() + [self.ASK, self.RECHECK])

    # The question comes after the lock file is let go: a hyprctl holding it (up to 3 s when Hyprland is slow)
    # would turn a new lock request away, and the machine could then sleep unlocked. hyprlock never holds it.
    def test_question_never_holds_the_lock_file(self):
        for status, out in (("0", ""), (self.ERROR, "true"), (self.ERROR, "false"), (self.SIGNAL, "false")):
            with self.subTest(status=status, out=out):
                calls = self.lock_and_exit(status, FAKE_HYPRCTL_OUT=out)
                if status != "0":
                    self.assertIn(self.ASK, calls)
                self.assertEqual([c for c in calls if c.endswith("holds the lock file")], [])

    def test_no_second_locker_while_one_is_starting(self):
        # flock -n -E 75: the lock file is held by a wrapper whose hyprlock is not up yet
        p, calls = self.run_idle("lock-screen", FAKE_RUNNING="", FAKE_PASSWD_S="P", FAKE_FLOCK_RC="75")
        self.assertEqual(p.returncode, 0)
        self.assertEqual(self.locker_calls(calls), ["pidof hyprlock", self.FLOCK])

    def test_other_flock_trouble_still_locks(self):
        _, calls = self.run_idle("lock-screen", FAKE_RUNNING="", FAKE_PASSWD_S="P", FAKE_FLOCK_RC="1")
        self.assertEqual(self.locker_calls(calls),
                         ["pidof hyprlock", self.FLOCK, self.HINT + "true", "hyprlock", self.HINT + "false"])
        open(self.log, "w").close()
        _, calls = self.run_idle("lock-screen", FAKE_RUNNING="", FAKE_PASSWD_S="P", XDG_RUNTIME_DIR="")
        self.assertEqual(self.locker_calls(calls),
                         ["pidof hyprlock", self.HINT + "true", "hyprlock", self.HINT + "false"])

    # Before sleep: hypridle runs before_sleep_cmd (loginctl lock-session), logind sends Lock, hypridle
    # runs lock_cmd through /bin/sh -c (hypridle 0.1.8 src/core/Hypridle.cpp spawn). Run that lock_cmd the
    # same way and check what it does.
    def test_sleep_path_locks_through_the_wrapper(self):
        _, entries, _ = read_hyprlang(os.path.join(HYPR, "hypridle.conf"))
        general = {k: v for c, k, v in entries if c == "general"}
        self.assertEqual(general["before_sleep_cmd"], "loginctl lock-session")
        os.symlink(IDLE, os.path.join(self.bin, "yutu-idle"))
        subprocess.run(["/bin/sh", "-c", general["lock_cmd"]], timeout=20,
                       env=self.env(FAKE_RUNNING="", FAKE_PASSWD_S="P"))
        self.assertEqual(self.locker_calls(self.calls()),
                         ["pidof hyprlock", self.FLOCK, self.HINT + "true", "hyprlock", self.HINT + "false"])

    def test_locked_hint_on_and_off(self):
        p, calls = self.run_idle("locked-hint", "on")
        self.assertEqual((p.returncode, calls), (0, [self.HINT + "true"]))
        open(self.log, "w").close()
        p, calls = self.run_idle("locked-hint", "off")
        self.assertEqual((p.returncode, calls), (0, [self.HINT + "false"]))

    def test_locked_hint_refused_is_not_an_error(self):
        # logind missing, no session or "Only owner of session may set locked hint": hypridle must not care
        p, calls = self.run_idle("locked-hint", "on", FAKE_BUSCTL_RC="1")
        self.assertEqual((p.returncode, calls), (0, [self.HINT + "true"]))

    def test_locked_hint_without_busctl_is_quiet(self):
        os.remove(os.path.join(self.bin, "busctl"))
        p, calls = self.run_idle("locked-hint", "on", PATH=self.bin)
        self.assertEqual((p.returncode, calls, p.stderr), (0, [], ""))

    def test_locked_hint_needs_on_or_off(self):
        for args in ((), ("yes",), ("true",)):
            p, calls = self.run_idle("locked-hint", *args)
            self.assertEqual((p.returncode, calls), (2, []))


# ------------------------------------------------------------------ hyprlang configs

def read_hyprlang(path):
    """Minimal hyprlang reader: returns (variables in order, [(category path, key, value)], errors).
    Follows hyprlang rules that matter here: '#' starts a comment ('##' is a literal '#'),
    $name = value defines a variable, $name in values is replaced at parse time."""
    variables, entries, errors, stack = {}, [], [], []
    with open(path, encoding="utf-8") as fh:
        for n, raw in enumerate(fh, 1):
            line = re.sub(r"(?<!#)#(?!#).*$", "", raw).replace("##", "#").strip()
            if not line:
                continue
            if line.endswith("{"):
                stack.append(line[:-1].strip())
                continue
            if line == "}":
                if not stack:
                    errors.append("line %d: stray }" % n)
                else:
                    stack.pop()
                continue
            if "=" not in line:
                errors.append("line %d: no '=': %s" % (n, line))
                continue
            key, value = (s.strip() for s in line.split("=", 1))
            if key.startswith("$"):
                variables[key[1:]] = value
                continue
            for name in sorted(re.findall(r"\$([a-z_][a-z0-9_]*)", value), key=len, reverse=True):
                if name.startswith("yutu_"):
                    if name not in variables:
                        errors.append("line %d: $%s used before it is defined" % (n, name))
                    else:
                        value = value.replace("$" + name, variables[name])
            entries.append(("/".join(stack), key, value))
    if stack:
        errors.append("unclosed category at end of file: %s" % stack)
    return variables, entries, errors


COLOR = re.compile(r"^rgba\([0-9a-f]{8}\)$")

# The names Moon Mirror must write into ~/.config/hypr/yutu-lock-look.conf (see hyprlock.conf).
LOOK_VARIABLES = {
    "yutu_font_ui", "yutu_font_title", "yutu_radius_small", "yutu_lock_background",
    "yutu_canvas", "yutu_scrim", "yutu_raised", "yutu_text", "yutu_muted", "yutu_border",
    "yutu_primary", "yutu_secondary", "yutu_danger", "yutu_danger_hex", "yutu_seal", "yutu_seal_text",
    "yutu_shadow", "yutu_motion", "yutu_speed_quick", "yutu_speed_standard", "yutu_speed_exit",
}


class HyprlockConf(unittest.TestCase):
    path = os.path.join(HYPR, "hyprlock.conf")

    def setUp(self):
        self.vars, self.entries, self.errors = read_hyprlang(self.path)

    def values(self, category, key):
        return [v for c, k, v in self.entries if c == category and k == key]

    def test_parses(self):
        self.assertEqual(self.errors, [])

    def test_look_variables_all_have_defaults(self):
        self.assertEqual(set(self.vars), LOOK_VARIABLES)

    def test_colour_defaults_are_hyprlang_colours(self):
        for name, value in self.vars.items():
            if name in ("yutu_canvas", "yutu_scrim", "yutu_raised", "yutu_text", "yutu_muted", "yutu_border",
                        "yutu_primary", "yutu_secondary", "yutu_danger", "yutu_seal", "yutu_seal_text",
                        "yutu_shadow"):
                self.assertRegex(value, COLOR, name)
        self.assertRegex(self.vars["yutu_danger_hex"], r"^[0-9A-Fa-f]{6}$")

    def test_source_is_relative_and_error_tolerant(self):
        with open(self.path, encoding="utf-8") as fh:
            text = fh.read()
        self.assertRegex(text, r"# hyprlang noerror true\nsource = yutu-lock-look\.conf\n# hyprlang noerror false")
        # every default is defined before the source line, every use after it
        self.assertLess(text.index("$yutu_speed_exit ="), text.index("source ="))
        self.assertLess(text.index("source ="), text.index("general {"))

    def test_animation_speeds_are_whole_numbers(self):
        # hyprlock stores animation speed in an integer.
        for value in self.values("animations", "animation"):
            self.assertRegex(value.split(",")[2].strip(), r"^[1-9][0-9]*$", value)
        for name in ("yutu_speed_quick", "yutu_speed_standard", "yutu_speed_exit"):
            self.assertRegex(self.vars[name], r"^[1-9][0-9]*$")
        self.assertLess(int(self.vars["yutu_speed_exit"]), int(self.vars["yutu_speed_standard"]))

    def test_password_states_and_safety(self):
        self.assertEqual(self.values("general", "ignore_empty_input"), ["true"])
        for key in ("outer_color", "check_color", "fail_color", "capslock_color", "inner_color", "font_color"):
            [value] = self.values("input-field", key)
            self.assertRegex(value, COLOR, key)
        self.assertEqual(len({self.values("input-field", k)[0] for k in ("outer_color", "check_color", "fail_color")}),
                         3, "idle, checking and wrong must look different")
        self.assertEqual(self.values("input-field", "fade_on_empty"), ["false"])

    def test_design_tokens(self):
        sizes = {int(v) for v in self.values("label", "font_size")}
        self.assertTrue(sizes <= {12, 14, 18, 24, 40, 72}, sizes)
        for key in ("position", "size"):
            for v in self.values("label", key) + self.values("shape", key) + self.values("input-field", key):
                for part in v.replace("%", "").split(","):
                    if not v.strip().endswith("%"):
                        self.assertEqual(int(part) % 4, 0, "%s %s not on the 4 px grid" % (key, v))

    def test_one_chinese_accent_in_title_font(self):
        texts = self.values("label", "text")
        cjk = [t for t in texts if re.search(r"[一-鿿]", t)]
        self.assertEqual(cjk, ["玉兔"])
        fonts = self.values("label", "font_family")
        self.assertEqual(fonts.count(self.vars["yutu_font_title"]), 1)

    def test_no_brand_names_or_em_dashes_in_ui_text(self):
        ui = self.values("label", "text") + self.values("input-field", "placeholder_text") + \
            self.values("input-field", "check_text") + self.values("input-field", "fail_text")
        for t in ui:
            self.assertNotIn("—", t)
            self.assertNotIn("!", t)
            self.assertNotRegex(t.lower(), r"hypr|arch|mac|windows|android|chrome")

    def test_commands_are_cheap(self):
        for t in self.values("label", "text"):
            m = re.match(r"cmd\[update:(\d+)\]", t)
            if m:
                self.assertGreaterEqual(int(m.group(1)), 60000, t)


class HypridleConf(unittest.TestCase):
    path = os.path.join(HYPR, "hypridle.conf")

    def setUp(self):
        self.vars, self.entries, self.errors = read_hyprlang(self.path)

    def listeners(self):
        out, cur = [], None
        with open(self.path, encoding="utf-8") as fh:
            for raw in fh:
                line = re.sub(r"#.*$", "", raw).strip()
                if line == "listener {":
                    cur = {}
                elif line == "}" and cur is not None:
                    out.append(cur)
                    cur = None
                elif cur is not None and "=" in line:
                    k, v = (s.strip() for s in line.split("=", 1))
                    cur[k] = v
        return out

    def test_parses(self):
        self.assertEqual(self.errors, [])

    def test_timeline(self):
        got = [(int(l["timeout"]), l.get("on-timeout", "")) for l in self.listeners()]
        self.assertEqual(got, [
            (240, "yutu-idle dim"),
            (300, "loginctl lock-session"),
            (360, "hyprctl dispatch 'hl.dsp.dpms({action = \"off\"})'"),
            (900, "yutu-idle sleep-if-battery"),
        ])

    def test_every_listener_honours_inhibitors(self):
        for l in self.listeners():
            self.assertNotIn("ignore_inhibit", l)
        general = {k: v for c, k, v in self.entries if c == "general"}
        for key in ("ignore_dbus_inhibit", "ignore_systemd_inhibit", "ignore_wayland_inhibit"):
            self.assertNotIn(key, general)

    def test_general(self):
        general = {k: v for c, k, v in self.entries if c == "general"}
        self.assertEqual(general["lock_cmd"], "yutu-idle lock-screen")
        self.assertEqual(general["before_sleep_cmd"], "loginctl lock-session")
        self.assertIn("dpms", general["after_sleep_cmd"])
        # logind's locked hint follows the lock screen (read by Askaroo's message alerts)
        self.assertEqual(general["on_lock_cmd"], "yutu-idle locked-hint on")
        self.assertEqual(general["on_unlock_cmd"], "yutu-idle locked-hint off")

    # The general options hypridle 0.1.8 (Arch extra, Dec 2026) registers, from its
    # src/config/ConfigManager.cpp. A misspelt option is only skipped by hypridle, but then its job
    # (locking, the locked hint) silently never happens, so every name must be one of these.
    KNOWN_GENERAL = {"lock_cmd", "unlock_cmd", "on_lock_cmd", "on_unlock_cmd", "before_sleep_cmd",
                     "after_sleep_cmd", "ignore_dbus_inhibit", "ignore_systemd_inhibit",
                     "ignore_wayland_inhibit", "inhibit_sleep"}
    KNOWN_LISTENER = {"timeout", "on-timeout", "on-resume", "ignore_inhibit", "condition_cmd", "condition_retry"}

    def test_only_known_option_names(self):
        for category, key, _ in self.entries:
            if category == "general":
                self.assertIn(key, self.KNOWN_GENERAL)
            else:
                self.assertEqual(category, "listener")
                self.assertIn(key, self.KNOWN_LISTENER)

    # inhibit_sleep = 3: hold every suspend until the lock screen is up, whatever lock_cmd is called (the
    # default 2 only does so when the command names the locker itself). Each claim names its source.
    def test_sleep_waits_for_the_lock(self):
        general = {k: v for c, k, v in self.entries if c == "general"}
        self.assertEqual(general["inhibit_sleep"], "3")
        with open(self.path, encoding="utf-8") as fh:
            text = fh.read()
        block = text[text.index("# Lock before any suspend"):text.index("inhibit_sleep = 3")]
        for source in ("hypridle 0.1.8", "src/core/Hypridle.cpp", "src/config/ConfigManager.cpp",
                       "hyprland 0.57.2", "src/managers/SessionLockManager.cpp", "InhibitDelayMaxSec",
                       "systemd 262", "src/login/logind-dbus.c", "src/login/logind-inhibit.c"):
            self.assertIn(source, block)
        self.assertNotIn("inhibit_sleep = 2 holds", text)

    def test_suspend_never_unconditional(self):
        for l in self.listeners():
            self.assertNotIn("systemctl suspend", l.get("on-timeout", ""))


class YutuLockLua(unittest.TestCase):
    path = os.path.join(HYPR, "yutu-lock.lua")

    def setUp(self):
        with open(self.path, encoding="utf-8") as fh:
            self.text = fh.read()
        self.code = "\n".join(re.sub(r"--.*$", "", l) for l in self.text.splitlines())

    def test_balanced(self):
        code = re.sub(r'"(\\.|[^"\\])*"', '""', self.code)
        for a, b in ("()", "{}", "[]"):
            self.assertEqual(code.count(a), code.count(b), a + b)
        opens = len(re.findall(r"\bfunction\b", code))
        ends = len(re.findall(r"\bend\b", code))
        self.assertEqual(opens, ends)

    def test_only_known_api(self):
        with open(os.path.join(HYPR, "hyprland.lua"), encoding="utf-8") as fh:
            known = set(re.findall(r"\bhl(?:\.[a-z_]+)+", fh.read()))
        used = set(re.findall(r"\bhl(?:\.[a-z_]+)+", self.code))
        self.assertTrue(used <= known, used - known)

    def test_binds(self):
        self.assertIn('hl.bind("SUPER + L", hl.dsp.exec_cmd(lock)', self.code)
        self.assertIn('hl.bind("switch:on:Lid Switch", hl.dsp.exec_cmd(lock)', self.code)
        self.assertIn('local lock = "yutu-idle lock"', self.code)

    def test_starts_hypridle_once_at_start(self):
        # logind's locked hint is cleared first, so a hypridle started again by hand after it died while
        # locked does not leave a hint that the old one set (the new one sets it again if still locked).
        start = re.search(r'hl\.on\("hyprland\.start", function\(\)\s*(.*?)\s*end\)', self.code, re.S)
        self.assertEqual(start.group(1).strip(),
                         'hl.exec_cmd("yutu-idle locked-hint off; command -v hypridle >/dev/null && hypridle")')
        self.assertEqual(self.code.count("hypridle\")"), 1)

    def test_idle_inhibit_rules(self):
        modes = re.findall(r'idle_inhibit\s*=\s*"([a-z]+)"', self.code)
        self.assertEqual(modes, ["fullscreen", "focus"])

    def test_no_loops_or_sleeps(self):
        self.assertNotRegex(self.code, r"\bwhile\b|\bsleep\b|os\.execute|io\.popen")


if __name__ == "__main__":
    unittest.main()
