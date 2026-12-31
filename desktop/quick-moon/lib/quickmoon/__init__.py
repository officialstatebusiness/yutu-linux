"""Quick Moon: Yutu's quick-settings panel and on-screen displays (volume, brightness, Caps Lock).

commands.py  every system tool the panel uses (wpctl, brightnessctl, nmcli, bluetoothctl, moonphase,
             makoctl, gsettings, moonmirror, loginctl, systemctl); pure, tested with fake runners
theme.py     reads the active look (the GTK css and look.json Moon Mirror writes) and builds the CSS
icons.py     the panel's own line icons, drawn with cairo from short path lists
worker.py    background threads that sleep until there is work (no polling)
proto.py     the tiny local socket protocol between `yutu-quick osd ...` and the resident app
cli.py       the `yutu-quick` command
app.py       the GTK 4 + libadwaita + gtk4-layer-shell windows (panel, OSD, outside-click catcher)
"""

VERSION = "0.1.0"
