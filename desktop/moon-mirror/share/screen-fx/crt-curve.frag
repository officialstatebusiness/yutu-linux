// CRT curve: bends the picture like a rounded glass tube and darkens the corners softly.
// Moves pixels (a "warp"), so Moon Mirror asks Hyprland to redraw the whole monitor when anything changes.

vec2 yfx_curve_uv(vec2 uv, float s) {
    vec2 q = uv * 2.0 - 1.0;
    q *= 1.0 + (0.09 * s) * vec2(q.y * q.y, q.x * q.x);
    return q * 0.5 + 0.5;
}

// 1 inside the tube, 0 outside, with a 1.5 pixel soft edge.
float yfx_curve_mask(vec2 uv, vec2 size) {
    vec2 e = min(uv, 1.0 - uv) * size;
    return clamp(min(e.x, e.y) / 1.5, 0.0, 1.0);
}

vec3 yfx_soft_vignette(vec3 c, vec2 uv, float s) {
    vec2 q = uv - 0.5;
    float v = 1.0 - dot(q, q) * 1.4 * s;
    return c * clamp(v, 0.0, 1.0);
}
