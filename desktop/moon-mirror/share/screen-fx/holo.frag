// Hologram foil: the whole screen looks like a holographic card. Original code written for Yutu.
// Everything is drawn in code from the pixel position and the viewer's eye position `view` (screen-height units
// from the screen centre: x right, y up, z out of the glass towards the viewer; still default 0, 0, 2.2):
//   1. thin film: a clear film of varying thickness reflects red, green and blue light with different phase,
//      so the colour depends on the thickness at that spot and on the angle the eye sees it from;
//   2. diffraction: a fine grating sends each colour off at its own angle, so soft rainbow bands lie across
//      the screen and slide when the eye moves sideways; faint grating lines show only on bright flat areas;
//   3. glint: a soft glow where a light above the screen would reflect into the eye;
//   4. depth: the foil lies a little behind the glass, so it shifts against the picture when the eye moves.
// Text stays readable: on lit pixels the foil is a tint MULTIPLIED in, almost luma-neutral (hue shift, not a
// brightness change), so dark text on a light page stays dark; the only brightness added is a faint coloured
// floor on dark areas (about +0.025 luma at full strength, at most +0.05, +0.11 at the outer border) and a
// soft glint (at most +0.08), so light text on a dark page stays light-on-dark. Measured in a WebGL2 test page
// (WCAG ratio, worst 40 px tile, re-measured 16 Dec 2026 after the pastel change): dark text on a light page
// 15.1 -> 13.2 / 11.1 / 8.8 at strength 0.3 / 0.6 / 1.0; light terminal text 14.2 -> 13.7 / 13.1 / 12.2; dim
// grey comment text 6.1 -> 6.1 / 6.0 / 5.9; black on white 21 -> 19.9 / 19.0 / 17.7.
// `t` is 0.0 when motion is off: the foil is then one still picture and costs nothing while the screen is idle.
// Cost: 2 value noises (8 integer hashes), 7 cosines, 1 pow, 2 normalize, 1 sqrt, no texture reads, no
// loops: about 170 ALU operations per pixel (estimate: ~0.5-1 ms for a full 2560x1600 repaint on the laptop's
// integrated GPU; not measured on it).

vec3 yfx_film(float opd) {
    // Colour a thin film reflects for an optical path difference `opd` in micrometres (light of 650, 532 and
    // 450 nm). Bright where the two reflected waves meet in phase.
    return 0.5 + 0.5 * cos(6.2831853 * opd / vec3(0.650, 0.532, 0.450));
}

vec3 yfx_holo(vec3 c, vec2 uv, vec2 size, float s, float t, vec3 view) {
    vec3 p = vec3((uv.x - 0.5) * (size.x / size.y), uv.y - 0.5, 0.0);   // this pixel, screen heights
    vec3 eye = normalize(view - p);                                        // from the pixel to the eye
    // 4. depth: the foil sits 0.05 screen heights behind the glass (parallax), and drifts slowly with motion.
    vec2 f = p.xy - eye.xy / max(eye.z, 0.25) * 0.05 + vec2(0.013, 0.005) * t;

    // 1. thin film, refractive index 1.45: path difference 2 n d cos(refracted angle).
    float thick = 0.30 + 0.55 * yfx_noise(f * 2.4 + 7.0) + 0.20 * yfx_noise(f * 8.0 - 3.0);
    float sinr = length(eye.xy) / 1.45;
    vec3 film = yfx_film(2.9 * thick * sqrt(max(1.0 - sinr * sinr, 0.0)));

    // 2. diffraction along a grating tilted 30 degrees: the colour sent to the eye depends on the eye's angle
    // along the grating, plus a slow change across the screen; the bands slide with the eye and with motion.
    vec2 g = vec2(0.866, 0.5);
    vec3 bands = yfx_film(1.1 + 2.4 * dot(eye.xy, g) + 1.5 * dot(f, g) + 0.04 * t);
    vec3 sheen = mix(film, bands, 0.72);       // mostly straight rainbow bands (foil), less marbling
    float sl = yfx_luma(sheen);

    // 3. glint: light up and to the left, in front of the screen; its mirror image seen from the eye.
    vec3 light = normalize(vec3(-0.5, 0.7, 1.8) - p);
    float glint = pow(max(dot(vec3(-light.xy, light.z), eye), 0.0), 6.0);

    // grating lines: 1 pixel wide, every 5 pixels, across the bands.
    float lines = 0.5 + 0.5 * cos(6.2831853 * dot(uv * size, vec2(0.5, -0.866)) / 5.0);
    lines *= lines;
    lines *= lines;

    float lum = yfx_luma(c);
    float bright = smoothstep(0.30, 0.85, lum);                  // page backgrounds, light surfaces
    vec2 q = abs(uv - 0.5) * 2.0;
    float rim = smoothstep(0.80, 1.0, max(q.x, q.y));             // the outer border of the screen

    // Lit pixels: luma-neutral hue tint (sheen minus its own luma) and a very small brightness wobble.
    float k = s * (0.35 + 0.12 * bright + 0.25 * rim + 0.35 * glint);   // light pages stay pastel, not neon
    vec3 tint = 1.0 + (sheen - sl) * k + (sl - 0.5) * (0.10 * s) - lines * bright * (0.035 * s);
    vec3 outc = c * tint;
    // Dark pixels: a faint coloured floor so the foil also shows on a dark desktop, stronger at the border.
    outc += sheen * (s * (1.0 - bright) * (0.05 + 0.06 * rim));
    // Glint: a soft white-blue glow tinted by the foil.
    outc += mix(vec3(0.85, 0.92, 1.0), sheen, 0.4) * (glint * s * 0.08 * (1.0 - bright));
    return outc;
}
