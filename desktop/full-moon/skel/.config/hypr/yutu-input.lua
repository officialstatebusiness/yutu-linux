-- Yutu OS - Chinese input (fcitx5 with Pinyin).
-- Loaded by hyprland.lua with pcall(dofile, ...); deleting this file turns it all off.
-- English (US) is the normal state; SUPER + Space switches to Pinyin and back. Settings:
-- ~/.config/fcitx5 (profile, config, conf/classicui.conf). The candidate window is drawn in the
-- look's colours by yutu-input-theme.
--
-- Environment, from the fcitx5 upstream guide "Using Fcitx 5 on Wayland"
-- (https://fcitx-im.org/wiki/Using_Fcitx_5_on_Wayland, read 16 Dec 2026; the distribution wiki's fcitx5 page
-- points to it for Wayland). The window manager (0.57) implements the Wayland input-method (zwp_input_method_v2)
-- and text-input-v3 / v1 protocols (src/protocols/InputMethodV2, TextInputV3, TextInputV1), so it is
-- set up like the guide's case for a similar window manager:
--   * GTK_IM_MODULE is NOT set: GTK 3 and GTK 4 use text-input-v3 natively on Wayland, and the guide
--     says "Do NOT set GTK_IM_MODULE".
--   * XMODIFIERS=@im=fcitx for X11 programs running under XWayland (game store clients, older games).
--   * QT_IM_MODULE=fcitx for Qt 5 programs; QT_IM_MODULES="wayland;fcitx" for Qt 6.7+ (tries the
--     Wayland text-input first, then the fcitx plug-in).
--   * SDL_IM_MODULE=fcitx for SDL2 programs that run through X11.
--   kitty and Wayland GTK apps need nothing. Code editors (Electron) read ~/.config/code-flags.conf.
-- The last argument `true` also hands the variable to programs started by D-Bus / systemd --user.
--
-- Cost: fcitx5 is one daemon, about 25-40 MB resident with the Pinyin dictionary loaded, 0 % CPU at
-- idle (it sleeps on Wayland and D-Bus events). Nothing here runs if fcitx5 is not installed.

local function installed(path)
    local f = io.open(path, "r")
    if f then f:close() return true end
    return false
end

if installed("/usr/bin/fcitx5") then
    hl.env("XMODIFIERS",    "@im=fcitx",     true)
    hl.env("QT_IM_MODULE",  "fcitx",         true)
    hl.env("QT_IM_MODULES", "wayland;fcitx", true)
    hl.env("SDL_IM_MODULE", "fcitx",         true)

    -- Wait for the bar's tray (at most 30 s) before the daemon starts. The keyboard icon is a
    -- StatusNotifierItem: fcitx5's notificationitem addon registers it with org.kde.StatusNotifierWatcher,
    -- which only exists once the bar's tray module is up (moonmirror session-start starts the bar in parallel
    -- with this line). Build #17, boot of 02:50 on 20 Dec (host load 7.5): the icon never showed; boots of
    -- 03:14 and 03:30 had it; in the 03:30 one (the only one with the tray list) fcitx5 registered after Askaroo.
    -- Not proven which step lost it (fcitx5 registering in the same instant the tray appeared, or a failed
    -- first registration it does not retry until the watcher changes); starting fcitx5 after the watcher
    -- exists should avoid both (expected, not yet seen in a VM). `gdbus wait` (glib2, gdbus(1) "wait": exits when the name is
    -- owned, or non-zero after --timeout) follows the bus's name-owner signals, no polling; without a bar,
    -- or without gdbus, fcitx5 still starts (after the timeout / at once). Check on build #18: see
    -- desktop/full-moon/tests/test_skel_notify_input.py, InputStart.
    hl.on("hyprland.start", function()
        -- Theme first (reads the look's colours; ~50 ms, writes only what changed), then the daemon.
        hl.exec_cmd("{ command -v yutu-input-theme >/dev/null && yutu-input-theme; }; " ..  -- brandlint: ok (the window manager's own call name)
                    "gdbus wait --session --timeout 30 org.kde.StatusNotifierWatcher >/dev/null 2>&1; " ..
                    "fcitx5 -d --replace")
    end)

    hl.bind("SUPER + space", hl.dsp.exec_cmd("fcitx5-remote -t"), { description = "Switch between English and Pinyin" })  -- brandlint: ok
end
