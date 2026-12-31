"""The `yutu-quick` command.

  yutu-quick                         same as `panel toggle`
  yutu-quick panel [toggle|open|close]
  yutu-quick panel open|toggle SECTION
                                     open at one part: wifi, bluetooth, sound, display, power (battery and
                                     power mode), session (shut down, restart, sleep, lock, log out),
                                     notifications
                                     (toggle closes it again if that part is already showing)
  yutu-quick osd volume up|down|mute
  yutu-quick osd brightness up|down
  yutu-quick osd mic mute
  yutu-quick osd caps                (after Caps Lock: shows its state)
  yutu-quick reload                  read the look's colours again
  yutu-quick quit
  yutu-quick status                  everything the panel shows, as JSON (no window)
  yutu-quick daemon                  the resident app (yutu-quick.service runs this)

Everything except `status` and `daemon` is passed to the resident app over the local socket. If the app is not
running, `osd` commands still do their job (the key keeps working, just without the pop-up) and ask systemd to
start the app for next time; `panel` starts the app, waits until it is ready, then opens.
"""

import sys

from . import proto as P

SERVICE = "yutu-quick.service"


def usage(out):
    out.write(__doc__.split("\n\n")[1] + "\n")


def run_locally(cmd, run):
    """The app is not there: do the action ourselves so volume, brightness and mute keys never stop working."""
    from . import commands as C
    if cmd[0] == "osd":
        C.osd_action(run, cmd[1], cmd[2] if len(cmd) > 2 else None)
        return True
    return False


def _runner():
    from . import commands as C      # imported only when needed: a key press with the app running skips it
    return C.Runner()


def main(argv=None, run=None, send=None, environ=None):
    argv = sys.argv[1:] if argv is None else argv
    send = send or (lambda c: P.send(c, environ))
    if argv and argv[0] in ("-h", "--help", "help"):
        usage(sys.stdout)
        return 0
    if argv and argv[0] == "--version":
        from . import VERSION
        print("yutu-quick", VERSION)
        return 0
    if argv and argv[0] == "status":
        import json
        from . import commands as C
        print(json.dumps(C.snapshot(run or _runner()), indent=2, ensure_ascii=False))
        return 0
    if argv and argv[0] == "daemon":
        from . import app
        return app.main()
    cmd = P.parse(argv or ["panel"])
    if cmd is None:
        sys.stderr.write("yutu-quick: unknown command: %s\n" % " ".join(argv))
        usage(sys.stderr)
        return 2
    if send(cmd):
        return 0
    run = run or _runner()
    if cmd[0] == "osd":
        run_locally(cmd, run)
        run(["systemctl", "--user", "start", "--no-block", SERVICE])
        return 0
    if cmd in (("panel", "close"), ("quit",), ("reload",)):
        return 0                                      # nothing running: nothing to close or reload
    # panel open/toggle: start the app (Type=notify, so this returns once its socket is ready) and retry.
    started = run(["systemctl", "--user", "start", SERVICE], timeout=15)
    if started.rc == 0 and send(cmd):
        return 0
    sys.stderr.write("yutu-quick: the quick settings app is not running (systemctl --user status %s)\n" % SERVICE)
    return 1


if __name__ == "__main__":
    sys.exit(main())
