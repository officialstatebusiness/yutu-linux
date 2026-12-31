# Quick Moon: quick settings and on-screen displays

`yutu-quick` is one small GTK 4 + libadwaita + gtk4-layer-shell app (the same stack as Moon Mirror) with two
parts:

- **Quick settings panel**: opens with **SUPER + S** or from the bar's right side, next to the bar (top right
  for a top bar, bottom right for a bottom bar). Closes with **Escape**, a click outside, or the same key again
  (while a page that a bar icon opened is showing, the key shows the main page first: that page has no "<").
  Main page, top to bottom: date and battery (percent and time left), Appearance / Lock / Power options buttons;
  volume slider (speaker icon mutes, the arrow opens Sound) and brightness slider (only with a backlight; the
  arrow opens Display); toggles (Wi-Fi, Bluetooth, Do not disturb, Dark style, Game mode, Game menu, Microphone;
  the arrows open their pages); power mode (Quiet / Balanced / Full speed through `moonphase`).
  The **Game menu** tile switches between the game menu and the desktop (`moonmirror home menu|desktop`); it is
  there only when the game menu is installed, and follows a switch made elsewhere while the panel is open.
  With a **game pad**, while the panel is open: the stick or the arrows move, the bottom button presses, the right
  one goes back, left and right move a slider, and the button that opened the panel (or Home) closes it.
  Pages, each also opened straight from the bar with `yutu-quick panel open SECTION`
  (`panel toggle SECTION` closes it again when that page is already showing):

  | SECTION | What it has |
  |---|---|
  | `wifi` | on/off, nearby networks (signal, padlock, tick on the one in use, "Saved"; "Connected, no internet" or "Sign in needed" when the network service says so, with a button that opens the sign-in page in the browser), look again, join (a small password card; user name + password for work/school networks; WEP keys), forget (asks first), errors in plain words: wrong password, password too short, out of range, no answer (a saved network stays saved unless its password was refused). Each state has its own words and controls (`wifi_view`): no Wi-Fi chip, Wi-Fi off, airplane mode (no switch for a hard block, the switch for a soft one; rfkill read once when the page opens), no answer from the network service ("Search again"), searching (spinner), none in range ("Search again"), connected (on top with a tick) |
  | `bluetooth` | on/off, look for devices (stops by itself after 20 s), devices with kind icons and battery, select to pair or connect, a Disconnect button on a connected one, forget (asks first); pairing codes shown large with Pair / Cancel, or a field to type a PIN |
  | `sound` | volume and mute, outputs and inputs (select one to make it the default), microphone level and mute; says so when the sound service does not answer |
  | `display` | brightness, and a button to Appearance's page with text size and colours (`moonmirror open colors`) |
  | `power` | battery percent and time left (or time to full), power mode |
  | `session` | Shut down and Restart (after a confirm), Sleep, Lock, Log out (after a confirm) |
  | `notifications` | Do not disturb switch (and a line when game mode is what holds notifications back), every notification the notification daemon still has, with its message (`makoctl list` and `history`), Clear from screen while pop-ups are on the screen |

  Aliases: `network`, `bt`, `audio`, `volume`, `brightness`, `battery`, `dnd`. No page ever opens a terminal.
- **On-screen display (OSD)**: a small pill near the bottom of the screen for volume, brightness, microphone
  mute and Caps Lock. It shows for 1.2 s after the last key press, never takes keyboard focus, and clicks go
  through it.

| Tool | Used for |
|---|---|
| `wpctl` (the sound service) | volume, mute, microphone, output list (`wpctl status`) and default output |
| `brightnessctl -e4 -n2 -c backlight` | brightness (same steps as the old binds) |
| `nmcli` | Wi-Fi on/off, network list, joining and forgetting (password via a 0600 `passwd-file`, never on a command line) |
| `/sys/class/rfkill` (+ `rfkill unblock wlan/bluetooth` for a soft block) | airplane key state: a hard block is explained, a soft block is lifted |
| The Bluetooth service over the system D-Bus (`bluez.py`) | Bluetooth on/off, devices, look for devices, pair/connect/disconnect/forget, the pairing agent (`org.bluez.Agent1`, KeyboardDisplay, default agent) |
| `nmcli networking connectivity` | what the network service last found out about the internet (the stored answer; no check is asked for) |
| `busctl get-property ... ConnectivityCheckUri`, `xdg-open` | the sign-in button: the address the network service checks, in the web browser |
| The network service's D-Bus signals | keep the Wi-Fi tile and list current while the panel is open (nothing subscribed while closed) |
| `bluetoothctl` | only `yutu-quick status` and machines without a system bus |
| `/sys/class/power_supply` | battery percent, time left / to full (falls back to `yutu-idle battery-label`) |
| `makoctl list` / `history` (`-j`, else plain text) / `dismiss --all` | recent notifications |
| The notification service's D-Bus signals | keep that page and Do not disturb current while the panel is open (nothing subscribed while closed) |
| `hyprshutdown` (else `hyprctl dispatch 'hl.dsp.exit()'`) | Log out, same as SHIFT + SUPER + E |
| `moonphase` (tea/bin) | power mode |
| `makoctl mode -a/-r do-not-disturb` | Do not disturb; the bar is told with `pkill -RTMIN+10 -x waybar` |
| `moonmirror show/set appearance.mode` | Dark style; `gsettings ... color-scheme` (the hint apps read) while it is automatic or without Moon Mirror |
| `moonmirror game on/off/status` | game mode (what SUPER + G does) |
| `yutu-idle lock` (else `loginctl lock-session`), `yutu-idle battery-label` | lock, battery line |
| `systemctl suspend / reboot / poweroff` | session page |
| `moonmirror open colors` | "Text size and colours" button on the display page |
| `hyprctl -j devices` (else `/sys/class/leds/*::capslock`) | Caps Lock state |

## Files

| Here | On Yutu |
|---|---|
| `bin/yutu-quick` | `/usr/local/bin/yutu-quick` |
| `lib/quickmoon/` | `/usr/local/lib/quickmoon/quickmoon/` |
| `systemd/yutu-quick.service` | `/etc/systemd/user/yutu-quick.service` |
| `README.md` | `/usr/local/share/quickmoon/README.md` |
| `desktop/full-moon/skel/.config/hypr/yutu-quick.lua` | `~/.config/hypr/yutu-quick.lua` (binds, layer rules, start) |

Undo: delete `~/.config/hypr/yutu-quick.lua` (the plain volume/brightness keys and SUPER + S from hyprland.lua
come back) and `systemctl --user stop yutu-quick`.

## Colours and shape

Read at start and again whenever Moon Mirror rewrites them (inotify, no polling), so the panel always follows the
active look (`lib/quickmoon/theme.py`):

0. `~/.config/yutu/look-colors.json` if it exists (the role file DESIGN 2.4 plans; yutu-theme-sync for Qt reads
   the same file): `canvas`, `text`, `muted`, `primary`, `primary_strong`, `secondary`, `highlight`, `danger`.
1. `~/.config/gtk-4.0/gtk.css` (Moon Mirror `render.gtk_css`): background, text, accent, filled-button and
   danger colours.
2. `~/.config/yutu/look.json`: the roles gtk.css does not carry yet (muted, second accent, third accent), corner
   radius (`windows.rounding`), motion (`animations.style/speed`), bar side (`bar.position`).
3. Full Moon defaults only if neither file exists.

Tokens from docs/DESIGN.md: 12/14/18 px type, 4 px spacing grid, radius scale r-4 (controls) / r (cards) / r+4
(the panel) / pill (toggles, OSD), level-2 elevation (1 px accent border at 35 %; the panel has no outer shadow and its layer surface is exactly
the sheet, since a shadow past the surface edge is cut off square: build #14's dark box; the OSD keeps an 8 px shadow
that fades inside its margin), 120 ms hover
transitions with the moonrise curve (none when motion is off), toggles "on" in the secondary role, sliders in
primary, chosen power mode in primary-strong; contrast guard on text and on-colours. Icons are drawn in code
(`icons.py`, 24 px grid, 1.75 px round strokes) in the text colour, so they need no icon theme.

## Start-up and cost (why it stays resident)

Measured on a development laptop (a different processor type, Python 3.9), 16 Dec 2026:
- `python3 -I -c pass`: 24.6 ms; `yutu-quick osd volume up` talking to a listening socket: 26 ms (median of 10;
  first cold run 37 ms). The client loads no GTK and uses the C `_socket` module, so a key press costs about
  one bare Python start.
- Yutu Builder VM (a VM app, emulated x86, 16 Dec 2026): bare `python3 -I -c pass` 126 ms; importing GTK 4 +
  libadwaita through PyGObject alone (no window yet) 1.14-1.16 s warm, 10.8 s on the first cold run. The VM
  is about 5x slower than that laptop for Python, so on real hardware expect roughly 0.2-0.3 s for the import plus
  building the windows and the first frame.

Decision: one resident process, started with the session. A start per use would put a few hundred ms between a volume
key and its pill (and a key held down repeats 25 times a second), and the panel would open visibly late. Resident,
it sleeps in the GLib main loop on one socket, the inotify watches, one D-Bus name watch (bluetoothd) and the
exported pairing agent: no timers and no signal subscriptions while hidden (the only timer is
the 1.2 s OSD hide), two worker threads asleep in `Condition.wait()`. Build #12's VM measured 134 MB in use (peak
152 MB, 324 slow-downs at the old 150 MB limit), so the unit now has `MemoryHigh=400M` / `MemoryMax=600M`: room
for software drawing, still a stop for a leak. 0 % CPU idle. Commands that may be slow (Wi-Fi scan,
`bluetoothctl` waiting for bluetoothd, `moonphase` and `moonmirror` which are themselves Python) run on a second
worker so they never delay the OSD.

If the app is not running, `yutu-quick osd ...` still changes the level itself and asks systemd to start the
app; `yutu-quick panel` starts it (`Type=notify`) and then opens.

Start-up order (build #12 took 57 s to get ready in the VM, against the old 90 s `TimeoutStartSec`; a start that
runs out of time is killed and restarted, and every bar click is dead meanwhile):
1. GTK and libadwaita start without the desktop portal (`GDK_DEBUG=no-portals`, `ADW_DISABLE_PORTAL=1`, only
   while they start; put back before anything else runs, so programs the panel opens still use the portal). Each
   of them otherwise waits up to 25 s for a portal that is still starting. The panel's colours come from the
   look files, so it needs nothing from the portal.
2. READY first of all (build #13 still took 52 s, because READY waited for GTK to load from the live USB): the
   daemon binds its socket and tells systemd READY before it reads any GTK library, gtk4-layer-shell included
   (quickmoon/app.py `main`). While GTK loads, a small thread (quickmoon/early.py) answers the socket: keys are
   done at once (no pill yet), a `panel` click is kept and shows one "Quick settings is starting" notification,
   and the thread ends as soon as the app is up, which then opens the kept panel. The unit has no `After=` on
   anything; `TimeoutStartSec=180` is only a backstop.
3. The OSD, then (first idle moment, or at once on the first `panel` command) the panel and the catcher.
   Then, one step per idle moment, the first show is warmed up on the hidden windows (quickmoon/app.py
   `on_warm`): realize them (this loads the graphics driver and makes the renderer), lay out every page (fonts
   loaded, text shaped) and draw a small off-screen picture with the panel's renderer (shaders compiled, glyphs
   cached). Build #14's VM paid all of that on the first click: panel built 4.4 s before the click, and still
   6.7 s from click to panel. Nothing is mapped or shown, and nothing runs afterwards. A click that comes after
   GTK is up but before this is done shows "Quick settings is starting" once, as the early thread does before
   GTK.
4. Each step writes one timed line to the journal (`journalctl --user -t yutu-quick -b | grep start-up`; if a
   live session has no user journal, `journalctl -b -t yutu-quick`): socket bound, READY sent, layer-shell
   loaded, gi: GLib loaded, gi: GTK loaded, gi imported, GTK and Adw init done, first window built, panel built,
   drawing set up, panel warmed, first panel command, first panel shown, first panel frame drawn. Each line
   gives the time on the monotonic clock (the journal's own clock), the time since the app started and the time
   since the step before, so the slow step shows at once. Only at start-up; nothing is written while idle.

Width: 452 px, what the toggle tiles need to show "Do not disturb" whole. Every other text has a width limit
(`NAME_CHARS`, `SENTENCE_CHARS` in app.py): a name ends in "..." with its full text as a tooltip, a sentence goes
on the next line, so neither can widen the panel.

Closing: Escape, focus moving to a window, or a click on the catcher: a clear full-screen layer under the panel
that also covers the bar while the panel is open (exclusive zone -1). Over the bar, it takes the pointer away
from the bar icon, so the bar's hover label goes away instead of sitting on the panel's title (build #13,
pictures 08, 10 and 22), and a click anywhere on the bar just closes the panel: the same icon closes it as
before, another icon needs a second click to open its own page. `yutu-quick panel toggle SECTION` (SUPER + S, or
a script) still switches an open panel to another section. The catcher is hidden while the panel is closed, so
it never blocks the bar. The catcher draws one clear frame on purpose: GTK sends no frame for
a window with nothing to draw, and the window manager never maps a layer surface without one (build #12, picture 33).

## Integration (for the integrator)

- **hyprland.lua**: add after the key binds section, before the Moon Mirror look line:
  `pcall(dofile, os.getenv("HOME") .. "/.config/hypr/yutu-quick.lua")`
  It replaces the six XF86 audio/brightness binds and SUPER + S (the game store then has no shortcut; it stays in
  the launcher and dock). desktop/README.md still lists SUPER + S for the game store.
- **The bar** (default bar config and Moon Mirror's `_module_conf`): make the right-side status modules open the panel:
  `"on-click": "yutu-quick panel toggle"` on `pulseaudio`, `network`, `battery`, `power-profiles-daemon`;
  `"on-click-right": "yutu-quick osd volume mute"` and `"on-scroll-up"/"on-scroll-down": "yutu-quick osd volume
  up/down"` on `pulseaudio` so scrolling also shows the pill. Or one module:
  `"custom/quick": {"format": "{icon}", "tooltip-format": "Quick settings", "on-click": "yutu-quick panel toggle"}`.
- **Moon Mirror hooks** (both optional; without them the panel already follows the look through look.json):
  1. Write the colour roles once per look change to `~/.config/yutu/look-colors.json` (atomic rename):
     `{"canvas", "text", "muted", "primary", "primary_strong", "secondary", "highlight", "danger": "#RRGGBB",
     "dark": bool}` (DESIGN 2.4; the same file yutu-theme-sync wants for Qt). Alternatively or as well,
     `@define-color yutu_<role>` lines in `render.gtk_css`. theme.py prefers either over its own mapping.
  2. `render.mako_config`: add the Do not disturb mode (already in the skel mako config):
     `[mode=do-not-disturb]` `invisible=1` `on-notify=none`, then `[mode=do-not-disturb urgency=high]`
     `invisible=0`. Without it, after the first look change the toggle switches a mode the notification daemon ignores.
  3. Optional: after applying a look, `yutu-quick reload` (not needed: the inotify watch already catches it).

## Tests

    python3 -m unittest discover -s desktop/quick-moon/tests

- `test_commands.py`: every tool call and parser with recorded output (fake runner), including "tool missing",
  "no backlight", "no Bluetooth adapter", rfkill unblock, password file mode/cleanup, wrong password cleanup.
- `test_theme.py`: gtk.css and look.json parsing, light/dark roles, contrast guard, CSS uses only grid sizes and
  role colours.
- `test_bluez.py`: Bluetooth with a fake D-Bus (`fakes.FakeBus`): device list and order, power with an rfkill
  retry, scan that stops by itself, pair -> trust -> connect, pairing codes (confirm, typed PIN/passkey, shown
  code, cancel, a newer question replacing an older one), plain-word errors, bluetoothd going away, signals only
  while open with one read per burst.
- `test_icons.py`, `test_cli.py` (socket protocol, single instance, sd_notify, client fallbacks, worker
  coalescing, Lua add-on structure, unit file), `test_app_smoke.py` (the whole GTK app driven against a
  stand-in `gi` module: build, open, every page and control, OSD, close).
- On a machine with GTK: `python3 tests/test_app_smoke.py --api 2>/dev/null | python3 tests/vm_api_check.py`
  checks that every GTK class, method and property the app uses exists. Run in the Yutu Builder VM on
  16 Dec 2026: 139 checked, 0 missing (GTK 4.24.2, libadwaita 1.10.0, gtk4-layer-shell 1.3.0,
  python-gobject 3.58.2). `luac -p` (Lua 5.5.1) passed on `yutu-quick.lua`.

## Not checked yet

Needs the VM or the laptop: the real windows (layer placement, blur, popin animation, the outside-click sheet,
focus-loss closing, Escape), the OSD's click-through input region and its fade, the Caps Lock bind (release +
non_consuming + ignore_mods), `hl.unbind` replacing the old binds, GTK start-up time on real hardware and resident memory, Wi-Fi
joining with `passwd-file` (the VM has no Wi-Fi) and whether the network service keeps that password for the next
start, the exact nmcli wording for a wrong password on the laptop's card, work/school (PEAP) networks, the laptop's
airplane key's rfkill behaviour, Bluetooth pairing with real devices (codes, the agent as default agent, a phone
starting the pairing), the GTK D-Bus calls (`register_object`, `bus_watch_name_on_connection`), the new
`makoctl history` text format, battery time on the laptop's battery, brightness (no backlight in the VM), and how
it looks in each of the 12 looks.
