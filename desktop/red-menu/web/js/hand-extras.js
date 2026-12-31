/* Optional extras on top of the hand gesture reader (gestures.js), shared by the game menu and the desktop app.
   Every one is off unless asked for; with none asked for, the reader is handed back untouched.

     clutch   raise to start: nothing happens until an open hand is held still; off again after the hand has gone
     drag     hold a pinch, then move: 'pick', the pointer follows the hand, 'drop' when the fingers open.
              A long pinch that does not move is still a long press, given when it is let go
     precise  a slow hand moves the pointer less, for small targets
     edges    the pointer resting at an edge of the screen: 'edgeleft', 'edgeright', 'edgeup', 'edgedown', repeating
     easy     the fingers need not meet so closely, and a long pinch takes longer
     zoom     three fingers up (little finger down), moved nearer or farther: 'zoomin', 'zoomout'. For a reader
              that has no zoom of its own
*/
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  var T = {
    armStill: 700, armMove: 0.04,        /* open hand held this long, moving less than this, to start */
    armLost: 5000,                       /* started stays on this long after the hand is gone */
    dragMove: 0.025,                     /* a long pinch moved this far (share of the picture) picks up */
    dragLost: 400,                       /* a hand gone this long while carrying drops */
    slow: 0.06, fast: 0.5, slowGain: 0.35,   /* screen shares a second, and how much a slow hand moves the pointer */
    rewind: 150,                         /* a pinch keeps the pointer where it was just before the fingers moved */
    edge: 0.02, edgeFirst: 600, edgeAgain: 350,
    zoomSettle: 250,                     /* three fingers held this long before the distance counts */
    zoomGap: 250, zoomBack: 800,         /* at least this long between steps, and longer before turning round */
    zoomStep: 1.12, zoomLost: 200        /* this much nearer or farther is one step; a finger misread this long is forgiven */
  };
  var EASY = { pinchIn: 0.42, pinchOut: 0.72, aimPinchIn: 0.66, aimPinchMax: 0.75, longPress: 950, tapMax: 1000 };

  function share(v) { return Math.max(0, Math.min(1, v)); }
  /* the palm, flipped like a mirror, in picture shares */
  function palmOf(p) {
    var x = 0, y = 0;
    [0, 5, 9, 13, 17].forEach(function (i) { x += p[i].x; y += p[i].y; });
    return { x: 1 - x / 5, y: y / 5 };
  }
  /* open: the camera's model says so, or all four fingers reach well past their knuckles */
  function isOpen(hand) {
    if (hand.gesture === 'Open_Palm') return true;
    if (hand.gesture && hand.gesture !== 'None') return false;
    var p = hand.points;
    function far(a) { return Math.hypot(p[a].x - p[0].x, p[a].y - p[0].y); }
    return [5, 9, 13, 17].every(function (k) { return far(k + 3) > far(k + 1) * 1.2; });
  }
  /* index, middle and ring straight, little finger curled; 3D points when the hand model gives them */
  function threeUp(hand) {
    var p = hand.world && hand.world.length >= 21 ? hand.world : hand.points;
    function d(a, b) { return Math.hypot(p[a].x - p[b].x, p[a].y - p[b].y, (p[a].z || 0) - (p[b].z || 0)); }
    function straight(k) { return d(k, k + 3) / (d(k, k + 1) + d(k + 1, k + 2) + d(k + 2, k + 3) || 1); }
    return straight(5) > 0.88 && straight(9) > 0.88 && straight(13) > 0.88 && straight(17) < 0.78;
  }
  function quiet(extra) { return Object.assign({ acts: [], hold: 0, pose: '', pinched: false, point: null, aim: null }, extra); }

  /* create: YM.gestures.create. options: the reader's own, plus any of the switches above. */
  function wrap(create, options) {
    options = options || {};
    var want = { clutch: !!options.clutch, drag: !!options.drag, precise: !!options.precise, edges: !!options.edges, easy: !!options.easy, zoom: !!options.zoom };
    var inner = Object.assign({}, options);
    Object.keys(want).forEach(function (k) { delete inner[k]; });
    if (want.easy) Object.assign(inner, EASY);
    var machine = create(inner);
    if (!(want.clutch || want.drag || want.precise || want.edges || want.zoom)) return machine;

    var box = inner.aimBox || (YM.gestures && YM.gestures.timing.aimBox) || { left: 0.3, right: 0.7, top: 0.24, bottom: 0.6 };
    var armed, still, seenAt, hand_, fine, carry, edge, three;
    function reset() {
      machine.reset(); armed = !want.clutch; still = null; seenAt = null; fine = null; carry = null; edge = null; hand_ = null; three = null;
    }
    reset();

    /* raise to start. Returns what to show while not started, or null to carry on */
    function clutch(hand, now) {
      if (!want.clutch) return null;
      if (armed && seenAt !== null && now - seenAt > T.armLost) { armed = false; still = null; machine.reset(); fine = null; }
      if (armed) return null;
      if (!hand) { still = null; return quiet({ armed: false }); }
      var palm = palmOf(hand.points);
      if (!isOpen(hand)) { still = null; return quiet({ armed: false, point: palm }); }
      if (!still || Math.hypot(palm.x - still.x, palm.y - still.y) > T.armMove) still = { x: palm.x, y: palm.y, at: now };
      var done = (now - still.at) / T.armStill;
      if (done >= 1) { armed = true; still = null; seenAt = now; machine.reset(); return quiet({ armed: true, started: true, point: palm, pose: 'Open_Palm' }); }
      return quiet({ armed: false, point: palm, pose: 'Open_Palm', hold: done });
    }

    /* a slow hand moves the pointer less; a quick one brings it back to where the hand says */
    function fineAim(out, now) {
      if (!out.aim) { fine = null; return; }
      if (!fine) { fine = { raw: out.aim, shown: out.aim, at: now, past: [], held: null }; return; }
      var dt = Math.max(0.01, (now - fine.at) / 1000), dx = out.aim.x - fine.raw.x, dy = out.aim.y - fine.raw.y;
      fine.raw = out.aim; fine.at = now;
      if (out.pinched) {                      /* a click lands where the pointer was just before the pinch */
        if (!fine.held) {
          var before = fine.past.filter(function (q) { return q.t <= now - T.rewind; }).pop();
          fine.held = before ? before.aim : fine.shown;
          fine.shown = fine.held;
        }
        out.aim = fine.held; return;
      }
      fine.held = null;
      var k = share((Math.hypot(dx, dy) / dt - T.slow) / (T.fast - T.slow)), gain = T.slowGain + (1 - T.slowGain) * k;
      var back = k > 0.5 ? 0.25 * k : 0;
      var x = fine.shown.x + dx * gain, y = fine.shown.y + dy * gain;
      fine.shown = { x: share(x + (out.aim.x - x) * back), y: share(y + (out.aim.y - y) * back) };
      fine.past.push({ t: now, aim: fine.shown }); while (fine.past.length > 20) fine.past.shift();
      out.aim = fine.shown;
    }

    function drag(out, hand, now) {
      if (!want.drag) return;
      var long = out.acts.indexOf('long');
      if (!carry && long >= 0 && out.aim && hand) {       /* wait to see whether it moves */
        out.acts.splice(long, 1);
        carry = { moving: false, palm: palmOf(hand.points), from: out.aim, aim: out.aim, seen: now };
        return;
      }
      if (!carry) return;
      if (!hand) {                                        /* a moment without the hand is not letting go */
        if (now - carry.seen <= T.dragLost) { out.aim = carry.aim; out.pinched = true; return; }
        if (carry.moving) out.acts.push('drop');
        out.aim = carry.moving ? carry.aim : null; carry = null; return;
      }
      carry.seen = now;
      if (!out.pinched) {                                 /* the fingers opened */
        out.acts.push(carry.moving ? 'drop' : 'long'); out.aim = carry.aim; carry = null; fine = null; return;
      }
      var palm = palmOf(hand.points), dx = palm.x - carry.palm.x, dy = palm.y - carry.palm.y;
      if (!carry.moving && Math.hypot(dx, dy) > T.dragMove) { carry.moving = true; out.acts.push('pick'); out.aim = carry.from; carry.aim = carry.from; return; }
      if (carry.moving) carry.aim = { x: share(carry.from.x + dx / (box.right - box.left)), y: share(carry.from.y + dy / (box.bottom - box.top)) };
      out.aim = carry.aim; out.dragging = carry.moving;
    }

    function edgeActs(out, now) {
      if (!want.edges) return;
      var a = out.aim, side = !a || (out.pinched && !out.dragging) ? '' :
        a.x <= T.edge ? 'edgeleft' : a.x >= 1 - T.edge ? 'edgeright' : a.y <= T.edge ? 'edgeup' : a.y >= 1 - T.edge ? 'edgedown' : '';
      if (!side) { edge = null; return; }
      if (!edge || edge.side !== side) { edge = { side: side, next: now + T.edgeFirst }; return; }
      if (now >= edge.next) { out.acts.push(side); edge.next = now + T.edgeAgain; }
    }

    /* while three fingers are up, nothing else the hand does counts */
    function zooming(out, hand, now) {
      if (!want.zoom) return out;
      if (!hand || carry || out.pinched || !threeUp(hand)) {
        if (three && now - three.seen < T.zoomLost) return quiet({ armed: out.armed, point: out.point });
        three = null;
        return out;
      }
      if (!three) three = { at: now, base: 0, stepped: 0, last: '' };
      three.seen = now;
      var p = hand.points, near = Math.hypot(p[0].x - p[9].x, p[0].y - p[9].y), acts = [];
      if (now - three.at >= T.zoomSettle) {
        var grown = three.base ? near / three.base : 1;
        if (!three.base) three.base = near;
        var way = grown >= T.zoomStep ? 'zoomin' : grown <= 1 / T.zoomStep ? 'zoomout' : '';
        if (way && now - three.stepped >= (three.last && three.last !== way ? T.zoomBack : T.zoomGap)) {
          acts.push(way); three.stepped = now; three.last = way; three.base = near;
        }
      }
      return quiet({ acts: acts, armed: out.armed, point: out.point });
    }

    function feed(hand, now) {
      if (hand && (!hand.points || hand.points.length < 21)) hand = null;
      var waiting = clutch(hand, now);
      if (waiting) return waiting;
      if (hand) seenAt = now;
      var out = machine.feed(hand, now);
      if (want.precise && !carry) fineAim(out, now);
      drag(out, hand, now);
      edgeActs(out, now);
      if (want.clutch) out.armed = true;
      return zooming(out, hand, now);
    }
    return { feed: feed, reset: reset };
  }

  YM.handExtras = { wrap: wrap, timing: T, easy: EASY };
})(window.YM);
