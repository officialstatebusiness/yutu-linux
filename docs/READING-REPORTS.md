# Reading a saved report on the other computer

"Save a report" (tea/bin/yutu-report) puts a plain text file in the folder
**Yutu reports** on the Yutu USB stick. It keeps the newest 5 reports there and
removes older ones, so the stick never runs out of room. They are removed after
the new one is safely written; only when the stick is short of space are the
oldest removed first, just enough to fit it. When a report is too big for the
stick even without them, they are all kept and the new one goes to the next place
(another USB drive, then the home folder).

On a stick written from the Yutu ISO with `dd`, that folder is on the stick's
second part (partition 2: a small FAT part named ARCHISO_EFI, MBR type 0xEF).
The file is written, synced and the part is unmounted right away, so it is safe
even if the laptop is switched off by holding the power button.

## What a report leaves out

The report is meant to be shared when asking for help, so it leaves out what
names a person or a device: known Wi-Fi network names (the connected one, saved
ones and neighbours', as the report's tools and the usual log lines print them),
hardware addresses (of the Wi-Fi and wired cards, access points and Bluetooth
devices, also where one hides in an IPv6 address or an interface name), names of paired or nearby Bluetooth devices, serial numbers and
WWNs of hardware, the product UUID, the machine id, and Wi-Fi passwords or keys.
Each one is shown as a stand-in such as `[wifi name 1]`, `[address 2]`,
`[serial 1]`, `[bluetooth device 1]` or `[hardware id 1]`. The same value has
the same stand-in everywhere in one report, so lines can still be matched up;
a stand-in tells nothing about the value, and two reports number them on their
own. A network named with a common word also hides that word elsewhere; one
named only with digits or with fewer than 3 letters is hidden only where it was
found. A network name in a log line of a shape the report does not know can stay.
Drivers, firmware, device ids, radio switches, channels, signal, error lines
and filesystem UUIDs and labels stay. The computer's name is still in it.
`yutu-report --print` shows the same text.

## On a Mac

A Mac does **not** show this part of the stick in its file window by
itself (it says "no mountable file systems", and `diskutil mount` refuses it).
It can still read it, without a password, from its terminal:

1. Plug the stick in. If a window asks to initialize or eject the disk, click
   **Ignore**. Never click Initialize or Erase.
2. Find the stick's disk number:

       diskutil list external

   The Yutu stick shows a part of type `0xEF` (about 164 MB), for example
   `disk4s2`.
3. Open that part read-only in an empty folder:

       mkdir -p ~/YutuStick
       mount -F -t msdos -o rdonly /dev/disk4s2 ~/YutuStick
       ls ~/YutuStick/"Yutu reports"

4. Copy the report you want, then close it and eject the stick:

       cp ~/YutuStick/"Yutu reports"/yutu-report-*.txt ~/Desktop/
       umount ~/YutuStick
       diskutil eject disk4

Replace `disk4` with the number from step 2. Read-only (`rdonly`) means nothing
on the stick is changed, so it still starts the laptop the same way.

Checked on 18 Dec 2026 with a copy of the build 13 image laid out like a
written stick: a Mac listed all 5 reports and read the newest this way,
with no password.

## On Linux

The part shows by itself (label ARCHISO_EFI); open the folder "Yutu reports".
