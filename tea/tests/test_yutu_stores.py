#!/usr/bin/env python3
"""Tests for yutu-stores. Runs anywhere (including macOS):
    python3 tea/tests/test_yutu_stores.py
flatpak is never run: every outside command goes through a fake runner that records it."""

import configparser
import importlib.machinery
import importlib.util
import json
import os
import re
import shutil
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "bin", "yutu-stores")
DESKTOP = os.path.join(HERE, "..", "applications", "org.yutu.GameStores.desktop")
TERMS = os.path.join(HERE, "..", "..", "askaroo", "sync", "lint", "terms.json")    # the name check's own list
GUIDE = os.path.join(HERE, "..", "share", "games.md")
YUTU_GAME = os.path.join(HERE, "..", "bin", "yutu-game")


def brand_names(text):
    """The names of other companies' products in `text`, by the name check's list, so no test spells them."""
    with open(TERMS, encoding="utf-8") as f:
        brands = [t for t in json.load(f)["terms"] if t["category"] == "brand"]
    assert len(brands) > 20, "the list of names was not read"
    return [t["id"] for t in brands if any(re.search(p, text) for p in t["patterns"])]


def load():
    loader = importlib.machinery.SourceFileLoader("yutu_stores", SCRIPT)
    spec = importlib.util.spec_from_loader("yutu_stores", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


S = load()


class Result:
    def __init__(self, returncode=0, stdout=""):
        self.returncode, self.stdout = returncode, stdout


class FakeFlatpak:
    """Pretends to be flatpak with a given set of installed refs. Records every call."""
    def __init__(self, apps=(), runtimes=(), remotes=(), branch="26.08", fail=()):
        self.apps, self.runtimes, self.remotes = list(apps), list(runtimes), list(remotes)
        self.branch, self.fail, self.calls = branch, set(fail), []      # fail: "list", or "list --runtime"

    def __call__(self, argv, **kw):
        self.calls.append(list(argv))
        sub = argv[1] if len(argv) > 1 else ""
        if any(f.split()[0] == sub and set(f.split()) <= set(argv) for f in self.fail):
            return Result(1)
        if sub == "remotes":
            return Result(0, "\n".join(self.remotes) + "\n")
        if sub == "list":
            rows = self.apps if "--app" in argv else self.runtimes
            return Result(0, "\n".join(rows) + "\n")
        if sub == "info":
            return Result(0, "org.freedesktop.Platform/x86_64/%s\n" % self.branch) if self.branch \
                else Result(1)
        return Result(0)

    def changes(self):
        return [c for c in self.calls if c[1] in ("remote-add", "install", "update", "uninstall")]


def which_from(names):
    return lambda name, path=None: ("/usr/bin/" + name) if name in names else None


def make(fake, have=("flatpak", "steam", "gamemoded"), answer="yes", sys_root=""):
    out = []
    st = S.Stores(runner=fake, which=which_from(have), ask=lambda q: answer,
                  say=lambda *a: out.append(" ".join(str(x) for x in a)), sys_root=sys_root, space=lambda: None)
    return st, out


class TestSetup(unittest.TestCase):
    def test_setup_installs_user_only_after_yes(self):
        fake = FakeFlatpak()
        st, out = make(fake)
        self.assertEqual(st.setup(), 0)
        ch = fake.changes()
        self.assertEqual(ch[0], ["flatpak", "remote-add", "--user", "--if-not-exists",
                                 "flathub", S.FLATHUB_URL])
        self.assertIn(S.LAUNCHER, ch[1])
        self.assertIn(S.PROTON_MANAGER, ch[1])
        layers = ch[2]
        self.assertIn("org.freedesktop.Platform.VulkanLayer.MangoHud//26.08", layers)
        self.assertIn("org.freedesktop.Platform.VulkanLayer.gamescope//26.08", layers)
        for c in ch:
            self.assertIn("--user", c, c)          # never system-wide, never root
            self.assertNotIn("sudo", c)

    def test_layer_branch_follows_launcher_runtime(self):
        fake = FakeFlatpak(branch="27.08")
        st, _ = make(fake)
        st.setup(yes=True)
        self.assertIn("org.freedesktop.Platform.VulkanLayer.MangoHud//27.08", fake.changes()[-1])

    def test_no_answer_changes_nothing(self):
        fake = FakeFlatpak()
        st, out = make(fake, answer="no")
        self.assertEqual(st.setup(), 1)
        self.assertEqual(fake.changes(), [])
        self.assertIn("Nothing changed.", out)

    def test_dry_run_changes_nothing(self):
        fake = FakeFlatpak()
        st, out = make(fake, answer="no")
        st.dry_run = True
        self.assertEqual(st.setup(), 0)
        self.assertEqual(fake.changes(), [])
        self.assertTrue(any("remote-add" in o for o in out))

    def test_no_proton_manager(self):
        fake = FakeFlatpak()
        st, _ = make(fake)
        st.setup(yes=True, proton_manager=False)
        self.assertNotIn(S.PROTON_MANAGER, fake.changes()[1])

    def test_missing_flatpak(self):
        fake = FakeFlatpak()
        st, out = make(fake, have=("steam",))
        self.assertEqual(st.setup(yes=True), 1)
        self.assertEqual(fake.calls, [])
        self.assertTrue(any("pacman -S --needed flatpak" in o for o in out))

    def test_install_failure_stops(self):
        fake = FakeFlatpak(fail={"install"})
        st, out = make(fake)
        self.assertEqual(st.setup(yes=True), 1)
        self.assertEqual(sum(1 for c in fake.calls if c[1] == "install"), 1)
        self.assertFalse(st.part_missing)               # nothing was added at all
        text = " ".join(out)
        self.assertNotIn("internet", text)              # D14: the output did not speak of it
        self.assertIn("Setup did not finish", text)

    def test_a_missing_part_is_said(self):
        """D-m2: "Done" was also said when the overlay and scaler parts had failed."""
        layer_fails = FakeFlatpak(fail={"install --user %s//26.08" % S.LAYERS[0]})
        no_branch = FakeFlatpak(branch=None)
        for fake in (layer_fails, no_branch):
            st, out = make(fake)
            self.assertEqual(st.setup(yes=True), 1)     # the documented code for "something missing"
            self.assertTrue(st.part_missing)
            self.assertIn("Added, but one part is missing. The games work without it.", out)
            self.assertFalse([o for o in out if o.startswith("Done")])
        fake.branch = "26.08"
        self.assertEqual(st.setup(yes=True), 0)         # the next try got it: forgotten again
        self.assertFalse(st.part_missing)
        self.assertTrue([o for o in out if o.startswith("Done")])


class TestRemoveUpdate(unittest.TestCase):
    def test_remove_only_ours_and_keeps_data(self):
        fake = FakeFlatpak(apps=[S.LAUNCHER + "\tstable", "org.other.App\tstable"],
                           runtimes=["org.freedesktop.Platform.VulkanLayer.MangoHud\t26.08",
                                     "org.freedesktop.Platform\t26.08"])
        st, _ = make(fake)
        self.assertEqual(st.remove(yes=True), 0)
        un = [c for c in fake.calls if c[1] == "uninstall"]
        first = un[0]
        self.assertIn(S.LAUNCHER, first)
        self.assertIn("org.freedesktop.Platform.VulkanLayer.MangoHud//26.08", first)
        self.assertNotIn("org.other.App", first)
        self.assertNotIn("--delete-data", " ".join(" ".join(c) for c in un))
        self.assertIn("--unused", un[1])

    def test_remove_nothing_installed(self):
        fake = FakeFlatpak()
        st, _ = make(fake)
        self.assertEqual(st.remove(yes=True), 0)
        self.assertEqual(fake.changes(), [])

    def test_remove_without_an_answer_is_not_nothing(self):
        for fail in ("list", "list --runtime"):
            fake = FakeFlatpak(apps=[S.LAUNCHER + "\tstable"], fail={fail})
            st, out = make(fake)
            self.assertEqual(st.remove(yes=True), 1)
            self.assertEqual(fake.changes(), [])
            self.assertEqual(out, ["Could not check what is installed. Nothing was removed. Try again."])

    def test_update_is_user(self):
        fake = FakeFlatpak()
        st, _ = make(fake)
        self.assertEqual(st.update(), 0)
        self.assertEqual(fake.changes(), [["flatpak", "update", "--user", "--noninteractive", "-y"]])


class TestClearEndings(unittest.TestCase):
    """Every terminal action ends with a sentence that says how it went; flatpak's own reason is kept."""

    class Said(FakeFlatpak):
        def __call__(self, argv, **kw):
            r = FakeFlatpak.__call__(self, argv, **kw)
            if r.returncode:
                r.stderr = "warning: something\nerror: Permission denied: ~/.local/share/flatpak\n"
            return r

    def test_check_failure_keeps_flatpaks_reason(self):
        fake = self.Said(apps=[S.LAUNCHER + "\tstable"], fail={"list"})
        st, out = make(fake)
        self.assertEqual(st.remove(yes=True), 1)
        self.assertEqual(out, ["Could not check what is installed. flatpak said: error: Permission denied: "
                               "~/.local/share/flatpak. Nothing was removed. Try again."])

    def test_setup_stops_before_asking_when_there_is_no_room(self):
        fake = FakeFlatpak()
        st, out = make(fake)
        st.space = lambda: "Not enough room: 1.2 GB free."
        asked = []
        st.ask = lambda q: asked.append(q) or "yes"
        self.assertEqual(st.setup(), 1)
        self.assertEqual(asked, [])
        self.assertEqual(fake.changes(), [])
        self.assertEqual(out[-1], "Not enough room: 1.2 GB free.")

    def test_adding_only_the_small_parts_is_never_refused_for_room(self):
        fake = FakeFlatpak(apps=[S.LAUNCHER + "\tstable", S.PROTON_MANAGER + "\tstable"])
        st, out = make(fake)
        st.space = lambda: "Not enough room: 1.0 GB free."
        self.assertEqual(st.setup(yes=True), 0)
        self.assertNotIn("Not enough room: 1.0 GB free.", out)
        self.assertTrue(any("VulkanLayer" in " ".join(c) for c in fake.changes()))

    def test_dry_run_setup_does_not_say_done(self):
        fake = FakeFlatpak()
        st, out = make(fake)
        st.dry_run = True
        self.assertEqual(st.setup(yes=True), 0)
        self.assertEqual(out[-1], "Dry run: nothing was changed.")
        self.assertFalse(any(l.startswith("Done.") for l in out))

    def test_remove_says_how_it_ended(self):
        fake = FakeFlatpak(apps=[S.LAUNCHER + "\tstable"])
        st, out = make(fake)
        self.assertEqual(st.remove(yes=True), 0)
        self.assertEqual(out[-1], "Removed.")
        fake = FakeFlatpak(apps=[S.LAUNCHER + "\tstable"], fail={"uninstall"})
        st, out = make(fake)
        self.assertEqual(st.remove(yes=True), 1)
        self.assertIn("Remove did not finish", out[-1])
        self.assertEqual(len([c for c in fake.calls if c[1] == "uninstall"]), 1)   # no cleanup after a failure

    def test_update_says_how_it_ended(self):
        st, out = make(FakeFlatpak())
        self.assertEqual(st.update(), 0)
        self.assertEqual(out[-1], "Up to date.")
        st, out = make(FakeFlatpak(fail={"update"}))
        self.assertEqual(st.update(), 1)
        self.assertIn("Update did not finish", out[-1])

    def test_ctrl_c_is_one_line(self):
        """The file's own __main__ block, with a main() that is interrupted (Ctrl+C at the question)."""
        import subprocess
        import sys
        with open(SCRIPT) as f:
            src = f.read()
        tail = src[src.index('if __name__ == "__main__":'):]
        r = subprocess.run([sys.executable, "-c", "import sys\nPROG = 'yutu-stores'\n"
                            "def main():\n    raise KeyboardInterrupt\n" + tail], capture_output=True, text=True)
        self.assertEqual(r.returncode, 130)
        self.assertIn("stopped. What was already added stays", r.stderr)
        self.assertNotIn("Traceback", r.stderr)


class TestOpening(unittest.TestCase):
    def test_quick_failure_is_named_normal_runs_are_not(self):
        self.assertIsNone(S.quick_exit_text(0, 2))                        # opened and closed normally
        self.assertIsNone(S.quick_exit_text(1, 3600, "error: x"))         # ran for an hour: not "could not open"
        self.assertEqual(S.quick_exit_text(1, 2, "Note: a\nerror: app/x/stable not installed\n\n"),
                         "It closed right away: error: app/x/stable not installed.")
        self.assertEqual(S.quick_exit_text(1, 2, ""), "It closed right away.")
        self.assertLessEqual(len(S.quick_exit_text(1, 2, "e" * 1000)), 200)

    def test_open_log_lives_in_the_cache(self):
        self.assertEqual(S.open_log_path({"XDG_CACHE_HOME": "/c"}), "/c/yutu/stores-open.log")
        self.assertEqual(S.open_log_path({"HOME": "/h"}), "/h/.cache/yutu/stores-open.log")


class TestStatus(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="yutu-stores-test-")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def nvidia(self, version):
        d = os.path.join(self.root, "sys", "module", "nvidia")
        os.makedirs(d)
        with open(os.path.join(d, "version"), "w") as f:
            f.write(version + "\n")

    def test_status_reads_only(self):
        fake = FakeFlatpak(remotes=["flathub"], apps=[S.LAUNCHER + "\tstable"],
                           runtimes=["org.freedesktop.Platform.VulkanLayer.MangoHud\t26.08",
                                     "org.freedesktop.Platform.VulkanLayer.gamescope\t26.08"])
        st, out = make(fake, sys_root=self.root)
        self.assertEqual(st.status(), 0)
        self.assertEqual(fake.changes(), [])
        self.assertTrue(any(o.startswith("  ok   Game launcher") for o in out))

    def test_status_with_a_part_missing_is_not_all_well(self):
        fake = FakeFlatpak(remotes=["flathub"], apps=[S.LAUNCHER + "\tstable"],
                           runtimes=["org.freedesktop.Platform.VulkanLayer.MangoHud\t26.08"])
        st, out = make(fake, sys_root=self.root)
        self.assertEqual(st.status(), 1)
        self.assertTrue(any(o.startswith("  --   launcher") and "yutu-stores setup" in o for o in out))

    def test_status_not_set_up(self):
        st, out = make(FakeFlatpak(), sys_root=self.root)
        self.assertEqual(st.status(), 1)
        self.assertTrue(any("yutu-stores setup" in o for o in out))

    def test_status_without_an_answer(self):
        """D13: no answer from flatpak is not "not installed", and no reason to set anything up."""
        for fail in ("list", "list --runtime", "info", "remotes"):
            st, out = make(FakeFlatpak(remotes=["flathub"], apps=[S.LAUNCHER, S.PROTON_MANAGER], fail={fail},
                                       runtimes=[layer + "\t26.08" for layer in S.LAYERS]), sys_root=self.root)
            self.assertEqual(st.status(), 1, fail)
            text = "\n".join(out)
            self.assertIn("could not check", text)
            self.assertIn("Could not check what is installed.", out[-1])
            self.assertNotIn("yutu-stores setup", text)
            self.assertNotIn("  --   ", text)

    def test_nvidia_part_without_an_answer(self):
        st, _ = make(FakeFlatpak(fail={"list --system"}))
        self.assertIsNone(st.nvidia_ext_installed("x"))
        st, _ = make(FakeFlatpak(runtimes=["x"], fail={"list --user"}))
        self.assertTrue(st.nvidia_ext_installed("x"))   # found in the other place: that is an answer
        self.assertFalse(make(FakeFlatpak())[0].nvidia_ext_installed("x"))

    def test_nvidia_extension_name(self):
        self.assertEqual(S.Stores.nvidia_extension("580.95.05"),
                         "org.freedesktop.Platform.GL.nvidia-580-95-05")

    def test_nvidia_part_missing_is_flagged(self):
        self.nvidia("580.95.05")
        fake = FakeFlatpak(remotes=["flathub"], apps=[S.LAUNCHER + "\tstable"])
        st, out = make(fake, sys_root=self.root)
        self.assertEqual(st.status(), 1)
        self.assertTrue(any("Graphics driver 580.95.05" in o and "yutu-stores update" in o for o in out))

    def test_nvidia_part_present(self):
        self.nvidia("580.95.05")
        fake = FakeFlatpak(remotes=["flathub"], apps=[S.LAUNCHER + "\tstable"],
                           runtimes=["org.freedesktop.Platform.GL.nvidia-580-95-05"])
        st, out = make(fake, sys_root=self.root)
        st.status()
        self.assertTrue(any(o.startswith("  ok   Graphics driver") for o in out))

    def test_bad_nvidia_version_ignored(self):
        self.nvidia("garbage; rm -rf")
        st, _ = make(FakeFlatpak(), sys_root=self.root)
        self.assertIsNone(st.nvidia_version())


class TestMain(unittest.TestCase):
    def test_bad_command(self):
        with self.assertRaises(SystemExit) as e:
            S.main(["frobnicate"], stores=make(FakeFlatpak())[0])
        self.assertEqual(e.exception.code, 2)

    def test_default_is_status(self):
        fake = FakeFlatpak()
        S.main([], stores=make(fake)[0])
        self.assertEqual(fake.changes(), [])


class TestWindowHelpers(unittest.TestCase):
    """The parts of the window that need no GTK."""

    def test_parse_progress(self):
        self.assertEqual(S.parse_progress("Installing 2/5\u2026 45%  3.1 MB/s"), (2, 5, 45))
        self.assertEqual(S.parse_progress("Installing 1/3..."), (1, 3, None))
        self.assertEqual(S.parse_progress("  87%"), (None, None, 87))
        self.assertEqual(S.parse_progress("Looking for matches"), (None, None, None))
        # refs and runtime branches are not progress
        self.assertEqual(S.parse_progress("org.freedesktop.Platform/x86_64/26.08"), (None, None, None))
        self.assertEqual(S.parse_progress("150%"), (None, None, None))

    def test_overall_fraction_stays_in_its_step(self):
        self.assertEqual(S.overall_fraction(1, 3, None, None, None), 0.0)
        self.assertAlmostEqual(S.overall_fraction(2, 3, None, None, 50), 0.5)
        self.assertLess(S.overall_fraction(1, 3, 5, 5, 100), 1 / 3)
        self.assertAlmostEqual(S.overall_fraction(2, 2, 2, 2, 0), 0.75)
        self.assertEqual(S.overall_fraction(9, 3, None, None, None), 2 / 3)    # clamped

    def test_stream_runner_splits_carriage_returns(self):
        import io
        got = []
        S.StreamRunner.pump(io.BufferedReader(io.BytesIO(b"Installing 1/2 10%\r 50%\r\nDone\nlast")),
                            got.append)
        self.assertEqual(got, ["Installing 1/2 10%", "50%", "Done", "last"])

    def test_stream_runner_runs_and_streams(self):
        import sys
        lines, cmds = [], []
        r = S.StreamRunner(lines.append, cmds.append)
        res = r([sys.executable, "-c", "print('a'); print('b 5%')"])
        self.assertEqual(res.returncode, 0)
        self.assertEqual(lines, ["a", "b 5%"])
        self.assertEqual(len(cmds), 1)

    def test_stream_runner_cancel(self):
        import sys
        r = S.StreamRunner(lambda t: None)
        r.cancel()
        self.assertEqual(r([sys.executable, "-c", "pass"]).returncode, 1)

    def test_stream_runner_queries_capture(self):
        import sys
        r = S.StreamRunner(lambda t: self.fail("queries are not streamed"))
        res = r([sys.executable, "-c", "print('x')"], capture_output=True, text=True)
        self.assertEqual(res.stdout.strip(), "x")

    def test_snapshot_and_view_fresh(self):
        st, _ = make(FakeFlatpak())
        snap = S.snapshot(st)
        self.assertTrue(snap["steam"])
        self.assertFalse(snap["launcher"])
        rows, main = S.view(snap)
        self.assertEqual(main, ("setup", "Add the game stores"))
        self.assertEqual(rows[0][4], "steam")          # the game store app can be opened
        self.assertIsNone(rows[1][4])                  # the launcher is not there yet

    def test_snapshot_and_view_done(self):
        fake = FakeFlatpak(remotes=["flathub"], apps=[S.LAUNCHER + "\tstable"],
                           runtimes=["org.freedesktop.Platform.VulkanLayer.MangoHud\t26.08",
                                     "org.freedesktop.Platform.VulkanLayer.gamescope\t26.08"])
        st, _ = make(fake)
        snap = S.snapshot(st)
        self.assertTrue(snap["launcher"] and snap["layers"])
        rows, main = S.view(snap)
        self.assertEqual(main, ("update", "Update the game stores"))    # D17: it installs, it does not only look
        self.assertEqual(rows[1][4], "launcher")
        self.assertEqual(fake.changes(), [])           # looking changes nothing

    def test_a_failed_check_is_not_an_empty_list(self):
        """D13: installed stores read "Not added yet", with a button to add them again."""
        for fail, unknown in (("list", (1, 2)), ("list --runtime", (3,)), ("info", (3,)), ("remotes", ())):
            st, _ = make(FakeFlatpak(remotes=["flathub"], apps=[S.LAUNCHER + "\tstable"], fail={fail}))
            snap = S.snapshot(st, live=False)
            self.assertIs(snap["checked"], False, fail)
            rows, main = S.view(snap)
            self.assertEqual(main, ("refresh", "Try again"))
            self.assertEqual(S.intro_text(snap), 'Could not check what is installed. Press "Try again".')
            self.assertEqual(rows[0][2], "Ready")       # the game store app: known without flatpak
            for i in unknown:
                self.assertEqual((rows[i][2], rows[i][4], rows[i][5]), ("Could not check", None, "info"))
            for r in rows:
                self.assertNotIn(S.ADD, r[2])
        self.assertIs(S.snapshot(make(FakeFlatpak())[0])["checked"], True)

    def test_a_flatpak_that_hangs_is_asked_once(self):
        """Each question may take 60 seconds: no answer to the first one ends the check."""
        fake = FakeFlatpak(fail={"list"})
        S.snapshot(make(fake)[0])
        self.assertEqual(len(fake.calls), 1)

    def test_rows_name_the_button_that_is_there(self):
        """D-m4: "press Add again" and "press Update", but the buttons had other names."""
        snap = S.snapshot(make(FakeFlatpak(remotes=["flathub"], apps=[S.LAUNCHER + "\tstable"]))[0])
        snap.update(nvidia="580.95.05", nvidia_ok=False)
        seen = set()
        for layers in (False, True, None):
            snap.update(layers=layers, checked=layers is not None)
            rows, main = S.view(snap)
            named = {n for r in rows for n in re.findall('"([^"]+)"', r[2])}
            self.assertLessEqual(named, {main[1]})      # one main button, and only that one is named
            seen |= named
        self.assertEqual(seen, {S.ADD, S.UPDATE})

    def test_view_without_flatpak(self):
        st, _ = make(FakeFlatpak(), have=("steam",))
        rows, main = S.view(S.snapshot(st))
        self.assertEqual(main[0], "none")

    def test_window_text_has_no_terminal_words(self):
        st, _ = make(FakeFlatpak())
        rows, main = S.view(S.snapshot(st))
        text = " ".join(str(x) for r in rows for x in r[1:3]) + main[1]
        for word in ("sudo", "pacman", "terminal", "$ "):
            self.assertNotIn(word, text)


class TestHonestWords(unittest.TestCase):
    """Build #12 click test (picture 70): "It comes with Yutu" sat above a game store row saying
    "Not installed on this system". The game store app ships on the installed system (full-moon/packages.txt),
    not on the live USB (archiso/packages.x86_64): each case must say what is true."""

    def words(self, snap):
        rows, main = S.view(snap)
        return S.intro_text(snap), dict((r[0], r) for r in rows)

    def test_steam_really_ships_on_the_installed_system_only(self):
        root = os.path.join(HERE, "..", "..")
        with open(os.path.join(root, "desktop", "full-moon", "packages.txt"), encoding="utf-8") as f:
            self.assertIn("steam", [l.strip() for l in f])
        with open(os.path.join(root, "os", "archiso", "packages.x86_64"), encoding="utf-8") as f:
            self.assertNotIn("steam", [l.strip() for l in f])

    def test_steam_ready(self):
        st, _ = make(FakeFlatpak())
        intro, rows = self.words(S.snapshot(st, live=False))
        self.assertTrue(intro.startswith("The game store app is ready"))
        self.assertEqual(rows["steam"][2], "Ready")

    def test_live_usb_without_steam_says_why(self):
        st, _ = make(FakeFlatpak(), have=("flatpak",))
        intro, rows = self.words(S.snapshot(st, live=True))
        self.assertIn("once it is installed on your computer", intro)
        self.assertIn("USB", rows["steam"][2])
        self.assertIsNone(rows["steam"][4])             # nothing to open

    def test_installed_system_without_steam_makes_no_claim(self):
        st, _ = make(FakeFlatpak(), have=("flatpak",))
        intro, rows = self.words(S.snapshot(st, live=False))
        self.assertNotIn("game store app", intro)
        self.assertNotIn("comes with", rows["steam"][2])

    def test_no_contradiction_in_any_case(self):
        for have in (("flatpak", "steam"), ("flatpak",)):
            for live in (False, True):
                st, _ = make(FakeFlatpak(), have=have)
                intro, rows = self.words(S.snapshot(st, live=live))
                if "game store app is ready" in intro:
                    self.assertEqual(rows["steam"][2], "Ready")
                self.assertNotIn("Not installed on this system", rows["steam"][2])

    def test_steam_row_never_shows_an_add_mark(self):
        """Build #16 picture 21: the live USB's game store row had the same "+" as the rows the main button
        adds, next to text saying this USB version leaves it out. This window never adds that app."""
        for have in (("flatpak",), ()):
            for live in (False, True):
                st, _ = make(FakeFlatpak(), have=have)
                rows, _main = S.view(S.snapshot(st, live=live))
                by = dict((r[0], r) for r in rows)
                self.assertEqual(by["steam"][5], "info")
                self.assertEqual(by["launcher"][5], "add")
                for r in rows:
                    self.assertIn(r[5], S.MARK_ICONS)
                    self.assertEqual(r[5] == "ok", bool(r[3]))
        st, _ = make(FakeFlatpak())
        rows, _main = S.view(S.snapshot(st, live=True))
        self.assertEqual(rows[0][5], "ok")

    def test_live_steam_words_are_plain(self):
        st, _ = make(FakeFlatpak(), have=("flatpak",))
        sub = S.steam_text(S.snapshot(st, live=True))
        self.assertNotIn("(", sub)
        self.assertNotIn("leaves it out", sub)

    @unittest.skipUnless(os.path.isdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "askaroo")),
                         "needs the separate askaroo folder, which is not in the public copy")
    def test_no_jargon_in_window_rows(self):
        st, _ = make(FakeFlatpak())
        rows, main = S.view(S.snapshot(st, live=False))
        text = " ".join(r[1] + " " + r[2] for r in rows) + main[1] + S.intro_text(S.snapshot(st))
        self.assertIn("Extra compatibility for games made for another system", text)
        for name in ("Epic", "NVIDIA", "Windows", "Flathub"):
            self.assertNotIn(name, text)          # no third-party names in the window (ip-name-scrub)
        self.assertEqual(brand_names(text), [])

    @unittest.skipUnless(os.path.isdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "askaroo")),
                         "needs the separate askaroo folder, which is not in the public copy")
    def test_no_store_names_in_the_menu_entry(self):
        with open(DESKTOP, encoding="utf-8") as f:
            self.assertEqual(brand_names(f.read()), [])


class TestTips(unittest.TestCase):
    """'Tips for faster games' shows the guide inside the window (no other app needed)."""

    def test_guide_path_finds_the_source_copy(self):
        p = S.guide_path()
        self.assertIsNotNone(p)
        self.assertTrue(os.path.samefile(p, GUIDE) or p == S.GUIDE)

    def test_guide_path_none_when_missing(self):
        self.assertIsNone(S.guide_path(("/nonexistent/a.md", "/nonexistent/b.md")))

    def test_markup_of_real_guide_is_valid(self):
        import xml.etree.ElementTree as ET
        with open(GUIDE, encoding="utf-8") as f:
            markup = S.guide_markup(f.read())
        ET.fromstring("<markup>" + markup + "</markup>")    # well formed (Pango markup is XML-like)
        self.assertNotIn("**", markup)
        self.assertNotIn("## ", markup)
        self.assertIn("<b>", markup)

    def test_markup_escapes_and_formats(self):
        m = S.guide_markup("# Title\nUse `a < b` & **bold** [site](https://x.example)\n")
        self.assertIn('<span size="x-large"><b>Title</b></span>', m)
        self.assertIn("<tt>a &lt; b</tt> &amp; <b>bold</b> site (https://x.example)", m)

    def test_window_no_longer_hands_md_to_another_app(self):
        with open(SCRIPT, encoding="utf-8") as f:
            text = f.read()
        self.assertNotIn("FileLauncher", text)
        self.assertIn("The tips for faster games are missing", text)


class TestSpaceAndFailure(unittest.TestCase):
    """The live USB keeps changes in memory (a few hundred MB): say so before a 1 GB download fails."""

    def test_space_problem(self):
        self.assertIsNone(S.space_problem(None))
        self.assertIsNone(S.space_problem(S.NEED_BYTES))
        live = S.space_problem(200 * 1024 ** 2, live=True)
        self.assertIn("USB drive", live)
        self.assertIn("Install Yutu", live)
        disk = S.space_problem(1024 ** 3, live=False)
        self.assertIn("Not enough free space", disk)
        for text in (live, disk):
            for word in ("sudo", "terminal", "$ "):
                self.assertNotIn(word, text)

    def test_free_bytes_walks_up_to_an_existing_folder(self):
        d = tempfile.mkdtemp()
        try:
            self.assertIsNotNone(S.free_bytes(os.path.join(d, "not", "yet", "flatpak")))
        finally:
            shutil.rmtree(d)

    def test_flatpak_user_dir(self):
        self.assertEqual(S.flatpak_user_dir({"HOME": "/home/yutu"}), "/home/yutu/.local/share/flatpak")
        self.assertEqual(S.flatpak_user_dir({"HOME": "/h", "XDG_DATA_HOME": "/d"}), "/d/flatpak")

    def test_failure_text(self):
        self.assertIn("disk is full",
                      S.failure_text(["error: Failed to write: No space left on device"]))
        for line in ("error: Could not resolve host", "[7] Couldn't connect to server", "Connection reset by peer",
                     "Operation timed out", "Timeout was reached", "Network is unreachable",
                     "Temporary failure in name resolution"):
            self.assertIn("internet", S.failure_text([line]), line)

    def test_failure_text_blames_only_what_the_output_names(self):
        """D14: nearly every failure was blamed on the internet."""
        for lines in ([], ["error: GPG verification failed"], ["Failed to get D-Bus connection: refused"]):
            self.assertEqual(S.failure_text(lines), "That did not finish. Details below.")
        st, out = make(FakeFlatpak(fail={"install"}))   # the tool's own lines stand in the same details
        st.setup(yes=True)
        self.assertEqual(S.failure_text(out), "That did not finish. Details below.")

    def test_steps_are_plain_words(self):
        """D14: the installer's raw lines stood under the bar."""
        fake = FakeFlatpak(apps=[S.LAUNCHER + "\tstable"])
        st, _ = make(fake)
        for do in (st.setup, st.update, st.remove):
            do(yes=True)
        words = [S.command_words(c) for c in fake.changes()]
        self.assertEqual(words, ["Adding the app source", "Downloading and installing",
                                 "Adding the performance overlay and game scaler", "Downloading and updating",
                                 "Removing", "Cleaning up"])
        self.assertEqual(S.step_text(2, 3, words[1]), "Step 2 of 3: Downloading and installing")
        self.assertEqual(S.step_text(2, 3, words[1], 2, 5, 0),
                         "Step 2 of 3: Downloading and installing (part 2 of 5, 0%)")
        self.assertEqual(S.step_text(1, 1, words[3], pct=45), "Step 1 of 1: Downloading and updating (45%)")
        self.assertEqual(S.command_words(["flatpak", "repair"]), "Working")

    def test_outcomes_say_what_happened(self):
        self.assertEqual(S.outcome_text("setup", 1, cancelled=True), "Stopped. What was already added stays.")   # D12
        self.assertNotIn("added", S.outcome_text("remove", 1, cancelled=True))
        self.assertNotIn("added", S.outcome_text("update", 1, cancelled=True))
        self.assertEqual(S.outcome_text("setup", 1, part_missing=True), S.PART_MISSING)                          # D-m2
        self.assertEqual(S.outcome_text("setup", 0), 'Done. Press "Open" next to the stores to sign in.')
        self.assertEqual(S.outcome_text("update", 0), "The game stores are up to date.")                         # D17
        self.assertEqual(S.outcome_text("remove", 0), "Removed.")
        self.assertIn("internet", S.outcome_text("update", 1, lines=["Could not resolve host"]))

    def test_one_size_everywhere(self):
        """D-m5: 1 GB, 1-1.5 GB and 3.0 GB stood for one job."""
        size = "downloads about 1 GB and needs about 3 GB of free space"
        st, out = make(FakeFlatpak(), answer="no")
        st.setup()
        with open(GUIDE, encoding="utf-8") as f:
            guide = " ".join(f.read().split())
        texts = [" ".join(out), S.intro_text(None), S.intro_text(S.snapshot(st)), guide,
                 S.space_problem(200 * 1024 ** 2, live=True), S.space_problem(200 * 1024 ** 2)]
        for text in texts:
            self.assertIn(size, text)
            self.assertEqual(re.findall(r"[0-9.-]+ GB", text.replace("0.1 GB free", "")), ["1 GB", "3 GB"], text)
        self.assertEqual(S.NEED_BYTES, 3 * 1024 ** 3)

    def test_space_words_fit_any_computer(self):
        for live in (False, True):
            text = S.space_problem(S.NEED_BYTES - 1, live=live)
            self.assertIn("on your computer", text)     # D18: it said "on the laptop"
            self.assertNotIn("laptop", text)
            self.assertIn("2.9 GB free", text)          # rounded down, so it never contradicts itself


APPS = os.path.join(HERE, "..", "applications")
HIDDEN = ("vim", "lftp", "kbd-layout-viewer5", "org.fcitx.fcitx5-migrator", "lstopo", "qv4l2", "qvidcap",
          "stoken-gui", "stoken-gui-small", "xgps", "xgpsspeed", "qt5ct", "qt6ct",
          # build #14: the grid showed Foot, Foot Client, Foot Server and Terminal; only Terminal stays
          "foot", "footclient", "foot-server")


class TestMenuEntries(unittest.TestCase):
    """Every entry in tea/applications: valid, never opens a terminal, and the hidden ones stay hidden."""

    def entry(self, name):
        cp = configparser.ConfigParser(interpolation=None)
        cp.optionxform = str
        path = os.path.join(APPS, name + ".desktop")
        self.assertTrue(os.path.isfile(path), path)
        cp.read(path, encoding="utf-8")
        return cp["Desktop Entry"]

    def test_all_valid_and_no_terminal(self):
        for f in sorted(os.listdir(APPS)):
            self.assertTrue(f.endswith(".desktop"), f)
            e = self.entry(f[:-8])
            for key in ("Type", "Name", "Exec"):
                self.assertTrue(e.get(key), "%s: %s missing" % (f, key))
            self.assertEqual(e["Type"], "Application")
            self.assertNotEqual(e.get("Terminal", "false").lower(), "true", f)
            if e.get("NoDisplay", "false") != "true":
                self.assertNotIn("--hold", e["Exec"], f)

    def test_hidden_entries(self):
        for name in HIDDEN:
            e = self.entry(name)
            self.assertEqual(e.get("NoDisplay"), "true", name)
            self.assertNotIn("MimeType", e, name)      # never picked to open a file

    def test_terminal_stays_in_menu(self):
        e = self.entry("kitty")
        self.assertEqual(e["Name"], "Terminal")
        self.assertNotIn("NoDisplay", e)
        # Opens through yutu-ai (falls back to a terminal that works without 3D graphics); it only opens a
        # shell, so it must not be offered to run other programs.
        self.assertEqual(e["Exec"], "yutu-ai terminal")
        self.assertEqual(e["TryExec"], "yutu-ai")
        self.assertNotIn("TerminalEmulator;", e["Categories"])
        self.assertFalse([k for k in e if k.startswith("X-TerminalArg")])

    def test_one_terminal_in_the_grid(self):
        """Build #14: the grid showed Foot, Foot Client, Foot Server and Terminal. Only Terminal stays."""
        shown = [f[:-8] for f in sorted(os.listdir(APPS))
                 if self.entry(f[:-8]).get("NoDisplay", "false") != "true"
                 and "terminal" in self.entry(f[:-8]).get("Keywords", "") + self.entry(f[:-8]).get("Categories", "").lower()]
        self.assertEqual(shown, ["kitty"])
        foot = self.entry("foot")
        # a foot window that the dock matches to this hidden entry still reads as Terminal, with its icon
        self.assertEqual((foot["Name"], foot["Icon"]), ("Terminal", "utilities-terminal"))
        # still a terminal other programs can find
        self.assertIn("TerminalEmulator;", foot["Categories"])

    def test_typing_languages_visible(self):
        e = self.entry("fcitx5-configtool")
        self.assertNotIn("NoDisplay", e)
        self.assertEqual(e["Exec"], "/usr/bin/fcitx5-configtool")


class TestFiles(unittest.TestCase):
    def test_desktop_entry(self):
        cp = configparser.ConfigParser(interpolation=None)
        cp.optionxform = str
        cp.read(DESKTOP)
        e = cp["Desktop Entry"]
        self.assertEqual(e["Type"], "Application")
        self.assertEqual(e["Name"], "Game stores")             # sentence case, the words of the game menu's tile
        self.assertEqual(e["Exec"], "yutu-stores window")      # a real window, never a terminal
        self.assertEqual(e["Terminal"], "false")
        self.assertNotIn("kitty", e["Exec"])
        self.assertTrue(e["Categories"].endswith(";"))

    def test_guide_is_honest(self):
        with open(GUIDE, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("areweanticheatyet.com", text)
        self.assertIn("Yutu never sees your password", text)
        self.assertIn("**%s**" % S.REMOVE, text)        # how to undo it: with the button, not a typed command

    @unittest.skipUnless(os.path.isdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "askaroo")),
                         "needs the separate askaroo folder, which is not in the public copy")
    def test_guide_is_plain_steps_with_real_buttons(self):
        """D-m3, D-m4: the tips showed typed commands and inside names, and a button that does not exist."""
        with open(GUIDE, encoding="utf-8") as f:
            text = f.read()
        self.assertNotRegex(text, r"(?i)yutu-stores|terminal|ntsync|daemon|sudo|flatpak|pacman|/usr/|~/")
        self.assertEqual(re.findall("`([^`]+)`", text), ["yutu-game %command%"])        # it has no button
        self.assertIn("Optional:", text)
        bold = set(re.findall(r"\*\*([^*]+)\*\*", text))
        with open(DESKTOP, encoding="utf-8") as f:
            self.assertIn("Name=Game stores\n", f.read())
        with open(os.path.join(HERE, "..", "..", "desktop", "quick-moon", "lib", "quickmoon", "app.py"),
                  encoding="utf-8") as f:
            self.assertIn('"Game mode"', f.read())      # the tile the tips send a person to
        self.assertEqual(bold - set(S.BUTTONS), {"Game stores", "Extra compatibility", "Game mode"})
        self.assertLessEqual({S.ADD, S.UPDATE, S.REMOVE, S.OPEN}, bold)
        titles = [r[1] for r in S.view(S.snapshot(make(FakeFlatpak())[0]))[0]]
        self.assertTrue([t for t in titles if t.startswith("Extra compatibility")])
        self.assertIn("Three more game stores", titles)
        self.assertIn('"Three more game stores"', text)
        self.assertEqual(brand_names(text), [])

    def test_guide_adds_the_tool_before_it_opens_it(self):
        """D-m3: on a computer without the game stores the row has no Open button, so its steps start with Add."""
        rows, main = S.view(S.snapshot(make(FakeFlatpak())[0], live=False))
        row, = [r for r in rows if r[1].startswith("Extra compatibility")]
        self.assertEqual((row[4], main), (None, ("setup", S.ADD)), "no Open button there, but the Add button is")
        with open(GUIDE, encoding="utf-8") as f:
            text = f.read()
        opens = "**%s** next to **Extra compatibility**" % S.OPEN
        self.assertEqual(text.count(opens), 1)
        steps = text[:text.index(opens)].split("\n\n")[-1]      # this list, up to that press
        self.assertTrue(steps.startswith("1. "), steps)
        said = re.search(r'\*\*Extra compatibility\*\* says "([^"]+)", press \*\*%s\*\*' % re.escape(S.ADD), steps)
        self.assertTrue(said, steps)
        self.assertTrue(row[2].startswith(said.group(1)), "the words the row really shows")

    def test_guide_has_no_line_breaks_inside_a_sentence(self):
        """The window wraps the text itself; a break in the file would show as a short line in the middle."""
        with open(GUIDE, encoding="utf-8") as f:
            for line in f.read().splitlines():
                self.assertRegex(line, r"^$|^#|[.:`]$")

    def test_yutu_game_help_mentions_stores(self):
        with open(YUTU_GAME, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("yutu-stores", text)
        self.assertIn("sed -n '2,15p'", text)
        self.assertEqual(text.splitlines()[15], "set -u")   # help ends just before the code


if __name__ == "__main__":
    unittest.main()
