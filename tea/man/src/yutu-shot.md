# yutu-shot - take a screenshot
## SYNOPSIS
    yutu-shot screen|area|window [--delay N] [--no-copy] [--no-notify] [--stdout]
## DESCRIPTION
The picture is saved as a PNG in Pictures/Screenshots and copied to the clipboard; a notification shows it, and clicking the notification opens it. Esc while choosing an area cancels. Nothing runs until a key is pressed.
## COMMANDS
`screen`
: the screen the pointer is on (Print).
`area`
: drag to choose part of the screen (SUPER + SHIFT + S, SHIFT + Print).
`window`
: the window in focus (ALT + Print).
## OPTIONS
`--delay N`
: wait N seconds first (0 to 99).
`--no-copy`
: do not copy it to the clipboard.
`--no-notify`
: no notification.
`--stdout`
: print the path only.
`--help`
: show the help.
