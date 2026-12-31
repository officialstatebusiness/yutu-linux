# yutu-stores - set up three more game stores next to the game store app
## SYNOPSIS
    yutu-stores [status | setup | update | remove | window] [--yes] [--dry-run] [--no-tool-manager]
## DESCRIPTION
Sets up one game launcher that talks to three more game stores and runs games made for another system. Everything is per user: no admin password, nothing outside your home folder changes, and `remove` undoes it. You sign in to each store yourself inside the launcher; Yutu never sees or stores a password. Run it as your normal user, not with sudo.
## COMMANDS
`status`
: what is installed (the default).
`setup`
: install the launcher (and the compatibility tool manager).
`update`
: update them.
`remove`
: remove them.
`window`
: the same in a small window.
## OPTIONS
`--yes`
: do not ask.
`--dry-run`
: only print what would run.
`--no-tool-manager`
: with setup: leave out the compatibility tool manager.
`--help`, `--version`
: show the help or the version.
## EXIT STATUS
0 ok, 1 error or something missing, 2 bad usage.
## SEE ALSO
yutu-game(1)
