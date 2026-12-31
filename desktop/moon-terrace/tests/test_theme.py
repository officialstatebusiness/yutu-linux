"""theme.py: the look's colours, the four materials, the style sheet and the backdrop's file."""

import json
import os
import re
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

from moonterrace import layout as L  # noqa: E402
from moonterrace import model as M  # noqa: E402
from moonterrace import peakcard as P  # noqa: E402
from moonterrace import theme as T  # noqa: E402

PRESETS = os.path.join(HERE, "..", "..", "moon-mirror", "share", "presets")
SIZES = ((1920, 1080), (1280, 800), (3440, 1440))
# CONTRACT.md 12.1
CLASSES = ("yt-window yt-backdrop yt-terrace yt-shadow yt-tile yt-plate yt-name yt-dot yt-title yt-info yt-status "
           "yt-seal yt-clock yt-hint yt-sheet yt-tab yt-row yt-row-name yt-row-kind yt-search yt-result yt-card "
           "yt-toast yt-button yt-corner yt-cover yt-glint").split()
STATES = (".yt-tile.lifted", ".yt-tile.broken", ".yt-dot.running", ".yt-dot.new", ".yt-tab.on", ".yt-row.linked",
          ".yt-row.lifted", ".yt-result.lifted", ".yt-button.primary", ".yt-button.danger", ".yt-button.lifted")


def presets():
    out = {}
    for name in sorted(os.listdir(PRESETS)):
        if name.endswith(".json") and not name.startswith("."):
            with open(os.path.join(PRESETS, name), encoding="utf-8") as fh:
                look = json.load(fh)
            out[look["name"]] = look
    return out


def preset_colors(look):
    """The roles straight from the preset's own colours: harder than what Moon Mirror writes, which guards them."""
    c = look.get("colors") or {}
    data = {"canvas": c.get("background"), "text": c.get("text"), "muted": c.get("muted"),
            "primary": c.get("accent"), "primary_strong": c.get("surface"), "secondary": c.get("accent2"),
            "highlight": c.get("accent3"), "danger": c.get("urgent")}
    out = M.clean_colors(data)
    if c:
        out["raised"] = T.mix(out["canvas"], out["text"], 0.06)
        out["overlay"] = T.mix(out["canvas"], out["text"], 0.10)
    return out


class Folder(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home, True)
        self.env = {"HOME": self.home}

    def write(self, path, data):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data if isinstance(data, bytes) else json.dumps(data).encode("utf-8"))
        return path


class Materials(unittest.TestCase):
    def test_the_table_of_the_contract(self):
        # the contract's table is worked out for the Full Moon look
        c = dict(M.DEFAULT_COLORS, canvas="#0E1420", raised="#1C222D", overlay="#262C36", text="#F4F1EA", muted="#C9CED6",
                 primary="#6E9BD1", primary_strong="#1F4E8C", secondary="#5FA37E", highlight="#B87333")
        want = {M.MATERIAL_PORCELAIN: ("#F4F1EA", "#C8C6C0", "#1F4E8C", 2, "", "highlight", "#0E1420"),
                M.MATERIAL_LACQUER: ("#173A69", "#10294A", "#B87333", 2, "", "highlight", "#F4F1EA"),
                M.MATERIAL_PAPER: ("#1C222D", "#141820", "#686A6F", 1, "", "none", "#F4F1EA")}
        for material, values in want.items():
            t = T.material_tokens(material, c)
            self.assertEqual(tuple(t[k] for k in ("plate", "edge", "rim", "rim_px", "corner", "glint", "plate_text")),
                             values)

    def test_neon(self):
        c = dict(M.DEFAULT_COLORS, raised="#16131D", primary="#00E5FF", highlight="#FF4FD8")
        t = T.material_tokens(M.MATERIAL_NEON, c)
        self.assertEqual((t["plate"], t["edge"], t["rim"], t["corner"], t["glint"]),
                         ("#16131D", "#0F0D14", "#00E5FF", "#FF4FD8", "scan"))

    def test_an_unknown_material_is_porcelain(self):
        self.assertEqual(T.material_tokens("glass", M.DEFAULT_COLORS),
                         T.material_tokens(M.MATERIAL_PORCELAIN, M.DEFAULT_COLORS))

    def test_names_can_be_read_on_every_plate_of_every_look(self):
        looks = presets()
        self.assertEqual(len(looks), 17)
        for name, look in looks.items():
            colors = preset_colors(look)
            for material in M.MATERIALS[1:]:
                t = T.material_tokens(material, colors)
                self.assertGreaterEqual(P.contrast(t["plate"], t["plate_text"]), 4.5, (name, material))
            b = T.broken_tokens(colors)
            self.assertGreaterEqual(P.contrast(b["plate"], b["plate_text"]), 4.5, name)

    def test_automatic_picks_the_look_s_own_material(self):
        # nine of the shipped looks carry their Chinese name after the plain one
        want = {"Yuehua": "porcelain", "Full Moon": "porcelain", "Jade Night": "porcelain", "Jinli": "porcelain", "Qingci": "porcelain",
                "Featherweight": "porcelain", "Qiqi": "lacquer", "Ember Tea": "lacquer", "Panlong": "lacquer",
                "Shishi": "lacquer", "Shanshui": "paper", "Ink Wash": "paper", "Meihua": "paper",
                "Neon Karst": "neon", "Yeyu": "neon", "Liuguang": "neon", "Chihe": "neon"}
        found = {}
        for name in presets():
            plain = " ".join(w for w in name.split() if w.isascii())
            found[plain] = T.look_material(name, M.MATERIAL_AUTO)
        self.assertEqual(found, want)

    def test_the_owner_s_choice_wins_and_other_names_are_porcelain(self):
        self.assertEqual(T.look_material("Qiqi \u6f06\u5668", M.MATERIAL_PAPER), M.MATERIAL_PAPER)
        for name in ("My look", "Qiqi two", "", None, 7):
            self.assertEqual(T.look_material(name, M.MATERIAL_AUTO), M.MATERIAL_PORCELAIN)

    def test_mix_and_readable(self):
        self.assertEqual(T.mix("#000000", "#FFFFFF", 0.5), "#808080")
        self.assertEqual(T.mix("#102030", "#FFFFFF", 0.0), "#102030")
        self.assertEqual(T.readable("#000000", "#111111", "#EEEEEE"), "#EEEEEE")
        self.assertEqual(T.readable("#777777", "#787878"), "#000000")


class Reading(Folder):
    def test_missing_files_give_the_defaults(self):
        self.assertEqual(T.read_colors(self.env), dict(M.DEFAULT_COLORS, dark=False))
        self.assertEqual(T.read_look(self.env), {})
        t = T.load(self.env)
        self.assertEqual((t.material, t.depth, t.tilt, t.motion, t.speed, t.quality, t.always_light, t.backdrop,
                          t.clock_24h, t.dark),
                         ("porcelain", "deep", True, True, 1.0, "balanced", False, "wallpaper", True, False))

    def test_values_are_read(self):
        self.write(M.look_colors_path(self.env), {"canvas": "#F2EEE3", "text": "#1b1b1b", "danger": "red",
                                                  "dark": False})
        self.write(M.look_path(self.env), {
            "name": "Ink Wash", "home": {"depth": "gentle", "tilt": False, "backdrop": "plain"},
            "animations": {"style": "off", "speed": 2}, "performance": {"quality": "light", "lite_desktop": True},
            "bar": {"clock_24h": False}})
        t = T.load(self.env)
        self.assertEqual((t.colors["canvas"], t.colors["text"], t.colors["danger"]),
                         ("#F2EEE3", "#1B1B1B", M.DEFAULT_COLORS["danger"]))
        self.assertEqual((t.dark, t.material, t.depth, t.tilt, t.motion, t.speed, t.quality, t.always_light,
                          t.backdrop, t.clock_24h),
                         (False, "paper", "gentle", False, False, 2.0, "light", True, "plain", False))
        self.assertNotIn("dark", t.colors)

    def test_the_text_size_makes_the_words_larger(self):
        sizes = []
        for look in ({}, {"fonts": {"size": 11}}, {"fonts": {"size": 14}}, {"fonts": "large"}):
            m = L.metrics(1366, 768, text=T.text_factor(look))
            css = T.css(T.make(M.DEFAULT_COLORS, look), m)
            sizes.append(sum(int(n) for n in re.findall(r"font-size: (\d+)px", css)))
        self.assertEqual((sizes[0], sizes[0]), (sizes[1], sizes[3]))
        self.assertGreater(sizes[2], sizes[0])

    def test_every_word_of_the_menu_follows_the_text_size(self):
        """Not only the sum: each rule with a size of its own grows with the look's text size."""
        def sizes(look):
            css = T.css(T.make(M.DEFAULT_COLORS, look), L.metrics(1920, 1080, text=T.text_factor(look)))
            return {rule: int(px) for rule, px in re.findall(r"(?m)^([^{}\n]+) \{[^}]*?font-size: (\d+)px", css)}
        plain, large = sizes({}), sizes({"fonts": {"size": 14}})
        self.assertEqual(T.text_factor({"fonts": {"size": 14}}), 14.0 / L.DEFAULT_TEXT_PT)
        self.assertEqual(set(plain), set(large))
        self.assertGreater(len(plain), 5)
        for rule, px in plain.items():
            self.assertAlmostEqual(large[rule], px * T.text_factor({"fonts": {"size": 14}}), delta=1.0, msg=rule)

    def test_running_and_new_have_two_shapes(self):
        css = T.css(T.make(M.DEFAULT_COLORS, {}), L.metrics(1920, 1080))
        self.assertNotIn("inset", re.search(r"\.yt-dot\.running \{([^}]*)\}", css).group(1))
        ring = re.search(r"\.yt-dot\.new \{([^}]*)\}", css).group(1)
        self.assertIn("inset 0 0 0", ring)                    # a ring in the colour, empty in the middle
        self.assertIn("background: @yt_plate;", ring)

    def test_bad_values_are_the_defaults(self):
        self.write(M.look_path(self.env), {
            "name": 7, "home": {"depth": "deeper", "tilt": "yes"}, "bar": [],
            "animations": {"speed": float("inf")}, "performance": {"quality": "best", "lite_desktop": 1}})
        t = T.load(self.env)
        self.assertEqual((t.depth, t.tilt, t.speed, t.quality, t.always_light, t.clock_24h),
                         ("deep", True, 1.0, "balanced", False, True))
        for bad in (b"[]", b"{", b"\xff\xfe", b"[" * 100000, b" " * (M.MAX_SMALL_FILE_BYTES + 1)):
            self.write(M.look_path(self.env), bad)
            self.assertEqual(T.read_look(self.env), {})

    def test_speed_stays_in_range_and_dark_is_worked_out(self):
        self.assertEqual(T.make({}, {"animations": {"speed": 100}}).speed, 4.0)
        self.assertEqual(T.make({}, {"animations": {"speed": 0.001}}).speed, 0.25)
        self.assertFalse(T.make({}, {"animations": {"reduce_motion": True}}).motion)
        self.write(M.look_colors_path(self.env), {"canvas": "#FFFFFF", "text": "#000000"})
        self.assertFalse(T.read_colors(self.env)["dark"])


class StyleSheet(unittest.TestCase):
    def sheets(self):
        for name, look in presets().items():
            for material in M.MATERIALS[1:]:
                theme = T.make(preset_colors(look), dict(look, home={"material": material}))
                for size in SIZES:
                    yield (name, material, size), T.css(theme, L.metrics(*size))

    def test_every_class_and_state_is_there(self):
        for where, css in self.sheets():
            for cls in CLASSES:
                self.assertRegex(css, r"\.%s\b" % cls, where)
            for state in STATES:
                self.assertIn(state, css, where)

    def test_solid_and_still(self):
        for where, css in self.sheets():
            for word in ("rgba", "hsla", "alpha(", "opacity", "transparent", "blur", "gradient", "url(", "@keyframes"):
                self.assertNotIn(word, css, where)
            self.assertEqual(set(re.findall(r"(?:transition|animation):\s*([^;]+);", css)), {"none"}, where)
            for color in re.findall(r"#[0-9A-Za-z]+", css):
                self.assertRegex(color, r"^#[0-9A-F]{6}\Z", where)
            # a shadow in the sheet is a hard edge: its blur is 0
            for part in re.findall(r"box-shadow: ([^;]+);", css):
                for shadow in part.split(", "):
                    if shadow != "none":
                        self.assertEqual(shadow.replace("inset ", "").split()[2], "0", (where, shadow))

    def test_the_result_in_use_has_a_line_outside_its_rim(self):
        for where, css in self.sheets():
            rule = re.search(r"\.yt-result\.lifted \{ box-shadow: ([^;]+);", css).group(1)
            self.assertRegex(rule, r"(^|, )0 0 0 [2-9]px @yt_primary", where)

    def test_the_surfaces_have_a_colour(self):
        _where, css = next(self.sheets())
        for cls in ("yt-window", "yt-plate", "yt-sheet", "yt-card", "yt-toast", "yt-button", "yt-result", "yt-seal"):
            self.assertRegex(css, r"(?m)^\.%s \{[^}]*background: (@yt_|#)" % cls)

    def test_the_tooltip_is_solid(self):
        """It is a window of its own, which the toolkit's theme paints see-through."""
        for where, css in self.sheets():
            rule = re.search(r"(?m)^tooltip, tooltip\.background \{([^}]*)\}", css)
            self.assertIsNotNone(rule, where)
            self.assertIn("background: @yt_overlay;", rule.group(1))
            self.assertRegex(css, r"(?m)^tooltip \* \{ background: none; color: #[0-9A-F]{6};")

    def test_no_text_under_14_px(self):
        for where, css in self.sheets():
            for size in re.findall(r"font-size: (\d+)px", css):
                self.assertGreaterEqual(int(size), M.MIN_TEXT_PX, where)

    def test_braces_and_colour_names_match(self):
        for where, css in self.sheets():
            self.assertEqual(css.count("{"), css.count("}"), where)
            defined = set(re.findall(r"@define-color (\w+)", css))
            self.assertEqual(defined, {"yt_" + r for r in M.COLOR_ROLES}
                             | {"yt_plate", "yt_plate_edge", "yt_rim", "yt_plate_text"})
            self.assertLessEqual(set(re.findall(r"@(yt_\w+)", css)), defined, where)

    def test_only_neon_has_bright_corners(self):
        for (name, material, _size), css in self.sheets():
            self.assertEqual("border-top-left-radius" in css, material == M.MATERIAL_NEON, (name, material))


class Backdrop(Folder):
    def setUp(self):
        Folder.setUp(self)
        self.picture = self.write(os.path.join(self.home, "wall.png"), b"a picture")
        self.look = {"wallpaper": {"kind": "image", "file": self.picture, "fit": "cover"}}
        self.theme = T.make(M.DEFAULT_COLORS, self.look)
        self.drawn = []

    def draw(self, source, path, w, h, canvas, wash, fit):
        self.drawn.append((source, w, h, canvas, wash, fit))
        with open(path, "wb") as fh:
            fh.write(b"png")

    def test_it_is_made_once(self):
        a = T.ensure_backdrop(self.theme, self.look, 1920, 1080, self.env, self.draw)
        self.assertEqual(a, T.backdrop_path(self.theme, self.look, 1920, 1080, self.env))
        self.assertEqual(os.path.dirname(a), M.backdrop_dir(self.env))
        self.assertEqual(T.ensure_backdrop(self.theme, self.look, 1920, 1080, self.env, self.draw), a)
        self.assertEqual(self.drawn, [(self.picture, 1920, 1080, "#F3F8FD", 0.45, "cover")])

    def test_size_colour_fit_and_a_changed_picture_give_another_file(self):
        one = T.backdrop_path(self.theme, self.look, 1920, 1080, self.env)
        others = {one, T.backdrop_path(self.theme, self.look, 1280, 800, self.env)}
        dark = T.make(dict(M.DEFAULT_COLORS, canvas="#000000"), self.look)
        others.add(T.backdrop_path(dark, self.look, 1920, 1080, self.env))
        contain = {"wallpaper": dict(self.look["wallpaper"], fit="contain")}
        others.add(T.backdrop_path(self.theme, contain, 1920, 1080, self.env))
        os.utime(self.picture, (1, 1))
        others.add(T.backdrop_path(self.theme, self.look, 1920, 1080, self.env))
        self.assertEqual(len(others), 5)

    def test_when_the_colour_alone_is_used(self):
        plain = T.make(M.DEFAULT_COLORS, dict(self.look, home={"backdrop": "plain"}))
        self.assertIsNone(T.ensure_backdrop(plain, self.look, 1920, 1080, self.env, self.draw))
        for wallpaper in ({"kind": "color"}, {"kind": "image", "file": "/nowhere/a.png"},
                          {"kind": "image", "file": "wall.png"}, {"kind": "image", "file": self.home},
                          {"kind": "image", "file": 7}, {"kind": "shader", "shader": "moon-tide"},
                          {"kind": "video", "file": self.picture}):
            self.assertIsNone(T.ensure_backdrop(self.theme, {"wallpaper": wallpaper}, 1920, 1080, self.env, self.draw),
                              wallpaper)
        self.assertEqual(self.drawn, [])

    def test_a_moving_wallpaper_uses_its_saved_frame(self):
        wallpaper = {"kind": "shader", "shader": "moon-tide", "shader_file": ""}
        frame = self.write(M.desk_frame_path(wallpaper, self.env), b"a frame")
        self.assertEqual(T.wallpaper_source({"wallpaper": wallpaper}, self.env), frame)

    def test_a_failed_drawing_leaves_nothing_behind(self):
        def broken(*_args):
            raise ValueError("no")
        self.assertIsNone(T.ensure_backdrop(self.theme, self.look, 1920, 1080, self.env, broken))
        self.assertEqual(os.listdir(M.backdrop_dir(self.env)), [])

    def test_eight_are_kept_and_foreign_files_stay(self):
        folder = M.backdrop_dir(self.env)
        self.write(os.path.join(folder, "notes.txt"), b"x")
        self.write(os.path.join(folder, ".backdrop-old.tmp"), b"x")
        for i in range(12):
            p = self.write(os.path.join(folder, "%064x.png" % i), b"x")
            os.utime(p, (i + 1, i + 1))
        made = T.ensure_backdrop(self.theme, self.look, 1920, 1080, self.env, self.draw)
        names = os.listdir(folder)
        self.assertIn(os.path.basename(made), names)
        self.assertIn("notes.txt", names)
        self.assertNotIn(".backdrop-old.tmp", names)
        self.assertEqual(len([n for n in names if n.endswith(".png")]), M.MAX_BACKDROPS)

    def test_how_a_picture_is_laid_on_the_screen(self):
        self.assertEqual(T.fit_box(3840, 2160, 1920, 1080, "cover"), (0, 0, 1920, 1080))
        self.assertEqual(T.fit_box(1000, 1000, 1920, 1080, "cover"), (0, -420, 1920, 1920))
        self.assertEqual(T.fit_box(1000, 1000, 1920, 1080, "contain"), (420, 0, 1080, 1080))
        for src in ((1333, 777), (4096, 1717), (801, 1601)):
            x, y, w, h = T.fit_box(src[0], src[1], 1366, 768, "cover")
            self.assertTrue(x <= 0 and y <= 0 and x + w >= 1366 and y + h >= 768, src)
        with self.assertRaises(ValueError):
            T.fit_box(0, 10, 10, 10, "cover")


class Imports(unittest.TestCase):
    def test_no_toolkit_is_loaded(self):
        self.assertNotIn("gi", sys.modules)
        self.assertNotIn("cairo", sys.modules)


if __name__ == "__main__":
    unittest.main()
