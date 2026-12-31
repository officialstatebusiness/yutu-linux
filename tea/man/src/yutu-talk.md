# yutu-talk - Talk to type: hold a key, talk, and the words are typed
## SYNOPSIS
    yutu-talk on | off | status | start | stop | cancel
## DESCRIPTION
Hold SUPER + T, talk, and let go: the words are typed where the cursor is. It is off until you switch it on; the first time you switch it on, it shows the voice model's size (about 60 MB) and where it comes from, and downloads it only after you say yes; the file is kept only if its checksum matches. Everything happens on this computer. The sound is kept in memory only while it is turned into words, then deleted; nothing is sent anywhere and no recording is kept. While the microphone is on, a "Listening" notification stays on the screen. Nothing is ever typed into a password or sign-in field. When a window cannot say what kind of field it has (a terminal, for example), the words go to the clipboard instead, to paste with Ctrl+V.
## COMMANDS
`on`
: switch it on (downloads the voice model the first time).
`off`
: switch it off; the voice model stays on the disk until you delete it.
`status`
: say whether it is on and whether the voice model is here.
`start`
: start listening (the key going down runs this).
`stop`
: stop listening, turn the speech into words and type them (the key coming up runs this).
`cancel`
: stop listening and throw the sound away.
## OPTIONS
`--yes`
: with on: you have already agreed to the download.
`--help`
: show the help.
## CREDITS
The voice model is ggml-base.en-q5_1.bin from huggingface.co/ggerganov/whisper.cpp (MIT licence). Speech is turned into words by whisper-cpp (MIT licence) and typed by wtype (MIT licence).
