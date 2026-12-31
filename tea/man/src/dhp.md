# dhp - Da Hong Pao, a friendly face for systemctl
## SYNOPSIS
    dhp list
    dhp status|start|stop|restart TEA-OR-UNIT
    dhp enable|disable [--now] TEA-OR-UNIT
    dhp brew [--user]
    dhp --help | --version
## DESCRIPTION
`dhp` shows and changes Yutu's services by their tea names, grouped by what they do. Every action is passed straight to `systemctl`, so services behave exactly as on any other system; `dhp` only adds the names, the groups and colour.

A tea name can be typed in any case, with or without spaces or dashes, and a unique start of a name is enough. Any normal unit name works too (`.service` is added when no type is given). Units the names file marks `user:` are run with `systemctl --user`.
## COMMANDS
`list`
: every named service by group: running, stopped, failed or not installed, and whether it starts at boot.
`status`, `start`, `stop`, `restart`, `enable`, `disable`
: the same as the systemctl command of that name. Stopping or disabling the login screen, networking or a system service asks first.
`brew`
: reload unit files after editing them (`systemctl daemon-reload`).
## OPTIONS
`-y`, `--yes`
: do not ask before stopping or disabling an important service (needed without a terminal).
`--now`
: with enable or disable: also start or stop the service right away.
`--user`
: with brew: reload the per-user units.
`--help`, `--version`
: show the help or the version.
## FILES
The first one found is used:

    $DHP_TEA_NAMES
    ~/.config/yutu/tea-names.conf
    /usr/local/share/yutu/tea-names.conf

Each line: `group | tea name | unit | note`.
## EXAMPLES
    dhp status lapsang-souchong
    dhp restart "Full Moon"
    dhp enable --now silver-needle
## SEE ALSO
moonphase(1), systemctl(1)
