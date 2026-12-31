// Glow Field: the whole screen as a lit glass box. A neon frame glows on the glass, three more frames sit
// deeper inside the screen like a corridor of light, a faint grid of light is ruled on the inside walls, and a
// soft haze of the accent colours fills the back wall.
// Colours run round each frame from u_c1 to u_c2 to u_c3 over u_bg, as in the "Neon edge glow" screen effect.
//
// Styles (the integrator puts "#define GLOW_STYLE n" in front of this file; default 0):
//   0 still   - nothing moves, even when motion is on.
//   1 spin    - the colours travel slowly round every frame, deeper frames a little behind.
//   2 breathe - a slow brighten-and-fade wave runs from the glass into the depth.
//   3 chase   - two bright comets run round each frame; the haze drifts.
// When u_time does not advance (motion off) every style is one finished still picture.
//
// Viewer tracking (shared contract): u_view is the viewer's eye relative to the screen centre in screen
// heights (x right, y up, z toward the viewer), u_track is 0 or 1. Every layer is projected from the eye onto
// the glass, so when the viewer moves the deep frames and the back wall slide against the glass frame and the
// box looks recessed into the screen. With u_track = 0 the eye is fixed straight on at (0, 0, 2.2), so the
// picture is the same still pose whatever u_view holds.
//
// Cost per pixel: 1 box wall test, 4 rounded-rectangle distances, 14 exp, 5 atan, 2 value-noise lookups
// (8 hashes), a 2-axis grid (2 fract, 1 fwidth), no loops, no texture reads. About 215 ALU operations;
// measured in WebGL2 on the development computer (minus an empty shader's time): ~0.45 ms at 1920x1080, ~1.0 ms
// at 2560x1600, no slower than before the grid within noise; estimated 1-3 ms per 2560x1600 frame on the
// laptop's integrated GPU (not measured there). A still look draws one frame and then costs
// nothing; with tracking on it draws only when a new viewer position arrives.

#ifndef GLOW_STYLE
#define GLOW_STYLE 0
#endif

const float TAU = 6.2831853;
const vec3 EYE_STILL = vec3(0.0, 0.0, 2.2);
const float BACK = 1.0;            // depth of the back wall, in screen heights behind the glass

// Colour wheel round a frame: u_c1 -> u_c2 -> u_c3 -> back to u_c1.
vec3 gf_wheel(float p) {
    float k = fract(p) * 3.0;
    return k < 1.0 ? mix(u_c1, u_c2, k) : (k < 2.0 ? mix(u_c2, u_c3, k - 1.0) : mix(u_c3, u_c1, k - 2.0));
}

float gf_hash(vec2 p) {
    p = mod(p, 97.0);
    return fract(sin(p.x * 41.37 + p.y * 289.11) * 17923.71);
}

float gf_noise(vec2 p) {
    vec2 i = floor(p);
    vec2 f = p - i;
    f = f * f * (3.0 - 2.0 * f);
    float a = gf_hash(i);
    float b = gf_hash(i + vec2(1.0, 0.0));
    float c = gf_hash(i + vec2(0.0, 1.0));
    float d = gf_hash(i + vec2(1.0, 1.0));
    return mix(mix(a, b, f.x), mix(c, d, f.x), f.y);
}

// Where the eye's ray through screen point p meets the plane `depth` behind the glass.
vec2 gf_project(vec2 p, vec3 eye, float depth) {
    return p + (p - eye.xy) * (depth / eye.z);
}

// Signed distance to a rounded rectangle of half size b.
float gf_rect(vec2 q, vec2 b, float r) {
    vec2 d = abs(q) - b + r;
    return length(max(d, 0.0)) + min(max(d.x, d.y), 0.0) - r;
}

// One neon frame: a bright core line plus a wide soft bloom, coloured round its length.
// i is the layer number (0 glass ... 3 deepest) and only shifts the motion phase.
vec3 gf_frame(vec2 q, vec2 b, float core, float bloom, float i, float t) {
    float sd = abs(gf_rect(q, b, 0.035));
    float g = exp(-sd / core);
    float h = exp(-sd / bloom);
    float p = atan(q.y / b.y, q.x / b.x) / TAU + 0.5;
    float amp = 1.0;
    float bloom_amp = -1.0;
#if GLOW_STYLE == 1
    p += t * 0.05 * (1.0 - 0.12 * i);
#elif GLOW_STYLE == 2
    // Phase 3.77 puts the glass frame at full brightness at t = 8, the still time Moon Mirror uses.
    amp = 0.7 + 0.3 * sin(t * 1.3 - i * 0.9 + 3.77);
#elif GLOW_STYLE == 3
    // The comet lives on the core line; the bloom follows a smooth version of it so no seam shows in the haze.
    float c = fract(p * 2.0 - t * 0.11 + i * 0.13);
    float tail = c * c * c * c * c * c;
    float glow = 0.5 + 0.5 * cos(TAU * (c - 0.93));
    amp = 0.45 + 1.0 * tail * (1.0 - smoothstep(0.965, 1.0, c));
    bloom_amp = 0.35 + 0.65 * glow * glow * glow;
#endif
    vec3 col = gf_wheel(p + i * 0.08);
    col = mix(col, vec3(1.0), g * g * 0.35);           // white-hot core
    bloom_amp = bloom_amp < 0.0 ? amp : bloom_amp;
    return col * (g * 0.9 * amp + h * 0.32 * bloom_amp);
}

void main() {
    float t = u_time;
    float aspect = u_res.x / u_res.y;
    vec2 p = (gl_FragCoord.xy - 0.5 * u_res) / u_res.y;      // screen centre 0, height 1
    vec2 half_size = vec2(0.5 * aspect, 0.5);
    vec3 eye = mix(EYE_STILL, vec3(u_view.xy, max(u_view.z, 0.4)), clamp(u_track, 0.0, 1.0));

    // How deep the eye's ray through p reaches before it meets a side wall of the box (or the back wall).
    vec2 dir = p - eye.xy;
    vec2 room = (half_size * sign(dir) - p) * eye.z / max(abs(dir), 1e-4) * sign(dir);
    room = mix(room, vec2(1e3), step(abs(dir), vec2(1e-4)));
    float hit = clamp(min(room.x, room.y), 0.0, BACK);
    float on_back = smoothstep(BACK - 0.06, BACK, hit);     // soft hand-over from side wall to back wall

    // Back wall: three soft pools of the accent colours under a slow veil of haze.
    vec2 u = gf_project(p, eye, BACK) / half_size;           // -1..1 across the back wall
    float drift = 0.0;
#if GLOW_STYLE != 0
    drift = t;
#endif
    vec2 w1 = vec2(-0.55, 0.30) + 0.10 * vec2(sin(drift * 0.07), cos(drift * 0.05));
    vec2 w2 = vec2(0.58, -0.28) + 0.10 * vec2(cos(drift * 0.06), sin(drift * 0.08));
    vec2 w3 = vec2(0.15, 0.62) + 0.08 * vec2(sin(drift * 0.05 + 2.0), cos(drift * 0.07));
    vec3 pools = u_c1 * exp(-dot(u - w1, u - w1) * 2.2)
               + u_c2 * exp(-dot(u - w2, u - w2) * 2.2)
               + u_c3 * exp(-dot(u - w3, u - w3) * 3.0);
    float n = 0.65 * gf_noise(u * vec2(1.3, 1.9) + vec2(drift * 0.015, 3.7))
            + 0.35 * gf_noise(u * vec2(3.1, 4.0) - vec2(drift * 0.022, -11.2));
    vec3 light = pools * (0.30 + 0.12 * smoothstep(0.2, 0.9, n)) * on_back;   // soft, no blotches

    // Side walls: dim colour that fades with depth, so the box reads as a recess.
    vec2 qw = gf_project(p, eye, hit);
    float wall_tint = 0.13 * exp(-hit * 2.2) * (1.0 - on_back);
    vec3 wall_col = gf_wheel(atan(qw.y / half_size.y, qw.x / half_size.x) / TAU + 0.5);
    light += wall_col * wall_tint;

    // Light grid ruled on the inside of the box (side walls and back wall), 8 cells per screen height. The
    // lines converge with depth, which is what makes the box read as cut INTO the screen. Antialiased with
    // fwidth (clamped so the jump at a wall corner never draws a thick line).
    vec2 gc = room.x < room.y ? vec2(qw.y, hit) : vec2(qw.x, hit);   // side wall: along the wall, depth
    gc = on_back > 0.5 ? u * half_size : gc;                           // back wall: its own plane (no blend: a
                                                                       // blend of the two would bend the lines)
    vec2 gw = min(fwidth(gc), vec2(0.01)) + 1e-4;
    vec2 gl = abs(fract(gc * 8.0 + 0.5) - 0.5) / 8.0;
    float grid = max(1.0 - smoothstep(0.0, gw.x * 1.2, gl.x), 1.0 - smoothstep(0.0, gw.y * 1.2, gl.y));
    light += wall_col * grid * (0.24 * exp(-hit * 1.3) * (1.0 - on_back) + 0.07 * on_back);

    // Frames: on the glass and at three depths. Deeper frames are thinner and dimmer.
    light += gf_frame(p, half_size, 0.012, 0.12, 0.0, t) * 1.05;
    light += gf_frame(gf_project(p, eye, 0.22), half_size, 0.005, 0.05, 1.0, t) * 0.65;
    light += gf_frame(gf_project(p, eye, 0.55), half_size, 0.004, 0.04, 2.0, t) * 0.45;
    light += gf_frame(gf_project(p, eye, BACK), half_size, 0.005, 0.04, 3.0, t) * 0.40;

    // Glass glint: one broad, faint diagonal reflection on the glass. It slides against the box when the
    // viewer moves (a mirror image moves the other way to the head), which sells the glass in front.
    float gd = (p.x * 0.55 + p.y) - 0.18 + (eye.x * 0.55 + eye.y) * 0.35;
    light += mix(vec3(1.0), gf_wheel(gd * 0.8 + 0.2), 0.5) * 0.045 * exp(-gd * gd * 22.0);

    // Dark looks get added light; light looks get the colour laid on like ink, so a pale background keeps
    // its paper feel.
    float lum = dot(u_bg, vec3(0.299, 0.587, 0.114));
    vec3 dark = u_bg + light - light * light * 0.18;
    float m = max(max(light.r, light.g), light.b);
    vec3 ink = light / max(m, 1e-4) * 0.55;                  // the light's hue, deepened to an ink tone
    vec3 pale = mix(u_bg, ink, min(m * 1.2, 0.7));
    vec3 col = mix(dark, pale, smoothstep(0.45, 0.65, lum));
    o = vec4(clamp(col, 0.0, 1.0), 1.0);
}
