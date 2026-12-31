# yutu-sleeptest - check that sleep and wake work many times in a row
## SYNOPSIS
    sudo yutu-sleeptest --yes [--cycles N] [--sleep S]
## DESCRIPTION
Puts the computer to sleep for S seconds with the clock alarm, wakes it, and after every wake looks in the kernel log for graphics driver errors and checks that the graphics cards still answer. It stops at the first failure. Run it by hand only, never in a virtual machine (its sleep can hang it) and never with unsaved work open.

On laptops with a separate graphics card, sleep and wake can hang or lose the picture; test many cycles before trusting it.
## OPTIONS
`--yes`
: really start (without it, it only says what it would do).
`--cycles N`
: how many times (1 to 200, default 10).
`--sleep S`
: seconds asleep each time (10 to 600, default 20).
`--help`
: show the help.
## FILES
    /var/log/yutu-sleeptest.log
## SEE ALSO
rtcwake(8)
