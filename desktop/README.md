# Full Moon - the Yutu desktop

Full Moon is the Yutu desktop session: Hyprland (window manager), Waybar (top bar), kitty (terminal), fuzzel (app launcher), mako (notifications) and hyprpaper (wallpaper). You log in through greetd with the tuigreet login screen.

## Important: Hyprland now uses Lua

The plan said `hypr/hyprland.conf`. Hyprland 0.55 (May 2026) moved to a Lua config file, and Hyprland 0.57 (the version in Arch in December 2026) no longer reads `hyprland.conf` at all. So the config is `hypr/hyprland.lua`. hyprpaper still uses its own `hyprpaper.conf`.

Source: the Hyprland wiki (version 0.57) and the official 0.57.2 example config.

## Files

`full-moon/skel/` is copied to `/etc/skel`, so every new user gets these files in their home folder.

| File | What it does |
|---|---|
| `.config/hypr/hyprland.lua` | Window manager: porcelain colours, rounded corners, gentle animations, keys |
| `.config/hypr/hyprpaper.conf` | Wallpaper `/usr/share/backgrounds/yutu/full-moon-karst.png` on every screen |
| `.config/waybar/config.jsonc`, `style.css` | Top bar: 玉兔 Yutu label, moon-phase workspaces, clock, power phase |
| `.config/kitty/kitty.conf` | Terminal colours and font |
| `.config/fuzzel/fuzzel.ini` | App launcher look |
| `.config/mako/config` | Notification look |
| `.config/fastfetch/config.jsonc`, `jade-rabbit.txt` | `fastfetch` system info with an ASCII jade rabbit |
| `.config/gtk-3.0/`, `.config/gtk-4.0/` | Dark apps with a cobalt accent |
| `.config/fontconfig/fonts.conf` | Default fonts (monospace = Sarasa Mono SC, then Noto Sans Mono CJK SC) |

`full-moon/system/` is copied into `/` of the image:

| File | What it does |
|---|---|
| `etc/greetd/config.toml` | Login screen: tuigreet with the greeting "玉兔 Yutu — Full Moon", starts Hyprland with `start-hyprland` |

`full-moon/packages.txt` lists the Arch packages this needs (for the ISO builder).

## Keys

| Keys | Action |
|---|---|
| SUPER + Return | Terminal (kitty) |
| SUPER + D | App launcher (fuzzel) |
| SUPER + S | Quick settings (sound, brightness, Wi-Fi, Bluetooth, power); the game store app is in the launcher |
| SUPER + L | Lock the screen |
| SUPER + Space | Switch English / Pinyin |
| Print / SHIFT + Print / ALT + Print | Screenshot: screen / area / window (also SUPER + SHIFT + S for an area) |
| SUPER + Escape | Show the screen again while the privacy screen hides it (when the privacy screen is on) |
| SUPER + CTRL + 0 | Panic key: every effect off, press again to bring them back (Moon Mirror, Games and performance; can be changed or cleared) |
| SUPER + , (comma) | Moon Mirror (look and feel) |
| SUPER + G | Game mode on/off by hand |
| SUPER + Q | Close window |
| SUPER + F | Fullscreen |
| SUPER + V | Float / tile window |
| SUPER + 1 ... 9 | Go to workspace |
| SUPER + SHIFT + 1 ... 9 | Move window to workspace |
| SUPER + SHIFT + E | Log out |
| SUPER + mouse drag | Move (left button) / resize (right button) |

Note: if the Hyprland config has an error, Hyprland adds its own emergency keys, where SUPER + Q opens a terminal.

## Moon Mirror and game mode

The look (colours, wallpaper, bar, dock, borders, animations, widgets...) is set in **Moon Mirror**
(`desktop/moon-mirror`). It writes `hypr/yutu-look.lua` (loaded at the end of `hyprland.lua`), the Waybar,
kitty, fuzzel, mako and GTK files, and starts hyprpaper, Waybar and its own helpers at login
(`moonmirror session-start`). Game mode turns the heavy effects off while a game runs. At the login screen,
F3 offers **Moon Gate**: the game store app's big-screen interface in gamescope, without the desktop.

## Workspaces = moon phases

1 New Moon, 2 Crescent, 3 First Quarter, 4 Waxing Gibbous, 5 Full Moon, 6 Waning Gibbous, 7 Last Quarter, 8 Old Crescent, 9 Mid-Autumn (mooncake). All nine always show. To keep the bar short, Waybar shows only the moon emoji; hover over it to see the number and name.

## Power phases

The bar shows the power profile as a moon phase. Click it to change, or use `moonphase` in a terminal:
Crescent = power saver, Half Moon = balanced, Gibbous = performance.

## Fonts

- Brush font **Ma Shan Zheng** (OFL, from `branding/fonts/`) is used only for the 玉兔 Yutu label and the clock.
- Everything else uses Noto Sans / Noto Sans CJK SC.
- The terminal uses **Sarasa Mono SC** with **Noto Sans Mono CJK SC** as fallback. Brush fonts are not monospace (letters have different widths), so they would break columns in a terminal. They are for titles only.
- Moon emoji in the bar need `noto-fonts-emoji`.

## Colours

All colours come from `branding/palette.json`. The terminal needs 16 colours, so kitty adds a few in-between shades (plum blossom, celadon, lifted ink); they are marked with `*` in `kitty.conf`. Lantern red is used only for errors and urgent items.

## Things to know

- **Chinese text on the login screen.** tuigreet runs on the plain Linux text console, and that console cannot draw Chinese characters. "玉兔" will likely show as blank boxes there; "Yutu — Full Moon" shows fine. Fixes for later: use a graphical greeter (for example ReGreet inside the `cage` kiosk), or drop 玉兔 from the greeting.
- **Live ISO user.** The live ISO has a user called `yutu` with no password (in the groups wheel, video, input, audio). greetd logs it in by itself and starts Full Moon. After you log out, the normal login screen shows: type `yutu` and press Enter at the password prompt. `sudo` works without a password, on the live ISO only. These live-only files live in `os/archiso/airootfs/etc/` (`passwd`, `shadow`, `group`, `gshadow`, `sysusers.d/yutu-live.conf`, `sudoers.d/10-yutu-live`, `greetd/yutu-live.toml`, `systemd/system/greetd.service.d/yutu-live.conf`, `systemd/system/display-manager.service`). None of them is copied to the installed system: there, greetd uses `etc/greetd/config.toml` from this folder and has no auto-login.
- **Wallpaper path.** The branding builder must install `full-moon-karst.png` to `/usr/share/backgrounds/yutu/`.
- **The game store app** needs the `[multilib]` repo. **NVIDIA** drivers come from the Arch repos at install time; nothing proprietary is in the ISO.
- Nothing here was run on Linux yet (this was written on the development computer). JSON, TOML and XML files were checked for syntax; the Lua file parses as valid Lua and runs against a stand-in `hl` object, but has not been loaded by a real Hyprland. First real test: boot the ISO in a VM, run `hyprctl configerrors`.
