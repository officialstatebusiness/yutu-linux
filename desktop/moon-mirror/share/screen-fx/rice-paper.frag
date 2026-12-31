// Rice paper: soft clouds of pulp and long thin fibres crossing at two slants, like handmade xuan paper,
// drawn in code (no image). Very subtle by design: text stays sharp.

vec3 yfx_rice_paper(vec3 c, vec2 px, float s, vec3 paper) {
    float pulp = yfx_noise(px / 90.0) * 0.6 + yfx_noise(px / 23.0) * 0.4;
    vec2 a = vec2(dot(px, vec2(0.966, 0.259)), dot(px, vec2(-0.259, 0.966)));
    vec2 b = vec2(dot(px, vec2(0.423, -0.906)), dot(px, vec2(0.906, 0.423)));
    float f1 = yfx_noise(vec2(a.x / 140.0, a.y / 1.6));
    float f2 = yfx_noise(vec2(b.x / 110.0, b.y / 1.4));
    float fibre = smoothstep(0.80, 0.95, f1) + 0.7 * smoothstep(0.82, 0.96, f2);
    vec3 tinted = mix(c, c * paper, 0.12) + (pulp - 0.5) * 0.05 + fibre * 0.045;
    return mix(c, tinted, s);
}
