// Neon Grid: a glowing floor grid running to a horizon sun with scan bands.
void main() {
    vec2 uv = (gl_FragCoord.xy - 0.5 * u_res) / u_res.y;
    vec3 col = u_bg;
    float horizon = -0.05;
    // sun with cut bands
    vec2 sc = vec2(0.0, 0.12);
    float d = length(uv - sc);
    float bands = step(0.5, fract((uv.y - sc.y) * 28.0 - u_time * 0.4)) + step(0.0, uv.y - sc.y);
    col += mix(u_c3, u_c1, (uv.y - sc.y) * 4.0 + 0.5) * smoothstep(0.26, 0.25, d) * min(bands, 1.0);
    col += u_c3 * 0.25 * exp(-d * 4.0);
    // floor grid
    if (uv.y < horizon) {
        float z = 0.35 / (horizon - uv.y);
        vec2 g = vec2(uv.x * z, z + u_time * 0.9);
        vec2 gl = abs(fract(g) - 0.5);
        float line = smoothstep(0.06 * z, 0.0, min(gl.x, gl.y) - 0.01);
        float fade = exp(-z * 0.08);
        col = u_bg * 0.6 + u_c1 * line * fade + u_c3 * 0.08 * fade;
    }
    col += u_c2 * 0.05 * sin(gl_FragCoord.y * 1.5);
    o = vec4(col, 1.0);
}
