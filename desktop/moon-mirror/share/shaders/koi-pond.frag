// Koi Pond: four koi gliding under dark water, rings spreading from falling drops, soft moving light on
// the pond floor and three lily pads floating on top. Original Yutu art drawn in code.
// Colours: water = u_bg, water light = u_c1, lily pads = u_c2, koi = u_c3 (with pale patches).
// Cost: 3 ripple rings, 4 koi drawn twice (fish + shadow, each skipped early away from the fish),
// 3 lily pads, ~2 value-noise lookups. Measured 0.2-0.25 ms a frame at 1920x1080 in WebGL2 on the
// build computer's GPU (Dec 2026); expect 2-4x on older integrated graphics. 24 fps cap in Jinli.
// Not yet measured on Yutu hardware.

float h21(vec2 p) {
    p = fract(p * vec2(123.34, 456.21));
    p += dot(p, p + 45.32);
    return fract(p.x * p.y);
}

float vnoise(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    return mix(mix(h21(i), h21(i + vec2(1.0, 0.0)), f.x),
               mix(h21(i + vec2(0.0, 1.0)), h21(i + vec2(1.0, 1.0)), f.x), f.y);
}

// One koi. Returns (body mask, pale-patch mask). p is the pond point, k the fish number.
vec2 koi(vec2 p, float k, float t) {
    float sp = 0.10 + 0.03 * k;                       // angular speed
    float ph = t * sp + k * 1.7;
    vec2 c = vec2(0.25 * sin(k * 2.1), 0.10 * cos(k * 1.3));
    vec2 rad = vec2(0.42 - 0.05 * k, 0.24 + 0.02 * k);
    float dirn = mod(k, 2.0) < 0.5 ? 1.0 : -1.0;     // half swim the other way
    vec2 pos = c + rad * vec2(cos(ph * dirn), sin(ph * dirn));
    vec2 vel = normalize(rad * vec2(-sin(ph * dirn), cos(ph * dirn)) * dirn + 1e-5);
    vec2 d = p - pos;
    float lx = dot(d, vel);                           // forward
    float ly = dot(d, vec2(-vel.y, vel.x));           // sideways
    float L = 0.11;
    float u = (0.02 - lx) / (L + 0.02);               // 0 at the nose, 1 at the tail root
    if (u < -0.1 || u > 1.4 || abs(ly) > 0.06) return vec2(0.0);
    ly += 0.012 * u * u * sin(u * 5.0 - t * 5.0 - k);  // swimming wiggle, stronger towards the tail
    float hw = 0.040 * sqrt(max(u, 0.0)) * max(1.0 - u, 0.0) * 1.6;
    float body = (1.0 - smoothstep(hw - 0.002, hw, abs(ly))) * step(0.0, u) * step(u, 1.0);
    float fw = (u - 0.95) * 0.16;                     // fan-shaped tail fin
    float fin = (1.0 - smoothstep(fw - 0.003, fw, abs(ly))) * step(0.95, u) * (1.0 - smoothstep(1.25, 1.35, u));
    float side = (1.0 - smoothstep(0.0, 0.04, abs(u - 0.28))) * step(abs(ly), 0.034) * step(hw, abs(ly));
    float m = max(body, max(fin * 0.7, side * 0.5));
    float spot = step(0.52, vnoise(vec2(u * 5.0, ly * 45.0) + k * 9.0)) * body;
    return vec2(m, spot);
}

void main() {
    vec2 p = (gl_FragCoord.xy - 0.5 * u_res) / u_res.y;
    float t = u_time;

    // ripple rings from three drops that land one after another at random places
    vec2 disp = vec2(0.0);
    float ringLight = 0.0;
    for (int i = 0; i < 3; i++) {
        float fi = float(i);
        float cyc = (t + fi * 2.3) / 7.0;
        float n = floor(cyc);
        float age = fract(cyc) * 7.0;
        vec2 c = (vec2(h21(vec2(n, fi)), h21(vec2(fi, n + 3.0))) - 0.5) * vec2(1.6, 0.9);
        vec2 dv = p - c;
        float dist = length(dv);
        float x = dist - age * 0.11;
        float w = sin(x * 70.0) * exp(-abs(x) * 30.0) * exp(-age * 0.6);
        disp += dv / (dist + 1e-4) * w * 0.006;
        ringLight += max(w, 0.0);
    }
    vec2 q = p + disp;

    // water: depth gradient plus slow light patterns on the pond floor
    vec3 col = mix(u_bg * 0.7, u_bg * 1.25 + u_c1 * 0.05, 0.5 + 0.5 * q.y);
    float caust = sin(q.x * 9.0 + sin(q.y * 7.0 + t * 0.35) * 1.5) * sin(q.y * 8.0 + sin(q.x * 6.0 - t * 0.3) * 1.5);
    caust = caust * caust * caust * caust;
    col += u_c1 * caust * 0.14;
    col += u_c1 * 0.10 * vnoise(q * 3.0 + t * 0.05);

    // koi, with their shadows on the pond floor
    for (int i = 0; i < 4; i++) {
        float k = float(i);
        vec2 sh = koi(q + vec2(-0.012, 0.016), k, t);
        col = mix(col, col * 0.55, sh.x * 0.6);
        vec2 f = koi(q, k, t);
        vec3 fishCol = mix(u_c3, mix(u_c3, vec3(1.0), 0.85), f.y);
        col = mix(col, fishCol, f.x * 0.92);
    }

    col += u_c1 * ringLight * 0.35;

    // lily pads float above everything (round leaf with a notch and faint veins)
    for (int i = 0; i < 3; i++) {
        float fi = float(i);
        vec2 c = vec2(-0.62 + fi * 0.58, 0.30 - fi * 0.33 + 0.03 * sin(t * 0.1 + fi));
        float r = 0.075 - fi * 0.012;
        vec2 d = p - c;
        float dist = length(d);
        float a = atan(d.y, d.x) + fi * 2.0 + 0.05 * sin(t * 0.07 + fi);
        float notch = step(abs(a - 1.0), 0.18) * step(dist, r);       // the cut into the leaf
        float leaf = (1.0 - smoothstep(r - 0.002, r, dist)) * (1.0 - notch);
        float veins = 0.85 + 0.15 * step(0.92, abs(cos(a * 7.0)));
        vec3 lc = mix(u_c2, u_c2 * 1.35 + 0.03, 1.0 - dist / r) * veins;
        col = mix(col, col * 0.6, (1.0 - smoothstep(r - 0.004, r + 0.012, length(d + vec2(-0.01, 0.012)))) * 0.5);
        col = mix(col, lc, leaf);
    }

    // vignette
    col *= 1.0 - 0.35 * dot(p * 0.8, p * 0.8);
    o = vec4(col, 1.0);
}
