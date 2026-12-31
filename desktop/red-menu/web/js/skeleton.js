/* A steadied 3D hand skeleton, between the hand model and the gestures. No camera and no model in here.

     joints   each of the 21 is smoothed on its own (the published "one euro" method: heavy when still, very light
              when moving, so it does not trail)
     bones    a real bone does not change length, so each keeps the length it has usually had (3D points only)
     jumps    one joint leaping while the wrist stays put is a misreading, and is reined in
     depth    how far the hand is, from how big it looks against its own 3D size (an estimate: it assumes an
              ordinary webcam's angle of view) */
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  var T = {
    calm: 2.2, quick: 18,          /* picture points */
    calm3d: 1.6, quick3d: 40,      /* 3D points, in metres */
    jump: 0.7,                     /* a joint may move this share of the hand's size, more than the wrist, in one look */
    learn: 0.04,                   /* how fast a bone's usual length is learned */
    focal: 0.87, aspect: 0.75      /* 60 degrees across, a 4:3 picture */
  };
  /* each joint and the one it hangs from, wrist outward */
  var PARENT = [-1, 0, 1, 2, 3, 0, 5, 6, 7, 0, 9, 10, 11, 0, 13, 14, 15, 0, 17, 18, 19];
  var PALM = [[0, 5], [0, 9], [0, 17], [5, 17], [5, 9]];

  function euro(calm, quick) {
    var at = null, speed = 0;
    function share(cut, dt) { return 1 / (1 + 1 / (2 * Math.PI * cut * dt)); }
    return function (v, dt) {
      if (at === null || dt === null) { at = v; speed = 0; return v; }
      speed += ((v - at) / dt - speed) * share(1.5, dt);
      at += (v - at) * share(calm + quick * Math.abs(speed), dt);
      return at;
    };
  }
  function filters(calm, quick) { var out = []; for (var i = 0; i < 21; i++) out.push([euro(calm, quick), euro(calm, quick), euro(calm, quick)]); return out; }
  function len(a, b) { return Math.hypot(a.x - b.x, a.y - b.y, (a.z || 0) - (b.z || 0)); }

  function distance(points, world) {
    var seen = PALM.map(function (s) {
      var a = points[s[0]], b = points[s[1]], c = world[s[0]], d = world[s[1]];
      var picture = Math.hypot(a.x - b.x, (a.y - b.y) * T.aspect), real = Math.hypot(c.x - d.x, c.y - d.y);
      return picture > 0.005 && real > 0.005 ? T.focal * real / picture : null;
    }).filter(function (v) { return v !== null; }).sort(function (a, b) { return a - b; });
    return seen.length ? seen[Math.floor(seen.length / 2)] : null;
  }

  function create() {
    var flat, deep, then = null, last = null, bone = [], far = euro(1.2, 4);
    function reset() { flat = filters(T.calm, T.quick); deep = filters(T.calm3d, T.quick3d); then = null; last = null; bone = []; far = euro(1.2, 4); }
    reset();
    /* hand: {points, world, ...} or null. now: milliseconds. Returns the same shape, steadied, with .distance in
       metres (or null). */
    function feed(hand, now) {
      if (!hand || !hand.points || hand.points.length < 21) { if (then !== null && now - then > 250) reset(); return hand; }
      if (then !== null && now - then > 250) reset();
      var dt = then === null ? null : Math.max(0.01, (now - then) / 1000); then = now;
      var raw = hand.points, size = Math.hypot(raw[9].x - raw[0].x, raw[9].y - raw[0].y) || 0.001;
      var moved = last ? { x: raw[0].x - last[0].x, y: raw[0].y - last[0].y } : { x: 0, y: 0 };
      var points = raw.map(function (p, i) {
        var x = p.x, y = p.y;
        if (last) {
          var dx = x - last[i].x - moved.x, dy = y - last[i].y - moved.y, over = Math.hypot(dx, dy) / (size * T.jump);
          if (over > 1) { x = last[i].x + moved.x + dx / over; y = last[i].y + moved.y + dy / over; }
        }
        return { x: flat[i][0](x, dt), y: flat[i][1](y, dt), z: flat[i][2](p.z || 0, dt) };
      });
      last = points;
      var world = null;
      if (hand.world && hand.world.length >= 21) {
        var soft = hand.world.map(function (p, i) { return { x: deep[i][0](p.x, dt), y: deep[i][1](p.y, dt), z: deep[i][2](p.z || 0, dt) }; });
        world = [soft[0]];
        for (var i = 1; i < 21; i++) {                 /* wrist outward: keep the direction, give the usual length */
          var a = PARENT[i], length = len(soft[i], soft[a]) || 1e-6;
          bone[i] = bone[i] === undefined ? length : bone[i] + (length - bone[i]) * T.learn;
          var k = bone[i] / length;
          world[i] = { x: world[a].x + (soft[i].x - soft[a].x) * k, y: world[a].y + (soft[i].y - soft[a].y) * k, z: world[a].z + (soft[i].z - soft[a].z) * k };
        }
      }
      var out = Object.assign({}, hand, { points: points, world: world || hand.world });
      var d = world ? distance(points, world) : null;
      out.distance = d === null ? null : far(d, dt);
      return out;
    }
    return { feed: feed, reset: reset };
  }

  YM.skeleton = { create: create, timing: T };
})(window.YM);
