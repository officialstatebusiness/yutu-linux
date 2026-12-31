"""The `moonmirror` command.

  moonmirror [open SECTION]       open the settings window (SECTION: looks, colors, wallpaper, bar, dock,
                                  windows, animations, effects, type, sounds, widgets, askaroo, performance,
                                  game-menu)
  moonmirror show [key]           print the current look (or one setting)
  moonmirror set KEY VALUE ...    change settings and apply   (e.g. moonmirror set windows.rounding 20)
  moonmirror keys                 list every setting with its default
  moonmirror looks                list presets
  moonmirror use NAME [--keep|--replace]    apply one; --keep keeps what you changed yourself, --replace does not
  moonmirror save NAME [--replace]          keep the current look as your own; --replace writes over an older one
  moonmirror export FILE.yutulook / import FILE
  moonmirror apply                write the files again and reload
  moonmirror colors-from-wallpaper [FILE] [--light|--dark] [--apply]
                                  colours from the wallpaper picture; only shown until --apply
  moonmirror restore              put back the config files from before Moon Mirror
  moonmirror home menu|desktop|toggle|status    switch between the game menu and the desktop
  moonmirror layout dock|taskbar|status          top bar and dock, or one bar at the bottom with the open windows
  moonmirror windows tiling|floating|toggle|status   side by side, or every window floats (SUPER + SHIFT + V)
  moonmirror game on|off|status [--bar]  |  moonmirror game run -- COMMAND...
  moonmirror watch                game-mode watcher (run by moonmirror-watch.service)
  moonmirror desk                 animated wallpaper + widgets (run by moonmirror-desk.service)
  moonmirror pointer              cursor trail + click effects (run by moonmirror-pointer.service)
  moonmirror gaze [run|--bar|status|off]  viewer tracking for wallpapers that look at you
                                  (run by moonmirror-gaze.service; "off" closes the camera and switches it off)
  moonmirror privacy               privacy screen (run by moonmirror-privacy.service)
  moonmirror fx [MIX|off]         list the screen-effect mixes, or apply one (e.g. moonmirror fx "Neon Night")
  moonmirror panic                every effect off ("Always light"); run it again to bring them back
                                  (the panic key, performance.panic_key, runs this)
  moonmirror session-start        called by hyprland.lua at login
  moonmirror moon [--bar] | gpu [--bar]
"""

import json
import sys

from . import VERSION
from . import apply as A
from . import game as G
from . import home
from . import layouts as LY
from . import look as L
from . import render as R
from . import sky


def _print_notes(notes):
    for n in notes:
        sys.stderr.write("moonmirror: note: %s\n" % n)


def _apply_now(look, was=None):
    state = G.read_state()
    for line in A.apply(look, game=state["active"], was=was):
        print(line)


def layout_verb(rest):
    """`moonmirror layout dock|taskbar|status`."""
    word = rest[0] if rest else "status"
    if word == "status":
        name = LY.layout_now(L.load(), A.dock_settings()["enabled"])
        print("layout: %s" % (LY.LAYOUT_NAMES[name] if name else "your own arrangement"))
        return 0
    if word not in LY.LAYOUTS:
        sys.stderr.write("usage: moonmirror layout dock|taskbar|status\n")
        return 2
    changes = LY.layout_changes(L.load(), word)
    A.set_dock(enabled=changes.pop("dock.enabled"))
    was = L.load()
    _apply_now(L.update(changes), was)
    print("layout: %s" % LY.LAYOUT_NAMES[word])
    return 0


def windows_verb(rest, runner=None):
    """`moonmirror windows tiling|floating|toggle|status`."""
    word = rest[0] if rest else "status"
    now = L.get_key(L.load(), "windows.style", "tiling")
    if word == "status":
        print("window style: %s" % now)
        return 0
    if word == "toggle":
        word = LY.next_style(now)
    if word not in L.WINDOW_STYLES:
        sys.stderr.write("usage: moonmirror windows tiling|floating|toggle|status\n")
        return 2
    if word != now:
        was = L.load()
        _apply_now(L.update({"windows.style": word}), was)
    n = LY.restyle_windows(word, runner or A.Runner())
    print("window style: %s (%d open window%s changed)" % (word, n, "" if n == 1 else "s"))
    return 0


def set_screen_mix(look, name):
    """Put one of screenfx.MIXES (or "off") into look["screen_fx"]: every other effect goes back to 0."""
    from . import screenfx
    if name.lower() == "off":
        look["screen_fx"]["enabled"] = False
        return look
    match = {k.lower(): v for k, v in screenfx.MIXES.items()}.get(name.lower())
    if match is None:
        raise KeyError("no screen-effect mix %r (have: %s, off)" % (name, ", ".join(screenfx.MIXES)))
    keep_motion = look["screen_fx"].get("motion", False)
    look["screen_fx"] = screenfx.defaults()
    look["screen_fx"].update(match)
    look["screen_fx"]["motion"] = keep_motion
    return look


def toggle_panic(look):
    """The panic key: flip performance.lite_desktop ("Always light": every effect, moving wallpaper, screen
    and pointer effect off, wallpaper tracking off; the privacy screen is not an effect and stays as it is).
    Returns the new value."""
    look["performance"]["lite_desktop"] = not look["performance"]["lite_desktop"]
    return look["performance"]["lite_desktop"]


# The dock on the screen has a file of its own (apply.dock_settings); these names of the look file lead there.
DOCK_KEYS = {"dock.enabled": "enabled", "dock.icon_size": "icon_size"}
DOCK_ELSEWHERE = {
    "dock.position": "the dock is always at the bottom of the screen",
    "dock.pinned": "right-click an app in the dock or in the app grid and choose Keep in dock or Remove from dock",
}


def _parse_setting(key, text):
    """The checked value for `moonmirror set KEY TEXT`. ValueError with one plain sentence."""
    if key not in L.SCHEMA:
        raise ValueError("no setting %r (see: moonmirror keys)" % key)
    if key in DOCK_ELSEWHERE:
        raise ValueError("%s: %s" % (key, DOCK_ELSEWHERE[key]))
    try:
        value = L.parse_value(key, text)
    except ValueError as e:                          # also what the JSON reader raises
        raise ValueError("%s: %s" % (key, e))
    if key == "dock.icon_size" and not A.DOCK_ICON_RANGE[0] <= value <= A.DOCK_ICON_RANGE[1]:
        raise ValueError("%s: pick a size from %d to %d" % ((key,) + A.DOCK_ICON_RANGE))
    if not L.check_value(key, value):
        raise ValueError("%s: %r is not allowed" % (key, value))
    problem = R.key_problem(key, value)
    if problem:
        raise ValueError("%s: %s" % (key, problem))
    return value


def set_settings(words):
    """`moonmirror set KEY VALUE ...`: all of them are checked before the first one is written."""
    values = {}
    try:
        for key, text in zip(words[0::2], words[1::2]):
            values[key] = _parse_setting(key, text)
    except ValueError as e:
        sys.stderr.write("moonmirror: %s\n" % e)
        return 2
    dock = {DOCK_KEYS[k]: values.pop(k) for k in DOCK_KEYS if k in values}
    if dock:
        A.set_dock(**dock)
        print("the dock was changed")
    if not values:
        return 0
    was = L.load()
    look = L.update(values)
    _apply_now(look, was)
    if "askaroo.enabled" in values and not A.show_askaroo(values["askaroo.enabled"]):
        sys.stderr.write("moonmirror: Askaroo could not be %s.\n" % (
            "started" if values["askaroo.enabled"] else "stopped"))
        return 1
    return 0


def _said(value):
    if isinstance(value, bool):
        return "on" if value else "off"
    return value if isinstance(value, str) and value else json.dumps(value, ensure_ascii=False)


def _keep_changes(name, lines, words, ask):
    """Keep what the person changed themselves (`lines` = what would be replaced)? --keep or --replace decide; without
    them a person at a terminal is asked, and a program keeps it."""
    print("You changed these settings yourself, and %s has its own:" % name)
    for line in lines:
        print("  " + line)
    if "--replace" in words:
        print("They are replaced.")
        return False
    if "--keep" not in words and ask is not None:
        try:
            answer = ask("Keep yours? [Y/n] ").strip().lower()
        except EOFError:
            answer = ""
        return answer not in ("n", "no")
    print("They stay. Add --replace to put on the whole look.")
    return True


def use_look(words, ask=None):
    """`moonmirror use NAME [--keep|--replace]`. `ask` = input at a terminal, None without one."""
    flags = [w for w in words if w in ("--keep", "--replace")]
    name = " ".join(w for w in words if w not in flags)
    if not name or len(set(flags)) > 1:
        sys.stderr.write("usage: moonmirror use NAME [--keep|--replace]\n")
        return 2
    notes = []
    try:
        preset = L.load_preset(name, notes=notes)
    except KeyError as e:
        sys.stderr.write("moonmirror: %s\n" % e.args[0])
        return 1
    _print_notes(notes)
    current = L.load()
    look = L.merge_preset(preset, current)           # the owner's own settings (and the camera) stay as they are
    changes = L.own_changes(current)
    lines = ["%s: %s -> %s" % (L.SCHEMA[k][2], _said(v), _said(L.get_key(look, k)))
             for k, v in changes.items() if L.get_key(look, k) != v]
    if lines and _keep_changes(look["name"], lines, flags, ask):
        look = L.merge_preset(preset, current, keep=changes)
        from . import settings_spec as S         # only here: the bar runs this program too
        hidden = S.kept_but_hidden(look, current, changes)
        if hidden:
            print(hidden)
    L.save(look)
    _apply_now(look, current)
    return 0


def save_look(words):
    """`moonmirror save [NAME] [--replace]`. The look in use then has that name: it is that look now."""
    name = " ".join(w for w in words if w != "--replace") or L.load()["name"]
    try:
        dest = L.save_own(L.load(), name, replace="--replace" in words)
    except FileExistsError as e:
        sys.stderr.write("moonmirror: %s For example: moonmirror save %s\n" % (e, L.free_look_name(name)))
        if not L.ready_made(name):
            sys.stderr.write("moonmirror: Or add --replace to write over it.\n")
        return 1
    except (OSError, ValueError) as e:
        sys.stderr.write("moonmirror: could not save: %s\n" % e)
        return 1
    if L.load()["name"] != name.strip():
        L.update({"name": name.strip()})
    print("saved", dest)
    return 0


def switch_home(words, runner=None, environ=None):
    """`moonmirror home ...`: the switch between the game menu and the desktop (home.py). The word "login" is for
    session_start only (apply.py), so it is not in the usage text. home.py moves the bar, the menu and the desk;
    the camera follows here, because it may only run while its eye can be seen (apply.sync_camera)."""
    look = L.load(environ=environ)
    eff = R.effective(look, False)
    if words == ["login"]:
        code = 0 if home.login_start(eff, environ=environ) else 1
    else:
        code = home.main(words, environ=environ, eff=eff)
    if code != 2 and "status" not in words:
        A.sync_camera(look, game=G.read_state()["active"], runner=runner, environ=environ)
    return code


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("open", "app"):
        from . import app
        return app.main(argv[1] if len(argv) > 1 else None)
    cmd, rest = argv[0], argv[1:]
    notes = []

    if cmd in ("-h", "--help", "help"):
        print(__doc__.strip())
        return 0
    if cmd == "--version":
        print("moonmirror", VERSION)
        return 0
    if cmd == "show":
        look = L.load(notes=notes)
        _print_notes(notes)
        if rest and rest[0] in DOCK_ELSEWHERE:
            sys.stderr.write("moonmirror: %s: %s\n" % (rest[0], DOCK_ELSEWHERE[rest[0]]))
            return 2
        look["dock"] = A.dock_settings()                     # what is on the screen, not what the look file says
        if rest:
            print(json.dumps(L.get_key(look, rest[0]), ensure_ascii=False))
        else:
            print(L.dumps(look))
        return 0
    if cmd == "keys":
        for key, (default, _, label) in L.SCHEMA.items():
            if key in DOCK_ELSEWHERE:
                continue
            if key in DOCK_KEYS:
                default = A.DOCK_DEFAULTS[DOCK_KEYS[key]]
            print("%-32s %-10s %s (default %s)" % (key, L.kind_of(key), label, json.dumps(default, ensure_ascii=False)))
        return 0
    if cmd == "set":
        if not rest or len(rest) % 2:
            sys.stderr.write("usage: moonmirror set KEY VALUE [KEY VALUE ...]\n")
            return 2
        return set_settings(rest)
    if cmd == "looks":
        for name, path in sorted(L.list_presets().items()):
            print("%-24s %s" % (name, path))
        return 0
    if cmd == "use":
        return use_look(rest, input if sys.stdin is not None and sys.stdin.isatty() else None)
    if cmd == "save":
        return save_look(rest)
    if cmd == "export":
        if not rest:
            sys.stderr.write("usage: moonmirror export FILE.yutulook\n")
            return 2
        dest = rest[0] if rest[0].endswith(".yutulook") else rest[0] + ".yutulook"
        print("wrote", L.export_look(L.load(), dest))
        return 0
    if cmd == "import":
        if not rest:
            sys.stderr.write("usage: moonmirror import FILE\n")
            return 2
        try:
            name, look = L.import_look(rest[0], notes=notes)
        except (OSError, ValueError, KeyError) as e:
            sys.stderr.write("moonmirror: could not import: %s\n" % e)
            return 1
        _print_notes(notes)
        print("imported %r; apply it with: moonmirror use %s" % (name, name))
        return 0
    if cmd == "apply":
        look = L.load(notes=notes)
        _print_notes(notes)
        _apply_now(look)
        return 0
    if cmd == "colors-from-wallpaper":
        from . import wallcolors
        look = L.load(notes=notes)
        _print_notes(notes)
        return wallcolors.main(rest, look, L.update, lambda: _apply_now(L.load(), look))
    if cmd == "restore":
        for rel in A.restore():
            print("restored", rel)
        return 0
    if cmd == "session-start":
        for line in A.session_start():
            print(line)
        return 0
    if cmd == "home":
        return switch_home(rest)
    if cmd == "layout":
        return layout_verb(rest)
    if cmd == "windows":
        return windows_verb(rest)
    if cmd == "game":
        sub = rest[0] if rest else "status"
        if sub == "on":
            G.hold("manual")
            return 0
        if sub == "off":
            G.force_off()
            return 0
        if sub == "status":
            if "--bar" in rest:
                print(json.dumps(G.bar_status(), ensure_ascii=False))
            else:
                s = G.read_state()
                print("game mode %s; held by: %s" % ("ON" if s["active"] else "off", ", ".join(s["holders"]) or "nobody"))
            return 0
        if sub == "plan":
            args = rest[1:]
            if args and args[0] == "--":
                args = args[1:]
            if not args:
                sys.stderr.write("usage: moonmirror game plan -- COMMAND...\n")
                return 2
            print(G.plan_text(args))
            return 0
        if sub == "run":
            args = rest[1:]
            if args and args[0] == "--":
                args = args[1:]
            if not args:
                sys.stderr.write("usage: moonmirror game run -- COMMAND...\n")
                return 2
            return G.run_game(args)
        sys.stderr.write("usage: moonmirror game on|off|status|run|plan\n")
        return 2
    if cmd == "watch":
        return G.watch()
    if cmd == "desk":
        from . import desk
        return desk.main()
    if cmd == "pointer":
        from . import pointerfx
        return pointerfx.main()
    if cmd == "gaze":
        from . import gaze
        return gaze.main(rest)
    if cmd == "privacy":
        from . import privacy
        return privacy.main()
    if cmd == "panic":
        look = L.load(notes=notes)
        _print_notes(notes)
        light = toggle_panic(look)
        L.save(look)
        _apply_now(look)
        text = "All effects off. Press the panic key again to bring them back." if light else "Effects back on."
        print(text)
        A.Runner().run(["notify-send", "-a", "Appearance", "-t", "2500", text])
        return 0
    if cmd == "fx":
        from . import screenfx
        if not rest:
            for name, mix in screenfx.MIXES.items():
                print("%-14s %s" % (name, ", ".join("%s %s" % (k, v) for k, v in mix.items() if k != "enabled")))
            print("%-14s %s" % ("off", "no screen effects"))
            return 0
        look = L.load(notes=notes)
        _print_notes(notes)
        try:
            set_screen_mix(look, " ".join(rest))
        except KeyError as e:
            sys.stderr.write("moonmirror: %s\n" % e.args[0])
            return 2
        L.save(look)
        _apply_now(look)
        return 0
    if cmd == "moon":
        m = sky.moon_bar()
        print(json.dumps(m, ensure_ascii=False) if "--bar" in rest else "%s %s" % (m["text"], m["tooltip"]))
        return 0
    if cmd == "gpu":
        g = sky.gpu_bar()
        print(json.dumps(g, ensure_ascii=False) if "--bar" in rest else g["tooltip"])
        return 0
    sys.stderr.write("moonmirror: unknown command %r (try: moonmirror help)\n" % cmd)
    return 2


if __name__ == "__main__":
    sys.exit(main())
