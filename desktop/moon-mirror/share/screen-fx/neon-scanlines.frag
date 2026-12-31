// Neon scanlines: thin dark lines every `gap` pixels, with a faint glow of the look's accent on the lit rows.

vec3 yfx_scanlines(vec3 c, vec2 px, float s, float gap, vec3 tint) {
    float w = 0.5 + 0.5 * cos(6.2831853 * px.y / gap);
    c *= 1.0 - s * 0.35 * (1.0 - w);
    return c + tint * (s * 0.035 * w);
}
