-- Yutu OS - "Full Moon" desktop session (window manager config)
--
-- The window manager (0.55+) reads ~/.config/hypr/hyprland.lua. From 0.57 (the version in
-- the package repositories as of December 2026) the old hyprland.conf format is no longer read at
-- all, so this file is Lua. Syntax follows the 0.57 wiki and example config:
-- https://wiki.hypr.land/configuring/
--
-- Palette (branding/palette.json):
--   The default look is Yuehua: moon white F3F8FD, light blue 5FAEE8, ink blue 16283C.
--   porcelain cobalt 1F4E8C   porcelain blue-light 6E9BD1   porcelain white F4F1EA
--   night ink 0E1420          moon silver C9CED6            jade 5FA37E
--   jade deep 2F6B4F          tea amber A8652A              copper B87333
--   cinnabar red B23A33 (accent only)

-- Graphics-card order written by yutu-install on two-GPU machines (Yutu
-- dual-GPU setup). pcall: if the file is missing, or this window manager build does
-- not allow dofile, the window manager just picks the card itself.
pcall(dofile, os.getenv("HOME") .. "/.config/hypr/yutu-gpus.lua")

------------------
---- MONITORS ----
------------------

hl.monitor({
    output   = "",
    mode     = "preferred",
    position = "auto",
    scale    = "auto",
})

---------------------
---- MY PROGRAMS ----
---------------------

-- Short names for the window manager's two "run a command" calls, used everywhere below: run() at once (session start),
-- spawn() as the action of a key bind.
local run   = hl.exec_cmd      -- brandlint: ok (the window manager's own function name)
local spawn = hl.dsp.exec_cmd  -- brandlint: ok (the window manager's own function name)

-- The terminal opens through yutu-ai: it tries the installed terminals in order (without 3D graphics - safe
-- start or a virtual machine - the software-drawn one first) and moves on if one closes at once.
local terminal = "yutu-ai terminal"
-- Super + D: every app as big icons with a search field (the dock's app grid). If the dock is not running,
-- yutu-dock opens the plain launcher list (fuzzel) instead, so the key always does something.
local menu     = "yutu-dock grid"
local store    = "steam"

-------------------
---- AUTOSTART ----
-------------------

hl.on("hyprland.start", function()
    -- FIRST, before anything can start a service or ask a portal: hand this session's display to the user
    -- manager and to D-Bus activation. Each run() command runs on its own, in no set order, so every command below
    -- that starts something begins with this import (running it more than once is harmless and takes a few ms).
    -- Without it, a service or portal started too early (xdg-desktop-portal-gtk, the quick settings app) has no
    -- WAYLAND_DISPLAY and hangs until its start times out, and every GTK app that asks the portal waits with it.
    -- The test VM's journal for build #11 shows portal start time-outs and yutu-quick.service restarted 6 times
    -- (some of that from the VM being paused), which leaves the bar's icons with no panel to open.
    local env = "WAYLAND_DISPLAY HYPRLAND_INSTANCE_SIGNATURE XDG_CURRENT_DESKTOP XDG_SESSION_TYPE XDG_SESSION_DESKTOP DISPLAY"
    local import = "dbus-update-activation-environment --systemd " .. env ..
                   " || systemctl --user import-environment " .. env
    -- Wallpaper, bar, notifications. Moon Mirror (the look-and-feel app) starts them to match the chosen look:
    -- hyprpaper only for a still wallpaper, its own desk layer for moving ones and widgets, and the game-mode
    -- watcher. Without Moon Mirror, start the plain set.
    run(import .. "; command -v moonmirror >/dev/null && moonmirror session-start || { hyprpaper & waybar & mako & }")
    -- The dock along the bottom (yutu-dock.service; it stays hidden while Moon Mirror's own dock is switched on).
    run(import .. "; systemctl --user start yutu-dock.service")
    -- Password prompts for apps that ask for admin rights.
    run(import .. "; systemctl --user start hyprpolkitagent")
    -- Light or dark apps: Moon Mirror sets this from the look. Without it, use the light default look.
    run("command -v moonmirror >/dev/null || { command -v gsettings >/dev/null && gsettings set org.gnome.desktop.interface color-scheme prefer-light; }")
    -- Askaroo, the desktop helper. Reads his "Open at login" setting (off until the person turns
    -- it on; he also starts while nobody has met him yet) and exits at once if it is off; otherwise hands the session to the user manager and starts askaroo.service.
    run(import .. "; command -v askaroo >/dev/null && askaroo --autostart")
    -- Warm the Terminal's shell: one quiet start of it on a stand-in terminal (script), told to exit, at the
    -- lowest priority, 20 s after login, so the files it reads are in memory when the first Terminal opens.
    -- 26 Dec 2026, live VM, new home, nothing cached: first prompt 1.5 s; after this warm-up 0.48 s (3 of 3);
    -- after a start without a terminal (zsh -i -c exit, no line editor) only 0.73 to 0.76 s.
    -- " exit" starts with a space, so it stays out of the history (the system setup sets histignorespace).
    run("sleep 20; command -v zsh >/dev/null && printf ' exit\\n' | TERM=xterm-256color nice -n 19 script -qec 'zsh -i' /dev/null >/dev/null 2>&1")
end)

-------------------------------
---- ENVIRONMENT VARIABLES ----
-------------------------------

hl.env("XCURSOR_SIZE", "24")
hl.env("HYPRCURSOR_SIZE", "24")
-- No GTK_THEME here: it would force stock Adwaita on every GTK 3 app and fight libadwaita and the light
-- looks. The app theme comes from GSettings / settings.ini (yutu-theming.lua below, and Moon Mirror).

-- One look for every app (GTK 3, Qt 5/6, cursor). Loaded early, so its environment is set before any app
-- starts and so the look chosen in Moon Mirror (yutu-look.lua, last) still wins.
pcall(dofile, os.getenv("HOME") .. "/.config/hypr/yutu-theming.lua")

-----------------------
---- LOOK AND FEEL ----
-----------------------

hl.config({
    general = {
        gaps_in  = 6,
        gaps_out = 14,

        border_size = 2,

        col = {
            -- Soft light-blue rim, like moonlight (the default look, Yuehua).
            active_border   = { colors = { "rgba(bfe0faff)", "rgba(3a8ac7ff)", "rgba(bfe0faff)" }, angle = 45 },
            inactive_border = "rgba(4c617833)",
        },

        resize_on_border = true,
        allow_tearing    = false,
        layout           = "dwindle",
    },

    decoration = {
        rounding       = 12,
        rounding_power = 2,

        active_opacity   = 1.0,
        inactive_opacity = 1.0,   -- solid: no wallpaper through unfocused windows

        shadow = {
            enabled      = true,
            range        = 28,
            render_power = 3,
            color        = 0x665faee8,
        },

        blur = {
            enabled  = true,
            size     = 4,
            passes   = 2,
            vibrancy = 0.15,
        },
    },

    animations = {
        enabled = true,
    },
})

-- Gentle animations: slow fades and a soft "moonrise" pop-in.
hl.curve("moonrise",     { type = "bezier", points = { {0.22, 1},   {0.36, 1} } })
hl.curve("tide",         { type = "bezier", points = { {0.45, 0},   {0.25, 1} } })
hl.curve("linear",       { type = "bezier", points = { {0, 0},      {1, 1}    } })
hl.curve("almostLinear", { type = "bezier", points = { {0.5, 0.5},  {0.75, 1} } })
hl.curve("calm",         { type = "spring", mass = 1, stiffness = 180, damping = 24 })

hl.animation({ leaf = "global",        enabled = true, speed = 8,   bezier = "default" })
hl.animation({ leaf = "border",        enabled = true, speed = 6,   bezier = "moonrise" })
hl.animation({ leaf = "borderangle",   enabled = true, speed = 40,  bezier = "linear" })
hl.animation({ leaf = "windows",       enabled = true, speed = 5,   spring = "calm" })
hl.animation({ leaf = "windowsIn",     enabled = true, speed = 4.5, spring = "calm",          style = "popin 90%" })
hl.animation({ leaf = "windowsOut",    enabled = true, speed = 2,   bezier = "linear",        style = "popin 90%" })
hl.animation({ leaf = "fadeIn",        enabled = true, speed = 2.5, bezier = "almostLinear" })
hl.animation({ leaf = "fadeOut",       enabled = true, speed = 2,   bezier = "almostLinear" })
hl.animation({ leaf = "fade",          enabled = true, speed = 3.5, bezier = "tide" })
hl.animation({ leaf = "layers",        enabled = true, speed = 4,   bezier = "moonrise" })
hl.animation({ leaf = "layersIn",      enabled = true, speed = 4,   bezier = "moonrise",      style = "fade" })
hl.animation({ leaf = "layersOut",     enabled = true, speed = 2,   bezier = "linear",        style = "fade" })
hl.animation({ leaf = "workspaces",    enabled = true, speed = 3,   bezier = "tide",          style = "slidefade 15%" })

hl.config({
    dwindle = {
        preserve_split = true,
    },
})

----------------
----  MISC  ----
----------------

hl.config({
    misc = {
        -- No window manager logo or bundled wallpapers: Yutu shows its own
        -- moonglow wallpaper through hyprpaper.
        force_default_wallpaper  = 0,
        disable_hyprland_logo    = true,
        disable_splash_rendering = true,
        background_color         = 0xf3f8fd, -- moon white behind the wallpaper
    },
})

---------------
---- INPUT ----
---------------

hl.config({
    input = {
        kb_layout    = "us",
        follow_mouse = 1,
        sensitivity  = 0,
        touchpad = {
            natural_scroll = true,
        },
    },
})

hl.gesture({
    fingers   = 3,
    direction = "horizontal",
    action    = "workspace",
})

---------------------
---- KEYBINDINGS ----
---------------------

local mainMod = "SUPER"

hl.bind(mainMod .. " + Return", spawn(terminal))
hl.bind(mainMod .. " + D",      spawn(menu), { description = "App launcher" })
hl.bind(mainMod .. " + S",      spawn(store))
-- Moon Mirror (look and feel) and a quick game-mode switch.
hl.bind(mainMod .. " + comma",  spawn("moonmirror"))
-- AI coding helper: opens the assistant in ~/Projects (while it is not installed: a small window that offers to).
hl.bind(mainMod .. " + A",      spawn("yutu-ai here --window"))
hl.bind(mainMod .. " + G",      spawn("sh -c 'moonmirror game status | grep -q ON && moonmirror game off || moonmirror game on'"))
-- Close the window in use: Super + Q, or the familiar Alt + F4. Without a keyboard: right-click the app in the
-- dock and choose Close (the dock shows this once as a notification, and the app grid says it at the bottom).
hl.bind(mainMod .. " + Q",      hl.dsp.window.close(), { description = "Close the window" })
hl.bind("ALT + F4",             hl.dsp.window.close(), { description = "Close the window" })
hl.bind(mainMod .. " + F",      hl.dsp.window.fullscreen({ action = "toggle" }))
hl.bind(mainMod .. " + V",      hl.dsp.window.float({ action = "toggle" }))
-- Every window side by side, or every window floating (Moon Mirror's window style; Appearance > Windows).
hl.bind(mainMod .. " + SHIFT + V", spawn("moonmirror windows toggle"), { description = "All windows floating or side by side" })
hl.bind(mainMod .. " + J",      hl.dsp.layout("togglesplit"))
-- Leave the session (hyprshutdown closes apps politely if it is installed).
hl.bind(mainMod .. " + SHIFT + E", spawn("command -v hyprshutdown >/dev/null 2>&1 && hyprshutdown || hyprctl dispatch 'hl.dsp.exit()'"))

-- Focus with SUPER + arrows
hl.bind(mainMod .. " + left",  hl.dsp.focus({ direction = "left" }))
hl.bind(mainMod .. " + right", hl.dsp.focus({ direction = "right" }))
hl.bind(mainMod .. " + up",    hl.dsp.focus({ direction = "up" }))
hl.bind(mainMod .. " + down",  hl.dsp.focus({ direction = "down" }))

-- Workspaces 1-9. The bar shows them as moon phases (see waybar/config.jsonc):
-- 1 New Moon, 2 Crescent, 3 First Quarter, 4 Waxing Gibbous, 5 Full Moon,
-- 6 Waning Gibbous, 7 Last Quarter, 8 Old Crescent, 9 Mid-Autumn.
for i = 1, 9 do
    hl.bind(mainMod .. " + " .. i,         hl.dsp.focus({ workspace = i }))
    hl.bind(mainMod .. " + SHIFT + " .. i, hl.dsp.window.move({ workspace = i }))
end

-- The bar keeps all nine phases in view itself (waybar "persistent-workspaces" for the moons and tea
-- labels; Moon Mirror leaves it out for dots and numbers, which show only the workspaces in use).
-- A window manager persistent rule here made every bar style show all nine (seen in the VM, build #9).

hl.bind(mainMod .. " + mouse_down", hl.dsp.focus({ workspace = "e+1" }))
hl.bind(mainMod .. " + mouse_up",   hl.dsp.focus({ workspace = "e-1" }))

hl.bind(mainMod .. " + mouse:272", hl.dsp.window.drag(),   { mouse = true })
hl.bind(mainMod .. " + mouse:273", hl.dsp.window.resize(), { mouse = true })

-- Askaroo: a global shortcut his app registers through the desktop portal (id "show").
-- SUPER + M is kept free for his second one, "listen": it comes back here once he has a speech recognizer. Until
-- then the key would only lead to a refusal.
hl.bind("CTRL + ALT + B",      hl.dsp.global("org.yutu.Askaroo:show"))

-- Media and brightness keys
hl.bind("XF86AudioRaiseVolume", spawn("wpctl set-volume -l 1 @DEFAULT_AUDIO_SINK@ 5%+"), { locked = true, repeating = true })
hl.bind("XF86AudioLowerVolume", spawn("wpctl set-volume @DEFAULT_AUDIO_SINK@ 5%-"),      { locked = true, repeating = true })
hl.bind("XF86AudioMute",        spawn("wpctl set-mute @DEFAULT_AUDIO_SINK@ toggle"),     { locked = true })
hl.bind("XF86AudioMicMute",     spawn("wpctl set-mute @DEFAULT_AUDIO_SOURCE@ toggle"),   { locked = true })
hl.bind("XF86MonBrightnessUp",  spawn("brightnessctl -e4 -n2 set 5%+"),                  { locked = true, repeating = true })
hl.bind("XF86MonBrightnessDown",spawn("brightnessctl -e4 -n2 set 5%-"),                  { locked = true, repeating = true })

--------------------------------
---- WINDOWS AND WORKSPACES ----
--------------------------------

hl.window_rule({
    name  = "suppress-maximize-events",
    match = { class = ".*" },
    suppress_event = "maximize",
})

hl.window_rule({
    -- Fix some dragging issues with XWayland
    name  = "fix-xwayland-drags",
    match = {
        class      = "^$",
        title      = "^$",
        xwayland   = true,
        float      = true,
        fullscreen = false,
        pin        = false,
    },
    no_focus = true,
})

hl.window_rule({
    -- The game store client's small pop-ups (friends list, settings) float instead of tiling.
    name  = "store-popups-float",
    match = { class = "^steam$", title = "^(Friends List|Steam Settings)$" },
    float = true,
})

-- Yutu's own settings and set-up windows float, centred, at a size that fits their pages. Tiled into half
-- the screen, Moon Mirror's heading and look cards were cut off (build #12 click test, picture 43).
-- Sizes use the wiki's monitor expressions (monitor-local, no spaces inside a value; there is no min()).
-- They must fit between the top bar and the dock, not just on the screen: at 85 % of the height Game Stores
-- (680 px on the 1280 x 800 test VM) was taller than the free space and its title and close X slid under
-- the bar (build #13 click test, picture 15). The bar takes 48 px at the top and the dock about 92 px at the
-- bottom, plus the 14 px outer gap on each side: 168 px in all. So no window is taller than the screen less
-- 200 px (600 px on 1280 x 800, 880 px on the 1920 x 1080 laptop), which leaves room for a slightly bigger bar
-- or dock. `center` puts the window in the middle of the free space between the bar and the dock (the
-- welcome window sat at the middle of that space in build #13, picture 03), so it stays below the bar and
-- above the dock. The width keeps clear of a dock moved to the side too.
-- Anchored to the main app id only: Moon Mirror's desk, privacy and pointer surfaces have their own ids.
hl.window_rule({
    name   = "yutu-moonmirror-float",
    match  = { class = "^org\\.yutu\\.MoonMirror$" },
    float  = true,
    size   = { "monitor_w*0.8", "monitor_h-200" },
    center = true,
})

-- Game Stores is one narrow column (its content is 520 px wide and scrolls): a card in the middle, not a
-- full-screen tile with empty sides. Half the screen plus 200 px: 600 px tall on 1280 x 800, 740 px on
-- 1920 x 1080, never taller than the free space between the bar and the dock.
hl.window_rule({
    name   = "yutu-gamestores-float",
    match  = { class = "^org\\.yutu\\.GameStores$" },
    float  = true,
    size   = { 640, "monitor_h*0.5+200" },
    center = true,
})

-- AI Code's windows, the set-up window and the assistant's own, get room so that long texts do not scroll off; same
-- "between the bar and the dock" height as the other Yutu windows.
hl.window_rule({
    name   = "yutu-aicode-float",
    match  = { class = "^org\\.yutu\\.AiCode$" },
    float  = true,
    size   = { "monitor_w*0.6", "monitor_h-200" },
    center = true,
})

----------------------------------
---- ASKAROO (desktop helper) ----
----------------------------------
-- His surfaces are layer-shell surfaces; the namespaces below are the contract with the app
-- (docs/ASKAROO-LINUX-DESIGN.md, section 8). Anchored patterns, so "askaroo" does not also
-- match "askaroo-bubble".

-- Glass look behind the speech bubble and the pop-up cards. Not the menu: its panel is drawn solid, so a blur
-- under it would only cost GPU time on every frame while it is open (the same lesson as the quick panel).
hl.layer_rule({
    name         = "askaroo-glass",
    match        = { namespace = "^askaroo-(bubble|pop)$" },
    blur         = true,
    ignore_alpha = 0.2,
})

-- He animates himself: no compositor fade or slide on him, his effects, frames, tools or the game. Nor on the
-- menu's clear catcher (over the whole screen, bar included, only while the menu is open; it keeps the bar's
-- hover label off the menu): there is nothing in it to fade.
-- The menu itself goes on the overlay layer, made after him, so it is drawn above him (build #16, picture 42).
-- No open animation on it either: every layer's open animation also fades it in, and while a solid panel fades
-- the desktop shows through it (see-through panels are hard to read; quick panel, build #13).
hl.layer_rule({
    name    = "askaroo-no-anim",
    match   = { namespace = "^askaroo(-(fx|frame|tool|game|menu|menu-catcher))?$" },
    no_anim = true,
})

-- His normal windows (calendar, welcome, What's New, contact, About, studio, game...) float, centred in the free
-- space between the bar and the dock, at the size the app asks for (the welcome is 560 x 480).
-- Float, size and center are read once, when a window first appears; the window manager does not put a window back
-- to floating later. So a window that goes tiled after it opened was tiled on purpose by a dispatch, not by
-- a rule here (build #13: the welcome turned into a full-size tile the moment Game Stores opened).
hl.window_rule({
    name   = "askaroo-windows-float",
    match  = { class = "^org\\.yutu\\.[Aa]skaroo\\..*$" },  -- game, camera and marker use a lower-case id
    float  = true,
    center = true,
})

-- His two big editors ask for more than a small screen has (Create 1100 x 700, the picture marker up to
-- 1400 x 940): they get the same size as Moon Mirror, so their title and buttons stay between the bar and
-- the dock. Only the size here; float and centre come from the rule above.
hl.window_rule({
    name  = "askaroo-big-windows-size",
    match = { class = "^org\\.yutu\\.(Askaroo\\.Create|askaroo\\.Marker)$" },
    size  = { "monitor_w*0.8", "monitor_h-200" },
})

-----------------------------------
---- THE DOCK AND THE APP GRID ----
-----------------------------------
-- yutu-dock (system/usr/local/lib/yutu-dock). The dock's shelf is solid, so nothing is blurred behind it; it has
-- a calm rise when it appears. The grid covers the screen with a solid ink background and fades in and out.
hl.layer_rule({
    name      = "yutu-dock-rise",
    match     = { namespace = "^yutu-dock$" },
    animation = "slide bottom",
})
hl.layer_rule({
    name      = "yutu-grid-fade",
    match     = { namespace = "^yutu-grid$" },
    animation = "fade",
})

-----------------------
---- YUTU ADD-ONS ----
-----------------------
-- Each add-on is its own file; deleting one turns that feature off and the defaults above stay.
-- They load after the key binds above, because yutu-quick.lua replaces some of them (volume, brightness,
-- SUPER + S). Their keys: SUPER + L lock (and the lid), SUPER + S quick settings, Caps Lock pop-up,
-- Print / SHIFT + Print / SUPER + SHIFT + S / ALT + Print screenshots, SUPER + Space English/Pinyin,
-- SUPER + H game menu, SUPER + SHIFT + H switch between game menu and desktop.
-- Moon Mirror's look adds SUPER + Escape (privacy screen) when that is switched on.
pcall(dofile, os.getenv("HOME") .. "/.config/hypr/yutu-lock.lua")
pcall(dofile, os.getenv("HOME") .. "/.config/hypr/yutu-quick.lua")
pcall(dofile, os.getenv("HOME") .. "/.config/hypr/yutu-shot.lua")
pcall(dofile, os.getenv("HOME") .. "/.config/hypr/yutu-input.lua")
pcall(dofile, os.getenv("HOME") .. "/.config/hypr/yutu-terrace.lua")
pcall(dofile, os.getenv("HOME") .. "/.config/hypr/yutu-talk.lua")

--------------------------
---- MOON MIRROR LOOK ----
--------------------------
-- The look chosen in Moon Mirror (colours, borders, blur, animations, game mode). Loaded last so it wins
-- over the defaults above. Missing file (Moon Mirror never run) = the defaults above stay.
pcall(dofile, os.getenv("HOME") .. "/.config/hypr/yutu-look.lua")
