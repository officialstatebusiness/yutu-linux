"""Every way to open a terminal works without 3D graphics (safe start, virtual machine).

kitty needs 3D drawing and quits at once without it, so no launcher may start it directly: they go through
'yutu-ai terminal' (tries the installed terminals in order, the software-drawn one first without 3D) or foot.
"""
import configparser
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, "..", "..", ".."))


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def desktop_entry(*parts):
    cp = configparser.ConfigParser(interpolation=None)
    cp.optionxform = str
    cp.read_string(read(*parts))
    return cp


class TerminalLaunchers(unittest.TestCase):
    def test_super_return_uses_yutu_ai_terminal(self):
        lua = read("desktop", "full-moon", "skel", ".config", "hypr", "hyprland.lua")
        self.assertRegex(lua, r'(?m)^local terminal\s*=\s*"yutu-ai terminal"')
        self.assertRegex(lua, r'"\s*\+ Return",\s*spawn\(terminal\)')
        code = "\n".join(line.split("--", 1)[0] for line in lua.splitlines())   # comments may name it
        self.assertNotRegex(code, r'"kitty\b', "kitty started directly")

    def test_fuzzel_skel_terminal(self):
        ini = read("desktop", "full-moon", "skel", ".config", "fuzzel", "fuzzel.ini")
        self.assertRegex(ini, r"(?m)^terminal=foot$")

    def test_menu_terminal_entry(self):
        e = desktop_entry("tea", "applications", "kitty.desktop")["Desktop Entry"]
        self.assertEqual(e["Exec"], "yutu-ai terminal")
        self.assertEqual(e["TryExec"], "yutu-ai")

    def test_ai_code_doctor_action(self):
        cp = desktop_entry("desktop", "moon-mirror", "share", "applications", "org.yutu.AiCode.desktop")
        self.assertEqual(cp["Desktop Action Doctor"]["Exec"], "yutu-ai doctor --window")
        for section in cp.sections():
            self.assertFalse(re.match(r"kitty\b", cp[section].get("Exec", "")), section)


if __name__ == "__main__":
    unittest.main()
