"""Yutu dock and app grid (desktop/full-moon): a row of large app icons along the bottom of the screen and a
full-screen grid of every app with a search field.

  apps.py   menu entries (.desktop files), the pinned list, window-to-app matching, search   (pure Python)
  hypr.py   Hyprland requests and events (sockets), the dispatch text for focus/close/launch  (pure Python)
  proto.py  the small local socket the `yutu-dock` command uses to reach the running dock     (pure Python)
  app.py    the GTK 4 windows (layer-shell surfaces)
"""

VERSION = "1.0"
