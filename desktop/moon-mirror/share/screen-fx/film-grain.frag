// Film grain: fine luminance noise, strongest in the mid tones. `t` is 0.0 when motion is off, so the grain is a
// fixed (still) pattern and costs nothing at idle. With motion on, the grain changes 24 times a second.

vec3 yfx_grain(vec3 c, vec2 px, float s, float t) {
    float frame = floor(t * 24.0);
    float n = yfx_hash(px + vec2(frame * 37.0, frame * 91.0)) - 0.5;
    float m = 1.0 - abs(yfx_luma(c) * 2.0 - 1.0);
    return c + n * s * (0.035 + 0.06 * m);
}
