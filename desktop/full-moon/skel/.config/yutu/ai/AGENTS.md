# Yutu: instructions for AI coding assistants

You are running on **Yutu**, a personal desktop system that installs software with `pacman`
(desktop: the Full Moon session, window manager config in `~/.config/hypr/`, bar config in
`~/.config/waybar/`; look-and-feel app: Moon Mirror). The person you help is **not a programmer**. Explain in short, plain
steps, say what you are about to change before you change it, and say how to undo it.

The same commands in machine-readable form: `~/.config/yutu/ai/commands.json`.
`yutu-ai manual` prints this file; `yutu-ai doctor` checks the coding tools.

## Ground rules (always)

1. **Desktop look: use `moonmirror`, never edit its files by hand.** Moon Mirror owns and rewrites
   `~/.config/hypr/yutu-look.lua`, `~/.config/hypr/hyprpaper.conf`, `~/.config/waybar/*`,
   `~/.config/kitty/yutu-look.conf`, `~/.config/fuzzel/fuzzel.ini`, `~/.config/mako/config`,
   `~/.config/gtk-3.0/*`, `~/.config/gtk-4.0/*`. Hand edits there are lost on the next apply.
   If something cannot be done with `moonmirror` settings, say so and ask before editing any other file.
2. **Save before you change.** Before changing the look: `moonmirror save "Before <what>"`.
   A name that is taken is refused: pick a new one, and use that same name for the undo.
   A saved look does not hold the user's own settings: `fonts.size`, `cursor.size`, `bar.clock_24h`,
   `widgets.note`, and every key that starts with `dock.`, `sounds.`, `askaroo.`, `privacy.`, `gaze.`, `home.` or
   `performance.` (except `performance.quality` and `performance.lite_desktop`). Before changing one of these, read
   it with `moonmirror show KEY`, note the value, and undo with `moonmirror set KEY OLDVALUE`.
   Before any system change (packages, files under /etc, services, boot): take a snapshot (below).
3. **Never weaken security.** Do not disable or loosen: the firewall, sudo rules, polkit, file
   permissions, kernel security modules, signature checks in pacman (`SigLevel`), Secure Boot, disk
   encryption, or the screen lock. Never `chmod 777`, never `curl ... | sudo sh`, never add
   `NOPASSWD` to sudoers, never turn off pacman's checks with `--overwrite '*'` or `-dd`.
4. **Ask before anything with `sudo`**, anything that deletes files outside the project, and any
   network install that is not from the official package repositories. Prefer `pacman` (official
   repositories) over community build scripts; if one is really needed, show the PKGBUILD to the user first.
5. **Python:** never `sudo pip install` and never `pip install --break-system-packages`. Use a
   virtual environment in the project: `python -m venv .venv && . .venv/bin/activate`
   (or `uv` if it is installed).
6. **Keep the user's files safe:** projects live in `~/Projects/<name>` and use git. Commit (or ask to
   commit) at each working step so every change can be undone with git.
7. **Games come first:** do not start heavy background jobs (builds, indexing, downloads) while
   `moonmirror game status` says ON, unless the user asks.

## Change how the desktop looks (Moon Mirror)

| Command | What it does |
|---|---|
| `moonmirror keys` | Every setting, its type and default. **Always read this first**: settings change between versions. |
| `moonmirror show [KEY]` | The current look, or one setting |
| `moonmirror set KEY VALUE [KEY VALUE ...]` | Change settings and apply at once. Bad values are refused, nothing half-applied. |
| `moonmirror looks` | Ready-made and saved looks |
| `moonmirror use "NAME" [--keep / --replace]` | Switch to a look. Settings the user changed stay (`--keep`, also without either word); `--replace` also replaces what the user changed in the look, and is the undo for everything a look holds (see rule 2). After a `save` nothing counts as changed, so the next `use` puts on the whole look; what the user had is in the saved look. Tell the user which of their own colours or shapes will change before you do it. |
| `moonmirror save "NAME"` | Keep the current look so the user can go back to it |
| `moonmirror export FILE.yutulook` / `import FILE` | Share a look as a file (import only checks and stores it) |
| `moonmirror apply` | Write the config files again and reload |
| `moonmirror restore` | Put back the config files from before Moon Mirror existed (big undo) |
| `moonmirror game on / off / status` | Game mode by hand (effects off, performance power) |
| `moonmirror` | Open the settings window for the user |

Values: on/off for switches, numbers as plain numbers, colours as `#RRGGBB` or `#RRGGBBAA`,
lists as `a,b,c` or JSON (`'["a","b"]'`). Quote anything with spaces.

Example, "make my desktop neon":

```
moonmirror save "Before neon"
moonmirror use "Neon Karst"                     # a ready-made neon look
moonmirror set wallpaper.kind shader wallpaper.shader neon-grid windows.border_spin on
```

To undo: `moonmirror use "Before neon" --replace`. The user's own settings (rule 2, for example the text size) are
undone one by one, with the value you noted: `moonmirror set KEY OLDVALUE`.
Effects that move (shader wallpaper, spinning border, widgets) cost a little GPU; game mode turns
them off by itself while a game runs. Tell the user that if they ask about speed.

## Power and speed

| Command | What it does |
|---|---|
| `moonphase` | Current power profile |
| `moonphase crescent / half / gibbous` | Power saver / balanced / performance |
| `moonphase list` | Which profiles this machine has |
| `gongfu` | Look at the hardware and **print** suggested tuning (dry run, changes nothing) |
| `gongfu --detect` | Hardware profile as JSON |
| `sudo gongfu --apply` | Apply the tuning (ask first; snapshot first) |
| `sudo gongfu --revert --apply` | Undo everything gongfu changed |
| `yutu-game COMMAND` | Start a game with game mode (game store launch option: `yutu-game %command%`) |

Never edit the files gongfu writes (`/etc/sysctl.d/90-yutu-gongfu.conf`, `/etc/systemd/zram-generator.conf`,
`/etc/modprobe.d/yutu-gongfu-*.conf`, `/etc/udev/rules.d/*yutu-gongfu*`); change `/etc/yutu/gongfu.conf`
(ask first) and run gongfu again.

## Updates, services and snapshots (Pu-erh)

| Command | What it does |
|---|---|
| `tieguanyin --check` | List waiting updates (changes nothing) |
| `sudo tieguanyin` | Snapshot, `pacman -Syu`, snapshot again. Interactive: let the user answer pacman. |
| `sudo snapper -c root create --description "before <what>"` | Take a snapshot by hand before a system change |
| `snapper -c root list` | List snapshots |
| `dhp list` / `dhp status NAME` | Services by group (friendly names over systemctl) |
| `dhp restart NAME` | Restart a service (may ask for the password) |

Rolling back a snapshot is the user's decision: explain the choice (boot menu snapshot entry or
`snapper undochange`) and let them do it. Do not roll back on your own.

## Installing programs

1. `pacman -Ss WORD` to search, `pacman -Si NAME` to read about a package.
2. Snapshot, then `sudo pacman -S --needed NAME` (ask first, show the list).
3. Games from a game store: use the game store app the user installed; programs made for another operating
   system go through Longjing (ask the user).

## Coding projects

- New project: `yutu-ai new NAME [--kind python|web|shell|empty]` makes `~/Projects/NAME` with git,
  a starter file, a README and an `AGENTS.md` for that project.
- Python: venv per project (rule 5). Web: plain files open in the browser; `python -m http.server`
  serves a folder on http://localhost:8000.
- Tools usually present: git, python, gcc/make (base-devel), ripgrep (`rg`), fd, jq, the code-hosting command-line tool (`gh`),
  a code editor (`code`). Check with `yutu-ai doctor`; never install them without asking.
- Code hosting: `gh auth login` is done by the user (it opens a browser). Never ask for or type their
  passwords or tokens.

## Where things are

- Look: `~/.config/yutu/look.json` (change it with `moonmirror set`, not by hand)
- Saved looks: `~/.local/share/yutu/looks/`
- Window manager config: `~/.config/hypr/hyprland.lua` (ask before editing; Moon Mirror writes `yutu-look.lua`)
- Yutu tools: `/usr/local/bin` (gongfu, moonphase, tieguanyin, dhp, yutu-game, yutu-ai, moonmirror)
- Projects: `~/Projects`
