// Red Core: a glowing energy core in the dark with two electric strands winding round it in a helix,
// sparks circling at different depths and a faint ring of light. Original Yutu art drawn in code, after the
// project's own red-core clip: black and glowing red, depth, layered energy.
// Colours: dark = u_bg, the glow = u_c1, the hot centre = u_c2, the sparks and ring = u_c3.
// Cost: no textures, no lookups; two strands worked out per pixel and 9 sparks, ~35 sin/cos and a few exp a pixel.
// Measured 2.2 ms a frame at 1280x720 in WebGL2 on the build computer (28 Dec 2026, with a read-back after every
// frame, so less in real use); expect 2-4x on older integrated graphics. Not yet measured on Yutu hardware.
// 30 fps cap in Chihe; still (one frame) unless the look's wallpaper.animate is switched on.

float h11(float n) {
    return fract(sin(n * 127.1) * 43758.5453);
}

// glow of a segment-free point: bright near d = 0, soft tail
float glow(float d, float width) {
    return width / (d * d + width);
}

void main() {
    vec2 uv = (gl_FragCoord.xy - 0.5 * u_res) / u_res.y;      // centre 0, height 1
    float t = u_time;
    float r = length(uv);

    vec3 col = u_bg * (1.0 - 0.6 * r);                         // a darker edge

    // the core: a hot centre inside a wide red bloom that breathes slowly
    float breathe = 0.85 + 0.15 * sin(t * 1.3);
    col += u_c1 * 0.8 * exp(-r * 3.5) * breathe;
    col += u_c2 * 1.4 * exp(-r * 14.0) * breathe + vec3(1.0) * 0.6 * exp(-r * 40.0);

    // two strands of a helix, running up the screen and round the core; the far side is dimmer.
    // Each strand is a continuous line (its x is worked out from this pixel's y), with a fast electric flicker.
    float span = 1.0 - smoothstep(0.2, 0.75, abs(uv.y));             // fades out towards the top and bottom
    for (int s = 0; s < 2; s++) {
        float phase = float(s) * 3.14159;
        float a = uv.y * 7.0 + t * 1.6 + phase;
        float width = 0.16 * (1.0 - 0.4 * abs(uv.y));
        float near = 0.35 + 0.65 * (0.5 + 0.5 * cos(a));          // in front of the core or behind it
        float flick = 0.006 * sin(uv.y * 90.0 + t * 31.0 + phase) + 0.004 * sin(uv.y * 210.0 - t * 47.0);
        float d = abs(uv.x - sin(a) * width - flick);
        col += mix(u_c1, u_c3, 0.35 * near) * glow(d, 0.00004 + 0.00008 * near) * 0.9 * near * span;
        col += u_c1 * exp(-d * 40.0) * 0.18 * span;                // the wide haze round the strand
    }

    // sparks circling the core on tilted orbits
    for (int i = 0; i < 9; i++) {
        float fi = float(i);
        float rad = 0.18 + 0.22 * h11(fi + 1.0);
        float speed = 0.25 + 0.5 * h11(fi + 7.0);
        float a = t * speed + 6.2831 * h11(fi + 3.0);
        vec2 p = vec2(cos(a) * rad, sin(a) * rad * 0.35);         // a flattened ring: seen from the side
        float near = 0.5 + 0.5 * sin(a);
        col += u_c3 * glow(length(uv - p), 0.00001 + 0.00003 * near) * 0.7;
    }

    // a faint ring of light round the core
    float ring = abs(length(vec2(uv.x, uv.y * 2.6)) - 0.33);
    col += u_c3 * 0.3 * exp(-ring * 90.0) * (0.6 + 0.4 * sin(atan(uv.y, uv.x) * 3.0 - t));

    col = col / (1.0 + col * 0.35);                                // soft roll-off: no flat white blobs
    o = vec4(col, 1.0);
}
