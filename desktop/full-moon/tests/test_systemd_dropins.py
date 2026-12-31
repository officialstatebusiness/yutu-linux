#!/usr/bin/env python3
"""The shutdown-timeout, log-size and crash-copy drop-ins: right section, right keys, a source line, nothing else changed."""

import configparser
import os
import unittest

ETC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "system", "etc", "systemd")
EXPECT = {
    "system.conf.d/60-yutu-timeouts.conf": ("Manager", {"defaulttimeoutstopsec": "30s"}),
    "user.conf.d/60-yutu-timeouts.conf": ("Manager", {"defaulttimeoutstopsec": "20s"}),
    "journald.conf.d/60-yutu-size.conf": ("Journal", {"runtimemaxuse": "64M", "systemmaxuse": "500M"}),
    "coredump.conf.d/60-yutu-size.conf": ("Coredump", {"processsizemax": "2G", "externalsizemax": "2G",
                                                        "maxuse": "2G"}),
}


class DropIns(unittest.TestCase):
    def test_keys(self):
        for rel, (section, keys) in EXPECT.items():
            with self.subTest(rel):
                path = os.path.join(ETC, rel)
                cp = configparser.ConfigParser()
                with open(path) as f:
                    text = f.read()
                cp.read_string(text)
                self.assertEqual(cp.sections(), [section])
                self.assertEqual(dict(cp[section]), keys)
                self.assertIn("Source:", text)
                self.assertIn("Remove this file to undo", text)


if __name__ == "__main__":
    unittest.main()
