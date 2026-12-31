"""Command layer tests with a fake runner (no PipeWire, NetworkManager or BlueZ needed).
Run: python3 -m unittest discover -s desktop/quick-moon/tests"""

import json
import os
import stat
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
sys.path.insert(0, HERE)

from quickmoon import commands as C  # noqa: E402
from fakes import FakeRunner  # noqa: E402

WPCTL_STATUS = """PipeWire 'pipewire-0' [1.4.9, yutu@omen, cookie:1234]
 └─ Clients:
        33. WirePlumber                         [1.4.9, yutu@omen, pid:812]

Audio
 ├─ Devices:
 │      47. Built-in Audio                      [alsa]
 │      48. Ryzen HD Audio Controller           [alsa]
 │
 ├─ Sinks:
 │  *   54. Built-in Audio Analog Stereo        [vol: 0.40]
 │      60. HDMI / DisplayPort 1 Output         [vol: 1.00 MUTED]
 │
 ├─ Sources:
 │  *   55. Built-in Audio Analog Stereo        [vol: 0.80]
 │
 ├─ Filters:
 │
 └─ Streams:
        64. Firefox
             65. output_FL       > Built-in Audio:playback_FL	[active]

Video
 ├─ Devices:
 │      40. Integrated Camera                   [v4l2]
 │
 ├─ Sinks:
 │
 ├─ Sources:
 │  *   58. Integrated Camera (V4L2)
 │
 └─ Streams:

Settings
 └─ Default Configured Devices:
         0. Audio/Sink    alsa_output.pci-0000_00_1f.3.analog-stereo
"""

NMCLI_DEVICES = """wlan0:wifi:connected:Tea House 5G
enp3s0:ethernet:unavailable:
lo:loopback:connected (externally):lo
p2p-dev-wlan0:wifi-p2p:disconnected:
"""

NMCLI_WIFI = """*:Tea House 5G:82:WPA2
 :Tea House 5G:40:WPA2
 :Jade\\:Garden:65:WPA1 WPA2
 ::30:WPA2
 :Library Free:55:
 :Campus:70:WPA2 802.1X
 :Moon Gate:20:WPA3
"""

BT_SHOW_ON = """Controller 5C:BA:EF:00:11:22 (public)
	Manufacturer: 0x0002 (2)
	Name: omen
	Powered: yes
	Discoverable: no
"""

MOONPHASE_LIST = """  ○ Crescent (power saver)
  ● Half Moon (balanced)
  - performance (not available on this machine)
"""


class Volume(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(C.parse_volume("Volume: 0.45"), (45, False))
        self.assertEqual(C.parse_volume("Volume: 0.30 [MUTED]"), (30, True))
        self.assertEqual(C.parse_volume("Volume: 1.20"), (120, False))
        self.assertIsNone(C.parse_volume("Object not found"))

    def test_get_volume_missing_tool(self):
        self.assertIsNone(C.get_volume(FakeRunner()))

    def test_step_up_unmutes_and_caps_at_100(self):
        run = FakeRunner({("wpctl",): (0, "")})
        C.step_volume(run, "up")
        self.assertEqual(run.calls, [("wpctl", "set-mute", C.SINK, "0"),
                                     ("wpctl", "set-volume", "-l", "1.0", C.SINK, "5%+")])

    def test_step_down_and_mute(self):
        run = FakeRunner({("wpctl",): (0, "")})
        C.step_volume(run, "down")
        C.step_volume(run, "mute")
        self.assertEqual(run.calls, [("wpctl", "set-volume", C.SINK, "5%-"), ("wpctl", "set-mute", C.SINK, "toggle")])
        with self.assertRaises(ValueError):
            C.step_volume(run, "sideways")

    def test_set_volume_clamps(self):
        run = FakeRunner({("wpctl",): (0, "")})
        C.set_volume(run, 140)
        C.set_volume(run, -3)
        self.assertEqual(run.calls[0], ("wpctl", "set-volume", "-l", "1.0", C.SINK, "100%"))
        self.assertEqual(run.calls[1], ("wpctl", "set-mute", C.SINK, "0"))
        self.assertEqual(run.calls[2], ("wpctl", "set-volume", "-l", "1.0", C.SINK, "0%"))
        self.assertEqual(len(run.calls), 3)          # 0 % does not unmute

    def test_outputs_from_status(self):
        st = C.parse_wpctl_status(WPCTL_STATUS)
        self.assertEqual([s["id"] for s in st["sinks"]], [54, 60])
        self.assertTrue(st["sinks"][0]["default"])
        self.assertEqual(st["sinks"][0]["name"], "Built-in Audio Analog Stereo")
        self.assertEqual(st["sinks"][1]["name"], "HDMI / DisplayPort 1 Output")
        self.assertEqual(st["sinks"][1]["volume"], 100)
        self.assertEqual([s["id"] for s in st["sources"]], [55])     # the camera (Video) is not a sound source

    def test_set_output(self):
        run = FakeRunner({("wpctl", "set-default"): (0, "")})
        self.assertTrue(C.set_output(run, "60"))
        self.assertEqual(run.calls, [("wpctl", "set-default", "60")])


class Brightness(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(C.parse_brightness("intel_backlight,backlight,19393,20%,96000\n"), 20)
        self.assertIsNone(C.parse_brightness(""))

    def test_no_backlight_is_none(self):
        run = FakeRunner({("brightnessctl",): (1, "", "Device 'backlight' not found.")})
        self.assertIsNone(C.get_brightness(run))

    def test_steps_match_the_old_binds(self):
        run = FakeRunner({("brightnessctl",): (0, "")})
        C.step_brightness(run, "up")
        C.set_brightness(run, 0)
        self.assertEqual(run.calls[0], ("brightnessctl", "-e4", "-n2", "-c", "backlight", "-q", "set", "5%+"))
        self.assertEqual(run.calls[1][-1], "1%")       # never fully black from the slider


class Network(unittest.TestCase):
    def test_split_terse_escapes(self):
        self.assertEqual(C.split_terse(r"a\:b:c\\d:"), ["a:b", "c\\d", ""])

    def test_summary(self):
        run = FakeRunner({("nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device"): (0, NMCLI_DEVICES),
                          ("nmcli", "-t", "-f", "WIFI", "radio"): (0, "enabled\n")})
        self.assertEqual(C.network_summary(run, "/nonexistent"),
                         {"wifi_device": True, "wifi_on": True, "wifi_ssid": "Tea House 5G", "wired": False,
                          "wifi_blocked": None, "wifi_answers": True, "internet": None})

    def test_wifi_switch_that_does_not_answer(self):
        run = FakeRunner({("nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device"): (0, NMCLI_DEVICES)})
        self.assertFalse(C.network_summary(run, "/nonexistent")["wifi_answers"])
        run.answers[("nmcli", "-t", "-f", "WIFI", "radio")] = (0, "disabled\n")
        self.assertTrue(C.network_summary(run, "/nonexistent")["wifi_answers"])

    def test_internet_is_the_stored_answer(self):
        run = FakeRunner({("nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device"): (0, NMCLI_DEVICES),
                          ("nmcli", "-t", "-f", "WIFI", "radio"): (0, "enabled\n")})
        ask = ("nmcli", "networking", "connectivity")
        for word, want in (("full", "full"), ("limited", "limited"), ("none", "none"), ("portal", "portal"),
                           ("unknown", None), ("", None), ("something new", None)):
            run.answers[ask] = (0, word + "\n")
            self.assertEqual(C.network_summary(run, "/nonexistent")["internet"], want, word)
        self.assertEqual({c for c in run.calls if "connectivity" in c}, {ask}, "no check is ever asked for")
        run.calls.clear()
        run.answers[("nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device")] = (0, "wlan0:wifi:disconnected:\n")
        C.network_summary(run, "/nonexistent")
        self.assertFalse(run.ran(*ask), "offline: nothing to ask")

    def test_sign_in_opens_the_address_the_service_checks(self):
        run = FakeRunner({("busctl",): (0, 's "http://check.example/now"\n')}, installed={"xdg-open"})
        self.assertTrue(C.open_sign_in(run))
        self.assertEqual(run.spawned, [("xdg-open", "http://check.example/now")])
        for bad in ((1, ""), (0, 's ""\n'), (0, 's "file:///etc/passwd"\n')):
            run = FakeRunner({("busctl",): bad}, installed={"xdg-open"})
            self.assertFalse(C.open_sign_in(run))
            self.assertEqual(run.spawned, [])

    def test_summary_without_networkmanager(self):
        self.assertIsNone(C.network_summary(FakeRunner()))

    def test_wifi_list(self):
        nets = C.parse_wifi_list(NMCLI_WIFI)
        names = [n["ssid"] for n in nets]
        self.assertEqual(names[0], "Tea House 5G")                  # connected first
        self.assertEqual(names.count("Tea House 5G"), 1)            # one entry per name
        self.assertIn("Jade:Garden", names)                         # escaped colon kept
        self.assertNotIn("", names)                                 # hidden network left out
        self.assertEqual(names[1:], ["Campus", "Jade:Garden", "Library Free", "Moon Gate"])   # by signal
        free = [n for n in nets if n["ssid"] == "Library Free"][0]
        self.assertFalse(free["secure"])

    def test_key_mgmt(self):
        self.assertEqual(C.key_mgmt("WPA2"), "wpa-psk")
        self.assertEqual(C.key_mgmt("WPA2 WPA3"), "wpa-psk")
        self.assertEqual(C.key_mgmt("WPA3"), "sae")
        self.assertEqual(C.key_mgmt("WPA2 802.1X"), "wpa-eap")
        self.assertEqual(C.key_mgmt("WEP"), "wep")
        self.assertIsNone(C.key_mgmt(""))
        self.assertIsNone(C.key_mgmt("OWE"))

    def _connect_runner(self, up_rc=0, known="", up_err=""):
        seen = {}

        def up(argv, stdin):
            path = argv[argv.index("passwd-file") + 1]
            seen["mode"] = stat.S_IMODE(os.stat(path).st_mode)
            with open(path) as f:
                seen["text"] = f.read()
            seen["path"] = path
            return C.Result(up_rc, "", up_err)
        run = FakeRunner({("nmcli", "-t", "-f", "NAME,TYPE", "connection", "show"): (0, known),
                          ("nmcli", "connection", "add"): (0, "added"),
                          ("nmcli", "--wait", "25", "connection", "up"): up,
                          ("nmcli", "connection", "delete"): (0, "")})
        return run, seen

    def test_password_never_on_command_line(self):
        run, seen = self._connect_runner()
        with tempfile.TemporaryDirectory() as d:
            res = C.wifi_connect(run, {"ssid": "Moon Gate", "secure": True, "security": "WPA3"}, "s3cret pass", d)
            self.assertEqual(res, "ok")
            self.assertEqual(seen["mode"], 0o600)
            self.assertEqual(seen["text"], "802-11-wireless-security.psk:s3cret pass\n")
            self.assertFalse(os.path.exists(seen["path"]))            # deleted straight after
        for argv in run.calls:
            self.assertNotIn("s3cret pass", " ".join(argv))
        add = run.ran("nmcli", "connection", "add")[0]
        self.assertEqual(add[-2:], ("wifi-sec.key-mgmt", "sae"))

    def test_wrong_password_removes_profile(self):
        run, _seen = self._connect_runner(
            up_rc=4, up_err="Error: Connection activation failed: Secrets were required, but not provided.")
        with tempfile.TemporaryDirectory() as d:
            res = C.wifi_connect(run, {"ssid": "Tea House 5G", "secure": True, "security": "WPA2"}, "nope-nope", d,
                                 sys_root="/nonexistent")
        self.assertEqual(res, "wrong-password")
        self.assertIn("not accepted", C.join_words(res, "Tea House 5G"))
        self.assertEqual(run.ran("nmcli", "connection", "delete"), [("nmcli", "connection", "delete", "id", "Tea House 5G")])

    def test_needs_password_and_known_and_open(self):
        run, _ = self._connect_runner(known="Tea House 5G:802-11-wireless\nWired connection 1:802-3-ethernet\n")
        run.answers[("nmcli", "--wait", "25", "connection", "up", "id", "Tea House 5G")] = (0, "")
        run.answers[("nmcli", "--wait", "25", "device", "wifi", "connect")] = (0, "")
        self.assertEqual(C.wifi_connect(run, {"ssid": "Jade:Garden", "secure": True, "security": "WPA2"}), "needs-password")
        self.assertEqual(C.wifi_connect(run, {"ssid": "Tea House 5G", "secure": True, "security": "WPA2"}), "ok")
        self.assertEqual(C.wifi_connect(run, {"ssid": "Library Free", "secure": False, "security": ""}), "ok")
        self.assertEqual(C.wifi_connect(run, {"ssid": "Campus", "secure": True, "security": "WPA2 802.1X"}, "x"),
                         "needs-login")

    def test_short_password_caught_before_trying(self):
        run, _ = self._connect_runner()
        res = C.wifi_connect(run, {"ssid": "Jade:Garden", "secure": True, "security": "WPA2"}, "short",
                             sys_root="/nonexistent")
        self.assertEqual(res, "bad-password")
        self.assertFalse(run.ran("nmcli", "connection", "add"))
        self.assertIsNone(C.password_problem("WPA2", "a" * 64))           # a raw 64-digit hex key
        self.assertIsNone(C.password_problem("WPA2", "eight888"))
        self.assertIn("8 to 63", C.password_problem("WPA2", "x" * 64))

    def test_work_network_user_and_password(self):
        run, seen = self._connect_runner()
        with tempfile.TemporaryDirectory() as d:
            res = C.wifi_connect(run, {"ssid": "Campus", "secure": True, "security": "WPA2 802.1X"}, "pw secret",
                                 d, username="lin.mei", sys_root="/nonexistent")
        self.assertEqual(res, "ok")
        self.assertEqual(seen["text"], "802-1x.password:pw secret\n")
        add = run.ran("nmcli", "connection", "add")[0]
        self.assertIn("wpa-eap", add)
        self.assertEqual(add[add.index("802-1x.identity") + 1], "lin.mei")
        for argv in run.calls:
            self.assertNotIn("pw secret", " ".join(argv))

    def test_wep(self):
        run, seen = self._connect_runner()
        with tempfile.TemporaryDirectory() as d:
            C.wifi_connect(run, {"ssid": "Old", "secure": True, "security": "WEP"}, "abcde", d, sys_root="/x")
        add = run.ran("nmcli", "connection", "add")[0]
        self.assertEqual(add[-4:], ("wifi-sec.key-mgmt", "none", "wifi-sec.wep-key-type", "1"))
        self.assertEqual(seen["text"], "802-11-wireless-security.wep-key0:abcde\n")

    def test_saved_password_no_longer_works(self):
        run, _ = self._connect_runner(known="Tea House 5G:802-11-wireless\n")
        run.answers[("nmcli", "--wait", "25", "connection", "up", "id", "Tea House 5G")] = \
            (4, "", "Error: Connection activation failed: Secrets were required, but not provided")
        res = C.wifi_connect(run, {"ssid": "Tea House 5G", "secure": True, "security": "WPA2"}, sys_root="/x")
        self.assertEqual(res, "needs-password")
        self.assertEqual(run.ran("nmcli", "connection", "delete"), [("nmcli", "connection", "delete", "id", "Tea House 5G")])

    SLOW = "Error: Connection activation failed: 802.1X supplicant took too long to authenticate"
    REFUSED = "Error: Connection activation failed: Secrets were required, but not provided"

    def test_a_slow_network_is_not_a_wrong_password(self):
        net = {"ssid": "Tea House 5G", "secure": True, "security": "WPA2"}
        run, _ = self._connect_runner(up_rc=4, up_err=self.SLOW)
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(C.wifi_connect(run, net, "green tea leaves", d, sys_root="/x"), "timeout")
            run, _ = self._connect_runner(up_rc=4, up_err="Error: something odd")
            self.assertEqual(C.wifi_connect(run, net, "green tea leaves", d, sys_root="/x"), "failed")
        self.assertTrue(run.ran("nmcli", "connection", "delete"), "what this try made goes")
        run, _ = self._connect_runner(known="Tea House 5G:802-11-wireless\n")       # saved, no password typed
        for words, want in ((self.SLOW, "timeout"), ("Error: The base network connection was interrupted", "failed")):
            run.answers[("nmcli", "--wait", "25", "connection", "up", "id", "Tea House 5G")] = (4, "", words)
            self.assertEqual(C.wifi_connect(run, net, sys_root="/x"), want)
            self.assertFalse(run.ran("nmcli", "connection", "delete"), "the saved network stays")

    def _saved_network(self, up_rc, up_err=""):
        """A network that is saved already, and a password typed for it. `book` is what stays saved."""
        book = {"old-1": "Tea House 5G", "cable": "Wired connection 1"}
        run, _ = self._connect_runner(up_rc=up_rc, up_err=up_err, known="Tea House 5G:802-11-wireless\n")

        def add(_argv, _stdin):
            book["new-2"] = "Tea House 5G"
            return (0, "added")

        def delete(argv, _stdin):
            for u in [u for u, name in book.items() if argv[3:] in (("uuid", u), ("id", name))]:
                del book[u]
            return (0, "")
        run.answers[("nmcli", "-t", "-f", "UUID,NAME,TYPE", "connection", "show")] = lambda *_a: (
            0, "".join("%s:%s:%s\n" % (u, n, "802-3-ethernet" if u == "cable" else "802-11-wireless")
                       for u, n in book.items()))
        run.answers[("nmcli", "connection", "add")] = add
        run.answers[("nmcli", "connection", "delete")] = delete
        with tempfile.TemporaryDirectory() as d:
            res = C.wifi_connect(run, {"ssid": "Tea House 5G", "secure": True, "security": "WPA2"},
                                 "green tea leaves", d, sys_root="/x")
        self.assertIn("uuid", run.ran("nmcli", "--wait", "25", "connection", "up")[0])
        self.assertIn("new-2", run.ran("nmcli", "--wait", "25", "connection", "up")[0], "the new one is tried")
        return res, sorted(book)

    def test_a_saved_network_survives_a_failed_try(self):
        self.assertEqual(self._saved_network(4, self.SLOW), ("timeout", ["cable", "old-1"]))
        self.assertEqual(self._saved_network(4, self.REFUSED), ("wrong-password", ["cable", "old-1"]))
        self.assertEqual(self._saved_network(0), ("ok", ["cable", "new-2"]))      # it works: the new one replaces it

    def test_join_reasons(self):
        R = C.Result
        self.assertEqual(C.join_reason(R(4, "", self.SLOW)), "timeout")
        self.assertEqual(C.join_reason(R(10, "", "Error: No network with SSID 'x' found.")), "not-found")
        self.assertEqual(C.join_reason(R(124, "", "")), "timeout")
        self.assertEqual(C.join_reason(R(4, "", "Error: Connection activation failed: (7) Secrets were required")),
                         "wrong-password")
        self.assertEqual(C.join_reason(R(4, "", "something odd")), "failed")
        for reason in ("wrong-password", "not-found", "radio-off", "hard-blocked", "timeout", "failed", "?"):
            words = C.join_words(reason, "Tea House")
            self.assertTrue(words and "%s" not in words and "nmcli" not in words.lower())

    def _rfkill(self, root, soft, hard, kind="wlan"):
        d = os.path.join(root, "sys", "class", "rfkill", "rfkill0")
        os.makedirs(d, exist_ok=True)
        for name, val in (("type", kind), ("soft", soft), ("hard", hard)):
            with open(os.path.join(d, name), "w") as f:
                f.write("%s\n" % val)

    def test_airplane_key(self):
        with tempfile.TemporaryDirectory() as root:
            self._rfkill(root, 0, 1)
            self.assertEqual(C.rfkill_state("wlan", root), {"soft": False, "hard": True})
            run = FakeRunner({("nmcli",): (0, "")})
            self.assertEqual(C.set_wifi(run, True, root), "hard-blocked")
            self.assertFalse(run.ran("nmcli"))
            self.assertEqual(C.wifi_connect(run, {"ssid": "x", "secure": False}, sys_root=root), "hard-blocked")
            run = FakeRunner({("nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device"): (0, NMCLI_DEVICES),
                              ("nmcli", "-t", "-f", "WIFI", "radio"): (0, "enabled\n")})
            s = C.network_summary(run, root)
            self.assertEqual(s["wifi_blocked"], "hard")
            self.assertFalse(s["wifi_on"])
            self.assertIsNone(C.rfkill_state("bluetooth", root))

    def test_soft_block_is_lifted(self):
        with tempfile.TemporaryDirectory() as root:
            self._rfkill(root, 1, 0)
            run = FakeRunner({("nmcli",): (0, ""), ("rfkill",): (0, "")})
            self.assertEqual(C.set_wifi(run, True, root), "ok")
            self.assertEqual(run.calls[0], ("rfkill", "unblock", "wlan"))
            self.assertEqual(run.calls[1], ("nmcli", "radio", "wifi", "on"))
            self.assertEqual(C.set_wifi(FakeRunner(), False, root), "failed")

    def test_list_marks_saved_networks_and_forget(self):
        nets = C.parse_wifi_list(NMCLI_WIFI, known={"Jade:Garden"})
        self.assertTrue([n for n in nets if n["ssid"] == "Jade:Garden"][0]["known"])
        self.assertFalse([n for n in nets if n["ssid"] == "Moon Gate"][0]["known"])
        self.assertFalse(C.parse_wifi_list(" :Cafe:50:OWE\n")[0]["secure"])
        run = FakeRunner({("nmcli", "connection", "delete"): (0, "")})
        self.assertTrue(C.wifi_forget(run, "Jade:Garden"))
        self.assertEqual(run.calls, [("nmcli", "connection", "delete", "id", "Jade:Garden")])
        run = FakeRunner({("nmcli", "-t", "-f", "DEVICE,TYPE", "device"): (0, "wlan0:wifi\nlo:loopback\n"),
                          ("nmcli", "device", "disconnect"): (0, "")})
        self.assertTrue(C.wifi_disconnect(run))
        self.assertEqual(run.calls[-1], ("nmcli", "device", "disconnect", "wlan0"))


class Bluetooth(unittest.TestCase):
    def test_state(self):
        run = FakeRunner({("bluetoothctl", "show"): (0, BT_SHOW_ON),
                          ("bluetoothctl", "devices", "Connected"): (0, "Device AA:BB:CC:DD:EE:FF Ink Buds\n")})
        self.assertEqual(C.bluetooth_state(run), {"on": True, "connected": ["Ink Buds"]})

    def test_no_adapter(self):
        run = FakeRunner({("bluetoothctl", "show"): (1, "No default controller available\n")})
        self.assertIsNone(C.bluetooth_state(run))
        self.assertIsNone(C.bluetooth_state(FakeRunner({("bluetoothctl",): (124, "", "timed out")})))

    def test_power_on_unblocks_rfkill(self):
        tries = []

        def power(argv, stdin):
            tries.append(argv)
            return C.Result(1 if len(tries) == 1 else 0, "Failed to set power on: org.bluez.Error.Blocked", "")
        run = FakeRunner({("bluetoothctl", "power"): power, ("rfkill",): (0, "")})
        self.assertTrue(C.set_bluetooth(run, True))
        self.assertEqual(run.ran("rfkill"), [("rfkill", "unblock", "bluetooth")])


class Power(unittest.TestCase):
    def test_parse_list(self):
        self.assertEqual(C.parse_moonphase_list(MOONPHASE_LIST),
                         {"current": "half", "available": ["crescent", "half"], "held": ""})
        coloured = "  \x1b[38;2;95;163;126m● Crescent\x1b[0m (power saver)"
        # moonphase colours only the name; the marker comes first, so strip and parse still work
        self.assertEqual(C.parse_moonphase_list("  ● \x1b[1mGibbous\x1b[0m (performance)")["current"], "gibbous")
        # moonphase says when Gibbous is held back (on a lap, too hot); the phase is still read.
        held = "  ○ Half Moon (balanced)\n  ● Gibbous (performance) - held back: the computer is too hot\n"
        self.assertEqual(C.parse_moonphase_list(held),
                         {"current": "gibbous", "available": ["half", "gibbous"], "held": "the computer is too hot"})
        self.assertEqual(C.parse_moonphase_list(coloured.replace("\x1b[38;2;95;163;126m", ""))["current"], "crescent")

    def test_state_and_set(self):
        run = FakeRunner({("moonphase", "list"): (0, MOONPHASE_LIST), ("moonphase", "gibbous"): (0, "")})
        self.assertEqual(C.power_state(run)["current"], "half")
        self.assertTrue(C.set_power(run, "gibbous"))
        with self.assertRaises(ValueError):
            C.set_power(run, "performance; rm -rf /")

    def test_missing_ppd(self):
        self.assertIsNone(C.power_state(FakeRunner({("moonphase",): (1, "", "power-profiles-daemon is not running")})))


    def test_shown_names_are_plain_and_the_tools_words_stay(self):
        self.assertEqual([(k, n) for k, n, _d in C.PHASES],
                         [("crescent", "Quiet"), ("half", "Balanced"), ("gibbous", "Full speed")])
        self.assertTrue(all(len(p) == 3 and p[2] for p in C.PHASES))


class Toggles(unittest.TestCase):
    def test_dnd(self):
        run = FakeRunner({("makoctl", "mode"): (0, "default\ndo-not-disturb\n")})
        self.assertTrue(C.dnd_state(run))
        run = FakeRunner({("makoctl",): (0, "default\n")})
        self.assertFalse(C.dnd_state(run))
        C.set_dnd(run, True)
        C.set_dnd(run, False)
        bar = ("pkill", "-RTMIN+10", "-x", "waybar")          # the bar's bell follows, told once per change
        self.assertEqual(run.calls[-4:], [("makoctl", "mode", "-a", "do-not-disturb"), bar,
                                          ("makoctl", "mode", "-r", "do-not-disturb"), bar])
        self.assertIsNone(C.dnd_state(FakeRunner()))
        run = FakeRunner()
        self.assertFalse(C.set_dnd(run, True))
        self.assertFalse(run.ran("pkill"), "nothing changed: nothing to tell")

    def test_game_mode_is_not_the_persons_switch(self):
        run = FakeRunner({("makoctl", "mode"): (0, "default\nyutu-game\n")})
        self.assertEqual(C.notice_state(run), {"dnd": False, "game": True})
        self.assertIs(C.dnd_state(run), False)
        self.assertIsNone(C.notice_state(FakeRunner()))

    def test_dark(self):
        run = FakeRunner({("gsettings", "get"): (0, "'prefer-dark'\n"), ("gsettings", "set"): (0, "")})
        self.assertTrue(C.dark_state(run))
        C.set_dark(run, False)
        self.assertEqual(run.calls[-1][-1], "prefer-light")

    def test_dark_is_the_looks_own_setting(self):
        show = ("moonmirror", "show", "appearance.mode")
        run = FakeRunner({("gsettings", "get"): (0, "'prefer-dark'\n"), ("gsettings", "set"): (0, ""),
                          show: (0, '"light"\n'), ("moonmirror", "set"): (0, "")})
        self.assertIs(C.dark_state(run), False)                       # the look decides, not the apps' hint
        self.assertTrue(C.set_dark(run, True))
        self.assertTrue(C.set_dark(run, False))
        self.assertEqual(run.ran("moonmirror", "set"), [("moonmirror", "set", "appearance.mode", "dark"),
                                                        ("moonmirror", "set", "appearance.mode", "light")])
        self.assertFalse(run.ran("gsettings"))
        run.answers[show] = (0, '"auto"\n')                           # automatic stays automatic: the hint, as before
        run.calls.clear()
        self.assertTrue(C.dark_state(run))
        C.set_dark(run, False)
        self.assertFalse(run.ran("moonmirror", "set"))
        self.assertEqual(run.calls[-1][-1], "prefer-light")

    def test_game(self):
        run = FakeRunner({("moonmirror", "game", "status"): (0, "game mode ON; held by: manual\n"),
                          ("moonmirror", "game"): (0, "")})
        self.assertTrue(C.game_state(run))
        C.set_game(run, False)
        self.assertEqual(run.calls[-1], ("moonmirror", "game", "off"))
        self.assertIsNone(C.game_state(FakeRunner()))

    def test_game_menu(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"XDG_RUNTIME_DIR": tmp}
            run = FakeRunner(installed={"yutu-terrace", "moonmirror"})
            home = C.home_module()
            self.assertEqual(C.live_state_path(env), home.live_path(env))
            self.assertIsNone(C.live_state_path({}))
            self.assertIsNone(C.live_state_path({"XDG_RUNTIME_DIR": "run"}))
            self.assertIs(C.game_menu_state(run, env), False, "no live file: the desktop")
            home.update_live(env, mode="menu", menu="shown", covering=True)
            self.assertIs(C.game_menu_state(run, env), True)
            home.update_live(env, mode="desktop")                 # the menu shown over the desktop is not the mode
            self.assertIs(C.game_menu_state(run, env), False)
            for have in ({"yutu-terrace"}, {"moonmirror"}, set()):
                self.assertIsNone(C.game_menu_state(FakeRunner(installed=have), env), have)
            self.assertTrue(C.set_game_menu(run, True))
            self.assertTrue(C.set_game_menu(run, False))
            self.assertEqual(run.spawned, [("moonmirror", "home", "menu"), ("moonmirror", "home", "desktop")])
            self.assertEqual(run.calls, [], "detached: the panel's worker never waits for a switch")

    def test_mic(self):
        run = FakeRunner({("wpctl", "get-volume", C.SOURCE): (0, "Volume: 1.00 [MUTED]\n")})
        self.assertFalse(C.mic_state(run))


class Session(unittest.TestCase):
    def test_lock_prefers_yutu_idle(self):
        run = FakeRunner({("yutu-idle", "lock"): (0, "")}, installed={"yutu-idle"})
        self.assertTrue(C.lock(run))
        self.assertEqual(run.calls, [("yutu-idle", "lock")])
        run = FakeRunner({("loginctl",): (0, "")})
        C.lock(run)
        self.assertEqual(run.calls, [("loginctl", "lock-session")])

    def test_power_actions(self):
        run = FakeRunner({("systemctl",): (0, "")})
        for what in ("suspend", "restart", "shutdown"):
            self.assertTrue(C.power_action(run, what))
        self.assertEqual([c[1] for c in run.calls], ["suspend", "reboot", "poweroff"])
        with self.assertRaises(KeyError):
            C.power_action(run, "halt")

    def test_log_out(self):
        run = FakeRunner({("hyprctl",): (0, "ok")})
        self.assertTrue(C.power_action(run, "logout"))
        self.assertEqual(run.calls, [("hyprctl", "dispatch", "hl.dsp.exit()")])
        run = FakeRunner(installed={"hyprshutdown"})
        self.assertTrue(C.log_out(run))
        self.assertEqual(run.spawned, [("hyprshutdown",)])

    def _battery(self, root, **files):
        d = os.path.join(root, "sys", "class", "power_supply", "BAT0")
        os.makedirs(d, exist_ok=True)
        ac = os.path.join(root, "sys", "class", "power_supply", "ACAD")
        os.makedirs(ac, exist_ok=True)
        with open(os.path.join(ac, "type"), "w") as f:
            f.write("Mains\n")
        for k, v in dict({"type": "Battery"}, **files).items():
            with open(os.path.join(d, k), "w") as f:
                f.write("%s\n" % v)

    def test_battery_time_left(self):
        with tempfile.TemporaryDirectory() as root:
            self._battery(root, capacity=82, status="Discharging", energy_now=41000000, energy_full=50000000,
                          power_now=13000000)
            b = C.battery(root)
            self.assertEqual(b, {"percent": 82, "state": "discharging", "minutes": 189})
            self.assertEqual(C.battery_words(b), "82%, about 3 h 9 min left")
        with tempfile.TemporaryDirectory() as root:
            self._battery(root, capacity=50, status="Charging", charge_now=2000000, charge_full=4000000,
                          current_now=2000000)
            b = C.battery(root)
            self.assertEqual((b["state"], b["minutes"]), ("charging", 60))
            self.assertEqual(C.battery_words(b), "50%, charging, full in 1 h")
        with tempfile.TemporaryDirectory() as root:
            self._battery(root, capacity=100, status="Not charging")
            self.assertEqual(C.battery_words(C.battery(root)), "100%, fully charged")
        with tempfile.TemporaryDirectory() as root:
            self._battery(root, capacity=40, status="Discharging", energy_now=1, power_now=0)
            self.assertEqual(C.battery_words(C.battery(root)), "40% battery")       # rate not known yet
        self.assertIsNone(C.battery("/nonexistent"))
        self.assertEqual(C.battery_words(None), "")

    def test_mouse_battery_is_not_the_laptop(self):
        with tempfile.TemporaryDirectory() as root:
            self._battery(root, capacity=30, status="Discharging", scope="Device")
            self.assertIsNone(C.battery(root))

    def test_battery_label(self):
        run = FakeRunner({("yutu-idle", "battery-label"): (0, "Battery 82%\n")}, installed={"yutu-idle"})
        self.assertEqual(C.battery_label(run), "Battery 82%")
        self.assertEqual(C.battery_label(FakeRunner()), "")


class Notifications(unittest.TestCase):
    def test_old_json_history(self):
        js = ('{"type": "aa{sv}", "data": [[{"app-name": {"type": "s", "data": "Tea Timer"}, "summary": '
              '{"type": "s", "data": "Tea is ready"}, "body": {"type": "s", "data": "<b>Oolong</b> 3 min"}}, '
              '{"summary": {"type": "s", "data": ""}, "body": {"type": "s", "data": ""}}]]}')
        self.assertEqual(C.parse_mako_history(js), [{"app": "Tea Timer", "summary": "Tea is ready",
                                                     "body": "Oolong 3 min"}])

    def test_text_history(self):
        text = "Notification 7: Download done\n  App name: Files\n  Urgency: normal\n" \
               "Notification 6: Battery low\n  App name: yutu-idle\n"
        notes = C.parse_mako_history(text, limit=1)
        self.assertEqual(notes, [{"app": "Files", "summary": "Download done", "body": ""}])

    def test_history_and_dismiss(self):
        run = FakeRunner({("makoctl", "history"): (0, ""), ("makoctl", "dismiss"): (0, "")})
        self.assertEqual(C.notification_history(run), [])
        self.assertIsNone(C.notification_history(FakeRunner()))
        self.assertTrue(C.dismiss_notifications(run))
        self.assertEqual(run.calls[-1], ("makoctl", "dismiss", "--all"))

    JSON = ('[{"id": 9, "app_name": "Files", "summary": "Copy done", "body": "Two\\nlines", "urgency": 1},'
            ' {"id": 8, "app_name": "Power", "summary": "Battery low", "body": "5% left", "urgency": 2}]')

    def test_history_asks_for_the_message_too(self):
        text = "Notification 9: Copy done\n  App name: Files\n"
        run = FakeRunner({("makoctl", "history", "-j"): (0, self.JSON), ("makoctl", "history"): (0, text)})
        self.assertEqual(C.notification_history(run)[0], {"app": "Files", "summary": "Copy done", "body": "Two lines"})
        plain = [{"app": "Files", "summary": "Copy done", "body": ""}]
        for answer in ((1, "", "unknown option"), (0, text), (0, "[{broken")):     # an older one: the words, as before
            run.answers[("makoctl", "history", "-j")] = answer
            self.assertEqual(C.notification_history(run), plain, answer)

    def test_the_message_shows_letters_not_codes(self):
        body = ("<b>It&apos;s</b> ready &amp; hot: a &lt; b, &quot;now&quot; &#39;x&#39;&#10;&amp;lt; "
                "https://tea.example/?a=1&copy=2 R&D")
        js = json.dumps([{"id": 1, "app_name": "Tea &amp; Co", "summary": "A &amp; B", "body": body}])
        run = FakeRunner({("makoctl", "history", "-j"): (0, js)})
        self.assertEqual(C.notification_history(run), [{
            "app": "Tea &amp; Co", "summary": "A &amp; B",             # plain text: shown as it was sent
            "body": "It's ready & hot: a < b, \"now\" 'x' &lt; https://tea.example/?a=1&copy=2 R&D"}])

    def test_history_is_not_cut_short(self):
        text = "".join("Notification %d: Note %d\n" % (i, i) for i in range(30))
        self.assertEqual(len(C.parse_mako_history(text)), 30)
        self.assertEqual(len(C.notification_history(FakeRunner({("makoctl", "history"): (0, text)}))), 30)

    def test_what_is_on_the_screen(self):
        run = FakeRunner({("makoctl", "list", "-j"): (0, self.JSON), ("makoctl", "mode"): (0, "default\n"),
                          ("makoctl", "history", "-j"): (0, self.JSON.replace('"id": 8', '"id": 7'))})
        got = C.notification_lists(run)
        self.assertEqual(got["on_screen"], 2)
        self.assertEqual([n["summary"] for n in got["notes"]], ["Copy done", "Battery low", "Battery low"],
                         "the one that closed between the two reads is there once")
        for mode in ("do-not-disturb", "yutu-game"):
            run.answers[("makoctl", "mode")] = (0, "default\n%s\n" % mode)
            got = C.notification_lists(run)
            self.assertEqual((got["on_screen"], len(got["notes"])), (1, 3), "hidden ones wait in the list, unseen")
        run.answers[("makoctl", "list", "-j")] = (0, "[]")
        self.assertEqual(C.notification_lists(run)["on_screen"], 0)
        self.assertIsNone(C.notification_lists(FakeRunner()))


class SoundInputs(unittest.TestCase):
    def test_inputs_and_mic_volume(self):
        run = FakeRunner({("wpctl", "status"): (0, WPCTL_STATUS), ("wpctl",): (0, "")})
        self.assertEqual([i["id"] for i in C.inputs(run)], [55])
        self.assertTrue(C.set_input(run, 55))
        C.set_mic_volume(run, 140)
        self.assertIn(("wpctl", "set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SOURCE@", "100%"), run.calls)
        self.assertIsNone(C.inputs(FakeRunner()))

    def test_display_settings_opens_the_page_with_text_size(self):
        run = FakeRunner()
        self.assertTrue(C.open_display_settings(run))
        self.assertEqual(run.spawned, [("moonmirror", "open", "colors")])


class Caps(unittest.TestCase):
    def test_from_hyprland(self):
        js = '{"mice": [], "keyboards": [{"name": "virtual", "capsLock": false, "main": false},' \
             ' {"name": "at-translated", "capsLock": true, "main": true}]}'
        self.assertTrue(C.caps_lock(FakeRunner({("hyprctl",): (0, js)})))

    def test_from_leds(self):
        with tempfile.TemporaryDirectory() as root:
            led = os.path.join(root, "sys", "class", "leds", "input3::capslock")
            os.makedirs(led)
            with open(os.path.join(led, "brightness"), "w") as f:
                f.write("0\n")
            self.assertFalse(C.caps_lock(FakeRunner(), root))
            with open(os.path.join(led, "brightness"), "w") as f:
                f.write("1\n")
            self.assertTrue(C.caps_lock(FakeRunner(), root))
            self.assertIsNone(C.caps_lock(FakeRunner(), os.path.join(root, "none")))


class Osd(unittest.TestCase):
    def test_volume_up(self):
        run = FakeRunner({("wpctl", "set-mute"): (0, ""), ("wpctl", "set-volume"): (0, ""),
                          ("wpctl", "get-volume"): (0, "Volume: 1.05\n")})
        self.assertEqual(C.osd_action(run, "volume", "up"), {"kind": "volume", "level": 100, "muted": False})

    def test_brightness_without_backlight_shows_nothing(self):
        run = FakeRunner({("brightnessctl",): (1, "", "not found")})
        self.assertIsNone(C.osd_action(run, "brightness", "down"))

    def test_mic(self):
        run = FakeRunner({("wpctl", "set-mute"): (0, ""), ("wpctl", "get-volume"): (0, "Volume: 1.00 [MUTED]\n")})
        self.assertEqual(C.osd_action(run, "mic", "mute"), {"kind": "mic", "muted": True})

    def test_unknown(self):
        with self.assertRaises(ValueError):
            C.osd_action(FakeRunner(), "fan", "up")

    def test_snapshot_survives_nothing_installed(self):
        snap = C.snapshot(FakeRunner())
        self.assertIsNone(snap["volume"])
        self.assertIsNone(snap["network"])
        self.assertEqual(snap["battery"], "")


class RealRunner(unittest.TestCase):
    def test_missing_program(self):
        r = C.Runner()(["yutu-quick-no-such-tool-xyz"])
        self.assertEqual(r.rc, 127)

    def test_timeout_and_output(self):
        run = C.Runner(timeout=0.5)
        self.assertEqual(run(["sleep", "3"]).rc, 124)
        self.assertEqual(run(["sh", "-c", "echo hi"]).out, "hi\n")


if __name__ == "__main__":
    unittest.main()
