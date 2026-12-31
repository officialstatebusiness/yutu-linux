// Gaze Dragon: a long Chinese dragon coiled round a flaming pearl among carved clouds, seen through a
// lacquer window frame, always facing the viewer. Original Yutu art drawn in code.
// Colours: sky and mist = u_bg, glow/pearl/rim light = u_c1, scales = u_c2, belly, horns, mane and
// inlay lines = u_c3 (mane and fins pushed toward lacquer red).
//
// Viewer tracking (needs u_view and u_track in the header, see share/shaders/README.md): the screen is
// a window. The eye sits at u_view (screen-height units, z toward the viewer); each pixel's ray goes from
// the eye through its point on the glass (z = 0) into the scene behind it (z < 0), so moving your head
// shows depth: the frame's inner sides appear, near clouds slide over far ones, the body moves against
// the sky. The head turns toward the eye (up to ~43 degrees across, ~29 up/down) and the pupils aim at
// it exactly. u_track = 0 uses the straight-on eye (0, 0, 2.2): the still, portrait-like pose that
// still seems to look at you from anywhere in the room.
// Animation (only when the look animates): whiskers sway, pearl flames flicker. u_time = 8 is the still.
// Art review 16 Dec 2026: flame-coloured mane (red root to glowing gold tip), closed mouth cavity with rooted
// teeth, pearl no longer blown out, pointed pearl flames, three-flame tail tuft, thicker legs, head 1.4x.
//
// Cost (QUALITY 1, re-measured 16 Dec 2026 in WebGL2 on the development computer's GPU, median of 9 frames
// each ended by a readback, after the art review made the head bigger): ~15 ms a frame at 1600x1000,
// ~17 ms at 1920x1080, ~35 ms at 2560x1600 (about 7% more than before the review). QUALITY 0 at half size
// (the moving frames): ~3.6 ms for a 1600x1000 screen, ~4.2 ms for 1920x1080, ~7.3 ms for 2560x1600.
// Expect 2-4x that on the laptop's integrated GPU, which is why the desk draws moving frames at half size
// with QUALITY 0. Not yet measured on Yutu hardware. What keeps it down: the frame, window sides, sky, three cloud layers and the pearl are
// analytic (no marching); the march runs only inside the dragon's bounding box and stops at an opaque
// cloud; every body arc, leg, claw group, tail tuft and head part has its own bounding sphere/box and is
// skipped when farther than the nearest surface so far; the body and mane are constant tables, not
// built per pixel; at most STEPS steps; 4-tap normals, 2-3 tap AO, a 14-step soft shadow only on
// dragon pixels. Redrawn only when the viewer moves (or at the look's fps cap when it animates).
// QUALITY 0: 56 steps, no shadow, 2-tap AO. QUALITY 2: 110 steps, 24-step shadow.
// Debug: #define SHOWSTEPS to see march steps as brightness.

#ifndef QUALITY
#define QUALITY 1
#endif
#if QUALITY == 0
#define STEPS 56
#elif QUALITY == 1
#define STEPS 80
#else
#define STEPS 110
#endif

const float PI = 3.14159265;

// ---------------------------------------------------------------- small helpers
float smin(float a, float b, float k) {
    float h = clamp(0.5 + 0.5 * (b - a) / k, 0.0, 1.0);
    return mix(b, a, h) - k * h * (1.0 - h);
}
float smax(float a, float b, float k) { return -smin(-a, -b, k); }
float sdEll(vec3 p, vec3 r) {
    float k0 = length(p / r);
    float k1 = length(p / (r * r));
    return k0 * (k0 - 1.0) / k1;
}
float sdCone(vec3 p, vec3 a, vec3 b, float r1, float r2) {
    vec3 ba = b - a, pa = p - a;
    float h = clamp(dot(pa, ba) / dot(ba, ba), 0.0, 1.0);
    return length(pa - ba * h) - mix(r1, r2, h);
}
// tapered strand through four points, for curling locks
float sdCurl(vec3 p, vec3 a, vec3 b, vec3 c, vec3 d, float r) {
    float k = smin(sdCone(p, a, b, r, r * 0.7), sdCone(p, b, c, r * 0.7, r * 0.4), r * 0.4);
    return smin(k, sdCone(p, c, d, r * 0.4, r * 0.05), r * 0.25);
}
// tapered curved strand a -> b -> c (two cones joined smoothly)
float sdLock(vec3 p, vec3 a, vec3 b, vec3 c, float r) {
    return smin(sdCone(p, a, b, r, r * 0.6), sdCone(p, b, c, r * 0.6, r * 0.08), r * 0.5);
}
// flame tuft: a flattened tapering strand a -> b -> c, thickness squashed along z
float sdFlame(vec3 p, vec3 a, vec3 b, vec3 c, float r) {
    vec3 sq = vec3(1.0, 1.0, 2.2);
    return sdLock(p * sq, a * sq, b * sq, c * sq, r) / 2.2;
}
// tuft: narrow root, full belly, long point (a flame shape), flattened along z
float sdTuft(vec3 p, vec3 a, vec3 b, vec3 c, float r) {
    vec3 sq = vec3(1.0, 1.0, 2.2);
    p *= sq; a *= sq; b *= sq; c *= sq;
    return smin(sdCone(p, a, b, r * 0.35, r), sdCone(p, b, c, r, r * 0.04), r * 0.6) / 2.2;
}
float h21(vec2 p) {
    p = fract(p * vec2(123.34, 456.21));
    p += dot(p, p + 45.32);
    return fract(p.x * p.y);
}
vec2 dmin(vec2 a, vec2 b) { return a.x < b.x ? a : b; }

// ---------------------------------------------------------------- scene state (set once per pixel)
vec3 gEye;            // viewer eye, screen-height units
vec3 gHeadP;          // head pivot (world)
mat3 gHeadM;          // world -> head
// The body is a chain of circular arcs joined with matching tangents (rolled a little to twist in
// depth): it rises from behind the head, loops round the pearl clockwise and ends in a curled tail at
// top left. The table below is computed once, offline, from this list (radius, sweep, roll), starting
// at (0, 0.02, -0.55) heading (0, 1, -0.2), first bend to the right, back fin on the outer side:
//   (0.70 0.45 0) (0.30 1.90 0) (0.60 1.00 0.1) (0.34 1.45 -0.1) (2.50 0.28 0) (0.36 1.50 0.1)
//   (0.30 0.90 pi) (0.10 3.00 0)
// Per arc: AC circle centre; AM world -> arc frame (x: centre to arc middle, y: tangent at the
// middle, z: binormal); AP radius, half sweep, arc length at the start, back-fin angle; AB bounds.
// Constant tables keep this out of the per-pixel work (building it per pixel cost ~2 ms at 1600x1000).
const int NARC = 8;
const vec3 AC[NARC] = vec3[NARC](
    vec3(0.70000, 0.02000, -0.55000),
    vec3(0.33982, 0.19061, -0.58412),
    vec3(0.13111, -0.02835, -0.60142),
    vec3(0.38427, -0.07491, -0.54327),
    vec3(0.56688, 2.06481, -0.77539),
    vec3(-0.19768, 0.07346, -0.57896),
    vec3(-0.82893, 0.26613, -0.57714),
    vec3(-0.66538, 0.37645, -0.60997));
const mat3 AM[NARC] = mat3[NARC](
    mat3(-0.97479, 0.22311, 0.00000, 0.21877, 0.95586, -0.19612, -0.04375, -0.19117, -0.98058),
    mat3(-0.16997, 0.98545, 0.00000, 0.96631, 0.16667, -0.19612, -0.19326, -0.03333, -0.98058),
    mat3(0.95471, 0.28916, 0.07015, 0.29602, -0.94690, -0.12549, 0.03014, 0.14057, -0.98961),
    mat3(0.59723, -0.80159, -0.02768, -0.79917, -0.59178, -0.10547, 0.06817, 0.08511, -0.99404),
    mat3(-0.22270, -0.97449, -0.02768, -0.96877, 0.22439, -0.10547, 0.10899, 0.00333, -0.99404),
    mat3(-0.89410, -0.44340, -0.06313, -0.42429, 0.88370, -0.19759, 0.14340, -0.14988, -0.97825),
    mat3(0.98520, -0.15937, 0.06313, 0.14419, 0.96962, 0.19759, -0.09271, -0.18556, 0.97825),
    mat3(-0.51275, -0.85621, 0.06313, 0.84736, -0.49288, 0.19759, -0.13806, 0.15481, 0.97825));
const vec4 AP[NARC] = vec4[NARC](
    vec4(0.70000, 0.22500, 0.00000, 3.14159),
    vec4(0.30000, 0.95000, 0.31500, 3.14159),
    vec4(0.60000, 0.50000, 0.88500, 3.04159),
    vec4(0.34000, 0.72500, 1.48500, 3.14159),
    vec4(2.50000, 0.14000, 1.97800, 3.14159),
    vec4(0.36000, 0.75000, 2.67800, 3.04159),
    vec4(0.30000, 0.45000, 3.21800, -0.10000),
    vec4(0.10000, 1.50000, 3.48800, -0.10000));
const vec4 AB[NARC] = vec4[NARC](
    vec4(0.02624, 0.17121, -0.58024, 0.24642),
    vec4(0.29950, 0.41987, -0.62997, 0.34196),
    vec4(0.66888, 0.13839, -0.58444, 0.37999),
    vec4(0.56180, -0.31245, -0.52300, 0.31948),
    vec4(0.01285, -0.34528, -0.50424, 0.43907),
    vec4(-0.47638, -0.05879, -0.53426, 0.34010),
    vec4(-0.54809, 0.30723, -0.60356, 0.22134),
    vec4(-0.69283, 0.42181, -0.61737, 0.20004));
const float BODY_LEN = 3.78800;
const vec3 TAIL_P = vec3(-0.75441, 0.33327, -0.59551), TAIL_T = vec3(0.45090, -0.88011, 0.14867), TAIL_N = vec3(0.89034, 0.43171, -0.14466);


const float HS = 1.40;           // head scale (big enough that the gaze reads from across the room)

float bodyR(float s) {
    float u = s / BODY_LEN;
    float r = mix(0.034, 0.050, smoothstep(0.0, 0.15, u));
    return r * mix(1.0, 0.14, smoothstep(0.58, 1.0, u));
}

// one arc of the body; returns distance and the body coordinates (arc length, angle from the back, radius)
float arcD(vec3 p, int i, out vec3 bc) {
    vec3 q = AM[i] * (p - AC[i]);
    float R = AP[i].x, h = AP[i].y;
    float a = clamp(atan(q.y, q.x), -h, h);
    vec3 ro = vec3(cos(a), sin(a), 0.0);
    vec3 w = q - R * ro;
    float s = AP[i].z + R * (a + h);
    float r = bodyR(s);
    float L = length(w);
    float th = AP[i].w;
    vec3 D = -cos(th) * ro + vec3(0.0, 0.0, sin(th));
    vec3 Sd = cross(D, vec3(-sin(a), cos(a), 0.0));
    float al = dot(w, D) / max(L, 1e-5);
    // dorsal fin: spines leaning back toward the tail
    float sp = fract(s / 0.040);
    float spine = smoothstep(0.90, 0.99, al) * r * 0.45 * sp * smoothstep(1.0, 0.85, sp)
                  * smoothstep(0.95, 0.80, s / BODY_LEN) * smoothstep(0.05, 0.15, s);
    bc = vec3(s, atan(dot(w, Sd), dot(w, D)), r);
    return (L - r - spine) * 0.8;
}

// one leg: shoulder -> elbow -> wrist, four claws fanned out; dir = which way the toes spread
vec2 legD(vec3 p, vec3 sh, vec3 el, vec3 wr, vec3 side) {
    float d = sdCone(p, sh, el, 0.044, 0.032);                  // thick upper leg and forearm; the shoulder stays inside the body
    d = smin(d, sdCone(p, el, wr, 0.032, 0.020), 0.022);
    vec3 fw = normalize(wr - el);
    vec3 sd = normalize(side - fw * dot(side, fw));
    vec3 cu = cross(fw, sd);
    // elbow tuft
    vec3 ub = normalize(el - sh);
    vec2 r = vec2(length(p - el) - 0.09, 6.0);
    if (r.x < 0.02)
        r.x = sdFlame(p, el - ub * 0.01, el + ub * 0.035 - fw * 0.02, el + ub * 0.06 - fw * 0.06 + cu * 0.02, 0.016);
    float cl = length(p - wr) - 0.075;
    if (cl < 0.02) for (int k = 0; k < 4; k++) {
        float an = (float(k) - 1.5) * 0.62;
        vec3 dir = fw * cos(an) + sd * sin(an);
        vec3 b = wr + dir * 0.042;
        d = smin(d, sdCone(p, wr, b, 0.014, 0.009), 0.01);
        cl = min(k == 0 ? 1e5 : cl, sdCone(p, b, b + dir * 0.018 + cu * 0.030, 0.008, 0.001));
    }
    r = dmin(r, vec2(d, 1.5));
    r = dmin(r, vec2(cl, 8.0));
    return r;
}

// mane locks, five per side, four points each (z already doubled: the locks are flattened). Made from
// angle a = -0.75 + 0.48k, length L = 0.11 + 0.018k: root on the head rim, then bends of +0.7 and +1.6 rad.
const vec3 MANE[20] = vec3[20](
    vec3(0.0402, -0.0141, -0.1100), vec3(0.0765, -0.0478, -0.1800), vec3(0.1149, -0.0497, -0.2400), vec3(0.1331, -0.0291, -0.2800),
    vec3(0.0530, 0.0067, -0.1100), vec3(0.1085, -0.0087, -0.1800), vec3(0.1492, 0.0100, -0.2400), vec3(0.1569, 0.0411, -0.2800),
    vec3(0.0538, 0.0304, -0.1100), vec3(0.1180, 0.0441, -0.1800), vec3(0.1494, 0.0845, -0.2400), vec3(0.1408, 0.1199, -0.2800),
    vec3(0.0424, 0.0518, -0.1100), vec3(0.0993, 0.0988, -0.1800), vec3(0.1097, 0.1553, -0.2400), vec3(0.0826, 0.1861, -0.2800),
    vec3(0.0215, 0.0660, -0.1100), vec3(0.0534, 0.1414, -0.1800), vec3(0.0346, 0.2023, -0.2400), vec3(-0.0078, 0.2188, -0.2800));

// head in its own frame (x right, y up, z toward the viewer), head units. Each part sits in its own
// bounding sphere or box and is skipped when that is farther than the nearest surface found so far.
vec2 headD(vec3 q, float best) {
    vec3 a = vec3(abs(q.x), q.y, q.z);
    vec2 r = vec2(best, 0.0);
    // face: skull, snout, brows, cheeks, eyes, jaw, mouth, fangs
    float bnd = length(q - vec3(0.0, -0.005, 0.035)) - 0.165;
    if (bnd < r.x) {
        float d = sdEll(q - vec3(0.0, 0.025, -0.03), vec3(0.070, 0.060, 0.070));          // skull
        d = smin(d, sdEll(q - vec3(0.0, -0.008, 0.07), vec3(0.054, 0.034, 0.085)), 0.03);  // snout
        d = smin(d, sdEll(a - vec3(0.026, 0.004, 0.142), vec3(0.031, 0.021, 0.024)), 0.02); // nose pads
        vec3 bq = a - vec3(0.048, 0.056, 0.040);                                             // brows, raised outside
        bq.xy = mat2(0.906, -0.423, 0.423, 0.906) * bq.xy;
        d = smin(d, sdEll(bq, vec3(0.044, 0.015, 0.030)), 0.015);
        d = smin(d, sdEll(a - vec3(0.060, -0.014, 0.0), vec3(0.036, 0.040, 0.046)), 0.025); // cheeks
        d = smax(d, -sdEll(a - vec3(0.030, 0.026, 0.140), vec3(0.012, 0.007, 0.012)), 0.004); // nostrils, on top
        d = smax(d, -(length(a - vec3(0.046, 0.031, 0.070)) - 0.025), 0.006);              // eye sockets
        d = smax(d, -sdEll(q - vec3(0.0, -0.046, 0.08), vec3(0.048, 0.012, 0.09)), 0.008);  // open mouth
        r = dmin(r, vec2(d, 3.0));
        vec3 jq = q - vec3(0.0, -0.078, 0.035);                                              // lower jaw
        jq.yz = mat2(0.97, 0.24, -0.24, 0.97) * jq.yz;
        r = dmin(r, vec2(sdEll(jq, vec3(0.045, 0.017, 0.068)), 3.5));
        // mouth: a closed cavity (palate down to the jaw) so the open mouth never shows the sky through it
        float mo = sdEll(q - vec3(0.0, -0.051, 0.030), vec3(0.046, 0.023, 0.075));
        mo = min(mo, sdLock(q, vec3(0.0, -0.064, 0.06), vec3(0.0, -0.064, 0.13), vec3(0.0, -0.036, 0.165), 0.011));
        r = dmin(r, vec2(mo, 7.0));
        r = dmin(r, vec2(length(a - vec3(0.046, 0.031, 0.066)) - 0.021, 5.0));             // eyes
        // teeth: roots sunk into the lip and the jaw so none of them floats
        float f = sdCone(a, vec3(0.032, -0.028, 0.116), vec3(0.034, -0.078, 0.124), 0.007, 0.001);   // upper fangs
        f = min(f, sdCone(a, vec3(0.026, -0.084, 0.098), vec3(0.025, -0.054, 0.108), 0.0055, 0.001)); // lower fangs
        f = min(f, sdCone(a, vec3(0.012, -0.034, 0.148), vec3(0.012, -0.058, 0.152), 0.0045, 0.001));
        f = min(f, sdCone(a, vec3(0.022, -0.033, 0.138), vec3(0.023, -0.056, 0.140), 0.0045, 0.001));
        r = dmin(r, vec2(f, 8.0));                                                           // teeth
    } else r.x = min(r.x, bnd + 0.01);
    // antler horns
    bnd = length(a - vec3(0.08, 0.16, -0.10)) - 0.135;
    if (bnd < r.x) {
        vec3 h0 = vec3(0.036, 0.068, -0.040), h1 = vec3(0.075, 0.150, -0.095), h2 = vec3(0.060, 0.240, -0.175);
        float hn = sdCone(a, h0, h1, 0.014, 0.010);
        hn = smin(hn, sdCone(a, h1, h2, 0.010, 0.002), 0.01);
        hn = smin(hn, sdCone(a, mix(h0, h1, 0.75), vec3(0.130, 0.185, -0.070), 0.007, 0.0015), 0.008);
        hn = smin(hn, sdCone(a, mix(h1, h2, 0.45), vec3(0.115, 0.250, -0.120), 0.006, 0.0015), 0.006);
        r = dmin(r, vec2(hn, 4.0));
    } else r.x = min(r.x, bnd + 0.01);
    // brow flames and cheek frills
    bnd = length(a - vec3(0.125, 0.02, -0.02)) - 0.15;
    if (bnd < r.x) {
        float hr = sdFlame(a, vec3(0.068, 0.064, 0.030), vec3(0.105, 0.088, 0.005), vec3(0.125, 0.135, -0.030), 0.014);
        hr = min(hr, sdFlame(a, vec3(0.080, -0.020, 0.000), vec3(0.130, -0.040, -0.030), vec3(0.180, -0.015, -0.060), 0.018));
        hr = min(hr, sdFlame(a, vec3(0.070, -0.055, -0.010), vec3(0.110, -0.100, -0.040), vec3(0.160, -0.100, -0.070), 0.015));
        r = dmin(r, vec2(hr * 0.9, 6.0));
    } else r.x = min(r.x, bnd + 0.01);
    // mane: locks streaming back from the head and curling up like flames
    bnd = length(a - vec3(0.065, 0.085, -0.095)) - 0.19;
    if (bnd < r.x) {
        float hr = 1e5;
        vec3 sa = a * vec3(1.0, 1.0, 2.0);                         // locks are flattened front to back
        for (int k = 0; k < 5; k++)
            hr = min(hr, sdCurl(sa, MANE[k * 4], MANE[k * 4 + 1], MANE[k * 4 + 2], MANE[k * 4 + 3], 0.024 - 0.001 * float(k)) * 0.5);
        r = dmin(r, vec2(hr * 0.9, 6.0));
    } else r.x = min(r.x, bnd + 0.01);
    // beard
    bnd = length(a - vec3(0.03, -0.13, 0.02)) - 0.09;
    if (bnd < r.x) {
        float hr = sdFlame(q, vec3(0.0, -0.092, 0.050), vec3(-0.006, -0.135, 0.045), vec3(0.012, -0.180, 0.040), 0.016);
        hr = min(hr, sdFlame(a, vec3(0.024, -0.088, 0.040), vec3(0.045, -0.120, 0.020), vec3(0.085, -0.135, -0.010), 0.012));
        r = dmin(r, vec2(hr * 0.9, 6.0));
    } else r.x = min(r.x, bnd + 0.01);
    // whiskers: long barbels sweeping out from the upper lip, ends curling up
    vec3 wb = abs(a - vec3(0.26, -0.015, 0.058)) - vec3(0.215, 0.07, 0.085);
    bnd = length(max(wb, 0.0));
    if (bnd < r.x) {
        float x = a.x - 0.052;
        float xc = clamp(x, 0.0, 0.40);
        vec2 wc = vec2(-0.010 - 0.20 * xc + 0.06 * sin(xc * 12.0) + 0.9 * xc * xc * smoothstep(0.25, 0.40, xc)
                       + 0.05 * xc * sin(xc * 9.0 - u_time * 1.3),
                       0.128 - 0.35 * xc);
        float wd = length(vec3(x - xc, q.y - wc.x, q.z - wc.y)) - mix(0.0060, 0.0018, xc / 0.40);
        r = dmin(r, vec2(wd * 0.55, 6.0));
    } else r.x = min(r.x, bnd + 0.01);
    return r;
}

// legs, placed along the body loop
vec2 legsD(vec3 p) {
    vec2 r = vec2(1e5, 0.0);
    vec3 ap = vec3(abs(p.x), p.yz);                       // the front legs are a mirrored pair
    if (length(ap - vec3(0.18, 0.0, -0.49)) < 0.30)
        r = dmin(r, legD(ap, vec3(0.04, 0.10, -0.58), vec3(0.23, 0.07, -0.52), vec3(0.33, -0.07, -0.40), vec3(0.6, 0.6, 0.5)));
    if (length(p - vec3(0.45, -0.34, -0.47)) < 0.28)
        r = dmin(r, legD(p, vec3(0.30, -0.40, -0.52), vec3(0.46, -0.26, -0.46), vec3(0.58, -0.37, -0.42), vec3(0.3, -1.0, 0.2)));
    if (length(p - vec3(-0.62, -0.12, -0.48)) < 0.28)
        r = dmin(r, legD(p, vec3(-0.53, -0.10, -0.55), vec3(-0.64, -0.24, -0.47), vec3(-0.75, -0.17, -0.42), vec3(0.0, -1.0, 0.2)));
    return r;
}

// full scene; mat: 1 body, 1.5 leg, 3 head, 3.5 jaw, 4 horn, 5 eye, 6 hair, 7 mouth, 8 teeth and claws
vec2 map(vec3 p, out vec3 bc) {
    vec2 r = vec2(1e5, 0.0);
    bc = vec3(0.0);
    for (int i = 0; i < NARC; i++) {
        float bs = length(p - AB[i].xyz) - AB[i].w;
        if (bs > r.x) continue;
        vec3 c;
        float d = arcD(p, i, c);
        if (d < r.x) { r = vec2(d, 1.0); bc = c; }
    }
    if (length(p - TAIL_P) < 0.20) {                          // flame tuft on the tail tip
        float tf = 1e5;
        vec3 b = TAIL_P + TAIL_T * 0.05 + TAIL_N * 0.01;
        tf = sdTuft(p, TAIL_P - TAIL_T * 0.01, b, b + TAIL_T * 0.03 + TAIL_N * 0.07, 0.026);
        tf = min(tf, sdTuft(p, TAIL_P, b + TAIL_T * 0.02, b + TAIL_T * 0.10 - TAIL_N * 0.01, 0.020));
        tf = min(tf, sdTuft(p, TAIL_P, b + TAIL_N * 0.03, b - TAIL_T * 0.01 + TAIL_N * 0.12, 0.018));
        r = dmin(r, vec2(tf, 6.0));
    }
    vec2 lg = legsD(p);
    r.x = smin(r.x, lg.x, 0.012);
    if (lg.x < r.x + 0.01) r.y = lg.y;
    vec3 hp = p - gHeadP;
    float hb = length(hp) - 0.50 * HS;
    if (hb < r.x) {
        vec2 h = headD(gHeadM * hp / HS, r.x / HS);
        h.x *= HS;
        if (h.y > 0.0) r = h; else r.x = min(r.x, h.x);
    } else {
        r.x = min(r.x, max(hb, 0.02));
    }
    return r;
}
float mapD(vec3 p) { vec3 c; return map(p, c).x; }

vec3 calcN(vec3 p, float e) {
    vec2 k = vec2(1.0, -1.0);
    return normalize(k.xyy * mapD(p + k.xyy * e) + k.yyx * mapD(p + k.yyx * e) +
                     k.yxy * mapD(p + k.yxy * e) + k.xxx * mapD(p + k.xxx * e));
}

// soft shadow toward the key light (QUALITY 1+): a short march, 14 or 24 samples
float calcShadow(vec3 p, vec3 l) {
#if QUALITY == 0
    return 1.0;
#else
    float res = 1.0, t = 0.01;
    for (int i = 0; i < (QUALITY == 1 ? 14 : 24); i++) {
        float h = mapD(p + l * t);
        res = min(res, 10.0 * h / t);
        t += clamp(h, 0.012, 0.08);
        if (res < 0.02 || t > 0.5) break;
    }
    return clamp(res, 0.0, 1.0);
#endif
}

float calcAO(vec3 p, vec3 n) {
    float o = 0.0, w = 1.0;
    for (int i = 1; i <= (QUALITY == 0 ? 2 : 3); i++) {
        float h = 0.015 * float(i * i);
        o += (h - mapD(p + n * h)) * w;
        w *= 0.6;
    }
    return clamp(1.0 - 3.5 * o, 0.0, 1.0);
}

// ---------------------------------------------------------------- auspicious clouds (flat carved layers)
// 2D distance to one cloud bank: round lobes on a base, spiral curls, a tapering streamer
float cloud2(vec2 p, float seed, out float curl) {
    float d = 1e5;
    curl = 0.0;
    float best = 1e5;
    vec3 bl = vec3(0.0, 0.0, 1.0);                                 // nearest lobe: offset, radius
    for (int i = 0; i < 4; i++) {
        float fi = float(i);
        vec3 lb = vec3(-0.17 + fi * 0.115, 0.035 * sin(fi * 2.1 + seed), 0.085 - 0.012 * abs(fi - 1.3));
        vec2 v = p - lb.xy;
        float l = length(v) - lb.z;
        d = smin(d, l, 0.02);
        if (l < best) { best = l; bl = vec3(v, lb.z); }
    }
    float rr = length(bl.xy) / bl.z;
    if (rr < 0.95) {                                               // spiral curl carved in that lobe
        float sp = fract(rr * 2.0 + atan(bl.y, bl.x) / (2.0 * PI));
        curl = (1.0 - smoothstep(0.05, 0.12, abs(sp - 0.5))) * smoothstep(0.92, 0.7, rr) * smoothstep(0.05, 0.25, rr);
    }
    // streamer trailing to the right, thinning to a point
    float u = clamp((p.x - 0.10) / 0.42, 0.0, 1.0);
    float sy = p.y + 0.055 - 0.03 * sin(u * 3.0 + seed);
    d = smin(d, length(vec2(p.x - 0.10 - u * 0.42, sy)) - 0.032 * (1.0 - u), 0.03);
    return d;
}

// cloud layer: colour (rgb) and coverage (a) for world point xy on the layer plane
vec4 cloudLayer(vec2 xy, int layer, vec3 lit, vec3 shade, vec3 line) {
    float d = 1e5, curl = 0.0;
    for (int i = 0; i < 3; i++) {
        vec4 c;   // x, y, scale, flip
        if (layer == 0) {
            c = i == 0 ? vec4(-0.70, -0.43, 1.10, 1.0) : (i == 1 ? vec4(0.74, -0.46, 1.20, -1.0) : vec4(1.05, 0.40, 0.9, -1.0));
        } else if (layer == 1) {
            c = i == 0 ? vec4(-0.62, -0.30, 0.80, -1.0) : (i == 1 ? vec4(0.52, 0.44, 0.80, 1.0) : vec4(-0.92, 0.18, 0.75, 1.0));
        } else {
            c = i == 0 ? vec4(0.82, 0.40, 1.3, -1.0) : (i == 1 ? vec4(-0.25, 0.55, 1.1, 1.0) : vec4(0.20, -0.60, 1.3, -1.0));
        }
        vec2 lp = (xy - c.xy) / c.z;
        lp.x *= c.w;
        float cu = 0.0;
        vec2 bx = abs(lp - vec2(0.13, -0.02)) - vec2(0.42, 0.16);    // skip banks far from this point
        float di = length(max(bx, 0.0)) * c.z + 0.01;
        if (di < 0.02) di = cloud2(lp, float(i + layer * 3), cu) * c.z;
        if (di < d) { d = di; curl = cu; }
    }
    float a = 1.0 - smoothstep(-0.0015, 0.0015, d);
    float body = smoothstep(-0.08, 0.0, d);                      // 0 deep inside, 1 at the edge
    vec3 col = mix(lit, shade, body * 0.8);
    col = mix(col, line, curl * 0.7);
    col = mix(col, line, 1.0 - smoothstep(0.0025, 0.0055, abs(d + 0.006)));   // inlay outline
    return vec4(col, a);
}

// overlapping scales, free edge toward the tail: returns (distance from the scale root / radius, random)
vec2 scales(vec2 g) {
    vec2 best = vec2(1.0, 0.0);
    float bx = 1e5;
    for (int k = 0; k < 4; k++) {
        vec2 c = k < 2 ? floor(g) + 0.5 : floor(g + 0.5);
        c.x -= float(k - (k / 2) * 2);                            // the cell itself and the one toward the head
        float e = length(g - c) / 0.64;
        if (e < 1.0 && c.x < bx) { bx = c.x; best = vec2(e * step(c.x, g.x) + (1.0 - step(c.x, g.x)) * e * 0.5, h21(c)); }
    }
    return best;
}

// ---------------------------------------------------------------- main
void main() {
    float asp = u_res.x / u_res.y;
    vec2 sp = (gl_FragCoord.xy - 0.5 * u_res) / u_res.y;     // point on the screen plane
    float trk = clamp(u_track, 0.0, 1.0);
    gEye = mix(vec3(0.0, 0.0, 2.2), u_view, trk);
    gEye.z = max(gEye.z, 0.4);
    vec3 ro = gEye;
    vec3 rd = normalize(vec3(sp, 0.0) - ro);
    vec3 inv = 1.0 / rd;
    float t0 = -ro.z * inv.z;                                   // ray reaches the glass

    // palette
    vec3 bg = u_bg, jade = u_c2, gold = u_c3, glow = u_c1;
    float lum = dot(bg, vec3(0.299, 0.587, 0.114));
    float dark = 1.0 - smoothstep(0.35, 0.6, lum);
    vec3 lacq = mix(vec3(0.36, 0.05, 0.04), gold * 0.5, 0.25);
    vec3 skyC = mix(bg * 0.97, bg + glow * 0.06 + 0.02, dark);

    // head turns to look at the eye (limited to 0.75 rad of yaw, 0.5 rad of pitch), the eyes do the rest.
    // Built from sines only, no atan: in the test VM's GL driver atan(0.0, z) came out as a wrong angle,
    // so the straight-on still pose (eye x exactly 0) showed the head turned fully to one side.
    gHeadP = vec3(0.0, 0.05, -0.36);
    vec3 f = normalize(gEye - gHeadP);                      // f.z > 0 always (eye z >= 0.4, head z < 0)
    float sinY = clamp(f.x / max(length(f.xz), 1e-5), -0.681639, 0.681639);  // sin(yaw), |yaw| <= 0.75
    float sinP = clamp(f.y, -0.479426, 0.479426);                             // sin(pitch), |pitch| <= 0.5
    float cosP = sqrt(1.0 - sinP * sinP);
    vec3 fw = vec3(sinY * cosP, sinP, sqrt(1.0 - sinY * sinY) * cosP);
    vec3 rt = normalize(cross(vec3(0.0, 1.0, 0.0), fw));
    vec3 up = cross(fw, rt);
    gHeadM = transpose(mat3(rt, up, fw));

    // window frame on the glass
    float bw = 0.030, zr = 0.07;
    vec2 hw = vec2(0.5 * asp - bw, 0.5 - bw);
    vec3 col;
    if (abs(sp.x) > hw.x || abs(sp.y) > hw.y) {
        float e = min(0.5 * asp - abs(sp.x), 0.5 - abs(sp.y));
        col = lacq * (0.45 + 0.55 * smoothstep(0.0, bw, e)) * (0.9 + 0.2 * (sp.y + 0.5));
        col = mix(col, gold * 1.1, (1.0 - smoothstep(0.0015, 0.0035, abs(e - bw + 0.007))));
        col = mix(col, gold * 0.7, (1.0 - smoothstep(0.0008, 0.002, abs(e - 0.006))) * 0.7);
        o = vec4(col + (h21(gl_FragCoord.xy) - 0.5) / 255.0, 1.0);
        return;
    }

    // reveal: the inner sides of the window, from the glass back to depth zr
    float tx = ((rd.x > 0.0 ? hw.x : -hw.x) - ro.x) * inv.x;
    float ty = ((rd.y > 0.0 ? hw.y : -hw.y) - ro.y) * inv.y;
    float tr = (-zr - ro.z) * inv.z;
    float tSide = min(tx, ty);
    if (tSide < tr) {
        vec3 pw = ro + rd * tSide;
        float dep = -pw.z / zr;
        float shade = tx < ty ? (rd.x > 0.0 ? 0.75 : 0.95) : (rd.y > 0.0 ? 0.55 : 1.05);
        col = lacq * shade * mix(1.0, 0.45, dep);
        o = vec4(col + (h21(gl_FragCoord.xy) - 0.5) / 255.0, 1.0);
        return;
    }
    vec3 pr = ro + rd * tr;                                       // where the ray leaves the window
    float edgeR = min(hw.x - abs(pr.x), hw.y - abs(pr.y));

    // sky far behind
    float zb = -1.6;
    float tb = (zb - ro.z) * inv.z;
    vec3 pb = ro + rd * tb;
    float g = length(pb.xy - vec2(0.0, 0.08));
    col = skyC * (1.0 + mix(0.12, 0.6, dark) * exp(-g * g * 2.0));
    col += glow * (0.10 + 0.08 * dark) * exp(-g * g * 4.0);
    col = mix(col, mix(skyC, jade, 0.15) * 1.25, smoothstep(0.1, -0.9, pb.y) * 0.5);      // low mist

    vec3 fogC = mix(skyC, glow, 0.08) * 1.15;
    float fogK = 0.75;
    vec3 cLit = mix(mix(bg, vec3(0.92, 0.94, 0.95), 0.62), glow, 0.15);
    vec3 cShade = mix(bg, glow, 0.30) * 1.1 + jade * 0.06;
    vec3 cLine = mix(gold, vec3(1.0, 0.9, 0.6), 0.2);

    // clouds: three flat carved layers
    float zl[3];
    zl[0] = -0.11; zl[1] = -0.52; zl[2] = -1.15;
    float tl[3];
    vec4 cc[3];
    for (int k = 0; k < 3; k++) {
        tl[k] = (zl[k] - ro.z) * inv.z;
        vec3 pk = ro + rd * tl[k];
        float fk = float(k);
        cc[k] = cloudLayer(pk.xy, k, cLit * (1.0 - 0.18 * fk), cShade * (1.0 - 0.15 * fk), cLine * (1.0 - 0.25 * fk));
        cc[k].rgb = mix(cc[k].rgb, fogC, 1.0 - exp(fogK * 0.8 * zl[k]));
    }
    col = mix(col, cc[2].rgb, cc[2].a);

    // pearl (analytic sphere) below the chin
    vec3 pc = vec3(0.0, -0.250, -0.30);
    float pR = 0.036;
    vec3 oc = ro - pc;
    float pb2 = dot(oc, rd);
    float ph = pb2 * pb2 - dot(oc, oc) + pR * pR;
    float tP = ph > 0.0 ? -pb2 - sqrt(ph) : 1e5;
    float pMiss = length(oc - rd * pb2);                          // closest approach, for the glow

    // dragon: march only inside its bounding box and in front of opaque cloud
    float tmax = min(tb, cc[1].a > 0.5 ? tl[1] : 1e5);
    tmax = min(tmax, cc[0].a > 0.5 ? tl[0] : 1e5);
    tmax = min(tmax, tP);
    vec3 bmin = vec3(-0.82, -0.56, -0.80), bmax = vec3(0.82, 0.62, -0.10);
    vec3 ta = (bmin - ro) * inv, tbb = (bmax - ro) * inv;
    vec3 tn = min(ta, tbb), tf = max(ta, tbb);
    float tin = max(max(tn.x, tn.y), max(tn.z, tr));
    float tout = min(min(tf.x, tf.y), min(tf.z, tmax));
    float t = tin;
    float hit = -1.0;
    float pxw = 1.0 / u_res.y;
    vec3 bc;
    vec2 m = vec2(0.0);
    int steps = 0;
    if (tin < tout) {
        for (int i = 0; i < STEPS; i++) {
            steps++;
            m = map(ro + rd * t, bc);
            float eps = 0.6 * pxw * t / t0;
            if (m.x < eps) { hit = t; break; }
            t += m.x;
            if (t > tout) break;
        }
    }
    float tHit = hit > 0.0 ? hit : 1e5;
    if (tHit > tl[1]) col = mix(col, cc[1].rgb, cc[1].a);

    vec3 L = normalize(vec3(-0.45, 0.75, 0.55));
    vec3 Lr = normalize(vec3(0.5, 0.6, -0.6));
    if (hit > 0.0) {
        vec3 p = ro + rd * hit;
        vec3 n = calcN(p, 0.0006);
        vec3 v = -rd;
        float mat = m.y;
        vec3 alb;
        float spec = 0.4, rough = 32.0, sss = 0.0, emi = 0.0;
        vec3 bellyC = mix(gold * 0.8, mix(gold, vec3(1.0, 0.92, 0.7), 0.4), 0.6);
        vec3 hairC = mix(gold * 1.15, vec3(0.80, 0.20, 0.08), 0.35);
        if (mat < 1.2) {
            // body: jade scales, gold belly plates
            float s = bc.x, ang = bc.y, r = bc.z;
            float belly = smoothstep(2.0, 2.3, abs(ang));
            vec2 sc = scales(vec2(s / max(0.5 * r, 0.016), ang * 2.2));
            float edge = smoothstep(0.80, 0.97, sc.x);
            vec3 scaleC = mix(jade * 0.75, jade * 1.25, smoothstep(0.2, 0.85, sc.x));
            scaleC = mix(scaleC, mix(jade * 0.35, gold * 0.6, 0.4), edge);
            scaleC *= 0.92 + 0.16 * sc.y;
            float band = smoothstep(0.0, 0.2, fract(s / 0.026)) * smoothstep(1.0, 0.85, fract(s / 0.026));
            alb = mix(scaleC, bellyC * mix(0.65, 1.0, band), belly);
            float fin = smoothstep(0.84, 0.93, cos(ang));
            alb = mix(alb, hairC, fin);
            spec = mix(0.55, 0.2, belly);
            rough = 48.0;
            sss = 1.0 - belly;
        } else if (mat < 2.0) {
            vec2 sc = scales(p.xy * 70.0 + p.z * 30.0);
            alb = mix(jade * 0.8, jade * 1.2, smoothstep(0.2, 0.85, sc.x));
            alb = mix(alb, jade * 0.4 + gold * 0.2, smoothstep(0.8, 0.97, sc.x));
            alb = mix(alb, bellyC, smoothstep(0.2, -0.6, n.y) * 0.6);
            sss = 0.6;
        } else if (mat < 3.2) {
            vec3 lq = gHeadM * (p - gHeadP) / HS;
            vec3 la = vec3(abs(lq.x), lq.yz);
            vec2 sc = scales(vec2(lq.z * 55.0, lq.x * 55.0));
            alb = mix(jade * 0.85, jade * 1.2, smoothstep(0.2, 0.9, sc.x));
            alb = mix(alb, jade * 0.5, smoothstep(0.85, 0.98, sc.x) * smoothstep(0.0, 0.04, lq.y) * 0.7);
            alb = mix(alb, bellyC, smoothstep(-0.03, -0.07, lq.y) * 0.8);
            vec3 bq = la - vec3(0.048, 0.056, 0.040);
            bq.xy = mat2(0.906, -0.423, 0.423, 0.906) * bq.xy;
            alb = mix(alb, hairC * 1.1, smoothstep(0.006, -0.002, sdEll(bq, vec3(0.044, 0.015, 0.030))));
            float er = length(la - vec3(0.046, 0.031, 0.066));
            alb *= mix(0.35, 1.0, smoothstep(0.022, 0.03, er));
            vec2 nv = la.xy - vec2(0.030, 0.010);                       // curl on each side of the nose
            float nr = length(nv) / 0.020;
            float nsp = abs(fract(nr * 1.6 - atan(nv.y, nv.x) / (2.0 * PI)) - 0.5);
            alb = mix(alb, hairC, smoothstep(0.12, 0.04, nsp) * smoothstep(1.05, 0.9, nr) * step(0.125, la.z) * 0.8);
            spec = 0.5; rough = 40.0; sss = 0.8;
        } else if (mat < 3.7) {
            alb = mix(bellyC, jade, 0.25);
            emi = 0.10;                                                   // the pearl below lights the jaw
        } else if (mat < 4.5) {
            alb = mix(gold, vec3(0.96, 0.90, 0.75), 0.45);
            spec = 0.6;
        } else if (mat < 5.5) {
            // eye: pupil and iris aim at the viewer's eye
            vec3 lp = gHeadM * (p - gHeadP) / HS;
            vec3 ec = vec3(sign(lp.x) * 0.046, 0.031, 0.066);
            vec3 ecw = gHeadP + transpose(gHeadM) * (ec * HS);
            vec3 en = normalize(p - ecw);
            vec3 look = normalize(gEye - ecw);
            float c = dot(en, look);
            alb = mix(vec3(1.0, 0.82, 0.35), gold * 1.3, 0.25);
            alb = mix(alb, vec3(0.75, 0.25, 0.05), smoothstep(0.70, 0.84, c));
            alb = mix(alb, vec3(0.02, 0.01, 0.01), smoothstep(0.90, 0.92, c));
            alb *= mix(0.5, 1.0, smoothstep(0.2, 0.6, c));
            spec = 1.5; rough = 160.0;
        } else if (mat < 6.5) {
            vec3 lq = gHeadM * (p - gHeadP) / HS;
            float rr = length(lq.xy);
            // flame hair: lacquer red at the root, orange, then pale gold tips that glow a little
            float streak = 0.5 + 0.5 * sin(atan(lq.y, abs(lq.x)) * 140.0 + rr * 24.0);
            float u = smoothstep(0.06, 0.27, rr);
            float dT = length(p - TAIL_P);
            if (dT < 0.2) u = smoothstep(0.0, 0.12, dT);                   // tail tuft: red root, gold tips
            vec3 root = mix(vec3(0.50, 0.07, 0.05), gold, 0.15);
            vec3 midC = mix(gold, vec3(1.0, 0.42, 0.10), 0.55);
            vec3 tip = mix(gold, vec3(1.0, 0.92, 0.66), 0.55);
            alb = u < 0.5 ? mix(root, midC, u * 2.0) : mix(midC, tip, u * 2.0 - 1.0);
            alb *= 0.85 + 0.25 * streak;
            emi = 0.10 + 0.30 * u * u;
            spec = 0.35; sss = 0.5;
        } else if (mat < 7.5) {
            alb = vec3(0.55, 0.08, 0.07);
            spec = 0.4; emi = 0.15;                                       // lit from inside by the pearl
        } else {
            alb = vec3(0.96, 0.93, 0.84);
            spec = 0.8; emi = 0.12;
        }
        float dif = clamp(dot(n, L), 0.0, 1.0);
        float wrap = clamp(dot(n, L) * 0.5 + 0.5, 0.0, 1.0);
        float ao = calcAO(p, n);
        // no shadow march where the surface faces away from the key light anyway (dif = 0 there): about 2% of the frame
        float shd = (mat > 4.5 && mat < 5.5) || dif <= 0.0 ? 1.0 : calcShadow(p + n * 0.003, L);
        dif *= shd;
        float fr = pow(clamp(1.0 - dot(n, v), 0.0, 1.0), 3.0);
        float rim = fr * clamp(dot(n, Lr) + 0.5, 0.0, 1.0);
        vec3 hv = normalize(L + v);
        float sp2 = pow(clamp(dot(n, hv), 0.0, 1.0), rough) * spec * dif;
        vec3 amb = mix(bg * 0.8 + 0.04, glow * 0.45 + 0.04, 0.5 + 0.5 * n.y);
        vec3 key = vec3(1.0, 0.94, 0.82) * 1.15;
        vec3 c = alb * (key * mix(dif, wrap * 0.8, sss * 0.35) + amb * 0.7) * mix(0.3, 1.0, ao);
        c += jade * 0.25 * sss * wrap * (1.0 - dif) * ao;                     // light through jade
        c += sp2 * key;
        c += rim * mix(glow, vec3(1.0), 0.35) * 0.6 * ao;
        c += fr * mix(skyC * 2.0, glow, 0.5) * 0.35 * ao * (mat > 5.5 ? 0.3 : 1.0);     // sky caught in the glaze
        // pearl light from below
        vec3 tp = pc - p;
        float pd = length(tp);
        c += alb * glow * 0.6 * clamp(dot(n, tp / pd), 0.0, 1.0) * 0.02 / (pd * pd + 0.01);
        c += alb * emi;                                                       // flame hair glows
        c = mix(c, fogC, 1.0 - exp(-fogK * max(-p.z - 0.2, 0.0)));
        col = c;
    }
    // pearl
    if (tP < tHit) {
        vec3 p = ro + rd * tP;
        vec3 n = (p - pc) / pR;
        float fr = pow(1.0 - clamp(dot(n, -rd), 0.0, 1.0), 2.0);
        vec3 pcol = mix(vec3(1.0, 0.97, 0.90), glow, 0.30) * (0.70 + 0.22 * n.y);   // not blown out: the swirl shows
        float sw = sin(atan(n.y, n.x) * 2.0 + acos(clamp(n.z, -1.0, 1.0)) * 5.0);
        pcol = mix(pcol, glow * 1.3, fr * 0.8 + 0.22 * sw);
        pcol += pow(clamp(dot(reflect(rd, n), L), 0.0, 1.0), 60.0);
        col = pcol;
    }
    // pearl glow and flame wisps (drawn around it, rising)
    vec3 pv = (oc - rd * pb2) / pR;                               // offset from the pearl, pearl radii
    float pa = atan(pv.x, pv.y);                                  // 0 = straight up
    float pl = length(pv.xy);
    // pointed tongues that lean as they rise (the angle twists with distance), not round petals
    float tw = pa + 0.30 * (pl - 1.0) * sign(pv.x);
    float flen = 1.30 + 1.05 * pow(abs(cos(pa * 0.5)), 3.0) * (0.45 + 0.55 * pow(abs(sin(tw * 3.5 + 0.4 + 0.6 * sin(u_time * 2.3))), 3.0));
    float flame = smoothstep(flen, flen - 0.30, pl) * smoothstep(0.9, 1.05, pl);
    float pvis = tHit > -pb2 ? 1.0 : 0.0;
    vec3 flameC = mix(mix(gold, vec3(1.0, 0.35, 0.1), 0.45), vec3(1.0, 0.85, 0.5), smoothstep(flen, 1.0, pl));
    col = mix(col, flameC, flame * 0.85 * pvis);
    float pg = exp(-pMiss * pMiss / 0.006);
    col += mix(glow, vec3(1.0), 0.3) * 0.30 * pg * mix(0.3, 1.0, pvis) * (tP < tHit ? 0.3 : 1.0);
    // near cloud
    col = mix(col, cc[0].rgb, cc[0].a);
    // the window frame shades the space behind it a little
    col *= mix(0.55, 1.0, smoothstep(0.0, 0.10, edgeR));
    col += (h21(gl_FragCoord.xy) - 0.5) / 255.0;
    o = vec4(clamp(col, 0.0, 1.0), 1.0);
#ifdef SHOWSTEPS
    o = vec4(vec3(float(steps) / float(STEPS)), 1.0);
#endif
}
