# yutu-boot-guard - stop a kernel update while the boot partition is not mounted or too full
## SYNOPSIS
    yutu-boot-guard
## DESCRIPTION
Run by pacman before it installs or updates a kernel, whoever started the update: tieguanyin, a plain `pacman -Syu` or any other tool. When /etc/fstab lists /boot, /efi or /boot/efi (without `noauto`) and it is not mounted, the new kernel would land on the main disk instead of the boot partition, the boot menu would keep starting the old kernel and its drivers would be gone. The guard then stops the whole update before anything changes and says how to mount the partition.

It also stops the update when /boot has too little room to write the kernel and its start-up images again: less free space than half the size of the `vmlinuz-*` and `initramfs-*.img` files there, and never less than 64 MB. A start-up image cut short by a full partition leaves a computer that does not start. The message says how much is free and needed, which files take the most room, and what to remove. Anything it cannot read or measure counts as fine, so it never blocks an update by mistake.
## OPTIONS
`--help`
: show the help (it then checks nothing).
## ENVIRONMENT
`YUTU_BOOT_MIN_FREE_MB`
: the free space /boot must have, in MB, in place of the rule above; `0` turns the space check off.
## EXIT STATUS
0 fine, 1 a boot partition is not mounted or /boot is too full (pacman stops the update).
## FILES
    /etc/pacman.d/hooks/90-yutu-boot-guard.hook
## SEE ALSO
tieguanyin(1)
