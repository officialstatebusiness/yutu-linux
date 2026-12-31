// Gaze Lion: a guardian lion head pressed INTO a stone slab as a hollow mould (an inside-out relief).
// Original Yutu art drawn in code.
// Needs u_view / u_track (see share/shaders/README.md and gaze-dragon.frag).
//
// How the illusion works
//   The screen is a window. Rays leave the viewer's eye (u_view, screen heights, z toward the viewer) and go
//   through each pixel's point on the glass into a slab just behind it. The lion head is carved into that
//   slab as a concave mould: the tip of the nose is the DEEPEST point, the mane the shallowest. Light rakes
//   into the mould from the lower right, which is exactly how a raised head lit from the upper left would look,
//   so the eye reads a solid head that stands out of the stone. Because the real shape is hollow, its parallax
//   runs the wrong way for a raised head: when the viewer steps sideways the face appears to turn and keep
//   looking at them. Ambient occlusion and the soft shadows are worked out on the raised (convex) head, not on
//   the hollow, so they agree with what the eye believes it sees.
//   With u_track = 0 the eye is fixed straight on at (0, 0, 2.2) and the picture is one still frame.
//
// Colours: u_bg slab stone, u_c2 jade face, u_c3 gilding (mane, rim bead, eyes), u_c1 the pearl's glow.
// u_time is not used: the picture only changes when the viewer moves.
//
// Cost (QUALITY 1): the march only runs where the ray enters the mould's round footprint (about 38% of the
// screen) and starts at the slab face; it needs about 6 steps on average (80 at most). Each step is one head
// distance: 2 rings x 2 knots + about 25 small ellipsoids/knots, the face parts skipped by a bound. Per footprint
// pixel add 4 calls for the normal, 3 for AO and up to 12 for the soft shadow (~25 head calls in all); the flat
// slab around it is one plane hit with a closed-form shadow. Measured in a WebGL2 harness (gl.finish, 30 frames):
// 5.4 ms at 1600x1000, 6.6 ms at 1920x1080, 13 ms at 2560x1600 on the development computer's GPU. Estimated 3-4x that on
// the laptop's integrated GPU: ~20-25 ms at 1080p, ~45 ms at 2560x1600; QUALITY 0 (no shadow march) ~30% less.
// It only redraws when a new viewer position arrives, never per clock tick.

#ifndef QUALITY
#define QUALITY 1
#endif
#if QUALITY == 0
#define STEPS 56
#define AO_N 2
#define SH_N 0
#elif QUALITY == 1
#define STEPS 80
#define AO_N 3
#define SH_N 12
#else
#define STEPS 110
#define AO_N 5
#define SH_N 24
#endif

const float LN_PI  = 3.14159265;
const float LN_TAU = 6.2831853;
const float LN_S   = 0.34;   // head units -> screen heights
const float LN_ZS  = -0.02;  // slab face, just behind the glass
const float LN_RF  = 1.30;   // radius of the mould's footprint on the slab, head units
const float LN_DEP = 0.92;   // deepest point (nose tip), head units

// ---------------------------------------------------------------- small helpers
float lnSmin(float a, float b, float k) {
    float h = clamp(0.5 + 0.5 * (b - a) / k, 0.0, 1.0);
    return mix(b, a, h) - k * h * (1.0 - h);
}
float lnSmax(float a, float b, float k) { return -lnSmin(-a, -b, k); }
float lnEll(vec3 p, vec3 r) {
    float k0 = length(p / r);
    float k1 = length(p / (r * r));
    return k0 * (k0 - 1.0) / max(k1, 1e-6);
}
float lnCone(vec3 p, vec3 a, vec3 b, float r1, float r2) {
    vec3 ba = b - a, pa = p - a;
    float h = clamp(dot(pa, ba) / dot(ba, ba), 0.0, 1.0);
    return length(pa - ba * h) - mix(r1, r2, h);
}
float lnHash(vec2 p) {
    p = fract(p * vec2(123.34, 456.21));
    p += dot(p, p + 45.32);
    return fract(p.x * p.y);
}
float lnNoise(vec2 p) {
    vec2 i = floor(p), f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    return mix(mix(lnHash(i), lnHash(i + vec2(1, 0)), f.x), mix(lnHash(i + vec2(0, 1)), lnHash(i + 1.0), f.x), f.y);
}
vec2 lnMinM(vec2 a, vec2 b) { return a.x < b.x ? a : b; }
// soft union that keeps the material of the nearer part
vec2 lnU(vec2 r, float d, float m, float k) { return vec2(lnSmin(r.x, d, k), d < r.x ? m : r.y); }

// ---------------------------------------------------------------- the raised (convex) head, head units
// x right, y up, z out of the slab. The slab face is z = 0. Materials: 1 face, 2 mane, 3 eye, 4 teeth,
// 5 pearl, 7 rim bead (6 mouth is found later).

// one curl knot: a squashed ball with a spiral groove cut round it; s = spin direction
float lnKnot(vec3 p, vec3 c, float r, float s) {
    vec3 v = p - c;
    float d = lnEll(v, vec3(r, r, 0.62 * r));
    if (d > 0.04) return d;          // the groove only cuts in, so far away the plain ball is a safe bound
    float rr = length(v.xy) / r;
    float an = atan(v.y, v.x * s) / LN_TAU;
    float sp = fract(rr * 2.4 - an);
    float g = 1.0 - smoothstep(0.0, 0.28, abs(sp - 0.5));
    return d + 0.11 * r * g * smoothstep(1.05, 0.35, rr) * smoothstep(0.0, 0.18, rr);
}
// ring of n knots of radius r at radius R and height z; one knot sits on top, spins mirror left/right
float lnRing(vec3 q, float R, float n, float r, float z) {
    float sec = LN_TAU / n;
    float a = atan(q.y, q.x) - 0.5 * LN_PI;
    float f = a / sec;
    float id = floor(f + 0.5);
    float id2 = id + (f > id ? 1.0 : -1.0);
    float a1 = id * sec + 0.5 * LN_PI, a2 = id2 * sec + 0.5 * LN_PI;
    vec3 c1 = vec3(R * cos(a1), R * sin(a1), z);
    vec3 c2 = vec3(R * cos(a2), R * sin(a2), z);
    float d1 = lnKnot(q, c1, r, c1.x >= 0.0 ? 1.0 : -1.0);
    float d2 = lnKnot(q, c2, r, c2.x >= 0.0 ? 1.0 : -1.0);
    return lnSmin(d1, d2, 0.03);
}

// the hollow of the open mouth: wide, corners curling up
float lnMouth(vec3 q) {
    vec3 m = q - vec3(0.0, -0.41, 0.74);
    m.y -= 1.1 * m.x * m.x;
    return lnEll(m, vec3(0.36, 0.125, 0.30)) * 0.8;
}

vec2 lnHead(vec3 q) {
    vec3 a = vec3(abs(q.x), q.y, q.z);
    // mane: a backing cushion with two rings of spiral knots, and a gilt bead ring round the edge
    float d = lnEll(q - vec3(0.0, 0.0, -0.06), vec3(1.10, 1.12, 0.30));
    d = lnSmin(d, lnRing(q, 0.98, 16.0, 0.150, 0.08), 0.05);
    d = lnSmin(d, lnRing(q, 0.74, 12.0, 0.175, 0.22), 0.05);
    vec2 r = vec2(d, 2.0);
    vec2 tq = vec2(length(q.xy) - 1.235, q.z);
    r = lnMinM(r, vec2(length(tq) - 0.040, 7.0));

    // face parts, skipped when far away
    float fb = length(q - vec3(0.0, -0.08, 0.38)) - 0.86;
    if (fb > r.x + 0.06) return vec2(min(r.x, fb + 0.02), r.y);

    float f = lnEll(q - vec3(0.0, 0.0, 0.10), vec3(0.66, 0.64, 0.46));                  // face mass, wide
    f = lnSmin(f, lnEll(q - vec3(0.0, -0.34, 0.46), vec3(0.36, 0.25, 0.20)), 0.08);    // muzzle
    // forehead: three curls on the crown
    f = lnSmin(f, lnKnot(q, vec3(0.0, 0.45, 0.40), 0.100, 1.0), 0.04);
    f = lnSmin(f, lnKnot(a, vec3(0.19, 0.47, 0.36), 0.085, 1.0), 0.04);
    // flame brows sweeping up and out, ending in a curl
    vec3 bq = a - vec3(0.22, 0.32, 0.50);
    bq.xy = mat2(0.93, -0.37, 0.37, 0.93) * bq.xy;
    bq.y += 0.9 * bq.x * bq.x;
    f = lnSmin(f, lnEll(bq, vec3(0.19, 0.060, 0.085)), 0.04);
    f = lnSmin(f, lnKnot(a, vec3(0.43, 0.36, 0.40), 0.080, 1.0), 0.03);
    // bulging eyes: a thin upper lid over each ball
    vec3 ec = vec3(0.225, 0.150, 0.420);
    f = lnSmin(f, lnEll(a - ec - vec3(0.0, 0.085, 0.0), vec3(0.165, 0.075, 0.14)), 0.03);
    // puffed cheeks with a curl on each
    f = lnSmin(f, lnEll(a - vec3(0.38, -0.14, 0.32), vec3(0.22, 0.19, 0.18)), 0.06);
    f = lnSmin(f, lnKnot(a, vec3(0.44, -0.18, 0.42), 0.080, 1.0), 0.03);
    // broad flat nose with flared wings and nostrils
    f = lnSmin(f, lnEll(q - vec3(0.0, 0.08, 0.55), vec3(0.14, 0.17, 0.10)), 0.06);
    f = lnSmin(f, lnEll(q - vec3(0.0, -0.07, 0.68), vec3(0.24, 0.12, 0.12)), 0.05);
    f = lnSmin(f, lnEll(a - vec3(0.17, -0.09, 0.64), vec3(0.10, 0.09, 0.10)), 0.03);
    f = lnSmax(f, -lnEll(a - vec3(0.125, -0.125, 0.77), vec3(0.055, 0.035, 0.05)), 0.02);
    // upper lip pads curling over the mouth, lower jaw
    f = lnSmin(f, lnEll(a - vec3(0.17, -0.22, 0.60), vec3(0.18, 0.09, 0.12)), 0.04);
    f = lnSmin(f, lnEll(q - vec3(0.0, -0.585, 0.46), vec3(0.31, 0.085, 0.17)), 0.05);
    // wide open grin, corners turned up (a shallow hollow, so the mould stays a relief)
    f = lnSmax(f, -lnMouth(q), 0.025);
    // ears half sunk in the mane
    f = lnSmin(f, lnEll(a - vec3(0.60, 0.36, 0.22), vec3(0.13, 0.10, 0.10)), 0.05);
    r.x = lnSmin(r.x, f, 0.05);
    if (f < d) r.y = 1.0;

    // eye balls with a sunk pupil
    float e = length(a - ec) - 0.150;
    e = lnSmax(e, -(length(a - (ec + vec3(0.0, -0.01, 0.170))) - 0.050), 0.012);
    r = lnU(r, e, 3.0, 0.012);
    // tongue on the floor of the mouth
    r = lnU(r, lnEll(q - vec3(0.0, -0.49, 0.50), vec3(0.17, 0.05, 0.10)), 6.0, 0.02);
    // teeth rooted in the back of the mouth: big fangs at the corners, a row of small incisors
    float t = lnCone(a, vec3(0.215, -0.29, 0.52), vec3(0.205, -0.48, 0.66), 0.060, 0.012);
    t = min(t, lnCone(a, vec3(0.205, -0.56, 0.50), vec3(0.195, -0.39, 0.63), 0.052, 0.012));
    vec3 iq = vec3(mod(a.x, 0.062) - 0.031, a.y + 0.33, a.z - 0.58);
    t = min(t, max(lnEll(iq, vec3(0.027, 0.048, 0.10)), a.x - 0.16));
    r = lnU(r, t, 4.0, 0.01);
    // the pearl held in the jaws, resting on the back of the mouth
    float pe = length(q - vec3(0.0, -0.42, 0.55)) - 0.120;
    r = lnU(r, pe, 5.0, 0.015);
    return r;
}

// ---------------------------------------------------------------- the hollow mould, world units
vec3 lnToHead(vec3 p) { return vec3(p.xy, LN_ZS - p.z) / LN_S; }   // mirror through the slab face
float lnMap(vec3 p) { return max(p.z - LN_ZS, -lnHead(lnToHead(p)).x * LN_S); }

vec3 lnNormal(vec3 p, float e) {
    vec2 k = vec2(1.0, -1.0);
    return normalize(k.xyy * lnMap(p + k.xyy * e) + k.yyx * lnMap(p + k.yyx * e) +
                     k.yxy * lnMap(p + k.yxy * e) + k.xxx * lnMap(p + k.xxx * e));
}
// occlusion and shadow on the RAISED head (head units), so they agree with what the eye believes
float lnAO(vec3 q, vec3 n) {
    float o = 0.0, w = 1.0;
    for (int i = 1; i <= AO_N; i++) {
        float h = 0.24 * float(i * i) / float(AO_N * AO_N);
        vec3 x = q + n * h;
        o += (h - min(lnHead(x).x, x.z)) * w;
        w *= 0.6;
    }
    return clamp(1.0 - 1.6 * o, 0.0, 1.0);
}
float lnShadow(vec3 q, vec3 L) {
    float s = 1.0;
#if SH_N > 0
    float t = 0.03;
    for (int i = 0; i < SH_N; i++) {
        float h = lnHead(q + L * t).x;
        s = min(s, 4.0 * h / t);
        t += clamp(h, 0.03, 0.25);
        if (s < 0.01 || t > 2.0) break;
    }
#endif
    return clamp(s, 0.0, 1.0);
}

// ---------------------------------------------------------------- main
void main() {
    float asp = u_res.x / u_res.y;
    vec2 sp = (gl_FragCoord.xy - 0.5 * u_res) / u_res.y;     // point on the glass
    float trk = clamp(u_track, 0.0, 1.0);
    vec3 eye = mix(vec3(0.0, 0.0, 2.2), u_view, trk);
    eye.z = max(eye.z, 0.4);
    vec3 ro = eye;
    vec3 rd = normalize(vec3(sp, 0.0) - ro);

    // the slab face
    float tp = (LN_ZS - ro.z) / rd.z;
    vec3 p = ro + rd * tp;
    float hit = -1.0;
    if (length(p.xy) < LN_RF * LN_S) {
        float tb = (LN_ZS - (LN_DEP + 0.02) * LN_S - ro.z) / rd.z;
        float t = tp;
        float pxw = 1.0 / u_res.y;
        for (int i = 0; i < STEPS; i++) {
            float d = lnMap(ro + rd * t);
            if (d < 0.4 * pxw * t / tp) break;
            t += d * 0.85;
            if (t > tb) { t = tb; break; }
        }
        hit = t;
        p = ro + rd * t;
    }

    vec3 n = vec3(0.0, 0.0, 1.0);
    vec3 q = lnToHead(p);
    vec2 hm = vec2(1.0, 0.0);
    if (hit > 0.0) {
        n = lnNormal(p, 0.0007);
        hm = lnHead(q);
        if (q.z < 0.004) hm.y = 0.0;   // still on the slab face around the mould
    }
    float mat = hm.y;
    vec3 hn = vec3(-n.x, -n.y, n.z);               // the normal of the raised head the eye believes in
    vec3 L = normalize(vec3(-0.50, 0.68, 0.55));  // believed light: upper left
    vec3 Lr = vec3(-L.x, -L.y, L.z);              // real light: rakes into the mould from the lower right
    vec3 v = -rd;

    // ---- palette
    vec3 bg = u_bg;
    float lum = dot(bg, vec3(0.299, 0.587, 0.114));
    float dark = smoothstep(0.45, 0.12, lum);
    vec3 stone = mix(bg * 0.86, mix(bg, u_c2, 0.22) * 1.6 + 0.10, dark);
    vec3 jade = mix(stone, u_c2, 0.45) * 1.05;
    jade = mix(jade, vec3(dot(jade, vec3(0.299, 0.587, 0.114))), 0.2);
    vec3 gold = mix(u_c3, vec3(1.0, 0.86, 0.55), 0.25);
    vec3 lacq = vec3(0.42, 0.05, 0.04);

    // stone grain (sticks to the surface)
    float gn = lnNoise(p.xy * 28.0) * 0.6 + lnNoise(p.xy * 71.0 + 7.0) * 0.4;
    float vein = smoothstep(0.02, 0.0, abs(lnNoise(p.xy * vec2(5.0, 9.0) + 3.0) - 0.5)) * 0.3;

    vec3 alb = stone;
    float spec = 0.15, rough = 24.0;
    if (mat < 0.5) {
        alb = stone * (0.92 + 0.12 * gn) * (1.0 - 0.10 * vein);
        // a thin incised border near the screen edge
        vec2 e2 = vec2(0.5 * asp, 0.5) - abs(p.xy);
        float e = min(e2.x, e2.y);
        alb = mix(alb, gold * 0.8, (1.0 - smoothstep(0.0, 0.0035, abs(e - 0.045))) * 0.55);
        alb *= 0.80 + 0.20 * smoothstep(0.0, 0.05, e);
    } else if (mat < 1.5) {
        alb = jade * (0.90 + 0.16 * gn);
        // inside of the open mouth: dark lacquer
        if (abs(lnMouth(q)) < 0.015) {
            alb = mix(lacq, jade * 0.4, 0.2);
            mat = 6.0;
        }
        spec = 0.25;
    } else if (mat < 2.5) {
        alb = gold * (0.80 + 0.25 * gn);
        spec = 0.9; rough = 40.0;
    } else if (mat < 3.5) {
        vec3 ea = vec3(abs(q.x), q.y + 0.01, q.z) - vec3(0.225, 0.150, 0.420);
        float c = normalize(ea).z;
        alb = vec3(0.92, 0.89, 0.80);                              // white of the eye
        alb = mix(alb, gold * 1.1, smoothstep(0.70, 0.73, c));     // gilt iris
        alb = mix(alb, gold * 0.45, smoothstep(0.80, 0.84, c) * 0.5);
        alb = mix(alb, vec3(0.02), smoothstep(0.87, 0.89, c));     // pupil
        spec = 1.0; rough = 80.0;
    } else if (mat < 4.5) {
        alb = vec3(0.93, 0.89, 0.78);
        spec = 0.5;
    } else if (mat < 5.5) {
        alb = mix(vec3(0.96, 0.94, 0.88), u_c1, 0.30);
        spec = 1.2; rough = 90.0;
    } else if (mat < 6.5) {
        alb = lacq * 1.3;
        spec = 0.4; rough = 30.0;
    } else {
        alb = gold;
        spec = 0.9; rough = 40.0;
    }

    // ---- light (physically on the hollow; AO and shadow on the raised head)
    float dif = max(dot(n, Lr), 0.0);
    float ao = 1.0, sh = 1.0;
    float near = length(q.xy);
    if (near < 1.9) {
        vec3 qs = q + hn * 0.01;
        if (mat > 0.5) {
            ao = lnAO(qs, hn);
            sh = lnShadow(qs, L);
        } else {
            // flat slab: the raised head's shadow in closed form (mane as a disc, then the bead ring)
            vec2 sdir = -L.xy / L.z;
            vec2 sg = sdir * 0.22;
            float hcap = clamp(dot(q.xy, sg) / dot(sg, sg), 0.0, 1.0);
            float dm = length(q.xy - sg * hcap) - 1.02;
            sh = mix(0.35, 1.0, smoothstep(-0.10, 0.14, dm));
            float dr = abs(length(q.xy - sdir * 0.035) - 1.235) - 0.035;
            sh *= mix(0.55, 1.0, smoothstep(-0.01, 0.035, dr));
        }
    }
    vec3 lc = vec3(1.0, 0.95, 0.86);
    vec3 amb = mix(stone * 0.55 + 0.04, mix(stone, vec3(1.0), 0.3) * 0.7, 0.5 + 0.5 * hn.y);
    vec3 col = alb * (dif * mix(0.25, 1.0, sh) * lc * 1.05 + amb * 0.6) * mix(0.30, 1.0, ao);
    vec3 hr = normalize(Lr + v);
    col += pow(max(dot(n, hr), 0.0), rough) * spec * lc * sh * ao * 0.6;
    if (mat > 4.5 && mat < 5.5) {                               // the pearl: soft glow and a nacre sheen
        float fr = pow(1.0 - clamp(hn.z, 0.0, 1.0), 2.0);
        col += u_c1 * 0.18 + mix(u_c1, u_c3, 0.5 + 0.5 * hn.x) * fr * 0.45;
    }

    // soft vignette and dither against banding
    col *= 1.0 - 0.22 * pow(length(sp / vec2(asp, 1.0)) * 1.25, 3.0);
    col += (lnHash(gl_FragCoord.xy) - 0.5) / 255.0;
    o = vec4(clamp(col, 0.0, 1.0), 1.0);
}
