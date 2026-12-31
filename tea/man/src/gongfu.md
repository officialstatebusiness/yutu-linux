# gongfu - detect this machine and tune Yutu for it, carefully
## SYNOPSIS
    gongfu [--dry-run | --apply | --boot] [--phase-only] [--revert] [--config FILE] [-v]
    gongfu --detect [--no-id]
## DESCRIPTION
`gongfu` looks at the processor, graphics, memory, disks, battery and network of this computer and picks settings that suit it: power profile, memory and disk behaviour, game helpers and graphics driver options. It only prints what it would change unless `--apply` is given, and every change it makes is recorded so `--revert` can undo it.

At every start `gongfu.service` runs it with `--boot`, which changes something only when the config says `mode = apply`, and never touches boot parameters. Run without options it also lists health notes: missing firmware, a disk swap used before memory compression, and similar.
## OPTIONS
`--dry-run`
: only print what would change (the default).
`--apply`
: really make the changes (needs admin rights).
`--boot`
: used by gongfu.service: apply only when the config says so; never changes boot parameters.
`--phase-only`
: with --boot: only set the moon phase (used by gongfu-phase.service).
`--revert`
: undo the recorded changes; add --apply to do it.
`--detect`
: print the hardware profile as JSON.
`--config FILE`
: read this config file instead of /etc/yutu/gongfu.conf.
`--no-id`
: leave the machine key out of the output (used by yutu-report).
`-v`, `--verbose`
: say more.
`--help`, `--version`
: show the help or the version.
## FILES
    /etc/yutu/gongfu.conf          settings (each one documented in the file)
    /var/lib/yutu/gongfu-state.json  what was changed, for --revert
    /var/lib/yutu/hwprofile.json   the last hardware profile
    /var/lib/yutu/gongfu-backup/   copies of files gongfu replaced
## EXIT STATUS
0 ok, 1 error, 2 bad usage.
## SEE ALSO
moonphase(1), yutu-bench(1), yutu-hwcheck(1)
