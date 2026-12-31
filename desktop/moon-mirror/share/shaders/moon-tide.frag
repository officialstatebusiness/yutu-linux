// Moon Tide: a large soft moon over slow rings of water light.
float hash(vec2 p) { return fract(sin(dot(p, vec2(41.3, 289.1))) * 43758.5453); }

void main() {
    vec2 uv = (gl_FragCoord.xy - 0.5 * u_res) / u_res.y;
    vec3 col = u_bg;
    // the moon
    vec2 mc = vec2(0.42, 0.22);
    float d = length(uv - mc);
    col += u_c1 * 0.55 * smoothstep(0.17, 0.15, d);
    col += u_c1 * 0.25 * exp(-d * 6.0);
    // tide rings below the horizon
    if (uv.y < -0.05) {
        float y = -0.05 - uv.y;
        float wave = sin(uv.x * 18.0 / (y + 0.15) + u_time * 0.8) * 0.5 + 0.5;
        float glint = smoothstep(0.92, 1.0, wave) * exp(-abs(uv.x - mc.x) * 3.0);
        col = mix(col, u_c2 * 0.35, 0.5);
        col += u_c1 * glint * 0.6;
    }
    // faint stars
    vec2 g = floor(gl_FragCoord.xy / 3.0);
    float s = step(0.9985, hash(g)) * (0.5 + 0.5 * sin(u_time * 2.0 + hash(g + 7.0) * 30.0));
    col += vec3(s) * step(0.0, uv.y);
    o = vec4(col, 1.0);
}
