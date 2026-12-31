# Yutu on this desktop motherboard (short notes)

`yutu-install` added these files because the board name matched the `match`
file next to this README (`/etc/yutu/board-files.txt` lists them; delete them
to undo):

- `/etc/modules-load.d/yutu-proart-sensors.conf` loads `nct6775`: fans and
  voltages in `sensors` (needs kernel 7.1+; the standard `linux` kernel has
  it, `linux-lts` 6.18 does not).
- `/etc/yutu/kernel-params/i226v-idle.conf`: **off**. Read it only if the
  2.5 GbE port disappears after idle.

## Known issues

- **The 2.5 GbE port drops after idle.** Use the 10 GbE port instead,
  update the BIOS, or turn off PCIe ASPM in the BIOS. Last resort: the kernel
  options in the file above (not a proven fix).
- **Bluetooth on the board's Wi-Fi module** (`lsusb` shows `0489:e13a` or
  `13d3:3588`) needs a firmware file that is not in `linux-firmware`. Its only
  copies come from the board maker's driver for another operating system, so
  Yutu does not ship or download it. Either read the licence on the community
  package page `mt7927-bt-firmware` and install it yourself, or use a USB
  Bluetooth dongle. Wi-Fi works either way.
- **Wi-Fi module:** `lspci -nn` shows `14c3:6639`/`14c3:7927` (needs
  kernel 7.2+) or `17cb:1107`. If it misbehaves, an M.2 Wi-Fi card that uses
  the `mt7925e` driver is the best replacement.
- **Front headphones mute the rear speakers:** `alsamixer`, F6 to pick the HD
  Audio card, set "Auto-Mute Mode" to Disabled, then `sudo alsactl store`.
- **USB4 docks and drives** must be approved once: `boltctl list`, then
  `boltctl enroll <uuid>`.
- **Suspend** is not tested on this board. If it hangs, set BIOS > CBS (the
  processor settings menu) > USB4 configuration > ACPI D3 Support = Disabled.
  Keep SMT on.

Two graphics cards: see `/usr/local/share/yutu/dual-gpu.md`.
The full guide and BIOS steps are in the Yutu source folder
`hardware/proart-x870e-creator/` (README.md and BIOS-SETUP.md).
