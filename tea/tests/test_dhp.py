#!/usr/bin/env python3
"""dhp (Da Hong Pao) with a fake systemctl: tea names resolve to the right unit, user units get --user,
important units are protected, and nothing reaches systemctl that it should not."""
import os
import stat
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "bin", "dhp")
NAMES = os.path.join(HERE, "..", "share", "tea-names.conf")

# A systemctl that logs its arguments and answers like the real one for a few units.
FAKE_SYSTEMCTL = r'''#!/bin/sh
printf '%s\n' "$*" >> "$DHP_TEST_LOG"
user=""
[ "$1" = --user ] && { user=1; shift; }
# dhp puts -- before every unit name it acts on; read the words around it as the real tool does.
for a; do shift; [ "$a" = -- ] || set -- "$@" "$a"; done
case "$1" in
  show)
    unit=$5
    case "$unit" in snapper-timeline.timer) echo not-found ;; *) echo loaded ;; esac ;;
  is-active)
    case "$2" in NetworkManager.service) echo active ;; bluetooth.service) echo failed; exit 3 ;;
                 *) echo inactive; exit 3 ;; esac ;;
  is-enabled) echo enabled ;;
  status) echo "status of $3"; [ "$3" = bluetooth.service ] && exit 3; [ "$3" = broken.service ] && exit 4 ;;
esac
exit 0
'''


class Dhp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.bin = os.path.join(self.tmp.name, "bin")
        os.makedirs(self.bin)
        self.log = os.path.join(self.tmp.name, "log")
        self.write_tool("systemctl", FAKE_SYSTEMCTL)

    def tearDown(self):
        self.tmp.cleanup()

    def bare_path(self):
        """A PATH with the basic tools only: no systemctl, even when the test machine has one."""
        bare = os.path.join(self.tmp.name, "bare")
        os.makedirs(bare, exist_ok=True)
        for tool in ("bash", "cat", "tr", "dirname", "grep", "sed", "printf"):
            for d in ("/usr/bin", "/bin"):
                if os.path.exists(os.path.join(d, tool)) and not os.path.exists(os.path.join(bare, tool)):
                    os.symlink(os.path.join(d, tool), os.path.join(bare, tool))
        return bare

    def write_tool(self, name, body):
        path = os.path.join(self.bin, name)
        with open(path, "w") as f:
            f.write(body)
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)

    def run_dhp(self, *args, names=NAMES, stdin=subprocess.DEVNULL, path=None):
        env = dict(os.environ, PATH=path or (self.bin + ":/usr/bin:/bin"), HOME=self.tmp.name, DHP_TEST_LOG=self.log,
                   NO_COLOR="1", XDG_CONFIG_HOME=os.path.join(self.tmp.name, "config"))
        env.pop("DHP_TEA_NAMES", None)
        if names is not None:
            env["DHP_TEA_NAMES"] = names
        return subprocess.run(["/bin/bash", SCRIPT] + list(args), capture_output=True, text=True, env=env, stdin=stdin)

    def calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return f.read().splitlines()

    def test_help_and_version_need_no_systemctl(self):
        bare = self.bare_path()
        for args in ([], ["--help"], ["help"]):
            r = self.run_dhp(*args, path=bare)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("dhp status  <tea or unit>", r.stdout)
        r = self.run_dhp("--version", path=bare)
        self.assertEqual(r.returncode, 0)
        self.assertIn("dhp (Da Hong Pao)", r.stdout)

    def test_missing_systemctl_is_a_clear_error(self):
        r = self.run_dhp("list", path=self.bare_path())
        self.assertEqual(r.returncode, 1)
        self.assertIn("systemctl not found", r.stderr)

    def test_tea_name_any_case_spaces_or_dashes(self):
        for name in (["lapsang-souchong"], ["Lapsang", "Souchong"], ["LAPSANG_SOUCHONG"]):
            os.path.exists(self.log) and os.remove(self.log)
            r = self.run_dhp("status", *name)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("Lapsang Souchong (NetworkManager.service)", r.stdout)
            self.assertEqual(self.calls(), ["status --no-pager -- NetworkManager.service"])

    def test_exact_name_wins_over_longer_names(self):
        r = self.run_dhp("status", "pu-erh")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.calls(), ["status --no-pager -- snapper-timeline.timer"])

    def test_unique_prefix_resolves_and_ambiguous_prefix_lists_choices(self):
        r = self.run_dhp("start", "kee")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.calls(), ["start -- bluetooth.service"])
        r = self.run_dhp("start", "jasmine")
        self.assertEqual(r.returncode, 1)
        self.assertIn("matches more than one tea", r.stderr)
        self.assertIn("Jasmine Pearl", r.stderr)
        self.assertIn("Jasmine Blossom", r.stderr)
        self.assertEqual(self.calls(), ["start -- bluetooth.service"])

    def test_user_units_use_systemctl_user(self):
        r = self.run_dhp("restart", "jasmine", "pearl")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.calls(), ["--user restart -- pipewire.service"])

    def test_plain_unit_names_and_service_suffix(self):
        r = self.run_dhp("start", "sshd")
        self.assertEqual(r.returncode, 0, r.stderr)
        r = self.run_dhp("start", "fstrim.timer")
        self.assertEqual(self.calls(), ["show -p LoadState --value -- sshd.service", "start -- sshd.service",
                                        "show -p LoadState --value -- fstrim.timer", "start -- fstrim.timer"])

    def test_unit_names_with_shell_characters_are_refused(self):
        for bad in ("foo;reboot", "$(id)", "a b|c", "../x"):
            r = self.run_dhp("start", bad)
            self.assertNotEqual(r.returncode, 0, bad)
        # "../x" is a valid-looking unit name to systemctl's own rules only if it has no slash.
        self.assertEqual([c for c in self.calls() if "/" in c or ";" in c or "$" in c or "|" in c], [])

    def test_important_unit_needs_yes_without_a_terminal(self):
        r = self.run_dhp("stop", "full", "moon")
        self.assertEqual(r.returncode, 1)
        self.assertIn("refusing without a terminal", r.stderr)
        self.assertEqual(self.calls(), [])
        r = self.run_dhp("stop", "full", "moon", "--yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.calls(), ["stop -- greetd.service"])

    def test_starting_an_important_unit_asks_nothing(self):
        r = self.run_dhp("start", "white", "peony")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.calls(), ["start -- systemd-timesyncd.service"])

    def test_now_only_reaches_enable_and_disable(self):
        self.run_dhp("enable", "--now", "keemun")
        self.run_dhp("start", "--now", "keemun")
        self.assertEqual(self.calls(), ["enable --now -- bluetooth.service", "start -- bluetooth.service"])

    def test_status_of_a_stopped_unit_is_not_an_error_but_a_real_error_is(self):
        r = self.run_dhp("status", "keemun")
        self.assertEqual(r.returncode, 0, r.stderr)
        r = self.run_dhp("status", "broken")
        self.assertEqual(r.returncode, 4)

    def test_list_groups_and_states(self):
        r = self.run_dhp("list")
        self.assertEqual(r.returncode, 0, r.stderr)
        out = r.stdout
        for group in ("Boot", "Desktop", "Network", "Power", "Storage", "Sound"):
            self.assertIn("\n%s\n" % group, out)
        line = [l for l in out.splitlines() if "Lapsang Souchong" in l][0]
        self.assertIn("active", line)
        self.assertIn("●", line)
        self.assertIn("✕", [l for l in out.splitlines() if "Keemun" in l][0])
        pu = [l for l in out.splitlines() if l.strip().startswith("○ Pu-erh ")][0]
        self.assertIn("not installed", pu)
        self.assertIn("pipewire.service (user)", out)
        self.assertIn("--user show -p LoadState --value pipewire.service", self.calls())

    def test_bad_names_file_lines_are_skipped_with_a_warning(self):
        bad = os.path.join(self.tmp.name, "names.conf")
        with open(bad, "w") as f:
            f.write("# comment\n\nGroup | Good Tea | good.service | fine\nGroup | | missing.service |\n"
                    "Group | Bad Unit | bad;unit | no\n")
        r = self.run_dhp("start", "good", "tea", names=bad)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("line 4 is not", r.stderr)
        self.assertIn("line 5 is not", r.stderr)
        self.assertEqual(self.calls(), ["start -- good.service"])

    def test_no_names_file_still_takes_unit_names(self):
        # A copy of the script away from its share folder, so no names file is found at all.
        lone = os.path.join(self.tmp.name, "lone")
        os.makedirs(lone)
        with open(SCRIPT) as f, open(os.path.join(lone, "dhp"), "w") as g:
            g.write(f.read())
        env = dict(os.environ, PATH=self.bin + ":/usr/bin:/bin", HOME=self.tmp.name, DHP_TEST_LOG=self.log,
                   NO_COLOR="1", XDG_CONFIG_HOME=os.path.join(self.tmp.name, "config"))
        env.pop("DHP_TEA_NAMES", None)
        r = subprocess.run(["/bin/bash", os.path.join(lone, "dhp"), "start", "sshd"], capture_output=True,
                           text=True, env=env, stdin=subprocess.DEVNULL)
        self.assertIn("no tea-names.conf found", r.stderr)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.calls(), ["show -p LoadState --value -- sshd.service", "start -- sshd.service"])

    def test_brew_reloads(self):
        self.run_dhp("brew")
        self.run_dhp("brew", "--user")
        self.assertEqual(self.calls(), ["daemon-reload", "--user daemon-reload"])

    def test_unknown_command_and_missing_argument(self):
        r = self.run_dhp("steep")
        self.assertEqual(r.returncode, 2)
        self.assertIn("unknown command: steep", r.stderr)
        r = self.run_dhp("start")
        self.assertEqual(r.returncode, 1)
        self.assertIn("usage: dhp start", r.stderr)
        self.assertEqual(self.calls(), [])


# The fake answers LoadState from $SCTL_UNITS (one "unit state" per line; anything else is "loaded"),
# fails every other call when $SCTL_FAIL is set, and logs each call.
FAKE_FAILING = r"""#!/bin/sh
printf '%s\n' "$*" >> "$SCTL_LOG"
case "$*" in
  *"show -p LoadState --value"*)
    for last; do :; done
    state=$(awk -v u="$last" '$1 == u { print $2 }' "$SCTL_UNITS" 2>/dev/null)
    echo "${state:-loaded}"; exit 0 ;;
  *is-active*) echo active; exit 0 ;;
  *is-enabled*) echo enabled; exit 0 ;;
esac
if [ -n "$SCTL_FAIL" ]; then echo "Job for the unit failed." >&2; exit "$SCTL_FAIL"; fi
exit 0
"""


class DhpFailures(unittest.TestCase):
    """Typos, stray options, the login screen under its other name, and failed actions."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        bindir = os.path.join(self.tmp.name, "bin")
        os.makedirs(bindir)
        fake = os.path.join(bindir, "systemctl")
        with open(fake, "w") as f:
            f.write(FAKE_FAILING)
        os.chmod(fake, 0o755)
        self.log = os.path.join(self.tmp.name, "log")
        self.units = os.path.join(self.tmp.name, "units")
        open(self.units, "w").close()
        self.env = dict(os.environ, PATH=bindir + os.pathsep + os.environ["PATH"], SCTL_LOG=self.log,
                        SCTL_UNITS=self.units, DHP_TEA_NAMES=NAMES, HOME=self.tmp.name,
                        XDG_CONFIG_HOME=os.path.join(self.tmp.name, "config"), NO_COLOR="1")
        self.env.pop("SCTL_FAIL", None)

    def missing(self, *units):
        with open(self.units, "a") as f:
            f.writelines("%s not-found\n" % u for u in units)

    def dhp(self, *args, **env):
        r = subprocess.run(["/bin/bash", SCRIPT] + list(args), env=dict(self.env, **env), stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=30)
        return r.returncode, r.stdout, r.stderr

    def calls(self):
        try:
            with open(self.log) as f:
                return [line.split() for line in f.read().splitlines()]
        except FileNotFoundError:
            return []

    def changes(self):
        return [c for c in self.calls() if c[0] in ("start", "stop", "restart", "enable", "disable", "--user")]

    # ------------------------------------------------------------------ names ---
    def test_tea_names_in_any_case_and_spacing(self):
        for word in (["silver-needle"], ["Silver", "Needle"], ["SILVER_NEEDLE"], ["silv"]):
            open(self.log, "w").close()
            rc, out, err = self.dhp("restart", *word)
            self.assertEqual((rc, err), (0, ""), word)
            self.assertEqual(self.changes(), [["restart", "--", "power-profiles-daemon.service"]], word)
            self.assertIn("Silver Needle (power-profiles-daemon.service)", out)

    def test_a_user_service_goes_to_the_user_manager(self):
        rc, _, _ = self.dhp("restart", "jasmine", "pearl")
        self.assertEqual(rc, 0)
        self.assertEqual(self.changes(), [["--user", "restart", "--", "pipewire.service"]])

    def test_two_teas_with_the_same_start_are_not_guessed(self):
        rc, _, err = self.dhp("status", "pu")
        self.assertEqual(rc, 1)
        self.assertIn("matches more than one tea", err)
        self.assertIn("Pu-erh Cleanup", err)

    def test_a_plain_unit_name_still_works(self):
        rc, _, err = self.dhp("start", "sshd")
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual(self.changes(), [["start", "--", "sshd.service"]])

    def test_a_mistyped_tea_name_is_named_and_nothing_runs(self):
        self.missing("lapsong.service")
        rc, _, err = self.dhp("start", "lapsong")
        self.assertEqual(rc, 1)
        self.assertIn('no tea or service called "lapsong"', err)
        self.assertIn("Did you mean Lapsang Souchong?", err)
        self.assertEqual(self.changes(), [])

    def test_an_unknown_name_with_nothing_close(self):
        self.missing("zzz.service")
        rc, _, err = self.dhp("stop", "zzz")
        self.assertEqual(rc, 1)
        self.assertIn('no tea or service called "zzz" (see: dhp list)', err)
        self.assertNotIn("Did you mean", err)

    def test_an_option_in_place_of_a_name_is_not_passed_on(self):
        for word in ("--bogus", "-x"):
            rc, _, err = self.dhp("start", word)
            self.assertEqual(rc, 1, word)
            self.assertIn('"%s" is not an option of dhp' % word, err)
        self.assertEqual(self.calls(), [])

    def test_the_root_mount_unit_is_a_name_not_an_option(self):
        rc, _, _ = self.dhp("status", "-.mount")
        self.assertEqual(rc, 0)
        self.assertIn(["status", "--no-pager", "--", "-.mount"], self.calls())

    def test_a_broken_names_line_is_skipped_with_its_line_number(self):
        names = os.path.join(self.tmp.name, "names.conf")
        with open(names, "w") as f:
            f.write("# a comment\nNetwork | Keemun | bluetooth.service | Bluetooth\nnot a names line\n")
        rc, _, err = self.dhp("start", "keemun", DHP_TEA_NAMES=names)
        self.assertEqual(rc, 0)
        self.assertIn("line 3 is not 'group | tea name | unit | note'; skipped", err)

    def test_no_names_file_still_takes_unit_names(self):
        alone = os.path.join(self.tmp.name, "alone", "bin")             # no share/tea-names.conf beside it
        os.makedirs(alone)
        with open(SCRIPT) as src, open(os.path.join(alone, "dhp"), "w") as dst:
            dst.write(src.read())
        r = subprocess.run(["/bin/bash", os.path.join(alone, "dhp"), "start", "sshd"], stdin=subprocess.DEVNULL,
                           env=dict(self.env, DHP_TEA_NAMES=""), capture_output=True, text=True, timeout=30)
        rc, err = r.returncode, r.stderr
        self.assertEqual(rc, 0)
        self.assertIn("no tea-names.conf found", err)
        self.assertEqual(self.changes(), [["start", "--", "sshd.service"]])

    # -------------------------------------------------------- important ones ---
    def test_the_login_screen_under_either_name_is_not_stopped_without_asking(self):
        for word in ("full moon", "greetd", "display-manager"):
            rc, _, err = self.dhp("stop", word)
            self.assertEqual(rc, 1, word)
            self.assertIn("is important", err)
            self.assertIn("add --yes if you are sure", err)
        self.assertEqual(self.changes(), [])

    def test_wifi_services_are_important_too(self):
        for word in ("wpa_supplicant", "iwd", "NetworkManager"):
            rc, _, err = self.dhp("disable", word)
            self.assertEqual(rc, 1, word)
            self.assertIn("is important", err)

    def test_yes_lets_an_important_stop_through(self):
        rc, _, _ = self.dhp("--yes", "stop", "display-manager")
        self.assertEqual(rc, 0)
        self.assertEqual(self.changes(), [["stop", "--", "display-manager.service"]])

    def test_starting_an_important_service_needs_no_question(self):
        rc, _, _ = self.dhp("start", "greetd")
        self.assertEqual(rc, 0)

    # --------------------------------------------------------------- failure ---
    def test_a_failed_action_says_so_keeps_the_code_and_never_says_done(self):
        rc, out, err = self.dhp("start", "keemun", SCTL_FAIL="5")
        self.assertEqual(rc, 5)
        self.assertNotIn("Done.", out)
        self.assertIn("Job for the unit failed.", err)              # systemctl's own reason is kept
        self.assertIn("start did not finish for bluetooth.service", err)
        self.assertIn("dhp status Keemun", err)

    def test_success_says_done(self):
        rc, out, _ = self.dhp("enable", "--now", "oolong", "trim")
        self.assertEqual(rc, 0)
        self.assertIn("Done.", out)
        self.assertEqual(self.changes(), [["enable", "--now", "--", "fstrim.timer"]])

    def test_now_with_start_is_said_not_silently_dropped(self):
        rc, _, err = self.dhp("--now", "restart", "keemun")
        self.assertEqual(rc, 0)
        self.assertIn("--now only changes enable and disable", err)

    def test_status_of_a_stopped_service_is_not_an_error(self):
        rc, _, _ = self.dhp("status", "keemun", SCTL_FAIL="3")
        self.assertEqual(rc, 0)

    def test_status_that_really_fails_keeps_the_code(self):
        rc, _, _ = self.dhp("status", "keemun", SCTL_FAIL="1")
        self.assertEqual(rc, 1)

    def test_no_systemctl_is_a_clear_error(self):
        bare = os.path.join(self.tmp.name, "bare")
        os.makedirs(bare)
        for tool in ("tr", "dirname", "awk", "cat"):
            for d in ("/usr/bin", "/bin"):
                if os.path.exists(os.path.join(d, tool)):
                    os.symlink(os.path.join(d, tool), os.path.join(bare, tool))
                    break
        rc, _, err = self.dhp("list", PATH=bare)
        self.assertEqual(rc, 1)
        self.assertIn("systemctl not found", err)

    def test_an_unknown_command_is_exit_2_with_help(self):
        rc, _, err = self.dhp("steep", "keemun")
        self.assertEqual(rc, 2)
        self.assertIn("unknown command: steep", err)
        self.assertIn("Usage:", err)

    def test_an_action_without_a_name(self):
        rc, _, err = self.dhp("start")
        self.assertEqual(rc, 1)
        self.assertIn("usage: dhp start <tea name or unit>", err)

    # ------------------------------------------------------------------ list ---
    def test_list_marks_missing_services_as_not_installed(self):
        self.missing("bluetooth.service")
        rc, out, _ = self.dhp("list")
        self.assertEqual(rc, 0)
        keemun = [line for line in out.splitlines() if "Keemun" in line][0]
        self.assertIn("not installed", keemun)
        moon = [line for line in out.splitlines() if "Full Moon" in line][0]
        self.assertIn("active", moon)


if __name__ == "__main__":
    unittest.main()
