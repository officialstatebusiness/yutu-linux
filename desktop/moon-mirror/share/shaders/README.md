# Moon Mirror shader wallpapers

Original GLSL written for Yutu. Moon Mirror puts this header in front of each file, so a shader file has
only its own functions and `void main()`:

    uniform float u_time;   // seconds, times the look's wallpaper.speed
    uniform vec2  u_res;    // size in pixels of what is being drawn (smaller than the screen for the
                            // moving frames of a costly shader, see below)
    uniform vec3  u_bg, u_c1, u_c2, u_c3;   // the look's background and three accent colours
    uniform vec3  u_view;   // where the viewer's eyes are (see below)
    uniform float u_track;  // 1.0 = u_view is live from the camera, 0.0 = not tracking
    out vec4 o;             // the pixel colour

Your own shader: set `wallpaper.kind = shader` and `wallpaper.shader_file` to a .frag file in this form.
Frames are capped at `wallpaper.fps` (default 30) and stop completely in game mode and while windows
cover the screen. Wallpapers are still by default: one frame at `u_time = 8`, nothing more, until
`wallpaper.animate` is switched on.

## Wallpapers that look at you: `u_view` and `u_track`

- `u_view` is the viewer's eye position relative to the screen centre, in units of the screen HEIGHT:
  x right, y up, z out of the screen toward the viewer (always > 0). When unknown it is `(0, 0, 2.2)`.
- `u_track` is `0.0` when there is no live tracking. The shader must then show its best still,
  straight-on pose (treat the eye as `(0, 0, 2.2)` whatever `u_view` holds). `1.0` = live.
- The values come from `moonmirror-gaze.service` (gaze.py) over `$XDG_RUNTIME_DIR/yutu-gaze.sock`, only
  while the owner switched "Track where I sit" on. The desk redraws only when a new position arrives (at
  most 20 times a second, bursts merged into one), so a still viewer costs nothing.
- A shader counts as a tracking wallpaper when its code (not a comment) reads `u_view` or `u_track`; then
  the camera switch can start the tracker. An own `.frag` works the same way.

## Switches the desk may set

The desk only defines these when the file has the matching `#ifndef NAME` guard (so it never clashes with a
shader's own `#define`):

| Switch | Set to | When |
|---|---|---|
| `QUALITY` | `0` | The moving frames (viewer moving, or `wallpaper.animate` on) of a costly shader. A file with this guard counts as costly: its moving frames are also drawn at `wallpaper.live_scale` of the screen size (default 0.5) and stretched, capped at 20 a second; 0.3 s after the last move one sharp full-size frame at the file's own default quality is drawn. |
| `GLOW_STYLE` | `0`-`3` | Always, from `wallpaper.glow_style` (still, spin, breathe, chase). |

## The tracking wallpapers

| File | What | Cost (measured in a browser on the development computer; laptop estimate 2-4x) |
|---|---|---|
| `gaze-dragon.frag` | A Chinese dragon coiled round a flaming pearl behind a lacquer window frame; the head and eyes turn to the viewer | QUALITY 1: 14 ms at 1600x1000, 16 ms at 1080p, 33 ms at 2560x1600; QUALITY 0 at half size about 3.5-5 ms |
| `gaze-lion.frag` | A guardian lion head carved into stone as a hollow mould, so it seems to turn and follow you | QUALITY 1: 5.4 ms at 1600x1000, 6.6 ms at 1080p, 13 ms at 2560x1600 |
| `glow-field.frag` | The screen as a lit glass box: a neon frame on the glass and three deeper frames like a corridor of light | About 200 ALU operations a pixel, no loops; estimated under 1 ms a frame (not measured) |
