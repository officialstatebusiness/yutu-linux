// Edge glow: a neon light along the four screen edges in the look's three accent colours.
// style 0 still, 1 spin (colours travel round the screen), 2 breathe (slow brighten and fade),
// 3 chase (two bright comets run round the edge). `t` is 0.0 when motion is off, so every style then shows a still
// frame. Most pixels are far from the edge and leave at the first test.

vec3 yfx_edge_glow(vec3 c, vec2 uv, vec2 size, float s, float width, int style, float t,
                   vec3 a1, vec3 a2, vec3 a3) {
    vec2 px = uv * size;
    float d = min(min(px.x, size.x - px.x), min(px.y, size.y - px.y));
    float g = exp(-d / width);
    if (g < 0.003) {
        return c;
    }
    vec2 q = (uv - 0.5) * vec2(size.x / size.y, 1.0);
    float p = atan(q.y, q.x) / 6.2831853 + 0.5;
    if (style == 1) {
        p = fract(p + t * 0.05);
    }
    float k = p * 3.0;
    vec3 col = k < 1.0 ? mix(a1, a2, k) : (k < 2.0 ? mix(a2, a3, k - 1.0) : mix(a3, a1, k - 2.0));
    float amp = 1.0;
    if (style == 2) {
        amp = 0.55 + 0.45 * sin(t * 1.6);
    } else if (style == 3) {
        float h = fract(p * 2.0 - t * 0.12);
        float tail = h * h * h * h * h * h;
        amp = 0.18 + 0.82 * tail * (1.0 - smoothstep(0.96, 1.0, h));   // soft head, no hard seam
    }
    col = mix(col, vec3(1.0), g * g * 0.25);
    return c + col * (g * amp * s);
}
