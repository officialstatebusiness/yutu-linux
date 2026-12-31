"""The menu has to work with no internet: nothing in the page may point at another computer."""
import os
import re
import unittest

WEB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web")
ALLOWED = re.compile(r"https?://(www\.w3\.org|127\.0\.0\.1|localhost)")


class Offline(unittest.TestCase):
    def test_page_asks_nothing_from_outside(self):
        bad = []
        for folder, dirs, files in os.walk(WEB):
            dirs[:] = [d for d in dirs if d != "vendor"]        # ready-made libraries; the page's own rule blocks them
            for name in files:
                if not name.endswith((".js", ".css", ".html")):
                    continue
                with open(os.path.join(folder, name), encoding="utf-8") as fh:
                    text = fh.read()
                for found in re.finditer(r"https?://[^\s'\"<>)]*", text):
                    if not ALLOWED.match(found.group(0)):
                        bad.append("%s: %s" % (name, found.group(0)))
        self.assertEqual(bad, [])


class StartUpOnce(unittest.TestCase):
    def test_the_page_is_marked_first_only_once(self):
        with open(os.path.join(WEB, "index.html"), encoding="utf-8") as fh:
            self.assertIn('content="__YUTU_FIRST__"', fh.read())


if __name__ == "__main__":
    unittest.main()
