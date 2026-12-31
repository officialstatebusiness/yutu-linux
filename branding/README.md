# Yutu branding

Look: porcelain blue and white on night ink, lunar first (the jade rabbit, the full moon,
craters), Guilin karst and tea as accents. Lantern red is for one small accent only.

## Licence in one line

All art here is **original, made for Yutu, by CarbonViber**, shared under
GPL-3.0-or-later like the rest of Yutu. No agency mission logos, no existing characters, no copied
dragon or phoenix art. The only outside material is three fonts under the
**SIL Open Font License 1.1**, each with its `OFL.txt` beside it.

## Assets

| File | What it is | Licence |
|---|---|---|
| `palette.json` | The 10 colours plus roles (background, surface, text, accent, warn, error...) | original |
| `logo/yutu-mark.svg` | The mark: cobalt jade rabbit on a full moon with flat, soft craters (no shine), a faint porcelain cloud on the haunch. Reads at 32 px and 512 px | original |
| `logo/yutu-wordmark.svg` | Mark + "Yutu" + a red seal with 玉兔, for light backgrounds. Letters are paths, no font needed | original (letter shapes from Ma Shan Zheng, OFL) |
| `logo/yutu-wordmark-dark.svg` | Same, white letters, for night-ink backgrounds | same |
| `mascot/jade-rabbit.svg` | The rabbit alone, as a porcelain figure (white body, cobalt line, jade bead) | original |
| `mascot/askaroo.svg` | Askaroo, Yutu's mascot (an original character): flat front view drawn by hand from the Askaroo app's own numbers (`Buddy3D/main.swift` `enum Dim` sizes, `enum Col` colours): cream rounded-square body, dark screen, mint happy eyes and grin, orange antenna ball, grey feet. No text | original character |
| `wallpapers/full-moon-karst.svg` + `.png` | 3840x2160: night sky, full moon, karst peaks of mixed shapes, the Li River, a lantern raft, faint cloud scrolls (kept in open sky, never behind a peak). Kept as the plain choice | original |
| `wallpapers/full-moon-karst-askaroo.png` | **Default wallpaper** (`desktop/full-moon/skel/.config/hypr/hyprpaper.conf`). The plain karst scene (a byte copy of `full-moon-karst.png`, made by `make_wallpaper.py --askaroo`). No Askaroo is painted in: the live Askaroo already sits on the desktop, and a painted one showed two robots at once. The filename is kept because the desktop config points at it. No text | original |
| `plymouth/yutu/` | Boot splash (Plymouth script theme): `yutu.plymouth`, `yutu.script`, PNGs; `askaroo.png` is a 112 px transparent still of Askaroo | original + original character |
| `grub/yutu/` | GRUB menu theme: `theme.txt`, `background.png/.svg`, `select_*.png`, README | original |
| `renders/*.png` | Preview PNGs of every SVG (`renders/askaroo.png` is the mascot at 512 px), plus `plymouth-preview.png` and `plymouth-password-preview.png` (layout mock-ups made on the Mac, not screenshots of real Plymouth) | original |
| `fonts/MaShanZheng/` | Ma Shan Zheng, neat brush script (used in the wordmark) | OFL 1.1 |
| `fonts/ZhiMangXing/` | Zhi Mang Xing, running brush script | OFL 1.1 |
| `fonts/LiuJianMaoCao/` | Liu Jian Mao Cao, wild cursive brush (titles only, hard to read small) | OFL 1.1 |
| `tools/` | Scripts that rebuild every generated file (see below) | original |

Hand-drawn SVGs: `yutu-mark.svg`, `jade-rabbit.svg`, `askaroo.svg`. Generated SVGs
(do not edit by hand, edit the script): the wordmarks (`tools/make_wordmark.py`), the
wallpaper and GRUB background (`tools/make_wallpaper.py`).

## Rebuild

```sh
python3 -m venv /tmp/yutu-venv && /tmp/yutu-venv/bin/pip install fonttools resvg-py
branding/tools/build_all.sh /tmp/yutu-venv/bin/python
```

Renders use resvg (`resvg-py`). cairosvg was tried first but needs the Cairo library,
which this Mac does not have.

Only the Askaroo parts, with plain `python3` and nothing installed:

```sh
branding/tools/build_all.sh --askaroo
```

That remakes `plymouth/yutu/askaroo.png`, `wallpapers/full-moon-karst-askaroo.png` (a copy of the plain karst PNG),
`renders/askaroo.png` and both Plymouth previews. The PNG work uses the small PNG kit in
`tools/make_plymouth_assets.py` (no Pillow). Without resvg-py, `renders/askaroo.png` is drawn
by macOS's own SVG support (only on a Mac). `mascot/askaroo.svg` uses no SVG filters (its face
glow is layered strokes, not a blur), so both renderers draw the same picture.

The tests in `askaroo/tests/branding/` also run the full `build_all.sh` end to end on a Mac, in a
scratch copy of this folder. They use a test stand-in for resvg-py that draws with macOS's SVG
support and skip only the wordmark step, which needs fontTools. The real resvg pixels are first
made by the ISO build, where resvg-py is installed. On a Mac, the same tests scan every Askaroo
image with the system's built-in text recognition and require that no text is found. The
wordmark is the positive control.

## Where the Askaroo pictures come from

The boot-splash still and the wallpaper figure are not redrawn: they are the transparent
stills made by the Mac app's own 3D stage, baked by `askaroo/sync/askaroo-sync` (WP02) into
`askaroo/generated/stills/` (`askaroo-happy-112.png` and `askaroo-happy-512.png`). Run the
sync first if those are missing; `ASKAROO_STILL=/path.png` overrides the Plymouth source.
The jade rabbit mark stays the OS logo.

The old mascot's three files (its SVG, its 512 px render and its Plymouth PNG) were moved, not
deleted, to a dated `yutu-…-2026-12-12` folder in the Mac's Trash on 12 Dec 2026; a copy is
also in the SanDisk backup. `test_old_mascot_files_are_in_the_trash` checks they are there.

## Plymouth theme

Install the whole `plymouth/yutu/` folder to `/usr/share/plymouth/themes/yutu/`, then on
the target: add `plymouth` to `HOOKS` in `/etc/mkinitcpio.conf` (after `base udev`, before
`encrypt`/`sd-encrypt` if used) and run `plymouth-set-default-theme -R yutu`.

- The rabbit mark sits in the middle; a small moon under it waxes from crescent
  (`moon-0.png`) to full (`moon-15.png`) as boot progress grows.
- Askaroo sits in the bottom-right corner at 0.9 opacity. Set `show_askaroo = 0;` at the
  top of `yutu.script` to hide him. The OS build runs `plymouth-set-default-theme -R yutu`.
- Encrypted disks: a password box replaces the moon; each typed character shows a jade
  bead; Caps Lock shows a tea-amber warning; the keyboard layout is shown underneath.
- Only functions that exist in Plymouth's script plugin are used (checked against the
  freedesktop Plymouth source, `src/plugins/splash/script/` and `themes/script/`).
  It has not been run on real hardware yet: test with
  `sudo plymouthd; sudo plymouth --show-splash; sleep 5; sudo plymouth quit` on the target.

## Fonts for the desktop

Suggested install path for the desktop builder: `/usr/share/fonts/yutu/<family>/` with the
`OFL.txt` kept in the same folder. Brush fonts are for titles, the boot screen and the
wordmark; use a plain font for body text and terminals.

## Font licence notice (SIL OFL 1.1)

- Ma Shan Zheng: Copyright 2018 The Ma Shan Zheng Project Authors (https://github.com/googlefonts/mashanzheng)
- Zhi Mang Xing: Copyright 2018 The Zhi Mang Xing Project Authors (https://github.com/googlefonts/zhimangxing)
- Liu Jian Mao Cao: Copyright 2018 The Liu Jian Mao Cao Project Authors (https://www.github.com/googlefonts/liujianmaocao)

These Font Software are licensed under the SIL Open Font License, Version 1.1 (full text
in each folder's `OFL.txt`, also at https://openfontlicense.org). None of them declares a
Reserved Font Name. The fonts may be bundled and redistributed in the ISO as long as the
licence file goes with them and the fonts are not sold on their own. Art made with a font
(like the wordmark's letter outlines) is not covered by the OFL. A converted copy, such as a
GRUB `.pf2`, counts as a modified font: it must stay under the OFL with `OFL.txt` beside it.
Source: google/fonts on GitHub, folders `ofl/mashanzheng`, `ofl/zhimangxing`,
`ofl/liujianmaocao`, downloaded 2026-12-11.
