"""The Wi-Fi page, one state at a time (build #13): no Wi-Fi chip, Wi-Fi off, airplane mode (hard and soft
block), searching, nothing in range, and connected. Each has its own plain words and only the controls that
can do something. Also the rfkill switches read from sysfs when the page opens."""

import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

from quickmoon import app as A  # noqa: E402
from quickmoon import commands as C  # noqa: E402

ON = {"wifi_device": True, "wifi_on": True, "wifi_ssid": None, "wired": False, "wifi_blocked": None}
NETS = [{"ssid": "Moon Gate", "signal": 80, "active": False, "security": "WPA2", "secure": True, "known": False},
        {"ssid": "Tea House", "signal": 60, "active": False, "security": "WPA2", "secure": True, "known": True}]


def rfkill_dir(root, soft, hard, kind="wlan", name="rfkill0"):
    d = os.path.join(root, "sys", "class", "rfkill", name)
    os.makedirs(d, exist_ok=True)
    for key, val in (("type", kind), ("soft", soft), ("hard", hard)):
        with open(os.path.join(d, key), "w") as f:
            f.write("%s\n" % val)


class WifiStates(unittest.TestCase):
    def test_no_wifi_chip_keeps_the_wave1_words(self):
        v = A.wifi_view(dict(ON, wifi_device=False, wired=True))
        self.assertEqual(v["state"], "no-wifi")
        self.assertEqual(v["title"], "Network")
        self.assertEqual(v["note"], "This computer has no Wi-Fi. You're connected by cable.")
        self.assertFalse(v["switch"] or v["rescan"] or v["again"] or v["spinner"] or v["list"])

    def test_wifi_off(self):
        v = A.wifi_view(dict(ON, wifi_on=False), nets=NETS)
        self.assertEqual(v["state"], "off")
        self.assertEqual(v["note"], "Wi-Fi is off. Turn it on to see networks.")
        self.assertTrue(v["switch"])
        self.assertFalse(v["switch_on"])
        self.assertFalse(v["rescan"] or v["again"] or v["spinner"] or v["list"])

    def test_airplane_hard_block_has_no_switch(self):
        v = A.wifi_view(dict(ON, wifi_on=False, wifi_blocked="hard"))
        self.assertEqual(v["state"], "airplane-hard")
        self.assertEqual(v["note"], "Airplane mode is on. Press the airplane key (often F12, or Fn with the key "
                                    "showing a plane) to turn Wi-Fi back on.")
        self.assertFalse(v["switch"])                           # it could not turn Wi-Fi on: not shown
        self.assertFalse(v["rescan"] or v["again"] or v["spinner"] or v["list"])

    def test_airplane_soft_block_offers_the_switch(self):
        v = A.wifi_view(dict(ON, wifi_on=False, wifi_blocked="soft"))
        self.assertEqual(v["state"], "airplane-soft")
        self.assertEqual(v["note"], C.AIRPLANE_WORDS)
        self.assertTrue(v["switch"])
        self.assertFalse(v["switch_on"])

    def test_searching(self):
        v = A.wifi_view(ON, search="searching")
        self.assertEqual(v["state"], "searching")
        self.assertEqual(v["note"], "Looking for networks...")
        self.assertTrue(v["spinner"] and v["switch"] and v["switch_on"])
        self.assertFalse(v["again"])
        # before the first network read the page searches too (and does not say "off")
        self.assertEqual(A.wifi_view(None, search="searching", wifi_known=False)["state"], "searching")

    def test_none_in_range(self):
        v = A.wifi_view(ON, search="done", nets=[])
        self.assertEqual(v["state"], "none")
        self.assertEqual(v["note"], "No Wi-Fi networks in range.")
        self.assertTrue(v["again"])                             # the "Search again" button
        self.assertFalse(v["spinner"] or v["list"] or v["rescan"])

    def test_scan_failed(self):
        v = A.wifi_view(ON, search="failed")
        self.assertEqual(v["state"], "failed")
        self.assertTrue(v["again"])
        self.assertNotIn("nmcli", v["note"].lower())

    def test_connected_on_top_with_tick(self):
        nets = A.connected_first(NETS, "Tea House")
        self.assertEqual(nets[0]["ssid"], "Tea House")
        self.assertTrue(nets[0]["active"])
        self.assertFalse(nets[1]["active"])
        self.assertEqual(A.wifi_line(nets[0]), "Connected")
        v = A.wifi_view(dict(ON, wifi_ssid="Tea House"), nets=nets)
        self.assertEqual(v["state"], "connected")
        self.assertTrue(v["list"] and v["switch_on"] and v["rescan"])
        self.assertEqual(v["note"], "")
        self.assertEqual(A.wifi_view(ON, nets=NETS)["state"], "list")

    def test_connected_first_trusts_the_scan_and_adds_a_missed_one(self):
        marked = [dict(NETS[0]), dict(NETS[1], active=True)]
        self.assertEqual(A.connected_first(marked, "Tea House 1")[0]["ssid"], "Tea House")   # scan wins
        nets = A.connected_first(NETS, "Hidden Pavilion")       # in use but missed by the scan
        self.assertEqual(nets[0]["ssid"], "Hidden Pavilion")
        self.assertTrue(nets[0]["active"])
        self.assertIsNone(nets[0]["signal"])                    # never a made-up strength or lock
        self.assertIsNone(nets[0]["secure"])
        seen = [dict(NETS[0], ssid="Hidden Pavilion", signal=41)]
        nets = A.connected_first(NETS, "Hidden Pavilion", seen)
        self.assertEqual((nets[0]["signal"], nets[0]["secure"], nets[0]["active"]), (41, True, True))
        self.assertEqual(len(nets), 3)
        self.assertEqual(A.connected_first([], None), [])
        self.assertFalse(NETS[1]["active"])                     # the input is not changed

    def test_joining_line_replaces_the_list_note(self):
        v = A.wifi_view(ON, nets=NETS, doing="Joining Moon Gate")
        self.assertEqual(v["note"], "Joining Moon Gate")
        self.assertTrue(v["spinner"])


    def test_no_answer_is_not_off(self):
        for n in (None, dict(ON, wifi_on=False, wifi_answers=False)):
            v = A.wifi_view(n)
            self.assertEqual((v["state"], v["title"], v["note"]), ("silent", "Wi-Fi", A.WIFI_FAILED_WORDS))
            self.assertTrue(v["again"])
            self.assertFalse(v["switch"] or v["list"] or v["spinner"])

    def test_cable_is_mentioned(self):
        cable = dict(ON, wired=True)
        self.assertEqual(A.wifi_view(cable, nets=NETS)["note"], "You're connected by cable.")
        self.assertEqual(A.wifi_view(dict(cable, internet="none"), nets=NETS)["note"],
                         "You're connected by cable. There is no internet right now.")
        v = A.wifi_view(dict(cable, wifi_device=False, internet="portal"))
        self.assertIn("sign in", v["note"])
        self.assertTrue(v["sign_in"])

    def test_connected_line_says_what_the_service_knows(self):
        net = dict(NETS[1], active=True)
        self.assertEqual([A.wifi_line(net, w) for w in ("full", None, "limited", "none", "portal")],
                         ["Connected", "Connected", "Connected, no internet", "Connected, no internet",
                          "Sign in needed"])
        self.assertEqual(A.wifi_line(NETS[1], "none"), "Saved")        # only the one in use


class RfkillOnOpen(unittest.TestCase):
    def test_hard_and_soft(self):
        with tempfile.TemporaryDirectory() as root:
            rfkill_dir(root, 0, 1)
            n = C.with_rfkill(dict(ON, wifi_ssid="Tea House"), C.rfkill_state("wlan", root))
            self.assertEqual(n["wifi_blocked"], "hard")
            self.assertFalse(n["wifi_on"])
            self.assertIsNone(n["wifi_ssid"])
            rfkill_dir(root, 1, 0)
            rfkill_dir(root, 1, 0, kind="bluetooth", name="rfkill1")   # every radio off: airplane mode
            n = C.with_rfkill(ON, C.rfkill_state("wlan", root), C.rfkill_state("bluetooth", root))
            self.assertEqual(n["wifi_blocked"], "soft")
            self.assertEqual(A.wifi_view(n)["state"], "airplane-soft")
            rfkill_dir(root, 0, 0, kind="bluetooth", name="rfkill1")
            rfkill_dir(root, 0, 0)
            n = C.with_rfkill(dict(ON, wifi_blocked="hard"), C.rfkill_state("wlan", root))
            self.assertIsNone(n["wifi_blocked"])                # the key was pressed again
            self.assertTrue(n["wifi_on"])

    def test_wifi_switched_off_is_not_airplane_mode(self):
        """NetworkManager's Wi-Fi switch soft-blocks the Wi-Fi radio alone: that is "Wi-Fi is off" (switch
        shown, off), not the airplane words."""
        with tempfile.TemporaryDirectory() as root:
            rfkill_dir(root, 1, 0)
            rfkill_dir(root, 0, 0, kind="bluetooth", name="rfkill1")
            n = C.with_rfkill(dict(ON, wifi_ssid="Tea House"), C.rfkill_state("wlan", root),
                              C.rfkill_state("bluetooth", root))
            self.assertIsNone(n["wifi_blocked"])
            self.assertFalse(n["wifi_on"])
            self.assertIsNone(n["wifi_ssid"])
            v = A.wifi_view(n)
            self.assertEqual(v["state"], "off")
            self.assertEqual(v["note"], A.WIFI_OFF_WORDS)
            self.assertTrue(v["switch"])
            # no Bluetooth radio at all: still just "Wi-Fi is off"
            self.assertEqual(A.wifi_view(C.with_rfkill(ON, {"soft": True, "hard": False}))["state"], "off")

    def test_network_summary_reads_both_switches(self):
        with tempfile.TemporaryDirectory() as root:
            rfkill_dir(root, 1, 0)
            rfkill_dir(root, 1, 0, kind="bluetooth", name="rfkill1")

            class R:
                def __init__(self, out):
                    self.rc, self.out, self.err = 0, out, ""

            def run(cmd, **_k):
                return R("wlan0:wifi:disconnected:\n") if "device" in cmd else R("disabled\n")
            s = C.network_summary(run, sys_root=root)
            self.assertEqual(s["wifi_blocked"], "soft")

    def test_any_blocked_wlan_counts(self):
        with tempfile.TemporaryDirectory() as root:
            rfkill_dir(root, 0, 0, name="rfkill0")
            rfkill_dir(root, 0, 0, kind="bluetooth", name="rfkill1")
            rfkill_dir(root, 1, 0, name="rfkill2")              # e.g. the laptop's own switch plus the chip's
            self.assertEqual(C.rfkill_state("wlan", root), {"soft": True, "hard": False})

    def test_no_rfkill_leaves_it(self):
        self.assertEqual(C.with_rfkill(ON, None), ON)
        self.assertIsNone(C.with_rfkill(None, {"soft": True, "hard": False}))
        with tempfile.TemporaryDirectory() as root:
            self.assertIsNone(C.rfkill_state("wlan", root))


if __name__ == "__main__":
    unittest.main()
