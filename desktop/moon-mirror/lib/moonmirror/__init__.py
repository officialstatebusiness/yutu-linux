"""Moon Mirror: the Yutu look-and-feel settings app and theme engine.

look.py    the look (theme) format: defaults, checking, presets, import and export
render.py  turns a look into config files for Hyprland, Waybar, kitty, fuzzel, mako, GTK
apply.py   writes those files and asks the running programs to reload
game.py    game mode: drops the heavy effects while a game runs, then puts them back
desk.py    animated wallpapers (video, GIF, shader) and desktop widgets (GTK 4, layer shell)
app.py     the settings window (GTK 4 + libadwaita)
cli.py     the `moonmirror` command
"""

VERSION = "0.1.0"
