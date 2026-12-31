# yutu-report - save a plain text report about this computer
## SYNOPSIS
    yutu-report [--print] [--no-root] [--quiet] [--stick DEVICE]
## DESCRIPTION
Saves one text file that describes this computer and how Yutu started on it, on the Yutu stick when possible, so problems seen on one computer can be looked at later on another. Started from the app grid ("Save a report"); nothing to type. It only reads.

Known Wi-Fi network names, hardware addresses, Bluetooth device names, serial numbers, the machine id and passwords or keys are left out, shown as stand-ins such as [wifi name 1] or [address 2].
## OPTIONS
`--print`
: print the report instead of saving it (the same text, with the same things left out).
`--no-root`
: never ask for a password.
`--quiet`
: no desktop notifications.
`--stick DEVICE`
: treat this disk (or a partition of it) as the start-up stick.
`--help`, `--version`
: show the help or the version.
## SEE ALSO
yutu-hwcheck(1)
