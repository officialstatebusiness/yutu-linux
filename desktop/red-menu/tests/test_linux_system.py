"""The Linux side of the menu, checked on any computer: Yutu's real quick-settings code (quickmoon.commands, read
from the Yutu folder next to this one) with a made-up command runner under it, and made-up app folders.

These tests show that the menu asks the right programs the right things. They cannot show that those programs
answer the same way on a real Yutu computer: that needs a run in the test VM and on the laptop.
"""

import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

from yutumenu import system as Y  # noqa: E402

QUICKMOON = os.environ.get("QUICKMOON_LIB") or os.path.join(HERE, "..", "..", "Yutu", "desktop", "quick-moon", "lib")
C = Y.load_quickmoon({"QUICKMOON_LIB": QUICKMOON})

NMCLI_DEVICES = "wlan0:wifi:connected:Tea House 5G\nenp3s0:ethernet:unavailable:\nlo:loopback:connected (externally):lo\n"
NMCLI_WIFI = ("*:Tea House 5G:82:WPA2:5180 MHz\n :Tea House 5G:40:WPA2:2437 MHz\n :Jade\\:Garden:65:WPA1 WPA2:2412 MHz\n"
              " ::30:WPA2:2412 MHz\n :Library Free:55::5975 MHz\n")
MOONPHASE_LIST = "  ○ Crescent (power saver)\n  ● Half Moon (balanced)\n  ○ Gibbous (performance)\n"
BT_SHOW_ON = "Controller 5C:BA:EF:00:11:22 (public)\n\tName: yutu\n\tPowered: yes\n"


class FakeRunner:
    """Replays recorded answers (longest matching start of the command wins) and remembers every command."""

    def __init__(self, answers=None, installed=()):
        self.answers, self.installed, self.calls, self.spawned = dict(answers or {}), set(installed), [], []

    def __call__(self, argv, stdin=None, timeout=None):
        argv = tuple(argv)
        self.calls.append(argv)
        for n in range(len(argv), 0, -1):
            if argv[:n] in self.answers:
                rc, out = self.answers[argv[:n]]
                return C.Result(rc, out, "")
        return C.Result(127, "", "not recorded")

    def which(self, name):
        return name in self.installed

    def spawn(self, argv):
        self.spawned.append(tuple(argv))
        return True

    def ran(self, *start):
        return [c for c in self.calls if c[:len(start)] == start]


def healthy():
    return FakeRunner({
        ("nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device"): (0, NMCLI_DEVICES),
        ("nmcli", "-t", "-f", "WIFI", "radio"): (0, "enabled\n"),
        ("nmcli", "-t", "-f", "NAME,TYPE", "connection", "show"): (0, "Tea House 5G:802-11-wireless\nWired:802-3-ethernet\n"),
        ("nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY,FREQ", "device", "wifi", "list"): (0, NMCLI_WIFI),
        ("nmcli", "radio", "wifi"): (0, ""),
        ("nmcli",): (0, ""),
        ("wpctl", "get-volume"): (0, "Volume: 0.40\n"),
        ("wpctl",): (0, ""),
        ("brightnessctl", "-m"): (0, "intel_backlight,backlight,19200,70%,24000\n"),
        ("brightnessctl",): (0, ""),
        ("bluetoothctl", "show"): (0, BT_SHOW_ON),
        ("bluetoothctl", "devices", "Connected"): (0, "Device AA:BB:CC:DD:EE:FF Moon Pad\n"),
        ("bluetoothctl",): (0, ""),
        ("moonphase", "list"): (0, MOONPHASE_LIST),
        ("moonphase",): (0, ""),
        ("moonmirror", "game", "status"): (0, "off\n"),
        ("moonmirror",): (0, ""),
        ("systemctl",): (0, ""),
    })


class StartedNothing:
    """Stands in for the program starter: remembers what it was asked to start."""

    def __init__(self, ok=True):
        self.ok, self.started = ok, []

    def start(self, argv, cwd=None, settle=0.35, wait_exit=False):
        self.started.append((list(argv), cwd))
        return (True, "") if self.ok else (False, "It stopped right away (code 1).")


@unittest.skipIf(C is None, "Yutu's quick-settings code is not beside this folder")
class Status(unittest.TestCase):
    def setUp(self):
        self.run = healthy()
        self.sys = Y.LinuxSystem(environ={"HOME": "/nonexistent"}, commands=C, run=self.run, which=lambda n: None)

    def test_corner(self):
        s = self.sys.status()
        self.assertEqual(s["wifi"]["ssid"], "Tea House 5G")
        self.assertTrue(s["wifi"]["on"])
        self.assertEqual(s["volume"], {"level": 40, "muted": False})
        self.assertEqual(s["brightness"], 70)
        self.assertEqual(s["bluetooth"], {"on": True, "connected": ["Moon Pad"]})
        self.assertEqual(s["profile"], "half")
        self.assertEqual(s["profiles"], ["crescent", "half", "gibbous"])
        self.assertIs(s["gameMode"], False)

    def test_one_dead_tool_does_not_empty_the_corner(self):
        del self.run.answers[("bluetoothctl", "show")]
        del self.run.answers[("bluetoothctl",)]
        del self.run.answers[("moonphase", "list")]
        del self.run.answers[("moonphase",)]
        s = self.sys.status()
        self.assertEqual(s["volume"]["level"], 40)
        self.assertIsNone(s["profile"])
        self.assertEqual(s["wifi"]["ssid"], "Tea House 5G")

    def test_without_the_quick_settings_code(self):
        bare = Y.LinuxSystem(environ={"HOME": "/nonexistent"}, commands=False, run=None, which=lambda n: None)
        self.assertIsNone(bare.status()["volume"])
        self.assertFalse(bare.features()["wifi"])
        self.assertEqual(bare.wifi()["networks"], [])
        self.assertFalse(bare.act("volume", {"level": 10})["ok"])
        self.assertFalse(bare.act("wifi-join", {"ssid": "x"})["ok"])

    def test_wifi_list(self):
        w = self.sys.wifi()
        self.assertTrue(w["on"])
        names = [n["ssid"] for n in w["networks"]]
        self.assertEqual(names[0], "Tea House 5G")
        self.assertEqual(sorted(names), ["Jade:Garden", "Library Free", "Tea House 5G"])       # one line per name, hidden left out
        by = {n["ssid"]: n for n in w["networks"]}
        self.assertEqual(by["Tea House 5G"]["band"], "5 GHz")
        self.assertEqual(by["Jade:Garden"]["band"], "2.4 GHz")
        self.assertEqual(by["Library Free"]["band"], "6 GHz")
        self.assertTrue(by["Tea House 5G"]["known"])
        self.assertTrue(by["Tea House 5G"]["active"])
        self.assertEqual(self.run.ran("nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY,FREQ")[-1][-2:], ("--rescan", "no"))
        self.sys.wifi(rescan=True)
        self.assertEqual(self.run.ran("nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY,FREQ")[-1][-2:], ("--rescan", "auto"))
        self.assertEqual(self.sys.status()["wifi"]["signal"], 82)

    def test_wifi_off(self):
        self.run.answers[("nmcli", "-t", "-f", "WIFI", "radio")] = (0, "disabled\n")
        self.assertEqual(self.sys.wifi(), {"on": False, "networks": [], "blocked": None})

    def test_band_words(self):
        self.assertEqual([Y.band_of(t) for t in ("2412 MHz", "5180 MHz", "5975 MHz", "", None, "fast")],
                         ["2.4 GHz", "5 GHz", "6 GHz", "", "", ""])


@unittest.skipIf(C is None, "Yutu's quick-settings code is not beside this folder")
class Switches(unittest.TestCase):
    def setUp(self):
        self.run = healthy()
        self.sys = Y.LinuxSystem(environ={"HOME": "/nonexistent"}, commands=C, run=self.run, which=lambda n: None)

    def test_volume(self):
        self.assertTrue(self.sys.act("volume", {"level": 35})["ok"])
        self.assertTrue(any("35%" in c for c in self.run.ran("wpctl", "set-volume")[-1]))
        self.assertTrue(self.sys.act("volume", {"level": 900})["ok"])
        self.assertTrue(any("100%" in c for c in self.run.ran("wpctl", "set-volume")[-1]))
        for bad in ({}, {"level": "loud"}, {"level": True}, {"level": None}):
            self.assertFalse(self.sys.act("volume", bad)["ok"], bad)

    def test_mute_and_brightness(self):
        self.assertTrue(self.sys.act("mute", {"muted": True})["ok"])
        self.assertEqual(self.run.ran("wpctl", "set-mute")[-1][-1], "1")
        self.assertTrue(self.sys.act("brightness", {"level": 0})["ok"])           # never fully dark
        self.assertTrue(any(c == "5%" for c in self.run.ran("brightnessctl")[-1]))

    def test_power_mode_takes_only_the_three_phases(self):
        self.assertTrue(self.sys.act("profile", {"key": "gibbous"})["ok"])
        self.assertEqual(self.run.ran("moonphase")[-1], ("moonphase", "gibbous"))
        before = len(self.run.calls)
        for bad in ("performance", "", None, "gibbous; reboot", ["gibbous"]):
            self.assertFalse(self.sys.act("profile", {"key": bad})["ok"], bad)
        self.assertEqual(len(self.run.calls), before)

    def test_game_mode_wifi_bluetooth(self):
        self.assertTrue(self.sys.act("game-mode", {"on": True})["ok"])
        self.assertEqual(self.run.ran("moonmirror")[-1], ("moonmirror", "game", "on"))
        self.assertTrue(self.sys.act("wifi-power", {"on": False})["ok"])
        self.assertEqual(self.run.ran("nmcli", "radio", "wifi")[-1][-1], "off")
        self.assertTrue(self.sys.act("bluetooth", {"on": False})["ok"])
        self.assertTrue(self.run.ran("bluetoothctl", "power", "off") or self.run.ran("rfkill"))

    def test_power_buttons(self):
        self.assertTrue(self.sys.act("power", {"what": "sleep"})["ok"])
        self.assertEqual(self.run.calls[-1], tuple(C.POWER_ACTIONS["suspend"]))
        self.assertTrue(self.sys.act("power", {"what": "restart"})["ok"])
        self.assertEqual(self.run.calls[-1], tuple(C.POWER_ACTIONS["restart"]))
        before = len(self.run.calls)
        for bad in ("logout", "format", None, ""):
            self.assertFalse(self.sys.act("power", {"what": bad})["ok"], bad)
        self.assertEqual(len(self.run.calls), before)

    def test_unknown_requests(self):
        self.assertFalse(self.sys.act("run-command", {"line": "rm -rf ~"})["ok"])
        self.assertFalse(self.sys.act("__init__", {})["ok"])
        self.assertFalse(self.sys.act("volume", "not a dict")["ok"])

    def test_join_a_saved_network(self):
        self.sys.wifi()
        r = self.sys.act("wifi-join", {"ssid": "Tea House 5G"})
        self.assertEqual((r["ok"], r["result"]), (True, "ok"))

    def test_join_asks_for_the_password_and_keeps_it_off_the_command_line(self):
        self.sys.wifi()
        r = self.sys.act("wifi-join", {"ssid": "Jade:Garden"})
        self.assertEqual((r["ok"], r["result"]), (False, "needs-password"))
        r = self.sys.act("wifi-join", {"ssid": "Jade:Garden", "password": "short"})
        self.assertEqual(r["result"], "bad-password")
        self.assertTrue(r["words"])
        secret = "moonlit-water-77"
        with tempfile.TemporaryDirectory() as tmp:
            self.sys.env["XDG_RUNTIME_DIR"] = tmp
            r = self.sys.act("wifi-join", {"ssid": "Jade:Garden", "password": secret})
            self.assertEqual(os.listdir(tmp), [])                      # the password file is gone again
        self.assertEqual((r["ok"], r["result"]), (True, "ok"))
        for call in self.run.calls:
            self.assertFalse(any(secret in part for part in call), call)

    def test_join_refuses_what_is_not_there(self):
        self.sys.wifi()
        self.assertEqual(self.sys.act("wifi-join", {"ssid": "No Such Place"})["result"], "not-found")
        for bad in ({}, {"ssid": ""}, {"ssid": 5}, {"ssid": "Tea House 5G", "password": 12345678}):
            self.assertFalse(self.sys.act("wifi-join", bad)["ok"], bad)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def entry(name, exec_line, cats="", extra=""):
    return "[Desktop Entry]\nType=Application\nName=%s\nExec=%s\nCategories=%s\n%s" % (name, exec_line, cats, extra)


@unittest.skipIf(C is None, "Yutu's quick-settings code is not beside this folder")
class AppsAndGames(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = self.tmp.name
        self.home = os.path.join(t, "home")
        apps = os.path.join(t, "share", "applications")
        write(os.path.join(apps, "org.yutu.files.desktop"), entry("Files", "tea-files %U", "System;FileManager;", "Name[zh_CN]=文件\n"))
        write(os.path.join(apps, "web.desktop"), entry("Web", "web-browser %u", "Network;WebBrowser;"))
        write(os.path.join(apps, "term.desktop"), entry("Terminal", "term", "System;TerminalEmulator;"))
        write(os.path.join(apps, "org.yutu.askaroo.desktop"), entry("Askaroo", "askaroo", "Utility;"))
        write(os.path.join(apps, "org.yutu.gamestores.desktop"), entry("Game stores", "yutu-stores", "Game;"))
        write(os.path.join(apps, "karst.desktop"), entry("Karst Runner", 'karst --save "my slot"', "Game;ActionGame;"))
        write(os.path.join(apps, "top.desktop"), entry("Process list", "top", "System;", "Terminal=true\n"))
        write(os.path.join(apps, "hidden.desktop"), entry("Hidden", "hidden", "", "NoDisplay=true\n"))
        write(os.path.join(apps, "client-game.desktop"), entry("Night River", "steam steam://rungameid/100", "Game;"))
        write(os.path.join(apps, "broken.desktop"), entry("Broken", 'prog "never closed', ""))
        client = os.path.join(self.home, ".local", "share", "Steam", "steamapps")
        write(os.path.join(client, "appmanifest_100.acf"), '"AppState"\n{\n\t"appid"\t\t"100"\n\t"name"\t\t"Night River"\n}\n')
        os.makedirs(self.home, exist_ok=True)
        self.env = {"HOME": self.home, "XDG_DATA_DIRS": os.path.join(t, "share"), "XDG_CONFIG_HOME": os.path.join(t, "config")}
        self.sys = Y.LinuxSystem(environ=self.env, commands=C, run=healthy(),
                                 which=lambda n: "/usr/local/bin/yutu-game" if n == "yutu-game" else None)
        self.sys.spawner = StartedNothing()
        self.state = self.sys.state()
        self.by_title = {i["title"]: i for i in self.state["items"]}

    def tearDown(self):
        self.tmp.cleanup()

    def test_what_gets_a_tile(self):
        self.assertEqual(sorted(self.by_title), ["Askaroo", "Files", "Game stores", "Karst Runner", "Night River", "Terminal", "Web"])
        self.assertEqual(self.by_title["Files"]["zh"], "文件")
        self.assertEqual(self.by_title["Karst Runner"]["kind"], "game")
        self.assertEqual(self.by_title["Night River"]["id"], "client:100")           # listed once, as the client's game
        self.assertEqual(self.state["mode"], "linux")

    def test_yutus_own_browser_entry_is_the_browser_tile(self):
        apps = os.path.join(self.tmp.name, "share", "applications")
        write(os.path.join(apps, "org.yutu.WebBrowser.desktop"), entry("Web browser", "yutu-dock web %U", "Network;"))
        state = self.sys.state()
        titles = {i["id"]: i["title"] for i in state["items"]}
        self.assertEqual(titles[state["starter"]["apps"][1]], "Web browser")

    def test_starter_rows(self):
        starter = self.state["starter"]
        titles = {i["id"]: i["title"] for i in self.state["items"]}
        self.assertEqual([titles[i] for i in starter["play"]], ["Game stores", "Karst Runner", "Night River"])
        self.assertEqual([titles.get(i, i) for i in starter["apps"]],
                         ["Files", "Web", "Terminal", "Askaroo", "Game stores", "action:appearance", "action:desktop"])

    def test_open_starts_exactly_what_the_entry_says(self):
        self.assertTrue(self.sys.act("launch", {"id": self.by_title["Files"]["id"]})["ok"])
        self.assertEqual(self.sys.spawner.started[-1], (["tea-files"], self.home))

    def test_games_go_through_yutus_game_wrapper(self):
        self.sys.act("launch", {"id": self.by_title["Karst Runner"]["id"]})
        self.assertEqual(self.sys.spawner.started[-1][0], ["yutu-game", "karst", "--save", "my slot"])
        self.sys.act("launch", {"id": "client:100"})
        self.assertEqual(self.sys.spawner.started[-1][0], ["steam", "steam://rungameid/100"])

    def test_the_page_cannot_name_a_program(self):
        before = len(self.sys.spawner.started)
        for bad in ("app:nothing", "/bin/sh", "", None, 5, ["app:web"], {"argv": ["sh"]}):
            r = self.sys.act("launch", {"id": bad})
            self.assertFalse(r["ok"], bad)
            self.assertTrue(r["error"])
        self.assertFalse(self.sys.act("launch", {"argv": ["sh", "-c", "id"]})["ok"])
        self.assertEqual(len(self.sys.spawner.started), before)

    def test_a_program_that_dies_is_reported(self):
        self.sys.spawner = StartedNothing(ok=False)
        r = self.sys.act("launch", {"id": self.by_title["Web"]["id"]})
        self.assertFalse(r["ok"])
        self.assertIn("stopped", r["error"])

    def test_menu_steps_aside_after_a_start_and_for_the_desktop(self):
        asked = []
        self.sys.on_hide = asked.append
        self.assertTrue(self.sys.features()["realDesktop"])
        self.sys.act("launch", {"id": self.by_title["Web"]["id"]})
        self.assertEqual(self.sys.act("desktop", {}), {"ok": True})
        self.assertEqual(len(asked), 2)
        self.sys.on_hide = None
        self.assertTrue(self.sys.act("desktop", {})["simulated"])

    def test_memory_goes_through_the_cleaner(self):
        self.assertTrue(self.sys.act("prefs", {"prefs": {"row": 1, "command": "rm -rf ~", "settings": {"look": "ink-wash"}}})["ok"])
        self.assertEqual(self.sys.state()["prefs"], {"row": 1, "settings": {"look": "ink-wash"}})


class StarterOfPrograms(unittest.TestCase):
    def test_real_start_and_real_failure(self):
        s = Y.Spawner()
        self.assertEqual(s.start(["true"], wait_exit=True), (True, ""))
        ok, words = s.start(["false"], wait_exit=True)
        self.assertFalse(ok)
        ok, words = s.start(["false"], settle=1.0)
        self.assertFalse(ok)
        self.assertIn("stopped", words)
        ok, words = s.start(["no-such-program-anywhere"])
        self.assertFalse(ok)
        self.assertIn("not installed", words)
        self.assertEqual(s.start([]), (False, "The program is not installed."))


if __name__ == "__main__":
    unittest.main()
