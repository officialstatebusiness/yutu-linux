// Yutu Screen FX: shared helpers. Original code written for Yutu.
// No textures, no loops: an integer hash (GLSL ES 3.0 has uint maths) and a smooth value noise.

float yfx_hash(vec2 p) {
    uvec2 q = uvec2(ivec2(floor(p)) + 65536);
    uint h = (q.x * 0x8da6b343u) ^ (q.y * 0xd8163841u);
    h ^= h >> 15u;
    h *= 0x2c1b3c6du;
    h ^= h >> 13u;
    return float(h & 0xffffffu) / 16777216.0;
}

float yfx_noise(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    float a = yfx_hash(i);
    float b = yfx_hash(i + vec2(1.0, 0.0));
    float c = yfx_hash(i + vec2(0.0, 1.0));
    float d = yfx_hash(i + vec2(1.0, 1.0));
    return mix(mix(a, b, u.x), mix(c, d, u.x), u.y);
}

float yfx_luma(vec3 c) {
    return dot(c, vec3(0.2126, 0.7152, 0.0722));
}
