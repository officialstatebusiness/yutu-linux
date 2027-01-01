![The Yutu game menu in its white and light blue look](docs/pictures/menu.jpg)

# Yutu 玉兔

**A Linux system for games and everyday work, named after the Jade Rabbit on the moon.** It's built on Arch Linux, with its
own desktop, game menu, installer and tools. It's free, and all of the code is here to use and change.

> [!WARNING]
> This is an early hobby project. The newest parts have been tested with scripts on a Mac, not on a real Yutu computer.
> Installing any system can erase a disk, so try it in a virtual machine or on a spare computer, and back up first.

## Pick your look

Yutu starts in white with a soft blue glow. If you want it louder, open **Style** and pick **Red core**, or one of the others.

| Yuehua, the starting look | Red core |
|---|---|
| ![The game menu in white and light blue](docs/pictures/menu.jpg) | ![The same menu in black with red electric effects](docs/pictures/menu-red-core.jpg) |

The slides are yours to fill: open an empty one and pick a game, an app or a folder from the list. The games in these
pictures are placeholders.

The menu has an office mode too, with your programs in a plain window.

![Office mode, with a window of programs](docs/pictures/office.jpg)

## What's in it

| Folder | What it does |
|---|---|
| [`desktop/full-moon`](desktop/README.md) | The desktop itself: windows, top bar, terminal, login screen |
| `desktop/moon-mirror` | Settings, looks and wallpapers for the whole desktop |
| `desktop/red-menu` | The game menu in the pictures. It's a trial and starts switched off: run `yutu-red-menu trial on` |
| `desktop/moon-terrace` | The standard game menu |
| `desktop/quick-moon` | Quick settings |
| [`tea`](tea/README.md) | Small command-line helpers with tea names, for power, updates, snapshots and games |
| [`os`](os/README.md) | Everything that builds the installer image |
| `branding` | Logos, wallpapers and boot screens |

![The Full Moon wallpaper: a moon over dark blue peaks and a small boat](docs/pictures/full-moon.jpg)

## Build it

There's no ready-made image to download yet. On a 64-bit Intel or AMD computer running Arch Linux, with about 20 GB free:

```bash
sudo ./os/build.sh
```

The image is saved in `out/`. [The build notes](os/README.md) also cover using a container or a virtual machine.

## License

The code is under [GPL 3.0 or later](LICENSE). You can use it, change it and share it, and versions you share have to stay
open too. The fonts and the parts that came from Arch Linux are listed in [THIRD-PARTY.md](THIRD-PARTY.md).

Yutu isn't affiliated with or endorsed by Arch Linux, the China National Space Administration or its lunar program.

<sub>Made by CarbonViber. The menu pictures show the real menu running in a browser with stand-in computer data.</sub>
