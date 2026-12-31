# Yutu OS image (archiso)

This folder builds the Yutu (Jade Rabbit) live/install ISO. Yutu is built on
Arch Linux. It is not affiliated with or endorsed by Arch Linux.
Yutu is an independent hobby project. It is not connected with CNSA or the
China Lunar Exploration Program.

| Path | What it is |
| --- | --- |
| `archiso/` | The Yutu archiso profile. Started as a copy of the official `releng` profile (archiso commit `8e3ead17`, 31 Oct 2026), then changed for Yutu. GPL-3.0-or-later, see `archiso/LICENSE-archiso-GPL-3.0.txt`. |
| `build.sh` | Puts branding, the Full Moon desktop and the tea helpers into a temporary copy of the profile, then runs `mkarchiso`. The ISO goes to `Yutu/out/`. |
| `tools/make-syslinux-splash.py` | Re-draws the original BIOS boot menu background (`archiso/syslinux/splash.png`). |

## What is different from Arch's release ISO

- Name, boot menus and `os-release` say **Yutu (Jade Rabbit)**; hostname `yutu`.
  `/etc/os-release` belongs to Arch's `filesystem` package, so it is not in
  airootfs. A build-time pacman hook (`etc/pacman.d/hooks/yutu-os-release.hook`)
  copies `/usr/local/share/yutu/os-release` over it, and `yutu-install` adds a
  lasting hook on the new system so `filesystem` upgrades keep the Yutu file.
- Main boot entries use `quiet splash`. The Plymouth hook is in the initramfs
  and the splash theme is `yutu` (Da Hong Pao). The screen-reader entries stay
  verbose, without a splash.
- Networking is NetworkManager (Lapsang Souchong) instead of systemd-networkd
  and iwd. Use `nmtui` for Wi-Fi.
- `[multilib]` is on (Steam and 32-bit graphics drivers).
- `power-profiles-daemon` is on (Crescent / Half Moon / Gibbous).
- New command `yutu-install`: runs `archinstall`, then adds the Yutu
  desktop, gaming packages, optional Steam, optional NVIDIA driver, branding,
  tea helpers and the boot splash to the new system.
- x86_64 only (the aarch64 package list was removed: no Steam or multilib there).

## Building

You need **x86_64 Arch Linux** and root. A Mac cannot run `mkarchiso`
itself. Pick one:

1. **Arch PC** (best):
   ```
   sudo ./os/build.sh
   ```
2. **Arch VM in UTM on a Mac.** Create an x86_64 VM ("Emulate" on Apple
   Silicon, "Virtualize" on Intel Macs), 8 GB RAM, 60 GB disk, install Arch,
   copy or share the `Yutu` folder in, then run `sudo ./os/build.sh`.
   On Apple Silicon the emulation is slow: expect hours, not minutes.
3. **Privileged container** on a Linux PC:
   ```
   docker run --rm -it --privileged -v "$PWD":/yutu archlinux:latest \
     bash -c 'pacman -Syu --noconfirm --needed archiso && /yutu/os/build.sh'
   ```
   (`--privileged` is needed because `mkarchiso` mounts file systems.)

Options: `--keep-work` keeps the temporary build folder for debugging,
`--out DIR` changes the output folder. Needs about 20 GB free in `/var/tmp`.
Output: `out/yutu-YYYY.MM.DD-x86_64.iso` plus a `.sha256` file.

Missing optional folders (`branding/...`, `desktop/...`, `tea/...`) only give a
warning. If the Yutu Plymouth theme is missing, the live ISO uses the stock
`bgrt` splash. A font folder without its licence file stops the build.

What `build.sh` copies into the image:

| From | To |
| --- | --- |
| `branding/plymouth/yutu` | `/usr/share/plymouth/themes/yutu` |
| `branding/grub/yutu` | `/usr/share/grub/themes/yutu` (used by `yutu-install` when the new system uses GRUB) |
| `branding/fonts` | `/usr/share/fonts/yutu` |
| `branding/wallpapers` | `/usr/share/backgrounds/yutu` |
| `branding/logo`, `branding/mascot` | `/usr/share/pixmaps/yutu` (and `yutu-mark.svg` also to `/usr/share/pixmaps`) |
| `branding/renders/syslinux-splash.png` (if present, 640x480) | BIOS boot menu background |
| `desktop/full-moon/skel` | `/etc/skel` |
| `desktop/full-moon/system/*` | `/` |
| `tea/bin/*` | `/usr/local/bin` (mode 755) |
| `tea/systemd/*` | `/etc/systemd/system` |
| `tea/etc/*` | `/etc` (e.g. `/etc/yutu/gongfu.conf`) |
| `tea/share/*` | `/usr/local/share/yutu` |
| `desktop/full-moon/packages.txt` | merged into `packages.x86_64` and into the list `yutu-install` installs (`steam` skipped) |

Tea units with an `[Install] WantedBy=` line are enabled in the image
(build.sh makes the `.wants/` link `systemctl enable` would make).

Every executable gets a `file_permissions` entry in the temporary
`profiledef.sh` (mkarchiso drops file modes otherwise). A list of all copied
files is saved as `/usr/local/share/yutu/manifest.txt`; `yutu-install` uses it.

One opt-in switch: `YUTU_BUNDLE_STEAM=1` (see Steam below). The live ISO
always boots through greetd and logs in the live user `yutu` (no password,
sudo without a password on the live medium only) straight into Full Moon.

## Askaroo (the desktop helper)

Askaroo is a separate project and is not in this public copy. `build.sh` notices and builds Yutu without him.

## Testing the ISO

- **QEMU on Linux** (the `archiso` package includes a helper; also install
  `qemu-desktop edk2-ovmf`):
  ```
  run_archiso -u -i out/yutu-*.iso      # UEFI
  run_archiso -b -i out/yutu-*.iso      # BIOS
  ```
- **UTM on a Mac**: New VM, Emulate (Apple Silicon) or Virtualize (Intel),
  Linux, x86_64, UEFI on, 8 GB RAM, pick the ISO as the boot image. Good for
  checking boot menus, splash and the installer. Hyprland may be very slow or
  fail without real GPU acceleration; test the desktop on real hardware.

## Writing it to a USB or Thunderbolt 5 SSD

This **erases the whole drive**. Check the disk name twice.

- **On a Mac:**
  ```
  diskutil list                      # find the external drive, e.g. disk6
  diskutil unmountDisk /dev/disk6
  sudo dd if=out/yutu-....iso of=/dev/rdisk6 bs=4m status=progress
  diskutil eject /dev/disk6
  ```
- **On Linux:** `sudo dd if=out/yutu-....iso of=/dev/sdX bs=4M status=progress oflag=sync`

A Thunderbolt 5 / USB4 enclosure boots like any USB drive on AM5 boards; if it
does not show up in the boot menu, turn on USB/Thunderbolt boot support in the
firmware settings. Turn off Secure Boot for now (the ISO is not signed).

## Package notes

- Added to the `releng` list: plymouth, hyprland, xdg-desktop-portal-hyprland,
  waybar, kitty, fuzzel, mako, greetd, greetd-tuigreet, networkmanager,
  pipewire, pipewire-pulse, wireplumber, mesa, lib32-mesa, vulkan-radeon,
  lib32-vulkan-radeon, vulkan-intel, lib32-vulkan-intel, gamemode,
  lib32-gamemode, mangohud, snapper, noto-fonts, noto-fonts-cjk,
  noto-fonts-emoji, ttf-sarasa-gothic, fastfetch, power-profiles-daemon,
  hyprpaper, hyprpolkitagent, xdg-desktop-portal-gtk, brightnessctl,
  pacman-contrib (the last five were missing at first: the wallpaper, polkit
  prompts, brightness keys and `tieguanyin --check` need them)
  (btrfs-progs and archinstall were already there).
- All were checked on archlinux.org/packages on 11 Dec 2026 and are in the
  official repos (`core`, `extra`, `multilib`). **No AUR packages are needed.**
  `ttf-sarasa-gothic` is in `extra`.
- **Steam is not in the ISO by default.** The `steam` package is in Arch's
  official multilib repo, but it contains Valve's closed-source launcher.
  `yutu-install` offers it at install time instead (downloaded from Arch's
  repo onto the user's own disk). `YUTU_BUNDLE_STEAM=1` puts it in the ISO if
  you decide that is fine.
- **No NVIDIA driver in the ISO.** `yutu-install` detects NVIDIA cards and
  offers `nvidia-open` (or `nvidia-open-dkms` for other kernels) plus
  `nvidia-utils` / `lib32-nvidia-utils` from the official repos at install
  time. Details: `archiso/airootfs/usr/local/share/yutu/graphics-driver.md`.
- Like every Arch ISO, the image contains redistributable device firmware
  (`linux-firmware`, `amd-ucode`, `intel-ucode`, `sof-firmware`). These are
  binary blobs from hardware makers under licences that allow redistribution;
  without them most Wi-Fi, Bluetooth and GPUs do not work.
- Tea service manager (`dhp`) is a friendly front-end over systemd, not a
  replacement init. Steam, Proton and the desktop expect systemd.

## Known gaps

- `build.sh` and `yutu-install` have passed `bash -n` and ShellCheck but have
  not been run on a real Arch system yet. The first real build is the real test.
- The live ISO has no NVIDIA driver (nouveau only), so on an NVIDIA-only
  machine the live desktop may be slow. The installed system gets nvidia-open.
- Two graphics cards: the card order only applies if this Hyprland build lets
  `hyprland.lua` load `~/.config/hypr/yutu-gpus.lua` (untested).
- `yutu-install` handles systemd-boot and GRUB for `quiet splash`. Other boot
  loaders need it added by hand.
- No Secure Boot signing yet.
