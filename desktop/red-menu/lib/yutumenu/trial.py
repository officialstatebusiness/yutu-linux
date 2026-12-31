"""The red menu trial's switch (28 Dec 2026). Off by default. With it on, `yutu-terrace show|toggle|search` (SUPER + H,
the pad's Home button, the dock) hands over to `yutu-red-menu`; desktop/moon-terrace/lib/moonterrace/redtrial.py
reads the same file. The owner chooses later, with pictures and numbers, which menu becomes the standard."""

import os

WORD_ON = "on"


def path(environ=None):
    env = os.environ if environ is None else environ
    home = env.get("HOME") or os.path.expanduser("~")
    return os.path.join(env.get("XDG_CONFIG_HOME") or os.path.join(home, ".config"), "yutu", "red-menu-trial")


def is_on(environ=None):
    try:
        with open(path(environ), encoding="utf-8") as fh:
            return fh.read(16).strip() == WORD_ON
    except OSError:
        return False


def set_on(on, environ=None):
    """True when saved. Off removes the file, so a fresh account is always off."""
    p = path(environ)
    try:
        if not on:
            if os.path.exists(p):
                os.unlink(p)
            return True
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(WORD_ON + "\n")
        return True
    except OSError:
        return False
