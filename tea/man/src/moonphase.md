# moonphase - choose a power profile by moon phase
## SYNOPSIS
    moonphase [status | list | crescent | half | gibbous]
    moonphase --help
## DESCRIPTION
Yutu names its three power profiles after the moon:

- *Crescent*: power saver; quiet, long battery.
- *Half Moon*: balanced; the everyday default.
- *Gibbous*: performance, for games and builds (only on hardware that supports it).

With no word, `moonphase` shows the current phase. `half moon`, `half-moon`, `balanced`, `power-saver` and `performance` work too. No admin password is needed on a normal desktop session. The profiles come from the power profiles service (tea name Silver Needle).
## COMMANDS
`list`
: all phases, the current one marked, and which ones this machine has.
`crescent`, `half`, `gibbous`
: switch to that phase.
## OPTIONS
`--help`
: show the help.
## SEE ALSO
dhp(1), gongfu(1), powerprofilesctl(1)
