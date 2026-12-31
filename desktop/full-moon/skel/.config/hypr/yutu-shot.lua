-- Yutu OS - screenshot shortcuts (tea/bin/yutu-shot).
-- Loaded by hyprland.lua with pcall(dofile, ...); deleting this file removes the shortcuts.
-- Pictures go to Pictures/Screenshots and to the clipboard.
--
-- The window manager matches binds on the key without modifiers applied (keybinds/Manager.cpp,
-- m_xkbTranslationState), so ALT + Print is seen as "Print" with ALT held, not as Sys_Req.

hl.bind("Print",             hl.dsp.exec_cmd("yutu-shot screen"), { description = "Screenshot of the screen" })
hl.bind("SHIFT + Print",     hl.dsp.exec_cmd("yutu-shot area"),   { description = "Screenshot of an area" })
hl.bind("SUPER + SHIFT + S", hl.dsp.exec_cmd("yutu-shot area"),   { description = "Screenshot of an area" })
hl.bind("ALT + Print",       hl.dsp.exec_cmd("yutu-shot window"), { description = "Screenshot of the window" })

-- The area chooser (slurp, layer namespace "selection") appears and goes at once: with the normal
-- layer fade its last frames could still be on screen when grim captures.
hl.layer_rule({
    name    = "yutu-shot-chooser",
    match   = { namespace = "^selection$" },
    no_anim = true,
})
