# yutu-boottime - keep a history of start-up times
## SYNOPSIS
    yutu-boottime --show
## DESCRIPTION
Two minutes after every start `yutu-boottime.timer` adds one line to the history: the date, the kernel and how long the start took. A start that got slower after an update shows at once. The last 200 starts are kept. It only reads; the history file is its only file.
## OPTIONS
`--show`
: print the history.
`--help`
: show the help.
## FILES
    /var/log/yutu-boottime.log
## SEE ALSO
systemd-analyze(1), yutu-hwcheck(1)
