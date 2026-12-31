# yutu-ai - connect Yutu to an AI coding assistant
## SYNOPSIS
    yutu-ai COMMAND [OPTIONS]
    yutu-ai --help | --version
## DESCRIPTION
Yutu does not ship the assistant. `yutu-ai setup` explains what will happen and, only after you type yes, runs the assistant's official installer. Nothing is installed or sent anywhere before that. Nothing runs in the background: every command is short and ends by itself.
## COMMANDS
`setup [--dry-run] [--no-link] [--reinstall]`
: explain, then (after you type yes) run the official installer. --dry-run only says what would happen, --no-link leaves the Yutu manual unlinked, --reinstall runs the installer even when it is installed.
`window`
: set up or remove the assistant in a small window, no terminal needed.
`status [--json]`
: is it installed, which version, is the manual linked.
`here [--window] [FOLDER] [-- OPTIONS]`
: open the assistant in a folder (default: this one); --window opens a new terminal window; options after -- go to the assistant.
`new [--kind python|web|shell|empty] [--in BASE] NAME`
: make ~/Projects/NAME (or BASE/NAME) with git and a starter file.
`doctor [--json] [--window]`
: check git, python, build tools and friends.
`terminal [FOLDER]`
: open a plain terminal window (works without 3D graphics too).
`link [--refresh]`, `unlink`
: make the assistant read the Yutu manual, or stop it; --refresh also replaces your copy of the manual with Yutu's (the old one is kept).
`manual [--json]`
: print the Yutu manual for assistants.
## OPTIONS
`--help`, `--version`
: show the help or the version.
## EXIT STATUS
0 ok, 1 error or something missing, 2 bad usage.
