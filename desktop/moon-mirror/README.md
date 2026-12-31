# Moon Mirror — Yutu's look-and-feel app and game mode

Open it with **SUPER + ,** (comma), from the app launcher (there it is called "Appearance"), by right-clicking the 玉兔 Yutu
label on the bar, or with `moonmirror` in a terminal.

## What you can change

| Section | What |
|---|---|
| Looks | Ready-made looks (cards with a live preview), save your own, import/export `.yutulook` files, undo everything. Chinese looks: Shanshui 山水, Meihua 梅花, Jinli 锦鲤, Yeyu 夜雨, Qiqi 漆器, Qingci 青瓷, Panlong 蟠龙 (the dragon that looks at you), Liuguang 流光 (glow field + hologram screen), Chihe 赤核 (black and glowing red: an energy core with an electric helix) |
| Colours | Background, surface, text, muted text, three accents, urgent. Every program follows them: windows, bar, dock, terminal, launcher, notifications, GTK apps, shader wallpapers |
| Wallpaper | Still picture, plain colour, **video** (mp4/webm/mkv/mov), **animated GIF**, or a **moving shader** (10 built in: moon tide, karst aurora, ink stars, jade rain, neon grid, ink mountains in mist, falling plum blossom, koi pond, neon rain on a window, red core; or your own `.frag`); frame cap, speed, fit. Three **3D wallpapers that can look at you**: Gaze Dragon, Gaze Lion, Glow Field (still, spin, breathe or chase), with an optional camera switch "Use the camera" (see below). Two still pictures drawn in code: red lacquer lattice and celadon crackle |
| Bar | Top/bottom/left/right; 11 styles: floating, attached, islands, pill, **neon** (glowing slanted plates), **terminal** (`[ ]` prompt look), **glass** (frosted), **lattice** (dark wood, red seal), **scroll** (paper and rollers), **pagoda** (three roofed islands), **tactical** (dense capitals); glow strength and motion (off, hover fades, flash on workspace change) for the new styles; height, see-through, text size; pick items for left/centre/right (18 kinds incl. real moon phase, CPU, RAM, GPU awake/asleep, media, game mode, Askaroo); workspace labels (moons, numbers, dots, tea characters) |
| Dock | On/off and icon size of Yutu's dock (`yutu-dock`), which is always at the bottom. Its apps are kept or removed in the dock itself: right-click an app |
| Windows | Gaps, border width, rounding and corner shape, gradient borders with up to 6 colours, gradient angle, **spinning border**, inactive border, see-through, dim inactive, blur (size, passes, colour boost), shadows |
| Motion | Animation style: calm, snappy, bouncy, dramatic, drift, off — and a speed multiplier |
| Effects | **Screen effects** drawn over the whole screen: neon scanlines, tube curve, colour split at the edges, neon edge glow (still, spin, breathe, chase), film grain, warm night (tea amber), rice paper, ink-wash edges, **hologram foil** (the whole screen as a holographic card; text stays readable); one-click mixes "Neon Night", "Old Monitor", "Scroll Paper", "Tea Light", "Hologram". **Cursor trails** (comet, sparkle, neon, ember, ink brush) and **click effects** (ripple, shockwave, burst, ink drop) in any look colour, cinnabar or ink. **How windows open**: pop, zoom, slide, rise, fold |
| Cursor, icons, fonts | Cursor theme and size, icon theme, interface / terminal / title fonts, text size |
| Sounds | Event sounds on/off, sound theme, a notification sound file |
| Widgets | Clock, real moon phase, CPU/RAM, a note — in any corner, any size |
| Askaroo | Show, size, opacity, frame rate, corner |
| Performance | Game mode on/off, what it turns off, power phase in games, lowest-latency (tearing) option, which graphics card games use, the gamemode daemon, which windows count as games, "always light" |

## Effects and what they cost

The standard look has no screen or pointer effect and no turning border on; some of the other looks turn effects on.
Game mode pauses all of them by default (the list is on the Advanced page).

- **Screen effects** are one small shader that the window manager itself runs (no extra program). While the screen
  does not change, the window manager draws nothing, so they cost nothing at idle. When something changes they add one light
  pass (estimated well under 1 ms a frame). Tube curve and colour split repaint the whole screen on any change
  instead of only the changed part. **"Moving screen effects"** is the one costly switch: it makes the window manager
  redraw the whole screen every frame at the screen's refresh rate (it cannot be capped), so it is off by
  default, off on battery (checked each time a look is applied) and off in games.
- **Cursor trails and click effects** use one small helper (`moonmirror-pointer.service`) that only runs when
  one of them is on. It sleeps until you click or move the mouse, draws at most 60 frames a second, and hides
  its overlay again when the effect is over. Clicks still reach the window underneath. A trail starts up to
  0.1 s after the mouse starts moving.
- **Bar styles** are only CSS: no program, no polling. Nothing animates forever; "flash" pulses 3 times.
- **How windows open** is the window manager's own animation: no extra cost.

From the command line: `moonmirror fx` lists the mixes, `moonmirror fx "Neon Night"` or `moonmirror fx off`;
`moonmirror set pointer.trail ink pointer.click ink-drop`; `moonmirror set bar.style lattice`.

## Wallpapers that look at you (camera, off by default)

Pick **Gaze Dragon**, **Gaze Lion** or **Glow Field** as the wallpaper (or the looks Panlong 蟠龙 / Liuguang
流光). Without the camera they show a still, straight-on picture that already seems to look at you. With
**Wallpaper > "Use the camera"** switched on, the laptop's camera finds your face, and
the picture turns to look at you and shows depth like a window as you move your head.

From the command line: `moonmirror set gaze.enabled on` / `moonmirror gaze off` / `moonmirror gaze status`.

Privacy:
- Off until you switch it on. The camera is opened only while the switch is on AND a tracking wallpaper is
  showing AND the desktop can be seen: it closes (its light goes off) while any tiled or fullscreen window
  is on the workspace (whatever "Pause when covered" says), while the screen is locked or off, while the
  wallpaper process is not running (crashed or failed), and in game mode (where the tracker is stopped
  altogether). Lock and screen-off have no event in the window manager, so they are checked every 2 s: after locking,
  the camera can stay open up to 2 s.
- Camera pictures stay inside the tracker's memory (video pipeline buffers, dropped right after the face
  detector looked at them). They are never written to disk, logged, shown or sent anywhere. Only your
  position (three numbers) goes to the wallpaper, over a local socket only you can write to. The service may
  not open any network socket (systemd `RestrictAddressFamilies=AF_UNIX AF_NETLINK`).
- While the camera is open (from the moment it starts opening) an eye (◉, in the look's warning colour) is first on the right of the bar (without the bar
  the camera does not start). Click it: the camera closes at once and the switch goes off.
- The face detector is a classical cascade from the `opencv` package (via `gst-plugin-opencv`),
  run on the computer; nothing is downloaded and no model is trained on you.

Settings (Wallpaper page): camera field of view `gaze.fov` (70 degrees; tune it if the picture turns too
much or too little), `gaze.device` (auto or /dev/videoN), `gaze.mirror` (for cameras that flip the picture),
`wallpaper.live_scale` (size of moving 3D frames, 0.5), `wallpaper.glow_style`.

Cost:
- Switch off, or another wallpaper: no tracker process at all.
- Tracker running with the camera closed (covered, locked): 0% CPU, about 71 MB.
- Camera open, face in view: estimated 4-6% of one CPU core (15 face checks a second) plus the camera's own
  power; nobody in view for 10 s: about 1-1.5% (4 checks a second).
- Wallpaper: a still viewer sends nothing, so nothing is redrawn (a still face's detector jitter is held back
  by a dead band: in synthetic tests with 1-2 px of box noise, under 12 messages a minute after the first
  second or two; real-camera noise not measured yet). While you move, at most 20 redraws a
  second; the dragon and lion draw those at half size and lower quality (estimated 10-20 ms of the integrated
  GPU each on the laptop), then one sharp full-size frame 0.3 s after you stop (estimated 50-130 ms once).
  Glow Field is cheap (estimated under 1 ms a frame) and always full size.
- All CPU and laptop GPU numbers above are estimates from a VM and the development computer.

## Game mode (why crazy looks cost no frames)

When a game window opens (games from a game store, the game scaler `gamescope`, `.exe` windows — editable list) or a game is started
with `yutu-game`, Moon Mirror:

1. turns off what you ticked under Performance (default: blur, shadows, animations, spinning border, dim,
   see-through, moving wallpaper, widgets, Askaroo, screen effects, moving screen effects, pointer effects,
   bar motion);
2. sets the power phase to **Gibbous** (performance) on mains power, Half Moon on battery;
3. hides non-urgent notifications;
4. with `yutu-game`, also runs the game through the gamemode daemon and, on a laptop with two graphics
   chips, on the big card (through prime-run where the card needs it).

Everything comes back when the last game closes. **SUPER + G** switches game mode by hand; the button
"Preview game mode" in the app shows in the small picture what changes.

In a game store: open the game's properties and put `yutu-game %command%` in its launch options.

### Built to cost nothing when idle

- No moving wallpaper and no widgets = no extra process at all (hyprpaper shows still pictures).
- Wallpapers do not move unless you switch on **Moving wallpaper** (Wallpaper page, or
  `moonmirror set wallpaper.animate on`). Off, a shader wallpaper is drawn once as a still picture: no CPU.
- Moving wallpapers are drawn at a capped frame rate (30 by default), never at the screen's refresh rate,
  and stop completely in game mode and while windows cover the screen.
- The game watcher sleeps on the window manager's event socket (wakes only on window events, plus once a minute
  to tidy up after crashed games). Its service is limited to 80 MB.
- The desk service runs at low priority (nice 10, small CPU weight, idle disk priority, 300 MB soft cap).

## Command line

```
moonmirror keys                        every setting, its type and default
moonmirror set windows.rounding 20 windows.border_spin on
moonmirror looks / use "Neon Karst" / save "My Look"
moonmirror export my.yutulook / import my.yutulook
moonmirror game on|off|status
moonmirror fx ["Neon Night" | "Old Monitor" | "Scroll Paper" | "Tea Light" | "Hologram" | off]
moonmirror gaze [status | off]         the camera viewer tracker (see "Wallpapers that look at you")
moonmirror restore                     put back the config files from before Moon Mirror
```

## Files

- Your look: `~/.config/yutu/look.json`. Your saved looks: `~/.local/share/yutu/looks/`.
- Moon Mirror writes `hypr/yutu-look.lua`, `hypr/yutu-screen-*.frag` (only while screen effects are on),
  `hypr/hyprpaper.conf`, `waybar/*`, `kitty/yutu-look.conf`,
  `fuzzel/fuzzel.ini`, `mako/config`, `gtk-3.0/*`, `gtk-4.0/*` in `~/.config`, and a few keys in Askaroo's
  `settings.json`. Files it replaces the first time are kept in `~/.config/yutu/before-moonmirror/`.
- Imports are checked: only known settings, only colours/numbers in range, at most 8 files and 160 MB,
  files only by fixed safe names, nothing is ever run.

## Source layout

`lib/moonmirror/` (look, render, apply, game, sky, desk, app, cli, screenfx, pointerfx, barstyles, gaze),
`bin/moonmirror`, `share/presets`, `share/shaders` (wallpapers), `share/screen-fx` (screen effect parts),
`share/wallpapers` (SVGs; the ISO build turns them into PNGs), `share/applications` (Appearance and AI Code),
`systemd/` (user units), `tests/` (`python3 -m unittest discover -s tests`).

## AI coding helper

**SUPER + A** (or "AI Code" in the app launcher) opens an AI coding assistant in `~/Projects`, in a terminal window
where you ask in plain words. While the assistant is not installed, a small window comes instead: it says what will
happen and installs nothing until you press Install (`yutu-ai setup` is the same in a terminal).
The assistant gets a plain manual (`~/.config/yutu/ai/AGENTS.md`) that tells it to change the look only through
`moonmirror`, to take a snapshot before system changes and to ask before using sudo. See `docs/AI-CODING.md`.

## Known gaps

- Askaroo does not read `yutuCorner` yet (his Yutu build needs one line to honour it); size, see-through
  and frame rate already work through his own settings keys.
- Changing the list of game window classes needs the watcher restarted (`systemctl --user restart
  moonmirror-watch`); the app does it on the next login.
- Nothing here has run on the laptop; see docs/ROADMAP.md for what was checked where.
- Screen effects, pointer effects and the new bar styles have only been tested as pure functions on the development computer
  (shaders compiled in a browser); none has run in the window manager or the bar yet.
- Viewer tracking (gaze.py, the desk's socket and offscreen buffer, the eye on the bar) has run only as unit
  tests and, for the tracker, in the builder VM with offline still pictures. No real camera, window manager, bar
  or laptop GPU yet. The 70-degree field of view is a guess. The composed shaders were compiled only as GLSL
  ES 3.00 in a browser (the laptop's desktop OpenGL 3.3 path has not compiled them).
- Battery is checked when a look is applied, not when the charger is pulled: re-apply (or leave and enter
  game mode) after unplugging to turn moving screen effects off.
