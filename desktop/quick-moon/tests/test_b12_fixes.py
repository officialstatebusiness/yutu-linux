"""Build #12 click-test fixes that need no GTK: start-up without the desktop portal, the plain words on the
network, Bluetooth and sound pages, the Bluetooth hardware check, and the service's start-up limits."""

import os
import re
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

from quickmoon import app as A  # noqa: E402
from quickmoon import commands as C  # noqa: E402

WIRED = {"wifi_device": False, "wifi_on": False, "wifi_ssid": None, "wired": True, "wifi_blocked": None}


class PortalEnv(unittest.TestCase):
    def test_set_and_put_back(self):
        env = {"PATH": "/usr/bin"}
        saved = A.portal_off(env)
        self.assertEqual(env["GDK_DEBUG"], "no-portals")
        self.assertEqual(env["ADW_DISABLE_PORTAL"], "1")
        A.restore_env(env, saved)
        self.assertEqual(env, {"PATH": "/usr/bin"})

    def test_keeps_other_gdk_flags(self):
        env = {"GDK_DEBUG": "events"}
        saved = A.portal_off(env)
        self.assertEqual(env["GDK_DEBUG"], "events,no-portals")
        A.restore_env(env, saved)
        self.assertEqual(env["GDK_DEBUG"], "events")
        env = {"GDK_DEBUG": "no-portals"}
        A.portal_off(env)
        self.assertEqual(env["GDK_DEBUG"], "no-portals")


class NetworkPage(unittest.TestCase):
    def test_wired_only(self):
        v = A.network_page(WIRED)
        self.assertFalse(v["wifi"])
        self.assertEqual(v["title"], "Network")
        self.assertEqual(v["note"], "This computer has no Wi-Fi. You're connected by cable.")

    def test_no_wifi_no_cable(self):
        v = A.network_page(dict(WIRED, wired=False))
        self.assertFalse(v["wifi"])
        self.assertIn("no network cable", v["note"])

    def test_wifi_keeps_the_list(self):
        self.assertTrue(A.network_page(dict(WIRED, wifi_device=True))["wifi"])
        self.assertTrue(A.network_page(None, wifi_known=False)["wifi"])     # not read yet: keep looking

    def test_network_manager_silent(self):
        v = A.network_page(None)
        self.assertFalse(v["wifi"])
        self.assertEqual((v["title"], v["note"]), ("Wi-Fi", "Wi-Fi isn't answering right now. Try searching again."))
        self.assertTrue(A.wifi_view(None)["again"], "and the button that does it")


class BluetoothWords(unittest.TestCase):
    def test_absent(self):
        self.assertEqual(A.bt_absent_note(False, False), "This computer has no Bluetooth.")
        self.assertEqual(A.bt_absent_note(True, False), "This computer has no Bluetooth.")
        # a radio the kernel sees is never called "no Bluetooth"
        self.assertNotIn("no Bluetooth", A.bt_absent_note(True, True))
        self.assertIn("starting", A.bt_absent_note(False, True))

    def test_hardware_from_sys(self):
        root = tempfile.mkdtemp()
        try:
            self.assertFalse(C.bluetooth_hardware(root))
            os.makedirs(os.path.join(root, "sys/class/bluetooth"))
            self.assertFalse(C.bluetooth_hardware(root))
            os.makedirs(os.path.join(root, "sys/class/bluetooth/hci0"))
            self.assertTrue(C.bluetooth_hardware(root))
            shutil.rmtree(os.path.join(root, "sys/class/bluetooth/hci0"))
            rf = os.path.join(root, "sys/class/rfkill/rfkill1")
            os.makedirs(rf)
            for name, value in (("type", "bluetooth"), ("soft", "1"), ("hard", "0")):
                with open(os.path.join(rf, name), "w") as f:
                    f.write(value + "\n")
            self.assertTrue(C.bluetooth_hardware(root))              # blocked radio: still hardware
        finally:
            shutil.rmtree(root)


class SoundNames(unittest.TestCase):
    def test_stand_ins_left_out(self):
        for raw in ("Dummy Output", "Dummy Input", "auto_null", "auto_null.monitor", "Null Output"):
            self.assertIsNone(A.sound_name(raw), raw)

    def test_friendly(self):
        cases = {
            "Built-in Audio Analog Stereo": "Built-in speakers",
            "HDMI / DisplayPort 1 Output": "Screen speakers 1",
            "Family 17h/19h HD Audio Controller Analog Stereo": "Built-in speakers",
            "Raven/Raven2/Fenghuang HDMI/DP Audio Controller Digital Stereo (HDMI)": "Screen speakers",
            "Ink Buds Pro": "Ink Buds Pro",
            "USB Tea Speaker Analog Stereo": "USB Tea Speaker",
            "Jade DAC Digital Stereo (IEC958)": "Jade DAC (optical)",
            "Moon Headset Analog Surround 5.1": "Moon Headset",
        }
        for raw, want in cases.items():
            self.assertEqual(A.sound_name(raw), want, raw)
        self.assertEqual(A.sound_name("Built-in Audio Analog Stereo", mic=True), "Built-in microphone")

    def test_view(self):
        d = {"sinks": [{"id": 30, "name": "Dummy Output", "default": True, "volume": 100}],
             "sources": [{"id": 31, "name": "Dummy Input", "default": True, "volume": 100}]}
        self.assertEqual(A.sound_view(d), {"sinks": [], "sources": []})
        self.assertIsNone(A.sound_view(None))
        d = {"sinks": [{"id": 1, "name": "Built-in Audio Analog Stereo", "default": True, "volume": 40},
                       {"id": 2, "name": "Built-in Audio Digital Stereo (HDMI)", "default": False, "volume": 40},
                       {"id": 3, "name": "Built-in Audio Pro", "default": False, "volume": 40}],
             "sources": []}
        names = [o["name"] for o in A.sound_view(d)["sinks"]]
        self.assertEqual(len(set(names)), 3, names)                    # never two rows with one name
        self.assertEqual(A.sound_view(d)["sinks"][0]["raw_name"], "Built-in Audio Analog Stereo")


class ServiceLimits(unittest.TestCase):
    """build #12's VM: 57 s to ready against TimeoutStartSec 90 s, and 324 slow-downs at MemoryHigh=150M."""

    def setUp(self):
        with open(os.path.join(HERE, "..", "systemd", "yutu-quick.service")) as f:
            self.unit = dict(re.findall(r"^(\w+)=(.*)$", f.read(), re.M))

    @staticmethod
    def mb(text):
        return int(text[:-1]) * {"M": 1, "G": 1024}[text[-1]]

    def test_limits(self):
        self.assertEqual(self.unit["Type"], "notify")
        self.assertGreaterEqual(int(self.unit["TimeoutStartSec"]), 180)
        self.assertGreaterEqual(self.mb(self.unit["MemoryHigh"]), 400)
        self.assertGreater(self.mb(self.unit["MemoryMax"]), self.mb(self.unit["MemoryHigh"]))


if __name__ == "__main__":
    unittest.main()
