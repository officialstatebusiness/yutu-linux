/* The wall of panels, drawn on the graphics chip (WebGL 2, no libraries).
   menu.js still owns what is where: its page of tiles stays on the page, invisible, to take the mouse, and this file
   reads the same state each frame and draws the slabs. Every panel's picture is made ahead of time, so turning a
   page or opening something never waits for one. Without WebGL 2 the styled tiles of day.css show instead. */
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  var idle = 0, canvas, gl, slab, glow, fx, meshes, quad, mech = false, core = false, frost = false, slide = null, aside = { x: 0, v: 0 }, stage, W = 0, H = 0, U = 1, DPR = 1, built = '';
  var textures = {}, anim = {}, turn = null, shown = -1, seen = null, flight = null, landing = 0, last = 0, clock = 0;
  var PER = 12, COLS = 4, TW = 350, TH = 197, GX = 32, GY = 30, DEPTH = 26, R = 16, CUT = 34, RAD = Math.PI / 180;

  var VS = '#version 300 es\n' +
    'layout(location=0) in vec3 p; layout(location=1) in vec3 n; layout(location=2) in vec3 t;' +           // t: u, v, part
    'uniform mat3 rot; uniform vec3 pos; uniform vec2 eye, res; uniform float dist, size;' +
    'out vec2 uv; out vec2 local; out vec3 normal; flat out int part;' +
    'void main(){ vec3 w = rot * (p * size) + pos; float k = dist / max(dist - w.z, 1.0);' +
    ' vec2 s = eye + (w.xy - eye) * k; uv = t.xy; local = p.xy; normal = rot * n; part = int(t.z + 0.5);' +
    ' gl_Position = vec4(s.x / res.x * 2.0 - 1.0, 1.0 - s.y / res.y * 2.0, 0.0, 1.0); }';
  var FS = '#version 300 es\nprecision highp float; in vec2 uv; in vec2 local; in vec3 normal; flat in int part;' +
    'uniform sampler2D pic; uniform float alpha, rim, glint, mech, time, dk, shape; uniform vec2 half_; uniform mat3 hue; out vec4 o;' +
    'float box(vec2 p, vec2 b, float r){ vec2 q = abs(p) - b + r; return length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - r; }' +
    'void main(){ vec4 c;' +
    ' if (part == 0) { c = texture(pic, uv);' +
    '   if (dk > 0.5 && uv.y < 0.69) { float l = dot(c.rgb, vec3(0.3, 0.6, 0.1)); c.rgb = mix(c.rgb, (hue * vec3(l * 1.15 + 0.03 * c.a, l * 0.12, l * 0.16)), 0.72 * (1.0 - rim)); }' +                                        // the face (premultiplied)
    '   float sheen = 0.16 * step(uv.x * 0.62 + uv.y * 0.38, 0.30);' +
    '   float g = rim * 0.45 * smoothstep(0.16, 0.0, abs(uv.x * 0.8 + uv.y * 0.2 - glint));' +
    '   c.rgb += (sheen + g) * c.a;' +
    '   float d = -box(local, half_, ' + R + '.0);' +
    '   float white = rim * (1.0 - smoothstep(4.0, 5.5, d)), blue = rim * (1.0 - smoothstep(7.0, 8.5, d)) - white;' +
    '   if (mech < 0.5) { c = mix(c, vec4(1.0), white); c = mix(c, vec4(0.25, 0.70, 1.0, 1.0), max(blue, 0.0)); }' +
    '   else { vec2 h = half_; float e = min(min(h.x - abs(local.x), h.y - abs(local.y)), min((local.x + local.y + h.x + h.y - 34.0), (h.x + h.y - 34.0 - local.x - local.y)) * 0.707);' +
    '     if (shape > 1.5) e = min(min(h.x - abs(local.x), h.y - abs(local.y)), (h.x + h.y - 44.0 - abs(local.x) - abs(local.y)) * 0.707);' +
    '     else if (shape > 0.5) e = -box(local, h, 38.0);' +
    '     float scan = 0.5 + 0.5 * sin(local.y * 1.3 - time * 14.0), band = smoothstep(0.06, 0.0, abs(fract(time * 0.45) - uv.y));' +
    '     c.rgb = mix(c.rgb, (hue * vec3(1.0, 0.16, 0.18)) * c.a, rim * (scan * 0.07 + band * 0.30));' +
    '     c = mix(c, vec4(hue * vec3(0.84, 0.06, 0.12), 1.0), 1.0 - smoothstep(rim * 3.0 + 2.0, rim * 3.0 + 3.2, e)); } }' +
    ' else if (part == 1 && dk > 0.5) { float l = clamp(0.5 - normal.y * 0.5 + normal.x * 0.2, 0.0, 1.0); c = vec4(mix((hue * vec3(0.05, 0.01, 0.02)), (hue * vec3(0.42, 0.10, 0.13)), l), 1.0); if (normal.y > 0.6 || abs(normal.x) > 0.9) c.rgb = (hue * vec3(0.95, 0.08, 0.14)) * (0.5 + 0.5 * rim); }' +
    ' else if (part == 2 && dk > 0.5) { c = vec4(mix((hue * vec3(0.16, 0.03, 0.05)), (hue * vec3(0.05, 0.0, 0.01)), uv.y), 1.0); }' +
    ' else if (part == 1 && mech > 0.5) { float l = 0.5 - normal.y * 0.45 + normal.x * 0.15; c = vec4(mix(vec3(0.55, 0.57, 0.63), vec3(1.0), clamp(l, 0.0, 1.0)), 1.0); if (normal.y > 0.6) c.rgb = (hue * vec3(0.86, 0.07, 0.12)); }' +
    ' else if (part == 2 && mech > 0.5) { c = vec4(mix(vec3(0.97), vec3(0.72, 0.74, 0.79), uv.y), 1.0); if (abs(uv.x + uv.y * 0.4 - 0.75) < 0.06) c.rgb = (hue * vec3(0.84, 0.06, 0.12)); }' +
    ' else if (part == 1) { float l = 0.5 - normal.y * 0.42 + normal.x * 0.12; c = vec4(mix(vec3(0.30, 0.39, 0.52), vec3(0.91, 0.94, 0.98), clamp(l, 0.0, 1.0)), 1.0); }' +
    ' else { c = vec4(mix(vec3(0.86, 0.91, 0.96), vec3(0.36, 0.45, 0.59), uv.y), 1.0); }' +
    ' o = c * alpha; }';
  var GVS = '#version 300 es\nlayout(location=0) in vec2 p;' +
    'uniform mat3 rot; uniform vec3 pos; uniform vec2 eye, res, reach; uniform float dist, size;' +
    'out vec2 local; void main(){ local = p * reach; vec3 w = rot * (vec3(local, 0.0) * size) + pos; float k = dist / max(dist - w.z, 1.0);' +
    ' vec2 s = eye + (w.xy - eye) * k; gl_Position = vec4(s.x / res.x * 2.0 - 1.0, 1.0 - s.y / res.y * 2.0, 0.0, 1.0); }';
  var GFS = '#version 300 es\nprecision highp float; in vec2 local; uniform vec2 half_; uniform vec4 color; uniform float soft, drop; out vec4 o;' +
    'void main(){ vec2 q = abs(local - vec2(0.0, drop)) - half_ + 30.0; float d = length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - 30.0;' +
    ' float a = color.a * exp(-pow(max(d, 0.0) / soft, 2.0)); o = vec4(color.rgb * a, a); }';

  /* The chosen panel's projection: corner sights, a beam from below and electric arcs crawling its edge. */
  var FXS = '#version 300 es\nprecision highp float; in vec2 local; uniform vec2 half_; uniform float time, power; out vec4 o;' +
    'float hash(float n){ return fract(sin(n * 127.1) * 43758.5453); }' +
    'float noise(float x){ float i = floor(x), f = fract(x); return mix(hash(i), hash(i + 1.0), f) * 2.0 - 1.0; }' +
    'float box(vec2 p, vec2 b){ vec2 q = abs(p) - b; return length(max(q, 0.0)) + min(max(q.x, q.y), 0.0); }' +
    'void main(){ float d = box(local, half_); vec2 n = local / half_;' +
    ' float along = abs(n.x) > abs(n.y) ? local.y + sign(local.x) * 700.0 : local.x + sign(local.y) * 1900.0;' +
    ' float a = 0.0, core = 0.0, step_ = floor(time * 18.0);' +
    ' for (int i = 0; i < 2; i++) { float s = float(i) * 37.0 + step_ * 11.0;' +
    '   float wob = noise(along * 0.045 + s) * 9.0 + noise(along * 0.19 + s * 3.0) * 4.0;' +
    '   float live = step(0.25, noise(along * 0.012 + s * 0.7 + time * 3.0));' +
    '   float dist = abs(d - 9.0 - wob); a += live * exp(-dist * 0.38); core += live * exp(-dist * 1.5); }' +
    ' vec2 c = abs(local) - half_ - 20.0;' +
    ' float sight = step(-3.0, max(c.x, c.y)) * step(max(c.x, c.y), 3.0) * step(-30.0, min(c.x, c.y));' +
    ' float below = local.y - half_.y - 6.0;' +
    ' float beam = below > 0.0 && below < 62.0 ? (1.0 - below / 62.0) * step(abs(local.x), half_.x * (0.9 - below / 150.0)) * (0.35 + 0.25 * sin(below * 0.9 - time * 20.0)) : 0.0;' +
    ' vec3 col = mix(vec3(1.0, 0.05, 0.10), vec3(1.0, 0.92, 0.90), clamp(core, 0.0, 1.0));' +
    ' float al = clamp(max(max(a, sight), beam), 0.0, 1.0) * power; o = vec4(col * al, al); }';

  /* Behind the panels: a holographic floor running into the distance, turning sights and drifting motes, each at its
     own depth, so they slide past one another as you move along the row. Plain lines and points made once. */
  var HVS = '#version 300 es\nlayout(location=0) in vec3 p; uniform vec2 eye, res, shift; uniform float dist, unit, time, spin, mode; uniform vec3 at;' +
    'out float fade; void main(){ vec3 q = p;' +
    ' if (mode > 0.5 && mode < 1.5) { float a = time * spin; q.xy = mat2(cos(a), sin(a), -sin(a), cos(a)) * q.xy; }' +
    ' vec3 w = at + q; if (mode > 1.5) w.y = mod(w.y - time * 22.0, 900.0) - 120.0;' +
    ' float k = dist / max(dist / unit - w.z, 80.0); float fx = mode < 0.5 ? mod(w.x - shift.x + 2250.0, 4500.0) - 2250.0 : w.x - shift.x;' +
    ' vec2 s = eye + vec2(fx, w.y - shift.y) * k; fade = clamp(1.0 + w.z / 2600.0, 0.0, 1.0);' +
    ' gl_PointSize = max(1.0, 5.0 * k); gl_Position = vec4(s.x / res.x * 2.0 - 1.0, 1.0 - s.y / res.y * 2.0, 0.0, 1.0); }';
  var HFS = '#version 300 es\nprecision mediump float; in float fade; uniform float power; out vec4 o;' +
    'void main(){ float a = power * fade; o = vec4(vec3(1.0, 0.16, 0.20) * a, a * 0.85); }';
  var holo, rigs = [];
  function buildHolo() {
    var floor = [], sight = [], motes = [], i, k;
    function line(to, x0, y0, z0, x1, y1, z1) { to.push(x0, y0, z0, x1, y1, z1); }
    for (i = -15; i <= 15; i++) line(floor, i * 150, 0, 200, i * 150, 0, -2400);
    for (k = 0; k <= 13; k++) line(floor, -2250, 0, 200 - k * 200, 2250, 0, 200 - k * 200);
    function arc(r, a0, a1) { for (var j = 0; j < 24; j++) { var a = a0 + (a1 - a0) * j / 24, b = a0 + (a1 - a0) * (j + 1) / 24; line(sight, Math.cos(a) * r, Math.sin(a) * r, 0, Math.cos(b) * r, Math.sin(b) * r, 0); } }
    arc(100, 0.2, 2.2); arc(100, 3.3, 5.6); arc(84, 1.6, 4.4);
    for (i = 0; i < 48; i++) { var t = i / 48 * Math.PI * 2, r0 = i % 4 ? 112 : 108; line(sight, Math.cos(t) * r0, Math.sin(t) * r0, 0, Math.cos(t) * 120, Math.sin(t) * 120, 0); }
    var seed = 7, rnd = function () { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
    for (i = 0; i < 160; i++) motes.push(rnd() * 2400 - 1200, rnd() * 900, -rnd() * 1800);
    rigs = [floor, sight, motes].map(function (d) { return vao(new Float32Array(d), [[0, 3, 0]], 3); });
  }
  function hologram(eye, dist, shiftX, moving) {
    var t = moving ? clock : 0, u = U * DPR;
    gl.useProgram(holo.p);
    gl.uniform2fv(holo.eye, eye); gl.uniform2f(holo.res, canvas.width, canvas.height); gl.uniform1f(holo.dist, dist); gl.uniform1f(holo.unit, u); gl.uniform1f(holo.time, t);
    function put(rig, mode, x, y, z, far, spin, power, how, size) {
      gl.bindVertexArray(rigs[rig].a);
      gl.uniform1f(holo.mode, mode); gl.uniform3f(holo.at, x, y, z); gl.uniform2f(holo.shift, shiftX * far, 0);
      gl.uniform1f(holo.spin, spin); gl.uniform1f(holo.power, power);
      gl.drawArrays(how, 0, size || rigs[rig].n);
    }
    put(0, 0, 0, 330, 0, 0.55, 0, 0.42, gl.LINES);                       // the floor
    put(1, 1, -640, -150, -500, 0.35, 0.25, 0.75, gl.LINES);             // sights, near and far
    put(1, 1, 700, -40, -900, 0.22, -0.18, 0.65, gl.LINES);
    put(1, 1, 120, -60, -1500, 0.12, 0.10, 0.5, gl.LINES);
    put(2, 2, 0, -300, 0, 0.4, 0, 0.75, gl.POINTS);                      // motes rising
  }

  /* ------------- layers: stage lights far back, a burst behind each new choice, sparks crossing in front ------------- */
  var BVS = '#version 300 es\nlayout(location=0) in vec2 p; uniform vec2 res, from; uniform float angle, len, wide; out vec2 q;' +
    'void main(){ q = p; vec2 d = vec2(sin(angle), cos(angle)), n = vec2(d.y, -d.x);' +
    ' vec2 s = from + d * p.y * len + n * p.x * wide * (0.12 + p.y); gl_Position = vec4(s.x / res.x * 2.0 - 1.0, 1.0 - s.y / res.y * 2.0, 0.0, 1.0); }';
  var BFS = '#version 300 es\nprecision mediump float; in vec2 q; uniform float power; out vec4 o;' +
    'void main(){ float a = power * (1.0 - q.y) * (1.0 - q.x * q.x); o = vec4(vec3(1.0, 0.10, 0.22) * a, a * 0.55); }';
  var SVS = '#version 300 es\nlayout(location=0) in vec3 p; uniform vec2 res, look; uniform float time, unit;' +   // p: across, down, nearness
    'out float near; void main(){ near = p.z; float x = fract(p.x + time * (0.012 + 0.05 * p.z * p.z)), y = fract(p.y - time * (0.01 + 0.04 * p.z));' +
    ' vec2 s = vec2(x * 1.2 - 0.1, y * 1.2 - 0.1) * res - look * (1.0 + 3.0 * p.z);' +
    ' gl_PointSize = (6.0 + 46.0 * p.z * p.z * p.z) * unit; gl_Position = vec4(s.x / res.x * 2.0 - 1.0, 1.0 - s.y / res.y * 2.0, 0.0, 1.0); }';
  var SFS = '#version 300 es\nprecision mediump float; in float near; out vec4 o;' +      // four-pointed glints when small, soft orbs when close
    'void main(){ vec2 c = gl_PointCoord * 2.0 - 1.0; float star = max(0.0, 1.0 - (abs(c.x) + abs(c.y) + 14.0 * abs(c.x * c.y)));' +
    ' float orb = smoothstep(1.0, 0.55, length(c)) * 0.20; float a = mix(star, orb, smoothstep(0.55, 0.85, near));' +
    ' o = vec4(mix(vec3(1.0, 0.25, 0.32), vec3(1.0, 0.85, 0.88), star * (1.0 - near)) * a, a * 0.8); }';
  var beam, spark, strip2, sparks, rays, burst = 9, was = -1, look = [0, 0], want = [0, 0], wall = null;
  function buildLayers() {
    beam = program(BVS, BFS, 'res from angle len wide power'); spark = program(SVS, SFS, 'res look time unit');
    strip2 = vao(new Float32Array([-1, 0, 1, 0, -1, 1, -1, 1, 1, 0, 1, 1]), [[0, 2, 0]], 2);
    var d = [], seed = 11, rnd = function () { seed = (seed * 16807) % 2147483647; return seed / 2147483647; }, i;
    for (i = 0; i < 46; i++) d.push(rnd(), rnd(), i < 40 ? rnd() * 0.5 : 0.75 + rnd() * 0.25);
    sparks = vao(new Float32Array(d), [[0, 3, 0]], 3);
    d = [];
    for (i = 0; i < 64; i++) { var t = i / 64 * Math.PI * 2, r0 = 1 + rnd() * 0.25, r1 = r0 + 0.12 + rnd() * 0.5; d.push(Math.cos(t) * r0, Math.sin(t) * r0, 0, Math.cos(t) * r1, Math.sin(t) * r1, 0); }
    rays = vao(new Float32Array(d.map(function (v) { return v * 100; })), [[0, 3, 0]], 3);
    addEventListener('pointermove', function (e) { if (e.pointerType === 'mouse') want = [e.clientX / innerWidth * 2 - 1, e.clientY / innerHeight * 2 - 1]; });
  }
  function lights(moving) {                                       // four stage beams sweeping from above
    var t = moving ? clock : 0, W_ = canvas.width, H_ = canvas.height, hit = Math.max(0, 1 - burst * 2.5);
    gl.useProgram(beam.p); gl.bindVertexArray(strip2.a); gl.uniform2f(beam.res, W_, H_);
    for (var i = 0; i < 4; i++) {
      var side = i < 2 ? -1 : 1;
      gl.uniform2f(beam.from, W_ * (0.5 + side * (i % 2 ? 0.44 : 0.22)), -H_ * 0.04);
      gl.uniform1f(beam.angle, -side * (0.28 + 0.26 * Math.sin(t * (0.5 + i * 0.13) + i * 2.1)));
      gl.uniform1f(beam.len, H_ * 0.92); gl.uniform1f(beam.wide, W_ * 0.055);
      gl.uniform1f(beam.power, 0.17 + 0.05 * Math.sin(t * 3.6 + i) + 0.22 * hit);
      gl.drawArrays(gl.TRIANGLES, 0, 6);
    }
  }
  function shock(eye, dist) {                                     // speed lines thrown out from behind the new choice
    if (burst > 0.55) return;
    var k = burst / 0.55, e = 1 - (1 - k) * (1 - k), u = U * DPR;
    gl.useProgram(holo.p); gl.bindVertexArray(rays.a);
    gl.uniform2fv(holo.eye, eye); gl.uniform2f(holo.res, canvas.width, canvas.height); gl.uniform1f(holo.dist, dist); gl.uniform1f(holo.time, 0);
    gl.uniform1f(holo.mode, 1); gl.uniform1f(holo.spin, 0); gl.uniform2f(holo.shift, 0, 0); gl.uniform3f(holo.at, 0, 0, -40);
    gl.uniform1f(holo.unit, u * (1.6 + 3.6 * e)); gl.uniform1f(holo.power, 0.9 * (1 - k));
    gl.drawArrays(gl.LINES, 0, rays.n);
  }
  function front(moving) {
    gl.useProgram(spark.p); gl.bindVertexArray(sparks.a);
    gl.uniform2f(spark.res, canvas.width, canvas.height); gl.uniform2f(spark.look, look[0] * 14 * DPR, look[1] * 10 * DPR);
    gl.uniform1f(spark.time, moving ? clock : 0); gl.uniform1f(spark.unit, U * DPR);
    gl.drawArrays(gl.POINTS, 0, sparks.n);
  }

  /* Streams of code swirling round the core: simplified Chinese, pseudocode, terminal commands and computer words,
     one snippet to a stream. A stream is laid out so that it reads left to right wherever it is on its ring. */
  var SNIPPETS = ['系统启动', '核心在线', 'sudo make install', 'while (alive) render();', '内核加载完成', 'KERNEL::BOOT OK',
    '$ ./yutu --game', '图形引擎就绪', 'if (core.hot) boost();', 'chmod +x run.sh', '网络已连接', 'SHADER COMPILE 100%',
    'grep -r ion /sys', '游戏模式开启', 'for i in range(n):', 'malloc(4096) → 0x7F3A', '能量充能中', 'PING 0.4ms',
    'systemctl start core', '数据同步', 'return frame.commit();', 'GPU THREAD ▸ SYNC', '玉兔办公', 'ssh root@yutu',
    'async fn spin() {}', '内存正常', '01001011 11010010', 'git pull --rebase', '电光核心', 'export FPS=60'];
  var CVS = '#version 300 es\nlayout(location=0) in vec4 p; layout(location=1) in vec4 k; uniform vec2 mid, res, look; uniform float time, unit; uniform mediump float side;' +
    'out float a; out float head; flat out vec2 cell;' +        // p: radius, start angle, speed, nearness;  k: place along, letter number, glyph
    'void main(){ float at = p.y + time * p.z; float size = 0.75 + 0.55 * p.w;' +
    ' float ang = at + (sin(at) < 0.0 ? 1.0 : -1.0) * k.x * size / (p.x * 1.1);' +
    ' vec2 s = mid + vec2(cos(ang) * p.x * 1.25, sin(ang) * p.x * 0.62) * unit - look * (10.0 + 60.0 * p.w);' +
    ' a = (0.35 + 0.65 * abs(sin(ang))) * (0.75 + 0.25 * sin(ang)) * (0.35 + 0.65 * p.w); head = k.y < 0.5 ? 1.0 : 0.0;' +
    ' cell = vec2(mod(k.z, side), floor(k.z / side)); gl_PointSize = 25.0 * size * unit;' +
    ' gl_Position = vec4(s.x / res.x * 2.0 - 1.0, 1.0 - s.y / res.y * 2.0, 0.0, 1.0); }';
  var CFS = '#version 300 es\nprecision mediump float; in float a; in float head; flat in vec2 cell; uniform sampler2D sheet; uniform mediump float side; out vec4 o;' +
    'void main(){ float al = texture(sheet, (cell + gl_PointCoord) / side).a * a;' +
    ' o = vec4(mix(vec3(1.0, 0.16, 0.22), vec3(1.0, 0.86, 0.88), head) * al, al * 0.85); }';
  var code, stream, sheet, side = 1;
  function words() {
    var cfg = YM.studio.cfg, own = cfg.words.split('\n').map(function (w) { return w.trim().slice(0, 34); }).filter(Boolean).slice(0, 30);
    if (!own.length) return SNIPPETS;
    if (cfg.ownOnly) { var full = []; while (full.length < 18) full = full.concat(own); return full; }
    return own.concat(SNIPPETS).slice(0, 36);
  }
  var wordsKey = null;
  function buildCode() {
    code = code || program(CVS, CFS, 'mid res look time unit sheet side');
    wordsKey = YM.studio.cfg.words + '|' + YM.studio.cfg.ownOnly + '|' + YM.studio.cfg.font;
    var chars = [];
    var list = words();
    list.join('').split('').forEach(function (ch) { if (ch !== ' ' && chars.indexOf(ch) < 0) chars.push(ch); });
    side = Math.ceil(Math.sqrt(chars.length));
    var c = document.createElement('canvas'); c.width = c.height = 1024; var g = c.getContext('2d'), box = 1024 / side;
    g.fillStyle = '#fff'; g.font = '600 ' + Math.floor(box * 0.74) + 'px ' + (YM.studio.cfg.font === 'clean' ? 'ui-monospace, "DejaVu Sans Mono", Menlo, "Noto Sans CJK SC", "PingFang SC", monospace' : YM.studio.face());
    g.textAlign = 'center'; g.textBaseline = 'middle';
    chars.forEach(function (ch, i) { g.fillText(ch, (i % side) * box + box / 2, Math.floor(i / side) * box + box / 2); });
    if (sheet) gl.deleteTexture(sheet); sheet = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, sheet);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, c); gl.generateMipmap(gl.TEXTURE_2D);
    var d = [], seed = 23, rnd = function () { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
    list.forEach(function (text, n) {
      var ring = n % 3, r = [330, 500, 690][ring] + rnd() * 90, a0 = (n / list.length) * Math.PI * 6 + rnd() * 0.6;
      var sp = (ring === 1 ? -1 : 1) * (0.10 + ring * 0.02 + rnd() * 0.04), near = rnd(), x = 0, places = [];
      text.split('').forEach(function (ch) { var w = ch.charCodeAt(0) > 0x2e80 ? 25 : 15; places.push([x + w / 2, ch]); x += w; });
      places.forEach(function (q, j) { if (q[1] !== ' ') d.push(r, a0, sp, near, q[0] - x / 2, j, chars.indexOf(q[1]), 0); });
    });
    stream = vao(new Float32Array(d), [[0, 4, 0], [1, 4, 4]], 8);
  }
  function swirl(mid, moving) {
    if (wordsKey !== YM.studio.cfg.words + '|' + YM.studio.cfg.ownOnly + '|' + YM.studio.cfg.font) buildCode();
    gl.useProgram(code.p); gl.bindVertexArray(stream.a); gl.bindTexture(gl.TEXTURE_2D, sheet);
    gl.uniform2fv(code.mid, mid); gl.uniform2f(code.res, canvas.width, canvas.height); gl.uniform2f(code.look, look[0] * DPR, look[1] * DPR);
    gl.uniform1f(code.time, moving ? clock : 0); gl.uniform1f(code.unit, U * DPR); gl.uniform1f(code.side, side);
    gl.drawArrays(gl.POINTS, 0, stream.n);
  }

  var programs = [], font_ = '', look_ = -1, flat2d = false, fx_ = {};
  function program(vs, fs, names) {
    var p = gl.createProgram();
    if (fs.indexOf('uniform mat3 hue') < 0) fs = fs.replace('void main(){', 'uniform mat3 hue; void paint_(){').concat(' void main(){ paint_(); o.rgb = max(hue * o.rgb, 0.0); }');
    [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]].forEach(function (s) {
      var sh = gl.createShader(s[0]); gl.shaderSource(sh, s[1]); gl.compileShader(sh);
      if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(sh));
      gl.attachShader(p, sh);
    });
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
    var u = { p: p };
    names.split(' ').concat('hue').forEach(function (n) { u[n] = gl.getUniformLocation(p, n); });
    programs.push(u);
    return u;
  }

  /* A rounded slab, in design units. All triangles face outwards, so hiding back faces is all the sorting it needs. */
  function ringFrom(pts) {                                  // straight sides, each with its own outward normal
    var ring = [];
    pts.forEach(function (p0, i) {
      var p1 = pts[(i + 1) % pts.length], ex = p1[0] - p0[0], ey = p1[1] - p0[1], el = Math.hypot(ex, ey), nx = ey / el, ny = -ex / el;
      if (nx * (p0[0] + p1[0]) + ny * (p0[1] + p1[1]) < 0) { nx = -nx; ny = -ny; }
      ring.push([p0[0], p0[1], nx, ny], [p1[0], p1[1], nx, ny]);
    });
    return ring;
  }
  function buildSlab(cut, kind, thick) {
    var ring = [], hw = TW / 2, hh = TH / 2, d = (thick || DEPTH) / 2, data = [], i, k, round = kind === 'round' ? 38 : R, C = 44;
    if (cut && kind === 'crest') ring = ringFrom([[hw - C, hh], [-hw + C, hh], [-hw, hh - C], [-hw, -hh + C], [-hw + C, -hh], [hw - C, -hh], [hw, -hh + C], [hw, hh - C]]);
    else if (cut && kind !== 'round') {                                  // big cuts top left and bottom right, small ones on the other two
      var pts = [[hw - CUT, hh], [-hw + 8, hh], [-hw, hh - 8], [-hw, -hh + CUT], [-hw + CUT, -hh], [hw - 8, -hh], [hw, -hh + 8], [hw, hh - CUT]];
      for (i = 0; i < pts.length; i++) {
        var p0 = pts[i], p1 = pts[(i + 1) % pts.length], ex = p1[0] - p0[0], ey = p1[1] - p0[1], el = Math.hypot(ex, ey), nx = ey / el, ny = -ex / el;
        if (nx * (p0[0] + p1[0]) + ny * (p0[1] + p1[1]) < 0) { nx = -nx; ny = -ny; }
        ring.push([p0[0], p0[1], nx, ny], [p1[0], p1[1], nx, ny]);
      }
    } else {
      [[hw - round, hh - round, 0], [-hw + round, hh - round, 90], [-hw + round, -hh + round, 180], [hw - round, -hh + round, 270]].forEach(function (c) {
        for (k = 0; k <= 8; k++) { var a = (c[2] + k * 11.25) * RAD; ring.push([c[0] + Math.cos(a) * round, c[1] + Math.sin(a) * round, Math.cos(a), Math.sin(a)]); }
      });
    }
    function v(x, y, z, nx, ny, nz, u, w, part) { data.push(x, y, z, nx, ny, nz, u, w, part); }
    for (i = 0; i < ring.length; i++) {
      var a = ring[i], b = ring[(i + 1) % ring.length];
      [[0, 0], [a[0], a[1]], [b[0], b[1]]].forEach(function (q) { v(q[0], q[1], d, 0, 0, 1, q[0] / TW + 0.5, q[1] / TH + 0.5, 0); });
      [[0, 0], [b[0], b[1]], [a[0], a[1]]].forEach(function (q) { v(q[0], q[1], -d, 0, 0, -1, q[0] / TW + 0.5, q[1] / TH + 0.5, 2); });
      [[a, d], [a, -d], [b, d], [b, d], [a, -d], [b, -d]].forEach(function (q) { v(q[0][0], q[0][1], q[1], q[0][2], q[0][3], 0, 0, 0, 1); });
    }
    return vao(new Float32Array(data), [[0, 3, 0], [1, 3, 3], [2, 3, 6]], 9);
  }
  function vao(data, attrs, stride) {
    var a = gl.createVertexArray(); gl.bindVertexArray(a);
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW);
    attrs.forEach(function (x) { gl.enableVertexAttribArray(x[0]); gl.vertexAttribPointer(x[0], x[1], gl.FLOAT, false, stride * 4, x[2] * 4); });
    return { a: a, n: data.length / stride };
  }

  /* ---------------------------------------------------------------- the pictures */
  function load(src) {
    return new Promise(function (ok) {
      if (!src) return ok(null);
      var i = new Image();
      i.onload = function () { (i.decode ? i.decode() : Promise.resolve()).then(function () { ok(i); }, function () { ok(i); }); };
      i.onerror = function () { ok(null); };
      i.src = src;
    });
  }
  function whiten(img) {
    var c = document.createElement('canvas'); c.width = c.height = 48; var g = c.getContext('2d');
    g.drawImage(img, 0, 0, 48, 48); g.globalCompositeOperation = 'source-in'; g.fillStyle = '#fff'; g.fillRect(0, 0, 48, 48);
    return c;
  }
  function paintFace(t) {
    var w = TW * 2, h = TH * 2, c = document.createElement('canvas'); c.width = w; c.height = h;
    var g = c.getContext('2d'), face = t.el.querySelector('.face'), link = t.item.kind === 'link';
    if (link) {
      g.fillStyle = core ? 'rgba(40,4,10,.55)' : mech ? 'rgba(255,255,255,.55)' : 'rgba(255,255,255,.16)'; g.fillRect(0, 0, w, h);
      g.strokeStyle = frost ? 'rgba(58,138,199,.55)' : mech ? 'rgba(213,16,30,.55)' : 'rgba(255,255,255,.5)'; g.lineWidth = 3; g.beginPath(); g.roundRect(2, 2, w - 4, h - 4, mech ? 4 : R * 2); g.stroke();
      if (face.querySelector('.add')) { g.strokeStyle = frost ? '#3a8ac7' : mech ? '#d5101e' : '#fff'; g.lineWidth = 7; g.lineCap = 'round'; g.beginPath(); g.moveTo(w / 2 - 40, h / 2); g.lineTo(w / 2 + 40, h / 2); g.moveTo(w / 2, h / 2 - 40); g.lineTo(w / 2, h / 2 + 40); g.stroke(); }
      return Promise.resolve(c);
    }
    var art = face.querySelector('img.art'), svg = face.querySelector('.label .icon svg'), own = face.querySelector('.label .icon img'), icon = own && own.src;
    if (svg) {
      var s = svg.cloneNode(true); s.setAttribute('xmlns', 'http://www.w3.org/2000/svg'); s.setAttribute('width', 48); s.setAttribute('height', 48);
      icon = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(s.outerHTML.replace(/currentColor/g, '#0a6fa8'));
    }
    var fallback = YM.appArt(YM.glyphFor(t.item), t.item.title);
    return Promise.all([load(art && art.src), load(icon)]).then(function (got) {
      return got[0] ? got : load(fallback).then(function (f) { return [f, got[1]]; });
    }).then(function (got) {
      var pic = got[0];
      g.fillStyle = core ? '#16040a' : '#e9eef4'; g.fillRect(0, 0, w, h);
      if (pic) { var iw = pic.naturalWidth || 360, ih = pic.naturalHeight || 203, k = Math.max(w / iw, h / ih); g.drawImage(pic, (w - iw * k) / 2, (h - ih * k) / 2, iw * k, ih * k); }
      var x = 0;
      if (mech) {                                           // a white plate with a slanted red tab
        g.fillStyle = core ? '#12030a' : '#fff'; g.fillRect(0, h - 80, w, 80);
        var red = accent(); g.fillStyle = red; g.fillRect(0, h - 84, w, 5);
        g.beginPath(); g.moveTo(0, h - 80); g.lineTo(108, h - 80); g.lineTo(84, h); g.lineTo(0, h); g.fill();
        g.fillStyle = '#fff'; if (got[1]) g.drawImage(whiten(got[1]), 30, h - 64, 48, 48);
        g.fillStyle = red; for (var k = 0; k < 3; k++) { g.beginPath(); var sx = w - 120 + k * 22; g.moveTo(sx, h - 26); g.lineTo(sx + 12, h - 52); g.lineTo(sx + 20, h - 52); g.lineTo(sx + 8, h - 26); g.fill(); }
        x = 126;
      } else {
        g.fillStyle = 'rgba(255,255,255,.92)'; g.fillRect(0, h - 76, w, 76);
        if (got[1]) g.drawImage(got[1], 24, h - 62, 48, 48);
        x = got[1] ? 92 : 24;
      }
      g.fillStyle = core ? '#fff1f2' : '#10202f'; g.textBaseline = 'middle'; g.font = '600 36px ' + getComputedStyle(document.body).fontFamily;
      g.fillText(t.item.title, x, h - 37, w - x - (mech ? 140 : 24));
      return c;
    });
  }
  function accent() {
    var m = YM.studio.tint(), c = [0.835, 0.063, 0.118];
    return 'rgb(' + [0, 1, 2].map(function (r) { return Math.round(255 * Math.max(0, Math.min(1, m[r] * c[0] + m[3 + r] * c[1] + m[6 + r] * c[2]))); }).join(',') + ')';
  }
  // Tile faces are painted once per look and kept as textures (about 1.5 MB each with mipmaps). Only the faces of the
  // tiles now on the row are kept: each new set (a colour, a font, a look, a renamed or removed tile) lets the old ones
  // go (sweepFaces). Dragging the Colour slider used to keep every hue's faces for ever, gigabytes in one drag.
  var faceGen = 0;
  function textureFor(t) {
    var key = (mech ? YM.studio.cfg.hue + (frost ? 'f|' : '|') : '') + YM.studio.cfg.font + '|' + (core ? 'c|' : mech ? 'm|' : '') + (t.item.kind === 'link' ? (t.el.querySelector('.add') ? 'add' : 'empty') : t.item.id + '|' + t.item.title);   // (the hue shows in the face only in the mech look's red tab)
    var e = textures[key];
    if (e) { e.gen = faceGen; return e.tex; }
    e = textures[key] = { tex: null, gen: faceGen };
    paintFace(t).then(function (c) {
      if (textures[key] !== e) return;                    // let go while it was being painted
      var tex = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, c);
      gl.generateMipmap(gl.TEXTURE_2D);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      e.tex = tex;
    });
    return null;
  }

  /* ---------------------------------------------------------------- movement */
  function clamp(v, a, b) { return v < a ? a : v > b ? b : v; }
  function smooth(t) { t = clamp(t, 0, 1); return t * t * t * (t * (t * 6 - 15) + 10); }
  function settle(t) { t = clamp(t, 0, 1); return t >= 1 ? 1 : 1 - Math.exp(-7 * t) * (1 + 7 * t) * (1 - t); }     // eases in to rest, no bounce
  function spring(s, goal, dt, stiff, damp) {                   // turns round mid-way without a jump
    for (var left = dt; left > 0; left -= 0.004) { var h = Math.min(left, 0.004); s.v += ((goal - s.x) * stiff - s.v * damp) * h; s.x += s.v * h; }
    return s.x;
  }
  function state(j) { return anim[j] || (anim[j] = { up: { x: 0, v: 0 }, rx: { x: 0, v: 0 }, ry: { x: 0, v: 0 } }); }
  function rot(rx, ry, rz) {
    var a = Math.cos(rx), b = Math.sin(rx), c = Math.cos(ry), d = Math.sin(ry), e = Math.cos(rz), f = Math.sin(rz);
    return [c * e, c * f, -d, b * d * e - a * f, b * d * f + a * e, b * c, a * d * e + b * f, a * d * f - b * e, a * c];
  }

  /* Where panel j of a page is: rest, plus floating, plus being chosen. Lengths in design units. */
  function place(j, dt, chosen, lean, moving) {
    var col = j % COLS, line = Math.floor(j / COLS) % 3, s = state(j);
    var up = spring(s.up, chosen ? 1 : 0, dt, 210, 22);
    var w = moving ? Math.sin(clock * 1.37 + (j % PER) * 1.9) : 0, w2 = moving ? Math.cos(clock * 1.37 + (j % PER) * 1.9) : 0;
    return {
      x: col * (TW + GX) + TW / 2, y: line * (TH + GY) + TH / 2 - w * 2.5, z: w * 5 + up * 110,
      rx: w2 * 1.0 * RAD + spring(s.rx, chosen ? lean[0] : 0, dt, 160, 24) * RAD,
      ry: (1.5 - col) * 8 * (1 - up) * RAD + w * 1.3 * RAD + spring(s.ry, chosen ? lean[1] : 0, dt, 160, 24) * RAD,
      rz: 0, a: 1, up: up, col: col, i: j % PER
    };
  }

  function sweepFaces() {
    Object.keys(textures).forEach(function (k) { var e = textures[k]; if (e.gen !== faceGen) { if (e.tex) gl.deleteTexture(e.tex); delete textures[k]; } });
  }

  var blank = false;
  function frame(now) {
    requestAnimationFrame(frame);
    // behind another window (a game, say) the menu draws a tenth as often
    if (!document.hasFocus() && ++idle % 10) return;
    YM.frames = (YM.frames || 0) + 1;
    var dt = Math.min(0.05, (now - (last || now)) / 1000); last = now; clock += dt;
    var S = YM.state, body = document.body.classList;
    // resting, at the desktop, not ready: nothing to show. Cleared once, then left alone (clearing it 60 times a second
    // kept the graphics chip and the page's compositor busy behind the resting clock for hours)
    if (!S || !S.ready || body.contains('at-desktop') || body.contains('resting')) { if (!blank) { gl.clear(gl.COLOR_BUFFER_BIT); blank = true; } return; }
    blank = false;
    var row = S.rows[0], tiles = row.tiles, pos = row.pos, page = row.strip ? 0 : Math.floor(pos / PER);
    var moving = !body.contains('no-motion');
    var cfg = YM.studio.cfg; if (layout !== cfg.layout) { layout = cfg.layout; slide = null; anim = {}; turn = { from: -1, dir: 1, t: 0 }; } flat2d = cfg.dim === '2d'; fx_ = YM.extras && (YM.extras.light || document.body.classList.contains('saving')) ? { swirl: false, floor: cfg.fx.floor, beams: false, sparks: false, arcs: cfg.fx.arcs, burst: cfg.fx.burst } : cfg.fx; deep = flat2d ? 0 : cfg.depth / 100;
    if (font_ !== cfg.font) { font_ = cfg.font; seen = null; }
    if (look_ !== cfg.hue || frost !== body.contains('frost')) { look_ = cfg.hue; frost = body.contains('frost'); var m = YM.studio.tint(); programs.forEach(function (u) { gl.useProgram(u.p); gl.uniformMatrix3fv(u.hue, false, m); }); seen = null; }
    if (tiles !== seen || mech !== body.contains('mech') || core !== body.contains('core')) { seen = tiles; mech = body.contains('mech'); core = body.contains('core'); anim = {}; slide = null; faceGen++; tiles.forEach(textureFor); sweepFaces(); }               // every page, before it is asked for
    if (innerWidth !== W || innerHeight !== H) {
      W = innerWidth; H = innerHeight; // never draw more pixels than a 1440p screen holds: the eye cannot tell, the graphics chip can
      DPR = Math.min(1.5, devicePixelRatio || 1, Math.sqrt(2560 * 1440 / (W * H)));
      canvas.width = W * DPR; canvas.height = H * DPR; gl.viewport(0, 0, canvas.width, canvas.height); built = '';
    }
    var box = stage.getBoundingClientRect(); U = box.width / 1500;
    if (!box.width) { box = { left: W / 2 - 750 * Math.min(H / 1080, W / 1650), top: H * 0.15, width: 1500 * Math.min(H / 1080, W / 1650), height: H * 0.6 }; U = box.width / 1500; }  // office: the row is hidden
    if (pos !== was) { if (was >= 0 && moving) burst = 0; was = pos; }
    burst += dt;
    var lean0 = body.contains('input-mouse') ? want : [moving ? Math.sin(clock * 0.31) * 0.35 : 0, moving ? Math.sin(clock * 0.23) * 0.25 : 0];
    look[0] += ((moving ? lean0[0] : 0) - look[0]) * Math.min(1, dt * 4); look[1] += ((moving ? lean0[1] : 0) - look[1]) * Math.min(1, dt * 4);
    wall = wall || document.getElementById('wall');
    if (wall) wall.style.transform = core ? 'translate3d(' + (-look[0] * 16).toFixed(1) + 'px,' + (-look[1] * 10).toFixed(1) + 'px,0) scale(1.05)' : '';
    if (page !== shown) {
      if (shown >= 0 && moving) turn = { from: shown, dir: page > shown ? 1 : -1, t: 0 };
      shown = page; anim = {};
    }
    if (turn) { turn.t += dt; if (turn.t > 1.35) turn = null; }
    var flyer = stage.querySelector('.page:not(.leaving) .tile.flying');
    if (flyer && !flight) flight = { el: flyer, t: 0 };
    if (flight) { flight.t += dt; if (!flyer) { flight = null; landing = 0.0001; } }
    if (flat2d) { look = [0, 0]; if (wall) wall.style.transform = ''; }
    if (landing) { landing += dt; if (landing > 1.1) landing = 0; }

    var list = [], sheetW = COLS * TW + 3 * GX, sheetH = 3 * TH + 2 * GY;
    var mouse = body.contains('input-mouse');
    var first = page * PER, end = Math.min(tiles.length, (page + 1) * PER);
    if (row.strip) {
      if (!slide) slide = { x: pos, v: 0 };
      spring(slide, pos, dt, 150, 21); spring(aside, S.picked ? 1 : 0, dt, 150, 22);
      var near_ = layout === 'wall' ? 9 : layout === 'row' ? 4 : 6;
      first = Math.max(0, Math.floor(slide.x) - near_); end = Math.min(tiles.length, Math.ceil(slide.x) + near_ + 1);
    }
    for (var j = first; j < end; j++) {
      var t = tiles[j], cs = t.el.style, chosen = j === pos;
      var lean = chosen ? (mouse ? [parseFloat(cs.getPropertyValue('--rx')) || 0, parseFloat(cs.getPropertyValue('--ry')) || 0]
                                 : [moving ? Math.cos(clock * 1.05) * 1.5 : 0, moving ? Math.sin(clock * 1.05) * 4 : 0]) : [0, 0];
      var p = place(j, dt, chosen, lean, moving);
      if (row.strip) {                                              // one big row that slides under the choice
        var d = j - slide.x, near = clamp(d, -1.6, 1.6), away = clamp(aside.x, 0, 1);
        p.s = 1.22 + 0.2 * p.up;
        p.x = sheetW / 2 + d * 480 + clamp(d * 3, -1, 1) * 45 - away * (chosen ? 340 : 300);
        p.y = sheetH / 2 + (p.y - (Math.floor(j / COLS) % 3) * (TH + GY) - TH / 2) * 2;
        p.ry += -(1.5 - p.col) * 8 * (1 - p.up) * RAD - near * (12 + 34 * deep) * RAD * (1 - p.up);
        p.z += p.up * 110 * deep - Math.min(Math.abs(d), 3) * (30 + 190 * deep);
        if (!chosen) p.a *= d > 0 ? 1 - away : 1 - away * 0.6;
        p.i = clamp(Math.round(d) + 3, 0, 8); p.col = d < 0 ? 0 : 3;
        if (layout !== 'row') arrange(p, j, chosen, sheetW / 2, sheetH / 2, away);
      }
      if (turn) {                                                   // in from deep behind, one after another
        var k = settle((turn.t - p.i * 0.034) / 0.9), back = 1 - k;
        p.x += back * turn.dir * sheetW * 0.9; p.y += back * 80; p.z -= back * 1300;
        p.ry -= back * turn.dir * 200 * RAD; p.rz += back * turn.dir * 14 * RAD; p.a = clamp(k * 3, 0, 1);
      }
      if (flight) {
        if (t.el === flight.el) {                                   // draws back a little, then somersaults to the middle
          var q = clamp(flight.t / 1.04, 0, 1), m = smooth(q), wind = Math.pow(Math.sin(Math.PI * Math.min(q / 0.34, 1)), 2);
          p.s = p.s || 1; p.x += (sheetW / 2 - p.x) * m; p.y += (sheetH / 2 - p.y) * m; p.z = p.z * (1 - m) + 560 * m - 120 * wind;
          p.ry = p.ry * (1 - m) + (360 * m - 18 * wind) * RAD; p.rx *= 1 - m;
        } else {
          var b = smooth((flight.t - p.i * 0.014) / 0.76);
          p.x += b * (p.col - 1.5) * TW * 0.45; p.z -= b * 900; p.ry += b * (p.col - 1.5) * 60 * RAD; p.rx += b * 35 * RAD; p.a *= 1 - b;
        }
      }
      if (landing) { var n = settle((landing - p.i * 0.018) / 0.86); p.z -= (1 - n) * 700; p.rx -= (1 - n) * 70 * RAD; p.a *= clamp(n * 2, 0, 1); }
      p.t = t; list.push(p);
    }
    if (turn && turn.from >= 0) {                                   // the old page tumbles off one side
      for (var o = turn.from * PER; o < Math.min(tiles.length, (turn.from + 1) * PER); o++) {
        var col = o % COLS, l = Math.floor(o / COLS) % 3, d = turn.dir > 0 ? col : 3 - col;
        var g = clamp((turn.t - d * 0.04) / 0.52, 0, 1), e = g * g * (2.2 - 1.2 * g);
        if (g >= 1) continue;
        list.push({ x: col * (TW + GX) + TW / 2 - turn.dir * e * TW * 1.6, y: l * (TH + GY) + TH / 2, z: e * 380,
          rx: 0, ry: ((1.5 - col) * 8 + turn.dir * e * 95) * RAD, rz: -turn.dir * e * 10 * RAD, a: 1 - e, up: 0, t: tiles[o] });
      }
    }
    if (body.contains('office')) list = [];
    list.sort(function (x, y) { return x.z - y.z; });
    if (row.strip && layout !== 'row') list.sort(function (a, b) { return a.z - b.z; });
    if (row.strip) follow(list, box);
    draw(list, box, core || frost ? (slide ? slide.x * 480 : 0) : null, moving);
  }

  var made = {}, deep = 0;                                  // deep: 0 to 1, the studio's 3D depth
  function slabFor() {
    if (!mech) return meshes[0];
    var kind = YM.studio.cfg.shape, level = Math.round(deep * 4), key = kind + level;
    return made[key] || (made[key] = buildSlab(true, kind, 26 + level * 16));
  }
  /* The other screen layouts: where panel j sits when the choice is at slide.x. Design units; z is toward the person. */
  function arrange(p, j, chosen, cx, cy, away) {
    var d = j - slide.x, a, up = clamp(p.up, 0, 1), bob = p.rx;
    p.rz = 0; p.rx = bob; p.a = 1;
    if (layout === 'wheel') {                                     // a turning carousel seen a little from above
      a = d * 34 * RAD;
      p.x = cx + Math.sin(a) * 640; p.z = (Math.cos(a) - 1) * 640 + up * 90; p.y = cy - (1 - Math.cos(a)) * 105 + 25;
      p.ry = a * 0.92; p.s = 1.0 + 0.3 * up; p.a = clamp((5 - Math.abs(d)) * 0.8, 0, 1) * (0.55 + 0.45 * Math.max(0, Math.cos(a)));
    } else if (layout === 'wall') {                               // three high, curving round the person
      var x = (Math.floor(j / 3) - slide.x / 3) * 330, k = x / 750;
      p.x = cx + x; p.y = cy + (j % 3 - 1) * 196; p.z = clamp(k * k, 0, 2) * 190 - 60 + up * 170;
      p.ry = -clamp(k, -1.3, 1.3) * 38 * RAD * (1 - up); p.s = 0.82 + 0.16 * up; p.a = clamp((2.6 - Math.abs(k)) * 1.4, 0, 1);
    } else if (layout === 'deck') {                               // a stack going back; passed cards are dealt off to the side
      var back = Math.max(d, 0), gone = Math.max(-d, 0);
      p.x = cx - 170 + back * 165 - gone * 620; p.y = cy + 45 - back * 62 + gone * 90; p.z = -back * 270 + up * 80 + gone * 60;
      p.ry = (16 * (1 - up) + gone * 40) * RAD; p.rz = -gone * 14 * RAD; p.s = 1.25 + 0.2 * up;
      p.a = d < 0 ? clamp(1 + d * 0.8, 0, 1) : clamp((5.5 - d) * 0.5, 0, 1);
    } else if (layout === 'blades') {                             // a list down one side, the choice large beside it
      var side = clamp(Math.abs(d), 0, 1);
      p.x = cx + 250 - 800 * side; p.y = cy + d * 128; p.z = up * 90 - side * 20 - Math.abs(d) * 25;
      p.ry = (-9 * (1 - side) + 27 * side) * RAD; p.s = 1.85 - 1.28 * side; p.a = clamp((3.2 - Math.abs(d)) * 0.9, 0, 1);
    } else if (layout === 'orbit') {                              // the choice in the middle, the rest circling it
      a = d * 45 * RAD; var out = clamp(Math.abs(d), 0, 1);
      p.x = cx + Math.sin(a) * 640 * out; p.y = cy + Math.cos(a) * 265 * out; p.z = (1 - out) * 130 + (Math.cos(a) - 1) * 130 * out;
      p.ry = -Math.sin(a) * 24 * RAD * out; p.s = 1.55 - 1.0 * out; p.a = clamp((4.3 - Math.abs(d)) * 1.5, 0, 1);
    } else if (layout === 'drum') {                               // a drum turning top to bottom
      a = d * 34 * RAD;
      p.x = cx; p.y = cy + Math.sin(a) * 410; p.z = (Math.cos(a) - 1) * 520 + up * 100; p.rx = a * 0.95 + bob; p.ry = 0;
      p.s = 1.1 + 0.35 * up; p.a = clamp((2.8 - Math.abs(d)) * 0.9, 0, 1);
    } else if (layout === 'arch') {                               // over an arch: the choice at the middle of its foot
      a = d * 27 * RAD; var c_ = clamp(Math.abs(d), 0, 1);
      p.x = cx + Math.sin(a) * 660 + clamp(d * 2, -1, 1) * 70; p.y = cy + 120 - (1 - Math.cos(a)) * 420 - 0 * c_; p.z = up * 130 - Math.abs(d) * 40;
      p.rz = a * 0.55; p.ry = -Math.sin(a) * 18 * RAD; p.s = 1.5 - 0.82 * c_; p.a = clamp((3.8 - Math.abs(d)) * 0.9, 0, 1);
    } else if (layout === 'tunnel') {                             // flying down a tunnel: what is ahead waits, what is passed rushes by
      var far = Math.max(d, 0), past = Math.max(-d, 0), turnIn = clamp(far, 0, 1);
      a = d * 68 * RAD;
      p.x = cx + Math.sin(a) * 700 * turnIn - past * 700; p.y = cy - Math.cos(a) * 330 * turnIn * (1 - past) + past * 60; p.z = -far * 170 + up * 90 + past * 420;
      p.ry = -Math.sin(a) * 30 * RAD * turnIn + past * 55 * RAD; p.rz = Math.sin(a) * 8 * RAD * turnIn; p.s = 1.35 + 0.15 * up - 0.3 * turnIn;
      p.a = d < 0 ? clamp(1 + d, 0, 1) : clamp((5.5 - d) * 0.45, 0, 1);
    } else {                                                      // spiral: round and down, like a stair
      a = d * 46 * RAD;
      p.x = cx + Math.sin(a) * 470; p.z = (Math.cos(a) - 1) * 330 - Math.abs(d) * 45 + up * 90; p.y = cy + d * 108;
      p.ry = a * 0.7; p.rz = Math.sin(a) * 5 * RAD; p.s = 1.0 + 0.32 * up; p.a = clamp((3.6 - Math.abs(d)) * 0.8, 0, 1);
    }
    if (away) { p.x -= away * 260; if (!chosen) p.a *= 1 - away * 0.8; }
  }
  /* The invisible page tile under each panel is moved to where the panel is drawn, so a click lands on what is seen. */
  var held = [];
  function follow(list, box) {
    held.forEach(function (el) { el.style.translate = ''; el.style.scale = ''; el.style.zIndex = ''; el.style.pointerEvents = ''; }); held = [];
    if (layout === 'row' || turn || flight) return;
    var row = YM.state.rows[0], D_ = (flat2d ? 1e7 : 1600 - 750 * deep), ex = box.width / 2 / U + look[0] * 90 / U, ey = box.height * 0.45 / U + look[1] * 60 / U;
    list.forEach(function (p) {
      var el = p.t.el, k = D_ / Math.max(D_ - (flat2d ? 0 : p.z), 1), x = ex + (p.x - ex) * k, y = ey + (p.y - ey) * k, j = row.tiles.indexOf(p.t);
      el.style.translate = ((x - 750 - (j - row.pos) * 480) * U).toFixed(1) + 'px ' + ((y - box.height / 2 / U) * U).toFixed(1) + 'px';
      el.style.scale = ((p.s || 1) * k * TW / 430).toFixed(3); el.style.zIndex = Math.round(p.z + 3000);
      if (p.a < 0.25) el.style.pointerEvents = 'none';
      held.push(el);
    });
  }
  var layout = 'row';
  function draw(list, box, shiftX, moving) {
    gl.clear(gl.COLOR_BUFFER_BIT);
    var ox = box.left, oy = box.top, eye = [(box.left + box.width / 2 + look[0] * 90) * DPR, (box.top + box.height * 0.45 + look[1] * 60) * DPR];
    var res = [canvas.width, canvas.height], dist = (flat2d ? 1e7 : 1600 - 750 * deep) * U * DPR, size = U * DPR;
    if (shiftX != null) { if (fx_.beams) lights(moving); if (fx_.swirl) swirl([canvas.width / 2, canvas.height * 0.5], moving); if (fx_.floor) hologram(eye, dist, shiftX + look[0] * 160, moving); if (fx_.burst && !document.body.classList.contains('office')) shock(eye, dist); }
    list.forEach(function (p) {
      var tex = textureFor(p.t), empty = p.t.item.kind === 'link';
      if (!tex) return;
      var up = clamp(p.up, 0, 1), sz = size * (p.s || 1) * (flat2d ? 1 + up * 0.07 : 1), pos = [(ox + p.x * U) * DPR, (oy + p.y * U) * DPR, flat2d ? 0 : p.z * U * DPR], m = flat2d ? rot(0, 0, p.rz) : rot(p.rx, p.ry, p.rz);
      function halo(rgb, a, soft, drop, z) {
        gl.useProgram(glow.p); gl.bindVertexArray(quad.a);
        gl.uniformMatrix3fv(glow.rot, false, m); gl.uniform3f(glow.pos, pos[0], pos[1], pos[2] + z * sz);
        gl.uniform2fv(glow.eye, eye); gl.uniform2fv(glow.res, res); gl.uniform1f(glow.dist, dist); gl.uniform1f(glow.size, sz);
        gl.uniform2f(glow.reach, TW / 2 + soft * 2.2, TH / 2 + soft * 2.2 + Math.abs(drop)); gl.uniform2f(glow.half_, TW / 2 - 8, TH / 2 - 8);
        gl.uniform4f(glow.color, rgb[0], rgb[1], rgb[2], a * p.a); gl.uniform1f(glow.soft, soft); gl.uniform1f(glow.drop, drop);
        gl.drawArrays(gl.TRIANGLES, 0, quad.n);
      }
      if (core && !empty) halo([1.0, 0.04, 0.08], 0.38, 30, 0, -18);
      if (!empty && frost) { halo([1.0, 0.04, 0.05], 0.38, 52, 0, -20); halo([0.55, 0.0, 0.0], 0.20, 24, 16, -22); }
      else if (!empty && !core) halo(mech ? [0.30, 0.02, 0.05] : [0.01, 0.06, 0.15], mech ? 0.30 : 0.45, 34, 24, -22);
      if (up > 0.01) halo(frost ? [1.0, 0.10, 0.12] : mech ? [1.0, 0.10, 0.14] : [0.45, 0.80, 1.0], up * (empty ? 0.45 : 0.85), 46, 0, -20);
      var shape = slabFor();
      gl.useProgram(slab.p); gl.bindVertexArray(shape.a); gl.uniform1f(slab.shape, { cut: 0, round: 1, crest: 2 }[YM.studio.cfg.shape]);
      gl.uniform1f(slab.mech, mech ? 1 : 0); gl.uniform1f(slab.dk, core ? 1 : 0); gl.uniform1f(slab.time, clock); gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.uniformMatrix3fv(slab.rot, false, m); gl.uniform3fv(slab.pos, pos); gl.uniform2fv(slab.eye, eye); gl.uniform2fv(slab.res, res);
      gl.uniform1f(slab.dist, dist); gl.uniform1f(slab.size, sz); gl.uniform2f(slab.half_, TW / 2, TH / 2);
      gl.uniform1f(slab.alpha, p.a); gl.uniform1f(slab.rim, up); gl.uniform1f(slab.glint, (clock / 3.2 % 1) * 2.2 - 0.6);
      gl.drawArrays(gl.TRIANGLES, 0, shape.n);
      if (core && deep > 0.05 && !flight) {                   // its reflection in the floor below: the same slab, upside down
        gl.frontFace(gl.CCW);
        gl.uniformMatrix3fv(slab.rot, false, [m[0], -m[1], m[2], -m[3], m[4], -m[5], m[6], -m[7], m[8]]);
        gl.uniform3f(slab.pos, pos[0], pos[1] + (TH + 26) * sz, pos[2]); gl.uniform1f(slab.alpha, p.a * 0.20 * deep);
        gl.drawArrays(gl.TRIANGLES, 0, shape.n);
        gl.frontFace(gl.CW);
      }
      // arcs on the chosen one, and a short crackle over every panel as a page lands
      var charge = Math.max(up, turn && !p.leaving ? clamp(1 - Math.abs(turn.t - 0.75) * 2.5, 0, 1) * 0.8 : 0);
      if (mech && fx_.arcs && charge > 0.02) {
        gl.useProgram(fx.p); gl.bindVertexArray(quad.a);
        gl.uniformMatrix3fv(fx.rot, false, m); gl.uniform3f(fx.pos, pos[0], pos[1], pos[2] + 15 * sz);
        gl.uniform2fv(fx.eye, eye); gl.uniform2fv(fx.res, res); gl.uniform1f(fx.dist, dist); gl.uniform1f(fx.size, sz);
        gl.uniform2f(fx.reach, TW / 2 + 36, TH / 2 + 74); gl.uniform2f(fx.half_, TW / 2, TH / 2);
        gl.uniform1f(fx.time, document.body.classList.contains('no-motion') ? 0.3 : clock); gl.uniform1f(fx.power, charge * p.a);
        gl.drawArrays(gl.TRIANGLES, 0, quad.n);
      }
    });
    if (shiftX != null && fx_.sparks) front(moving);
  }

  function start() {
    stage = document.getElementById('stage');
    canvas = document.createElement('canvas'); canvas.id = 'panels'; canvas.setAttribute('aria-hidden', 'true');
    gl = canvas.getContext('webgl2', { alpha: true, antialias: true, premultipliedAlpha: true, depth: false, stencil: false, powerPreference: 'high-performance' });
    if (!gl) return;
    try {
      slab = program(VS, FS, 'rot pos eye res dist size pic alpha rim glint half_ mech time dk shape');
      glow = program(GVS, GFS, 'rot pos eye res reach dist size half_ color soft drop');
    } catch (e) { console.warn('Panels stay on the page: ' + e.message); return; }
    meshes = [buildSlab(false), buildSlab(true)];
    holo = program(HVS, HFS, 'eye res shift dist unit time spin mode at power'); buildHolo(); buildLayers(); buildCode();
    quad = vao(new Float32Array([-1, -1, 1, -1, -1, 1, -1, 1, 1, -1, 1, 1]), [[0, 2, 0]], 2);
    fx = program(GVS, FXS, 'rot pos eye res reach dist size half_ time power');
    gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    gl.enable(gl.CULL_FACE); gl.frontFace(gl.CW); gl.clearColor(0, 0, 0, 0);
    var frameEl = document.getElementById('frame'); frameEl.parentNode.insertBefore(canvas, frameEl);
    canvas.addEventListener('webglcontextlost', function () { document.body.classList.remove('gl'); canvas.style.display = 'none'; });
    document.body.classList.add('gl');
    requestAnimationFrame(frame);
    YM.arrive = function () { turn = { from: -1, dir: 1, t: 0 }; };          // the whole page flies in, as at start-up
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})(window.YM);
