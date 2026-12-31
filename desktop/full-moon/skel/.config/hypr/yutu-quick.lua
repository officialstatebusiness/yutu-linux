-- Yutu OS - quick settings and on-screen displays (desktop/quick-moon, the yutu-quick app).
-- Loaded by hyprland.lua with pcall(dofile, ...) AFTER its own key binds, because it replaces some of them.
-- Deleting this file brings back the plain volume and brightness keys and SUPER + S from hyprland.lua.
--
-- A key runs `yutu-quick osd ...` (plain Python, no GTK, about 30-60 ms), which hands the key to the resident
-- app (yutu-quick.service) over a local socket; the app changes the level and shows the pill. If the app is
-- not running, yutu-quick still changes the level itself. If yutu-quick is not installed at all, the part
-- after || runs the same wpctl / brightnessctl command hyprland.lua used, so the keys never stop working.
--
-- Window manager 0.57 Lua: hl.unbind takes the same key text hl.bind was given (keybinds/Registry.cpp compares the
-- normalised key text), hl.on registers one more handler and keeps hyprland.lua's own.

local function quick(args, fallback)
    return "yutu-quick " .. args .. " || " .. fallback
end

-- Volume, microphone and brightness keys: same steps as before (5 %, at most 100 %), now with the pill.
for _, key in ipairs({ "XF86AudioRaiseVolume", "XF86AudioLowerVolume", "XF86AudioMute", "XF86AudioMicMute",
                       "XF86MonBrightnessUp", "XF86MonBrightnessDown" }) do
    hl.unbind(key)
end

hl.bind("XF86AudioRaiseVolume",  hl.dsp.exec_cmd(quick("osd volume up",     "wpctl set-volume -l 1 @DEFAULT_AUDIO_SINK@ 5%+")), { locked = true, repeating = true, description = "Volume up" })
hl.bind("XF86AudioLowerVolume",  hl.dsp.exec_cmd(quick("osd volume down",   "wpctl set-volume @DEFAULT_AUDIO_SINK@ 5%-")),      { locked = true, repeating = true, description = "Volume down" })
hl.bind("XF86AudioMute",         hl.dsp.exec_cmd(quick("osd volume mute",   "wpctl set-mute @DEFAULT_AUDIO_SINK@ toggle")),     { locked = true, description = "Mute" })
hl.bind("XF86AudioMicMute",      hl.dsp.exec_cmd(quick("osd mic mute",      "wpctl set-mute @DEFAULT_AUDIO_SOURCE@ toggle")),   { locked = true, description = "Microphone on or off" })
hl.bind("XF86MonBrightnessUp",   hl.dsp.exec_cmd(quick("osd brightness up", "brightnessctl -e4 -n2 set 5%+")),                  { locked = true, repeating = true, description = "Brighter" })
hl.bind("XF86MonBrightnessDown", hl.dsp.exec_cmd(quick("osd brightness down", "brightnessctl -e4 -n2 set 5%-")),                { locked = true, repeating = true, description = "Dimmer" })

-- Caps Lock: show its new state after the key is let go. non_consuming: the key still reaches the keyboard
-- (the bind only watches); ignore_mods: Caps Lock itself changes the modifier state between press and release
-- (keybinds/Bind.cpp matchesContext).
hl.bind("Caps_Lock", hl.dsp.exec_cmd("yutu-quick osd caps"), { release = true, non_consuming = true, ignore_mods = true, description = "Show Caps Lock state" })

-- SUPER + S: the quick settings panel (was the game store in hyprland.lua; it stays in the launcher and the dock).
hl.unbind("SUPER + S")
hl.bind("SUPER + S", hl.dsp.exec_cmd("yutu-quick panel toggle"), { description = "Quick settings" })

-- The app's three surfaces (layer-shell namespaces, set in quickmoon/app.py).
-- Pill: the same compositor blur as other floating surfaces (DESIGN 2.3); pixels under 50 % opacity (the drawn
-- shadow) are not blurred. Game mode switches blur off for everything, this included.
-- The panel gets no blur and no opacity rule: it is drawn fully opaque (quickmoon/theme.py PANEL_ALPHA), so
-- nothing behind it shows through, and blurring under an opaque surface would only cost GPU time. Its surface is
-- exactly the rounded sheet (no CSS margin or outer shadow; the gap to the edge is the layer margin), so there is
-- no see-through band round it to dim or blur: build #14 showed a square dark box there (pictures 42-45).
hl.layer_rule({
    name         = "yutu-quick-glass",
    match        = { namespace = "^yutu-quick-osd$" },
    blur         = true,
    ignore_alpha = 0.5,
})
-- Panel: no open animation at all, so it is fully solid from its very first frame. Every layer's open animation
-- also fades it in (the fadeLayersIn part, which a style such as "popin" cannot turn off), and while it faded the
-- wallpaper showed through (build #13, pictures 07 and 22). See-through panels are hard to read.
hl.layer_rule({
    name    = "yutu-quick-panel-open",
    match   = { namespace = "^yutu-quick-panel$" },
    no_anim = true,
})
-- The pill fades; it may show over the lock screen (volume keys work while locked) but takes no input there.
hl.layer_rule({
    name       = "yutu-quick-osd",
    match      = { namespace = "^yutu-quick-osd$" },
    animation  = "fade",
    above_lock = 1,
})
-- The clear sheet that closes the panel on a click outside: nothing to animate or blur.
hl.layer_rule({
    name    = "yutu-quick-catcher",
    match   = { namespace = "^yutu-quick-catcher$" },
    no_anim = true,
})

-- Start the app with the session, so the first key press already shows the pill. The user manager needs the
-- Wayland variables first (Moon Mirror imports them too; importing twice is harmless).
hl.on("hyprland.start", function()
    hl.exec_cmd("systemctl --user import-environment WAYLAND_DISPLAY HYPRLAND_INSTANCE_SIGNATURE XDG_CURRENT_DESKTOP XDG_SESSION_TYPE && systemctl --user start yutu-quick.service")
end)
