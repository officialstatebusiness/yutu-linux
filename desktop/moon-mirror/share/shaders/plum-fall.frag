// Plum Fall: an ink plum branch reaching in from the upper left, five-petal blossoms on it, and petals
// drifting down on a slow breeze. Original Yutu art drawn in code.
// Colours: paper = u_bg, branch ink = u_c1, flower centres = u_c2, petals = u_c3.
// Cost: 11 line-segment distances, 9 blossoms (skipped early when far away), 2 falling-petal layers with
// one cell lookup each, ~3 value-noise lookups. Measured 0.2-0.3 ms a frame at 1920x1080 in WebGL2 on
// the build computer's GPU (Dec 2026); expect 2-4x on older integrated graphics. 24 fps cap in Meihua.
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

// distance to segment a-b, and how far along it (0..1) the closest point is
vec2 seg(vec2 p, vec2 a, vec2 b) {
    vec2 pa = p - a;
    vec2 ba = b - a;
    float t = clamp(dot(pa, ba) / dot(ba, ba), 0.0, 1.0);
    return vec2(length(pa - ba * t), t);
}

// Branch points in screen-height units, measured from the top-left corner (x right, y down).
const vec2 MAIN[7] = vec2[7](vec2(-0.05, 0.10), vec2(0.18, 0.20), vec2(0.36, 0.17), vec2(0.55, 0.30),
                             vec2(0.74, 0.31), vec2(0.90, 0.44), vec2(1.02, 0.47));
const vec2 TWIG[4] = vec2[4](vec2(0.36, 0.17), vec2(0.47, 0.04), vec2(0.60, 0.00), vec2(0.66, -0.06));
const vec2 TWIG2[3] = vec2[3](vec2(0.55, 0.30), vec2(0.58, 0.45), vec2(0.66, 0.53));
// blossoms: x, y (same units), size
const vec3 FLOWER[9] = vec3[9](vec3(0.20, 0.17, 0.030), vec3(0.31, 0.22, 0.024), vec3(0.47, 0.07, 0.026),
                               vec3(0.61, 0.01, 0.020), vec3(0.57, 0.38, 0.028), vec3(0.67, 0.52, 0.022),
                               vec3(0.79, 0.37, 0.030), vec3(0.93, 0.42, 0.024), vec3(0.42, 0.24, 0.016));

void main() {
    float H = u_res.y;
    vec2 p = vec2(gl_FragCoord.x, H - gl_FragCoord.y) / H;   // from top-left, in screen heights
    vec3 col = u_bg;

    // soft light from the lower right, a faint ink wash at the top-left
    col = mix(col, mix(u_bg, u_c1, 0.08), (1.0 - smoothstep(0.0, 1.2, length(p))) * 0.6);

    // branch: tapering ink strokes with ragged dry-brush edges
    float d = 1e3;
    float w = 0.0;
    for (int i = 0; i < 6; i++) {
        vec2 r = seg(p, MAIN[i], MAIN[i + 1]);
        float along = (float(i) + r.y) / 6.0;
        float rad = mix(0.020, 0.004, along);
        float e = r.x - rad;
        if (e < d) { d = e; w = rad; }
    }
    for (int i = 0; i < 3; i++) {
        vec2 r = seg(p, TWIG[i], TWIG[i + 1]);
        float e = r.x - mix(0.008, 0.002, (float(i) + r.y) / 3.0);
        d = min(d, e);
    }
    for (int i = 0; i < 2; i++) {
        vec2 r = seg(p, TWIG2[i], TWIG2[i + 1]);
        float e = r.x - mix(0.007, 0.002, (float(i) + r.y) / 2.0);
        d = min(d, e);
    }
    float rag = 0.004 * (vnoise(p * 140.0) - 0.5);
    float branch = 1.0 - smoothstep(-0.0015, 0.0015, d + rag);
    float dry = 0.75 + 0.25 * vnoise(vec2(p.x * 60.0, p.y * 400.0));   // dry-brush streaks
    col = mix(col, u_c1 * dry, branch);

    // blossoms on the branch
    for (int i = 0; i < 9; i++) {
        vec2 q = p - FLOWER[i].xy;
        float s = FLOWER[i].z * 1.35;
        float rr = length(q);
        if (rr > s * 1.2) continue;
        float a = atan(q.y, q.x) + float(i);
        float edge = s * (0.62 + 0.38 * abs(cos(2.5 * a)));     // five rounded petals
        float petal = 1.0 - smoothstep(edge - 0.0015, edge, rr);
        vec3 pc = mix(u_c3, mix(u_c3, u_bg, 0.45), smoothstep(0.0, s, rr)); // paler towards the rim
        col = mix(col, pc, petal * 0.95);
        float heart = 1.0 - smoothstep(s * 0.16, s * 0.22, rr);
        col = mix(col, u_c2, heart);
        // stamens: tiny dots on a ring
        float ring = 1.0 - smoothstep(0.0, s * 0.05, abs(rr - s * 0.38));
        float dots = step(0.55, abs(cos(a * 6.0)));
        col = mix(col, u_c2, ring * dots * 0.8);
    }

    // falling petals, two layers (near ones larger and faster)
    for (int l = 0; l < 2; l++) {
        float fl = float(l);
        float cs = 0.16 - fl * 0.06;
        vec2 fp = p + vec2(u_time * (0.015 + fl * 0.01), -u_time * (0.035 + fl * 0.025));
        vec2 id = floor(fp / cs);
        float hh = h21(id + fl * 31.0);
        if (hh < 0.80) continue;
        vec2 f = fract(fp / cs) - 0.5;
        float ph = hh * 40.0 + u_time * (0.8 + hh);
        f -= vec2(0.22 * sin(ph), 0.12 * cos(ph * 0.7));        // sway inside the cell
        float ang = ph * 0.6;
        mat2 rot = mat2(cos(ang), -sin(ang), sin(ang), cos(ang));
        vec2 q = rot * f;
        float size = 0.10 + 0.06 * fract(hh * 7.0);
        float e = length(q * vec2(1.0, 1.7 + 0.6 * sin(ph))) - size;   // tumbling: the petal narrows
        float petal = 1.0 - smoothstep(-0.02, 0.0, e);
        col = mix(col, mix(u_c3, u_bg, 0.25 - fl * 0.2), petal * (0.55 + 0.35 * fl));
    }

    col *= 0.97 + 0.03 * h21(gl_FragCoord.xy);   // paper grain
    o = vec4(col, 1.0);
}
