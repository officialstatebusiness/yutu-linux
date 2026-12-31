// Karst Aurora: ribbons of light over three rows of limestone peaks.
float peaks(float x, float seed) {
    float h = 0.0;
    for (int i = 1; i < 5; i++) {
        float f = float(i);
        h += abs(sin(x * f * 2.3 + seed * f)) / f;
    }
    return h * 0.18;
}

void main() {
    vec2 uv = gl_FragCoord.xy / u_res;
    vec3 col = mix(u_bg, u_bg * 1.6 + 0.02, uv.y);
    // aurora ribbons
    for (int i = 0; i < 3; i++) {
        float fi = float(i);
        float y = 0.62 + 0.08 * fi + 0.05 * sin(uv.x * 4.0 + u_time * 0.3 + fi * 2.0);
        float band = exp(-pow((uv.y - y) * 22.0, 2.0));
        vec3 c = fi < 0.5 ? u_c1 : (fi < 1.5 ? u_c2 : u_c3);
        col += c * band * (0.35 + 0.25 * sin(uv.x * 9.0 - u_time * 0.6 + fi));
    }
    // three layers of peaks, near ones darker
    for (int i = 0; i < 3; i++) {
        float fi = float(i);
        float h = 0.12 + fi * -0.03 + peaks(uv.x * (1.0 + fi * 0.6) + fi * 3.1, fi + 1.0);
        float shade = 0.55 - fi * 0.2;
        col = mix(col, u_bg * shade, step(uv.y, 0.32 - fi * 0.09 + h));
    }
    o = vec4(col, 1.0);
}
