"""The health page's readings, from made-up /sys folders."""

import collections
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))

from yutumenu import health  # noqa: E402

Disk = collections.namedtuple("Disk", "total used free")


class Health(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.sys = tmp.name

    def put(self, path, text):
        path = os.path.join(self.sys, "class", path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="ascii") as fh:
            fh.write(text + "\n")

    def view(self, free=200, total=500, mode="linux"):
        usage = lambda _home: Disk(total * health.GB, (total - free) * health.GB, free * health.GB)
        return {i["key"]: i for i in health.view(mode, {"HOME": "/x"}, self.sys, usage)["items"]}

    def test_nothing_readable_is_not_known(self):
        def broken(_home):
            raise OSError
        for item in health.view("linux", {"HOME": "/x"}, os.path.join(self.sys, "none"), broken)["items"]:
            self.assertEqual((item["words"], item["level"]), ("Not known", "unknown"))

    def test_free_space(self):
        self.assertEqual(self.view(200)["space"]["level"], "good")
        self.assertEqual(self.view(30)["space"]["level"], "watch")        # under a tenth of the disk
        self.assertEqual(self.view(3)["space"]["level"], "bad")

    def test_warmest_believable_sensor(self):
        self.put("thermal/thermal_zone0/temp", "41000")
        self.put("thermal/thermal_zone1/temp", "-274000")
        self.put("thermal/thermal_zone2/temp", "rubbish")
        self.put("hwmon/hwmon0/temp1_input", "72500")
        self.put("hwmon/hwmon0/temp1_max", "99000")
        item = self.view()["warmth"]
        self.assertEqual(item["level"], "watch")
        self.assertIn("72 °C", item["detail"])

    def test_battery(self):
        self.put("power_supply/mouse/type", "Battery")
        self.put("power_supply/mouse/scope", "Device")
        self.put("power_supply/mouse/charge_full", "1")
        self.put("power_supply/mouse/charge_full_design", "100")
        self.put("power_supply/AC/type", "Mains")
        self.assertEqual(self.view()["battery"]["words"], "Not known")
        self.put("power_supply/BAT0/type", "Battery")
        self.put("power_supply/BAT0/energy_full", "45000")
        self.assertEqual(self.view()["battery"]["words"], "Not known")      # no design figure: no guess
        self.put("power_supply/BAT0/energy_full_design", "60000")
        self.assertEqual(self.view()["battery"]["words"], "Worn")

    def test_the_mac_stand_in_is_an_example_and_reads_nothing(self):
        def never(_home):
            raise AssertionError("read the Mac")
        made = health.view("mac", {"HOME": "/x"}, "/nowhere", never)
        self.assertTrue(made["example"])
        self.assertEqual(len(made["items"]), 3)


if __name__ == "__main__":
    unittest.main()
