"""The settings window's pages, rows, words, quick choices and search (settings_spec.py): plain data, no GTK.
Run: cd desktop/moon-mirror && python3 -m unittest discover -s tests"""

import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
SHARE = os.path.abspath(os.path.join(HERE, "..", "share"))

from moonmirror import app as APP  # noqa: E402
from moonmirror import apply as A  # noqa: E402
from moonmirror import cli  # noqa: E402
from moonmirror import desk as DK  # noqa: E402
from moonmirror import look as L  # noqa: E402
from moonmirror import render as R  # noqa: E402
from moonmirror import screenfx as SFX  # noqa: E402
from moonmirror import settings_spec as S  # noqa: E402
from moonmirror import tokens as T  # noqa: E402

# Which controls may show which kind of key (look.kind_of).
FITS = {
    "switch": {"switch"}, "segmented": {"choice"}, "dropdown": {"choice"}, "slider": {"number"},
    "spin": {"number"}, "color": {"color"}, "colors": {"colors"}, "file": {"file"}, "modules": {"modules"},
    "multi": {"widgets", "drops"}, "text": {"text"}, "list": {"list"}, "font": {"text"}, "theme": {"text"},
    "key": {"text"}, "camera": {"text"},
}
ASKAROO_WORDS = os.path.join(HERE, "..", "..", "..", "askaroo", "generated", "data", "strings", "en.json")


def look_with(**changes):
    """A default look with changes given as section__name=value."""
    look = L.defaults()
    for name, value in changes.items():
        key = name.replace("__", ".")
        assert key in S.UPCOMING or L.check_value(key, value), (key, value)
        L.set_key(look, key, value)
    return look


def all_rows():
    for p in S.PAGES:
        for g in p.groups:
            for r in g.rows + g.more:
                yield p, g, r


class EveryKeyIsReachable(unittest.TestCase):
    """Walks look.SCHEMA: every key has a row on exactly one page, or sits in HIDDEN with a reason."""

    def test_every_schema_key_has_one_row_or_a_reason(self):
        seen = {}
        for p, g, r in all_rows():
            if r.echo:
                continue                    # a second door; see test_an_echo_has_its_own_row_elsewhere
            self.assertNotIn(r.key, seen, "%s is on %s and %s" % (r.key, seen.get(r.key), p.id))
            seen[r.key] = p.id
        for key in L.SCHEMA:
            if key in S.HIDDEN:
                self.assertTrue(S.HIDDEN[key].strip(), "%s is hidden without a reason" % key)
                self.assertNotIn(key, seen, "%s is hidden and shown" % key)
            else:
                self.assertIn(key, seen, "%s has no row in settings_spec.PAGES" % key)
        self.assertEqual(S.unplaced(), [])

    def test_an_echo_has_its_own_row_elsewhere(self):
        echoes = [(p.id, r.key) for p, _g, r in all_rows() if r.echo]
        self.assertEqual(echoes, [("wallpaper", "colors.background")])
        for pid, key in echoes:
            self.assertNotEqual(S.find_row(key)[0], pid)
            self.assertFalse(S.find_row(key)[2].echo)
            self.assertNotIn(key, S.keys_for(pid))

    def test_rows_only_for_real_or_announced_keys(self):
        for _p, _g, r in all_rows():
            self.assertTrue(r.key in L.SCHEMA or r.key in S.UPCOMING, r.key)
        for key, why in S.UPCOMING.items():
            self.assertTrue(why.strip())
        for key in S.HIDDEN:
            self.assertIn(key, L.SCHEMA)

    def test_rows_for_missing_keys_are_left_out(self):
        for pid in S.PAGE_IDS:
            for r in S.rows_of(pid):
                self.assertIn(r.key, L.SCHEMA, r.key)

    def test_a_new_schema_key_still_shows_under_advanced(self):
        schema = dict(L.SCHEMA)
        schema["new.thing"] = (True, lambda v: isinstance(v, bool), "A new thing")
        self.assertEqual(S.unplaced(schema), ["new.thing"])
        adv = S.page("advanced", schema)
        other = [g for g in adv.groups if g.id == S.OTHER_GROUP]
        self.assertEqual(len(other), 1)
        self.assertEqual([r.key for r in other[0].rows], ["new.thing"])
        self.assertTrue(other[0].collapsed)
        self.assertEqual(S.find_row("new.thing", schema)[:2], ("advanced", S.OTHER_GROUP))
        self.assertIn("new.thing", [h.key for h in S.search("new thing", schema=schema)])

    def test_controls_fit_their_keys(self):
        for _p, _g, r in all_rows():
            if r.key not in L.SCHEMA:
                continue
            control = S.control_for(r.key, r)
            self.assertIn(control, FITS, r.key)
            if control == "dropdown" and L.kind_of(r.key) == "number":
                self.assertTrue(r.options, r.key)                    # a list over a number names its values
                for value in r.options:
                    self.assertTrue(L.check_value(r.key, value), (r.key, value))
                continue
            self.assertIn(L.kind_of(r.key), FITS[control], "%s cannot be a %s" % (r.key, control))
            self.assertIsNone(r.options, r.key)
            if control == "segmented":
                self.assertLessEqual(len(L.SCHEMA[r.key][1].options), 4, r.key)
            if control in ("slider", "spin"):
                lo, hi, _ = L.SCHEMA[r.key][1].range
                for mark, _text in r.marks:
                    self.assertTrue(lo <= mark <= hi, (r.key, mark))
            if r.unit == "%":
                self.assertEqual(r.scale, 100, r.key)
                self.assertLessEqual(L.SCHEMA[r.key][1].range[1], 3.0, r.key)

    def test_requires_point_at_real_values(self):
        for _p, _g, r in all_rows():
            if not r.requires:
                continue
            other, allowed = r.requires
            self.assertIn(other, L.SCHEMA, r.key)
            self.assertTrue(allowed, r.key)
            for v in allowed:
                self.assertTrue(L.check_value(other, v), (r.key, other, v))

    def test_is_active(self):
        look = L.defaults()
        lock = S.find_row("privacy.lock_seconds")[2]
        self.assertFalse(S.is_active(lock, look))
        look["privacy"]["lock_when_away"] = True
        self.assertTrue(S.is_active(lock, look))
        glow = S.find_row("bar.glow")[2]
        self.assertFalse(S.is_active(glow, look))           # the default bar style has no glow
        look["bar"]["style"] = "neon"
        self.assertTrue(S.is_active(glow, look))
        self.assertTrue(S.is_active(S.find_row("bar.enabled")[2], look))
        self.assertFalse(S.is_active(S.find_row("windows.blur")[2], look_with(performance__lite_desktop=True)))

    def test_every_choice_has_words(self):
        for key in L.SCHEMA:
            if L.kind_of(key) != "choice":
                continue
            for option in L.SCHEMA[key][1].options:
                self.assertIn(option, S.OPTION_LABELS.get(key, {}), "%s=%s has no label" % (key, option))
        for name in L.BAR_MODULES + L.WIDGETS + L.DROPPABLE:
            self.assertIn(name, S.ITEM_LABELS, name)


class Layout(unittest.TestCase):
    def test_groups_stay_short(self):
        # DESIGN 4: at most 8 rows in a group; more go under "More options".
        for p, g, _r in all_rows():
            self.assertLessEqual(len(g.rows), 8, "%s/%s" % (p.id, g.id))

    def test_the_words_follow_the_writing_rules(self):
        self.assertEqual(S.copy_problems(), [])

    def test_no_product_name_in_the_window(self):
        for p, g, r in all_rows():
            for text in (p.title, p.subtitle, g.title, g.description, r.label, r.hint):
                self.assertNotIn("Moon Mirror", text or "")
        self.assertEqual(S.APP_TITLE, "Appearance")

    def test_six_overview_cards(self):
        self.assertEqual([c.id for c in S.CARDS], ["look", "wallpaper", "desktop", "effects", "privacy", "home"])
        specials = {"looks-strip", "accent", "pick-wallpaper", "screen-mix", "gaze-hint", "panic-hint",
                    "link-tiles", "layout"}
        for c in S.CARDS:
            self.assertIn(c.page, S.PAGE_IDS)
            self.assertLessEqual(len(c.controls), 5, c.id)
            for _label, pid in c.links:
                self.assertIn(pid, S.PAGE_IDS)
            for kind, name in c.controls:
                if kind == "key":
                    self.assertIn(name, L.SCHEMA)
                    self.assertIsNotNone(S.find_row(name))
                elif kind == "macro":
                    self.assertIn(name, S.MACROS)
                else:
                    self.assertIn(name, specials)
        keys = {name for c in S.CARDS for kind, name in c.controls if kind == "key"}
        for must in ("appearance.mode", "wallpaper.animate", "gaze.enabled", "bar.position", "dock.enabled",
                     "performance.quality", "pointer.trail", "privacy.enabled", "home.start_in", "home.material"):
            self.assertIn(must, keys)

    def test_capitals_inside_a_label_are_found(self):
        with mock.patch.dict(S.OPTION_LABELS["wallpaper.shader"], {"gaze-lion": "Gaze Lion"}):
            self.assertEqual(S.copy_problems(), [("wallpaper.shader=gaze-lion", "Gaze Lion", "capitals inside")])
        with mock.patch.dict(S.FULL_LABELS, {"bar.position": "Bar Position"}):
            self.assertEqual(S.copy_problems(), [("bar.position", "Bar Position", "capitals inside")])

    def test_common_colour_and_text_settings_come_first(self):
        # Light or dark, Accent, Text (its size first), Pointer; the other colours are under More options.
        page = S.page("colors")
        self.assertEqual([g.id for g in page.groups], ["mode", "palette", "text", "pointer"])
        self.assertEqual([r.key for g in page.groups for r in g.rows][:3],
                         ["appearance.mode", "colors.accent", "fonts.size"])
        self.assertEqual({r.key for r in page.groups[1].more},
                         {k for k in L.SCHEMA if k.startswith("colors.")} - {"colors.accent"})

    def test_the_looks_page_has_tiles_only(self):
        self.assertEqual(S.page("looks").groups, ())             # the save dialog asks for the name
        self.assertIsNone(S.find_row("name"))
        self.assertEqual([g[1] for g in S.LOOK_GROUPS], ["Your looks", "Ready-made looks"])

    def test_the_dock_group_is_yutus_dock(self):
        dock = next(g for g in S.page("bar").groups if g.id == "dock")
        self.assertEqual([r.key for r in dock.rows + dock.more], ["dock.enabled", "dock.icon_size"])
        self.assertEqual(dock.description, "Right-click an app in the dock to keep or remove it.")
        self.assertTrue({"dock.position", "dock.pinned"} <= set(S.HIDDEN))

    def test_the_bar_says_what_is_always_there(self):
        self.assertEqual(S.ALWAYS_SHOWN, R.ALWAYS_RIGHT)
        self.assertLessEqual({"bluetooth", "notify", "session"}, set(S.ALWAYS_SHOWN))
        note = next(g for g in S.page("bar").groups if g.id == "items").description
        for item in S.ALWAYS_SHOWN + ("backlight",):
            self.assertIn(S.item_label(item), note)
        self.assertIn("camera eye always shows while the camera is on", note)
        self.assertIn("On a laptop, Brightness comes with Battery.", note)
        self.assertIn("Window title does not show on a bar at the left or right.", note)
        # The note against the bar that is drawn, on a screen with a backlight, with and without Battery.
        for battery in (True, False):
            look = L.defaults()
            for side in ("left", "center", "right"):
                look["bar"][side] = [m for m in look["bar"][side] if m not in S.ALWAYS_SHOWN + ("battery", "backlight")]
            if battery:
                look["bar"]["left"].append("battery")
            with mock.patch.object(R, "BACKLIGHT_FINDER", return_value=True):
                bar = json.loads(R.render(look).files["waybar/config.jsonc"].split("\n", 1)[1])
            bar = bar[0] if isinstance(bar, list) else bar
            for item in S.ALWAYS_SHOWN:
                self.assertIn(R.MODULE_IDS[item], bar, (item, battery))
            self.assertEqual(R.MODULE_IDS["backlight"] in bar, battery)

    def test_the_camera_hints_send_nobody_to_the_dock(self):
        # The dock on the screen has no camera eye, so only the bar helps.
        look = look_with(bar__enabled=False, wallpaper__kind="shader", wallpaper__shader="gaze-dragon",
                         gaze__enabled=True, privacy__enabled=True)
        with mock.patch.dict(os.environ, {"MOONMIRROR_SHARE": SHARE}):
            hints = (APP.gaze_hint(look), APP.privacy_hint(look, menu=False))
        for hint in hints:
            self.assertEqual(hint, "Turn on the bar: the camera only runs while its eye can be shown there.")
        self.assertEqual(S.label_of("bar.height"), "Thickness")          # right for a bar at the side too

    def test_notes_promise_only_what_is_so(self):
        # A look can turn effects on, the list of paused effects is on Advanced, and full power needs the charger.
        for note in (S.EFFECTS_NOTE, S.GAMES_NOTE):
            self.assertIn("listed under Advanced pause", note)
            self.assertNotIn("full speed", note.lower())
        self.assertNotIn("off until", S.EFFECTS_NOTE)
        self.assertEqual(S.find_row("performance.drop")[0], "advanced")
        self.assertEqual(S.option_label("performance.game_phase", "gibbous"), "Full speed")
        self.assertIn("On battery", S.find_row("performance.game_phase")[2].hint)
        still = S.placed()["animations.reduce_motion"][2].hint             # render.effective leaves the wallpaper alone
        self.assertIn("the wallpaper has its own switch", still)

    def test_the_panic_key_row_shows_how_to_type_one(self):
        self.assertIn("Super+Ctrl+0", S.find_row("performance.panic_key")[2].hint)

    def test_the_camera_is_picked_from_a_list(self):
        r = S.find_row("gaze.device")[2]
        self.assertEqual(S.control_for("gaze.device", r), "camera")
        for _p, g, r in all_rows():
            self.assertNotIn("/dev/", (r.hint or "") + g.description, r.key)

    def test_away_time_is_a_list_in_words(self):
        r = S.find_row("privacy.away_seconds")[2]
        self.assertEqual(S.control_for(r.key, r), "dropdown")
        self.assertEqual([S.option_label(r.key, v) for v in S.options_for(r, L.defaults())],
                         ["Never", "10 seconds", "20 seconds", "30 seconds", "1 minute", "5 minutes"])
        saved = look_with(privacy__away_seconds=45)              # set earlier, or on the command line: still shown
        self.assertEqual(S.option_label(r.key, S.options_for(r, saved)[-1]), "45 seconds")

    @unittest.skipUnless(os.path.isdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "askaroo")),
                         "needs the separate askaroo folder, which is not in the public copy")
    def test_askaroos_rows_have_the_words_of_his_menu(self):
        with open(ASKAROO_WORDS, encoding="utf-8") as f:
            words = json.load(f)
        self.assertEqual(S.label_of("askaroo.opacity"), words["opacity"])
        self.assertEqual(S.label_of("askaroo.frame_rate"), words["frameRate"])
        self.assertEqual(S.label_of("askaroo.size"), words["size"])
        self.assertEqual(S.option_label("askaroo.size", "auto"), words["sizeAuto"])
        self.assertEqual(S.option_label("askaroo.frame_rate", "fps60"), "60 fps")

    def test_wallpaper_choices_that_fit_the_file(self):
        kind, fit = S.find_row("wallpaper.kind")[2], S.find_row("wallpaper.fit")[2]
        for name, want in (("/a/sky.png", "image"), ("/a/sky.GIF", "gif"), ("/a/sky.webm", "video"), ("", "image")):
            look = look_with(wallpaper__file=name, wallpaper__kind=want)
            self.assertEqual(S.options_for(kind, look), (want, "color", "shader"), name)
            self.assertEqual(S.options_for(fit, look), ("cover", "contain") + (("tile",) if want == "image" else ()))
        odd = look_with(wallpaper__file="/a/sky.png", wallpaper__kind="video")
        self.assertEqual(S.options_for(kind, odd), ("image", "color", "shader", "video"))       # shown as it is
        tiled = look_with(wallpaper__file="/a/sky.webm", wallpaper__kind="video", wallpaper__fit="tile")
        self.assertEqual(S.options_for(fit, tiled), ("cover", "contain"))

    def test_a_plain_colour_shows_its_colour_row(self):
        r = next(r for r in S.rows_of("wallpaper") if r.key == "colors.background")
        self.assertTrue(S.is_active(r, look_with(wallpaper__kind="color")))
        self.assertFalse(S.is_active(r, L.defaults()))
        lua = R.render(look_with(wallpaper__kind="color", colors__background="#123456")).files["hypr/yutu-look.lua"]
        self.assertIn("background_color = 0xff123456", lua)        # the key that really paints it

    def test_privacy_page_matches_the_notes(self):
        rows = {r.key: r for r in S.rows_of("privacy")}
        self.assertEqual(list(rows), ["privacy.enabled", "privacy.shoulder", "privacy.away_seconds",
                                      "privacy.lock_when_away", "privacy.lock_seconds", "privacy.in_games"])
        self.assertEqual(rows["privacy.enabled"].hint, "Uses the camera; counts faces only, saves nothing.")
        self.assertEqual(rows["privacy.lock_seconds"].requires, ("privacy.lock_when_away", (True,)))
        self.assertIn("Super+Esc", S.PRIVACY_NOTE)
        self.assertIn("lock stays locked", S.PRIVACY_NOTE)

    def test_camera_note_is_true_for_both_features(self):
        self.assertIn("never saved or sent", S.GAZE_PRIVACY)
        self.assertIn("For the wallpaper", S.GAZE_NOTE)        # privacy may use the camera while covered
        self.assertIn("camera", S.PRIVACY_SUBTITLE)

    def test_advanced_groups_are_closed(self):
        for g in S.page("advanced").groups:
            self.assertTrue(g.collapsed, g.id)

    def test_old_section_names_and_keys_for(self):
        self.assertEqual([s[0] for s in S.SECTIONS], list(S.PAGE_IDS))
        for old in ("looks", "colors", "wallpaper", "bar", "dock", "windows", "animations", "effects", "type",
                    "sounds", "widgets", "askaroo", "performance", "privacy", None, "nonsense"):
            self.assertIn(S.page_for_section(old), S.PAGE_IDS + (S.OVERVIEW,), old)
        self.assertEqual(S.page_for_section("displays"), "colors")         # the quick panel's button
        self.assertEqual(S.keys_for("effects")[0], "animations.open_style")
        self.assertEqual(S.keys_for("animations"), ["animations.style", "animations.speed"])
        self.assertEqual(S.keys_for("nonsense"), [])
        every = [k for pid in S.PAGE_IDS for k in S.keys_for(pid)]
        self.assertEqual(sorted(every), sorted(k for k in L.SCHEMA if k not in S.HIDDEN))


class QuickChoices(unittest.TestCase):
    def test_macros_use_allowed_values_and_round_trip(self):
        for name, m in S.MACROS.items():
            self.assertTrue(2 <= len(m.options) <= 4, name)
            for oid, _label, _values in m.options:
                look = L.defaults()
                for key, value in S.macro_changes(name, oid):
                    self.assertTrue(L.check_value(key, value), (name, key, value))
                    L.set_key(look, key, value)
                self.assertEqual(S.macro_choice(look, name), oid)
            with self.assertRaises(KeyError):
                S.macro_changes(name, "nope")

    def test_defaults_match_a_choice(self):
        d = L.defaults()
        self.assertEqual(S.macro_choice(d, "corners"), "round")
        self.assertEqual(S.macro_choice(d, "spacing"), "comfortable")
        self.assertEqual(S.macro_choice(d, "motion"), "calm")
        self.assertEqual(S.macro_choice(d, "see-through"), "off")        # solid bar and windows
        d["windows"]["rounding"] = 17
        self.assertIsNone(S.macro_choice(d, "corners"))      # the look's own value: no button pressed

    def test_accent_swatches_read_on_every_look(self):
        presets = L.list_presets({"HOME": "/nonexistent", "MOONMIRROR_SHARE": SHARE})
        self.assertGreater(len(presets), 5)
        for name, path in presets.items():
            look = L.load(path)
            sw = S.accent_swatches(look)
            self.assertEqual(len(sw), 8, name)
            self.assertEqual(len(set(sw)), 8, name)
            bg = look["colors"]["background"]
            for c in sw:
                self.assertTrue(L.check_value("colors.accent", c), c)
                self.assertGreaterEqual(T.contrast(c, bg) + 1e-6, T.MARK_MIN, (name, c))

    def test_accent_follows_into_the_border(self):
        look = L.defaults()
        old = look["colors"]["accent"]
        self.assertIn(old, look["windows"]["border_colors"])
        changes = dict(S.accent_changes(look, "#3fa77a"))
        self.assertEqual(changes["colors.accent"], "#3FA77A")
        self.assertNotIn(old, changes["windows.border_colors"])
        self.assertIn("#3FA77A", changes["windows.border_colors"])
        look["windows"]["border_colors"] = ["#111111"]
        self.assertEqual(S.accent_changes(look, "#3FA77A"), [("colors.accent", "#3FA77A")])

    def test_screen_mix_names_round_trip(self):
        self.assertEqual(S.current_screen_mix(L.defaults()), "Off")
        for name in SFX.MIXES:
            look = cli.set_screen_mix(L.defaults(), name)
            self.assertEqual(S.current_screen_mix(look), name)
        look = cli.set_screen_mix(L.defaults(), "Tea Light")
        look["screen_fx"]["grain"] = 0.9
        self.assertEqual(S.current_screen_mix(look), "Your own")
        self.assertEqual(S.screen_mix_names()[0], "Off")
        self.assertNotIn(S.OWN_MIX, S.screen_mix_names())
        nothing = look_with(screen_fx__enabled=True)                        # on, but every strength is 0
        self.assertEqual(S.current_screen_mix(nothing), "Off")

    def set_all(self, look, changes):
        for key, value in changes:
            self.assertTrue(L.check_value(key, value), (key, value))
            L.set_key(look, key, value)

    def test_the_sliders_turn_the_screen_effects_on_and_off(self):
        self.assertIsNone(S.find_row("screen_fx.enabled"))                  # the mix button Off is that switch
        look = cli.set_screen_mix(cli.set_screen_mix(L.defaults(), "Neon Night"), "Off")
        self.assertGreater(look["screen_fx"]["scanlines"], 0)               # remembered, but not on the screen
        for key in S.SCREEN_STRENGTHS:
            self.assertEqual(S.shown_value(look, key), 0, key)
            self.assertTrue(S.is_active(S.find_row(key)[2], look), key)
        self.set_all(look, S.screen_changes(look, "screen_fx.grain", 0.2))
        self.assertEqual(SFX.active(look["screen_fx"]), ["grain"])          # only what the person moved
        self.assertEqual(S.current_screen_mix(look), S.OWN_MIX)
        self.assertEqual(S.shown_value(look, "screen_fx.grain"), 0.2)
        self.set_all(look, S.screen_changes(look, "screen_fx.holo", 0.5))
        self.assertEqual(SFX.active(look["screen_fx"]), ["grain", "holo"])
        self.set_all(look, S.screen_changes(look, "screen_fx.grain", 0.0))
        self.assertTrue(look["screen_fx"]["enabled"])
        self.set_all(look, S.screen_changes(look, "screen_fx.holo", 0.0))
        self.assertFalse(look["screen_fx"]["enabled"])
        self.assertEqual(S.current_screen_mix(look), "Off")

    def test_panic_hint(self):
        look = L.defaults()
        self.assertIn("Super+Ctrl+0", S.panic_hint(look))
        look["performance"]["panic_key"] = ""
        self.assertIn("No panic key", S.panic_hint(look))


class Blocked(unittest.TestCase):
    """blocked_by: why a row has no effect now. The first half holds it against render.effective, and the moving
    wallpaper and the widgets against the program that draws them (desk.py)."""

    # key -> (a value that does something, how the effective look says that it does nothing)
    OFF = {
        "windows.blur": (True, False), "windows.shadow": (True, False), "animations.style": ("bouncy", "off"),
        "windows.border_spin": (True, False), "windows.dim_inactive": (0.4, 0.0),
        "windows.active_opacity": (0.8, 1.0), "windows.inactive_opacity": (0.7, 1.0),
        "widgets.show": (["clock", "note"], []), "pointer.trail": ("comet", "off"), "pointer.click": ("ripple", "off"),
        "screen_fx.motion": (True, False),
    }

    def busy(self, **changes):
        """A look in which every row named by blocked_by does something."""
        look = look_with(**dict(dict(wallpaper__kind="shader", wallpaper__animate=True, bar__style="neon",
                                     screen_fx__enabled=True, screen_fx__edge_glow_style="spin"), **changes))
        for key in S.SCREEN_STRENGTHS:
            L.set_key(look, key, 0.5)
        for key, (value, _off) in self.OFF.items():
            L.set_key(look, key, value)
        return look

    def test_nothing_is_blocked_in_a_busy_look(self):
        look = self.busy()
        self.assertEqual({k: S.blocked_by(look, k) for k in L.SCHEMA if S.blocked_by(look, k)}, {})

    def test_light_settings_really_switch_off_what_is_named(self):
        for name, value, words in (("performance__lite_desktop", True, "Always light is on, so "),
                                   ("performance__quality", "light", "Quality is Light, so ")):
            look = self.busy(wallpaper__kind="image", **{name: value})      # no desk process: see the test below
            eff = R.effective(look)
            for key, (_on, off) in self.OFF.items():
                self.assertTrue(S.blocked_by(look, key).startswith(words), (name, key))
                self.assertEqual(L.get_key(eff, key), off, (name, key))
                self.assertFalse(S.is_active(S.find_row(key)[2], look), key)
            self.assertTrue(S.blocked_by(look, "bar.motion").startswith(words))
            self.assertIn("bar_motion", eff["_drops"])
            for key in S.SCREEN_STRENGTHS:
                self.assertTrue(S.blocked_by(look, key).startswith(words), key)
            self.assertEqual(SFX.active(eff["screen_fx"]), [])

    def test_light_quality_blocks_only_what_the_person_listed(self):
        # Every effect alone in the list: blocked_by names a key exactly when render.effective changes it.
        for drop in L.DROPPABLE:
            look = self.busy(wallpaper__kind="image", performance__quality="light", performance__drop=[drop])
            eff = R.effective(look)
            for key in self.OFF:
                gone = L.get_key(eff, key) != L.get_key(look, key)
                if key == "windows.border_spin":             # render draws no turning border without window motion
                    gone = gone or eff["animations"]["style"] == "off"
                self.assertEqual(bool(S.blocked_by(look, key)), gone, (drop, key))
            self.assertEqual(bool(S.blocked_by(look, "screen_fx.holo")), not eff["screen_fx"]["enabled"], drop)

    def test_the_wallpaper_and_the_widgets_go_by_the_program_that_draws_them(self):
        # desk.py draws both, by its own two answers: a reason stands on the page exactly while they say so.
        rows = ("wallpaper.animate", "wallpaper.speed", "wallpaper.fps",
                "widgets.show", "widgets.corner", "widgets.scale", "widgets.note")
        for drop in L.DROPPABLE:                              # each effect alone in the person's own list
            look = self.busy(performance__quality="light", performance__drop=[drop])
            for key in rows:
                gone = DK.stands_still(look) if key.startswith("wallpaper.") else not DK.widgets_shown(look)
                self.assertEqual(bool(S.blocked_by(look, key)), gone, (drop, key))
        for light in ({"performance__lite_desktop": True}, {"performance__quality": "light"}):
            look = self.busy(**light)
            self.assertTrue(A.needs_desk(R.effective(look)))
            for key in rows:
                self.assertTrue(S.blocked_by(look, key), (light, key))
                self.assertFalse(S.is_active(S.find_row(key)[2], look), (light, key))
            self.assertEqual((DK.stands_still(look), DK.widgets_shown(look)), (True, []), light)
            for kind in ("image", "color"):                   # no desk process at all: the widgets are really gone
                look = self.busy(wallpaper__kind=kind, **light)
                self.assertFalse(A.needs_desk(R.effective(look)))
                for key in rows[3:]:
                    self.assertIn("so desktop widgets are hidden", S.blocked_by(look, key), (light, kind, key))

    def test_rich_quality_draws_a_shadow_whatever_the_switch_says(self):
        rows = {key: S.find_row(key)[2] for key in ("windows.shadow", "windows.shadow_range", "windows.shadow_color")}
        for quality in ("light", "balanced", "rich"):
            for always_light in (False, True):
                for switch in (False, True):
                    case = (quality, always_light, switch)
                    look = look_with(performance__quality=quality, performance__lite_desktop=always_light,
                                     windows__shadow=switch)
                    drawn = R.effective(look)["windows"]["shadow"]
                    why = S.blocked_by(look, "windows.shadow")
                    forced = drawn and not switch
                    self.assertEqual(why == "Quality is Rich, so windows have shadows.", forced, case)
                    self.assertEqual(S.is_active(rows["windows.shadow"], look), not why, case)
                    for key in ("windows.shadow_range", "windows.shadow_color"):
                        self.assertEqual(S.is_active(rows[key], look), drawn, (case, key))

    def test_every_dropped_name_is_one_of_looks(self):
        self.assertTrue({name for name, _then in S._DROPPED.values()} <= set(L.DROPPABLE))
        for key in S._DROPPED:
            self.assertIn(key, L.SCHEMA)

    def test_motion_off(self):
        look = self.busy()
        look["animations"]["style"] = "off"
        for key in ("animations.open_style", "windows.border_spin", "bar.motion", "home.tilt"):
            self.assertTrue(S.blocked_by(look, key).startswith("Motion is Off, so "), key)
        self.assertEqual(S.blocked_by(look, "animations.style"), "")         # the way back stays open
        self.assertNotIn("borderangle", R.render(look).files["hypr/yutu-look.lua"])
        self.assertIn("borderangle", R.render(self.busy()).files["hypr/yutu-look.lua"])

    def test_reduce_motion(self):
        look = self.busy()
        look["animations"]["reduce_motion"] = True
        eff = R.effective(look)
        for key in ("animations.style", "pointer.trail", "pointer.click", "screen_fx.motion"):
            self.assertTrue(S.blocked_by(look, key).startswith("Reduce motion is on, so "), key)
            self.assertEqual(L.get_key(eff, key), self.OFF[key][1], key)
        self.assertTrue(S.blocked_by(look, "home.tilt").startswith("Reduce motion is on"))

    def test_tilt(self):
        row = S.find_row("home.tilt")[2]
        self.assertTrue(S.is_active(row, L.defaults()))
        for changes, why in (({"home__depth": "flat"}, "Depth is Flat, so tiles do not tilt."),
                             ({"animations__style": "off"}, "Motion is Off, so tiles do not tilt."),
                             ({"animations__reduce_motion": True}, "Reduce motion is on, so tiles do not tilt."),
                             ({"performance__quality": "light"},
                              "Quality is Light, so tiles are drawn flat and do not tilt.")):
            look = look_with(**changes)
            self.assertEqual(S.blocked_by(look, "home.tilt"), why)
            self.assertFalse(S.is_active(row, look), changes)
        light = look_with(performance__quality="light", performance__drop=[])     # the menu goes by the quality alone
        self.assertIn("drawn flat", S.blocked_by(light, "home.depth"))
        self.assertEqual(S.blocked_by(look_with(animations__style="off"), "home.depth"), "")

    def test_the_tilt_rules_are_the_menus(self):
        lib = os.path.join(HERE, "..", "..", "moon-terrace", "lib")
        sys.path.insert(0, lib)
        try:
            from moonterrace import layout, theme
        finally:
            sys.path.remove(lib)
        for changes in ({}, {"home__depth": "flat"}, {"animations__style": "off"}, {"performance__quality": "light"},
                        {"performance__lite_desktop": True}, {"animations__reduce_motion": True}):
            look = look_with(**changes)
            t = theme.make({}, look)
            flat = layout.flat_needed(t.depth, t.quality, t.always_light, True, False)
            self.assertEqual(S.is_active(S.find_row("home.tilt")[2], look), t.motion and not flat, changes)

    def test_wallpaper(self):
        still = L.defaults()
        self.assertEqual(S.blocked_by(still, "wallpaper.animate"),
                         "The wallpaper is a still picture, so nothing in it moves.")
        self.assertFalse(S.is_active(S.find_row("wallpaper.animate")[2], still))
        for kind in ("video", "gif", "shader"):
            self.assertEqual(S.blocked_by(look_with(wallpaper__kind=kind), "wallpaper.animate"), "", kind)
        video = look_with(wallpaper__kind="video", wallpaper__animate=True)
        self.assertIn("living art only", S.blocked_by(video, "wallpaper.speed"))
        self.assertIn("its own frame rate", S.blocked_by(video, "wallpaper.fps"))
        self.assertEqual(S.blocked_by(video, "wallpaper.pause_when_covered"), "")
        off = look_with(wallpaper__kind="shader")
        self.assertEqual(S.blocked_by(off, "wallpaper.live_scale"), "Moving wallpaper is off.")
        off["gaze"]["enabled"] = True                    # art that follows you moves with the switch off too
        self.assertEqual(S.blocked_by(off, "wallpaper.live_scale"), "")

    def test_own_art_file(self):
        look = look_with(wallpaper__kind="shader", wallpaper__shader_file="/home/me/own.frag")
        why = S.blocked_by(look, "wallpaper.shader", exists=lambda p: p == "/home/me/own.frag")
        self.assertEqual(why, "Your own shader file is used instead. It is on the Advanced page.")
        self.assertEqual(S.find_row("wallpaper.shader_file")[0], "advanced")
        self.assertEqual(S.blocked_by(look, "wallpaper.shader", exists=lambda p: False), "")     # gone: the list counts

    def test_rows_that_wait_for_another(self):
        look = L.defaults()
        for key in ("widgets.corner", "widgets.scale", "widgets.note"):
            self.assertEqual(S.blocked_by(look, key), "No desktop widget is on.")
        look["widgets"]["show"] = ["clock"]
        self.assertEqual(S.blocked_by(look, "widgets.corner"), "")
        self.assertEqual(S.blocked_by(look, "widgets.note"), "The note widget is off.")
        look["widgets"]["show"] = ["note"]
        self.assertEqual(S.blocked_by(look, "widgets.note"), "")
        for key in ("pointer.color", "pointer.size", "pointer.fps"):
            self.assertEqual(S.blocked_by(L.defaults(), key), "Trail and Click effect are off.")
            self.assertEqual(S.blocked_by(look_with(pointer__trail="comet"), key), "")
            self.assertEqual(S.blocked_by(look_with(pointer__click="ripple"), key), "")
        look = cli.set_screen_mix(L.defaults(), "Tea Light")
        self.assertIn("can move", S.blocked_by(look, "screen_fx.motion"))
        self.assertEqual(S.blocked_by(look, "screen_fx.scanline_gap"), "Scanlines are off.")
        self.assertEqual(S.blocked_by(look, "screen_fx.edge_glow_style"), "Edge glow is off.")

    def test_the_camera_can_always_be_turned_off(self):
        look = self.busy(performance__lite_desktop=True)
        for key in L.CAMERA_SWITCHES:
            self.assertEqual(S.blocked_by(look, key), "")

    def test_sentences(self):
        looks = [L.defaults(), self.busy(performance__lite_desktop=True), self.busy(performance__quality="light")]
        for look in looks:
            for key in L.SCHEMA:
                why = S.blocked_by(look, key)
                self.assertTrue(why == "" or (why.endswith(".") and why[0].isupper() and len(why) <= 90), (key, why))


class FullLabels(unittest.TestCase):
    def test_no_two_rows_share_a_name(self):
        names = {}
        for key in S.placed():
            self.assertNotIn(S.full_label(key), names, "%s and %s" % (key, names.get(S.full_label(key))))
            names[S.full_label(key)] = key
        self.assertTrue(set(S.FULL_LABELS) <= set(L.SCHEMA) | set(S.UPCOMING))

    def test_words(self):
        self.assertEqual(S.full_label("bar.position"), "Bar position")
        self.assertEqual(S.full_label("dock.icon_size"), "Icon size of the dock")
        self.assertEqual(S.full_label("askaroo.size"), "Askaroo's size")
        self.assertEqual(S.full_label("home.tilt"), "Tilt follows the pointer")
        self.assertEqual(S.full_label("name"), "Look name")              # no row: still words for a message

    def test_search_shows_and_finds_them(self):
        for key in S.placed():
            if key in L.SCHEMA:
                hits = {h.key: h.label for h in S.search(S.full_label(key), limit=500)}
                self.assertEqual(hits.get(key), S.full_label(key), key)
        labels = [h.label for h in S.search("size", limit=500)]
        self.assertEqual(len(labels), len(set(labels)))


class Search(unittest.TestCase):
    def first(self, query):
        hits = S.search(query)
        return hits[0].key if hits else None

    def test_common_words(self):
        self.assertEqual(self.first("rounded"), "windows.rounding")
        self.assertEqual(self.first("squircle"), "windows.rounding_power")
        self.assertEqual(self.first("blur"), "windows.blur")
        self.assertEqual(self.first("dark"), "appearance.mode")
        self.assertEqual(self.first("trail"), "pointer.trail")
        self.assertEqual(self.first("camera"), "gaze.enabled")
        self.assertEqual(self.first("dock"), "dock.enabled")
        self.assertEqual(self.first("pinned"), "dock.enabled")
        self.assertIn("privacy.enabled", [h.key for h in S.search("camera")])
        self.assertTrue({"windows.active_opacity", "bar.opacity"} <= {h.key for h in S.search("transparent")})
        self.assertEqual(self.first("windows.rounding"), "windows.rounding")
        self.assertIn(self.first("Background PICTURE"), ("wallpaper.kind", "wallpaper.file"))

    def test_words_for_the_screen_find_what_there_is(self):
        self.assertEqual({h.key for h in S.search("display")}, {"fonts.size", "screen_fx.warm_night"})
        self.assertEqual([h.key for h in S.search("brightness")], ["screen_fx.warm_night"])
        self.assertEqual(self.first("night light"), "screen_fx.warm_night")
        self.assertEqual(self.first("text size"), "fonts.size")
        self.assertTrue({"fonts.size", "screen_fx.warm_night"} <= {h.key for h in S.search("screen", limit=500)})
        for promise in ("resolution", "monitor", "refresh rate"):
            self.assertEqual(S.search(promise), [], promise)             # no such setting here

    def test_nothing_and_no_match(self):
        self.assertEqual(S.search(""), [])
        self.assertEqual(S.search("   "), [])
        self.assertEqual(S.search("zzzqqq"), [])
        self.assertEqual(S.search("blur zzzqqq"), [])          # every word must match

    def test_every_setting_is_found_by_its_own_words(self):
        for key in L.SCHEMA:
            if key in S.HIDDEN:
                # Shown nowhere, so not found either ("name" is a common word too, which other rows may have).
                self.assertNotIn(key, [h.key for h in S.search(key, limit=500)])
                self.assertNotIn(key, [h.key for h in S.search(L.SCHEMA[key][2], limit=500)])
                continue
            label = S.label_of(key)
            self.assertIn(key, [h.key for h in S.search(label, limit=500)], "%s (%r)" % (key, label))

    def test_hits_point_at_real_places(self):
        for h in S.search("size", limit=500):
            self.assertIn(h.page, S.PAGE_IDS)
            self.assertEqual(S.find_row(h.key)[:2], (h.page, h.group))
        self.assertLessEqual(len(S.search("a", limit=5)), 5)


class Themes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def make(self, *parts):
        p = os.path.join(self.tmp, *parts)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w").close()

    def test_lists(self):
        self.make("Breeze_Light", "cursors", "left_ptr")
        self.make("Breeze_Light", "index.theme")
        self.make("Papirus-Dark", "index.theme")
        self.make("Papirus-Dark", "48x48", "apps", "x.svg")
        self.make("default", "index.theme")
        self.make(".hidden", "index.theme")
        self.make("bad name!", "index.theme")
        self.assertEqual(S.installed_themes("cursor.theme", [self.tmp]), ["Breeze_Light"])
        self.assertEqual(S.installed_themes("icons.theme", [self.tmp]), ["Papirus-Dark"])
        self.assertEqual(S.installed_themes("icons.theme", [self.tmp], current="Gone"), ["Gone", "Papirus-Dark"])
        for name in ("Papirus", "Papirus-Light", "Ocean-Dark", "Ocean-Light"):
            self.make(name, "index.theme")
        # The set that follows light and dark by itself is one entry; others are used as named, so each stays.
        self.assertEqual(S.installed_themes("icons.theme", [self.tmp], current="Ocean-Dark"),
                         ["Ocean-Dark", "Ocean-Light", "Papirus"])
        self.assertEqual(S.installed_themes("icons.theme", [self.tmp], current="Papirus-Dark"),
                         ["Ocean-Dark", "Ocean-Light", "Papirus-Dark"])
        self.assertEqual({S.theme_label("icons.theme", n) for n in L.PAPIRUS}, {"Papirus"})
        self.assertEqual(S.installed_themes("sounds.theme", ["/nonexistent"], current="freedesktop"),
                         ["freedesktop"])


if __name__ == "__main__":
    unittest.main()
