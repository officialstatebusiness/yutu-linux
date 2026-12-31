# yutu-bench - measure a speed change honestly before keeping it
## SYNOPSIS
    yutu-bench summary [--json] LOG...
    yutu-bench compare --a A1 A2 A3 --b B1 B2 B3 [--json]
    yutu-bench run [--seconds S] NAME -- GAME...
    yutu-bench mark [--json] NAME
    yutu-bench diff [--json] NAME1 NAME2
## DESCRIPTION
Run the same game scene three or more times before and after a change, then let `yutu-bench` say whether the change is bigger than the run-to-run spread. Nothing here changes the system.

The 1% low is 1000 divided by the 99th percentile frame time (the slowest 1% of frames); the 0.1% low the same at 99.9. A stutter is a frame that took more than twice the run's median frame time; it is shown per minute, and fewer is better.
## COMMANDS
`summary`
: average fps, 1% and 0.1% lows and stutters of frame-time logs (the overlay's CSV logs; Shift+F2 starts and stops one) or folders of them.
`compare`
: same scene, 3+ runs per side: whether B differs from A by more than the spread ("within noise" otherwise).
`run`
: start a game with the frame-time overlay logging S seconds (default 60, after a 5 s wait) into the folder NAME; compare takes folders too.
`mark`
: save memory and power counters now, before a run.
`diff`
: what changed between two marks: compaction stalls (huge pages), swap traffic, memory pressure, average watts.
## OPTIONS
`--a`, `--b`
: the runs before and after the change.
`--seconds S`
: with run: how long to log.
`--json`
: with summary, compare, mark and diff: print JSON.
`--help`
: show the help.
## EXIT STATUS
0 ok, 1 error, 2 bad usage.
## SEE ALSO
gongfu(1), yutu-game(1)
