# Yutu boot menu theme

Part of Da Hong Pao (boot + init). Original art, GPL-3.0-or-later, CarbonViber.

## Files

- `theme.txt` - the theme. Menu sits in the dark panel on the left; the moon is on the right.
- `background.png` - 1920x1080, made from `background.svg` (wallpaper + wordmark + menu panel).
- `select_c.png`, `select_w.png`, `select_e.png` - the highlight behind the chosen entry (cobalt with a jade edge).

## Install (on the Yutu machine)

`os/build.sh` and `yutu-install` already do this for you: they put the theme in
`/usr/share/grub/themes/yutu/` and set `GRUB_THEME` to that path. The steps below are
only for doing it by hand; any folder the boot menu can read works.

```sh
sudo mkdir -p /boot/grub/themes/yutu
sudo cp theme.txt background.png select_*.png /boot/grub/themes/yutu/
# in /etc/default/grub:
#   GRUB_THEME="/boot/grub/themes/yutu/theme.txt"
#   GRUB_GFXMODE="1920x1080,auto"
sudo grub-mkconfig -o /boot/grub/grub.cfg
```

The live ISO boots with its own menus (BIOS and UEFI). This theme is meant for the
installed system when it uses `/etc/default/grub`; the ISO builder can reuse it for the
ISO's menu if it wants to.

## Fonts: why the menu uses Unifont

The boot menu cannot read `.ttf` files. It only reads its own bitmap format, `.pf2`, made
with `grub-mkfont` (part of the `grub` package). That tool does not run on the machine
the art is made on, so no `.pf2` is shipped here. The theme uses `Unifont Regular 16`,
which the `grub` package already ships as `/usr/share/grub/unicode.pf2` and loads by
default. It is plain but always works.

To use the brush font for the menu (optional, do it on the Yutu machine):

```sh
# Latin letters only, so the file stays small. Ma Shan Zheng is OFL, see branding/fonts.
sudo grub-mkfont -s 24 -n "Yutu Brush" -r 0x20-0x7E \
     -o /boot/grub/themes/yutu/yutu-brush-24.pf2 \
     /usr/share/fonts/yutu/MaShanZheng/MaShanZheng-Regular.ttf
```

The boot menu loads every `.pf2` in the theme folder by itself. Then, in `theme.txt`,
change `item_font` and `selected_item_font` to `"Yutu Brush Regular 24"` and re-run
`grub-mkconfig`. If the name does not match, the menu quietly falls back to Unifont;
check the real name with `head -c 64 yutu-brush-24.pf2 | strings`.
Brush letters are harder to read in a boot menu, so Unifont is the safer default.
