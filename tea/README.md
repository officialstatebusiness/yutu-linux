# Tea tools

Small helpers with tea names. They are friendly front-ends only; underneath, Yutu is a normal Arch system.

**Da Hong Pao is not a new init system.** Yutu boots with systemd, like Arch. `dhp` only passes commands to `systemctl`. Replacing systemd would break the game store app, the compatibility layer, the desktop, logind, PipeWire and most Arch packages, which all expect systemd.

## Where things go

| In this folder | Installed to |
|---|---|
| `bin/dhp`, `bin/tieguanyin`, `bin/moonphase`, `bin/yutu-firstboot` | `/usr/local/bin/` (mode 755) |
| `share/tea-names.conf` | `/usr/local/share/yutu/tea-names.conf` |
| `man/man1/*.1` (built from `man/src/*.md`) | `/usr/local/man/man1/`: `man dhp`, `man tieguanyin`, ... |
| `systemd/yutu-firstboot.service` | `/etc/systemd/system/`, enabled (link in `multi-user.target.wants/`) |
| `share/pacman-hooks/90-yutu-boot-guard.hook` | `/usr/local/share/yutu/pacman-hooks/`; yutu-install puts it in the installed system's `/etc/pacman.d/hooks/` (never on the live USB) |

## Manual pages

Every tool in `bin/` has a short page: `man gongfu`, `man yutu-game` and so on. Edit the source in
`man/src/NAME.md` (a small Markdown subset, described at the top of `man/mkman.py`), then rebuild with
`python3 tea/man/mkman.py`; the built pages in `man/man1/` are committed, so building the image needs no extra
step. `tests/test_man_pages.py` fails when a tool has no page, a built page is out of date, or a page and the
tool's `--help` name different options.

## Name map

| Group | Tea name | systemd unit | What it is |
|---|---|---|---|
| Boot | Da Hong Pao | yutu-firstboot.service | First-boot setup (Da Hong Pao is also the name of the whole boot layer) |
| Desktop | Full Moon | greetd.service | Login screen and desktop |
| Network | Lapsang Souchong | NetworkManager.service | Networking |
| Network | Keemun | bluetooth.service | Bluetooth |
| Network | White Peony | systemd-timesyncd.service | Clock sync |
| Power | Silver Needle | power-profiles-daemon.service | Moon-phase power profiles |
| Storage | Pu-erh | snapper-timeline.timer | Hourly btrfs snapshots |
| Storage | Pu-erh Cleanup | snapper-cleanup.timer | Removes old snapshots |
| Storage | Oolong Trim | fstrim.timer | Weekly SSD trim |
| Updates | Tieguanyin Leaves | yutu-mirrors.timer | Weekly fresh package download list |
| Sound | Jasmine Pearl | user: pipewire.service | Sound server (per user) |
| Sound | Jasmine Blossom | user: wireplumber.service | Sound devices (per user) |

Other names: Tieguanyin = the update helper below. Longjing = Windows compatibility (Phase 2, not built yet). Crescent / Half Moon / Gibbous = power profiles.

To add a name, add a line to `tea-names.conf`: `group | tea name | unit | note`. Put `user:` before per-user units. A user can keep their own list in `~/.config/yutu/tea-names.conf` (it replaces the system list).

## dhp (Da Hong Pao)

```
dhp list                       services by group, with state (● running, ○ stopped, ✕ failed)
dhp status lapsang-souchong    status (tea name or unit name; case, spaces and dashes don't matter)
dhp start | stop | restart <name>
dhp enable | disable <name> [--now]
dhp brew                       reload unit files (systemctl daemon-reload); dhp brew --user for user units
dhp --help
```

- A short name works if it is unique (`dhp status lapsang`). If it matches two teas, dhp lists them and does nothing.
- Stopping, restarting or disabling greetd, NetworkManager, D-Bus or `systemd-*` units asks first. Without a terminal it refuses unless you add `--yes`.
- Changes need admin rights; systemd asks for the password itself (polkit). dhp never uses sudo on its own.
- Colours follow the palette; set `NO_COLOR=1` to turn them off.

## tieguanyin (updates)

```
tieguanyin --check     list waiting updates; changes nothing, no root needed (uses checkupdates from pacman-contrib)
sudo tieguanyin        Pu-erh snapshot, pacman -Syu, matching "after" snapshot
sudo tieguanyin --no-snapshot
tieguanyin --check-boot   check that every kernel and start-up image reached the boot folder
```

- Snapshots are taken only if snapper has a `root` config. If the `snap-pac` package is installed, it takes them instead (no doubles).
- If the "before" snapshot fails, nothing is updated.
- pacman stays interactive: nothing is auto-confirmed. If pacman's lock file exists, tieguanyin stops and does not delete it.
- Before anything changes: it stops if /etc/fstab lists /boot, /efi or /boot/efi and that is not mounted (a kernel
  update would miss the boot menu), if /boot is nearly full, and if the main disk or the package cache's disk has
  less than 3 GB free (it names `paccache -rk1` and old snapshots as ways to make room, and asks before going on).
- It stops on a laptop battery below 30% with no charger plugged in (asks first on a terminal). A game pad's battery
  does not count.
- It stops when the computer's clock is more than a day behind the last time packages were installed (package
  signatures would look "not valid yet"), and says how to turn on automatic time (asks first on a terminal).
- While pacman runs, the computer is kept awake: closing the lid, the power button, the sleep key and the idle timer
  cannot suspend or turn it off half way (`systemd-inhibit`; plain pacman where that is not available).
- `tieguanyin --check` (and a stopped update) warns when this computer's package lists are newer than what is
  installed, i.e. refreshed without a full update: until `sudo tieguanyin` has run, nothing should be installed
  with `pacman -S` (a partial update, the classic way programs stop starting).
- When pacman stops only because downloads failed (a server out of date or gone), it gets a fresh download list
  (`yutu-mirrors`) and tries once more, by itself. Only once, and only when the list really changed.
- If pacman stops, it says what to do next (run it again, a fresh download list with `sudo yutu-mirrors`, the
  "before" snapshot) and still checks the boot files, since some packages may already have been replaced.
- Old software keys: when the keyring package itself has an update, it is installed first.
- After the update: each kernel must be in the boot folder with a start-up image built after it (else "Do NOT
  restart yet" and exit code 3); new `.pacnew` settings files, failed services and "restart soon" are reported.

### Drivers built for each kernel

After an update, an undo or a repair (and with `--check-boot`), tieguanyin checks that every driver built on this
computer (DKMS: the graphics card's `nvidia-open-dkms`, some Wi-Fi and pad drivers) is "installed" for every
kernel a package owns. When one is missing (most often: no headers package for that kernel), it says "Do NOT
restart yet" and how to build it: that kernel would start without the driver, which on a desktop whose screen hangs
off the graphics card is a black screen.

### After an update was cut off

```
sudo tieguanyin --repair   after a power loss or forced restart during an update
```

- pacman keeps a lock file while it works. When an update is cut off, the file stays and every later update stops
  ("unable to lock database"). tieguanyin now tells such a left-over lock from a running update (it never touches
  the lock while a package tool runs), and `--repair` removes it.
- It then checks every package the cut-off update touched (`pacman -Qk`) and puts back the ones missing files
  (pacman asks first), checks the boot files, and says to finish with `sudo tieguanyin`. Without a connection,
  `--undo` puts back the earlier versions from the package cache instead.

### Undo the last update

```
sudo tieguanyin --undo     put back the package versions from before the last update
```

- Reads the last update from pacman's own record (`/var/log/pacman.log`) and takes the earlier versions from
  pacman's package cache (`/var/cache/pacman/pkg`, where the weekly clean-up keeps the 3 newest copies of each).
  It does not need snapshots and works on any disk layout.
- Shows the list first; pacman asks before it changes anything. Packages the update newly installed stay; packages
  it removed come back.
- If any earlier version is no longer in the cache, it changes nothing (half undone is worse than not at all) and
  points to the Pu-erh "before" snapshot instead.
- The same checks as an update run first (boot partition mounted, room in /boot, battery), with a snapshot pair and
  the boot-file check after.

## yutu-mirrors (fresh download list)

```
sudo yutu-mirrors      refresh /etc/pacman.d/mirrorlist now (yutu-mirrors.timer does it once a week, on mains power)
```

- Asks reflector for https servers synced in the last 12 hours, tries the 30 best from this computer and keeps the 10 fastest.
- The new list goes to a temporary file first. It replaces the old list only if it holds at least 3 servers, so a run with no network never leaves an empty list. The old list is kept as `mirrorlist.yutu-old`.
- To keep a list of your own: `sudo touch /etc/yutu/mirrors-manual`.
- Does nothing on the live medium.

## yutu-boot-guard (pacman hook)

Before pacman installs or updates any kernel, whoever started it (tieguanyin, plain `pacman -Syu`, another
tool), `yutu-boot-guard` checks that the boot partition listed in `/etc/fstab` (`/boot`, `/efi` or `/boot/efi`,
not `noauto`) is mounted. If it is not, the whole update is stopped before anything changes, with the
`sudo mount` command to type. A kernel installed while the boot partition is unmounted never reaches the
boot menu, and the old kernel then starts without its modules. It also stops the update when
/boot is too full to write the kernel and its start-up images again (free space under half their size, at least
64 MB; `YUTU_BOOT_MIN_FREE_MB` sets another amount, `0` turns this off), because a start-up image cut short leaves
a computer that does not start. Anything the guard cannot read or measure counts as fine.

## moonphase (power)

```
moonphase              current phase
moonphase crescent     power saver
moonphase half         balanced
moonphase gibbous      performance (only if the hardware supports it)
moonphase list         which phases this machine has
```

Uses `powerprofilesctl` from power-profiles-daemon. The Waybar power module shows the same names.

## yutu-firstboot

`yutu-firstboot.service` runs once on the first boot (`ConditionFirstBoot=yes`, meaning `/etc/machine-id` is empty). It runs `/usr/local/bin/yutu-firstboot`, which:

1. enables and starts NetworkManager and power-profiles-daemon,
2. enables greetd, and starts it only if a normal user account exists (so the live ISO does not open a login screen that only root could use),
3. prints a welcome with the jade rabbit on the console and in the journal.

Units that are not installed are skipped.

## Testing done

Written on the development computer. All scripts pass `bash -n` and shellcheck. `dhp`, `moonphase` and `tieguanyin` were run against stand-in `systemctl`, `powerprofilesctl`, `pacman`, `snapper` and `checkupdates` commands. Not yet run on a real Yutu/Arch system.

## gongfu (hardware tuner)

Gongfu cha is the careful way of brewing tea. `gongfu` looks at the machine (CPU, RAM, GPUs, disks, board) and sets safe performance settings for it. Ported from the earlier Forge OS `forge-tune`, with the Fedora parts replaced by Arch ones.

```
gongfu                         dry run: show what would change (the default)
gongfu --detect                hardware profile as JSON
sudo gongfu --apply            make the changes
sudo gongfu --revert           show what would be undone
sudo gongfu --revert --apply   undo everything gongfu did
journalctl -u gongfu           what it did at boot
```

| In this folder | Installed to |
|---|---|
| `bin/gongfu` | `/usr/local/bin/gongfu` |
| `systemd/gongfu.service` | `/etc/systemd/system/`, enabled; runs `gongfu --boot` on every boot |
| `systemd/gongfu-phase.service` | `/etc/systemd/system/`, enabled; runs `gongfu --boot --phase-only` once the power profile daemon is up |
| `etc/yutu/gongfu.conf` | `/etc/yutu/gongfu.conf` (settings; `mode = dry-run` by default) |
| `tests/test_gongfu.py` | not installed; run `python3 tea/tests/test_gongfu.py` |

Safety rules (in the code):

- Dry run unless `--apply`, or `--boot` with `mode = apply` in the config.
- Virtual machines and unknown CPUs are always dry run.
- Writes only to an allow-list of runtime files (`/sys/devices/system/cpu/`, `/sys/kernel/mm/transparent_hugepage/`, `/sys/block/`, `/proc/sys/vm/`, the X3D optimizer file) and five fixed files under `/etc`. Firmware, EFI variables, EFI binaries, flash and PCI config are refused.
- Kernel parameters: never by default. Only with `amd_gtt = apply`, only from an interactive `sudo gongfu --apply` (never at boot), never on a portable drive or the live ISO, and only in systemd-boot entries (`loader/entries/*.conf`) or `/etc/kernel/cmdline`. GRUB is left for you to edit.
- Every change is recorded in `/var/lib/yutu/gongfu-state.json`; replaced files are backed up once to `/var/lib/yutu/gongfu-backup/`. Hardware report: `/var/lib/yutu/hwprofile.json`.
- Power: it asks power-profiles-daemon for a moon phase (`cpu_profile = gibbous | half-moon | crescent | off`) instead of fighting it. Gibbous only on AC power.

Details, exact values and the honest VRAM story: `docs/VRAM-AND-PERFORMANCE.md`.

Testing: 37 unit tests pass on the development computer against a fake `/sys`, `/proc`, `/etc` and `/boot` tree, with a stand-in `powerprofilesctl`. Not yet run on real hardware.

## Menu entries (`applications/`)

Installed to `/usr/local/share/applications`, which comes before `/usr/share` on `XDG_DATA_DIRS`, so a file
here with the same name as a package's entry replaces it. Rule: every entry the owner sees opens a real
window; nothing in the menu opens a terminal except **Terminal** itself.

| File | What it does |
|---|---|
| `org.yutu.GameStores.desktop` | **Game stores**: `yutu-stores window`, a GTK 4 window with big buttons (add, open, update, remove) and the progress shown in the window; a game pad works in it too (move, press, back) |
| `kitty.desktop` | the terminal, renamed **Terminal** (kept in the menu); runs `yutu-ai terminal`, which opens foot first (kitty only when foot is missing) |
| `code-oss.desktop` | the code editor under the plain name **Code**; it leaves the menu when the editor is removed |
| `foot`, `footclient`, `foot-server` | hidden: the grid shows one **Terminal**; `foot` stays a terminal emulator other programs can find |
| `fcitx5-configtool.desktop` | the input-method settings, renamed **Typing Languages** |
| `vim`, `lftp` | hidden (`NoDisplay=true`): they only run inside a terminal; vim's override has no MimeType, so files never open in a terminal |
| `kbd-layout-viewer5`, `org.fcitx.fcitx5-migrator`, `lstopo`, `qv4l2`, `qvidcap`, `stoken-gui`, `stoken-gui-small`, `xgps`, `xgpsspeed`, `qt5ct`, `qt6ct` | hidden: developer, test or one-time tools pulled in by other packages |

Tests: `python3 tea/tests/test_yutu_stores.py` (checks every file here: valid, no terminal, hidden ones stay hidden).
