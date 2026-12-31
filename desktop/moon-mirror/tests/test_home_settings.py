"""The game menu's settings in Appearance (docs/HOME-AND-DESKTOP-DESIGN.md 8.2, 8.4, 7.3): the names and values
match the menu's own, a look never changes what belongs to the owner, the tile materials, and the shortcuts a
panic key cannot have.
Run: python3 -m unittest discover -s desktop/moon-mirror/tests -p test_home_settings.py"""

import contextlib
import copy
import io
import json
import os
import re
import shlex
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
TERRACE_LIB = os.path.join(HERE, "..", "..", "moon-terrace", "lib")
SHARE = os.path.abspath(os.path.join(HERE, "..", "share"))

from moonmirror import apply as A  # noqa: E402
from moonmirror import cli  # noqa: E402
from moonmirror import look as L  # noqa: E402
from moonmirror import render as R  # noqa: E402
from moonmirror import settings_spec as S  # noqa: E402
from moonmirror import tokens as T  # noqa: E402

# The "Kept" column of design 8.2, and the whole game menu (8.4): a look says nothing about any of these.
KEPT = {"fonts.size", "cursor.size", "bar.clock_24h", "widgets.note", "home.start_in",
        "home.menu_hides_bar", "home.menu_hides_dock", "home.auto_add_games", "home.pad_home", "home.drift",
        "home.depth", "home.tilt", "home.material", "home.backdrop"}
KEPT_FAMILIES = ("dock", "sounds", "askaroo", "performance", "privacy", "gaze")
LOOK_OWNS = {"performance.quality", "performance.lite_desktop"}


def menu_model():
    sys.path.insert(0, TERRACE_LIB)
    try:
        from moonterrace import model
        return model
    finally:
        sys.path.remove(TERRACE_LIB)


def other_value(key):
    """An allowed value of `key` that is not its default."""
    default, check, _ = L.SCHEMA[key]
    if isinstance(default, bool):
        return not default
    options = getattr(check, "options", None)
    if options:
        return next(o for o in options if o != default)
    if isinstance(default, (int, float)):
        lo, hi, _w = check.range
        return hi if default != hi else lo
    special = {"dock.pinned": ["kitty"], "performance.drop": ["blur"], "performance.game_classes": ["^x$"],
               "performance.panic_key": "SUPER + F9", "sounds.theme": "ocean", "widgets.note": "Tea at four",
               "sounds.notify_file": "/home/someone/bell.oga", "gaze.device": "/dev/video2"}
    return special[key]


class HomeKeys(unittest.TestCase):
    def test_names_values_and_defaults_are_the_menus(self):
        want = menu_model().HOME_KEYS
        self.assertEqual({k for k in L.SCHEMA if k.startswith("home.")}, set(want))
        for key, (default, allowed) in want.items():
            self.assertEqual(L.SCHEMA[key][0], default, key)
            if allowed is None:
                self.assertEqual(L.kind_of(key), "switch", key)
            else:
                self.assertEqual(tuple(L.SCHEMA[key][1].options), tuple(allowed), key)

    def test_the_desktop_stays_the_start(self):
        self.assertEqual(L.defaults()["home"]["start_in"], "desktop")
        self.assertEqual(L.clean({"home": {"start_in": "moon"}})["home"]["start_in"], "desktop")
        notes = []
        L.clean({"home": {"start_in": "menu"}}, notes)
        self.assertEqual(notes, [])                     # "home" is a known part of a look

    def test_the_menu_reads_the_saved_values(self):
        look = L.defaults()
        look["home"].update(material="paper", depth="flat", tilt=False)
        read = json.loads(L.dumps(look))["home"]
        self.assertEqual((read["material"], read["depth"], read["tilt"]), ("paper", "flat", False))


class OwnerKeys(unittest.TestCase):
    def test_they_are_the_designs_list(self):
        want = KEPT | {k for k in L.SCHEMA if k.split(".")[0] in KEPT_FAMILIES and k not in LOOK_OWNS}
        self.assertEqual(set(L.OWNER_KEYS), want)
        self.assertEqual(len(L.OWNER_KEYS), len(set(L.OWNER_KEYS)))

    def test_merge_keeps_every_owner_key_and_takes_the_rest(self):
        preset, current = L.clean({}), L.clean({"version": L.LOOK_VERSION})
        for key in L.OWNER_KEYS:
            L.set_key(current, key, other_value(key))
        preset["name"] = "Another"
        preset["colors"]["accent"] = "#112233"
        preset["home"].update(material="neon", backdrop="plain", depth="gentle", tilt=False)
        preset["performance"].update(quality="light", lite_desktop=True)
        before = copy.deepcopy((preset, current))
        out = L.merge_preset(preset, current)
        self.assertEqual((preset, current), before)      # neither argument changes
        for key in L.SCHEMA:
            source = current if key in L.OWNER_KEYS else preset
            self.assertEqual(L.get_key(out, key), L.get_key(source, key), key)
        out["dock"]["pinned"].append("x")
        self.assertEqual(current["dock"]["pinned"], ["kitty"])          # and nothing is shared

    def test_a_look_never_undoes_the_privacy_and_camera_settings(self):
        # Someone who asked for a lock when away must still have it after picking a look.
        mine = L.defaults()
        mine["privacy"].update(enabled=True, lock_when_away=True, away_seconds=30, lock_seconds=45, shoulder=False)
        mine["gaze"].update(device="/dev/video2", fov=90, mirror=not L.SCHEMA["gaze.mirror"][0])
        for name, path in L.list_presets({"HOME": "/nonexistent", "MOONMIRROR_SHARE": SHARE}).items():
            out = L.merge_preset(L.load(path), mine)
            self.assertEqual((out["privacy"], out["gaze"]), (mine["privacy"], mine["gaze"]), name)

    def test_merge_takes_a_broken_look(self):
        out = L.merge_preset({"colors": {"accent": "red"}, "gaze": {"enabled": True}}, {"dock": {"enabled": True}})
        self.assertEqual(out["colors"]["accent"], L.SCHEMA["colors.accent"][0])
        self.assertTrue(out["dock"]["enabled"])
        self.assertFalse(out["gaze"]["enabled"])

    def test_the_camera_helper_keeps_only_the_camera(self):
        # "Undo changes" and "Reset" use it: they must put the owner's other settings back too.
        new, current = L.defaults(), L.defaults()
        current["gaze"]["enabled"] = True
        current["dock"]["enabled"] = True
        out = L.keep_camera_switch(new, current)
        self.assertTrue(out["gaze"]["enabled"])
        self.assertFalse(out["dock"]["enabled"])

    def test_no_shipped_look_names_an_owner_key(self):
        # merge_preset leaves it out, so the look's file and its preview would promise what the look does not do.
        found = set()
        folder = os.path.join(SHARE, "presets")
        for name in sorted(os.listdir(folder)):
            if name.endswith(".json") and not name.startswith("."):
                with open(os.path.join(folder, name), encoding="utf-8") as f:
                    data = json.load(f)
                found |= {(name[:-5], k) for k in L.OWNER_KEYS if L.get_key(data, k) is not None}
        self.assertEqual(found, set())


class AtHome(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        env = {"HOME": self.tmp, "XDG_CONFIG_HOME": os.path.join(self.tmp, "config"),
               "XDG_DATA_HOME": os.path.join(self.tmp, "data"), "XDG_RUNTIME_DIR": os.path.join(self.tmp, "run"),
               "MOONMIRROR_SHARE": SHARE}
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.addCleanup(patch.stop)

    def run_cli(self, *words):
        err = io.StringIO()
        with mock.patch.object(cli, "_apply_now") as applied, contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(err):
            code = cli.main(list(words))
        return code, applied, err.getvalue()


class UseALook(AtHome):
    def test_every_shipped_look_leaves_the_owners_settings(self):
        mine = L.clean({"version": L.LOOK_VERSION})
        for key in L.OWNER_KEYS:
            L.set_key(mine, key, other_value(key))
        L.set_key(mine, "dock.enabled", False)               # the second dock: the person's file never has it on
        for name in L.list_presets():
            L.save(mine)
            code, applied, _ = self.run_cli("use", name)
            self.assertEqual(code, 0, name)
            saved = L.load()
            self.assertEqual(saved["name"], name)
            for key in L.OWNER_KEYS:
                self.assertEqual(L.get_key(saved, key), L.get_key(mine, key), (name, key))
            self.assertEqual(applied.call_args[0][0], saved, name)

    def test_a_shortened_list_stays_short_before_the_first_save(self):
        # No look file yet: the paused-in-games list the person shortened is not an old look's list.
        self.assertFalse(os.path.exists(L.look_path()))
        self.assertEqual(self.run_cli("set", "performance.drop", "blur, shadow")[0], 0)
        self.assertEqual(L.load()["performance"]["drop"], ["blur", "shadow"])
        self.assertEqual(self.run_cli("use", "Ink Wash")[0], 0)
        self.assertEqual(L.load()["performance"]["drop"], ["blur", "shadow"])
        old = L.clean({"performance": {"drop": ["blur"]}})                 # a look saved before version 2 still gets them
        self.assertEqual(old["performance"]["drop"], ["blur"] + list(L.NEW_IN_V2_DROPS))

    def test_set_refuses_a_shortcut_that_is_in_use(self):
        for key in ("SUPER + H", "SHIFT + SUPER + h", "ALT + F4", "SUPER + Q"):
            code, applied, err = self.run_cli("set", "performance.panic_key", key)
            self.assertEqual(code, 2, key)
            self.assertIn("already does something else", err)
            self.assertFalse(applied.called)
        code, _, err = self.run_cli("set", "performance.panic_key", "super+m")       # nothing is on it: no other words
        self.assertEqual(code, 2)
        self.assertIn("Super+M is kept free for talking to Askaroo later. Pick another key.", err)
        self.assertEqual(self.run_cli("set", "performance.panic_key", "SUPER + F9")[0], 0)
        self.assertEqual(self.run_cli("set", "performance.panic_key", "")[0], 0)
        self.assertEqual(L.load()["performance"]["panic_key"], "")


    def test_a_loosely_typed_shortcut_is_understood(self):
        for typed, want in (("super+ctrl+0", "SUPER + CTRL + 0"), ("Ctrl-Alt-p", "CTRL + ALT + P"),
                            (" super  f9 ", "SUPER + F9"), ("control + shift+Escape", "CTRL + SHIFT + Escape"),
                            ("F12", "F12"), ("SUPER + CTRL + 0", "SUPER + CTRL + 0"), ("", ""), ("  ", "")):
            self.assertEqual(L.parse_value("performance.panic_key", typed), want)
            self.assertTrue(L.check_value("performance.panic_key", want))
            self.assertEqual(self.run_cli("set", "performance.panic_key", typed)[0], 0, typed)
            self.assertEqual(L.load()["performance"]["panic_key"], want)
        for typed in ("super+h", "alt-f4", "super+ctrl", "p", "7", "hyper+p", "ctrl+@"):
            code, applied, err = self.run_cli("set", "performance.panic_key", typed)
            self.assertEqual((code, applied.called), (2, False), typed)
            self.assertTrue(err.strip(), typed)

    def test_set_writes_nothing_when_one_value_is_wrong(self):
        self.assertEqual(self.run_cli("set", "bar.position", "left", "bar.height", "9000")[0], 2)
        self.assertFalse(os.path.exists(L.look_path()))
        self.assertEqual(self.run_cli("set", "dock.enabled", "off", "bar.height", "9000")[0], 2)
        self.assertTrue(A.dock_settings()["enabled"])

    def test_the_dock_settings_go_to_the_dock_on_the_screen(self):
        code, applied, _ = self.run_cli("set", "dock.enabled", "off", "dock.icon_size", "72")
        self.assertEqual((code, applied.called), (0, False))
        self.assertEqual(A.dock_settings(), {"enabled": False, "icon_size": 72})
        self.assertFalse(os.path.exists(L.look_path()))
        self.assertEqual(self.run_cli("set", "dock.icon_size", "20")[0], 2)      # the look allows it, the dock does not
        for key, value, word in (("dock.position", "left", "bottom"), ("dock.pinned", "kitty", "right-click")):
            code, _, err = self.run_cli("set", key, value)
            self.assertEqual(code, 2)
            self.assertIn(word, err)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.main(["show", "dock.icon_size"])
        self.assertEqual(out.getvalue().strip(), "72")

    def test_show_tells_the_dock_on_the_screen(self):
        def show(*words):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(["show"] + list(words))
            return code, out.getvalue(), err.getvalue()
        for want in ({"enabled": True, "icon_size": 56}, {"enabled": False, "icon_size": 72}):
            A.set_dock(**want)
            everything, dock = show(), show("dock")
            self.assertEqual(json.loads(everything[1])["dock"], want)        # no position, no pins: not the dock's
            self.assertEqual((everything[0], dock[0], json.loads(dock[1])), (0, 0, want))
        self.assertEqual(json.loads(show()[1])["bar"], L.load()["bar"])      # the rest is the look, as it was
        for key, word in (("dock.position", "bottom"), ("dock.pinned", "right-click")):
            code, out, err = show(key)
            self.assertEqual((code, out), (2, ""))
            self.assertIn(word, err)

    def test_show_askaroo_reaches_him(self):
        with mock.patch.object(A, "show_askaroo", return_value=True) as show:
            self.assertEqual(self.run_cli("set", "askaroo.enabled", "off")[0], 0)
            show.assert_called_once_with(False)
            self.assertEqual(self.run_cli("set", "bar.height", "40")[0], 0)
            self.assertEqual(show.call_count, 1)
        with mock.patch.object(A, "show_askaroo", return_value=False):
            code, _, err = self.run_cli("set", "askaroo.enabled", "on")
        self.assertEqual(code, 1)
        self.assertIn("could not be started", err)


class WhatThePersonChanged(AtHome):
    """Another look replaces what the person changed only when they say so."""

    def use(self, *words, answer=None):
        asked, out = [], io.StringIO()

        def ask(question):
            asked.append(question)
            return answer
        with mock.patch.object(cli, "_apply_now"), contextlib.redirect_stdout(out):
            code = cli.use_look(list(words), ask if answer is not None else None)
        self.assertEqual(code, 0)
        return L.load(), out.getvalue(), asked

    def test_own_changes_names_exactly_the_changed_settings(self):
        for name in L.list_presets():
            look = L.load_preset(name)
            self.assertEqual(L.own_changes(look), {}, name)
            for key in L.OWNER_KEYS:
                L.set_key(look, key, other_value(key))
            self.assertEqual(L.own_changes(look), {}, name)         # those stay anyway
            look["bar"]["height"] = 71
            look["windows"]["rounding"] = 37
            self.assertEqual(L.own_changes(look), {"bar.height": 71, "windows.rounding": 37}, name)
        look["name"] = "Never saved"
        self.assertEqual(L.own_changes(look), {})
        path = L.save_own(look, "Mine")
        look["name"] = "Mine"
        look["bar"]["height"] = 50
        self.assertEqual(L.own_changes(look), {"bar.height": 50})
        with open(path, "w", encoding="utf-8") as f:
            f.write("{broken")
        self.assertEqual(L.own_changes(look), {})

    def test_merge_keeps_the_named_keys_too(self):
        now, preset = L.defaults(), L.load_preset("Ink Wash")
        now["bar"]["position"] = "left"
        out = L.merge_preset(preset, now, keep=("bar.position", "no.such"))
        self.assertEqual(out["bar"]["position"], "left")
        self.assertEqual(out["colors"], preset["colors"])
        self.assertNotIn("no", out)
        self.assertNotEqual(L.merge_preset(preset, now)["bar"]["position"], "left")

    def test_a_chosen_picture_is_kept_as_one_choice(self):
        now = L.defaults()
        now["wallpaper"]["file"] = "/home/someone/cat.png"           # kind "image" is the same in both looks
        out = L.merge_preset(L.load_preset("Neon Karst"), now, keep=L.own_changes(now))
        self.assertEqual((out["wallpaper"]["kind"], out["wallpaper"]["file"]), ("image", "/home/someone/cat.png"))

    def test_keeping_never_loosens_a_camera_setting(self):
        now, preset = L.defaults(), L.load_preset("Ink Wash")
        for key in L.CAMERA_SWITCHES + L.CAMERA_SCOPE:
            L.set_key(preset, key, True)
        out = L.merge_preset(preset, now, keep=L.CAMERA_SWITCHES)
        for key in L.CAMERA_SWITCHES + L.CAMERA_SCOPE:
            self.assertFalse(L.get_key(out, key), key)

    def test_without_a_terminal_they_stay_and_it_says_so(self):
        L.update({"bar.position": "left"})
        look, out, _ = self.use("Ink", "Wash")
        self.assertEqual((look["name"], look["bar"]["position"]), ("Ink Wash", "left"))
        self.assertIn("Bar position: left -> top", out)
        self.assertIn("--replace", out)

    def test_the_words_decide(self):
        for words, want in ((("--replace",), "top"), (("--keep",), "left")):
            L.update({"name": "Full Moon", "bar.position": "left"})
            look, out, asked = self.use("Ink Wash", *words, answer="this is not asked")
            self.assertEqual(look["bar"]["position"], want)
            self.assertIn("Bar position", out)
            self.assertEqual(asked, [])
        self.assertEqual(self.run_cli("use", "Ink Wash", "--keep", "--replace")[0], 2)
        self.assertEqual(self.run_cli("use", "--keep")[0], 2)

    def test_save_change_and_back_again(self):
        """The undo that the AI helper's guide describes: save, change, and put the saved look on again."""
        self.assertEqual(self.run_cli("set", "colors.accent", "#ff0000")[0], 0)
        self.assertEqual(self.run_cli("save", "Before x")[0], 0)
        saved = L.load()
        for more in ((), (("use", "Neon Karst"),)):                  # the same look changed, or another one put on
            for words in more + (("set", "colors.accent", "#00ff00", "bar.position", "left"),):
                self.assertEqual(self.run_cli(*words)[0], 0)
            self.assertEqual(L.load()["colors"]["accent"], "#00ff00")
            self.assertEqual(self.run_cli("use", "Before x", "--replace")[0], 0)
            self.assertEqual(L.load(), saved)

    def test_the_ai_helpers_written_undo_works(self):
        folder = os.path.join(HERE, "..", "..", "full-moon", "skel", ".config", "yutu", "ai")
        with open(os.path.join(folder, "AGENTS.md"), encoding="utf-8") as f:
            undos = [re.search(r"To undo: `(moonmirror use [^`]+)`", f.read()).group(1)]
        with open(os.path.join(folder, "commands.json"), encoding="utf-8") as f:
            undos += [c["undo"] for c in json.load(f)["commands"] if c.get("undo", "").startswith("moonmirror use")]
        self.assertEqual(len(undos), 3)
        self.run_cli("set", "colors.accent", "#ff0000")
        self.run_cli("save", "Before neon")
        for undo in undos:
            self.run_cli("set", "colors.accent", "#00ff00")
            words = shlex.split(undo.replace("<saved look>", "Before neon"))
            self.assertEqual(self.run_cli(*words[1:])[0], 0)
            self.assertEqual(L.load()["colors"]["accent"], "#ff0000", undo)

    def test_the_ai_helper_knows_what_a_saved_look_does_not_hold(self):
        folder = os.path.join(HERE, "..", "..", "full-moon", "skel", ".config", "yutu", "ai")
        with open(os.path.join(folder, "AGENTS.md"), encoding="utf-8") as f:
            text = f.read()
        rule = re.search(r"A saved look does not hold the user's own settings:(.*?)\(except (.*?)\)", text, re.S)
        named = re.findall(r"`([a-z0-9_.]+)`", rule.group(1))
        families = tuple(n for n in named if n.endswith("."))
        held = re.findall(r"`([a-z0-9_.]+)`", rule.group(2))
        covered = {k for k in L.SCHEMA if (k in named or k.startswith(families)) and k not in held}
        self.assertEqual(covered, set(L.OWNER_KEYS))
        with open(os.path.join(folder, "commands.json"), encoding="utf-8") as f:
            entry = next(c for c in json.load(f)["commands"] if c["run"] == ["moonmirror", "set"])
        self.assertEqual(entry["undo_own_keys"], "moonmirror set KEY <old value>")
        # and the way it gives works: read, change, set the old value again
        for key in ("fonts.size", "cursor.size", "bar.clock_24h", "widgets.note", "askaroo.size", "dock.icon_size",
                    "performance.game_phase", "performance.drop", "sounds.theme", "home.depth"):
            def shown():
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    self.assertEqual(cli.main(["show", key]), 0)
                return out.getvalue().strip()
            old, other = shown(), 72 if key == "dock.icon_size" else other_value(key)
            self.assertEqual(self.run_cli("set", key, other if isinstance(other, str) else json.dumps(other))[0], 0)
            self.assertNotEqual(shown(), old, key)
            value = json.loads(old)
            self.assertEqual(self.run_cli("set", key, value if isinstance(value, str) else old)[0], 0, key)
            self.assertEqual(shown(), old, key)

    def test_after_a_save_the_next_look_replaces_everything(self):
        """What the AI helper's guide says about `use`."""
        L.update({"colors.accent": "#ff8800"})
        self.assertEqual(self.run_cli("save", "Before neon")[0], 0)
        look, out, _ = self.use("Neon Karst")
        self.assertEqual((look["colors"]["accent"], out), (L.load_preset("Neon Karst")["colors"]["accent"], ""))
        with open(os.path.join(HERE, "..", "..", "full-moon", "skel", ".config", "yutu", "ai", "AGENTS.md"),
                  encoding="utf-8") as f:
            self.assertIn("After a `save` nothing counts as changed", f.read())

    def test_what_always_light_hides_is_said(self):
        L.update({"widgets.show": ["clock"], "windows.blur": False, "bar.height": 40})
        look, out, _ = self.use("Featherweight")
        self.assertEqual((look["widgets"]["show"], look["performance"]["lite_desktop"]), (["clock"], True))
        self.assertIn("Always light is on in this look, so these have no effect until you turn it off: "
                      "Desktop widgets.\n", out)                    # not the bar's height, and nothing that is off
        L.update({"name": "Full Moon", "performance.lite_desktop": False})
        self.assertNotIn("Always light is on in", self.use("Ink Wash")[1])
        key, before, light = "windows.active_opacity", L.defaults(), L.load_preset("Featherweight")
        for value, named in ((1.0, False), (0.8, True)):              # Always light makes windows solid: 1.0 loses nothing
            L.set_key(light, key, value)
            self.assertEqual("Solidity of the front window" in S.kept_but_hidden(light, before, [key]), named, value)
        L.update({"name": "Full Moon", "widgets.show": ["clock"]})
        self.assertNotIn("Always light is on in", self.use("Featherweight", "--replace")[1])

    def test_the_look_until_now_is_told(self):
        """apply() needs it to tell what Askaroo was given from what was picked in his menu."""
        was = L.load()
        code, applied, _ = self.run_cli("use", "Ink Wash")
        self.assertEqual((code, applied.call_args[0][1]), (0, was))

    def test_at_a_terminal_it_asks_first(self):
        for answer, want in (("", "left"), ("y", "left"), ("N", "top"), ("no", "top")):
            L.update({"name": "Full Moon", "bar.position": "left"})
            look, _, asked = self.use("Ink Wash", answer=answer)
            self.assertEqual((look["bar"]["position"], len(asked)), (want, 1), answer)

    def test_nothing_changed_nothing_said(self):
        _, out, asked = self.use("Ink Wash", answer="n")
        self.assertEqual((out, asked), ("", []))


class OwnLooks(AtHome):
    def test_a_free_name(self):
        self.assertEqual(L.free_look_name("Quiet Tea"), "Quiet Tea")
        self.assertEqual(L.free_look_name("Full Moon"), "Full Moon 2")
        self.assertEqual(L.free_look_name("full moon"), "full moon 2")
        L.save_own(L.defaults(), "Full Moon 2")
        self.assertEqual(L.free_look_name("Full Moon"), "Full Moon 3")
        self.assertEqual(L.free_look_name("Full Moon 2"), "Full Moon 3")
        L.save_own(L.defaults(), "x" * 48)
        self.assertEqual(L.free_look_name("x" * 48), "x" * 46 + " 2")

    def test_a_taken_name_is_refused(self):
        look = L.defaults()
        look["bar"]["height"] = 40
        for replace in (False, True):                                # a ready-made one always
            with self.assertRaises(FileExistsError) as e:
                L.save_own(look, "full moon", replace=replace)
            self.assertIn("ready-made", str(e.exception))
        self.assertEqual(L.own_looks(), {})
        path = L.save_own(look, "Mine")
        look["bar"]["height"] = 50
        with self.assertRaises(FileExistsError):
            L.save_own(look, "Mine")
        self.assertEqual(L.load(path)["bar"]["height"], 40)
        self.assertEqual(L.save_own(look, "Mine", replace=True), path)
        self.assertEqual(L.load(path)["bar"]["height"], 50)
        self.assertEqual(L.own_looks(), {"Mine": path})
        for bad in ("", "  ", "a/b", "x" * 49):
            with self.assertRaises(ValueError):
                L.save_own(look, bad)

    def test_two_names_two_folders(self):
        names = ["\u6708\u4eae", "\u6211\u7684", "My Look", "My-Look", "My.Look", "My Look +", "a" * 45, "a" * 46]
        paths = {L.save_own(L.defaults(), n) for n in names}
        self.assertEqual(len(paths), len(names))
        self.assertEqual(set(L.own_looks()), set(names))
        self.assertEqual(L.slug("My Look"), "my-look")               # plain names keep the folder they always had

    def test_looks_saved_earlier_still_load(self):
        old = os.path.join(L.data_home(), "yutu", "looks", "look", "look.json")
        look = L.defaults()
        look.update(name="\u6708\u4eae")
        look["bar"]["height"] = 44
        L.save(look, old)
        self.assertEqual(L.load_preset("\u6708\u4eae")["bar"]["height"], 44)
        self.assertEqual(L.save_own(look, "\u6708\u4eae", replace=True), old)   # and is written over in its own place

    def test_delete_stays_in_the_persons_folder(self):
        self.assertFalse(L.delete_own("Full Moon"))
        self.assertFalse(L.delete_own("Nothing"))
        path = L.save_own(L.defaults(), "Mine")
        folder = os.path.dirname(path)
        self.assertTrue(L.delete_own("mine"))
        self.assertFalse(os.path.exists(folder))
        path = L.save_own(L.defaults(), "Mine")
        with open(os.path.join(folder, "letter.txt"), "w") as f:
            f.write("not ours")
        self.assertTrue(L.delete_own("Mine"))
        self.assertEqual(os.listdir(folder), ["letter.txt"])
        outside = os.path.join(self.tmp, "elsewhere")
        L.save(dict(L.defaults(), name="Linked"), os.path.join(outside, "look.json"))
        os.symlink(outside, os.path.join(L.data_home(), "yutu", "looks", "linked"))
        self.assertFalse(L.delete_own("Linked"))
        self.assertTrue(os.path.exists(os.path.join(outside, "look.json")))

    def test_delete_keeps_a_picture_that_is_still_shown(self):
        for user in ("the look in use", "another own look", None):
            path = L.save_own(L.defaults(), "Mine")
            picture = os.path.join(os.path.dirname(path), "wallpaper-file.png")
            with open(picture, "w") as f:
                f.write("x")
            L.update({"wallpaper.file": picture if user == "the look in use" else ""})
            other = L.defaults()
            other["wallpaper"]["file"] = picture if user == "another own look" else ""
            L.save_own(other, "Other", replace=True)
            self.assertTrue(L.delete_own("Mine"))
            self.assertEqual(set(L.own_looks()), {"Other"})
            self.assertEqual(os.path.exists(picture), user is not None, user)
            self.assertEqual(os.path.exists(os.path.dirname(picture)), user is not None, user)

    def test_import_takes_a_free_name_and_refuses_what_is_no_look(self):
        src = os.path.join(self.tmp, "a.json")
        L.save(dict(L.load_preset("Ink Wash")), src)
        notes = []
        self.assertEqual(L.import_look(src, notes=notes)[0], "Ink Wash 2")
        self.assertIn("Ink Wash 2", " ".join(notes))
        self.assertEqual(L.import_look(src)[0], "Ink Wash 3")
        self.assertIn("presets", L.list_presets()["Ink Wash"])
        for name, data in (("b.json", b"{broken"), ("c.json", b"[1]"), ("d.yutulook", b"no zip"), ("e.json", b"\xff")):
            bad = os.path.join(self.tmp, name)
            with open(bad, "wb") as f:
                f.write(data)
            with self.assertRaises(ValueError):
                L.import_look(bad)
        self.assertEqual(set(L.own_looks()), {"Ink Wash 2", "Ink Wash 3"})

    def test_the_save_command(self):
        code, _, err = self.run_cli("save")                          # Yuehua 月华 is in use
        self.assertEqual(code, 1)
        self.assertIn("Yuehua 月华 2", err)
        self.assertNotIn("--replace", err)
        L.update({"bar.position": "left"})
        self.assertEqual(self.run_cli("save", "My", "Look")[0], 0)
        self.assertEqual(L.load()["name"], "My Look")
        self.assertEqual(L.own_changes(L.load()), {})                # saved: another look replaces nothing unsaved
        L.update({"bar.position": "right"})
        code, _, err = self.run_cli("save", "My Look")
        self.assertEqual(code, 1)
        self.assertIn("--replace", err)
        self.assertEqual(L.load_preset("My Look")["bar"]["position"], "left")
        self.assertEqual(self.run_cli("save", "My Look", "--replace")[0], 0)
        self.assertEqual(L.load_preset("My Look")["bar"]["position"], "right")


class Update(AtHome):
    def test_only_the_named_keys_are_written_over_what_is_on_the_disk(self):
        L.save(L.defaults())
        L.update({"performance.lite_desktop": True})                 # the panic key, while a window is open
        out = L.update({"bar.position": "left", "animations.speed": 2})
        self.assertEqual(out, L.load())
        self.assertTrue(out["performance"]["lite_desktop"])
        self.assertEqual((out["bar"]["position"], out["animations"]["speed"]), ("left", 2.0))

    def test_a_wrong_value_writes_nothing(self):
        for changes, error in (({"bar.position": "left", "bar.height": 9000}, ValueError), ({"no.such": 1}, KeyError)):
            with self.assertRaises(error):
                L.update(changes)
        self.assertFalse(os.path.exists(L.look_path()))


class Shortcuts(unittest.TestCase):
    def test_the_menus_keys_are_taken(self):
        for key in ("SUPER + H", "SUPER + SHIFT + H", "ALT + F4"):
            self.assertTrue(R.key_taken(key), key)
            self.assertTrue(R.key_is_menu_key(key), key)
            eff = L.defaults()
            eff["performance"]["panic_key"] = key
            self.assertNotIn("hl.bind", "\n".join(R.panic_lines(eff)), key)
        for key in ("", None, "SUPER + CTRL + 0", "SUPER + CTRL + H", "SUPER + SHIFT + D"):     # the last: free again
            self.assertFalse(R.key_taken(key), key)
            self.assertFalse(R.key_is_menu_key(key), key)
        self.assertTrue(R.key_taken("SUPER + Q"))
        self.assertFalse(R.key_is_menu_key("SUPER + Q"))

    def test_only_the_panic_key_is_checked(self):
        self.assertIsNone(R.key_problem("widgets.note", "SUPER + H"))
        self.assertIsNone(R.key_problem("performance.panic_key", ""))
        self.assertEqual(R.key_problem("performance.panic_key", "SUPER + SHIFT + H"),
                         "SUPER+SHIFT+H already does something else. Pick another key.")

    def test_a_panic_key_on_a_new_shortcut_is_cleared_with_a_word(self):
        look = L.defaults()
        self.assertIsNone(A.free_panic_key(look))
        self.assertEqual(look, L.defaults())
        look["performance"]["panic_key"] = "SUPER + SHIFT + H"
        said = A.free_panic_key(look)
        self.assertTrue(said.startswith("SUPER+SHIFT+H now belongs to the desktop"))
        self.assertEqual(look["performance"]["panic_key"], "")
        self.assertIsNone(A.free_panic_key(look))                    # once


class Page(unittest.TestCase):
    def test_the_game_menu_page(self):
        self.assertEqual(S.PAGE_IDS.index("game-menu"), S.PAGE_IDS.index("games") + 1)
        self.assertEqual(S.PAGE_IDS[-1], "advanced")
        page = S.page("game-menu")
        self.assertEqual(page.title, "Game menu")
        self.assertEqual(set(S.keys_for("game-menu")), {k for k in L.SCHEMA if k.startswith("home.")} - {"home.drift"})
        words = {r.key: r.label for r in S.rows_of("game-menu")}
        self.assertEqual(words["home.start_in"], "Start in")
        self.assertEqual(words["home.auto_add_games"], "Add new games automatically")
        self.assertEqual(words["home.pad_home"], "Home button in games")
        self.assertEqual(words["home.tilt"], "Tilt follows the pointer")
        self.assertEqual([S.option_label("home.start_in", o) for o in ("menu", "desktop", "last")],
                         ["Game menu", "Desktop", "Where I left off"])
        self.assertEqual([S.option_label("home.pad_home", o) for o in ("hold", "game")],
                         ["Hold to show the game menu", "Leave it to the game"])
        self.assertEqual([a for g in page.groups for a in g.actions], ["link-tiles", "open-game-menu"])
        self.assertEqual({a: c[1] for a, c in S.MENU_ACTIONS.items()},
                         {"link-tiles": ("yutu-terrace", "link"), "open-game-menu": ("yutu-terrace", "show")})

    def test_drift_is_hidden_until_it_does_something(self):
        self.assertIn("stage 2", S.HIDDEN["home.drift"])
        self.assertIsNone(S.find_row("home.drift"))
        self.assertNotIn("home.drift", S.unplaced())

    def test_the_search_leaves_a_missing_page_out(self):
        self.assertIn("home.start_in", [h.key for h in S.search("game menu", limit=500)])
        for query in ("game menu", "home.start_in", "tile"):
            hits = S.search(query, limit=500, skip_pages=(S.MENU_PAGE,))
            self.assertEqual([h.key for h in hits if h.page == S.MENU_PAGE], [], query)
        self.assertTrue(S.search("game", skip_pages=(S.MENU_PAGE,)))         # the other pages are still searched

    def test_why_tiles_are_flat(self):
        look = L.defaults()
        self.assertIsNone(S.flat_hint(look))
        look["performance"]["quality"] = "light"
        self.assertTrue(S.flat_hint(look).startswith("Quality is Light, so tiles are drawn flat"))
        look["performance"]["lite_desktop"] = True
        self.assertTrue(S.flat_hint(look).startswith("Always light is on, so tiles are drawn flat"))

    def test_start_in_is_greyed_out_on_the_usb_drive_only(self):
        row = S.find_row("home.start_in")[2]
        self.assertTrue(S.is_active(row, L.defaults()))
        self.assertFalse(S.is_active(row, L.defaults(), usb=True))
        self.assertTrue(S.is_active(S.find_row("home.tilt")[2], L.defaults(), usb=True))

    def test_old_and_new_section_names(self):
        self.assertEqual(S.page_for_section("home"), S.OVERVIEW)
        self.assertEqual(S.page_for_section("game-menu"), "game-menu")

    def test_the_menu_button_asks_a_real_word_of_the_menu(self):
        # The launcher entry keeps its id: windows, rules and pins go by it. Only the name a person reads changes.
        with open(os.path.join(SHARE, "applications", "org.yutu.MoonMirror.desktop"), encoding="utf-8") as f:
            text = f.read()
        self.assertRegex(text, r"(?m)^Name=Appearance$")
        self.assertNotRegex(text, r"(?m)^(Generic)?Name=.*Moon Mirror")
        self.assertRegex(text, r"(?m)^Exec=moonmirror$")


class Materials(unittest.TestCase):
    def setUp(self):
        # the contract's numbers were worked out from Full Moon
        self.roles = T.roles(L.load(L.list_presets({"HOME": "/nonexistent", "MOONMIRROR_SHARE": SHARE})["Full Moon"])["colors"])

    def test_numbers_of_the_contract(self):
        def first(name, n=3):
            t = T.tile_material(name, self.roles)
            return [t[k] for k in ("plate", "edge", "rim")][:n]
        self.assertEqual(first("porcelain"), ["#F4F1EA", "#C8C6C0", "#1F4E8C"])
        self.assertEqual(first("lacquer"), ["#173A69", "#10294A", "#B87333"])
        self.assertEqual(first("paper"), ["#1C222D", "#141820", "#686A6F"])
        neon = T.tile_material("neon", dict(self.roles, raised="#16131D"))
        self.assertEqual((neon["plate"], neon["edge"]), ("#16131D", "#0F0D14"))
        self.assertEqual((neon["rim"], neon["corner"]), (self.roles["primary"], self.roles["highlight"]))

    def test_shapes_and_glints(self):
        got = {m: T.tile_material(m, self.roles) for m in T.TILE_MATERIALS}
        self.assertEqual({m: t["glint"] for m, t in got.items()},
                         {"porcelain": "highlight", "lacquer": "highlight", "paper": "none", "neon": "scan"})
        self.assertEqual({m: t["rim_px"] for m, t in got.items()},
                         {"porcelain": 2, "lacquer": 2, "paper": 1, "neon": 2})
        self.assertEqual([m for m, t in got.items() if t["corner"]], ["neon"])
        self.assertEqual(T.tile_material("marble", self.roles), got["porcelain"])

    def test_every_look_reads_and_is_solid(self):
        env = {"HOME": "/nonexistent", "MOONMIRROR_SHARE": SHARE}
        for name, path in L.list_presets(env).items():
            look = L.load(path)
            r = T.roles(look["colors"], L.is_dark(look))
            for m in T.TILE_MATERIALS:
                t = T.tile_material(m, r)
                self.assertEqual(tuple(t), T.TILE_KEYS)
                for key in ("plate", "edge", "rim", "plate_text"):
                    self.assertTrue(re.match(r"^#[0-9A-F]{6}$", t[key]), (name, m, key, t[key]))
                # the better of the look's two text colours; both together always reach 3:1 on any plate
                self.assertGreaterEqual(T.contrast(t["plate_text"], t["plate"]), 3.0, (name, m))

    def test_materials_are_the_menus(self):
        self.assertEqual(("auto",) + T.TILE_MATERIALS, tuple(menu_model().MATERIALS))


if __name__ == "__main__":
    unittest.main()
