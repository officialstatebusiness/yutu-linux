-- Yutu OS - the game menu (desktop/moon-terrace, the yutu-terrace app).
-- Loaded by hyprland.lua with pcall(dofile, ...); deleting this file takes the menu's keys out of the session.
--
-- The window manager handles keys before any window does, so both keys work while the menu covers the screen and
-- holds the keyboard. SUPER + SHIFT + H also works when the menu does not answer: `moonmirror home` then stops its
-- service and brings the desktop up.
--
-- SUPER + H says so when the menu is not installed. It is an if, not a || : in game-menu mode with nothing behind the
-- menu, toggle refuses to hide it (exit code 1), and that stays silent.

hl.bind("SUPER + H",         hl.dsp.exec_cmd("if command -v yutu-terrace >/dev/null; then yutu-terrace toggle; else notify-send -a 'Game menu' 'The game menu is not installed.'; fi"), { description = "Game menu" })
hl.bind("SUPER + SHIFT + H", hl.dsp.exec_cmd("moonmirror home toggle"), { description = "Switch between game menu and desktop" })

-- The menu's surface covers the whole screen and is solid from its first frame: no open or close animation (every
-- layer's open animation also fades it in, and the desktop would show through meanwhile) and no blur, which would
-- only cost GPU time under a solid surface.
hl.layer_rule({
    name    = "yutu-terrace-solid",
    match   = { namespace = "^yutu-terrace$" },
    no_anim = true,
})
