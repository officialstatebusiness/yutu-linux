# yutu-hwcheck - check Yutu on a real computer and write one report
## SYNOPSIS
    yutu-hwcheck [--print | --out FOLDER] [--no-menu] [--no-pad] [--settle S] [--idle S] [--pad-seconds S]
## DESCRIPTION
Run it on a computer started from the Yutu stick, with the game pad plugged in or paired. In about two minutes it measures start-up time, memory and idle processor use at the game menu, asks you to press every button of the game pad, and saves one text report in the folder "Yutu reports" on the stick (else in the home folder). Hardware addresses and other personal details are left out, as with yutu-report. Nothing on the computer is changed.
## OPTIONS
`--print`
: show the report, save nothing.
`--out FOLDER`
: save the report in this folder.
`--no-menu`
: do not open the game menu before measuring.
`--no-pad`
: skip the game pad test.
`--settle S`
: seconds to wait before measuring (default 20).
`--idle S`
: seconds to measure (default 30).
`--pad-seconds S`
: time for the button test (default 90).
`--help`, `--version`
: show the help or the version.
## EXIT STATUS
0 saved, 1 could not save, 2 bad usage.
## SEE ALSO
yutu-report(1), yutu-boottime(1)
