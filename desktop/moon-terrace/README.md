# Moon Terrace: the game menu

`yutu-terrace` is Yutu's full-screen menu of games and apps for a TV or a desk: two rows of tiles that turn like a
ring, used with a game pad, the keyboard or the mouse. In game-menu mode it is the first thing on the screen; in
desktop mode it opens over the desktop with **SUPER + H** or the pad's Home button. "Start in" stays **Desktop** until
the owner changes it in Appearance > Game menu.

- The design: `docs/HOME-AND-DESKTOP-DESIGN.md`. The contract between the modules: `CONTRACT.md`.
- The switch between game menu and desktop belongs to Moon Mirror (`moonmirror home`, `moonmirror/home.py`). The menu
  never changes the mode itself: "Go to desktop" asks Moon Mirror for it.

## Commands

| Command | What it does | No menu running |
|---|---|---|
| `yutu-terrace show`, `toggle`, `search`, `link` | shows it; shows or hides it; opens search; opens the Link sheet | starts it first |
| `yutu-terrace hide`, `leave` | hides it; settles and hides it for the switch to the desktop | nothing to do |
| `yutu-terrace link KIND:REF` | links a tile (`app:org.yutu.MoonMirror`) | works |
| `yutu-terrace run TILE_ID` | opens what a tile links to. The window manager runs this, never the menu itself | works |
| `yutu-terrace stats` | what the menu holds and draws, one JSON line | exit code 1 |
| `yutu-terrace daemon` | the menu itself, run by its service | |

Exit codes: 0 done, 1 refused or not possible, 2 wrong words. In game-menu mode `hide` and `toggle` are refused while no
window is open, because the screen would be empty. Only `daemon` loads the toolkit.

## Keys

| Key | On the rows | In a sheet or search |
|---|---|---|
| Arrows | move (hold to go on) | move |
| Enter | open | choose |
| Esc | menu | back |
| Space | tile menu | types a space in search |
| Page Up, Page Down | a screen of tiles | a page |
| Home, End | first and last tile | |
| Letters and digits | open search with that letter | type |
| SUPER + H | hide | hide |
| SUPER + SHIFT + H | desktop, even when the menu hangs | the same |

The mouse: click opens, right-click is the tile menu, the wheel turns the row. While a tile is moved the wheel carries it,
a click drops it and a right-click puts it back. A pad: `yutupad/keys.py`. The hint line at the bottom always shows what
the buttons do now, and leaves out those that do nothing.

## Files

| Here | On Yutu |
|---|---|
| `bin/yutu-terrace` | `/usr/local/bin/yutu-terrace` |
| `lib/moonterrace/` | `/usr/local/lib/moonterrace/moonterrace/` |
| `systemd/yutu-terrace.service`, `yutu-terrace-fallback.service` | `/etc/systemd/user/` |
| `../full-moon/skel/.config/hypr/yutu-terrace.lua` | `~/.config/hypr/yutu-terrace.lua` (keys, no open animation) |
| `../full-moon/system/etc/udev/rules.d/71-yutu-pad.rules` | the same path (a pad starts the menu, hidden) |

| Module | What it is |
|---|---|
| `proto.py` | the command line and the control socket (`$XDG_RUNTIME_DIR/yutu-terrace.sock`) |
| `app.py` | the process: the window, showing and hiding, keys, opening tiles, every watch and timer |
| `stage.py` | the rows, the title and the backdrop, and all their motion |
| `sheets.py`, `status.py`, `theme.py` | the sheets and search; the strip at the top; colours and the style sheet |
| `awake.py` | keeps the screen on while a pad is used in the menu |
| `model.py`, `layout.py`, `nav.py`, `links.py`, `library.py`, `stores.py`, `covers.py`, `peakcard.py`, `launch.py`, `actions.py` | the core: names and words, sizes, focus, the tile file, games found, covers, opening |

It also uses the dock's `yutudock` (menu entries, the window manager's socket), `moonmirror.home` (the live state),
`yutupad` (pads) and `quickmoon` (worker thread, status values, drawn icons). Nothing is copied from them.

## Life

1. The service binds the socket, writes `starting` into the live file and tells systemd it is ready, before it reads any
   toolkit library. A small thread answers the socket until the window is built.
2. **Shown:** one surface on the overlay layer over the whole screen, always solid, with the keyboard. Quick settings,
   the app grid and the launcher may open above it; then the menu gives the keyboard away and rests the pad.
3. **Hidden:** the surface is unmapped, not see-through. No clock, no pad library, no library watch, no frame. What stays
   are the socket, the window manager's event line, four file watches, one file per pad that carries only the Home button
   (`yutupad/guide.py`), and one 5-minute timer. When that fires the covers are freed, and in desktop mode with no pad
   the process ends. A game that starts frees the covers at once.
4. **Game-menu mode:** the menu shows itself when the last window on the workspace closes, when a game ends and after a
   crash. It hides when a window opens. It needs the layer-shell library for that; without it the menu ends, and the
   desktop comes up.
5. **Trouble:** three crashes within a minute start `yutu-terrace-fallback.service`, which brings the desktop up with one
   notice and leaves the saved choice alone. When the screen the menu is on goes away, the menu comes back on the one that
   is left. Without the pad library the menu says so once; keyboard, mouse and the Home
   button go on working. A key or button that could not open the menu is answered with a desktop notice.
6. **Idle and lock:** pad presses in the menu keep the screen on; 3 minutes after the last one the usual times to dim and
   lock begin. On a locked screen the pad does nothing.

It never uses the camera, the microphone or the network.

## Tests

```
python3 -m unittest discover -s desktop/moon-terrace/tests
```

They need only Python: no toolkit, no window manager, no pad. `test_proto.py` runs the real socket code in a temporary
folder. `test_cli.py` runs the commands, checks the two units, and runs the menu's process with stand-ins for the
window and the stage, together with the real tile file, live file, focus model and sheet logic. What the toolkit does
with it is checked in the VM (`vm/checks/terrace-stage0.sh` first).

## Undo

`systemctl --user stop yutu-terrace`, delete `~/.config/hypr/yutu-terrace.lua`, and choose Appearance > Game menu > Start in >
Desktop. The tiles are in `~/.config/yutu/terrace.json`; deleting that file starts with a fresh set.
