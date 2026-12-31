/* Hand gestures: turns the 21 points of one hand into the menu's own actions. No camera and no model in here
   (senses.js feeds it), so it can be tested with made-up hands.

     first finger only           a pointer on the screen; pinch then clicks what it is on
     open palm, flick            left / right / up / down
     pinch and drag              step along, one tile for each bit of travel
     pinch and let go            open
     fist, held                  back
     two fingers (V), held       menu
     three fingers, push/pull    zoom: toward the camera is in, away is out
     thumb up, held              open
*/
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  var T = {
    settle: 250,                 /* a hand must be in view this long before it does anything */
    lost: 200,                   /* and may vanish this long without being forgotten */
    pinchIn: 0.34, pinchOut: 0.55,       /* thumb tip to index tip, against the hand's own size */
    dragStep: 0.065,             /* share of the picture's width for one step */
    tapMax: 700,
    longPress: 600,              /* a pinch held this long while pointing is a long press */
    swipeWindow: 500, swipeX: 0.1, swipeY: 0.1, swipeRatio: 1.25,
    palmStep: 1.13, palmStill: 0.07,   /* an open hand held in place, moved nearer or farther, zooms too */
    swipeRest: 550,              /* after a flick, ignore the hand coming back */
    score: 0.6,
    aimKeep: 1500,               /* a pinch this soon after pointing clicks where the pointer was, never "open" */
    aimSettle: 130,              /* the pointer stays put this long after a pinch is let go, while the fingers open */
    zoomSettle: 250,             /* three fingers held this long before the distance counts */
    zoomGap: 250, zoomBack: 800,  /* at least this long between steps, and longer before turning round */
    zoomStep: 1.12,              /* this much nearer or farther for one step of zoom */
    swipeLose: 300,              /* a flick survives this long of the hand being read differently (it blurs) */
    learned: null,               /* (points) -> {label, sure}: this person's own hand learner */
    learnedSure: 0.72,
    aimBox: { left: 0.3, right: 0.7, top: 0.24, bottom: 0.6 },   /* where the fingertip goes to cover the whole screen */
    track: null,                 /* (tip, now) -> tip: Kristal's own model, in place of the smoothing below */
    aimModel: null,              /* (features) -> {x, y}, learned from this person by the calibration */
    aimCalm: 1.8, aimQuick: 10,  /* smoothing: heavier while the hand is nearly still, very light while it travels */
    aimStill: 0.007,             /* smaller shifts than this are trembling: the pointer stays put (adds no delay) */
    aimLead: 0.05,               /* seconds the pointer runs ahead of a moving hand, to make up for the camera */
    aimGrace: 350,               /* the pointer stays through a moment of the hand being read differently */
    aimPinchIn: 0.45,            /* while pointing, this close counts as a pinch ... */
    aimPinchMax: 0.6,            /* ... or half as far apart as the thumb usually rests, up to this */
    aimBack: 150,                /* the click lands where the pointer was just before the fingers moved */
    aimFreeze: 180               /* the longest the pointer waits for a pinch that does not come */
  };
  var HOLDS = { Closed_Fist: { act: 'back', ms: 700 }, Victory: { act: 'menu', ms: 800 }, Thumb_Up: { act: 'ok', ms: 800 } };

  function dist(a, b) { return Math.hypot(a.x - b.x, a.y - b.y); }

  /* How straight a finger is (1 = straight). With the hand model's own 3D points this holds up when the finger
     points at the screen; in the flat picture alone it would look short. */
  function d3(a, b) { return Math.hypot(a.x - b.x, a.y - b.y, (a.z || 0) - (b.z || 0)); }
  function straight(w, k) { return d3(w[k], w[k + 3]) / (d3(w[k], w[k + 1]) + d3(w[k + 1], w[k + 2]) + d3(w[k + 2], w[k + 3]) || 1); }
  function fingers(p, world) {
    if (world && world.length >= 21) return [5, 9, 13, 17].map(function (k) { var s = straight(world, k); return s > 0.88 ? 1 : s < 0.78 ? 0 : 0.5; });
    return [5, 9, 13, 17].map(function (k) { return dist(p[0], p[k + 3]) > dist(p[0], p[k + 1]) * 1.2 ? 1 : 0; });
  }
  function pointing(f) { return f[0] === 1 && f[1] < 1 && f[2] < 1 && f[3] < 1 && f[1] + f[2] + f[3] <= 0.5; }
  function within(v, lo, hi) { return Math.max(0, Math.min(1, (v - lo) / (hi - lo))); }

  /* Speed-aware smoothing (the published "one euro" method): the faster it moves, the less it is smoothed. */
  function smoother(calm, quick, still, lead) {
    var at = null, speed = 0, then = 0, shown = null;
    function share(cut, dt) { return 1 / (1 + 1 / (2 * Math.PI * cut * dt)); }
    return function (v, now) {
      if (at === null || now - then > 500) { at = shown = v; speed = 0; then = now; return at; }
      var dt = Math.max(0.01, (now - then) / 1000); then = now;
      speed += ((v - at) / dt - speed) * share(1.2, dt);
      at += (v - at) * share(calm + quick * Math.abs(speed), dt);
      var moving = Math.max(0, Math.min(1, (Math.abs(speed) - 0.15) / 0.35));      /* no running ahead of a hand at rest */
      var next = Math.max(0, Math.min(1, at + speed * lead * moving));
      if (moving > 0 || Math.abs(next - shown) > still) shown = next;
      return shown;
    };
  }

  function create(options) {
    var t = Object.assign({}, T, options || {}), s;
    function reset() { s = { zoom: null, settleUntil: 0, block: null, since: null, seen: 0, pinch: null, trail: [], trailAt: 0, palm: null, restUntil: 0, pose: null, poseAt: 0, fired: false, aim: null, aimAt: 0, click: null, closing: 0, openGap: 0, frozen: 0, path: [], sx: smoother(t.aimCalm, t.aimQuick, t.aimStill, t.aimLead), sy: smoother(t.aimCalm, t.aimQuick, t.aimStill, t.aimLead) }; }
    reset();

    /* hand: {points: [{x, y}] * 21 in picture shares, gesture: name, score} or null. now: milliseconds.
       Returns {acts: [...], hold: 0..1, pose: name, pinched: bool, point: {x, y} or null,
       aim: {x, y} in screen shares while pointing, else null}. */
    function feed(hand, now) {
      var out = { acts: [], hold: 0, pose: '', pinched: false, point: null, aim: null };
      if (!hand || !hand.points || hand.points.length < 21) {
        if (s.since !== null && now - s.seen > t.lost) reset();
        return out;
      }
      if (s.since === null) s.since = now;
      s.seen = now;
      /* the picture is flipped, so that the person's right is the screen's right */
      var p = hand.points.map(function (q) { return { x: 1 - q.x, y: q.y }; });
      var palm = { x: (p[0].x + p[5].x + p[9].x + p[13].x + p[17].x) / 5, y: (p[0].y + p[5].y + p[9].y + p[13].y + p[17].y) / 5 };
      var size = dist(p[0], p[9]) || 0.001;
      var pose = hand.score >= t.score ? hand.gesture : '';
      var f = fingers(p, hand.world), flat = f[0] + f[1] + f[2] + f[3] >= 3.5 && f[3] > 0;
      /* the person's own learner, when it is sure, has the last word on the shape */
      var said = t.learned && t.learned(hand.world && hand.world.length >= 21 ? hand.world : p), own = said && said.sure >= t.learnedSure ? said.label : '';
      if (own === 'open') { flat = true; pose = 'Open_Palm'; }
      else if (own === 'fist') pose = 'Closed_Fist';
      else if (own === 'point') { f = [1, 0, 0, 0]; flat = false; pose = ''; }
      else if (own === 'relaxed') { flat = false; if (!HOLDS[pose] || pose === 'Closed_Fist') pose = ''; }
      var held = own === 'relaxed' || own === 'point';           /* shapes that are never a pinch starting */
      var three = own === 'three' || (!own && f[3] === 0 && f[0] > 0 && f[1] > 0 && f[2] > 0 && f[0] + f[1] + f[2] >= 2.5);
      var depth = hand.distance || null;
      /* three fingers up (index, middle, ring; little finger down): nothing else counts while the hand is so */
      if (!s.click && !s.pinch && three) {
        if (!s.zoom) s.zoom = { at: now, base: 0 };
        s.zoom.seen = now;
        if (now - s.zoom.at >= t.zoomSettle) {
          var near = depth ? 1 / depth : size;               /* bigger means nearer either way */
          var grown = s.zoom.base ? near / s.zoom.base : 1;
          if (!s.zoom.base) s.zoom.base = near;
          else {
            var want = grown >= t.zoomStep ? 'zoomin' : grown <= 1 / t.zoomStep ? 'zoomout' : '', z = s.zoom;
            if (want && now - (z.stepped || 0) >= (z.last && z.last !== want ? t.zoomBack : t.zoomGap)) {
              out.acts.push(want); z.stepped = now; z.last = want; z.base = near;
            }
          }
        }
        s.trail = []; s.pose = null; s.aim = null; s.restUntil = now + t.swipeRest;
        return out;
      }
      if (s.zoom && now - s.zoom.seen < t.lost) { s.trail = []; return out; }   /* a moment of a finger read differently */
      s.zoom = null;
      if (flat && (!pose || pose === 'None')) pose = 'Open_Palm';        /* a moving palm is often left unnamed */
      out.pose = pose; out.point = palm;
      if (now - s.since < t.settle) return out;

      /* Pinch while pointing: it clicks the moment thumb and index meet, at any hand angle (3D points), and the
         hand may look like a fist to the model. A real fist has a curled index, which does not count. */
      var w = hand.world && hand.world.length >= 21 ? hand.world : p;
      var close3 = d3(w[4], w[8]) / (d3(w[0], w[9]) || 0.001);
      if (s.click) {                                   /* clicked: nothing more until the fingers open again */
        out.aim = s.aim; s.aimAt = now; s.trail = [];
        /* let go: the fingers are clearly further apart than they were at their closest (they need not open wide) */
        s.click.low = Math.min(s.click.low, close3);
        if (close3 > s.click.open || close3 > s.click.low + 0.18) {
          if (!s.click.long) out.acts.push('click');
          /* fingers left only half open must not count again: until they open properly, only a clear new closing does */
          s.block = Math.max(0.2, close3 - 0.18);
          s.click = null; s.settleUntil = now + t.aimSettle; s.restUntil = now + t.swipeRest; return out;
        }
        out.pinched = true;
        if (!s.click.long) {
          if (now - s.click.at >= t.longPress) { s.click.long = true; out.acts.push('long'); }
          else out.hold = (now - s.click.at) / t.longPress;
        }
        return out;
      }
      if (s.aim && now < s.settleUntil) { out.aim = s.aim; s.aimAt = now; s.trail = []; return out; }
      if (s.aim && !s.pinch && now - s.aimAt <= t.aimKeep) {
        var near = Math.max(t.aimPinchIn, Math.min(t.aimPinchMax, s.openGap * 0.5)), bent = straight(w, 5) > 0.68;
        if (s.block !== null && close3 > near) s.block = null;
        s.closing = bent && !held && close3 < (s.block === null ? near : s.block) ? s.closing + 1 : 0;
        if (s.closing >= 2) {                          /* two looks in a row, so one bad picture cannot click */
          var back = s.path.filter(function (q) { return q.t <= now - t.aimBack; }).pop();
          if (back) s.aim = back.aim;
          s.click = { open: near + 0.15, low: close3, at: now, long: false }; s.closing = 0; s.aimAt = now; s.trail = []; s.pose = null;
          out.aim = s.aim; out.pinched = true;
          return out;
        }
        /* the thumb is on its way: hold the pointer on the target */
        if (bent && close3 < s.openGap * 0.6) { if (!s.frozen) s.frozen = now; } else s.frozen = 0;
        if (s.closing || (s.frozen && now - s.frozen < t.aimFreeze)) { out.aim = s.aim; s.aimAt = now; s.trail = []; return out; }
      }

      /* pinch: thumb and index touching while the index is still stretched out (a fist is not a pinch) */
      var gap = dist(p[4], p[8]) / size, reach = dist(p[0], p[8]) / size;
      var pinched = pose !== 'Closed_Fist' && !(held && !s.pinch) && reach > 1.05 && (s.block === null || close3 < s.block) && gap < (s.pinch ? t.pinchOut : s.aim && now - s.aimAt <= t.aimKeep ? t.aimPinchIn : t.pinchIn);
      if (pinched) {
        if (!s.pinch) s.pinch = { at: now, x: palm.x, y: palm.y, moved: false, aimed: !!s.aim && now - s.aimAt <= t.aimKeep };
        if (s.pinch.aimed) {                                                  /* held still: no dragging */
          out.pinched = true; out.aim = s.aim; s.trail = []; s.pose = null;
          if (!s.pinch.long && now - s.pinch.at >= t.longPress) { s.pinch.long = true; out.acts.push('long'); }
          return out;
        }
        var dx = palm.x - s.pinch.x, dy = palm.y - s.pinch.y;
        if (Math.abs(dx) >= t.dragStep && Math.abs(dx) >= Math.abs(dy)) {
          out.acts.push(dx > 0 ? 'right' : 'left'); s.pinch.x += dx > 0 ? t.dragStep : -t.dragStep; s.pinch.y = palm.y; s.pinch.moved = true;
        } else if (Math.abs(dy) >= t.dragStep * 1.3) {
          out.acts.push(dy > 0 ? 'down' : 'up'); s.pinch.y += (dy > 0 ? 1 : -1) * t.dragStep * 1.3; s.pinch.x = palm.x; s.pinch.moved = true;
        }
        out.pinched = true; s.trail = []; s.pose = null;
        return out;
      }
      if (s.pinch) {
        if (s.pinch.aimed) { if (!s.pinch.long) { out.acts.push('click'); out.aim = s.aim; } }
        else if (!s.pinch.moved && now - s.pinch.at <= t.tapMax) out.acts.push('ok');
        s.pinch = null; s.restUntil = now + t.swipeRest; s.trail = [];
        return out;
      }

      var keeping = s.aim && now - s.aimAt <= t.aimGrace && f[0] > 0 && !flat;
      if (!HOLDS[pose] && pose !== 'Open_Palm' && (pointing(f) || keeping)) {
        /* the fingertip steers, so that tilting the finger moves the pointer as much as moving the hand; a pinch
           moves the tip too, which is why a click uses where the pointer was just before (aimBack) */
        out.feat = [p[8].x, p[8].y, p[5].x, p[5].y];
        var b = t.aimBox, tip = t.track ? t.track(p[8], now) : p[8];
        var to = t.aimModel && !t.track ? t.aimModel(out.feat) : { x: within(tip.x, b.left, b.right), y: within(tip.y, b.top, b.bottom) };
        s.aim = t.track ? to : { x: s.sx(to.x, now), y: s.sy(to.y, now) };
        if (pointing(f)) s.aimAt = now;
        s.openGap = s.openGap ? s.openGap * 0.9 + close3 * 0.1 : close3;
        s.path.push({ t: now, aim: s.aim }); while (s.path.length > 20) s.path.shift();
        out.aim = s.aim; s.trail = []; s.pose = null;
        return out;
      }

      var hold = HOLDS[pose];
      if (hold) {
        if (s.pose !== pose) { s.pose = pose; s.poseAt = now; s.fired = false; }
        if (!s.fired) {
          out.hold = Math.min(1, (now - s.poseAt) / hold.ms);
          if (out.hold >= 1) { s.fired = true; out.acts.push(hold.act); }
        }
        s.trail = [];
        return out;
      }
      s.pose = null;

      /* a mostly open hand counts for a flick: moving fast, it blurs and is often left unnamed */
      var openish = pose === 'Open_Palm' || ((!pose || pose === 'None') && f[0] + f[1] + f[2] + f[3] >= 3);
      if (!openish) s.palm = null;
      else if (!s.palm || Math.abs(palm.x - s.palm.x) > t.palmStill || Math.abs(palm.y - s.palm.y) > t.palmStill)
        s.palm = { x: palm.x, y: palm.y, size: size, at: now, last: s.palm && s.palm.last, stepped: s.palm && s.palm.stepped };
      else if (now - s.palm.at >= t.zoomSettle) {
        var by = size / s.palm.size, to = by >= t.palmStep ? 'zoomin' : by <= 1 / t.palmStep ? 'zoomout' : '';
        if (to && now - (s.palm.stepped || 0) >= (s.palm.last && s.palm.last !== to ? t.zoomBack : t.zoomGap)) {
          out.acts.push(to); s.palm.stepped = now; s.palm.last = to; s.palm.size = size; s.trail = []; return out;
        }
      }
      if (now < s.restUntil) { s.trail = []; return out; }
      if (!openish) { if (now - s.trailAt > t.swipeLose) s.trail = []; return out; }
      s.trailAt = now;
      s.trail.push({ t: now, x: palm.x, y: palm.y });
      while (s.trail.length && now - s.trail[0].t > t.swipeWindow) s.trail.shift();
      var from = s.trail[0], mx = palm.x - from.x, my = palm.y - from.y, act = '';
      /* a hand farther away travels less of the picture for the same flick */
      var reachX = Math.max(0.055, Math.min(t.swipeX, size * 0.8)), reachY = Math.max(0.055, Math.min(t.swipeY, size * 0.8));
      if (Math.abs(mx) >= reachX && Math.abs(mx) >= Math.abs(my) * t.swipeRatio) act = mx > 0 ? 'right' : 'left';
      else if (Math.abs(my) >= reachY && Math.abs(my) >= Math.abs(mx) * t.swipeRatio) act = my > 0 ? 'down' : 'up';
      if (act) { out.acts.push(act); s.restUntil = now + t.swipeRest; s.trail = []; }
      return out;
    }
    return { feed: feed, reset: reset };
  }

  /* Is this hand on the person's own arm? body: the 33 body points, or null. Returns 'Left' or 'Right' (the
     person's own side) for a hand on an arm, '' when no arm can be seen to judge by, null for a stray hand. */
  function arm(points, body) {
    if (!body || body.length < 17) return '';
    function sure(i) { return body[i] && (body[i].visibility === undefined || body[i].visibility > 0.5); }
    if (!sure(11) || !sure(12)) return '';
    var wrist = points[0], shoulders = Math.max(0.12, dist(body[11], body[12])), best = null, near = Infinity, judged = false;
    [['Left', 13, 15], ['Right', 14, 16]].forEach(function (a) {
      if (!sure(a[1])) return;
      judged = true;
      var elbow = body[a[1]], end = body[a[2]];
      /* on the wrist, or a forearm's length beyond the elbow when the wrist itself is hidden */
      var d = sure(a[2]) ? dist(wrist, end) / (shoulders * 0.6) : Math.abs(dist(wrist, elbow) - shoulders * 0.75) / (shoulders * 0.55);
      if (d < near) { near = d; best = a[0]; }
    });
    if (!judged) return '';
    return near <= 1 ? best : null;
  }

  YM.gestures = { create: create, timing: T, arm: arm };
})(window.YM);
