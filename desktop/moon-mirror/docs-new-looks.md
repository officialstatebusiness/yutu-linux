# New looks: Chinese looks and a better default (notes for the integrator)

> 31 Dec 2026: the default look is now "Yuehua 月华" (white, light blue, soft ambient glow; `share/presets/yuehua.json`).
> "Chihe 赤核" (black and red electric) and every older look are unchanged and can still be picked.

Written 15 Dec 2026. Only new files were added; no existing file was changed.

## What was added

| File | What it is |
|---|---|
| `share/shaders/shanshui-mist.frag` | Ink mountains in four rows, paler with distance, mist drifting between them, a pale sun and a small carved seal stamp. |
| `share/shaders/plum-fall.frag` | Ink plum branch from the top-left with five-petal blossoms; petals drift down on a slow breeze. |
| `share/shaders/koi-pond.frag` | Four koi with their shadows, rings from falling drops, light patterns on the pond floor, three lily pads. |
| `share/shaders/neon-rain.frag` | Neon city rain: a fogged, rainy window onto tall vertical neon signs. The marks are random stroke shapes in square "two-halves" cells. They look like glyphs but are not writing. Drops act as lenses and show the signs sharper. The wet street reflects them. |
| `share/wallpapers/lacquer-lattice.svg` | Red lacquer wall, round moon gate filled with a gold window lattice, gold key-pattern bands, seal stamp. Still picture. |
| `share/wallpapers/celadon-crackle.svg` | Celadon glaze with a two-size crackle network (Voronoi cells), soft sheen, seal stamp. Still picture. |
| `share/presets/shanshui.json` | **Shanshui 山水**: light rice-paper look on the shanshui-mist shader (15 fps), tea workspace labels, brush-script title. |
| `share/presets/meihua.json` | **Meihua 梅花**: plum-blossom look on plum-fall (24 fps), plum-red and gold borders. |
| `share/presets/jinli.json` | **Jinli 锦鲤**: dark pond look on koi-pond (24 fps), bottom pill bar, koi-orange borders. |
| `share/presets/yeyu.json` | **Yeyu 夜雨** ("night rain"): neon city rain on neon-rain (30 fps). Jade, rose and amber neon (its own palette), spinning border, blur, islands bar with CPU/RAM/GPU. |
| `share/presets/qiqi.json` | **Qiqi 漆器** ("lacquerware"): lacquer red and gold, crisp corners, no blur. Still picture `lacquer-lattice.png` (made from the SVG by os/build.sh; zero cost). |
| `share/presets/qingci.json` | **Qingci 青瓷** ("celadon"): celadon green, round squircle corners, seal-red third accent. Still picture `celadon-crackle.png` (made from the SVG by os/build.sh). |
| `tests/test_new_looks.py` | 12 tests (see below). |

Every preset uses only keys that are already in `look.py` SCHEMA. Each one loads with **no notes** (nothing is dropped or replaced) and renders in both normal and game mode. Nothing in the new files mentions lanterns, brands, games or films.

## What the integrator must wire

1. **Shader picker list**: add the four names to `look.SHADERS` in `lib/moonmirror/look.py`:
   `"shanshui-mist", "plum-fall", "koi-pond", "neon-rain"`.
   The presets work without this, because `desk.shader_source()` loads any `share/shaders/<name>.frag`. The settings window and `test_shader_names_exist` read the tuple, though.
2. **New look keys**: none.
3. **New render.py calls**: none.
4. **DROPPABLE**: no additions. All four shaders are covered by the existing `animated_wallpaper` drop, and the test checks that game mode pauses them.
5. **os/build.sh**: the shaders and presets are already staged by the existing lines for `share/shaders` and `share/presets`. For the two still wallpapers, add a rasterise-and-stage step. hyprpaper is the zero-process path, and `look.ASSET_EXT` does not accept `.svg`, so they must become PNG:
   ```
   mkdir -p "$AIROOT/usr/local/share/moonmirror/wallpapers"
   for s in "$MM"/share/wallpapers/*.svg; do
       rsvg-convert -w 3840 -h 2160 "$s" -o "$AIROOT/usr/local/share/moonmirror/wallpapers/$(basename "${s%.svg}").png"
   done
   ```
   (`rsvg-convert` is in `librsvg`, extra, LGPL-2.1-or-later, needed on the build host only. Also record the files in `$NEW_FILES` the way the README copy does.)
   Done (Dec 2026): os/build.sh renders the PNGs and the two looks now use them:
   - qiqi.json: `{"kind": "image", "file": "/usr/local/share/moonmirror/wallpapers/lacquer-lattice.png", "fit": "cover"}`
   - qingci.json: `{"kind": "image", "file": "/usr/local/share/moonmirror/wallpapers/celadon-crackle.png", "fit": "cover"}`

   On a system installed without the ISO the PNGs are missing; hyprpaper then shows only the background colour.
6. **Fonts**: the titles in Shanshui, Qiqi and Qingci use **Ma Shan Zheng**, and Meihua uses **Zhi Mang Xing**. They are not in the Arch repos, but they are already in the repo under `branding/fonts/` (OFL 1.1, with OFL.txt). Stage them to `/usr/share/fonts/yutu/<family>/`, as `branding/README.md` suggests, with their licence files. If they are missing, Waybar falls back to Noto Serif CJK SC (render.py's title CSS already lists it), so nothing breaks.

## Expected cost

| Effect | Cost when off | Cost when on |
|---|---|---|
| Any of the 4 shaders | nothing: no desk process unless `wallpaper.kind = shader` | One full-screen pass at the look's fps cap (15 to 30). Measured in WebGL2 at 1920x1080 on the build computer's GPU: shanshui-mist 0.4-0.8 ms, plum-fall 0.14-0.33 ms, koi-pond 0.18-0.25 ms, neon-rain 0.14-0.3 ms per frame. Expect 2-4x on older integrated graphics. Paused in game mode and while windows cover the screen (existing desk.py behaviour). |
| Qiqi / Qingci (still PNG) | — | zero processes: hyprpaper shows a still picture |

No shader uses textures, while-loops or loops longer than 9 steps, and none adds a process, a poll or a daemon.

## Tests run (on the build computer)

- `python3 -m unittest discover -s tests`: **109 tests OK, 1 skipped** (the luac test; there is no luac here). This includes other builders' new test files, so the count is higher than the original 37.
- `python3 -m unittest tests.test_new_looks`: **12/12 OK**. These check that:
  - every new preset validates with no notes, has a Chinese name, uses only known keys, renders in normal and game mode, and pauses its shader in game mode;
  - every shader exists, has `void main()`, writes `o`, has no `#version` or `uniform` of its own, uses only the six uniforms, writes down its cost, avoids GLSL reserved words, uses only small constant loops, and has ordered smoothstep edges;
  - the SVGs parse, are 3840x2160, and have no text, images, scripts or outside links;
  - no lanterns.
- **Shader compile and look check**: all four compiled and drew correctly as **GLSL ES 3.00** (the `#version 300 es` header from desk.py, pasted exactly) in a WebGL2 page in the in-app browser. I looked at each image and tuned them (petal density, sign blur, mountain texture).
- **Not checked**: the desktop `#version 330 core` path (no GL 3.3 compiler here, though the code uses nothing outside the common subset), real Yutu hardware or the VM, hyprpaper showing the PNGs, and how the fonts look in Waybar.

Side note on files I did not touch (not fixed, because they are not my files):
- `karst-aurora.frag` uses `pow(x, 2.0)` with a negative x, which GLSL leaves undefined.
- `moon-tide.frag` uses `smoothstep(0.17, 0.15, d)` with the edges reversed, which is also undefined in the spec.

Both usually work in practice, but `x*x` and `1.0 - smoothstep(0.15, 0.17, d)` are the safe forms.

## Proposed nicer DEFAULT look

This keeps the zero-cost still wallpaper and the moon theme, but is a little more Chinese, calmer and more even. As key changes against the current SCHEMA defaults (all values already valid):

```json
{
  "bar":     {"style": "floating", "height": 32, "opacity": 0.9, "font_size": 13,
              "center": ["clock", "moonphase"], "workspace_style": "tea"},
  "windows": {"gaps_in": 6, "gaps_out": 12, "rounding": 10, "rounding_power": 2.5,
              "border_size": 2, "shadow_range": 14, "blur_size": 5, "blur_passes": 2},
  "animations": {"style": "calm", "speed": 1.1},
  "icons":   {"theme": "Papirus-Dark"},
  "fonts":   {"ui": "Noto Sans", "mono": "Sarasa Mono SC", "title": "Ma Shan Zheng", "size": 11}
}
```

Only set `icons.theme = Papirus-Dark` once `papirus-icon-theme` is installed. Otherwise icons fall back to hicolor and look patchy.

### Packages (official Arch repos only, checked on archlinux.org on 15 Dec 2026)

| Package | Repo | Licence | Why | Status |
|---|---|---|---|---|
| `noto-fonts-cjk` | extra | OFL-1.1 | Sans and serif CJK: Simplified and Traditional Chinese, Japanese, Korean | already in packages.x86_64 |
| `ttf-sarasa-gothic` | extra | OFL-1.1 | CJK monospace terminal font (Sarasa Mono SC) | already listed |
| `noto-fonts`, `noto-fonts-emoji` | extra | OFL-1.1 | Latin and the moon emoji on workspace labels | already listed |
| `papirus-icon-theme` | extra | GPL-3.0 | A complete, clean icon theme (Papirus-Dark / Papirus-Light) | **add** |
| `adw-gtk-theme` | extra | LGPL-2.1-only | Makes GTK3 apps match GTK4/libadwaita apps (theme `adw-gtk3-dark`) | **add**; it needs a GTK theme key or a render.py line, which belongs to the integrator |
| `ttf-nerd-fonts-symbols` | extra | MIT | Symbol icons for bar items (battery, network and so on) without a patched font | **add** (optional) |
| `librsvg` | extra | LGPL-2.1-or-later | `rsvg-convert` for the wallpaper build step | build host |

Not in the official repos, so not proposed: LXGW WenKai (only in the AUR). Ma Shan Zheng and Zhi Mang Xing are bundled from `branding/fonts` instead.

## fx_suggestions (for the builders doing screen effects, bar styles and workspace labels)

These are ideas only. None of them needs a key today.
- **Screen effects** (Hyprland screen shader; check the 0.57 option name against the wiki before writing it):
  - "rice paper": a static paper grain multiply of about 3%, using the same `h21` hash as these shaders;
  - "ink vignette": darken the corners towards `u_c1`.

  Both are a single cheap pass, but a screen shader runs on every frame the compositor draws, so it belongs in DROPPABLE.
- **Bar styles**:
  - *lattice*: a thin gold double border with square corner notches, and a `border-image`-free CSS of two inset box-shadows;
  - *scroll*: rounded "rolled" ends on the left and right modules in a darker surface colour;
  - *pagoda*: a slightly wider centre island with an upturned-eave look from a bottom border plus border-radius on the outer corners only.

  Waybar 0.16 GTK CSS has no clip-path, so keep to borders, radii and box-shadows.
- **Workspace label sets** to add beside moons, numbers, dots and tea:
  - `numerals` 一 二 三 四 五 六 七 八 九;
  - `seasons` 春 夏 秋 冬 (then 晴 雨 雪 风 月);
  - `elements` 金 木 水 火 土.

  All of these are in Noto Sans CJK.
- **Seal stamp widget**: a small red seal in a corner. Draw it in code like the `seal()` function in shanshui-mist.frag. It could carry the user's own characters, rendered with a font, never fetched from anywhere.
