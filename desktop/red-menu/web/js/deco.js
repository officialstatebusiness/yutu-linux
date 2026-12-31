/* The 3D things a person puts on their screen (Look studio): shapes built here from triangles, lit on the graphics
   chip, and words cut into thick letters. In 2D they stop turning and lose their shading, and keep their glow. */
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  var cv, gl, lit, flat, meshes = {}, words = {}, grips = [], running = false, clock = 0, last = 0, idle = 0, T = Math.PI * 2;

  /* ---------------- shapes: flat lists of point + normal ---------------- */
  function surface(nu, nv, at, out) {                      // a grid wrapped from a function of two numbers, normals from neighbours
    function normal(u, v) {
      var e = 0.001, p = at(u, v), a = at(u + e, v), b = at(u, v + e);
      var x = [a[0] - p[0], a[1] - p[1], a[2] - p[2]], y = [b[0] - p[0], b[1] - p[1], b[2] - p[2]];
      var n = [x[1] * y[2] - x[2] * y[1], x[2] * y[0] - x[0] * y[2], x[0] * y[1] - x[1] * y[0]], l = Math.hypot(n[0], n[1], n[2]) || 1;
      return p.concat([n[0] / l, n[1] / l, n[2] / l]);
    }
    for (var i = 0; i < nu; i++) for (var j = 0; j < nv; j++) {
      var u0 = i / nu, u1 = (i + 1) / nu, v0 = j / nv, v1 = (j + 1) / nv;
      [[u0, v0], [u1, v0], [u0, v1], [u0, v1], [u1, v0], [u1, v1]].forEach(function (q) { Array.prototype.push.apply(out, normal(q[0], q[1])); });
    }
  }
  function ball(out, cx, cy, cz, rx, ry, rz, lean) {
    var c = Math.cos(lean || 0), s = Math.sin(lean || 0);
    surface(24, 16, function (u, v) {
      var a = u * T, b = (v - 0.5) * Math.PI, x = Math.cos(b) * Math.cos(a) * rx, y = Math.sin(b) * ry;
      return [cx + x * c - y * s, cy + x * s + y * c, cz - Math.cos(b) * Math.sin(a) * rz];
    }, out);
  }
  function torus(out, R, r, tilt) {
    var c = Math.cos(tilt), s = Math.sin(tilt);
    surface(64, 12, function (u, v) {
      var a = u * T, b = v * T, q = R + r * Math.cos(b), x = Math.cos(a) * q, y = r * Math.sin(b), z = Math.sin(a) * q;
      return [x, y * c - z * s, y * s + z * c];
    }, out);
  }
  function facets(out, tris, mid) {
    mid = mid || [0, 0, 0];                             // sharp faces: one normal to a triangle, pointing away from the middle
    tris.forEach(function (t) {
      var a = t[0], b = t[1], d = t[2], x = [b[0] - a[0], b[1] - a[1], b[2] - a[2]], y = [d[0] - a[0], d[1] - a[1], d[2] - a[2]];
      var n = [x[1] * y[2] - x[2] * y[1], x[2] * y[0] - x[0] * y[2], x[0] * y[1] - x[1] * y[0]], l = Math.hypot(n[0], n[1], n[2]) || 1;
      var sign = n[0] * (a[0] + b[0] + d[0] - 3 * mid[0]) + n[1] * (a[1] + b[1] + d[1] - 3 * mid[1]) + n[2] * (a[2] + b[2] + d[2] - 3 * mid[2]) < 0 ? -1 : 1;
      t.forEach(function (p) { out.push(p[0], p[1], p[2], sign * n[0] / l, sign * n[1] / l, sign * n[2] / l); });
    });
  }
  function box(out, x, y, z, a, b, c) {                  // a block: middle, then half its width, height and depth
    var tris = [], half = [a, b, c];
    [0, 1, 2].forEach(function (k) { [-1, 1].forEach(function (s) {
      var i = (k + 1) % 3, j = (k + 2) % 3, at = [x, y, z];
      function p(u, v) { var q = at.slice(); q[k] += s * half[k]; q[i] += u * half[i]; q[j] += v * half[j]; return q; }
      tris.push([p(-1, -1), p(1, -1), p(1, 1)], [p(-1, -1), p(1, 1), p(-1, 1)]);
    }); });
    facets(out, tris, [x, y, z]);
  }
  var MAKE = {
    ring: function (o) { torus(o, 0.95, 0.07, 0.5); torus(o, 0.68, 0.06, -0.9); torus(o, 0.42, 0.05, 1.7); ball(o, 0, 0, 0, 0.18, 0.18, 0.18); },
    knot: function (o) {
      function path(u) { var a = u * T, r = 0.62 + 0.24 * Math.cos(3 * a); return [r * Math.cos(2 * a), r * Math.sin(2 * a), 0.3 * Math.sin(3 * a)]; }
      surface(160, 12, function (u, v) {
        var p = path(u), q = path(u + 0.002), t = [q[0] - p[0], q[1] - p[1], q[2] - p[2]], l = Math.hypot(t[0], t[1], t[2]) || 1;
        t = [t[0] / l, t[1] / l, t[2] / l];
        var n = [-t[1], t[0], 0], nl = Math.hypot(n[0], n[1]) || 1; n = [n[0] / nl, n[1] / nl, 0];
        var b = [t[1] * n[2] - t[2] * n[1], t[2] * n[0] - t[0] * n[2], t[0] * n[1] - t[1] * n[0]], a = v * T, r = 0.13;
        return [p[0] + r * (Math.cos(a) * n[0] + Math.sin(a) * b[0]), p[1] + r * (Math.cos(a) * n[1] + Math.sin(a) * b[1]), p[2] + r * (Math.cos(a) * n[2] + Math.sin(a) * b[2])];
      }, o);
    },
    crystal: function (o) {
      var tris = [], n = 6, i;
      for (i = 0; i < n; i++) {
        var a = i / n * T, b = (i + 1) / n * T, p = [Math.cos(a) * 0.55, -0.25, Math.sin(a) * 0.55], q = [Math.cos(b) * 0.55, -0.25, Math.sin(b) * 0.55];
        var P = [p[0], 0.35, p[2]], Q = [q[0], 0.35, q[2]];
        tris.push([[0, -1, 0], p, q], [p, P, Q], [p, Q, q], [[0, 1.05, 0], Q, P]);
      }
      facets(o, tris);
    },
    star: function (o) {
      var tris = [], pts = [], i;
      for (i = 0; i < 10; i++) { var a = i / 10 * T + T / 4, r = i % 2 ? 0.42 : 1; pts.push([Math.cos(a) * r, Math.sin(a) * r, 0]); }
      for (i = 0; i < 10; i++) { var p = pts[i], q = pts[(i + 1) % 10]; tris.push([[0, 0, 0.3], p, q], [[0, 0, -0.3], q, p]); }
      facets(o, tris);
    },
    cube: function (o) {
      var tris = [], s = 0.62;
      [[0, 1, 2], [1, 2, 0], [2, 0, 1]].forEach(function (ax) {
        [-1, 1].forEach(function (side) {
          function p(u, v, k, out) { var r = [0, 0, 0]; r[ax[0]] = side * (s + out); r[ax[1]] = u * k; r[ax[2]] = v * k; return r; }
          [[s, 0], [s * 0.45, 0.06]].forEach(function (f) { tris.push([p(-1, -1, f[0], f[1]), p(1, -1, f[0], f[1]), p(1, 1, f[0], f[1])], [p(-1, -1, f[0], f[1]), p(1, 1, f[0], f[1]), p(-1, 1, f[0], f[1])]); });
        });
      });
      facets(o, tris);
    },
    pagoda: function (o) {
      [[0.82, -0.62], [0.64, -0.14], [0.47, 0.32]].forEach(function (f) {
        var w = f[0], y = f[1], top = [0, y + 0.3, 0], c = [[-w, y, w], [w, y, w], [w, y, -w], [-w, y, -w]], tris = [];
        for (var i = 0; i < 4; i++) tris.push([top, c[i], c[(i + 1) % 4]]);
        facets(o, tris); box(o, 0, y - 0.13, 0, w * 0.5, 0.13, w * 0.5);
        c.forEach(function (p) { ball(o, p[0], p[1] + 0.06, p[2], 0.07, 0.07, 0.07); });
      });
      ball(o, 0, 0.76, 0, 0.06, 0.2, 0.06); ball(o, 0, 0.98, 0, 0.08, 0.08, 0.08); box(o, 0, -0.95, 0, 0.62, 0.07, 0.62);
    },
    coin: function (o) {                                    // an old round coin with a square hole
      torus(o, 0.82, 0.13, Math.PI / 2); torus(o, 0.62, 0.035, Math.PI / 2);
      [[0, 0.5, 0.34, 0.17], [0, -0.5, 0.34, 0.17], [-0.5, 0, 0.17, 0.34], [0.5, 0, 0.17, 0.34]].forEach(function (b) { box(o, b[0], b[1], 0, b[2], b[3], 0.07); });
      [[0, 0.3, 0.33, 0.04], [0, -0.3, 0.33, 0.04], [-0.3, 0, 0.04, 0.33], [0.3, 0, 0.04, 0.33]].forEach(function (b) { box(o, b[0], b[1], 0, b[2], b[3], 0.12); });
      [[1, 1], [-1, 1], [1, -1], [-1, -1]].forEach(function (s) { box(o, s[0] * 0.48, s[1] * 0.48, 0, 0.15, 0.15, 0.07); });
    },
    lotus: function (o) {
      [[8, 0.56, 0.5, 0], [6, 0.34, 0.85, 0.5], [4, 0.14, 1.25, 0.2]].forEach(function (ring) {
        for (var i = 0; i < ring[0]; i++) {
          var a = (i + ring[3]) / ring[0] * T, up = ring[2];
          surface(14, 10, function (u, v) {
            var s = u, wide = Math.sin(Math.PI * Math.min(0.96, s * 0.92 + 0.04)) * 0.24, side = (v - 0.5) * 2 * wide;
            var out = 0.08 + s * 0.85 * Math.cos(up * 0.8), y = -0.4 + s * s * 0.95 * Math.sin(up * 0.8) + side * side * 0.8 + ring[1] * 0.25;
            return [Math.cos(a) * out - Math.sin(a) * side, y, Math.sin(a) * out + Math.cos(a) * side];
          }, o);
        }
      });
      ball(o, 0, -0.2, 0, 0.17, 0.12, 0.17);
    },
    cloud: function (o) {
      [[-0.55, -0.05, 0.3], [-0.18, 0.18, 0.4], [0.28, 0.12, 0.36], [0.62, -0.08, 0.26], [0.05, -0.12, 0.34]].forEach(function (c) { ball(o, c[0], c[1], 0, c[2], c[2], c[2] * 0.7); });
      ball(o, 0, -0.26, 0, 0.82, 0.16, 0.24); ball(o, -0.85, -0.3, 0, 0.3, 0.07, 0.1, -0.25); ball(o, 0.9, -0.34, 0, 0.26, 0.06, 0.09, 0.2);
    },
    planet: function (o) { ball(o, 0, 0, 0, 0.52, 0.52, 0.52); torus(o, 0.82, 0.045, 0.35); torus(o, 0.96, 0.025, 0.35); ball(o, 0.75, 0.55, 0, 0.1, 0.1, 0.1); },
    helix: function (o) {
      function strand(phase) { surface(120, 8, function (u, v) {
        var a = u * T * 1.6 + phase, y = (u - 0.5) * 2, b = v * T, q = 0.42 + Math.cos(b) * 0.08;
        return [Math.cos(a) * q, y + Math.sin(b) * 0.08, Math.sin(a) * q];
      }, o); }
      strand(0); strand(Math.PI);
      for (var i = 0; i <= 8; i++) { var u = i / 8, a = u * T * 1.6, y = (u - 0.5) * 2;
        for (var k = -3; k <= 3; k++) ball(o, Math.cos(a) * 0.42 * k / 3.6, y, Math.sin(a) * 0.42 * k / 3.6, 0.045, 0.035, 0.045); }
    },
    drone: function (o) {
      ball(o, 0, 0, 0, 0.42, 0.34, 0.38); ball(o, 0, 0.02, 0.34, 0.16, 0.16, 0.12);
      torus(o, 0.56, 0.035, 0.15);
      [-1, 1].forEach(function (s) {
        facets(o, [[[s * 0.4, 0.1, 0], [s * 1.05, 0.5, -0.1], [s * 0.95, 0.12, 0]], [[s * 0.4, -0.08, 0], [s * 0.9, -0.5, -0.1], [s * 0.78, -0.12, 0]]]);
        box(o, s * 0.62, 0, 0, 0.09, 0.14, 0.2); ball(o, s * 0.62, 0, -0.24, 0.07, 0.09, 0.09);
      });
      ball(o, 0, 0.45, 0, 0.03, 0.16, 0.03); ball(o, 0, 0.62, 0, 0.06, 0.06, 0.06);
    },
    heart: function (o) {
      surface(64, 24, function (u, v) {
        var a = u * T, k = Math.sin(v * Math.PI), x = Math.pow(Math.sin(a), 3), y = (13 * Math.cos(a) - 5 * Math.cos(2 * a) - 2 * Math.cos(3 * a) - Math.cos(4 * a)) / 16;
        return [x * k * 0.95, y * k * 0.95 + 0.08 * k, -Math.cos(v * Math.PI) * 0.34];
      }, o);
    },
    rabbit: function (o) {
      ball(o, 0, -0.42, -0.05, 0.46, 0.44, 0.4);                        // body
      ball(o, 0, 0.14, 0.06, 0.36, 0.33, 0.33);                         // head
      ball(o, -0.19, 0.68, 0.02, 0.11, 0.38, 0.07, 0.22); ball(o, 0.19, 0.68, 0.02, 0.11, 0.38, 0.07, -0.22);
      ball(o, -0.13, 0.2, 0.36, 0.055, 0.07, 0.04); ball(o, 0.13, 0.2, 0.36, 0.055, 0.07, 0.04);
      ball(o, 0, 0.07, 0.39, 0.045, 0.035, 0.035);
      ball(o, -0.22, -0.8, 0.22, 0.17, 0.09, 0.22); ball(o, 0.22, -0.8, 0.22, 0.17, 0.09, 0.22);
      ball(o, 0, -0.55, -0.45, 0.14, 0.14, 0.14);
    }
  };

  /* ---------------- drawing ---------------- */
  function program(vs, fs, names) {
    var p = gl.createProgram();
    [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]].forEach(function (s) {
      var sh = gl.createShader(s[0]); gl.shaderSource(sh, s[1]); gl.compileShader(sh);
      if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(sh));
      gl.attachShader(p, sh);
    });
    gl.linkProgram(p); if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
    var u = { p: p }; names.split(' ').forEach(function (n) { u[n] = gl.getUniformLocation(p, n); }); return u;
  }
  var HEAD = '#version 300 es\nprecision highp float;';
  var VS = HEAD + 'layout(location=0) in vec3 p; layout(location=1) in vec3 n; uniform mat3 rot; uniform vec2 at, res; uniform float size, grow;' +
    'out vec3 N; void main(){ vec3 w = rot * (p + n * grow) * size; float k = 900.0 / (900.0 - w.z); N = rot * n;' +
    ' vec2 s = at + vec2(w.x, -w.y) * k; gl_Position = vec4(s.x / res.x * 2.0 - 1.0, 1.0 - s.y / res.y * 2.0, -w.z / 2000.0, 1.0); }';
  var FS = HEAD + 'in vec3 N; uniform vec3 tint; uniform float glow, shade, time; out vec4 o;' +
    'void main(){ vec3 n = normalize(N); if (glow < 0.5 && n.z < 0.0) n = -n; float d = max(dot(n, normalize(vec3(-0.45, 0.65, 0.6))), 0.0);' +
    ' float spec = pow(max(dot(n, normalize(vec3(-0.25, 0.35, 0.9))), 0.0), 40.0), rim = pow(1.0 - abs(n.z), 2.0);' +
    ' if (glow > 0.5) { float a = pow(abs(n.z), 2.0) * 0.28; o = vec4(tint * a, a * 0.4); return; }' +
    ' vec3 c = mix(tint * 0.75, tint * (0.22 + 0.9 * d) + vec3(spec) * 0.9 + mix(tint, vec3(1.0), 0.4) * rim * 0.85, shade);' +
    ' c += tint * 0.12 * step(0.9, fract(gl_FragCoord.y / 6.0 - time * 1.5)); o = vec4(c, 1.0); }';
  var TVS = HEAD + 'layout(location=0) in vec2 p; uniform mat3 rot; uniform vec2 at, res, half_; uniform float depth; out vec2 uv;' +
    'void main(){ uv = p * 0.5 + 0.5; vec3 w = rot * vec3(p.x * half_.x, p.y * half_.y, depth); float k = 900.0 / (900.0 - w.z);' +
    ' vec2 s = at + vec2(w.x, -w.y) * k; gl_Position = vec4(s.x / res.x * 2.0 - 1.0, 1.0 - s.y / res.y * 2.0, -w.z / 2000.0, 1.0); }';
  var TFS = HEAD + 'in vec2 uv; uniform sampler2D pic; uniform vec3 tint; uniform float face; out vec4 o;' +
    'void main(){ float a = texture(pic, vec2(uv.x, 1.0 - uv.y)).a; if (a < 0.4) discard;' +
    ' vec3 c = face > 0.5 ? mix(tint, vec3(1.0), 0.15 + uv.y * 0.55) : tint * (0.25 + face); o = vec4(c, 1.0); }';

  function mesh(type) {
    if (!meshes[type]) {
      var d = []; MAKE[type](d);
      var a = gl.createVertexArray(); gl.bindVertexArray(a); gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(d), gl.STATIC_DRAW);
      gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 24, 0);
      gl.enableVertexAttribArray(1); gl.vertexAttribPointer(1, 3, gl.FLOAT, false, 24, 12);
      meshes[type] = { a: a, n: d.length / 6 };
    }
    return meshes[type];
  }
  function word(text) {
    var key = YM.studio.cfg.font + '|' + text, t = words[key];
    if (!t) {
      var c = document.createElement('canvas'), g = c.getContext('2d'), font = '900 128px ' + YM.studio.face();
      g.font = font; c.width = Math.min(2048, Math.ceil(g.measureText(text).width) + 24); c.height = 176;
      g.font = font; g.textAlign = 'center'; g.textBaseline = 'middle'; g.fillStyle = '#fff'; g.fillText(text, c.width / 2, 90); YM.studio.cut(c);
      t = words[key] = { tex: gl.createTexture(), w: c.width / c.height };
      gl.bindTexture(gl.TEXTURE_2D, t.tex); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, c); gl.generateMipmap(gl.TEXTURE_2D);
    }
    return t;
  }
  function colour(hue) {                                    // the menu's red, turned as far as asked
    var m = YM.studio.matrix(hue);
    return [0, 1, 2].map(function (r) { return Math.max(0, Math.min(1, m[r] * 1.0 + m[3 + r] * 0.14 + m[6 + r] * 0.18)); });
  }
  function turn(rx, ry) {
    var a = Math.cos(rx), b = Math.sin(rx), c = Math.cos(ry), d = Math.sin(ry);
    return [c, b * d, -a * d, 0, a, b, d, -b * c, a * c];
  }
  function still() { return document.body.classList.contains('no-motion'); }

  function draw(now) {
    var cfg = YM.studio.cfg, list = cfg.objects;
    if (!list.length) { gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT); running = false; return; }
    requestAnimationFrame(draw);
    if (document.body.classList.contains('resting')) return;
    if (!document.hasFocus() && ++idle % 10) return;
    clock += Math.min(0.05, (now - (last || now)) / 1000); last = now;
    var dpr = Math.min(1.5, devicePixelRatio || 1), W = Math.round(innerWidth * dpr), H = Math.round(innerHeight * dpr);
    if (cv.width !== W || cv.height !== H) { cv.width = W; cv.height = H; }
    gl.viewport(0, 0, W, H); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    if (document.body.classList.contains('at-desktop')) return;
    var unit = Math.min(innerHeight / 1080, innerWidth / 1650), deep = cfg.dim === '3d', moving = !still();
    list.forEach(function (o, i) {
      var t = moving ? clock * o.spin : 0, at = [o.x * W, o.y * H + (deep && moving ? Math.sin(clock * 1.2 + i) * 6 * dpr : 0)];
      var size = o.size * unit * dpr, rot = deep ? turn(0.25 + Math.sin(t * 0.7 + i) * 0.12, /^(text|coin|cloud|heart|drone)$/.test(o.type) ? Math.sin(t * 0.8 + i) * 0.55 : t * 0.9) : turn(0, 0), tint = colour((cfg.hue + o.hue) % 360);
      gl.clear(gl.DEPTH_BUFFER_BIT);
      if (o.type === 'text') {
        if (!o.text) return;
        var w = word(o.text), half = [size * 0.62 * w.w, size * 0.62];
        gl.useProgram(flat.p); gl.bindVertexArray(flat.a); gl.bindTexture(gl.TEXTURE_2D, w.tex);
        gl.uniformMatrix3fv(flat.rot, false, rot); gl.uniform2f(flat.at, at[0], at[1]); gl.uniform2f(flat.res, W, H); gl.uniform2f(flat.half_, half[0], half[1]); gl.uniform3fv(flat.tint, tint);
        for (var k = deep ? 14 : 1; k >= 0; k--) {
          gl.uniform1f(flat.depth, -k * size * 0.022); gl.uniform1f(flat.face, k ? (deep ? 0.35 * (1 - k / 14) : 0.2) : 1);
          gl.drawArrays(gl.TRIANGLES, 0, 6);
        }
        return;
      }
      var m = mesh(o.type);
      gl.useProgram(lit.p); gl.bindVertexArray(m.a);
      gl.uniformMatrix3fv(lit.rot, false, rot); gl.uniform2f(lit.at, at[0], at[1]); gl.uniform2f(lit.res, W, H); gl.uniform1f(lit.size, size);
      gl.uniform3fv(lit.tint, tint); gl.uniform1f(lit.shade, deep ? 1 : 0); gl.uniform1f(lit.time, moving ? clock : 0);
      gl.depthMask(false); gl.uniform1f(lit.glow, 1); gl.uniform1f(lit.grow, 0.09); gl.drawArrays(gl.TRIANGLES, 0, m.n);
      gl.depthMask(true); gl.uniform1f(lit.glow, 0); gl.uniform1f(lit.grow, 0); gl.drawArrays(gl.TRIANGLES, 0, m.n);
    });
  }

  /* ---------------- while the editor is open, each thing has a handle to drag it by ---------------- */
  function handles() {
    grips.forEach(function (g) { g.remove(); }); grips = [];
    if (!YM.studio.open) return;
    YM.studio.cfg.objects.forEach(function (o, i) {
      var g = document.createElement('div'); g.className = 'grip'; g.textContent = i + 1;
      g.style.left = o.x * 100 + '%'; g.style.top = o.y * 100 + '%';
      g.addEventListener('pointerdown', function (e) {
        e.preventDefault(); g.setPointerCapture(e.pointerId);
        function move(ev) {
          var x = Math.max(0.02, Math.min(0.98, ev.clientX / innerWidth)), y = Math.max(0.04, Math.min(0.96, ev.clientY / innerHeight));
          g.style.left = x * 100 + '%'; g.style.top = y * 100 + '%'; YM.studio.moved(i, x, y);
        }
        function up() { g.removeEventListener('pointermove', move); g.removeEventListener('pointerup', up); YM.studio.dropped(); }
        g.addEventListener('pointermove', move); g.addEventListener('pointerup', up);
      });
      document.body.appendChild(g); grips.push(g);
    });
  }
  function changed() {
    handles();
    if (gl && !running) { running = true; requestAnimationFrame(draw); }
  }

  function start() {
    cv = document.createElement('canvas'); cv.id = 'deco'; cv.setAttribute('aria-hidden', 'true');
    gl = cv.getContext('webgl2', { alpha: true, antialias: true, premultipliedAlpha: true });
    if (!gl) return;
    try {
      lit = program(VS, FS, 'rot at res size grow tint glow shade time');
      flat = program(TVS, TFS, 'rot at res half_ depth pic tint face');
    } catch (e) { console.warn('3D things are off: ' + e.message); gl = null; return; }
    flat.a = gl.createVertexArray(); gl.bindVertexArray(flat.a); gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, -1, 1, 1, -1, 1, 1]), gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 8, 0);
    gl.enable(gl.DEPTH_TEST); gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA); gl.clearColor(0, 0, 0, 0);
    document.body.appendChild(cv);
    YM.studio.changed = changed; changed();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})(window.YM);
