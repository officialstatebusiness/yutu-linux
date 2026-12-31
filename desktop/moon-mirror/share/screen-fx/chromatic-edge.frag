// Chromatic edge: red and blue drift apart a few pixels towards the screen edges only; the middle stays sharp.
// Three texture reads instead of one. Moves pixels (a "warp").

vec4 yfx_chromatic(sampler2D t, vec2 uv, vec2 size, float s) {
    vec2 d = uv - 0.5;
    float edge = smoothstep(0.30, 0.72, length(d) * 1.41421);
    vec2 off = (d / max(length(d), 1e-4)) * (s * 4.0 * edge) / size;
    vec4 mid = texture(t, uv);
    return vec4(texture(t, uv + off).r, mid.g, texture(t, uv - off).b, mid.a);
}
