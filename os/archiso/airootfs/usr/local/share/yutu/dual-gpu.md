# Two graphics cards on Yutu

`yutu-install` looks at your graphics cards. With two or more, it:

- writes `/etc/udev/rules.d/61-yutu-gpus.rules`, which gives each card a fixed
  name: `/dev/dri/yutu-gpu0` (renders the desktop), `/dev/dri/yutu-gpu1`, and
  `/dev/dri/yutu-igpu` for the processor's own graphics if it is on;
- writes `~/.config/hypr/yutu-gpus.lua` (and `yutu-gpus.conf` for the old
  config format), which sets `AQ_DRM_DEVICES` so the desktop uses that order.
  It only takes effect if `~/.config/hypr/hyprland.lua` loads it with
  `pcall(dofile, os.getenv("HOME") .. "/.config/hypr/yutu-gpus.lua")`;
  check that line is there;
- installs `vulkan-mesa-layers`, `lib32-vulkan-mesa-layers` and, with a card
  on the `nvidia` driver, `nvidia-prime`.

The first card picked is the one with a monitor plugged in when you installed.
**Plug your monitors into that card.** A monitor on another card only works if
that card is in the list too (it is, by default).

To swap the order, edit the list in `~/.config/hypr/yutu-gpus.lua`. Do not use
`/dev/dri/card0` names: they can change on every boot. If you move a card to
another slot, fix the PCI address in the udev file (`lspci -d ::03xx` shows it).

Undo: delete the udev file and `~/.config/hypr/yutu-gpus.*`, then reboot.

## Picking the GPU for one game

In your game store app, open the game's properties and find its launch
options. Put one line in, ending with `%command%`.

First find your cards:

```
lspci -nnkd ::03xx         # PCI address, [vendor:device] numbers and the driver in use
vulkaninfo --summary       # Vulkan names (sudo pacman -S vulkan-tools first)
```

**Card on the `amdgpu` driver (open-source drivers):**

```
DRI_PRIME=1 %command%                     # the "other" GPU
DRI_PRIME=pci-0000_03_00_0 %command%      # a card by PCI address (: and . become _)
MESA_VK_DEVICE_SELECT=1002:744c %command% # Vulkan, by vendor:device number
```

Add `!` at the end (`DRI_PRIME=1!`) to hide every other GPU from a Vulkan game.

**Card on the `nvidia` driver:**

```
prime-run %command%
```

`prime-run` sets `__NV_PRIME_RENDER_OFFLOAD=1` and
`__GLX_VENDOR_LIBRARY_NAME=nvidia` for that one game only. **Never** set these
two for the whole system when you also have a card on the `amdgpu` driver:
everything else breaks.

**Games made for another operating system** (run through the compatibility
layer) pick a card by part of its Vulkan name:

```
DXVK_FILTER_DEVICE_NAME="NAME" VKD3D_FILTER_DEVICE_NAME="NAME" %command%
```

Replace NAME with a word from your card's name in `vulkaninfo --summary`. A
wrong name hides every card and the game will not start; just remove the
option again.

Check which card a game uses: add `MANGOHUD=1` to the line and look at the GPU
name in the overlay.

Sources: the desktop's multi-GPU wiki page, the base system's wiki, the
graphics library's environment variables and the compatibility layer's
READMEs (checked December 2026).
