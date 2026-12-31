"""Window rules for Yutu's own app windows in hyprland.lua (Full Moon desktop).

Moon Mirror was tiled into half the screen, cutting off its heading and look cards (build #12
click test, picture 43). Moon Mirror and Game Stores now float, centred, at a size that fits.
Build #13: Game Stores was 85 % of the screen tall (680 px on 1280 x 800), more than the free space
between the top bar and the dock, so its title and close X sat under the bar (picture 15). Every
floating Yutu or Askaroo window size must now fit in that free space on every screen below.
No Lua interpreter on the Mac, so the rules are read as text and their size expressions are
evaluated here with the same variables the Hyprland 0.57 wiki gives (monitor_w, monitor_h).

Run: python3 -m unittest discover -s desktop/full-moon/tests
"""

import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
FULL_MOON = os.path.dirname(HERE)
YUTU = os.path.dirname(os.path.dirname(FULL_MOON))
HYPRLAND = os.path.join(FULL_MOON, "skel", ".config", "hypr", "hyprland.lua")
MOON_MIRROR_APP = os.path.join(YUTU, "desktop", "moon-mirror", "lib", "moonmirror")
GAME_STORES = os.path.join(YUTU, "tea", "bin", "yutu-stores")
ASKAROO_SRC = os.path.join(YUTU, "askaroo", "src", "askaroo")
ASKAROO_PACKAGING = os.path.join(YUTU, "askaroo", "packaging")

# Screens the rules must suit: the test VM, the Omen laptop, a big desktop monitor.
SCREENS = [(1280, 800), (1920, 1080), (2560, 1440)]

# What the bar and the dock keep for themselves (measured in the build #13 VM at 1280 x 800: the bar's
# exclusive zone ends at y 48, the dock's starts at y 708) plus Hyprland's 14 px outer gap on each side.
BAR, DOCK, GAP = 48, 92, 14


def window_rules(text):
    """Each hl.window_rule({...}) block as a dict of its top-level fields (raw Lua text values)."""
    rules = []
    for m in re.finditer(r"hl\.window_rule\(\{", text):
        depth, i = 1, m.end()
        while depth:
            depth += {"{": 1, "}": -1}.get(text[i], 0)
            i += 1
        # Lua comments out first: a comma inside one ("-- game, camera and marker...") is not a field break.
        body = re.sub(r"--[^\n]*", "", text[m.end():i - 1])
        fields, depth, start = {}, 0, 0
        for j, ch in enumerate(body + ","):
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
            elif ch == "," and depth == 0:
                part = body[start:j].strip()
                start = j + 1
                if "=" in part:
                    k, v = part.split("=", 1)
                    fields[k.strip()] = v.strip()
        rules.append(fields)
    return rules


def lua_string(value):
    m = re.fullmatch(r'"((?:[^"\\]|\\.)*)"', value.strip())
    if not m:
        raise ValueError("not a Lua string: %r" % value)
    return m.group(1).replace("\\\\", "\\")


def size_parts(value):
    """`{ a, b }` (numbers or expression strings) -> [a, b] as text, as the wiki allows."""
    m = re.fullmatch(r"\{\s*(.*?)\s*\}", value.strip(), re.S)
    if not m:
        raise ValueError("size must be a two-item table: %r" % value)
    parts = [p.strip() for p in m.group(1).split(",") if p.strip()]
    out = []
    for p in parts:
        out.append(lua_string(p) if p.startswith('"') else p)
    return out


def evaluate(expr, monitor_w, monitor_h):
    if not re.fullmatch(r"[0-9.*/+\-() a-z_]+", expr):
        raise ValueError("unexpected characters in %r" % expr)
    names = set(re.findall(r"[a-z_]+", expr))
    if not names <= {"monitor_w", "monitor_h"}:
        raise ValueError("unknown variable in %r" % expr)
    return eval(expr, {"__builtins__": {}}, {"monitor_w": monitor_w, "monitor_h": monitor_h})


def app_ids(path):
    ids = []
    files = [path] if os.path.isfile(path) else [os.path.join(path, f) for f in os.listdir(path)
                                                if f.endswith(".py")]
    for f in files:
        with open(f, encoding="utf-8") as fh:
            ids += re.findall(r'application_id="([^"]+)"', fh.read())
    return ids


class WindowRules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(HYPRLAND, encoding="utf-8") as fh:
            cls.text = fh.read()
        cls.rules = {lua_string(r["name"]): r for r in window_rules(cls.text) if "name" in r}

    def matching(self, app_id):
        """Names of the rules whose class pattern matches app_id, in file order (later ones win a field)."""
        hits = []
        for name, r in self.rules.items():
            m = re.search(r"class\s*=\s*(\"(?:[^\"\\]|\\.)*\")", r.get("match", ""))
            if m and re.search(lua_string(m.group(1)), app_id):
                hits.append(name)
        return hits

    def rule_for(self, app_id):
        """The one float rule for app_id, with the size any later size-only rule gives it."""
        hits = [n for n in self.matching(app_id) if self.rules[n].get("float") == "true"]
        self.assertEqual(len(hits), 1, "%s: expected one float rule, got %s" % (app_id, hits))
        merged = dict(self.rules[hits[0]])
        for n in self.matching(app_id):
            if "size" in self.rules[n]:
                merged["size"] = self.rules[n]["size"]
        return merged

    def fits_between_bar_and_dock(self, label, w, h, mw, mh):
        # Centred in the free space, a window this size keeps its title below the bar and its foot above the dock.
        self.assertLessEqual(h, mh - BAR - DOCK - 2 * GAP, (label, mw, mh, h))
        # A dock moved to a side takes its width there instead.
        self.assertLessEqual(w, mw - DOCK - 2 * GAP, (label, mw, mh, w))

    def check_floats_centred_and_fits(self, app_id, min_w, min_h):
        r = self.rule_for(app_id)
        self.assertEqual(r.get("center"), "true")
        w_expr, h_expr = size_parts(r["size"])
        for e in (w_expr, h_expr):
            self.assertNotIn(" ", e, "the wiki: expressions inside a size must not contain spaces")
        for mw, mh in SCREENS:
            w, h = evaluate(w_expr, mw, mh), evaluate(h_expr, mw, mh)
            self.fits_between_bar_and_dock(app_id, w, h, mw, mh)
            self.assertGreaterEqual(w, min_w, (app_id, mw, mh))
            self.assertGreaterEqual(h, min_h, (app_id, mw, mh))

    def test_moon_mirror_floats_big_enough_for_its_pages(self):
        self.assertIn("org.yutu.MoonMirror", app_ids(MOON_MIRROR_APP))
        self.check_floats_centred_and_fits("org.yutu.MoonMirror", 1000, 600)

    def test_moon_mirror_rule_leaves_its_helper_surfaces_alone(self):
        r = self.rule_for("org.yutu.MoonMirror")
        pattern = lua_string(re.search(r"class\s*=\s*(\"[^\"]*\")", r["match"]).group(1))
        for other in app_ids(MOON_MIRROR_APP):
            if other != "org.yutu.MoonMirror":
                self.assertIsNone(re.search(pattern, other), other)

    def test_game_stores_floats_as_a_card(self):
        self.assertIn("org.yutu.GameStores", app_ids(GAME_STORES))
        self.check_floats_centred_and_fits("org.yutu.GameStores", 560, 600)

    def test_game_stores_title_is_below_the_bar_on_the_test_vm(self):
        # The exact build #13 case: 1280 x 800, bar to y 48, dock from y 708.
        r = self.rule_for("org.yutu.GameStores")
        h = evaluate(size_parts(r["size"])[1], 1280, 800)
        top = BAR + (800 - BAR - DOCK - h) / 2
        self.assertGreaterEqual(top, BAR + GAP)
        self.assertLessEqual(top + h, 800 - DOCK - GAP)

    def test_every_size_in_the_file_fits_between_bar_and_dock(self):
        for name, r in self.rules.items():
            if "size" not in r:
                continue
            w_expr, h_expr = size_parts(r["size"])
            for mw, mh in SCREENS:
                self.fits_between_bar_and_dock(name, evaluate(w_expr, mw, mh), evaluate(h_expr, mw, mh), mw, mh)

    # --- Askaroo's windows --------------------------------------------------------------------------------

    def askaroo_ids(self):
        ids = set()
        for root, _dirs, files in os.walk(ASKAROO_SRC):
            for f in files:
                if f.endswith(".py"):
                    with open(os.path.join(root, f), encoding="utf-8") as fh:
                        ids |= set(re.findall(r'(?:APP_ID = |application_id=)"(org\.yutu\.[Aa]skaroo\.[\w.]+)"',
                                              fh.read()))
        for f in os.listdir(ASKAROO_PACKAGING):
            if f.endswith(".desktop"):
                with open(os.path.join(ASKAROO_PACKAGING, f), encoding="utf-8") as fh:
                    ids |= set(re.findall(r"^StartupWMClass=(org\.yutu\.[Aa]skaroo\.\S+)$", fh.read(), re.M))
        return ids

    @unittest.skipUnless(os.path.isdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "askaroo")),
                         "needs the separate askaroo folder, which is not in the public copy")
    def test_askaroo_welcome_floats_centred(self):
        with open(os.path.join(ASKAROO_PACKAGING, "org.yutu.Askaroo.welcome.desktop"), encoding="utf-8") as fh:
            klass = re.search(r"^StartupWMClass=(\S+)$", fh.read(), re.M).group(1)
        self.assertEqual(klass, "org.yutu.Askaroo.welcome")
        r = self.rule_for(klass)
        self.assertEqual(r.get("center"), "true")
        # Its own size (560 x 480 at standard text) fits the free space on the smallest screen.
        with open(os.path.join(ASKAROO_SRC, "ui", "windows", "gtk_windows.py"), encoding="utf-8") as fh:
            text = fh.read()
        m = re.search(r'NAME = "welcome"\s*\n\s*WIDTH, HEIGHT = (\d+), (\d+)', text)
        self.assertIsNotNone(m)
        self.fits_between_bar_and_dock(klass, int(m.group(1)), int(m.group(2)), 1280, 800)

    @unittest.skipUnless(os.path.isdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "askaroo")),
                         "needs the separate askaroo folder, which is not in the public copy")
    def test_every_askaroo_window_floats_centred(self):
        ids = self.askaroo_ids()
        self.assertIn("org.yutu.Askaroo.welcome", ids)
        for app_id in sorted(ids):
            self.assertEqual(self.rule_for(app_id).get("center"), "true", app_id)

    @unittest.skipUnless(os.path.isdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "askaroo")),
                         "needs the separate askaroo folder, which is not in the public copy")
    def test_askaroo_big_editors_get_a_size_that_fits(self):
        ids = self.askaroo_ids()
        for app_id in ("org.yutu.Askaroo.Create", "org.yutu.askaroo.Marker"):
            self.assertIn(app_id, ids)
            self.assertIn("askaroo-big-windows-size", self.matching(app_id))
            self.check_floats_centred_and_fits(app_id, 1000, 600)
        # The small windows keep the size they ask for.
        for app_id in ids - {"org.yutu.Askaroo.Create", "org.yutu.askaroo.Marker"}:
            self.assertNotIn("askaroo-big-windows-size", self.matching(app_id), app_id)

    def test_size_only_rules_do_not_float_again(self):
        # One float rule per window; a size-only rule adds no second float, centre or tile.
        r = self.rules["askaroo-big-windows-size"]
        for key in ("float", "tile", "center"):
            self.assertNotIn(key, r)

    def test_rules_come_before_the_moon_mirror_look(self):
        # The look file is loaded last so it can win; these defaults belong above it.
        look = self.text.index("hypr/yutu-look.lua\")")
        for name in ("yutu-moonmirror-float", "yutu-gamestores-float", "askaroo-windows-float",
                     "askaroo-big-windows-size"):
            self.assertLess(self.text.index('"%s"' % name), look)

    # --- keys ---------------------------------------------------------------------------------------------

    def binds(self):
        code = "\n".join(line for line in self.text.splitlines() if not line.lstrip().startswith("--"))
        return re.findall(r"^\s*hl\.bind\((.*)$", code, re.M)

    def test_no_key_leads_to_a_refusal(self):
        # Askaroo cannot understand speech yet, so no key may ask him to listen. His other key stays.
        self.assertGreater(len(self.binds()), 20)
        for b in self.binds():
            self.assertNotIn(":listen", b)
            self.assertNotIn('" + M"', b)
        self.assertEqual(len([b for b in self.binds() if "org.yutu.Askaroo:show" in b]), 1)

    def test_one_app_list_on_the_keys(self):
        # The plain list follows other rules than the app grid. It stays as the grid's own fallback, without a key.
        for b in self.binds():
            self.assertNotIn("fuzzel", b)
            self.assertNotIn("SHIFT + D", b)
        self.assertEqual(len([b for b in self.binds() if "spawn(menu)" in b]), 1)

    def test_rule_names_are_unique(self):
        names = re.findall(r'name\s*=\s*"([^"]+)"', self.text)
        self.assertEqual(len(names), len(set(names)))


if __name__ == "__main__":
    unittest.main()
