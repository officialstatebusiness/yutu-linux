"""Menu entries (.desktop files) on Linux: reading them and turning one into a program to start.

Pure Python: nothing here starts a program or touches the screen. Every file is treated as untrusted text:
size-capped, decoded tolerantly, and a bad file is the same as a missing one. A program is always an argument
list, never a shell line.
"""

import os
import shutil

MAX_ENTRY_BYTES = 256 * 1024
DESKTOP_NAMES = ("Hyprland", "wlroots", "Yutu")          # what XDG_CURRENT_DESKTOP says on Yutu

_ESCAPES = {"s": " ", "n": "\n", "t": "\t", "r": "\r", "\\": "\\"}


def unescape(value):
    """String values: \\s \\n \\t \\r \\\\ (Desktop Entry Specification, "Value types")."""
    if "\\" not in value:
        return value
    out, i = [], 0
    while i < len(value):
        c = value[i]
        if c == "\\" and i + 1 < len(value) and value[i + 1] in _ESCAPES:
            out.append(_ESCAPES[value[i + 1]])
            i += 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


def parse(text):
    """The [Desktop Entry] group -> {key: value}. Localised keys (Name[zh_CN]) are kept under their full key.
    Exec is kept raw (its own quoting rules are handled by exec_argv)."""
    out, inside = {}, False
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("["):
            inside = line == "[Desktop Entry]"
            continue
        if not inside or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if key and key not in out:
            value = value.strip()
            out[key] = value if key == "Exec" else unescape(value)
    return out


def truthy(value):
    return (value or "").strip().lower() == "true"


def words(value):
    return [w for w in (value or "").split(";") if w]


def zh_name(entry):
    """The entry's own Chinese name, if its makers gave one."""
    for key in ("Name[zh_CN]", "Name[zh-Hans]", "Name[zh_Hans]", "Name[zh]", "Name[zh_SG]"):
        if entry.get(key):
            return entry[key]
    return ""


def split_exec(line):
    """Exec value -> arguments, before field codes are filled in. Returns None when the quoting is broken.
    Rules: arguments are split on spaces; a double-quoted argument may hold spaces, and inside it a backslash
    escapes `"`, a backtick, `$` and `\\`. The string-level escapes (\\s, \\\\ ...) are undone first, as the
    specification says."""
    line = unescape(line or "")
    args, cur, quoted, have, i = [], [], False, False, 0
    while i < len(line):
        c = line[i]
        if quoted:
            if c == "\\" and i + 1 < len(line) and line[i + 1] in '"`$\\':
                cur.append(line[i + 1])
                i += 2
                continue
            if c == '"':
                quoted = False
            else:
                cur.append(c)
        elif c == '"':
            quoted, have = True, True
        elif c in " \t\n":
            if have or cur:
                args.append("".join(cur))
            cur, have = [], False
        else:
            cur.append(c)
        i += 1
    if quoted:
        return None
    if have or cur:
        args.append("".join(cur))
    return args


def exec_argv(entry, path=""):
    """What to run for a menu entry, with no file to open. Field codes: %f %F %u %U and the deprecated ones
    are dropped, %i becomes --icon ICON, %c the name, %k the entry's path, %% a percent sign.
    Returns [] when there is nothing usable."""
    args = split_exec(entry.get("Exec", ""))
    if not args:
        return []
    out = []
    for arg in args:
        if arg in ("%f", "%F", "%u", "%U", "%d", "%D", "%n", "%N", "%v", "%m"):
            continue
        if arg == "%i":
            if entry.get("Icon"):
                out += ["--icon", entry["Icon"]]
            continue
        piece, i = [], 0
        while i < len(arg):
            if arg[i] == "%" and i + 1 < len(arg):
                code = arg[i + 1]
                if code == "%":
                    piece.append("%")
                elif code == "c":
                    piece.append(entry.get("Name", ""))
                elif code == "k":
                    piece.append(path)
                # every other code inside a word is dropped
                i += 2
            else:
                piece.append(arg[i])
                i += 1
        out.append("".join(piece))
    return out if out and out[0] else []


def app_dirs(environ=None):
    """Every applications folder, the person's own first (so their copy of an entry wins)."""
    env = os.environ if environ is None else environ
    home = env.get("HOME") or os.path.expanduser("~")
    data_home = env.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share")
    data_dirs = [d for d in (env.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":") if d]
    roots = [data_home] + data_dirs + [os.path.join(home, ".local/share/flatpak/exports/share"),
                                       "/var/lib/flatpak/exports/share"]
    out, seen = [], set()
    for root in roots:
        d = os.path.join(root, "applications")
        if d not in seen:
            seen.add(d)
            out.append(d)
    return out


def desktop_id(root, path):
    """applications/foo/bar.desktop -> "foo-bar" (subfolders join with "-"), without ".desktop"."""
    rel = os.path.relpath(path, root)
    return rel[:-len(".desktop")].replace(os.sep, "-")


def scan(dirs):
    """{desktop id: (entry, path)} from every folder in `dirs`; the first folder that has an id wins."""
    found = {}
    for root in dirs:
        if not os.path.isdir(root):
            continue
        for folder, _subdirs, files in os.walk(root):
            for name in sorted(files):
                if not name.endswith(".desktop"):
                    continue
                path = os.path.join(folder, name)
                app_id = desktop_id(root, path)
                if app_id in found:
                    continue
                try:
                    if os.path.getsize(path) > MAX_ENTRY_BYTES:
                        continue
                    with open(path, encoding="utf-8", errors="replace") as fh:
                        entry = parse(fh.read())
                except OSError:
                    continue
                if entry:
                    found[app_id] = (entry, path)
    return found


def shown(entry, which=shutil.which, desktops=DESKTOP_NAMES):
    """True when a menu may show this entry."""
    if entry.get("Type", "Application") != "Application" or not entry.get("Exec"):
        return False
    if truthy(entry.get("NoDisplay")) or truthy(entry.get("Hidden")):
        return False
    only, not_in = words(entry.get("OnlyShowIn")), words(entry.get("NotShowIn"))
    if only and not any(d in only for d in desktops):
        return False
    if any(d in not_in for d in desktops):
        return False
    tryexec = entry.get("TryExec", "")
    if tryexec:
        if os.path.isabs(tryexec):
            return os.access(tryexec, os.X_OK)
        return which(tryexec) is not None
    return True


ICON_SIZES = ("scalable", "512x512", "256x256", "128x128", "96x96", "64x64", "48x48")
ICON_EXTS = (".svg", ".png")


def icon_roots(environ=None):
    env = os.environ if environ is None else environ
    home = env.get("HOME") or os.path.expanduser("~")
    data_home = env.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share")
    data_dirs = [d for d in (env.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":") if d]
    roots = [os.path.join(data_home, "icons"), os.path.join(home, ".icons")]
    roots += [os.path.join(d, "icons") for d in data_dirs]
    roots += [os.path.join(home, ".local/share/flatpak/exports/share/icons"), "/var/lib/flatpak/exports/share/icons"]
    return roots, [os.path.join(d, "pixmaps") for d in data_dirs]


def find_icon(name, environ=None):
    """Icon name from a menu entry -> a picture file, or None. A full path is used as it is (if it is a
    picture). Otherwise the icon folders are searched, largest sizes first, the "hicolor" theme first."""
    if not name:
        return None
    if os.path.isabs(name):
        return name if os.path.isfile(name) and name.lower().endswith(ICON_EXTS) else None
    if "/" in name or name.startswith("."):
        return None
    roots, pixmaps = icon_roots(environ)
    for root in roots:
        try:
            themes = sorted(os.listdir(root), key=lambda t: (t != "hicolor", t))
        except OSError:
            continue
        for theme in themes:
            base = os.path.join(root, theme)
            for size in ICON_SIZES:
                for layout in (os.path.join(base, size, "apps"), os.path.join(base, "apps", size.split("x")[0])):
                    for ext in ICON_EXTS:
                        p = os.path.join(layout, name + ext)
                        if os.path.isfile(p):
                            return p
    for d in pixmaps:
        for ext in ICON_EXTS:
            p = os.path.join(d, name + ext)
            if os.path.isfile(p):
                return p
    return None
