"""Menu entries: reading .desktop files and turning one into a program to start."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))

from yutumenu import desktopfiles as D  # noqa: E402

ENTRY = """# a comment
[Desktop Entry]
Type=Application
Name=Tea Timer
Name[zh_CN]=茶计时
Comment=Counts the steeping time
Exec=tea-timer --profile "Dragon Well" %U
Icon=tea-timer
Categories=Utility;Clock;
Terminal=false

[Desktop Action New]
Name=This must not be read
Exec=rm -rf /
"""


class Parse(unittest.TestCase):
    def test_only_the_main_group_is_read(self):
        e = D.parse(ENTRY)
        self.assertEqual(e["Name"], "Tea Timer")
        self.assertEqual(e["Exec"], 'tea-timer --profile "Dragon Well" %U')
        self.assertEqual(D.zh_name(e), "茶计时")
        self.assertEqual(D.words(e["Categories"]), ["Utility", "Clock"])

    def test_first_key_wins_and_junk_is_ignored(self):
        e = D.parse("[Desktop Entry]\nName=One\nName=Two\nno equals sign here\n=empty key\n")
        self.assertEqual(e, {"Name": "One"})
        self.assertEqual(D.parse(""), {})
        self.assertEqual(D.parse(None), {})

    def test_string_escapes(self):
        self.assertEqual(D.unescape(r"a\sb\\c\n"), "a b\\c\n")
        self.assertEqual(D.unescape(r"keep \q as it is"), r"keep \q as it is")


class Exec(unittest.TestCase):
    def test_quotes_keep_spaces_together(self):
        self.assertEqual(D.split_exec('prog "two words" three'), ["prog", "two words", "three"])
        self.assertEqual(D.split_exec('prog ""'), ["prog", ""])

    def test_escapes_inside_quotes(self):
        # In the file the Exec value is written with doubled backslashes (string level), then quoted (Exec level).
        self.assertEqual(D.split_exec(r'prog "say \\"hi\\" for \\$5"'), ["prog", 'say "hi" for $5'])

    def test_broken_quoting_gives_nothing(self):
        self.assertIsNone(D.split_exec('prog "never closed'))
        self.assertEqual(D.exec_argv({"Exec": 'prog "never closed'}), [])

    def test_field_codes(self):
        entry = {"Exec": "prog %f %F %u %U --name=%c --at=%k 100%% %i", "Name": "Tea Timer", "Icon": "tea"}
        self.assertEqual(D.exec_argv(entry, "/x/tea.desktop"),
                         ["prog", "--name=Tea Timer", "--at=/x/tea.desktop", "100%", "--icon", "tea"])

    def test_shell_signs_are_plain_text(self):
        # Nothing is ever handed to a shell: these stay ordinary arguments of the one program.
        self.assertEqual(D.exec_argv({"Exec": "prog ; rm -rf ~ && echo $(id) | cat"}),
                         ["prog", ";", "rm", "-rf", "~", "&&", "echo", "$(id)", "|", "cat"])

    def test_nothing_to_run(self):
        self.assertEqual(D.exec_argv({}), [])
        self.assertEqual(D.exec_argv({"Exec": "%U"}), [])


class Shown(unittest.TestCase):
    def has(self, *names):
        return lambda n: ("/usr/bin/" + n) if n in names else None

    def test_plain_app_is_shown(self):
        self.assertTrue(D.shown({"Type": "Application", "Exec": "x"}, self.has()))

    def test_hidden_kinds(self):
        self.assertFalse(D.shown({"Exec": "x", "NoDisplay": "true"}, self.has()))
        self.assertFalse(D.shown({"Exec": "x", "Hidden": "true"}, self.has()))
        self.assertFalse(D.shown({"Type": "Link", "Exec": "x"}, self.has()))
        self.assertFalse(D.shown({"Type": "Application"}, self.has()))

    def test_desktop_lists(self):
        self.assertFalse(D.shown({"Exec": "x", "OnlyShowIn": "GNOME;KDE;"}, self.has()))
        self.assertTrue(D.shown({"Exec": "x", "OnlyShowIn": "GNOME;Hyprland;"}, self.has()))
        self.assertFalse(D.shown({"Exec": "x", "NotShowIn": "Hyprland;"}, self.has()))

    def test_tryexec(self):
        self.assertTrue(D.shown({"Exec": "x", "TryExec": "x"}, self.has("x")))
        self.assertFalse(D.shown({"Exec": "x", "TryExec": "x"}, self.has()))
        self.assertFalse(D.shown({"Exec": "x", "TryExec": "/nowhere/at/all"}, self.has("x")))


class Scan(unittest.TestCase):
    def test_own_folder_wins_and_ids_join_subfolders(self):
        with tempfile.TemporaryDirectory() as tmp:
            mine, system = os.path.join(tmp, "mine"), os.path.join(tmp, "system")
            os.makedirs(os.path.join(mine, "kde"))
            os.makedirs(system)
            for folder, name, title in ((mine, "tea.desktop", "My Tea"), (system, "tea.desktop", "System Tea"),
                                        (os.path.join(mine, "kde"), "pad.desktop", "Pad"), (system, "note.txt", "No")):
                with open(os.path.join(folder, name), "w", encoding="utf-8") as fh:
                    fh.write("[Desktop Entry]\nName=%s\nExec=x\n" % title)
            with open(os.path.join(system, "huge.desktop"), "w", encoding="utf-8") as fh:
                fh.write("[Desktop Entry]\nName=Huge\nExec=x\n" + "#" * (D.MAX_ENTRY_BYTES + 10))
            found = D.scan([mine, system, os.path.join(tmp, "missing")])
            self.assertEqual(sorted(found), ["kde-pad", "tea"])
            self.assertEqual(found["tea"][0]["Name"], "My Tea")

    def test_app_dirs_order(self):
        dirs = D.app_dirs({"HOME": "/home/y", "XDG_DATA_DIRS": "/usr/local/share:/usr/share"})
        self.assertEqual(dirs[0], "/home/y/.local/share/applications")
        self.assertIn("/usr/share/applications", dirs)
        self.assertEqual(len(dirs), len(set(dirs)))


class Icons(unittest.TestCase):
    def test_find_icon(self):
        with tempfile.TemporaryDirectory() as tmp:
            big = os.path.join(tmp, "share", "icons", "hicolor", "256x256", "apps")
            small = os.path.join(tmp, "share", "icons", "hicolor", "48x48", "apps")
            os.makedirs(big)
            os.makedirs(small)
            for folder in (big, small):
                open(os.path.join(folder, "tea.png"), "wb").close()
            env = {"HOME": os.path.join(tmp, "home"), "XDG_DATA_DIRS": os.path.join(tmp, "share")}
            self.assertEqual(D.find_icon("tea", env), os.path.join(big, "tea.png"))
            self.assertIsNone(D.find_icon("coffee", env))
            self.assertIsNone(D.find_icon("../tea", env))
            self.assertIsNone(D.find_icon("", env))
            self.assertEqual(D.find_icon(os.path.join(big, "tea.png"), env), os.path.join(big, "tea.png"))
            self.assertIsNone(D.find_icon("/etc/passwd", env))


if __name__ == "__main__":
    unittest.main()
