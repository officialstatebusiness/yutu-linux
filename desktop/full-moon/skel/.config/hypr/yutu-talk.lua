-- Yutu OS - Talk to type (tea/bin/yutu-talk). Loaded by hyprland.lua with pcall(dofile, ...); deleting this file
-- removes the key. Hold SUPER + T, talk, let go. Nothing happens until Talk to type is switched on (yutu-talk on).
hl.bind("SUPER + T", hl.dsp.exec_cmd("yutu-talk start"), { description = "Talk to type: hold and talk" })
hl.bind("SUPER + T", hl.dsp.exec_cmd("yutu-talk stop"),  { release = true, description = "Talk to type: let go to type" })
