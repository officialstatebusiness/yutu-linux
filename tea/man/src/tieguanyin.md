# tieguanyin - the Yutu update helper
## SYNOPSIS
    tieguanyin --check
    sudo tieguanyin [--no-snapshot]
    tieguanyin --check-boot
    sudo tieguanyin --undo
    sudo tieguanyin --repair
## DESCRIPTION
`sudo tieguanyin` updates the whole system with `pacman -Syu`, with checks around it so an update cannot leave the computer unable to start: the boot folder must be mounted, a Pu-erh snapshot is taken before and after (when snapshots are set up), the keyring is refreshed first when it is behind, and afterwards every kernel must have reached the boot folder with a fresh start-up image. New settings files (`.pacnew`), failed services and a restart that is due are reported, and drivers built on this computer must be ready for every kernel before a restart.

On a laptop on battery below 30% it stops before starting, and the computer cannot go to sleep or switch off while pacman works. When downloads fail it tries once more with a fresh download list. `--check` also warns when the package lists were refreshed without a full update, so nothing should be installed with `pacman -S` until `sudo tieguanyin` has run.

If the snap-pac package is installed it already takes the snapshots, so tieguanyin leaves them to it. Roll back with snapper, or by picking a snapshot in the boot menu when that is set up.
## OPTIONS
`-c`, `--check`
: list the updates waiting, and news that needs reading first. Changes nothing and needs no password.
`--no-snapshot`
: update without the Pu-erh snapshots.
`--check-boot`
: check that every kernel and start-up image reached the boot folder.
`--undo`
: put back the package versions from before the last update, from pacman's package cache. Shows the list first; pacman asks before it changes anything. Needs no snapshots and works on any disk layout.
`--repair`
: after an update was cut off (power loss or a forced restart): remove its left-over lock (never while a package tool runs), put back the packages it left with missing files, and check the boot files. Without a connection, use --undo instead.
`--help`
: show the help.
## EXIT STATUS
0 updated, 1 stopped before or during the update, 2 bad usage, 3 updated but the boot files need a look (do not restart yet).
## FILES
    /var/log/pacman.log   what every update changed
## SEE ALSO
pacman(8), snapper(8), yutu-mirrors(1)
