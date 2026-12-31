# yutu-input-theme - colour the Chinese input window like the current look
## SYNOPSIS
    yutu-input-theme [--reload | --print]
## DESCRIPTION
Draws the candidate window of the Chinese input method in the colours, font and corner radius of the current look, from what Moon Mirror already writes for other apps. Only files that changed are written. Runs once at login and when Moon Mirror changes the look. The font lines are left alone once you choose fonts yourself in the input method's settings.
## OPTIONS
`--reload`
: write the theme, then ask a running input method to reload it.
`--print`
: show the colours it would use, write nothing.
`--help`
: show the help.
## FILES
    ~/.config/gtk-4.0/gtk.css                read: colours
    ~/.local/share/fcitx5/themes/yutu/      written: the theme
    ~/.config/fcitx5/conf/classicui.conf    written: the font lines only
