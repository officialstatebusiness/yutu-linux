// Ink Stars: drifting ink clouds with a slow field of stars behind them.
float hash(vec2 p) { return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453); }
float noise(vec2 p) {
    vec2 i = floor(p), f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash(i), hash(i + vec2(1, 0)), f.x), mix(hash(i + vec2(0, 1)), hash(i + vec2(1, 1)), f.x), f.y);
}
float fbm(vec2 p) {
    float v = 0.0, a = 0.5;
    for (int i = 0; i < 5; i++) { v += a * noise(p); p *= 2.03; a *= 0.5; }
    return v;
}

void main() {
    vec2 uv = gl_FragCoord.xy / u_res.y;
    vec3 col = u_bg;
    vec2 cell = floor(gl_FragCoord.xy / 2.0);
    float star = step(0.997, hash(cell + floor(u_time * 0.05)));
    col += u_c2 * star * 0.8;
    float ink = fbm(uv * 2.5 + vec2(u_time * 0.03, u_time * 0.01));
    ink = smoothstep(0.45, 0.8, ink);
    col = mix(col, u_c1 * 0.25 + u_bg * 0.5, ink * 0.85);
    o = vec4(col, 1.0);
}
