"""The red menu trial (28 Dec 2026): with its switch on, `yutu-terrace show`, `toggle` and `search` hand over to
`yutu-red-menu`, so SUPER + H, the pad's Home button and the dock open the red menu instead. Off by default; the file
is written by `yutu-red-menu trial on|off` (desktop/red-menu/lib/yutumenu/trial.py, same path, same word).

Never handed over: when YUTU_TERRACE_BUILTIN=1 (the red menu asking for this one because it could not open, so the
two can never send the person back and forth), when the red menu is not installed, or for any other command."""

import os
import shutil

PROGRAM = "yutu-red-menu"
BUILTIN_ENV = "YUTU_TERRACE_BUILTIN"
WORD_ON = "on"
HANDED = {"show": "show", "toggle": "toggle", "search": "show"}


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


def handover(word, environ=None, which=shutil.which):
    """The argument list to run instead of this menu, or None to go on as usual."""
    env = os.environ if environ is None else environ
    if word not in HANDED or env.get(BUILTIN_ENV) == "1" or not is_on(env):
        return None
    program = which(PROGRAM)
    return [program, HANDED[word]] if program else None


def pad_handover(game_active, environ=None, which=shutil.which):
    """The pad's Home button is read by the running built-in menu itself (app.on_home_button), not through the
    command: the same switch applies there. During a game the built-in menu keeps the button (the red menu is fully
    closed while a game runs)."""
    return None if game_active else handover("toggle", environ, which)


def spawn(argv):
    """Start the red menu without waiting for it (the built-in menu's main loop must never block)."""
    import subprocess
    try:
        subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
        return True
    except OSError:
        return False
