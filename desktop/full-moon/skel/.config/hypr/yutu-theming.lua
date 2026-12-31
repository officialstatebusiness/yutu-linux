-- Yutu OS - one look for every kind of app (GTK 3, GTK 4 / libadwaita, Qt 5, Qt 6) and one cursor.
-- Loaded by hyprland.lua with pcall(dofile, ...) BEFORE yutu-look.lua, so a look chosen in Moon Mirror
-- still wins. Deleting this file turns it all off (apps fall back to their toolkit defaults).
--
-- What does what:
--   GTK 3 apps      theme adw-gtk3 (package adw-gtk-theme): the libadwaita design ported to GTK 3, and it
--                   reads the libadwaita colour names Moon Mirror writes to ~/.config/gtk-3.0/gtk.css, so
--                   GTK 3 windows now take the whole look (window, header bar, cards, accent), not just
--                   the accent. Dark/light follows gtk-application-prefer-dark-theme in settings.ini
--                   (adw-gtk3 ships gtk-dark.css). Default set in /usr/share/glib-2.0/schemas/
--                   90_yutu-theming.gschema.override (GTK reads GSettings on Wayland).
--   GTK 4 apps      libadwaita draws itself; nothing to set.
--   Qt 5 / Qt 6     qt5ct / qt6ct with the Fusion style and a palette made from the look by
--                   yutu-theme-sync (runs once below at login; Moon Mirror runs it after each change).
--                   Why not Kvantum: it needs an SVG theme per look and would not follow look changes;
--                   Fusion + palette matches adw-gtk3's flat style closely at no extra cost.
--                   Why not QT_QPA_PLATFORMTHEME=gtk3: Qt 5's GTK plug-in does not take GTK's colours,
--                   so Qt 5 apps would stay light grey on dark looks.
--   Cursor          Breeze_Light (package breeze-cursors, LGPL-2.0-or-later): a clean white arrow with a
--                   dark edge that reads on every Yutu wallpaper. The window manager copies its cursor theme into
--                   GSettings for GTK (cursor:sync_gsettings_theme, on by default in 0.57), Qt and
--                   XWayland read XCURSOR_THEME. An original "Yutu Moon" cursor is later work
--                   (docs/DESIGN.md 2.6, item 14); it would only change the name below.
--
-- Sources: the distribution wiki page "Uniform look for Qt and GTK applications"
-- (https://wiki.archlinux.org/title/Uniform_look_for_Qt_and_GTK_applications: qt5ct/qt6ct set through
-- QT_QPA_PLATFORMTHEME, adw-gtk3 for GTK 3 next to libadwaita; NOT re-read on 16 Dec 2026, the wiki
-- turned away the automated reader, so re-check it before release); qt6ct source, qt6ct-qtplugin/qt6ct.json
-- (the plug-in answers to both "qt6ct" and "qt5ct", read 16 Dec 2026), so the one value "qt5ct"
-- themes Qt 5 apps through qt5ct and Qt 6 apps through qt6ct; the window manager wiki "Environment variables"
-- (QT_QPA_PLATFORMTHEME, XCURSOR_THEME; set with hl.env before apps start).
-- The last argument `true` also hands the variable to programs started by D-Bus / systemd --user.
--
-- Cost: no daemon. yutu-theme-sync runs once per login (~40 ms CPU, writes only what changed). Each Qt
-- app loads the qt6ct plug-in (~1 MB) and watches ~/.config/qt6ct with inotify (no polling).

local function installed(path)
    local f = io.open(path, "r")
    if f then f:close() return true end
    return false
end

-- Qt: only point Qt at qt5ct/qt6ct when the plug-in is there (otherwise Qt prints a warning per app).
if installed("/usr/bin/qt6ct") or installed("/usr/bin/qt5ct") then
    hl.env("QT_QPA_PLATFORMTHEME", "qt5ct", true)
end

-- Cursor: default for every look until Moon Mirror's own cursor setting (yutu-look.lua) says otherwise.
if installed("/usr/share/icons/Breeze_Light/index.theme") then
    hl.env("XCURSOR_THEME", "Breeze_Light", true)
end
hl.env("XCURSOR_SIZE", "24", true)

hl.on("hyprland.start", function()
    -- Qt colours, icons and fonts from the look Moon Mirror last applied.
    hl.exec_cmd("command -v yutu-theme-sync >/dev/null && yutu-theme-sync --quiet")
end)
