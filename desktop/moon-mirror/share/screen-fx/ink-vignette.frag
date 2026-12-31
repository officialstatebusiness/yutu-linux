// Ink vignette: the screen edges fade into ink with a ragged, brush-like border instead of a smooth oval.

vec3 yfx_ink_vignette(vec3 c, vec2 uv, vec2 px, float s, vec3 ink) {
    vec2 q = (uv - 0.5) * 2.0;
    float r = length(q * vec2(0.92, 1.0));
    float wobble = (yfx_noise(px / 64.0) - 0.5) * 0.26 + (yfx_noise(px / 13.0) - 0.5) * 0.08;
    float m = smoothstep(0.92, 1.48, r + wobble);
    return mix(c, ink, m * s * 0.85);
}
