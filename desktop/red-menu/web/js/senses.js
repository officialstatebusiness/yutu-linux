/* The camera and the microphone. Both are off until switched on in Appearance. They run only while the menu can
   be seen: hidden (a game is in front) means both are released. Pictures and sound stay in this page's memory
   and are never saved or sent. The hand model and the speech model are files in web/vendor/ (tools/get-senses.py).

   menu.js hands in: act(action), run(intent), items(), toast(text), busy(). */
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  var host = null, badge = null, had = null, want = { gestures: false, voice: false, name: true };
  var eye = null, ear = null;          /* what is running now */
  var watcher = null;                  /* the tracking screen listens in here */
  var looking = 'off';                 /* 'head' or 'eyes': the face points too */
  function tell(kind, data) { if (watcher) watcher(kind, data); if (host && host.log && kind !== 'frame') host.log(kind, data); }
  var FRAME_MS = 66;                   /* about 15 looks a second: enough for a hand, light on the computer */
  var POINTING_MS = 33;                /* twice that while the pointer is up, so that it keeps up */
  var FOLLOW_MS = 8000;                /* after "Crystal", this long to go on without saying it again */
  var IDLE_AFTER = 10000, IDLE_MS = 125;     /* no hand for this long: about 8 looks a second until one is back */
  var LIGHT_HOLD = 300;                /* the "hand seen" light waits this long before it goes out */
  var REST_AFTER = 180000;             /* opt-in "rest the camera": nobody for this long */
  var REACH = 70, BIG_REACH = 140;     /* how near counts as on a button */

  /* switches made on the tracking screen; all off unless turned on there */
  function pref(name) { try { return localStorage.getItem('yutu-menu-' + name) === '1'; } catch (e) { return false; } }
  /* the pause between looks: quick while pointing, slow when no hand has been seen for a while. The face, when it
     points, is never slowed. */
  function gapFor(quick, unseen, face) { return quick ? POINTING_MS - 8 : !face && unseen >= IDLE_AFTER ? IDLE_MS : FRAME_MS; }
  /* which way of computing the timing on the tracking screen found faster, if the person asked to use it */
  function firstDelegate() {
    if (!pref('use-timed')) return 'GPU';
    try { return JSON.parse(localStorage.getItem('yutu-menu-timing')).faster === 'CPU' ? 'CPU' : 'GPU'; } catch (e) { return 'GPU'; }
  }

  function show() {
    if (!badge) { badge = document.createElement('div'); badge.id = 'senses'; badge.setAttribute('role', 'status');
      badge.innerHTML = '<span class="cam"></span><span class="mic"></span><span class="note"></span><i></i>'; document.body.appendChild(badge); }
    badge.hidden = !(eye || ear || resting);
    if (!eye) badge.classList.remove('hand');
    badge.querySelector('.cam').textContent = eye ? (!eye.ready ? '● Camera' : eye.light ? '● Hand seen' : '○ No hand') : resting ? '○ Camera resting (press a key)' : '';
    badge.querySelector('.mic').textContent = ear ? '● Kristal' : '';
  }
  var noteTimer = null;
  function note(text) {
    if (!badge) return;
    badge.querySelector('.note').textContent = text || '';
    clearTimeout(noteTimer); noteTimer = setTimeout(function () { badge.querySelector('.note').textContent = ''; }, 2500);
  }
  function why(error, what) {
    var n = error && error.name;
    if (n === 'NotAllowedError' || n === 'SecurityError') return 'The ' + what + ' was not allowed.';
    if (n === 'NotFoundError' || n === 'OverconstrainedError') return 'No ' + what + ' was found.';
    if (n === 'NotReadableError') return 'The ' + what + ' is in use by another program.';
    return 'The ' + what + ' could not start. Its files may be missing (tools/get-senses.py).';
  }
  function stopTracks(stream) { if (stream) stream.getTracks().forEach(function (t) { t.stop(); }); }

  /* ---------------------------------------------------------------- the pointer */
  var dots = {}, over = {};          /* one pointer for each hand, and one for head or eyes */
  var PRESSABLE = 'button, [role="button"], .item, .tile, a';
  function under(aim) {
    var el = document.elementFromPoint(aim.x * (innerWidth - 1), aim.y * (innerHeight - 1));
    var hit = el && el.closest(PRESSABLE);
    return hit || nearest(aim.x * innerWidth, aim.y * innerHeight, pref('big-reach') || (YM.access && YM.access.box()) ? BIG_REACH : REACH);
  }
  /* close counts: the nearest thing that can be pressed, if one is within reach of the pointer */
  function nearest(x, y, reach) {
    var best = null;
    Array.prototype.forEach.call(document.querySelectorAll(PRESSABLE), function (el) {
      var r = el.getBoundingClientRect(); if (!r.width) return;
      var d = Math.hypot(Math.max(r.left - x, 0, x - r.right), Math.max(r.top - y, 0, y - r.bottom));
      if (d <= reach) { var there = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
        if (there && el.contains(there)) { reach = d; best = el; } }        /* not something hidden under a sheet */
    });
    return best;
  }
  function mark(key, el) {
    var old = over[key]; if (old === el) return;
    over[key] = el;
    if (old && !Object.keys(over).some(function (k) { return over[k] === old; })) old.classList.remove('hand-over');
    if (el) el.classList.add('hand-over');
  }
  function pointer(key, aim, pinched) {
    var dot = dots[key];
    if (!aim) { if (dot) dot.hidden = true; mark(key, null); return; }
    if (!dot) { dot = dots[key] = document.createElement('div'); dot.className = 'handpoint ' + key; if (!document.getElementById('handpoint')) dot.id = 'handpoint'; document.body.appendChild(dot); }
    dot.hidden = false; dot.classList.toggle('down', !!pinched);
    dot.style.translate = (aim.x * 100) + 'vw ' + (aim.y * 100) + 'vh';          /* moved without laying the page out again */
    mark(key, stays(key, aim) ? over[key] : under(aim));
  }
  /* the lit thing stays lit until the pointer is clearly off it, so it does not flicker between neighbours */
  function stays(key, aim) {
    var el = over[key]; if (!el || !el.isConnected) return false;
    var r = el.getBoundingClientRect(), x = aim.x * innerWidth, y = aim.y * innerHeight, edge = 24;
    if (!r.width || x < r.left - edge || x > r.right + edge || y < r.top - edge || y > r.bottom + edge) return false;
    var top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    return !!top && el.contains(top);                       /* not hidden under a sheet that has opened */
  }
  function hidePointers() { Object.keys(dots).forEach(function (k) { pointer(k, null); }); }
  function press(key, aim, long) {
    if (!aim || document.getElementById('boot')) return;
    var el = over[key] && over[key].isConnected ? over[key] : under(aim); if (!el) return;       /* what is lit is what gets pressed */
    /* a thing may treat a hand differently from a mouse (a tile only comes to the front); otherwise it is a click */
    if (el.dispatchEvent(new CustomEvent('yutu-hand', { bubbles: true, cancelable: true, detail: { long: !!long } }))) el.click();
  }

  /* ---------------------------------------------------------------- the optional hand extras (switches in Appearance) */
  var EDGES = { edgeleft: 'pgl', edgeright: 'pgr', edgeup: 'up', edgedown: 'down' };
  /* pinch to drag: a tile is picked up where the pinch began and put down where the fingers open */
  function pick(me, side) {
    var el = over[side];
    me.carried = el && el.dataset && el.dataset.id ? el.dataset.id : null;
    if (me.carried) { el.classList.add('hand-carried'); note('Carrying'); }
  }
  function drop(me, side, aim) {
    var el = over[side] && over[side].isConnected ? over[side] : aim ? under(aim) : null, id = me.carried;
    me.carried = null;
    Array.prototype.forEach.call(document.querySelectorAll('.hand-carried'), function (c) { c.classList.remove('hand-carried'); });
    if (el && id) el.dispatchEvent(new CustomEvent('yutu-drop', { bubbles: true, detail: { id: id } }));
  }
  /* hold still to click: the pointer resting on one thing presses it once. What a pinch has just pressed is left alone. */
  function holdStill(me, h, began) {
    if (!(YM.access && YM.access.cfg.holdClick && YM.face)) return 0;
    var holds = me.holds || (me.holds = {}), side = h.side;
    var hold = holds[side] || (holds[side] = { dwell: YM.face.dweller(900), spent: null });
    var on = h.seen.aim && !h.seen.pinched && !h.seen.dragging ? over[side] || null : null;
    if (h.seen.acts.some(function (a) { return a === 'click' || a === 'long' || a === 'drop'; })) hold.spent = over[side] || null;
    if (on !== hold.spent) hold.spent = null; else on = null;
    return hold.dwell(on, began, function () { press(side, h.seen.aim); });
  }

  /* ---------------------------------------------------------------- hands */
  /* what the calibration learned about where this person points, for each hand */
  function handModel(side) {
    var model = YM.face && YM.face.saved()['hand-' + side];
    var options = model && YM.face.good(model) ? { aimModel: function (f) { return YM.face.apply(model, f); } } : {};
    var reach = YM.access && YM.access.box();                 /* one-handed or seated: their own small box instead */
    if (reach) options = { aimBox: reach };
    if (YM.access && YM.access.steady()) Object.assign(options, YM.access.steady());
    if (want.kristal && YM.track) options.track = YM.track.make();
    if (YM.access && YM.access.extras) Object.assign(options, YM.access.extras());
    return options;
  }
  function startEye() {
    var me = { stream: null, video: null, worker: null, ready: false, timer: null, dead: false, machines: {},
      pointer: looking === 'off' ? null : YM.face.pointer(looking), dwell: YM.face.dweller(looking === 'eyes' ? 1600 : 1300),
      bad: 0, delegate: 'GPU', quick: false, last: -1, began: 0, work: 0, tried: {}, started: performance.now(), seenAt: 0, light: false };
    eye = me; show();
    navigator.mediaDevices.getUserMedia({ video: { width: 640, height: 480, frameRate: pref('camera-60') ? 60 : 30, facingMode: 'user' }, audio: false }).then(function (stream) {
      if (me.dead) { stopTracks(stream); return null; }
      me.stream = stream; me.opened = performance.now();
      me.video = document.createElement('video'); me.video.muted = true; me.video.playsInline = true; me.video.srcObject = stream;
      return me.video.play().then(function () { if (!me.dead) { watch(me); load(me, firstDelegate()); } });
    }).catch(function (error) { fail(me, error); });
  }
  function fail(me, error) {
    if (me.dead) return;
    tell('error', String((error && (error.name + ' ' + error.message)) || error).slice(0, 200));
    stopEye(); want.gestures = false; looking = 'off'; host.failed('gestures', why(error, 'camera'));
  }
  function closeModels(me) { clearTimeout(me.timer); if (me.worker) me.worker.terminate(); me.worker = null; me.ready = false; }
  /* the reading happens in a worker (vision-worker.js), so the menu keeps drawing meanwhile */
  function load(me, delegate) {
    closeModels(me); me.delegate = delegate; me.bad = 0; me.tried[delegate] = true;
    var worker = me.worker = new Worker('js/vision-worker.js');
    function broken(message) {                 /* this way of computing does not work here: try the other once */
      if (me.dead || me.worker !== worker) return;
      tell('error', (me.delegate === 'GPU' ? 'graphics: ' : '') + message);
      var other = me.delegate === 'GPU' ? 'CPU' : 'GPU';
      if (!me.tried[other]) load(me, other); else fail(me, new Error(message));
    }
    worker.onerror = function (e) { broken(String(e.message || 'the tracking thread stopped').slice(0, 160)); };
    worker.onmessage = function (e) {
      var m = e.data;
      if (me.dead || me.worker !== worker) return;
      if (m.type === 'ready') {
        var now = me.seenAt = performance.now();
        me.ready = true; show(); note('Camera ready');
        tell('camera', { delegate: me.delegate, width: me.video.videoWidth, height: me.video.videoHeight,
          ms: { camera: Math.round(me.opened - me.started), model: Math.round(now - me.opened), total: Math.round(now - me.started) } });
        look(me);
      }
      else if (m.type === 'failed') broken(m.message);
      else if (m.type === 'note') tell('error', m.message);
      else if (m.type === 'bad') {
        if (++me.bad === 1) tell('error', 'reading a picture: ' + m.message);
        if (me.bad >= 5) return broken(m.message);
        again(me);
      } else if (m.type === 'result') { me.bad = 0; me.work = m.ms; step(me, m, me.began); again(me); }
    };
    me.faceLoaded = faceWanted(me);
    worker.postMessage({ type: 'load', delegate: delegate, face: me.faceLoaded });
  }
  /* The browser says when the camera has really delivered a new picture. The video's clock is no guide: for a
     camera it runs on between pictures, so one picture was read twice, which shakes the pointer and adds lag. */
  function watch(me) {
    if (!me.video.requestVideoFrameCallback) return;
    me.video.requestVideoFrameCallback(function seen() {
      if (me.dead) return;
      me.frames = (me.frames || 0) + 1; me.arrived = performance.now();
      me.video.requestVideoFrameCallback(seen);
    });
  }
  function fresh(me) {
    if (me.arrived && performance.now() - me.arrived < 250) return me.frames !== me.read;
    return me.video.currentTime !== me.last;                  /* no word from the browser: go by the clock */
  }
  /* the face is read for looking to point, and for the mouth-open click */
  function faceWanted(me) { return !!me.pointer || !!(YM.access && YM.access.cfg.mouth && YM.faceExtras); }
  /* send one picture as soon as the camera has a new one; the next goes only after the answer to this one */
  function look(me) {
    if (me.dead || !me.ready) return;
    var worker = me.worker;
    if (me.video.readyState < 2 || !fresh(me)) { me.timer = setTimeout(function () { look(me); }, 4); return; }
    me.read = me.frames; me.last = me.video.currentTime; me.began = performance.now();
    createImageBitmap(me.video).then(function (bitmap) {
      if (me.dead || me.worker !== worker) { bitmap.close(); return; }
      worker.postMessage({ type: 'picture', bitmap: bitmap, at: me.began }, [bitmap]);
    }).catch(function () { if (me.worker === worker) again(me); });
  }
  function again(me) {
    var gap = gapFor(me.quick, performance.now() - me.seenAt, faceWanted(me));
    clearTimeout(me.timer); me.timer = setTimeout(function () { look(me); }, Math.max(0, gap - (performance.now() - me.began)));
  }
  /* one picture: the hands first, each on its own; the face only points while no hand is pointing */
  function step(me, result, began) {
    var r = result.hand, found = {}, sides = r.handedness || [];
    if (result.pose !== undefined) me.pose = result.pose;
    var strays = 0, now = performance.now();
    if ((r.landmarks || []).length) { me.seenAt = now; touched = now; if (!me.found) { me.found = true; tell('first-hand', { ms: Math.round(now - me.started) }); } }
    (r.landmarks || []).forEach(function (points, i) {
      var on = YM.gestures.arm(points, me.pose);
      if (on === null) { strays++; return; }                                   /* not on this person's arm */
      /* the hand model names sides as in a mirror, and the camera picture is not mirrored */
      var side = on || ((sides[i] && sides[i][0] && sides[i][0].categoryName) === 'Left' ? 'Right' : 'Left');
      if (found[side]) side = side === 'Left' ? 'Right' : 'Left';               /* both read as the same hand */
      var g = r.gestures && r.gestures[i] && r.gestures[i][0];
      found[side] = { side: side, points: points, world: r.worldLandmarks && r.worldLandmarks[i], gesture: g ? g.categoryName : '', score: g ? g.score : 0 };
      if (!me.machines[side]) me.machines[side] = YM.handExtras ? YM.handExtras.wrap(YM.gestures.create, handModel(side)) : YM.gestures.create(handModel(side));
    });
    var names = Object.keys(found);
    if (YM.access && YM.access.cfg.oneHand && names.length) {          /* one hand works the menu; the other is left alone */
      if (!found[me.lead]) me.lead = names[0];
      names.forEach(function (side) { if (side !== me.lead) delete found[side]; });
    }
    var seenShape = Object.keys(found).map(function (side) { return found[side].gesture || 'None'; })[0];
    speed(began, result.ms, seenShape);                        /* which shapes the camera named, for tuning */
    var face = null, gaze = null;
    if (me.pointer && result.face !== undefined) {
      face = result.face;
      gaze = me.pointer.feed(face);
    }
    /* the optional face switches (face-extras.js), both off unless asked for */
    var mouthed = false, switches = YM.access && YM.access.cfg;
    if (YM.faceExtras && switches && result.face !== undefined) {
      var shape = me.video && me.video.videoWidth ? me.video.videoHeight / me.video.videoWidth : 0.75;
      if (switches.shut && me.pointer) { me.lids = me.lids || YM.faceExtras.rester(); if (me.lids(YM.faceExtras.lids(result.face, shape), began)) gaze = null; }
      if (switches.mouth) { me.mouth = me.mouth || YM.faceExtras.clicker(); mouthed = me.mouth(YM.faceExtras.gape(result.face, shape), began); }
    }
    var hands = Object.keys(me.machines).map(function (side) {
      var h = found[side] || null, seen = me.machines[side].feed(h, began);
      pointer(side, seen.aim, seen.pinched);
      return { side: side, hand: h, seen: seen };
    });
    var shown = hands.filter(function (h) { return h.hand; });
    var main = shown.filter(function (h) { return h.seen.aim; })[0] || shown[0] || null;
    var pointing = hands.some(function (h) { return h.seen.aim; });
    if (main) me.litAt = now;
    var light = !!main || (me.light && now - me.litAt < LIGHT_HOLD);
    if (light !== me.light) { me.light = light; show(); badge.classList.toggle('hand', light); }
    if (gaze) touched = now;
    var share = hands.reduce(function (most, h) { return Math.max(most, h.seen.hold); }, 0);
    pointer('gaze', pointing ? null : gaze, false);
    if (!main && gaze && !host.busy()) share = Math.max(share, me.dwell(under(gaze), began, function (el) { el.click(); }));
    else me.dwell(null, began);
    if (dots.gaze) dots.gaze.style.setProperty('--dwell', Math.round(share * 360) + 'deg');
    me.quick = !!(pointing || gaze);
    if (hands.some(function (h) { return h.hand && h.seen.armed === false; })) note('Hold an open hand still to start');
    else if (hands.some(function (h) { return h.seen.started; })) note('Hands on');
    if (!host.busy()) hands.forEach(function (h) {
      h.seen.acts.forEach(function (a) {
        note('Hand: ' + a); tell('act', a);
        if (YM.access) YM.access.signed(a);
        if (a === 'pick') pick(me, h.side);
        else if (a === 'drop') drop(me, h.side, h.seen.aim);
        else if (EDGES[a]) host.act(EDGES[a]);
        else if (a === 'click' || a === 'long') press(h.side, h.seen.aim, a === 'long');
        else if (a === 'ok' && gaze && !pointing) press('gaze', gaze); else host.act(a);
      });
      share = Math.max(share, holdStill(me, h, began));
    });
    if (mouthed && !host.busy()) {          /* a click wherever the hand, head or eyes are pointing */
      var by = main && main.seen.aim ? main : null;
      if (by || gaze) { note('Mouth open: click'); tell('act', 'mouth'); if (YM.access) YM.access.signed('mouth'); press(by ? by.side : 'gaze', by ? by.seen.aim : gaze); }
    }
    badge.querySelector('i').style.width = Math.round(share * 100) + '%';
    present(shown, began);
    if (watcher) watcher('frame', { video: me.video, hands: shown, hand: main && main.hand.points, gesture: main ? main.hand.gesture : '', score: main ? main.hand.score : 0,
      seen: main ? main.seen : { acts: [], hold: 0 }, clicks: hands.filter(function (h) { return h.seen.acts.indexOf('click') >= 0; }), face: face, gaze: gaze, body: me.pose, strays: strays, delegate: me.delegate, at: began });
  }

  /* a hand in view counts as somebody being there (the resting screen); and the one open palm, for the cheat card */
  var handAt = -1e9, toldAt = -1e9;
  function present(shown, now) {
    if (shown.length && YM.extras && YM.extras.touch) {
      var busy = shown.some(function (h) { return h.seen.acts.length; }), resting = document.body.classList.contains('resting');
      if (busy || resting || now - handAt > 2000 || now - toldAt > 30000) { toldAt = now; YM.extras.touch(); }
    }
    if (shown.length) handAt = now;
    if (!YM.access) return;
    var h = shown.length === 1 && !host.busy() ? shown[0] : null, seen = h && h.seen, p = h && h.hand.points;
    var open = seen && seen.pose === 'Open_Palm' && seen.point && !seen.aim && !seen.pinched && !seen.acts.length;
    YM.access.hands(open ? { x: seen.point.x, y: seen.point.y, size: Math.hypot(p[0].x - p[9].x, p[0].y - p[9].y), distance: h.hand.distance } : null, now);
  }

  /* how fast it really runs, noted every few seconds: looks at the camera, time each took, menu drawings */
  var meter = null;
  function speed(began, read, shape) {
    if (!meter || began - meter.since > 10000) meter = { since: began, looks: 0, work: 0, lag: 0, shapes: {}, drawn: YM.frames || 0, slow: 0, worst: 0 };
    if (shape) meter.shapes[shape] = (meter.shapes[shape] || 0) + 1;
    var lag = performance.now() - began;
    meter.looks++; meter.work += read; meter.lag += lag; meter.worst = Math.max(meter.worst, lag); if (lag > 100) meter.slow++;
    var secs = (began - meter.since) / 1000;
    if (secs < 5) return;
    tell('speed', { looks: Math.round(meter.looks / secs), ms: Math.round(meter.work / meter.looks), answer: Math.round(meter.lag / meter.looks), slow: meter.slow, worst: Math.round(meter.worst), menu: YM.frames ? Math.round((YM.frames - meter.drawn) / secs) : null, at: innerWidth + 'x' + innerHeight + '@' + devicePixelRatio, shapes: meter.shapes });
    meter = null;
  }
  function stopEye() {
    var me = eye; if (!me) return;
    eye = null; me.dead = true; clearTimeout(me.timer); tell('camera-off', { hidden: document.hidden, away: away });
    closeModels(me);
    stopTracks(me.stream); if (me.video) me.video.srcObject = null;
    hidePointers();
    if (YM.access) YM.access.hands(null, 0);
    show();
  }

  /* ---------------------------------------------------------------- voice */
  function hear(text) {
    if (YM.finder && YM.finder.listening()) return;              /* dictated search words are not commands */
    var k = YM.kristal, u = k.unname(text), now = performance.now();
    tell('heard', { words: text, named: u.named });
    if (u.named) ear.follow = now + FOLLOW_MS;
    else if (want.name && now > ear.follow) return;          /* talk in the room, or the game: not for us */
    var woke = !!(YM.extras && YM.extras.touch && YM.extras.touch());          /* a word is somebody being there */
    if (!u.rest) { if (u.named) note('Kristal is listening'); return; }
    var intent = k.understand(u.rest, host.items());
    if (!intent) { note('“' + u.rest + '”?'); return; }
    ear.follow = now + FOLLOW_MS;
    note('“' + u.rest + '”');
    touch();
    if (woke) return;                      /* like a key: the first one only wakes a resting screen */
    if (intent.verb === 'home') goHome(); else host.run(intent);
  }
  /* "home": put away whatever is open over the menu, then go to the first tile. menu.js is asked in its own words. */
  function goHome() {
    for (var i = 0; i < 8 && document.querySelector('#layers > :not(.scrim):not(.closing)'); i++) host.run({ act: 'back', n: 1 });
    var desk = document.getElementById('desktop');
    if (desk && !desk.hidden) host.run({ act: 'back', n: 1 });
    host.run({ act: 'home', n: 1 });
  }
  function startEar() {
    var me = { stream: null, context: null, model: null, recognizer: null, node: null, dead: false, follow: 0 };
    ear = me; show();
    navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 }, video: false }).then(function (stream) {
      if (me.dead) { stopTracks(stream); return null; }
      me.stream = stream;
      return loadScript('vendor/vosk/vosk.js').then(function () { return window.Vosk.createModel(new URL('vendor/models/speech-en.tar.gz', document.baseURI).href); });
    }).then(function (model) {
      if (!model) return;
      if (me.dead) { model.terminate(); return; }
      me.model = model;
      me.context = new AudioContext();
      me.recognizer = new model.KaldiRecognizer(me.context.sampleRate, JSON.stringify(YM.kristal.grammar(host.items())));
      me.recognizer.on('result', function (m) { var t = m.result && m.result.text; if (t && !me.dead) hear(t); });
      var source = me.context.createMediaStreamSource(me.stream);
      me.node = me.context.createScriptProcessor(4096, 1, 1);
      me.node.onaudioprocess = function (ev) { if (!me.dead) { try { me.recognizer.acceptWaveform(ev.inputBuffer); } catch (e) { /* closing */ } } };
      source.connect(me.node); me.node.connect(me.context.destination);
    }).catch(function (error) {
      if (me.dead) return;
      stopEar(); want.voice = false; host.failed('voice', why(error, 'microphone'));
    });
  }
  function stopEar() {
    var me = ear; if (!me) return;
    ear = null; me.dead = true;
    stopTracks(me.stream);
    if (me.node) me.node.disconnect();
    if (me.context) me.context.close();
    if (me.model) me.model.terminate();
    show();
  }

  var loaded = {};
  function loadScript(src) {
    if (!loaded[src]) loaded[src] = new Promise(function (ok, no) {
      var s = document.createElement('script'); s.src = src; s.onload = ok;
      s.onerror = function () { delete loaded[src]; s.remove(); no(new Error('missing ' + src)); };
      document.head.appendChild(s);
    });
    return loaded[src];
  }

  var away = false, awayTimer = null;
  /* Another window in front (a game, say) lets go of both. The pause is so that the browser's own
     "may this page use the camera?" box does not count as leaving. */
  var recheck = null;                  /* not every return is announced (the browser's own boxes) */
  function left() {
    clearTimeout(awayTimer);
    awayTimer = setTimeout(function () {
      if (document.hasFocus()) return;
      away = true; apply(); tell('away', '');
      clearInterval(recheck); recheck = setInterval(function () { if (document.hasFocus()) back(); }, 1000);
    }, 4000);
  }
  function back() { clearTimeout(awayTimer); clearInterval(recheck); if (away) { away = false; apply(); } }

  /* while hand gestures are on: how smoothly the screen itself is being drawn, noted every five seconds */
  var smooth = null;
  function watchScreen(on) {
    if (!on) { if (smooth) { cancelAnimationFrame(smooth.id); if (smooth.watcher) smooth.watcher.disconnect(); } smooth = null; return; }
    if (smooth) return;
    var m = smooth = { id: 0, since: 0, last: 0, drawn: 0, worst: 0, long: 0, longest: 0, watcher: null };
    /* frames the browser itself calls long (over 50 ms), counted into the same five-second line */
    var kinds = (window.PerformanceObserver && PerformanceObserver.supportedEntryTypes) || [];
    var kind = kinds.indexOf('long-animation-frame') >= 0 ? 'long-animation-frame' : kinds.indexOf('longtask') >= 0 ? 'longtask' : '';
    if (kind) {
      m.watcher = new PerformanceObserver(function (list) { list.getEntries().forEach(function (e) { m.long++; m.longest = Math.max(m.longest, e.duration); }); });
      m.watcher.observe({ type: kind });
    }
    m.id = requestAnimationFrame(function frame(now) {
      if (!m.since) m.since = m.last = now;
      m.drawn++; m.worst = Math.max(m.worst, now - m.last); m.last = now;
      if (now - m.since >= 5000) {
        tell('screen', { fps: Math.round((m.drawn - 1) * 1000 / (now - m.since)), worst: Math.round(m.worst), long: m.long, longest: Math.round(m.longest), camera: !!eye, focused: document.hasFocus() });
        m.since = now; m.drawn = 1; m.worst = 0; m.long = 0; m.longest = 0;
      }
      m.id = requestAnimationFrame(frame);
    });
  }

  /* opt-in: with nobody there for some minutes the camera is let go; a key, the mouse or a pad wakes it. */
  var resting = false, restTimer = null, touched = 0;
  function restDue(now, last, on) { return !!on && now - last >= REST_AFTER; }
  function touch() { touched = performance.now(); if (resting) { resting = false; apply(); } }
  function padUsed() {
    var pads = navigator.getGamepads ? navigator.getGamepads() : [];
    return Array.prototype.some.call(pads, function (p) { return p && p.buttons.some(function (b) { return b.pressed; }); });
  }
  function watchRest(on) {
    if (!on) { clearInterval(restTimer); restTimer = null; resting = false; return; }
    if (restTimer) return;
    touched = performance.now();
    restTimer = setInterval(function () {
      if (padUsed()) return touch();
      if (!resting && eye && eye.ready && restDue(performance.now(), touched, true)) { resting = true; tell('rest', ''); apply(); }
    }, 500);
  }

  function apply() {
    var seen = !document.hidden && !away;
    watchRest(seen && (want.gestures || looking !== 'off') && pref('camera-rest'));
    watchScreen(seen && want.gestures && !!(host && host.log));
    if (seen && !resting && (want.gestures || looking !== 'off')) { if (!eye) startEye(); } else stopEye();
    if (seen && want.voice) { if (!ear) startEar(); } else stopEar();
    show();
  }

  YM.senses = {
    gapFor: gapFor, restDue: restDue, home: goHome,
    yields: true,
    start: function (actions) { host = actions; document.addEventListener('visibilitychange', apply); window.addEventListener('blur', left); window.addEventListener('focus', back); window.addEventListener('pointerdown', back, true); window.addEventListener('keydown', back, true); ['pointerdown', 'pointermove', 'keydown', 'wheel'].forEach(function (n) { window.addEventListener(n, touch, { capture: true, passive: true }); }); window.addEventListener('pagehide', function () { stopEye(); stopEar(); }); },
    set: function (settings) {
      if (!host) return;
      /* the guide opens by itself only when one of these is switched on now, not when it was on at start-up */
      var turnedOn = had && ((!had.gestures && !!settings.gestures) || (!had.voice && !!settings.voice));
      had = { gestures: !!settings.gestures, voice: !!settings.voice };
      if (turnedOn && YM.access) YM.access.firstOn();
      want.gestures = !!settings.gestures; want.voice = !!settings.voice; want.name = settings.voiceName !== false;
      if (want.kristal !== !!settings.kristalTrack) { want.kristal = !!settings.kristalTrack; if (eye) { hidePointers(); eye.machines = {}; } }
      var next = settings.look2 === 'head' || settings.look2 === 'eyes' ? settings.look2 : 'off';
      if (next !== looking) { looking = next; stopEye(); }
      apply();
    },
    running: function () { return { gestures: !!eye, voice: !!ear }; },
    watch: function (fn) { watcher = fn; },
    restart: function () { stopEye(); apply(); },
    retune: function () {                 /* take up a new calibration without stopping the camera */
      if (!eye) return;
      hidePointers(); eye.machines = {}; eye.mouth = eye.lids = null;
      if (eye.pointer) eye.pointer = YM.face.pointer(looking);
      if (eye.worker && !!eye.faceLoaded !== faceWanted(eye)) load(eye, eye.delegate);   /* the face model comes or goes */
    }
  };
})(window.YM);
