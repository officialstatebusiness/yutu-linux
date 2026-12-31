"""The code editor has a plain name in the app grid (tea/applications/code-oss.desktop).

The package calls its entry by the package name, which says nothing to a person who did not install it. Yutu's
entry has the same file name in a folder that is read first, so it takes that entry's place: one button, plain name.
Run: cd desktop/full-moon && python3 -m unittest discover -s tests
"""
import configparser
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, os.path.join(HERE, "..", "system", "usr", "local", "lib", "yutu-dock"))

from yutudock import apps as A  # noqa: E402

OURS = os.path.join(ROOT, "tea", "applications", "code-oss.desktop")
# What the package ships in /usr/share/applications (read from the image built on 21 Dec 2026), shortened.
PACKAGE = """[Desktop Entry]
Name=Code - OSS
GenericName=Text Editor
Exec=code-oss %F
Type=Application
StartupNotify=false
StartupWMClass=code-oss
Categories=TextEditor;Development;IDE;
MimeType=application/x-code-oss-workspace;
Actions=new-empty-window;
"""
# Yutu's text editor, the app for notes: its texts in the same image, shortened.
TEXT_EDITOR = """[Desktop Entry]
Name=Text Editor
GenericName=Text Editor
Comment=View and edit text files
Keywords=write;notepad;
Exec=gnome-text-editor %U
Type=Application
"""
AI_CODE = os.path.join(ROOT, "desktop", "moon-mirror", "share", "applications", "org.yutu.AiCode.desktop")


def installed(prog):
    return "/usr/bin/" + prog


def not_installed(_prog):
    return None


class CodeEditorEntry(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        local, usr = os.path.join(self.tmp, "local"), os.path.join(self.tmp, "usr")
        for folder in (local, usr):
            os.makedirs(os.path.join(folder, "applications"))
        shutil.copy(OURS, os.path.join(local, "applications", "code-oss.desktop"))
        with open(os.path.join(usr, "applications", "code-oss.desktop"), "w", encoding="utf-8") as f:
            f.write(PACKAGE)
        self.local, self.usr = local, usr
        self.apps = self.scan()

    def scan(self):
        # The order of a real Yutu session: /usr/local/share before /usr/share.
        return A.scan({"HOME": self.tmp, "XDG_DATA_DIRS": self.local + ":" + self.usr,
                       "XDG_CONFIG_DIRS": os.path.join(self.tmp, "xdg")})

    def grid_with_neighbours(self):
        """The grid with the two apps a search could mix it up with: Text Editor and AI Code."""
        with open(os.path.join(self.usr, "applications", "org.gnome.TextEditor.desktop"), "w", encoding="utf-8") as f:
            f.write(TEXT_EDITOR)
        shutil.copy(AI_CODE, os.path.join(self.local, "applications"))
        grid = A.grid_apps(self.scan(), installed)
        self.assertEqual([a.id for a in grid], ["org.gnome.TextEditor", "org.yutu.AiCode", "code-oss"],
                         "everyday apps first, then the programming tools")
        return grid

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_one_button_with_a_plain_name(self):
        self.assertEqual([a.name for a in A.grid_apps(self.apps, installed)], ["Code"])

    def test_leaves_the_grid_when_the_editor_is_removed(self):
        self.assertEqual(A.grid_apps(self.apps, not_installed), [])

    def test_search_finds_it(self):
        grid = A.grid_apps(self.apps, installed)
        for words in ("code", "editor", "code editor", "programming", "code-oss"):
            self.assertEqual([a.id for a in A.search(grid, words)], ["code-oss"], words)

    def test_a_search_for_notes_does_not_find_it(self):
        # Enter opens the first match: a person who wants to write a note must not land in a programming tool.
        grid = self.grid_with_neighbours()
        for words in ("note", "notes", "notepad", "plain", "plain text", "text", "text editor"):
            self.assertNotIn("code-oss", [a.id for a in A.search(grid, words)], words)

    def test_text_editor_comes_first_for_the_words_they_share(self):
        grid = self.grid_with_neighbours()
        for words in ("editor", "edit", "write"):
            self.assertEqual([a.id for a in A.search(grid, words)][:2], ["org.gnome.TextEditor", "code-oss"], words)

    def test_it_comes_first_for_its_own_name(self):
        grid = self.grid_with_neighbours()
        for words in ("code", "code editor", "code-oss"):
            self.assertEqual(A.search(grid, words)[0].id, "code-oss", words)

    def test_its_windows_still_light_up_its_button(self):
        self.assertEqual(A.app_for_class("code-oss", A.class_index(self.apps)), "code-oss")

    def test_it_still_does_what_the_package_entry_did(self):
        ours, package = configparser.ConfigParser(interpolation=None), configparser.ConfigParser(interpolation=None)
        ours.optionxform = package.optionxform = str
        ours.read(OURS, encoding="utf-8")
        package.read_string(PACKAGE)
        for key in ("Exec", "StartupWMClass", "Categories", "MimeType", "Actions"):
            self.assertEqual(ours["Desktop Entry"][key], package["Desktop Entry"][key], key)
        self.assertEqual(ours["Desktop Action new-empty-window"]["Exec"], "code-oss --new-window %F")


if __name__ == "__main__":
    unittest.main()
