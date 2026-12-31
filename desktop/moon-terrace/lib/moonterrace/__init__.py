"""Moon Terrace: Yutu's game menu (the owner sees "Game menu"). Design: docs/HOME-AND-DESKTOP-DESIGN.md.
Names and signatures every module shares: desktop/moon-terrace/CONTRACT.md.

  model.py     shared records, constants, words and small checks                         (pure)
  layout.py    screen maths: sizes, places and solved tile positions                     (pure)
  nav.py       focus model: ring rows, the seam, repeat timing, move mode                (pure)
  links.py     the tile file: tolerant load, checks, locked atomic save                  (pure, file access)
  library.py   the list of games found on the computer, its cache, new-game marks        (pure, file access)
  stores.py    the one file that knows where each store keeps its games                  (pure, file access)
  covers.py    cover lookup order, size limits, the 48-picture cache, decoding worker    (no GTK at import)
  peakcard.py  drawn covers, drawn once with cairo and kept as PNG files                 (no cairo at import)
  launch.py    tile to what runs; the `run` helper; the watch behind the "Starting" card (pure)
  actions.py   the built-in actions and places                                           (pure)
  app.py, stage.py, sheets.py, theme.py, status.py, proto.py   the service and what it draws (GTK)
"""

VERSION = "0.1.0"
