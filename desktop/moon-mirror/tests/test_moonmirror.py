"""Moon Mirror tests. Run: python3 -m unittest discover -s desktop/moon-mirror/tests
Only the parts that need no GTK or Hyprland; nothing touches the real home folder."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
SHARE = os.path.join(HERE, "..", "share")

from moonmirror import apply as A  # noqa: E402
from moonmirror import desk as D  # noqa: E402
from moonmirror import game as G  # noqa: E402
from moonmirror import look as L  # noqa: E402
from moonmirror import render as R  # noqa: E402
from moonmirror import sky  # noqa: E402


class Recorder:
    def __init__(self, running=()):
        self.calls = []
        self.spawned = []
        self.procs = set(running)

    def run(self, argv, env=None):
        self.calls.append(argv)
        return 0 if argv[0] != "pgrep" or argv[-1] in self.procs else 1

    def spawn(self, argv):
        self.spawned.append(argv)
        return True

    def running(self, name):
        return name in self.procs


class Home(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.env = {"HOME": self.tmp, "XDG_RUNTIME_DIR": os.path.join(self.tmp, "run"),
                    "MOONMIRROR_SHARE": SHARE}
        os.makedirs(self.env["XDG_RUNTIME_DIR"])
        self.old_environ = dict(os.environ)
        os.environ.update(self.env)
        os.environ.pop("XDG_CONFIG_HOME", None)
        os.environ.pop("XDG_DATA_HOME", None)
        os.environ.pop("HYPRLAND_INSTANCE_SIGNATURE", None)

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.old_environ)
        shutil.rmtree(self.tmp)


class LookTests(unittest.TestCase):
    def test_defaults_are_valid(self):
        notes = []
        d = L.clean(L.defaults(), notes)
        self.assertEqual(notes, [])
        self.assertEqual(d["windows"]["rounding"], 12)

    def test_every_key_has_a_control(self):
        for key in L.SCHEMA:
            self.assertIn(L.kind_of(key), ("choice", "number", "color", "colors", "file", "modules", "widgets",
                                           "drops", "switch", "list", "text"), key)

    def test_bad_values_fall_back(self):
        notes = []
        d = L.clean({"windows": {"rounding": 999, "border_colors": ["red"]}, "colors": {"text": "#12345"},
                     "evil": {"x": 1}, "bar": {"left": ["rm -rf"]}}, notes)
        self.assertEqual(d["windows"]["rounding"], 12)
        self.assertEqual(d["colors"]["text"], "#16283C")
        self.assertEqual(d["bar"]["left"], ["yutu", "workspaces"])
        self.assertTrue(any("evil" in n for n in notes))

    def test_int_where_float(self):
        d = L.clean({"animations": {"speed": 2}})
        self.assertEqual(d["animations"]["speed"], 2.0)

    def test_bools_are_not_numbers(self):
        self.assertFalse(L.check_value("windows.rounding", True))

    def test_parse_value(self):
        self.assertIs(L.parse_value("windows.blur", "off"), False)
        self.assertEqual(L.parse_value("bar.left", "yutu, clock"), ["yutu", "clock"])
        self.assertEqual(L.parse_value("windows.rounding", "20"), 20)

    def test_all_shipped_presets_are_clean(self):
        for name in L.list_presets({"HOME": "/nonexistent", "MOONMIRROR_SHARE": SHARE}).values():
            name = os.path.basename(name)
            notes = []
            look = L.load(os.path.join(SHARE, "presets", name), notes)
            self.assertEqual(notes, [], name)
            R.render(look)
            R.render(look, game=True)

    def test_jade_night_shows_the_network_icon(self):
        # The bar is where a person sees and chooses Wi-Fi. Same place as in the other looks: right after the sound.
        look = L.load(os.path.join(SHARE, "presets", "jade-night.json"))
        self.assertEqual(look["bar"]["right"], ["clock", "power", "audio", "network", "battery", "tray"])
        bar = json.loads(R.render(look).files["waybar/config.jsonc"].split("\n", 1)[1])[0]
        self.assertIn("network", bar["modules-right"])
        self.assertIn("wifi", bar["network"]["on-click"])

    def test_shader_names_exist(self):
        for s in L.SHADERS:
            self.assertTrue(os.path.isfile(os.path.join(SHARE, "shaders", s + ".frag")), s)


class PresetFileTests(Home):
    def test_list_and_load(self):
        presets = L.list_presets()
        self.assertIn("Neon Karst", presets)
        self.assertEqual(L.load_preset("neon karst")["wallpaper"]["kind"], "shader")

    def test_user_preset_wins(self):
        d = L.defaults()
        d["name"] = "Neon Karst"
        d["windows"]["rounding"] = 3
        dest = os.path.join(self.tmp, ".local", "share", "yutu", "looks", "neon-karst", "look.json")
        os.makedirs(os.path.dirname(dest))
        L.save(d, dest)
        self.assertEqual(L.load_preset("Neon Karst")["windows"]["rounding"], 3)

    def test_export_import_round_trip(self):
        wall = os.path.join(self.tmp, "w.png")
        with open(wall, "wb") as f:
            f.write(b"\x89PNG fake")
        look = L.load_preset("Jade Night")
        look["wallpaper"]["kind"] = "image"
        look["wallpaper"]["file"] = wall
        out = os.path.join(self.tmp, "j.yutulook")
        L.export_look(look, out)
        with zipfile.ZipFile(out) as z:
            self.assertEqual(sorted(z.namelist()), ["assets/wallpaper-file.png", "look.json"])
        os.remove(wall)
        name, imported = L.import_look(out)
        self.assertEqual(name, "Jade Night 2")          # the ready-made Jade Night stays what it is
        self.assertTrue(imported["wallpaper"]["file"].endswith("looks/jade-night-2/wallpaper-file.png"))
        self.assertIn("presets", L.list_presets()["Jade Night"])
        again = L.import_look(out)[1]                   # and a second import does not write over the first
        self.assertEqual(again["name"], "Jade Night 3")
        self.assertNotEqual(again["wallpaper"]["file"], imported["wallpaper"]["file"])
        self.assertTrue(os.path.isfile(imported["wallpaper"]["file"]))

    def test_hostile_zip(self):
        bad = os.path.join(self.tmp, "bad.yutulook")
        with zipfile.ZipFile(bad, "w") as z:
            z.writestr("look.json", json.dumps({"name": "Bad", "wallpaper": {"file": "assets/../../../.bashrc"},
                                                "sounds": {"notify_file": "/etc/shadow"}}))
            z.writestr("assets/../../../.bashrc", "echo pwned")
        notes = []
        name, look = L.import_look(bad, notes=notes)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, ".bashrc")))
        self.assertEqual(look["wallpaper"]["file"], L.SCHEMA["wallpaper.file"][0])
        self.assertTrue(notes)
        for root, _, files in os.walk(self.tmp):
            for f in files:
                self.assertNotIn("bashrc", f)

    def test_zip_too_many_files(self):
        bad = os.path.join(self.tmp, "many.yutulook")
        with zipfile.ZipFile(bad, "w") as z:
            z.writestr("look.json", "{}")
            for i in range(20):
                z.writestr("assets/x%d" % i, "x")
        with self.assertRaises(ValueError):
            L.import_look(bad)


class RenderTests(unittest.TestCase):
    def test_game_mode_drops_effects(self):
        look = L.load(os.path.join(SHARE, "presets", "neon-karst.json"))
        normal = R.render(look).files["hypr/yutu-look.lua"]
        game = R.render(look, game=True).files["hypr/yutu-look.lua"]
        self.assertIn("blur = { enabled = true", normal)
        self.assertIn('style = "loop"', normal)
        self.assertIn("blur = { enabled = false", game)
        self.assertIn("shadow = { enabled = false", game)
        self.assertIn("animations = { enabled = false }", game)
        self.assertNotIn("hl.animation", game)
        eff = R.effective(look, game=True)
        self.assertEqual(eff["widgets"]["show"], [])
        self.assertTrue(eff["wallpaper"]["paused"])

    def test_lite_desktop_always_drops(self):
        look = L.load(os.path.join(SHARE, "presets", "featherweight.json"))
        self.assertIn("blur = { enabled = false", R.render(look).files["hypr/yutu-look.lua"])

    def test_lua_strings_are_escaped(self):
        look = L.defaults()
        look["performance"]["game_classes"] = ['^a"b\\\\$']
        lua = R.render(look).files["hypr/yutu-look.lua"]
        self.assertIn('"^a\\"b\\\\\\\\$"', lua)

    def test_colour_wallpaper_is_opaque(self):
        look = L.defaults()
        look["colors"]["background"] = "#0E1420"
        self.assertIn("background_color = 0xff0e1420", R.render(look).files["hypr/yutu-look.lua"])

    def test_adaptive_sync_is_full_screen_by_default(self):
        lua = R.render(L.defaults()).files["hypr/yutu-look.lua"]
        self.assertIn("vrr = 2 }", lua)                     # 2: only full-screen windows (games, videos)

    def test_adaptive_sync_choices(self):
        for choice, vrr in (("off", 0), ("always", 1), ("fullscreen", 2)):
            look = L.defaults()
            look["performance"]["adaptive_sync"] = choice
            self.assertIn("vrr = %d }" % vrr, R.render(look).files["hypr/yutu-look.lua"], choice)

    def test_adaptive_sync_bad_value_falls_back(self):
        notes = []
        look = L.defaults()
        look["performance"]["adaptive_sync"] = "sometimes"
        clean = L.clean(look, notes)
        self.assertEqual(clean["performance"]["adaptive_sync"], "fullscreen")
        self.assertTrue(any("adaptive_sync" in n for n in notes))
        # An old look without the key keeps the default.
        old = L.defaults()
        del old["performance"]["adaptive_sync"]
        self.assertEqual(L.clean(old)["performance"]["adaptive_sync"], "fullscreen")

    def test_dock_shows_icons_and_leaves_out_apps_not_installed(self):
        found = {"kitty": (True, "/icons/kitty.svg", "kitty"), "steam": (False, None, "steam"),
                 "org.yutu.MoonMirror": (True, None, "Moon Mirror")}
        old = R.APP_FINDER
        R.APP_FINDER = lambda app, themes=(): found[app]
        try:
            look = L.defaults()
            look["dock"]["enabled"] = True
            r = R.render(look)
        finally:
            R.APP_FINDER = old
        dock = [b for b in json.loads(r.files["waybar/config.jsonc"].split("\n", 1)[1]) if b["name"] == "yutu-dock"][0]
        self.assertEqual(dock["modules-left"], ["image#dock-0", "custom/dock-2"])
        self.assertEqual(dock["image#dock-0"]["path"], "/icons/kitty.svg")
        self.assertEqual(dock["custom/dock-2"]["format"], "Moon Mirror")
        self.assertNotIn("custom/dock-1", dock)           # not installed: no dead button
        self.assertLess(dock["width"], 1000)              # a centred strip, not the whole edge
        self.assertIn("#custom-dock-2", r.files["waybar/style.css"])

    def test_dock_finds_theme_icons_like_the_terminal_in_neon_karst(self):
        """Build #17 smoke picture look-neon-karst.png: the dock showed the WORD "Terminal" because its entry's
        Icon=utilities-terminal lives in the look's icon theme (Papirus), and only hicolor and Adwaita were
        searched. The look's theme and the themes it inherits come first now (Icon Theme Specification order)."""
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)

        def put(rel, text):
            path = os.path.join(tmp, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            return path

        with open(os.path.join(HERE, "..", "..", "..", "tea", "applications", "kitty.desktop"),
                  encoding="utf-8") as f:
            put("applications/kitty.desktop", f.read())          # the shipped Terminal entry, as it is
        put("applications/org.yutu.MoonMirror.desktop",
            "[Desktop Entry]\nType=Application\nName=Moon Mirror\nExec=moonmirror\nIcon=org.yutu.MoonMirror\n")
        put("icons/Papirus-Dark/index.theme", "[Icon Theme]\nName=Papirus-Dark\nInherits=Papirus,hicolor\n")
        terminal = put("icons/Papirus/64x64/apps/utilities-terminal.svg", "<svg/>")
        mirror = put("icons/hicolor/scalable/apps/org.yutu.MoonMirror.svg", "<svg/>")
        old = (R.APP_DIRS, R.ICON_BASES)
        R.APP_DIRS, R.ICON_BASES = (os.path.join(tmp, "applications"),), (os.path.join(tmp, "icons"),)
        try:
            look = L.load(os.path.join(SHARE, "presets", "neon-karst.json"))
            look["dock"]["enabled"] = True                       # the owner's setting, not the look's
            self.assertEqual(R.icon_themes(look)[:3], ("Papirus-Dark", "Papirus", "hicolor"))
            text = R.render(look).files["waybar/config.jsonc"]
        finally:
            R.APP_DIRS, R.ICON_BASES = old
        dock = [b for b in json.loads(text.split("\n", 1)[1]) if b["name"] == "yutu-dock"][0]
        self.assertEqual(dock["modules-left"], ["image#dock-0", "image#dock-2"])   # the second one is not installed here
        self.assertEqual(dock["image#dock-0"]["path"], terminal)
        self.assertEqual(dock["image#dock-2"]["path"], mirror)
        self.assertFalse([k for k in dock if k.startswith("custom/dock-")], "a pinned app shown as a word")

    def test_icon_theme_inherit_loop_stops(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        for a, b in (("Papirus-Dark", "Loop"), ("Loop", "Papirus-Dark")):
            os.makedirs(os.path.join(tmp, a))
            with open(os.path.join(tmp, a, "index.theme"), "w", encoding="utf-8") as f:
                f.write("[Icon Theme]\nInherits=%s\n" % b)
        old = R.ICON_BASES
        R.ICON_BASES = (tmp,)
        try:
            self.assertEqual(R.icon_themes(L.load(os.path.join(SHARE, "presets", "neon-karst.json"))),
                             ("Papirus-Dark", "Loop", "hicolor", "Adwaita"))
        finally:
            R.ICON_BASES = old

    def test_waybar_json_parses(self):
        for name in sorted(n for n in os.listdir(os.path.join(SHARE, "presets")) if not n.startswith(".")):
            look = L.load(os.path.join(SHARE, "presets", name))
            text = R.render(look).files["waybar/config.jsonc"]
            bars = json.loads(text.split("\n", 1)[1])
            self.assertEqual(len(bars), int(look["bar"]["enabled"]) + int(look["dock"]["enabled"]))
            for b in bars:
                for side in ("modules-left", "modules-center", "modules-right"):
                    for m in b.get(side, []):
                        if m.startswith("custom/") or m in ("clock", "tray"):
                            self.assertIn(m, b, (name, m))

    def test_lua_parses_if_lua_is_installed(self):
        luac = shutil.which("luac") or shutil.which("luac5.4")
        if not luac:
            self.skipTest("no luac on this machine")
        for name in sorted(n for n in os.listdir(os.path.join(SHARE, "presets")) if not n.startswith(".")):
            look = L.load(os.path.join(SHARE, "presets", name))
            for game in (False, True):
                with tempfile.NamedTemporaryFile("w", suffix=".lua", delete=False) as f:
                    f.write(R.render(look, game).files["hypr/yutu-look.lua"])
                r = subprocess.run([luac, "-p", f.name], capture_output=True, text=True)
                os.remove(f.name)
                self.assertEqual(r.returncode, 0, (name, r.stderr))

    def test_colours(self):
        self.assertEqual(R.rgba("#C9CED633"), "rgba(c9ced633)")
        self.assertEqual(R._argb("#0E1420CC"), "cc0e1420")
        self.assertEqual(R.css_rgba("#FF0000", 0.5), "rgba(255, 0, 0, 0.5)")


class ApplyTests(Home):
    def test_writes_backs_up_and_is_idempotent(self):
        cfg = os.path.join(self.tmp, ".config")
        os.makedirs(os.path.join(cfg, "waybar"))
        with open(os.path.join(cfg, "waybar", "config.jsonc"), "w") as f:
            f.write("// the owner's own bar\n{}")
        rec = Recorder()
        A.apply(L.defaults(), runner=rec)
        self.assertTrue(os.path.isfile(os.path.join(cfg, "hypr", "yutu-look.lua")))
        with open(os.path.join(cfg, "yutu", "before-moonmirror", "waybar", "config.jsonc")) as f:
            self.assertIn("owner's own bar", f.read())
        report = A.apply(L.defaults(), runner=rec)
        self.assertEqual(report[0], "files changed: none")
        restored = A.restore()
        self.assertIn("waybar/config.jsonc", restored)
        with open(os.path.join(cfg, "waybar", "config.jsonc")) as f:
            self.assertIn("owner's own bar", f.read())

    def test_reloads_only_inside_hyprland(self):
        rec = Recorder(running={"waybar", "kitty"})
        A.apply(L.defaults(), runner=rec)
        self.assertNotIn(["hyprctl", "reload"], rec.calls)
        os.environ["HYPRLAND_INSTANCE_SIGNATURE"] = "x"
        look = L.defaults()
        look["windows"]["rounding"] = 20
        rec = Recorder(running={"waybar", "kitty"})
        A.apply(look, runner=rec)
        self.assertIn(["hyprctl", "reload"], rec.calls)
        self.assertIn(["systemctl", "--user", "stop", "moonmirror-desk.service"], rec.calls)
        self.assertIn(["systemctl", "--user", "start", "moonmirror-watch.service"], rec.calls)

    def test_input_window_follows_a_look_change(self):
        rec = Recorder()
        A.apply(L.defaults(), runner=rec)                            # first write: the look files change
        self.assertIn(["yutu-input-theme", "--reload"], rec.calls)
        rec = Recorder()
        A.apply(L.defaults(), runner=rec)                            # nothing changed: nothing to redraw
        self.assertNotIn(["yutu-input-theme", "--reload"], rec.calls)
        look = L.defaults()
        look["windows"]["rounding"] = 20
        rec = Recorder()
        A.apply(look, runner=rec, starting=True)                     # the login step does it at session start
        self.assertNotIn(["yutu-input-theme", "--reload"], rec.calls)
        look["windows"]["rounding"] = 4
        rec = Recorder()
        A.apply(look, game=True, runner=rec)                         # game mode: leave it alone
        self.assertNotIn(["yutu-input-theme", "--reload"], rec.calls)

    def test_input_window_failure_is_named(self):
        self.assertEqual(A._Checked(Recorder()).part(["yutu-input-theme", "--reload"], 1), "the Chinese input window")
        self.assertIsNone(A._Checked(Recorder()).part(["yutu-input-theme", "--reload"], 127))   # not installed

    def test_desk_only_when_needed(self):
        os.environ["HYPRLAND_INSTANCE_SIGNATURE"] = "x"
        rec = Recorder(running={"hyprpaper"})
        A.apply(L.load_preset("Neon Karst"), runner=rec)
        self.assertIn(["systemctl", "--user", "start", "moonmirror-desk.service"], rec.calls)
        self.assertIn(["pkill", "-x", "hyprpaper"], rec.calls)

    def test_askaroo_merge_keeps_other_keys(self):
        path = os.path.join(self.tmp, ".config", "askaroo", "settings.json")
        os.makedirs(os.path.dirname(path))
        with open(path, "w") as f:
            json.dump({"bodyColor": "mint", "size": "small"}, f)

        def his():
            with open(path) as f:
                return json.load(f)
        look = L.defaults()
        A.apply(look, runner=Recorder())
        self.assertEqual((his()["bodyColor"], his()["size"]), ("mint", "small"))     # his own choice stays
        self.assertEqual(his()["yutuCorner"], "bottom-right")                        # what he lacks he gets
        look["askaroo"]["size"] = "large"
        A.apply(look, runner=Recorder())
        self.assertEqual((his()["bodyColor"], his()["size"]), ("mint", "large"))     # a new choice here reaches him

    def test_a_look_change_or_a_game_leaves_his_menus_choices(self):
        path = os.path.join(self.tmp, ".config", "askaroo", "settings.json")

        def his(**values):
            with open(path) as f:
                data = json.load(f)
            if values:
                data.update(values)
                with open(path, "w") as f:
                    json.dump(data, f)
            return data
        look = L.defaults()
        A.apply(look, runner=Recorder())
        first = his(size="huge", opacity=0.4)
        for other, game in ((look, True), (look, False), (L.merge_preset(L.load_preset("Ink Wash"), look), False)):
            A.apply(other, game=game, runner=Recorder())
            self.assertEqual((his()["size"], his()["opacity"]), ("huge", 0.4))
        self.assertNotEqual(his()["theme.accent"], first["theme.accent"])            # his menu follows the look
        his(**{"theme.preset": "ocean", "theme.accent": "#112233", "theme.tint": 0.3})
        A.apply(look, runner=Recorder())
        self.assertEqual([his()[k] for k in ("theme.preset", "theme.accent", "theme.tint")], ["ocean", "#112233", 0.3])
        # "system" picked again: it leaves the colours empty, and he follows the look again
        his(**{"theme.preset": "system", "theme.accent": "", "theme.background": "", "theme.tint": 0.0})
        A.apply(look, runner=Recorder())
        self.assertEqual({k: v for k, v in his().items() if k.startswith("theme.")},
                         {k: v for k, v in first.items() if k.startswith("theme.")})

    def test_a_colour_picked_in_his_menu_stays_while_his_theme_is_system(self):
        path = os.path.join(self.tmp, ".config", "askaroo", "settings.json")
        colours = ("theme.accent", "theme.background", "theme.tint")

        def his(**values):
            with open(path) as f:
                data = json.load(f)
            if values:
                data.update(values)
                with open(path, "w") as f:
                    json.dump(data, f)
            return [data[k] for k in colours]
        look = L.defaults()
        ink = L.merge_preset(L.load_preset("Ink Wash"), look)
        A.apply(ink, runner=Recorder())
        inks = his()
        A.apply(look, runner=Recorder())
        looks = his()
        self.assertTrue(looks[0] != inks[0] and looks[1] != inks[1])
        for at, mine in ((0, "#ff00ff"), (1, "#010203"), (2, 0.3)):
            with self.subTest(colours[at]):
                his(**{colours[at]: mine})                           # his menu leaves the preset at "system"
                for other, game in ((look, True), (look, False), (ink, False), (look, False), (ink, False)):
                    A.apply(other, game=game, runner=Recorder())
                    want = list(looks if other is look else inks)
                    want[at] = mine
                    self.assertEqual(his(), want)                    # only that one: the others follow the look
                # "system" picked again leaves them empty
                his(**dict(zip(colours, ("", "", 0.0))))
                A.apply(look, runner=Recorder())
                self.assertEqual(his(), looks)
        his(**dict(zip(colours, ("#ff00ff", "", 0.0))))              # and one colour picked right after that
        A.apply(ink, runner=Recorder())
        self.assertEqual(his(), ["#ff00ff", inks[1], inks[2]])

    def test_use_the_looks_colours_switched_on_again_brings_them(self):
        path = os.path.join(self.tmp, ".config", "askaroo", "settings.json")

        def accent(value=None):
            with open(path) as f:
                data = json.load(f)
            if value:
                data["theme.accent"] = value
                with open(path, "w") as f:
                    json.dump(data, f)
            return data["theme.accent"]
        look = L.defaults()
        A.apply(look, runner=Recorder())
        looks = accent()
        accent("#ff00ff")
        look["askaroo"]["follow_look"] = False
        A.apply(look, runner=Recorder())
        self.assertEqual(accent(), "#ff00ff")
        look["askaroo"]["follow_look"] = True
        A.apply(look, runner=Recorder())
        self.assertEqual(accent(), looks)

    def test_the_first_choice_reaches_him_with_nothing_remembered(self):
        path = os.path.join(self.tmp, ".config", "askaroo", "settings.json")
        os.makedirs(os.path.dirname(path))
        with open(path, "w") as f:
            json.dump({"size": "auto", "opacity": 0.4}, f)
        was, look = L.defaults(), L.defaults()
        look["askaroo"]["size"] = "large"
        A.apply(look, runner=Recorder(), was=was)                   # the window knows the look until now
        with open(path) as f:
            data = json.load(f)
        self.assertEqual((data["size"], data["opacity"]), ("large", 0.4))

    def test_broken_askaroo_settings_left_alone(self):
        path = os.path.join(self.tmp, ".config", "askaroo", "settings.json")
        os.makedirs(os.path.dirname(path))
        with open(path, "w") as f:
            f.write("{broken")
        A.apply(L.defaults(), runner=Recorder())
        with open(path) as f:
            self.assertEqual(f.read(), "{broken")


class OneDock(Home):
    """The dock on the screen has its own file; the look's older second dock never comes back."""

    def test_the_numbers_are_the_docks_own(self):
        lib = os.path.join(HERE, "..", "..", "full-moon", "system", "usr", "local", "lib", "yutu-dock")
        sys.path.insert(0, lib)
        try:
            from yutudock import apps
        finally:
            sys.path.remove(lib)
        cfg = apps.load_config()
        self.assertEqual(A.dock_settings(), {k: cfg[k] for k in ("enabled", "icon_size")})
        self.assertEqual(A.DOCK_ICON_RANGE, (apps.MIN_ICON, apps.MAX_ICON))
        self.assertEqual(A.dock_path(), apps.dock_config_path())
        apps.save_config({"enabled": True, "pinned": ["kitty"], "icon_size": 48})
        self.assertEqual(A.set_dock(enabled=False), {"enabled": False, "icon_size": 48})
        self.assertEqual(apps.load_config(), {"enabled": False, "pinned": ["kitty"], "icon_size": 48})

    def test_other_keys_stay_and_wrong_values_are_refused(self):
        os.makedirs(os.path.dirname(A.dock_path()))
        with open(A.dock_path(), "w") as f:
            json.dump({"pinned": ["a"], "later": 1}, f)
        self.assertEqual(A.set_dock(icon_size=500)["icon_size"], 96)
        with open(A.dock_path()) as f:
            self.assertEqual(json.load(f), {"pinned": ["a"], "later": 1, "icon_size": 96})
        for bad in ({"enabled": 1}, {"icon_size": True}, {"icon_size": "56"}, {"pinned": []}):
            with self.assertRaises(ValueError):
                A.set_dock(**bad)

    def test_an_earlier_looks_second_dock_is_switched_off(self):
        look = L.defaults()
        look["dock"]["enabled"] = True
        L.save(look)
        self.assertFalse(L.load()["dock"]["enabled"])
        self.assertFalse(L.load(L.look_path())["dock"]["enabled"])
        other = os.path.join(self.tmp, "other.json")
        L.save(look, other)
        self.assertTrue(L.load(other)["dock"]["enabled"])            # only the person's own file
        A.apply(L.load(), runner=Recorder())                         # and the dock, which reads the file, sees it
        with open(L.look_path()) as f:
            self.assertFalse(json.load(f)["dock"]["enabled"])


class ShowAskaroo(unittest.TestCase):
    class Him(Recorder):
        """A stand-in for his service: running, on, owner of his bus name."""

        def __init__(self, running=False, on=True, by_hand=False, installed=True):
            super().__init__()
            self.up, self.on, self.by_hand, self.installed = running, on, by_hand, installed

        def run(self, argv, env=None):
            self.calls.append(argv)
            if argv[0] == "systemctl":
                if not self.installed:
                    return 4 if "is-active" in argv else 5
                if "is-active" in argv:
                    return 0 if self.up else 3
                self.up = "start" in argv
            elif argv[-2:] == ["org.yutu.Askaroo1.SetOn", "true"]:
                self.on = True
            elif argv[-1].endswith(".Quit"):
                self.by_hand = False
            return 0

        def read(self, argv):
            if argv[-2].endswith("NameHasOwner"):
                return "(%s,)" % ("true" if self.up or self.by_hand else "false")
            return "(<%s>,)" % ("true" if self.on else "false")

    def test_what_is_shown_is_what_is(self):
        for him, want in ((self.Him(), False), (self.Him(running=True), True),
                          (self.Him(running=True, on=False), False), (self.Him(by_hand=True), True), (self.Him(installed=False), None)):
            self.assertIs(A.askaroo_shown(him), want)
        silent = self.Him(running=True)
        silent.read = lambda argv: None
        self.assertIsNone(A.askaroo_shown(silent))                   # he does not answer: not known

    def test_the_switch_does_what_it_says(self):
        for him in (self.Him(), self.Him(on=False), self.Him(running=True, on=False)):
            self.assertIs(A.show_askaroo(True, him), True)
            self.assertTrue(him.up and him.on)
        for him in (self.Him(running=True), self.Him(by_hand=True), self.Him()):
            self.assertIs(A.show_askaroo(False, him), True)
            self.assertFalse(him.up or him.by_hand)
        self.assertIs(A.show_askaroo(True, self.Him(installed=False)), False)
        stuck = self.Him()
        stuck.run = lambda argv, env=None: 1
        self.assertIs(A.show_askaroo(True, stuck), False)


class TryApply(Home):
    def setUp(self):
        super().setUp()
        os.environ["HYPRLAND_INSTANCE_SIGNATURE"] = "x"

    def with_codes(self, codes, running=("waybar", "mako", "kitty")):
        rec = Recorder(running=running)
        plain = rec.run
        rec.run = lambda argv, env=None: next((c for start, c in codes.items() if " ".join(argv).startswith(start)),
                                              plain(argv))
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            said = A.try_apply(L.defaults(), runner=rec)
        return said, err.getvalue()

    def test_all_well_or_not_installed_says_nothing(self):
        self.assertEqual(self.with_codes({}), ("", ""))
        self.assertEqual(self.with_codes({"gsettings": 127, "makoctl": 127, "systemctl": 5, "pkill": 1}), ("", ""))
        self.assertEqual(self.with_codes({"makoctl": 1}, running=()), ("", ""))      # no notices program runs

    def test_what_did_not_work_is_named_once(self):
        said, err = self.with_codes({"gsettings": 1, "systemctl --user stop moonmirror-desk": 1})
        self.assertEqual(said, "Some parts did not take the change: text, icons and pointer in apps, "
                               "moving wallpaper and widgets.")
        self.assertIn("gsettings set", err)

    def test_files_that_cannot_be_written(self):
        for error, want in ((OSError("full"), "The change could not be written to the disk."),
                            (RuntimeError("x"), "The change could not be applied.")):
            with mock.patch.object(A, "write_files", side_effect=error), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(A.try_apply(L.defaults(), runner=Recorder()), want)


class FakeHooks:
    def __init__(self):
        self.events = []

    def enter(self, look, saved):
        self.events.append("enter")
        saved["phase"] = "balanced"

    def leave(self, look, saved):
        self.events.append(("leave", saved.get("phase")))


class GameTests(Home):
    def test_hold_release_counts(self):
        h = FakeHooks()
        G.hold("win:a", hooks=h)
        G.hold("win:b", hooks=h)
        self.assertEqual(h.events, ["enter"])
        G.release("win:a", hooks=h)
        self.assertTrue(G.read_state()["active"])
        G.release("win:b", hooks=h)
        self.assertEqual(h.events, ["enter", ("leave", "balanced")])
        self.assertFalse(G.read_state()["active"])

    def test_dead_pid_is_pruned(self):
        h = FakeHooks()
        p = subprocess.Popen(["true"])
        p.wait()
        G.hold("pid:%d" % p.pid, hooks=h)
        G.release("win:none", hooks=h)
        self.assertFalse(G.read_state()["active"])
        self.assertEqual(h.events[-1][0], "leave")

    def test_force_off(self):
        h = FakeHooks()
        G.hold("manual", hooks=h)
        G.force_off(hooks=h)
        self.assertFalse(G.read_state()["active"])
        self.assertEqual(len(h.events), 2)

    def game_with(self, him, meanwhile=lambda: None):
        """(Askaroo on during a game, on after it, the calls to him) with the stand-in `him` as his service."""
        def direct(argv, **_kw):                             # a call past the runner starts him, as the bus does
            if "org.yutu.Askaroo" in argv:
                him.calls.append(argv)
                him.up = him.on = True
            return subprocess.CompletedProcess(argv, 0, "(<true>,)", "")
        with mock.patch.object(G.subprocess, "run", direct), \
                mock.patch.object(G.shutil, "which", lambda name: "/usr/bin/" + name):
            hooks, saved = G.Hooks(runner=him), {}
            hooks.enter(L.defaults(), saved)
            during = him.up and him.on
            meanwhile()
            hooks.leave(L.defaults(), saved)
        return during, him.up and him.on, [c for c in him.calls if "org.yutu.Askaroo" in c and "--dest" in c
                                           and c[c.index("--dest") + 1] == "org.yutu.Askaroo"]

    def test_a_game_never_starts_askaroo(self):
        class Him(ShowAskaroo.Him):
            def run(self, argv, env=None):
                if argv[-2:] == ["org.yutu.Askaroo1.SetOn", "false"]:
                    self.on = False
                if "org.yutu.Askaroo1.SetOn" in argv:                            # any call to his name starts him
                    self.up = True
                return super().run(argv, env)
        self.assertEqual(self.game_with(Him()), (False, False, []))              # switched off: he stays off
        self.assertEqual(self.game_with(Him(running=True, on=False))[:2], (False, False))
        self.assertEqual(self.game_with(Him(running=True))[:2], (False, True))   # on: away for the game, then back
        him = Him(running=True)                                                  # "Show Askaroo" off during the game
        path = os.path.join(self.tmp, ".config", "askaroo", "settings.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)

        def closed():
            with open(path, "w") as f:                       # what his own SetOn false left there for the game
                json.dump({"isOn": False, "openAtLogin": True}, f)
            A.show_askaroo(False, him)
        self.assertEqual(self.game_with(him, closed)[:2], (False, False))
        with open(path) as f:                                # at the next login he can be seen again
            self.assertEqual({k: v for k, v in json.load(f).items() if k in ("isOn", "openAtLogin")},
                             {"isOn": True, "openAtLogin": True})

    def test_a_switch_off_that_was_not_the_games_stays(self):
        path = os.path.join(self.tmp, ".config", "askaroo", "settings.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            json.dump({"isOn": False}, f)
        self.game_with(ShowAskaroo.Him(running=True, on=False))
        with open(path) as f:
            self.assertIs(json.load(f)["isOn"], False)

    def test_watcher(self):
        held, released = [], []
        w = G.Watcher(L.defaults()["performance"]["game_classes"], held.append, released.append)
        w.seed([{"address": "0x1", "class": "steam_app_570"}, {"address": "0x2", "class": "kitty"}])
        w.feed("openwindow>>3,2,gamescope,Game\n")
        w.feed("openwindow>>4,2,org.yutu.MoonMirror,Moon Mirror\n")
        w.feed("closewindow>>4\n")
        w.feed("closewindow>>1\n")
        self.assertEqual(held, ["win:1", "win:3"])
        self.assertEqual(released, ["win:1"])

    def test_bad_regex_ignored(self):
        self.assertFalse(G.is_game_class("x", ["("]))

    def test_game_command_hybrid_nvidia(self):
        root = os.path.join(self.tmp, "sys")
        for card, vendor in (("card0", "0x8086"), ("card1", "0x10de")):
            os.makedirs(os.path.join(root, "sys/class/drm", card, "device"))
            with open(os.path.join(root, "sys/class/drm", card, "device", "vendor"), "w") as f:
                f.write(vendor + "\n")
        look = L.defaults()
        have = {"prime-run": "/usr/bin/prime-run", "gamemoderun": "/usr/bin/gamemoderun"}.get
        cmd, env = G.game_command(["game.exe"], look, sys_root=root, which=have)
        self.assertEqual(cmd, ["prime-run", "gamemoderun", "game.exe"])
        look["performance"]["game_gpu"] = "integrated"
        cmd, env = G.game_command(["game.exe"], look, sys_root=root, which=have)
        self.assertEqual(cmd, ["gamemoderun", "game.exe"])
        self.assertEqual(env, {"DRI_PRIME": "0"})

    def test_game_command_speed_switches(self):
        look = L.defaults()
        perf = look["performance"]
        perf.update(gamescope=True, audio_latency_ms=32, ntsync=False)
        have = {"gamescope": "/usr/bin/gamescope", "gamemoderun": "/usr/bin/gamemoderun"}.get
        cmd, env = G.game_command(["g"], look, sys_root=self.tmp, which=have)
        self.assertEqual(cmd, ["gamescope", "-f", "--", "gamemoderun", "g"])
        self.assertEqual(env, {"PULSE_LATENCY_MSEC": "32", "PROTON_NO_NTSYNC": "1"})   # brandlint: ok (the game layer's own variable name)
        cmd, _ = G.game_command(["gamescope", "g"], look, sys_root=self.tmp, which=have)
        self.assertEqual(cmd[:2], ["gamemoderun", "gamescope"])     # never wrapped twice

    def test_speed_switch_defaults_change_nothing(self):
        perf = L.defaults()["performance"]
        self.assertEqual((perf["game_scheduler"], perf["gamescope"], perf["audio_latency_ms"], perf["ntsync"]),
                         ("off", False, 0, True))

    class Loader:
        """A stand-in for scxctl and pkcheck. `allowed`: what the permission check answers; `rc`: scxctl's answer."""

        def __init__(self, now, allowed=True, rc=0, after=None):
            self.now, self.allowed, self.rc, self.after = now, allowed, rc, after
            self.calls, self.checks = [], []

        def read(self, argv):
            return self.now

        def run(self, argv, env=None):
            if argv[0] == "pkcheck":
                self.checks.append(argv)
                return 0 if self.allowed else 2          # 2: a password would be needed
            self.calls.append(argv)
            if self.after is not None:
                self.now = self.after
            return self.rc

    def switch_and_back(self, *args, **kw):
        r, saved = self.Loader(*args, **kw), {}
        G.scx_enter(r, "lavd", saved)
        G.scx_leave(r, saved)
        return r, saved

    def test_scheduler_switch_and_back(self):
        r, _ = self.switch_and_back("no scx scheduler running")
        self.assertEqual(r.calls, [["scxctl", "start", "--sched", "lavd", "--mode", "gaming"], ["scxctl", "stop"]])
        r, _ = self.switch_and_back("running bpfland in auto mode")
        self.assertEqual(r.calls[-1], ["scxctl", "switch", "--sched", "bpfland", "--mode", "auto"])
        r, saved = self.switch_and_back(None)          # scxctl missing: nothing happens
        self.assertEqual((r.calls, r.checks, saved), ([], [], {}))
        r, _ = self.switch_and_back("running lavd in gaming mode")   # already the wanted one: left alone, not stopped after
        self.assertEqual(r.calls, [])

    def test_scheduler_never_asks_for_a_password(self):
        r, saved = self.switch_and_back("no scx scheduler running", allowed=False)
        self.assertEqual((r.calls, saved), ([], {}))
        argv = r.checks[0]
        self.assertEqual(argv[:4], ["pkcheck", "--action-id", "org.scx.loader.manage-schedulers", "--process"])
        self.assertEqual(argv[4].split(",")[0], str(os.getpid()))
        self.assertEqual(len(argv), 5, "no option that lets pkcheck open a password window")
        r = self.Loader("running lavd in gaming mode", allowed=False)   # permission gone at the end of the game
        G.scx_leave(r, {"scx": ["", ""]})
        self.assertEqual(r.calls, [])

    def test_scheduler_refused_leaves_nothing_to_undo(self):
        r, saved = self.switch_and_back("no scx scheduler running", rc=1)
        self.assertEqual(([c[1] for c in r.calls], saved), (["start"], {}))
        # a slow answer counts as a failure, but the scheduler did start: it is stopped after the game
        r, saved = self.switch_and_back("no scx scheduler running", rc=1, after="running Lavd in Gaming mode")
        self.assertEqual([c[1] for c in r.calls], ["start", "stop"])

    def test_scheduler_packages_are_on_the_image(self):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "full-moon", "packages.txt")
        with open(path, encoding="utf-8") as f:
            pkgs = [ln.strip() for ln in f]
        for name in ("scx-scheds", "scx-tools"):
            self.assertIn(name, pkgs)

    def test_bar_tooltip_names_the_scheduler(self):
        root = os.path.join(self.tmp, "scx")
        os.makedirs(os.path.join(root, "sys/kernel/sched_ext/root"))
        with open(os.path.join(root, "sys/kernel/sched_ext/state"), "w") as f:
            f.write("enabled\n")
        with open(os.path.join(root, "sys/kernel/sched_ext/root/ops"), "w") as f:
            f.write("lavd_1.0.19_g1234_x86_64_unknown_linux_gnu\n")
        self.assertEqual(G.scheduler_name(root), "lavd")
        self.assertIn("processor scheduler: lavd", G.bar_status(sys_root=root)["tooltip"])
        with open(os.path.join(root, "sys/kernel/sched_ext/state"), "w") as f:
            f.write("disabled\n")
        self.assertEqual(G.bar_status(sys_root=root)["tooltip"], "Game mode off")
        self.assertEqual(G.scheduler_name(os.path.join(self.tmp, "none")), "")

    def test_plan_starts_nothing(self):
        text = G.plan_text(["my game", "--fast"], sys_root=self.tmp)
        self.assertIn("would run: ", text)
        self.assertIn("'my game' --fast", text)
        self.assertIn("processor scheduler off", text)

    def test_game_command_single_gpu(self):
        cmd, env = G.game_command(["g"], L.defaults(), sys_root=self.tmp, which=lambda _n: None)
        self.assertEqual((cmd, env), (["g"], {}))

    def test_on_ac(self):
        root = os.path.join(self.tmp, "ac")
        os.makedirs(os.path.join(root, "sys/class/power_supply/ADP1"))
        with open(os.path.join(root, "sys/class/power_supply/ADP1/type"), "w") as f:
            f.write("Mains\n")
        with open(os.path.join(root, "sys/class/power_supply/ADP1/online"), "w") as f:
            f.write("0\n")
        self.assertFalse(G.on_ac(root))
        self.assertTrue(G.on_ac(os.path.join(self.tmp, "nothing")))

    def _supply(self, root, name, **files):
        d = os.path.join(root, "sys/class/power_supply", name)
        os.makedirs(d)
        for k, v in files.items():
            with open(os.path.join(d, k), "w") as f:
                f.write(v + "\n")

    def test_on_ac_ignores_a_pad_battery(self):
        # A wireless pad's battery (scope Device) must not make a desktop look like a laptop on battery.
        root = os.path.join(self.tmp, "desk")
        self._supply(root, "ps-controller-battery-aa", type="Battery", scope="Device", status="Discharging")
        self.assertTrue(G.on_ac(root))

    def test_on_ac_usb_c_charger_and_charging(self):
        root = os.path.join(self.tmp, "lap")
        self._supply(root, "BAT0", type="Battery", status="Discharging")
        self.assertFalse(G.on_ac(root))
        self._supply(root, "ucsi-source-psy-USBC000:001", type="USB", online="1")
        self.assertTrue(G.on_ac(root))
        root2 = os.path.join(self.tmp, "lap2")
        self._supply(root2, "BAT1", type="Battery", status="Charging")
        self._supply(root2, "ACAD", type="Mains", online="0")
        self.assertTrue(G.on_ac(root2))


class SkyTests(unittest.TestCase):
    def test_known_moons(self):
        # 2024-01-11 11:57 UTC new moon, 2024-01-25 17:54 UTC full moon (published tables).
        self.assertEqual(sky.moon_phase(1704974220)[1], "New Moon")
        self.assertEqual(sky.moon_phase(1706205240)[1], "Full Moon")

    def test_covered(self):
        clients = [{"workspace": {"id": 1}, "floating": True, "fullscreen": 0},
                   {"workspace": {"id": 2}, "floating": False, "fullscreen": 0}]
        self.assertFalse(D.covered_now(clients, 1, True))
        self.assertTrue(D.covered_now(clients, 2, True))
        self.assertFalse(D.covered_now(clients, 2, False))
        self.assertTrue(D.covered_now([{"workspace": {"id": 3}, "floating": True, "fullscreen": 2}], 3, False))

    def test_gpu_bar_reads_only_sysfs(self):
        tmp = tempfile.mkdtemp()
        try:
            d = os.path.join(tmp, "sys/bus/pci/devices/0000:01:00.0")
            os.makedirs(os.path.join(d, "power"))
            for name, val in (("class", "0x030000"), ("vendor", "0x10de"), ("boot_vga", "0"),
                              ("power/runtime_status", "suspended")):
                with open(os.path.join(d, name), "w") as f:
                    f.write(val + "\n")
            self.assertEqual(sky.gpu_bar(tmp)["class"], "asleep")
        finally:
            shutil.rmtree(tmp)


if __name__ == "__main__":
    unittest.main()


class StillWallpaperDefaultTest(unittest.TestCase):
    def test_wallpapers_do_not_move_unless_asked(self):
        from moonmirror import look as L
        self.assertFalse(L.defaults()["wallpaper"]["animate"])
        env = {"HOME": "/nonexistent", "MOONMIRROR_SHARE": SHARE}
        names = L.list_presets(env)
        for name in ("Neon Karst", "Shanshui 山水", "Yeyu 夜雨"):
            self.assertIn(name, names)
            self.assertFalse(L.load_preset(name, environ=env)["wallpaper"]["animate"])
