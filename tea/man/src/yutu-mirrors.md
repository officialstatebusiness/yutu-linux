# yutu-mirrors - keep the package download list fresh and fast, safely
## SYNOPSIS
    sudo yutu-mirrors
## DESCRIPTION
Asks for up-to-date download servers, tries them from this computer and keeps the 10 fastest. The new list is written to a temporary file first and only replaces the old one when it holds at least 3 servers, so a run with no network never leaves an empty list behind. The old list is kept next to it. Run weekly by `yutu-mirrors.timer`.

To keep a list of your own, create /etc/yutu/mirrors-manual; yutu-mirrors then does nothing.
## OPTIONS
`--help`
: show the help.
## FILES
    /etc/pacman.d/mirrorlist           the download list
    /etc/pacman.d/mirrorlist.yutu-old  the list before the last change
    /etc/yutu/mirrors-manual           present: leave the list alone
## SEE ALSO
tieguanyin(1)
