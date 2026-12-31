# Graphics card drivers on Yutu

The Yutu ISO does **not** contain the closed-source graphics driver that some
graphics cards need for full speed. That driver includes closed-source parts
(the user-space libraries), and Yutu does not ship closed-source programs
inside its ISO.

## What happens instead

When you run `yutu-install`, it looks for a graphics card that uses this
driver (PCI vendor number `0x10de`). If it finds one, it asks whether to
install the driver **from the official package repositories**, straight onto
your new system. Nothing is downloaded from anywhere else.

You pick one of:

| Choice | When to use it |
| --- | --- |
| `nvidia-open` | You use the normal `linux` kernel (the default). |
| `nvidia-open-dkms` | You use another kernel (`linux-lts`, `linux-zen`, ...). The matching `-headers` package is installed too. |
| Skip | You have no such card, or want to set it up yourself later. |

Both choices also install `nvidia-utils` and `lib32-nvidia-utils` (the
32-bit part is needed by the game store app and by games made for another
operating system).

## Which cards work

`nvidia-open` supports GeForce GTX 16xx, RTX 20xx and newer (Turing and
later). Older cards (GTX 10xx and before) are not supported by the current
packages. `yutu-install` tells them apart by the card's PCI device number
(Turing and newer start at `1e00`): for an older card it suggests "skip",
keeps the free driver (`nouveau`) and adds its Vulkan part (`vulkan-nouveau`,
`lib32-vulkan-nouveau`) so Vulkan games can still start.

## Doing it by hand later

```
sudo pacman -S --needed nvidia-open nvidia-utils lib32-nvidia-utils
sudo systemctl enable nvidia-suspend.service nvidia-hibernate.service nvidia-resume.service
sudo reboot
```

The three `nvidia-*` services let the card save its memory when the computer
sleeps, so the screen comes back after the lid is opened. yutu-install switches
them on for you, only when you chose this driver for a card it found. Each one
then runs only while this driver is loaded: with `nouveau`, or after the card is
taken out, they are skipped, and a skipped helper never stops the computer from
sleeping.

To switch them off (for example to test sleep without them) and back on:

```
sudo mkdir -p /etc/yutu && sudo touch /etc/yutu/gpu-sleep-helpers-off   # off
sudo rm /etc/yutu/gpu-sleep-helpers-off                                 # on again
```

To leave them off from the start, install with `YUTU_GPU_SLEEP_HELPERS=off yutu-install`.

On the live ISO itself, these cards use the free `nouveau` driver, which is
fine for installing but slow for games.
