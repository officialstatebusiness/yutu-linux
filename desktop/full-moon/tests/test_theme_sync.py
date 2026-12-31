"""Tests for system/usr/local/bin/yutu-theme-sync (run: python3 -m unittest discover -s desktop/full-moon/tests)."""

import importlib.machinery
import importlib.util
import os
import sys
import tempfile
import unittest

# Never leave a __pycache__ next to the script (build.sh would ship it into /usr/local/bin).
sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
FULL_MOON = os.path.dirname(HERE)
SCRIPT = os.path.join(FULL_MOON, "system", "usr", "local", "bin", "yutu-theme-sync")
SKEL = os.path.join(FULL_MOON, "skel", ".config")


def load():
    loader = importlib.machinery.SourceFileLoader("yutu_theme_sync", SCRIPT)
    spec = importlib.util.spec_from_loader("yutu_theme_sync", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


TS = load()

# What Moon Mirror's render.gtk_css(eff, 3) writes for a dark and a light look (format copied from render.py).
MM_DARK = """/* Made by Moon Mirror (Yutu). */
@define-color theme_selected_bg_color #1F4E8C;
@define-color theme_selected_fg_color #F4F1EA;
@define-color accent_bg_color #1F4E8C;
@define-color accent_fg_color #F4F1EA;
@define-color accent_color #6E9BD1;
@define-color window_bg_color #06130E;
@define-color view_bg_color #06130E;
@define-color window_fg_color #E8F0EA;
@define-color view_fg_color #E8F0EA;
@define-color headerbar_bg_color #12201A;
@define-color sidebar_bg_color #101D17;
@define-color sidebar_fg_color #E8F0EA;
@define-color card_bg_color #172520;
@define-color card_fg_color #E8F0EA;
@define-color destructive_bg_color #B23A33;
"""
MM_LIGHT = MM_DARK.replace("#06130E", "#F2EEE3").replace("#E8F0EA", "#1A1A1A").replace("#172520", "#E4DED0")


def no_gsettings(cmd):
    return None


def fake_gsettings(values):
    def run(cmd):
        return "'%s'\n" % values[cmd[-1]] if cmd[-1] in values else None
    return run


class Env:
    def __init__(self, files):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = self.tmp.name
        self.env = {"HOME": self.home}
        for rel, text in files.items():
            p = os.path.join(self.home, ".config", rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write(text)

    def read(self, rel):
        with open(os.path.join(self.home, ".config", rel)) as f:
            return f.read()

    def exists(self, rel):
        return os.path.exists(os.path.join(self.home, ".config", rel))


def scheme_rows(text):
    rows = dict(line.split("=", 1) for line in text.splitlines() if line.endswith(tuple("0123456789abcdef"))
                and "_colors=" in line)
    return {k: [c.strip() for c in v.split(",")] for k, v in rows.items()}


class ColourTests(unittest.TestCase):
    def test_mix_and_luma(self):
        self.assertEqual(TS.mix("#000000", "#FFFFFF", 0.5), "#808080")
        self.assertTrue(TS.is_dark("#0E1420"))
        self.assertFalse(TS.is_dark("#F2EEE3"))

    def test_gtk_css_roles(self):
        r = TS.roles_from_gtk_css(MM_DARK)
        self.assertEqual(r["canvas"], "#06130E")
        self.assertEqual(r["text"], "#E8F0EA")
        self.assertEqual(r["primary"], "#6E9BD1")
        self.assertEqual(r["primary_strong"], "#1F4E8C")
        self.assertEqual(r["danger"], "#B23A33")

    def test_json_roles_win_and_are_validated(self):
        r = TS.roles_from_json('{"canvas": "#101010", "text": "#EEEEEE", "muted": "nope", "dark": true}')
        self.assertEqual(r["canvas"], "#101010")
        self.assertNotIn("muted", r)
        self.assertIs(r["dark"], True)
        self.assertIsNone(TS.roles_from_json("not json"))
        self.assertIsNone(TS.roles_from_json('{"text": "#EEEEEE"}'))


class PaletteTests(unittest.TestCase):
    def _scheme(self, css):
        e = Env({"gtk-3.0/gtk.css": css})
        look = TS.load_look(e.env, no_gsettings)
        return look, scheme_rows(TS.color_scheme_text(look["roles"], "x"))

    def test_21_roles_each_group(self):
        _, rows = self._scheme(MM_DARK)
        self.assertEqual(set(rows), {"active_colors", "inactive_colors", "disabled_colors"})
        for colours in rows.values():
            self.assertEqual(len(colours), 21)
            for c in colours:
                self.assertRegex(c, r"^#ff[0-9a-f]{6}$")

    def test_dark_look_window_and_text_follow_the_look(self):
        look, rows = self._scheme(MM_DARK)
        a = dict(zip(TS.ROLE_ORDER, rows["active_colors"]))
        self.assertEqual(a["Window"], "#ff06130e")
        self.assertEqual(a["WindowText"], "#ffe8f0ea")
        self.assertEqual(a["Highlight"], "#ff1f4e8c")
        self.assertTrue(look["roles"]["dark"])
        self.assertEqual(look["icons"], "Papirus-Dark")

    def test_light_look_is_light_and_readable(self):
        look, rows = self._scheme(MM_LIGHT)
        a = dict(zip(TS.ROLE_ORDER, rows["active_colors"]))
        self.assertFalse(look["roles"]["dark"])
        self.assertEqual(look["icons"], "Papirus-Light")
        self.assertGreater(TS.luma("#" + a["Base"][3:]), 200)
        # Text on window and on the selection must differ clearly in brightness.
        for back, front in (("Window", "WindowText"), ("Base", "Text"), ("Highlight", "HighlightedText")):
            self.assertGreater(abs(TS.luma("#" + a[back][3:]) - TS.luma("#" + a[front][3:])), 90, back)
        # Muted is derived from this look, not the dark default grey.
        self.assertLess(TS.luma(look["roles"]["muted"]), 128)

    def test_disabled_text_is_dimmer(self):
        _, rows = self._scheme(MM_DARK)
        a = dict(zip(TS.ROLE_ORDER, rows["active_colors"]))
        d = dict(zip(TS.ROLE_ORDER, rows["disabled_colors"]))
        win = TS.luma("#" + a["Window"][3:])
        self.assertLess(abs(TS.luma("#" + d["Text"][3:]) - win), abs(TS.luma("#" + a["Text"][3:]) - win))

    def test_skel_only_accents_falls_back_to_default_look(self):
        with open(os.path.join(SKEL, "gtk-3.0", "gtk.css")) as f:
            css = f.read()
        look, rows = self._scheme(css)
        self.assertIn("default look", look["source"])
        self.assertEqual(look["roles"]["canvas"], "#F3F8FD")


class GsettingsTests(unittest.TestCase):
    def test_icons_and_fonts_follow_gsettings(self):
        e = Env({"gtk-3.0/gtk.css": MM_DARK})
        look = TS.load_look(e.env, fake_gsettings({"icon-theme": "Papirus-Dark", "font-name": "Inter 11",
                                                   "monospace-font-name": "Sarasa Mono SC 12"}))
        self.assertEqual(look["icons"], "Papirus-Dark")
        self.assertEqual(look["font"], ("Inter", 11.0))
        self.assertEqual(look["mono"], ("Sarasa Mono SC", 12.0))

    def test_bad_values_fall_back(self):
        e = Env({})
        look = TS.load_look(e.env, fake_gsettings({"icon-theme": "../../evil", "font-name": "x; rm -rf 99999"}))
        self.assertEqual(look["icons"], "Papirus-Light")
        self.assertEqual(look["font"], TS.DEFAULT_FONT)
        # A comma would add fields to the QFont string; such a name is refused.
        self.assertEqual(TS.parse_font("Inter,99,-1 10", TS.DEFAULT_FONT), TS.DEFAULT_FONT)
        self.assertEqual(TS.parse_font("Noto Sans CJK SC 10.5", TS.DEFAULT_FONT), ("Noto Sans CJK SC", 10.5))

    def test_qfont_strings(self):
        self.assertEqual(TS.qfont("Inter", 10.0, 6), '"Inter,10,-1,5,400,0,0,0,0,0,0,0,0,0,0,1"')
        self.assertEqual(TS.qfont("Inter", 10.5, 5), '"Inter,10.5,-1,5,50,0,0,0,0,0"')


class IniTests(unittest.TestCase):
    VALUES = {"Appearance": {"icon_theme": "Papirus-Dark", "style": "Fusion"}, "Fonts": {"general": '"Inter,10"'}}

    def test_new_file(self):
        text, managed = TS.update_ini(None, self.VALUES)
        self.assertTrue(managed)
        self.assertIn("[Appearance]\nicon_theme=Papirus-Dark\nstyle=Fusion", text)
        self.assertIn("[Yutu]\nmanaged=true", text)

    def test_keeps_user_keys_and_updates_ours(self):
        old = ("[Appearance]\nicon_theme=Old\nstandard_dialogs=default\n\n[Interface]\nwheel_scroll_lines=5\n\n"
               "[Yutu]\nmanaged=true\n")
        text, managed = TS.update_ini(old, self.VALUES)
        self.assertTrue(managed)
        self.assertIn("icon_theme=Papirus-Dark", text)
        self.assertNotIn("icon_theme=Old", text)
        self.assertIn("standard_dialogs=default", text)
        self.assertIn("wheel_scroll_lines=5", text)
        self.assertIn("[Fonts]\ngeneral=", text)
        self.assertEqual(text.count("[Yutu]"), 1)
        # Running again changes nothing.
        self.assertEqual(TS.update_ini(text, self.VALUES)[0], text)

    def test_user_owned_file_untouched(self):
        for old in ("[Appearance]\nicon_theme=Mine\n", "[Appearance]\nicon_theme=Mine\n[Yutu]\nmanaged=false\n"):
            text, managed = TS.update_ini(old, self.VALUES)
            self.assertFalse(managed)
            self.assertEqual(text, old)


class SyncTests(unittest.TestCase):
    def test_full_sync_writes_and_is_idempotent(self):
        e = Env({"gtk-3.0/gtk.css": MM_DARK})
        look, changed = TS.sync(e.env, no_gsettings)
        self.assertEqual(len(changed), 4)
        for rel in ("qt6ct/yutu-look.conf", "qt5ct/yutu-look.conf", "qt6ct/qt6ct.conf", "qt5ct/qt5ct.conf"):
            self.assertTrue(e.exists(rel), rel)
        conf6 = e.read("qt6ct/qt6ct.conf")
        self.assertIn("color_scheme_path=~/.config/qt6ct/yutu-look.conf", conf6)
        self.assertIn("custom_palette=true", conf6)
        self.assertIn(",400,", conf6)
        self.assertIn(",50,", e.read("qt5ct/qt5ct.conf"))
        self.assertEqual(TS.sync(e.env, no_gsettings)[1], [])
        # No temp files left behind.
        self.assertEqual(sorted(os.listdir(os.path.join(e.home, ".config", "qt6ct"))), ["qt6ct.conf", "yutu-look.conf"])

    def test_dry_run_writes_nothing(self):
        e = Env({"gtk-3.0/gtk.css": MM_DARK})
        _, changed = TS.sync(e.env, no_gsettings, dry_run=True)
        self.assertEqual(len(changed), 4)
        self.assertFalse(e.exists("qt6ct"))

    def test_look_change_updates_scheme(self):
        e = Env({"gtk-3.0/gtk.css": MM_DARK})
        TS.sync(e.env, no_gsettings)
        with open(os.path.join(e.home, ".config", "gtk-3.0", "gtk.css"), "w") as f:
            f.write(MM_LIGHT)
        _, changed = TS.sync(e.env, no_gsettings)
        self.assertTrue(any(p.endswith("qt6ct/yutu-look.conf") for p in changed))
        self.assertIn("icon_theme=Papirus-Light", e.read("qt6ct/qt6ct.conf"))

    def test_skel_files_match_what_sync_writes_for_the_default_look(self):
        # The skel copies are what a new user sees before the first login sync; keep them in step.
        e = Env({})
        TS.sync(e.env, no_gsettings)
        for rel in ("qt6ct/yutu-look.conf", "qt5ct/yutu-look.conf", "qt6ct/qt6ct.conf", "qt5ct/qt5ct.conf"):
            with open(os.path.join(SKEL, rel)) as f:
                self.assertEqual(f.read(), e.read(rel), rel)

    def test_main_rejects_unknown_args(self):
        self.assertEqual(TS.main(["--bogus"]), 2)


if __name__ == "__main__":
    unittest.main()
