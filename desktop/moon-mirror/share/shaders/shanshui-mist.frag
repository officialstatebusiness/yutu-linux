// Shanshui Mist: four rows of ink mountains, paler with distance, mist drifting between them, a pale sun
// and a small seal stamp in the corner. Original Yutu art drawn in code.
// Colours: paper = u_bg, ink = u_c1, mist tint = u_c2, sun and seal = u_c3.
// Cost: ~26 value-noise lookups, no texture reads, fixed 4-step loop. Measured 0.4-0.8 ms a frame at
// 1920x1080 in WebGL2 on the build computer's GPU (Dec 2026); expect 2-4x that on older integrated graphics.
// The heaviest of the new shaders, so the Shanshui look caps it at 15 fps (the mist moves slowly).
// Stopped in game mode and when windows cover the screen. Not yet measured on Yutu hardware.

float h21(vec2 p) {
    p = fract(p * vec2(123.34, 456.21));
    p += dot(p, p + 45.32);
    return fract(p.x * p.y);
}

float vnoise(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    float a = h21(i);
    float b = h21(i + vec2(1.0, 0.0));
    float c = h21(i + vec2(0.0, 1.0));
    float d = h21(i + vec2(1.0, 1.0));
    return mix(mix(a, b, f.x), mix(c, d, f.x), f.y);
}

// Height (0..1) of one mountain row at x: broad peaks plus finer brush texture.
float ridge(float x, float seed) {
    float h = 0.58 * vnoise(vec2(x * 1.6 + seed * 13.0, seed))
            + 0.29 * vnoise(vec2(x * 4.3 + seed * 5.0, seed + 3.0))
            + 0.13 * vnoise(vec2(x * 12.0, seed + 9.0));
    return h * h * 1.6;   // squaring makes tall narrow peaks and flat valleys, as in ink paintings
}

// Abstract seal stamp: a red square with pale carved strokes (not real characters).
float seal(vec2 p, vec2 c, float s) {
    vec2 q = (p - c) / s;                       // -1..1 inside the stamp
    float rough = 0.06 * vnoise(p * 180.0);
    float inside = 1.0 - smoothstep(0.96 - rough, 1.0 - rough, max(abs(q.x), abs(q.y)));
    vec2 g = (q * 0.5 + 0.5) * 3.0;             // 3 x 3 carving grid
    vec2 id = floor(g);
    vec2 f = fract(g) - 0.5;
    float hz = step(0.5, h21(id + 17.0));
    float bar = hz > 0.5 ? abs(f.y) : abs(f.x);
    float len = hz > 0.5 ? abs(f.x) : abs(f.y);
    float carve = (1.0 - smoothstep(0.10, 0.14, bar)) * (1.0 - smoothstep(0.38, 0.45, len));
    carve *= step(abs(q.x), 0.82) * step(abs(q.y), 0.82);
    return inside * (1.0 - carve * 0.85);
}

void main() {
    vec2 uv = gl_FragCoord.xy / u_res;
    float aspect = u_res.x / u_res.y;
    float x = uv.x * aspect;
    vec3 paper = u_bg;
    vec3 ink = u_c1;

    // sky wash, a little ink towards the top
    vec3 col = mix(paper, mix(paper, ink, 0.10), smoothstep(0.45, 1.0, uv.y));

    // pale sun
    float sd = length(vec2(x, uv.y) - vec2(aspect * 0.72, 0.76));
    col = mix(col, mix(paper, u_c3, 0.80), 1.0 - smoothstep(0.066, 0.072, sd));

    // mountain rows, far (0) to near (3)
    for (int i = 0; i < 4; i++) {
        float fi = float(i);
        float base = 0.50 - fi * 0.12;
        float amp = 0.36 - fi * 0.05;
        float drift = u_time * 0.003 * (fi + 1.0);            // very slow parallax
        float h = base + amp * ridge(x * (0.8 + fi * 0.35) + drift + fi * 4.7, fi + 1.0);
        float soft = 0.004 + 0.006 * (3.0 - fi) / 3.0;        // far edges bleed more
        float under = 1.0 - smoothstep(h - soft, h, uv.y);
        float depth = clamp((h - uv.y) / (0.16 + 0.05 * fi), 0.0, 1.0);    // 0 at the ridge, 1 lower down
        float tone = (0.20 + fi * 0.22) * (1.0 - 0.82 * depth); // ink pools on the ridge, fades to mist
        tone *= 0.88 + 0.24 * vnoise(vec2(x * 30.0 + fi * 11.0, (uv.y - h) * 14.0 + x * 6.0)); // slanted texture strokes
        col = mix(col, mix(paper, ink, clamp(tone, 0.0, 1.0)), under);

        // mist band at the foot of this row
        float my = base - 0.03;
        float m = 0.65 * vnoise(vec2(x * 1.3 - u_time * 0.02 * (1.0 + fi * 0.4), uv.y * 3.0 + fi * 5.0))
                + 0.35 * vnoise(vec2(x * 2.7 - u_time * 0.035, uv.y * 6.0 + fi * 2.0));
        float t = (uv.y - my) / 0.07;
        float band = exp(-t * t) * smoothstep(0.30, 0.75, m);
        col = mix(col, mix(paper, u_c2, 0.22), band * 0.85);
    }

    // seal stamp, lower right
    float st = seal(vec2(x, uv.y), vec2(aspect - 0.085, 0.085), 0.034);
    col = mix(col, u_c3, st * 0.9);

    // rice-paper grain (static per pixel)
    col *= 0.97 + 0.03 * h21(gl_FragCoord.xy);
    o = vec4(col, 1.0);
}
