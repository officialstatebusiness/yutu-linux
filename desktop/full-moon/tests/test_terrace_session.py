"""The game menu's session files: keys, layer rule, the pad rule and the package (design 7.2, 9.4, 9.6, 10.2, 10.3).

No Lua interpreter and no device manager on the Mac, so the files are read as text. The command behind SUPER + H runs in
a real shell with stand-in programs.

Run: python3 -m unittest discover -s desktop/full-moon/tests -p "test_terrace_session.py"
"""

import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
FULL_MOON = os.path.dirname(HERE)
REPO = os.path.dirname(os.path.dirname(FULL_MOON))
HYPR = os.path.join(FULL_MOON, "skel", ".config", "hypr")
RULES = os.path.join(FULL_MOON, "system", "etc", "udev", "rules.d", "71-yutu-pad.rules")
sys.path.insert(0, os.path.join(FULL_MOON, "system", "usr", "local", "lib", "yutu-pad"))
sys.path.insert(0, os.path.join(REPO, "desktop", "moon-terrace", "lib"))

from moonterrace import model as M  # noqa: E402
from yutupad import keys as K  # noqa: E402


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def code_of(text):
    return "\n".join(re.sub(r"--.*$", "", line) for line in text.splitlines())


def binds(code):
    return re.findall(r'^hl\.bind\("([^"]+)",\s*hl\.dsp\.exec_cmd\("([^"]+)"\)', code, re.M)  # brandlint: ok (compositor API name)


class MenuLua(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.code = code_of(read(os.path.join(HYPR, "yutu-terrace.lua")))
        cls.main = code_of(read(os.path.join(HYPR, "hyprland.lua")))

    def test_the_two_keys(self):
        keys = binds(self.code)
        self.assertEqual([k for k, _cmd in keys], ["SUPER + H", "SUPER + SHIFT + H"])
        self.assertIn("then yutu-terrace toggle;", keys[0][1])
        self.assertEqual(keys[1][1], "moonmirror home toggle")
        self.assertEqual(self.code.count("hl.bind("), 2)
        self.assertEqual(re.findall(r'description = "([^"]+)"', self.code),
                         ["Game menu", "Switch between game menu and desktop"])

    def press_menu_key(self, menu_exit=None):
        """Run the command of SUPER + H; menu_exit None = the menu is not installed. -> (exit code, calls, output)"""
        with tempfile.TemporaryDirectory() as tmp:
            log = os.path.join(tmp, "log")
            fakes = {"notify-send": 0}
            if menu_exit is not None:
                fakes["yutu-terrace"] = menu_exit
            for name, code in fakes.items():
                path = os.path.join(tmp, name)
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write('#!/bin/sh\n{ printf "%%s" "%s"; printf "|%%s" "$@"; echo; } >> "$LOG"\nexit %d\n'
                             % (name, code))
                os.chmod(path, 0o755)
            done = subprocess.run(["/bin/sh", "-c", dict(binds(self.code))["SUPER + H"]], timeout=20,
                                  env={"PATH": tmp, "LOG": log}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            calls = read(log).splitlines() if os.path.exists(log) else []
        return done.returncode, calls, done.stdout

    def test_the_menu_key_only_asks_the_menu_when_it_is_there(self):
        self.assertEqual(self.press_menu_key(0), (0, ["yutu-terrace|toggle"], b""))

    def test_a_refusal_of_the_menu_stays_silent(self):
        self.assertEqual(self.press_menu_key(1), (1, ["yutu-terrace|toggle"], b""))

    def test_the_menu_key_says_so_when_the_menu_is_not_installed(self):
        self.assertEqual(self.press_menu_key(),
                         (0, ["notify-send|-a|Game menu|The game menu is not installed."], b""))

    def test_the_keys_are_free_in_every_other_file(self):
        for name in sorted(os.listdir(HYPR)):
            if name.endswith(".lua") and name != "yutu-terrace.lua":
                code = code_of(read(os.path.join(HYPR, name)))
                self.assertNotRegex(code, r'(?i)"SUPER \+ (SHIFT \+ )?H"', name)
                self.assertNotRegex(code, r'(?i)mainMod \.\. " \+ (SHIFT \+ )?H"', name)

    def test_one_layer_rule_without_animation_or_blur(self):
        blocks = re.findall(r"hl\.layer_rule\(\{(.*?)\}\)", self.code, re.S)
        self.assertEqual(len(blocks), 1)
        self.assertIn('namespace = "^%s$"' % M.NAMESPACE, blocks[0])
        self.assertRegex(blocks[0], r"no_anim\s*=\s*true")
        for word in ("blur", "ignore_alpha", "animation", "opacity"):
            self.assertNotIn(word, blocks[0])

    def test_balanced_and_only_known_calls(self):
        bare = re.sub(r'"(\\.|[^"\\])*"', '""', self.code)
        for a, b in ("()", "{}", "[]"):
            self.assertEqual(bare.count(a), bare.count(b), a + b)
        known = set(re.findall(r"\bhl(?:\.[a-z_]+)+", self.main))
        self.assertLessEqual(set(re.findall(r"\bhl(?:\.[a-z_]+)+", self.code)), known)

    def test_nothing_starts_or_waits_here(self):
        self.assertNotRegex(self.code, r"hl\.on|\bwhile\b|\bsleep\b|os\.execute|io\.popen|systemctl")

    def test_loaded_once_after_the_keys_and_before_the_look(self):
        line = 'pcall(dofile, os.getenv("HOME") .. "/.config/hypr/%s.lua")'
        self.assertEqual(self.main.count(line % "yutu-terrace"), 1)
        order = [self.main.index(line % n) for n in ("yutu-lock", "yutu-quick", "yutu-shot", "yutu-input",
                                                     "yutu-terrace", "yutu-look")]
        self.assertEqual(order, sorted(order))
        self.assertGreater(order[0], self.main.rindex("hl.bind("))

    def test_every_loaded_file_ships_or_is_made_later(self):
        loaded = set(re.findall(r'/\.config/hypr/([a-z-]+\.lua)"\)', self.main))
        self.assertEqual({n for n in loaded if not os.path.exists(os.path.join(HYPR, n))},
                         {"yutu-gpus.lua", "yutu-look.lua"})


class SolidDock(unittest.TestCase):
    def test_no_blur_under_the_dock_and_it_still_rises(self):
        text = read(os.path.join(HYPR, "hyprland.lua"))
        self.assertNotIn("yutu-dock-glass", text)
        blocks = [b for b in re.findall(r"hl\.layer_rule\(\{(.*?)\}\)", code_of(text), re.S) if "yutu-dock" in b]
        self.assertEqual(len(blocks), 1)
        self.assertNotIn("blur", blocks[0])
        self.assertIn('animation = "slide bottom"', blocks[0])


def udev_run(text, event, parent):
    """What the rules set for one event: a small reader of the few operators this file uses."""
    done = {}
    skip_to = None
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        tokens = re.findall(r'([A-Za-z]+(?:\{[^}]+\})?)(==|!=|\+=|=)"([^"]*)"', line)
        assert ", ".join('%s%s"%s"' % t for t in tokens) == line, line
        if skip_to is not None:
            if ("LABEL", "=", skip_to) in tokens:
                skip_to = None
            continue
        checks = [t for t in tokens if t[1] in ("==", "!=")]
        values = [(parent if k.startswith("ATTRS") else event).get(k, "") for k, _op, _v in checks]

        def same(have, want):
            return have.startswith(want[:-1]) if want.endswith("*") else have == want
        if not all(same(have, v) == (op == "==") for have, (_k, op, v) in zip(values, checks)):
            continue
        for k, op, v in tokens:
            if k == "GOTO":
                skip_to = v
            elif op == "+=":
                done.setdefault(k, []).append(v)
    assert skip_to is None, "a GOTO without its LABEL"
    return done


class PadRule(unittest.TestCase):
    EVENT = {"ACTION": "add", "SUBSYSTEM": "input", "KERNEL": "event7", "ENV{ID_INPUT_JOYSTICK}": "1"}
    REAL = {"ATTRS{id/vendor}": "1234", "ATTRS{id/product}": "0001"}
    STARTS = {"TAG": ["systemd"], "ENV{SYSTEMD_USER_WANTS}": ["yutu-terrace.service"]}

    @classmethod
    def setUpClass(cls):
        cls.text = read(RULES)

    def run_rule(self, parent=None, **changes):
        event = dict(self.EVENT)
        event.update({k.replace("JOYSTICK", "ENV{ID_INPUT_JOYSTICK}"): v for k, v in changes.items()})
        return udev_run(self.text, event, parent or self.REAL)

    def test_a_pad_starts_the_menus_service(self):
        self.assertEqual(self.run_rule(), self.STARTS)

    def test_nothing_else_does(self):
        self.assertEqual(self.run_rule(ACTION="remove"), {})
        self.assertEqual(self.run_rule(ACTION="change"), {})
        self.assertEqual(self.run_rule(SUBSYSTEM="usb"), {})
        self.assertEqual(self.run_rule(KERNEL="js0"), {})
        self.assertEqual(self.run_rule(JOYSTICK=""), {})

    def test_the_virtual_pad_does_not(self):
        for vendor, product in K.IGNORED_PADS:
            ids = {"ATTRS{id/vendor}": "%04x" % vendor, "ATTRS{id/product}": "%04x" % product}
            self.assertEqual(self.run_rule(ids), {})
            ids["ATTRS{id/product}"] = "0001"           # a real pad of the same maker
            self.assertEqual(self.run_rule(ids), self.STARTS)

    def test_it_runs_no_program(self):
        rules = "\n".join(ln for ln in self.text.splitlines() if not ln.startswith("#"))
        self.assertNotRegex(rules, r"RUN|PROGRAM|IMPORT|MODE|GROUP|OWNER")

    def test_it_runs_after_pads_are_recognised_and_before_the_tag_is_read(self):
        self.assertTrue(60 < int(os.path.basename(RULES).split("-")[0]) < 99)


class Packages(unittest.TestCase):
    def test_the_pad_library_is_listed_once(self):
        lines = [ln.strip() for ln in read(os.path.join(FULL_MOON, "packages.txt")).splitlines()]
        names = [ln for ln in lines if ln and not ln.startswith("#")]
        self.assertEqual(names.count("libmanette"), 1)
        self.assertEqual(len(names), len(set(names)))


if __name__ == "__main__":
    unittest.main()
