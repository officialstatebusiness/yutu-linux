# Gaming laptops with two graphics chips (board profile)

For the gaming laptop line this profile matches: a processor with its own built-in GPU and a separate laptop graphics card (for example an entry-level gaming card, with 16 GB of DDR5 memory).
The installer finds the laptop from its model name (the word in the `match` file next to this README, compared with `/sys/class/dmi/id/product_name`).

## What Yutu does on these laptops
- **Two graphics chips (hybrid).** The built-in GPU drives the laptop screen and runs the desktop, so the graphics card can sleep and save battery. The installer puts the built-in GPU first in the desktop's card list and the graphics card second (`~/.config/hypr/yutu-gpus.lua`). Outputs wired to the graphics card (often the HDMI port) still work.
- **Games on the graphics card:** in your game store app, open the game's properties and set its launch options to `prime-run %command%`. Full guide: `/usr/local/share/yutu/hybrid-laptop.md`.
- **Drivers from the official package repos:** `nvidia-open` (cards of this generation are supported by the open kernel modules), `vulkan-intel`, `intel-media-driver` (video decoding on the built-in GPU), `nvidia-prime`. `nvidia-powerd` (shares power between the processor and the graphics card while gaming) is switched on.
- **Memory (16 or 32 GB):** zram swap (compressed memory) is on and sized from the RAM it finds: half the RAM, at most 16 GiB. It helps when a game and the browser are open together. Nothing needs changing after a RAM upgrade.

## Before installing (BIOS: press Esc then F10 at power-on)
1. **Secure Boot: off.** Yutu is not signed yet.
2. **Graphics mode: Hybrid** if the BIOS (or the maker's own control app, whose setting is saved in the BIOS) offers "Hybrid" / "Discrete" / an automatic switching mode. Hybrid gives the longest battery life. Discrete also works but the laptop runs hotter and the battery drains faster.
3. Leave the boot mode on UEFI.

## Known limits (not checked on a real laptop of this line yet)
- Models in this line differ (Wi-Fi chip, keyboard light, MUX switch). Nothing here has run on a real one; the steps follow the base system's wiki for laptops with two graphics chips.
- Per-key RGB lighting and the maker's special key have no control app in Yutu; the keyboard light may only have on/off levels.
- Fan curves are not changed by Yutu; the firmware controls the fans, and the power modes pick quieter or faster settings.
- External monitors on ports wired to the graphics card wake the card, which uses more battery.
