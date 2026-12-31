# Laptops with two graphics chips

Most gaming laptops have a small built-in GPU in the processor and a bigger graphics card.
On Yutu the built-in GPU runs the desktop and the laptop screen; the big card sleeps until something asks for it.

Which driver does your big card use? `lspci -k -d ::03xx` shows "Kernel driver in use" for each card.

## Run a game on the big card
- **Your game store app:** open the game's properties and set its launch options to:
  - card on the `nvidia` driver: `prime-run %command%`
  - card on the `amdgpu` driver: `DRI_PRIME=1 %command%`
- **Any other program:** start it with `prime-run program` (`nvidia` driver) or `DRI_PRIME=1 program` (`amdgpu` driver).

## Check it worked
- `nvidia-smi` lists the game while it runs (`nvidia` driver only).
- In the game, the performance overlay (add `MANGOHUD=1` before `%command%`) shows the GPU name.

## If the screen stays black or the desktop will not start
Delete `~/.config/hypr/yutu-gpus.lua` and log in again: the desktop then picks a card by itself.
To undo the stable card names, delete `/etc/udev/rules.d/61-yutu-gpus.rules`.

## Battery
- An external monitor on a port wired to the big card keeps that card awake.
- `cat /sys/bus/pci/devices/*/power/runtime_status` shows `suspended` for the card when it is asleep.
