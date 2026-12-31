-- Yutu OS - lock screen and idle add-on for the Full Moon session (window manager 0.57 Lua).
-- Loaded by hyprland.lua with pcall(dofile, ...), so a missing file or an error here never stops
-- the desktop. Settings live in hypridle.conf (timings) and hyprlock.conf (the lock screen).
--
-- What it adds:
--   * starts hypridle once per session (dim 4 min, lock 5, screen off 6, sleep on battery 15)
--   * SUPER + L locks; closing the lid locks (also when the lid does not suspend, e.g. docked)
--   * idle inhibit while any window is fullscreen and while a game window is focused, so videos and
--     controller-only games never dim, lock or sleep
--   * a crashed lock screen can be started again instead of leaving a dead red screen
--
-- Locking always goes through `yutu-idle lock`: with hypridle running that is `loginctl lock-session`
-- (the same path as suspend and other apps), otherwise hyprlock directly.
-- Cost: one hypridle process sleeping on events (see hypridle.conf); the binds and rules cost nothing
-- until used.

-- logind's locked hint is cleared first, for when hypridle is started again by hand with this same
-- line after it died while the screen was locked (see hypridle.conf, on-lock and on-unlock hooks): if
-- the session is locked now, hypridle is told at once and sets it again. At a fresh login the hint is
-- off already (systemd 262 src/login/logind-session.c session_new). After a crash, start-hyprland
-- restarts the window manager in safe mode with its recovery config instead of this file (hyprland 0.57.2
-- start/src/main.cpp lines 113-116, src/config/supplementary/jeremy/Jeremy.cpp lines 26-27), so this
-- line does not run then.
hl.on("hyprland.start", function()
    hl.exec_cmd("yutu-idle locked-hint off; command -v hypridle >/dev/null && hypridle")
end)

local lock = "yutu-idle lock"

hl.bind("SUPER + L", hl.dsp.exec_cmd(lock), { description = "Lock the screen" })

-- Lid switch: the ACPI lid is usually the switch device "Lid Switch" (not yet checked on the laptop:
-- run `hyprctl devices` there and fix the name if it differs). systemd-logind still suspends on
-- lid close by default; hypridle's before_sleep_cmd locks first, and this bind covers the cases
-- where logind does not suspend (docked, or HandleLidSwitch=ignore). yutu-idle never starts a
-- second lock screen.
hl.bind("switch:on:Lid Switch", hl.dsp.exec_cmd(lock), { locked = true })

-- Idle inhibit (window manager rule idle_inhibit = none|always|focus|fullscreen).
hl.window_rule({
    name         = "yutu-idle-fullscreen",
    match        = { class = ".*" },
    idle_inhibit = "fullscreen",
})

-- Same classes as Moon Mirror's default performance.game_classes (desktop/moon-mirror look.py).
hl.window_rule({
    name         = "yutu-idle-games",
    match        = { class = "^(steam_app_\\d+|gamescope|.*\\.exe)$" },
    idle_inhibit = "focus",
})

hl.config({
    misc = {
        -- If hyprlock ever crashes, the session stays locked (safe) and a new hyprlock may take
        -- over: from a text console run `hyprctl --instance 0 dispatch 'hl.dsp.exec_cmd("hyprlock")'`.
        allow_session_lock_restore = true,
    },
})
