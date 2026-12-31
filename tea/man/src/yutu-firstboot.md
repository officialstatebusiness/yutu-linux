# yutu-firstboot - Da Hong Pao first-boot setup
## SYNOPSIS
    yutu-firstboot
## DESCRIPTION
Run once by `yutu-firstboot.service` at the first start. It switches on the services the Full Moon desktop needs: networking (Lapsang Souchong), power profiles (Silver Needle) and the login screen (Full Moon). Services that are not installed are skipped; nothing is removed or overwritten. Without a user account yet, the login screen is switched on for the next start only.

What it prints goes to the journal: `journalctl -u yutu-firstboot`.
## OPTIONS
`--help`
: show the help (it then does nothing else).
## SEE ALSO
dhp(1)
