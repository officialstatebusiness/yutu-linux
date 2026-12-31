"""yutu-webapp: a website as its own app (docs/ROADMAP.md "Extra features", stage B item 5).
Run: python3 -m unittest discover -s tea/tests"""

import importlib.machinery
import importlib.util
import os
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.abspath(os.path.join(HERE, "..", "bin", "yutu-webapp"))
loader = importlib.machinery.SourceFileLoader("yutu_webapp", TOOL)
spec = importlib.util.spec_from_loader("yutu_webapp", loader)
W = importlib.util.module_from_spec(spec)
loader.exec_module(W)


class Words(unittest.TestCase):
    def test_ids(self):
        self.assertEqual(W.make_id("My Mail!"), "my-mail")
        self.assertEqual(W.make_id("  "), "site")
        self.assertEqual(W.make_id("茶 Tea"), "茶-tea")
        self.assertNotIn(" ", W.make_id("a b; rm -rf ~"))

    def test_addresses(self):
        self.assertEqual(W.clean_url("example.org"), "https://example.org")
        self.assertEqual(W.clean_url("http://localhost:8080/x"), "http://localhost:8080/x")
        for bad in ("file:///etc/passwd", "javascript:alert(1)", "https://", "notanaddress",
                    "https://a.org/x y", "https://a.org/$(id)", "ftp://a.org"):
            with self.assertRaises(ValueError, msg=bad):
                W.clean_url(bad)

    def test_same_site(self):
        self.assertTrue(W.same_site("https://mail.example.org/in", "https://mail.example.org/x"))
        self.assertTrue(W.same_site("https://example.org", "https://www.example.org/a"))
        self.assertTrue(W.same_site("https://example.org", "https://login.example.org"))
        self.assertFalse(W.same_site("https://example.org", "https://example.org.evil.net"))
        self.assertFalse(W.same_site("https://example.org", "https://other.net"))


class Files(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = {"HOME": self.tmp.name}
        self.said = []

    def tearDown(self):
        self.tmp.cleanup()

    def run_tool(self, *words):
        return W.main(list(words), self.env, self.said.append)

    def test_add_list_remove(self):
        self.assertEqual(self.run_tool("add", "Tea", "Shop", "tea.example.org"), 0)
        entry = W.entry_path("tea-shop", self.env)
        with open(entry, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("Name=Tea Shop\n", text)
        self.assertIn("Exec=yutu-webapp open tea-shop\n", text)
        self.assertEqual([a["url"] for a in W.load_all(self.env)], ["https://tea.example.org"])
        self.said.clear()
        self.run_tool("list")
        self.assertIn("https://tea.example.org", self.said[0])
        self.assertEqual(self.run_tool("add", "tea shop", "https://other.org"), 1)     # one name, one app
        self.assertEqual(self.run_tool("remove", "Tea Shop"), 0)
        self.assertFalse(os.path.exists(entry))
        self.assertEqual(W.load_all(self.env), [])
        self.assertEqual(self.run_tool("remove", "Tea Shop"), 1)

    def test_sign_ins_are_kept_unless_forget(self):
        self.run_tool("add", "Mail", "https://mail.example.org")
        store = W.storage_dir("mail", self.env)
        os.makedirs(store)
        self.run_tool("remove", "Mail")
        self.assertTrue(os.path.isdir(store))
        self.assertIn("--forget", self.said[-1])
        self.run_tool("add", "Mail", "https://mail.example.org")
        self.run_tool("remove", "Mail", "--forget")
        self.assertFalse(os.path.exists(store))

    def test_bad_input_writes_nothing(self):
        self.assertEqual(self.run_tool("add", "X", "file:///etc"), 2)
        self.assertEqual(self.run_tool("add"), 2)
        self.assertFalse(os.path.exists(W.config_dir(self.env)))

    def test_open_without_web_view_uses_the_browser(self):
        self.run_tool("add", "Mail", "https://mail.example.org")
        opened = []
        real = W.open_in_browser
        W.open_in_browser = lambda url, run=None: (opened.append(url), True)[1]
        try:
            import importlib.util as iu
            has_view = iu.find_spec("gi") is not None
            if has_view:
                self.skipTest("the web view libraries are here; the window itself is checked in the VM")
            self.assertEqual(self.run_tool("open", "Mail"), 0)
        finally:
            W.open_in_browser = real
        self.assertEqual(opened, ["https://mail.example.org"])
        self.assertIn("not installed", self.said[-1])


class Window(unittest.TestCase):
    def test_default_size_is_not_the_whole_screen(self):
        self.assertLessEqual(W.WIDTH, 1366 - 100)
        self.assertLessEqual(W.HEIGHT, 768)


if __name__ == "__main__":
    unittest.main()
