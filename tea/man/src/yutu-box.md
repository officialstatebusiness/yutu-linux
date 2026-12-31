# yutu-box - a separate box for apps from other systems
## SYNOPSIS
    yutu-box status | space | on | run PROGRAM [ARGS] | windows FILE.exe [ARGS] | set NAME on|off | remove [--shared-too]
## DESCRIPTION
Runs Linux and Windows programs in a box of their own that can be removed whole. Each program opens in a window of its own with its own small screen inside. Nothing is downloaded until you run `yutu-box on`, which first says how much room it needs. Windows programs: some work, some do not. Games: use the game launcher instead.
## WHAT THE BOX PROTECTS
Programs in the box cannot open your files outside the folder "Shared with other systems". They cannot use admin rights, your saved passwords or keys, or your settings. They cannot see your other windows or what you type into them. They cannot reach this computer's own services or your home network unless you switch "home-network" on. The internet is asked about the first time a program opens; the microphone (with sound) and the camera stay off until you switch them on.
## WHAT IT DOES NOT PROTECT
The box does not make an unsafe program safe. Only run programs you would trust anyway. A program in the box can read, change or delete anything in the shared folder. When the internet is on, it can send whatever it can reach to anyone. A program built to attack the computer's own system may find a flaw that lets it out of the box. The box does not look for viruses, and it does not keep the program's own files in the box safe from that program.
## COMMANDS
`status`
: what the box holds, its switches and the space its files take.
`space`
: the room the box needs and the room left.
`on`
: set the box up (downloads its system once).
`run PROGRAM [ARGS]`
: run a Linux program inside the box.
`windows FILE.exe [ARGS]`
: run a Windows program inside the box.
`set NAME on|off`
: switch internet, home-network, microphone or camera on or off.
`remove`
: delete the box and everything in it; your shared folder is kept.
## OPTIONS
`--shared-too`
: with remove: delete the shared folder as well.
`--help`
: show the help.
