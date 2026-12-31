#!/usr/bin/env python3
"""Tests for yutu-input-theme and the Chinese input files in skel. Runs anywhere (macOS included):
    python3 tea/tests/test_yutu_input_theme.py
fcitx5 is never run: the reload call goes through a fake runner that records it."""

import configparser
import contextlib
import io
import importlib.machinery
import importlib.util
import os
import re
import shutil
import struct
import tempfile
import unittest
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
YUTU = os.path.normpath(os.path.join(HERE, "..", ".."))
SCRIPT = os.path.join(YUTU, "tea", "bin", "yutu-input-theme")
SKEL = os.path.join(YUTU, "desktop", "full-moon", "skel", ".config")


def load():
    loader = importlib.machinery.SourceFileLoader("yutu_input_theme", SCRIPT)
    spec = importlib.util.spec_from_loader("yutu_input_theme", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


T = load()


def read_png(data):
    """Checks signature, chunk CRCs and size; returns (width, height, rows of RGBA tuples)."""
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    i, idat, w, h = 8, b"", 0, 0
    while i < len(data):
        n = struct.unpack(">I", data[i:i + 4])[0]
        kind, body = data[i + 4:i + 8], data[i + 8:i + 8 + n]
        assert struct.unpack(">I", data[i + 8 + n:i + 12 + n])[0] == zlib.crc32(kind + body) & 0xFFFFFFFF
        if kind == b"IHDR":
            w, h, depth, ctype = struct.unpack(">IIBB", body[:10])
            assert (depth, ctype) == (8, 6)
        elif kind == b"IDAT":
            idat += body
        i += 12 + n
    raw = zlib.decompress(idat)
    assert len(raw) == h * (w * 4 + 1)
    rows = []
    for y in range(h):
        line = raw[y * (w * 4 + 1) + 1:(y + 1) * (w * 4 + 1)]
        rows.append([tuple(line[x * 4:x * 4 + 4]) for x in range(w)])
    return w, h, rows


def theme_conf(text):
    cp = configparser.ConfigParser(interpolation=None, strict=True)
    cp.optionxform = str
    cp.read_string(text)
    return cp


class Fake:
    def __init__(self):
        self.calls = []

    def __call__(self, cmd, **kw):
        self.calls.append(cmd)

        class R:
            returncode = 0
        return R()


class InputTheme(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="yutu-input-test-")
        self.cfg = os.path.join(self.home, ".config")
        self.env = {"HOME": self.home}

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    def put(self, rel, text):
        path = os.path.join(self.cfg, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
        return path

    def theme_dir(self):
        return os.path.join(self.home, ".local", "share", "fcitx5", "themes", "yutu")

    def conf(self):
        with open(os.path.join(self.theme_dir(), "theme.conf")) as f:
            return theme_conf(f.read())

    # ------------------------------------------------------------ colours from the look

    def test_fresh_account_uses_full_moon(self):
        self.assertEqual(T.main([], self.env), 0)
        c = self.conf()
        self.assertEqual(c["InputPanel"]["NormalColor"], "#16283cff")
        self.assertEqual(c["InputPanel"]["HighlightBackgroundColor"], "#3a8ac74c")   # accent at 30 % (76/255)
        for name in ("panel.png", "highlight.png", "prev.png", "next.png", "radio.png"):
            with open(os.path.join(self.theme_dir(), name), "rb") as f:
                read_png(f.read())
            self.assertIn(name, open(os.path.join(self.theme_dir(), "theme.conf")).read())

    def test_moon_mirror_colours_are_used(self):
        self.put("gtk-4.0/gtk.css", "/* Made by Moon Mirror */\n@define-color accent_color #D4A24C;\n"
                 "@define-color window_bg_color #101010;\n@define-color window_fg_color #EEEEEE;\n")
        T.main([], self.env)
        c = self.conf()
        self.assertEqual(c["InputPanel"]["NormalColor"], "#eeeeeeff")
        self.assertEqual(c["InputPanel"]["HighlightBackgroundColor"], "#d4a24c4c")
        self.assertEqual(c["InputPanel/Background"]["BorderColor"], "#d4a24c59")       # accent at 35 %
        # Panel body = overlay role: canvas lightened 10 % on a dark look.
        self.assertEqual(c["InputPanel/Background"]["Color"], T.fcitx_color(T.lighten("#101010", 0.10)))
        with open(os.path.join(self.theme_dir(), "panel.png"), "rb") as f:
            w, h, rows = read_png(f.read())
        cx, cy = w // 2, (T.SHADOW - T.SHADOW_Y) + (h - 2 * T.SHADOW) // 2
        self.assertEqual(rows[cy][cx], tuple(T._rgb(T.lighten("#101010", 0.10))) + (255,))
        self.assertEqual(rows[0][0][3], 0)                                               # outside: clear

    def test_css_variables_win_over_named_colours(self):
        self.put("gtk-4.0/gtk.css", "@define-color accent_color #111111;\n:root { --accent-color: #22AA22; }\n")
        T.main([], self.env)
        self.assertEqual(self.conf()["InputPanel"]["HighlightBackgroundColor"], "#22aa224c")

    def test_light_look_darkens_and_softens_the_shadow(self):
        self.put("gtk-4.0/gtk.css", "@define-color window_bg_color #F4F1EA;\n@define-color window_fg_color #1A1A1A;\n")
        r = T.roles(T.read_gtk_colours(open(os.path.join(self.cfg, "gtk-4.0", "gtk.css")).read()))
        self.assertFalse(r["dark"])
        self.assertLess(sum(T._rgb(r["overlay"])), sum(T._rgb(r["canvas"])))
        self.assertLess(r["shadow_alpha"], 0.3)

    # ------------------------------------------------------------ shape

    def test_radius_follows_the_look_and_stays_concentric(self):
        self.put("hypr/yutu-look.lua", "hl.config({ decoration = {\n        rounding = 10, rounding_power = 2,\n}})\n")
        T.main([], self.env)
        c = self.conf()
        self.assertEqual(c["InputPanel/Highlight/Margin"]["Left"], "6")                 # 10 - 4
        self.assertEqual(c["InputPanel/Background/Margin"]["Left"], str(T.SHADOW + 10))
        self.assertEqual(c["InputPanel/ContentMargin"]["Left"], str(T.SHADOW + T.PAD))
        self.assertEqual(c["InputPanel/ShadowMargin"]["Bottom"], str(T.SHADOW + T.SHADOW_Y))
        with open(os.path.join(self.theme_dir(), "panel.png"), "rb") as f:
            w, h, _ = read_png(f.read())
        self.assertEqual((w, h), (2 * T.SHADOW + 2 * 10 + 2, 2 * T.SHADOW + 2 * 10 + 2))

    def test_radius_limits_and_fallbacks(self):
        self.assertEqual(T.read_radius(self.cfg), T.FALLBACK_RADIUS)
        self.put("hypr/hyprland.lua", "rounding       = 12,\n")
        self.assertEqual(T.read_radius(self.cfg), 12)                                    # shipped default
        self.put("hypr/yutu-look.lua", "rounding = 0,\n")
        self.assertEqual(T.read_radius(self.cfg), 0)                                     # the look wins
        self.put("hypr/yutu-look.lua", "rounding = 40,\n")
        T.main([], self.env)
        self.assertEqual(self.conf()["InputPanel/Highlight/Margin"]["Left"], str(T.MAX_RADIUS - T.PAD))
        self.put("hypr/yutu-look.lua", "rounding = 0,\n")
        T.main([], self.env)
        self.assertEqual(self.conf()["InputPanel/Highlight/Margin"]["Left"], "2")

    # ------------------------------------------------------------ fonts

    def test_font_family_from_the_look(self):
        self.assertEqual(T.read_font_family(self.cfg), "Inter")
        self.put("gtk-4.0/settings.ini", "[Settings]\ngtk-font-name=Noto Sans 11\n")
        self.assertEqual(T.read_font_family(self.cfg), "Noto Sans")
        self.put("gtk-4.0/settings.ini", '[Settings]\ngtk-font-name=Evil" Font\\n 11\n')
        self.assertEqual(T.read_font_family(self.cfg), "Inter")                          # unsafe -> fallback

    def test_classicui_fonts_change_only_while_the_marker_is_there(self):
        shutil.copytree(os.path.join(SKEL, "fcitx5"), os.path.join(self.cfg, "fcitx5"))
        self.put("gtk-4.0/settings.ini", "[Settings]\ngtk-font-name=Sarasa Gothic SC 11\n")
        T.main([], self.env)
        ui = open(os.path.join(self.cfg, "fcitx5", "conf", "classicui.conf")).read()
        self.assertIn('Font="Sarasa Gothic SC 13.5"', ui)
        self.assertIn('MenuFont="Sarasa Gothic SC 10.5"', ui)
        self.assertIn("Theme=yutu", ui)
        # The user picked a font in the fcitx5 settings: fcitx5 rewrote the file without the marker.
        self.put("fcitx5/conf/classicui.conf", 'Font="My Font 20"\nTheme=yutu\n')
        T.main([], self.env)
        self.assertEqual(open(os.path.join(self.cfg, "fcitx5", "conf", "classicui.conf")).read(),
                         'Font="My Font 20"\nTheme=yutu\n')

    # ------------------------------------------------------------ writes and reload

    def test_unchanged_look_writes_nothing_and_does_not_reload(self):
        fake = Fake()
        T.main(["--reload"], self.env, run=fake)
        self.assertEqual(fake.calls, [["fcitx5-remote", "-r"]])
        stamp = {n: os.stat(os.path.join(self.theme_dir(), n)).st_mtime_ns for n in os.listdir(self.theme_dir())}
        fake2 = Fake()
        T.main(["--reload"], self.env, run=fake2)
        self.assertEqual(fake2.calls, [])
        self.assertEqual(stamp, {n: os.stat(os.path.join(self.theme_dir(), n)).st_mtime_ns
                                 for n in os.listdir(self.theme_dir())})
        self.assertFalse([n for n in os.listdir(self.theme_dir()) if n.endswith(".tmp")])

    def test_print_writes_nothing_and_bad_option_fails(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(T.main(["--print"], self.env), 0)
        self.assertIn("accent            #3A8AC7", out.getvalue())
        self.assertFalse(os.path.exists(self.theme_dir()))
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(T.main(["--bogus"], self.env), 2)

    # ------------------------------------------------------------ skel files

    # ------------------------------------------------------------ failures and odd homes
    def test_linked_settings_file_keeps_its_link_and_mode(self):
        real = os.path.join(self.home, "dotfiles", "classicui.conf")
        os.makedirs(os.path.dirname(real))
        with open(real, "w") as f:
            f.write("%s\nFont=\"Old 10\"\nMenuFont=\"Old 10\"\n" % T.FONT_MARKER)
        os.chmod(real, 0o600)
        link = os.path.join(self.cfg, "fcitx5", "conf", "classicui.conf")
        os.makedirs(os.path.dirname(link))
        os.symlink(real, link)
        self.put("gtk-4.0/settings.ini", "[Settings]\ngtk-font-name=Noto Sans 11\n")
        self.assertEqual(T.main([], self.env), 0)
        self.assertTrue(os.path.islink(link))                       # the dotfiles link is still a link
        with open(real) as f:
            self.assertIn('Font="Noto Sans', f.read())                # and the real file got the change
        self.assertEqual(os.stat(real).st_mode & 0o777, 0o600)
        self.assertEqual([n for n in os.listdir(os.path.dirname(real)) if n.endswith(".tmp")], [])

    def test_folder_that_cannot_be_written_is_one_clear_line(self):
        blocker = os.path.join(self.home, ".local", "share", "fcitx5")
        os.makedirs(os.path.dirname(blocker))
        with open(blocker, "w") as f:
            f.write("a file where the folder should be")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(T.main([], self.env), 1)
        self.assertIn("could not write the input window's look in", err.getvalue())
        self.assertIn("not a directory", err.getvalue())

    def test_failed_write_leaves_no_temporary_file(self):
        from unittest import mock
        os.makedirs(self.theme_dir())
        with mock.patch("os.replace", side_effect=OSError(28, "No space left on device")), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(T.main([], self.env), 1)
        self.assertEqual([n for n in os.listdir(self.theme_dir()) if n.endswith(".tmp")], [])

    def test_empty_home_writes_nothing_here(self):
        from unittest import mock
        here = os.getcwd()
        os.chdir(self.home)
        err = io.StringIO()
        try:
            # HOME set but empty: the real lookup then answers "" too (it reads the same HOME).
            with mock.patch("os.path.expanduser", return_value=""), contextlib.redirect_stderr(err):
                self.assertEqual(T.main([], {"HOME": ""}), 1)
            self.assertFalse(os.path.exists(os.path.join(self.home, ".local")))
            self.assertIn("no home folder", err.getvalue())
        finally:
            os.chdir(here)

    def test_skel_profile_english_first_pinyin_available(self):
        cp = theme_conf(open(os.path.join(SKEL, "fcitx5", "profile")).read())
        self.assertEqual(cp["Groups/0"]["Default Layout"], "us")
        self.assertEqual(cp["Groups/0/Items/0"]["Name"], "keyboard-us")
        self.assertEqual(cp["Groups/0/Items/1"]["Name"], "pinyin")
        self.assertEqual(cp["Groups/0"]["DefaultIM"], "pinyin")

    def test_skel_config_switch_key(self):
        cp = theme_conf(open(os.path.join(SKEL, "fcitx5", "config")).read())
        self.assertEqual(cp["Hotkey/TriggerKeys"]["0"], "Super+space")
        self.assertEqual(cp["Behavior"]["ShareInputState"], "All")

    def test_hyprland_addon_follows_the_wayland_guide(self):
        lua = open(os.path.join(SKEL, "hypr", "yutu-input.lua")).read()
        code = "\n".join(l for l in lua.splitlines() if not l.strip().startswith("--"))
        self.assertNotIn("GTK_IM_MODULE", code)
        for var in ("XMODIFIERS", "QT_IM_MODULE", "QT_IM_MODULES", "SDL_IM_MODULE"):
            self.assertRegex(code, r'hl\.env\("%s",' % var)
        self.assertIn('hl.bind("SUPER + space"', code)
        self.assertIn("fcitx5 -d", code)
        self.assertEqual(code.count("("), code.count(")"))
        self.assertEqual(len(re.findall(r"\b(function|if)\b", code)), len(re.findall(r"\bend\b", code)))


if __name__ == "__main__":
    unittest.main(verbosity=2)
