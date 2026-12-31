// Neon Rain: looking through a rainy window at a night street of tall vertical neon signs. The glass is
// fogged, so the signs glow soft; every drop is a little lens that shows them sharp. The sign marks are
// abstract stroke shapes made from random bars, not writing. Original Yutu art drawn in code.
// Colours: night = u_bg, the three neon colours = u_c1, u_c2, u_c3.
// Cost: the street scene is drawn ONCE per pixel (at the point the drop bends the view to); at most 6
// stroke boxes per sign cell, one bokeh cell, two drop layers, ~8 hashes. Measured 0.15-0.3 ms a frame
// at 1920x1080 in WebGL2 on the build computer's GPU (Dec 2026); expect 2-4x on older integrated graphics.
// 30 fps cap in Yeyu. Not yet measured on Yutu hardware.

float h21(vec2 p) {
    p = fract(p * vec2(123.34, 456.21));
    p += dot(p, p + 45.32);
    return fract(p.x * p.y);
}

float box(vec2 p, vec2 c, vec2 b) {
    vec2 d = abs(p - c) - b;
    return length(max(d, 0.0)) + min(max(d.x, d.y), 0.0);
}

vec3 neon(float h) {
    return h < 0.34 ? u_c1 : (h < 0.67 ? u_c2 : u_c3);
}

// stroke slots inside one sign cell (-1..1): three across, three down
const vec4 STROKE[6] = vec4[6](vec4(0.0, -0.62, 0.70, 0.09), vec4(0.0, 0.0, 0.70, 0.09),
                               vec4(0.0, 0.62, 0.70, 0.09), vec4(-0.62, 0.0, 0.09, 0.70),
                               vec4(0.0, 0.0, 0.09, 0.70), vec4(0.62, 0.0, 0.09, 0.70));

// The street seen through the glass. blur 0 = sharp (inside a drop), 1 = fully fogged.
vec3 street(vec2 p, float blur) {
    vec3 col = mix(u_bg * 1.6 + 0.015, u_bg * 0.8, clamp(p.y, 0.0, 1.0));   // street glow below

    // tall vertical signs on a column grid
    float colW = 0.16;
    float sx = floor(p.x / colW);
    float hs = h21(vec2(sx, 3.1));
    if (hs > 0.30) {
        float cx = (sx + 0.5) * colW + (hs - 0.5) * 0.05;
        float cell = 0.075;
        float n = 3.0 + floor(fract(hs * 13.0) * 3.0);                    // 3 to 5 marks tall
        float y0 = 0.22 + fract(hs * 7.0) * 0.42;
        vec3 nc = neon(fract(hs * 29.0));
        float on = 1.0 - step(0.985, h21(vec2(sx, floor(u_time * 9.0))));  // rare flicker off
        on *= 0.8 + 0.2 * step(0.5, fract(hs * 51.0 + floor(u_time * 0.5) * 0.37)); // slow dim/bright
        float gy = floor((p.y - y0) / cell);
        float soft = 0.08 + blur * 0.55;                                    // stroke softness in cell units
        if (gy >= 0.0 && gy < n && abs(p.x - cx) < cell * (1.0 + soft)) {
            vec2 g = vec2((p.x - cx) / (cell * 0.5), ((p.y - y0) / cell - gy - 0.5) * 2.0);
            float hsplit = h21(vec2(sx * 3.0 + gy, 5.0));
            float part = 0.0;
            if (hsplit > 0.5) {                                            // two halves, each its own strokes
                part = g.x < -0.25 ? 1.0 : 2.0;
                g.x = g.x < -0.25 ? (g.x + 0.62) * 2.6 : (g.x - 0.4) * 1.55;
            }
            float hg = h21(vec2(sx * 7.0 + gy, 11.0 + part * 4.0));
            float d = 1e3;
            for (int k = 0; k < 6; k++) {
                float bit = fract(hg * exp2(float(k) + 1.0));
                if (bit < 0.5 && k != 1 + int(hg * 3.0) % 3) continue;    // keep at least one stroke
                vec4 s = STROKE[k];
                float shrink = 0.55 + 0.45 * fract(hg * float(k + 3) * 5.3);  // strokes of uneven length
                d = min(d, box(g, s.xy, s.zw * vec2(s.z > 0.5 ? shrink : 1.0, s.w > 0.5 ? shrink : 1.0)));
            }
            float core = 1.0 - smoothstep(0.0, soft, d);
            float halo = exp(-max(d, 0.0) * (5.0 / (0.5 + blur)));
            col += nc * (core * 0.85 + halo * 0.28) * on;
        }
        // thin sign frame and a dim backing panel
        float fx = abs(p.x - cx) - cell * 0.62;
        float fy = abs(p.y - (y0 + n * cell * 0.5)) - n * cell * 0.5 - 0.01;
        float frame = max(fx, fy);
        col += nc * 0.025 * (1.0 - smoothstep(-0.02, 0.0, frame)) * on;
        col += nc * 0.25 * (1.0 - smoothstep(0.0, 0.003 + blur * 0.02, abs(frame))) * on;
        // its reflection on the wet street below
        float refl = (1.0 - smoothstep(0.0, 0.2, p.y)) * (1.0 - smoothstep(0.0, cell * (0.6 + blur), abs(p.x - cx)));
        col += nc * refl * on * 0.22 * (0.65 + 0.35 * sin(p.y * 140.0 + u_time * 2.0));
    }

    // far-away lights, as soft discs
    vec2 bc = p * 9.0;
    vec2 bid = floor(bc);
    float hb = h21(bid + 40.0);
    if (hb > 0.55) {
        vec2 bp = fract(bc) - 0.5 - (vec2(h21(bid + 1.0), h21(bid + 2.0)) - 0.5) * 0.5;
        float r = 0.10 + blur * 0.18;
        float disc = 1.0 - smoothstep(r * 0.7, r, length(bp));
        col += neon(fract(hb * 17.0)) * disc * 0.12 * (1.0 - clamp(p.y, 0.0, 1.0) * 0.5);
    }
    return col;
}

void main() {
    vec2 uv = gl_FragCoord.xy / u_res.y;
    float t = u_time;
    vec2 off = vec2(0.0);
    float clear = 0.0;          // 1 where water has wiped the fog off the glass
    float rim = 0.0;

    // still drops sitting on the glass, slowly appearing and drying
    vec2 cs = vec2(0.032);
    vec2 id = floor(uv / cs);
    vec2 f = fract(uv / cs) - 0.5;
    float h = h21(id);
    if (h > 0.55) {
        vec2 c = (vec2(h21(id + 5.0), h21(id + 9.0)) - 0.5) * 0.5;
        float life = fract(t * 0.04 + h * 7.0);
        float r = (0.10 + 0.20 * fract(h * 3.0)) * smoothstep(0.0, 0.1, life) * (1.0 - smoothstep(0.8, 1.0, life));
        vec2 q = f - c;
        float dd = length(q);
        float drop = 1.0 - smoothstep(r * 0.85, r, dd);
        off += q * cs.x * -3.0 * drop;                                    // a lens flips the view
        clear = max(clear, drop);
        rim = max(rim, drop * smoothstep(r * 0.5, r, dd));
    }

    // running drops: one lane per column, each leaves a clear trail behind it
    float lane = 0.055;
    float lx = floor(uv.x / lane);
    float hl = h21(vec2(lx, 77.0));
    if (hl > 0.45) {
        float speed = 0.05 + 0.10 * fract(hl * 9.0);
        float head = 1.15 - fract(t * speed + hl * 5.0) * 1.3;
        float x = (lx + 0.5) * lane + 0.012 * sin(uv.y * 23.0 + hl * 6.0);
        vec2 q = vec2(uv.x - x, (uv.y - head) * 0.75);
        float r = 0.008 + 0.006 * fract(hl * 3.3);
        float dd = length(q);
        float drop = 1.0 - smoothstep(r * 0.8, r, dd);
        off += q * -2.5 * drop;
        rim = max(rim, drop * smoothstep(r * 0.4, r, dd));
        float trail = step(head, uv.y) * (1.0 - smoothstep(r * 0.2, r * 0.7, abs(uv.x - x)))
                    * exp(-(uv.y - head) * 2.5);
        clear = max(clear, max(drop, trail * 0.8));
    }

    float blur = 1.0 - clear;
    vec3 col = street(uv + off, blur);
    col = mix(col, col * 0.85 + u_bg * 0.6 + 0.02, blur * 0.35);           // fog on the glass
    col = mix(col, col * 0.7, rim * 0.35);                                  // darker drop edges
    col += vec3(0.08) * rim * rim;                                          // and a wet glint
    col *= 1.0 - 0.25 * pow(abs(uv.y - 0.5) * 2.0, 3.0);             // gentle vertical vignette
    o = vec4(col, 1.0);
}
