/* The camera tracking screen: the same tracking the menu uses (senses.js), drawn on screen so it can be seen
   and tuned, with practice targets and the calibration for head and eye pointing. */
(function (YM) {
  'use strict';
  function $(s) { return document.querySelector(s); }
  var view = $('#view'), ctx = view.getContext('2d'), items = [];
  var BONES = [[0,1],[1,2],[2,3],[3,4],[0,5],[5,6],[6,7],[7,8],[5,9],[9,10],[10,11],[11,12],[9,13],[13,14],[14,15],[15,16],[13,17],[17,18],[18,19],[19,20],[0,17]];
  var EYE_POINTS = [33, 133, 159, 145, 362, 263, 386, 374, 468, 473, 1];
  var settings = { gestures: true, voice: false, voiceName: true, look2: 'off' };
  var tally, lastSent = 0, lastFace = null, collecting = null;
  function fresh() { return { frames: 0, hand: 0, face: 0, names: {}, since: performance.now() }; }
  tally = fresh();

  function send(line) { YM.api.act('senses-log', { line: 'lab ' + line }); }
  function event(text) {
    var li = document.createElement('li'); li.textContent = text;
    $('#events').insertBefore(li, $('#events').firstChild);
    while ($('#events').children.length > 6) $('#events').lastChild.remove();
  }
  function facts(list) {
    var dl = $('#facts'); dl.textContent = '';
    list.forEach(function (f) { var dt = document.createElement('dt'), dd = document.createElement('dd'); dt.textContent = f[0]; dd.textContent = f[1]; dl.appendChild(dt); dl.appendChild(dd); });
  }

  function draw(d) {
    var w = view.width, h = view.height;
    ctx.save(); ctx.translate(w, 0); ctx.scale(-1, 1);
    ctx.drawImage(d.video, 0, 0, w, h);
    if (d.body) {
      ctx.strokeStyle = '#ff6bd6'; ctx.lineWidth = 3; ctx.beginPath();
      [[11,12],[11,13],[13,15],[12,14],[14,16],[11,23],[12,24],[23,24]].forEach(function (b) {
        var a = d.body[b[0]], z = d.body[b[1]];
        if (a.visibility > 0.5 && z.visibility > 0.5) { ctx.moveTo(a.x * w, a.y * h); ctx.lineTo(z.x * w, z.y * h); }
      });
      ctx.stroke();
    }
    d.hands.forEach(function (one) {
      var p = one.hand.points;
      ctx.strokeStyle = one.side === 'Left' ? '#4dc3ff' : '#5dff9a'; ctx.lineWidth = 3; ctx.beginPath();
      BONES.forEach(function (b) { ctx.moveTo(p[b[0]].x * w, p[b[0]].y * h); ctx.lineTo(p[b[1]].x * w, p[b[1]].y * h); });
      ctx.stroke();
      ctx.fillStyle = '#fff'; p.forEach(function (q) { ctx.fillRect(q.x * w - 3, q.y * h - 3, 6, 6); });
    });
    if (d.face) { ctx.fillStyle = '#ffd34d'; EYE_POINTS.forEach(function (i) { var p = d.face[i]; if (p) ctx.fillRect(p.x * w - 2, p.y * h - 2, 4, 4); }); }
    ctx.restore();
  }

  var lit = -1e9;
  function light(hand, at) {
    if (hand) lit = at;
    var on = at - lit < 300, el = $('#light');
    el.classList.toggle('on', on); var words = on ? 'Hand seen' : 'Hand not seen'; if (el.textContent !== words) el.textContent = words;
  }
  function frame(d) {
    view.stream = d.video.srcObject;
    draw(d);
    if (tape) keep(d);
    lastFace = d.face || null;
    if (collecting) collecting(d);
    tally.frames++; if (d.hand) tally.hand++; if (d.face) tally.face++;
    if (d.hand) { var n = d.gesture || 'none'; tally.names[n] = (tally.names[n] || 0) + 1; }
    var secs = (d.at - tally.since) / 1000, rate = secs > 0.5 ? Math.round(tally.frames / secs) : 0;
    $('#big').textContent = d.seen.aim ? 'Pointing' : d.seen.pinched ? 'Pinching' : d.hand ? 'I see your hand' : d.face ? 'I see your face' : 'No hand seen';
    var tuned = ['Left', 'Right'].filter(function (s) { return YM.face.good(YM.face.saved()['hand-' + s]); });
    $('#start').hidden = true;
    light(!!d.hands.length, d.at);
    facts([['Pointer', tuned.length ? 'calibrated (' + tuned.join(' and ').toLowerCase() + ' hand)' : 'not calibrated'], ['Hands', d.hands.length ? d.hands.length + ' seen' : 'not seen'], ['Body', d.body ? 'traced' + (d.strays ? ', ignoring a stray hand' : '') : 'not seen'], ['Sign', d.hand ? (d.seen.pose || d.gesture || 'none') + ' (' + Math.round(d.score * 100) + '%)' : '-'],
      ['Face', settings.look2 === 'off' ? 'not looked for' : d.face ? 'seen' : 'not seen'], ['Looks per second', rate || '-'], ['Computing on', d.delegate === 'GPU' ? 'graphics chip' : 'processor'],
      ['Calibration', settings.look2 === 'off' ? '-' : YM.face.saved()[settings.look2] ? 'done' : settings.look2 === 'eyes' ? 'needed before eyes can point' : 'optional for head']]);
    if (d.at - lastSent > 3000) {
      lastSent = d.at;
      send(JSON.stringify({ fps: rate, hand: tally.hand + '/' + tally.frames, body: !!d.body, strays: d.strays, face: tally.face + '/' + tally.frames, signs: tally.names, on: d.delegate, size: d.video.videoWidth + 'x' + d.video.videoHeight, look: settings.look2 }));
      tally = fresh(); tally.since = d.at;
    }
  }

  function watch(kind, data) {
    if (kind === 'frame') return frame(data);
    if (kind === 'act') event('Hand: ' + data);
    if (kind === 'heard') event('Heard: ' + data.words + (data.named ? '' : ' (no “Crystal”, ignored)'));
    if (kind === 'error') { event('Problem: ' + data); $('#big').textContent = 'Problem: ' + data; }
    if (kind === 'rest') { event('Camera resting (nobody for a while)'); light(false, 1e12); $('#big').textContent = 'Resting. Press a key.'; }
    if (kind === 'away') { event('Camera paused (another window in front)'); $('#big').textContent = 'Paused. Click this window.'; }
    send(kind + ' ' + JSON.stringify(data));
  }

  /* ---------------------------------------------------------------- the recording */
  /* While calibrating, the camera and the hand points are recorded and kept on this computer only, so that the
     pointer and the pinch can be tuned from what really happened. */
  var tape = null;
  function round(list) { return list && list.map(function (p) { return [+p.x.toFixed(4), +p.y.toFixed(4), +(p.z || 0).toFixed(4)]; }); }
  function startTape(mode, stream) {
    tape = { mode: mode, began: performance.now(), screen: [innerWidth, innerHeight], spot: null, frames: [], video: [], recorder: null, tried: false };
    record(stream);
  }
  /* The camera may be on its way back (Forget and the switches restart it): then this is tried again with each frame. */
  function record(stream) {
    if (tape.tried || !stream || !window.MediaRecorder || !stream.getVideoTracks().some(function (t) { return t.readyState === 'live'; })) return;
    tape.tried = true;
    try {
      var mine = tape, recorder = mine.recorder = new MediaRecorder(stream, { videoBitsPerSecond: 1200000 });
      recorder.ondataavailable = function (e) { if (e.data.size) mine.video.push(e.data); };
      var written = new Promise(function (done) {
        recorder.onstop = function () { (mine.video.length ? upload('video', new Blob(mine.video, { type: tape_type(mine) })) : Promise.resolve()).then(done); };
      });
      recorder.start(1000);
      saving = Promise.all([saving, written]);   /* the video is written only after the recorder stops: Forget waits for it */
    } catch (e) { send('no video recording: ' + e.message); }
  }
  function tape_type(mine) { return mine.recorder.mimeType || 'video/webm'; }
  function keep(d) {
    record(d.video.srcObject);
    if (tape.frames.length > 4000) return;
    tape.frames.push({ t: Math.round(d.at - tape.began), spot: tape.spot, body: round(d.body), strays: d.strays, hands: d.hands.map(function (h) {
      return { side: h.side, points: round(h.hand.points), world: round(h.hand.world), sign: h.hand.gesture, aim: h.seen.aim, pinched: h.seen.pinched, acts: h.seen.acts }; }) });
  }
  var saving = Promise.resolve();   /* uploads still on their way, so that Forget comes after them */
  function post(path, body) {
    var token = document.querySelector('meta[name="yutu-token"]').content;
    return fetch(path, { method: 'POST', credentials: 'same-origin', headers: { 'X-Yutu-Token': token }, body: body })
      .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r; });
  }
  function upload(kind, body) {
    var sent = post('/api/record?kind=' + kind, body).catch(function (e) { send('recording not saved: ' + e.message); });
    saving = Promise.all([saving, sent]);
    return sent;
  }
  function forgetRecordings() {
    saving.then(function () { return post('/api/forget-recordings'); }).then(function (r) { return r.json(); }).then(function (d) {
      event('Calibration forgotten. Recordings deleted: ' + d.removed + (d.left ? '. COULD NOT DELETE: ' + d.left : ''));
    }).catch(function (e) {
      event('Calibration forgotten, but the recordings were NOT deleted');
      send('recordings not deleted: ' + e.message);
    });
  }
  function stopTape() {
    var mine = tape; tape = null; if (!mine) return;
    upload('points', JSON.stringify({ mode: mine.mode, screen: mine.screen, frames: mine.frames }));
    if (mine.recorder && mine.recorder.state !== 'inactive') mine.recorder.stop();
  }

  /* ---------------------------------------------------------------- teaching the hand learner */
  function teach() {
    if (busy) return;
    var box = $('#calib'), dot = box.querySelector('i'), words = box.querySelector('p'), shapes = YM.learn.SHAPES, got = {}, at = 0, looks = 0, timer = null;
    busy = true; box.hidden = false; dot.hidden = true;
    function stop(text) { clearTimeout(timer); collecting = null; busy = false; box.hidden = true; dot.hidden = false; window.removeEventListener('keydown', esc); event(text); send('teach: ' + text); }
    function esc(e) { if (e.key === 'Escape') stop('Teaching stopped, nothing changed'); }
    window.addEventListener('keydown', esc);
    function next() {
      collecting = null;
      if (at >= shapes.length) {
        if (!YM.learn.store(got)) return stop('Could not save');
        YM.senses.retune();
        return stop('Your hand is learned. Go back to the menu and try it.');
      }
      var shape = shapes[at++], list = got[shape.id] = [];
      words.textContent = shape.ask + '  (' + at + ' of ' + shapes.length + ')  Get ready';
      timer = setTimeout(function () {
        collecting = function (d) {
          var h = d.hands[0] && d.hands[0].hand, f = h && YM.learn.features(h.world || h.points);
          if (!f) { words.textContent = shape.ask + '  Show your hand'; return; }
          if (++looks % 2) list.push(f);                     /* every other look, so the examples differ */
          words.textContent = shape.ask + '  Hold it: ' + list.length + ' of 40';
          if (list.length >= 40) next();
        };
      }, 2500);
    }
    next();
  }

  /* ---------------------------------------------------------------- calibration: dots */
  var busy = false, offered = false;
  var KEPT = 'Camera video and hand points are saved on this computer only (the newest 8 files are kept). Forget calibration deletes them.';
  function calibrate(mode, quick) {
    if (busy) return;
    if (mode === 'off') { event('Choose Head or Eyes first'); return; }
    var box = $('#calib'), dot = box.querySelector('i'), words = box.querySelector('p'), samples = { Left: [], Right: [], face: [] }, at = 0, spots = [], tries = [], hits = 0, timers = [];
    var looks = quick ? 8 : 20, began = performance.now();
    spots = YM.face.spots(quick);
    if (mode === 'hand' && !quick) [[0.25, 0.3], [0.75, 0.7], [0.75, 0.3], [0.25, 0.7], [0.5, 0.2], [0.5, 0.8]].forEach(function (p) { tries.push({ x: p[0], y: p[1] }); });
    busy = true; box.hidden = false;
    words.textContent = quick ? 'Point at each dot and hold for a moment. Use one hand.' : mode === 'hand' ? 'Point at each dot the way that feels natural, and hold still. Use one hand. ' + KEPT : mode === 'eyes' ? 'Keep your head still and look at each dot. ' + KEPT : 'Turn your nose toward each dot. ' + KEPT;
    function later(fn, ms) { timers.push(setTimeout(fn, ms)); }
    function clear() { timers.forEach(clearTimeout); timers = []; collecting = null; }
    function stop(text) { clear(); busy = false; box.hidden = true; window.removeEventListener('keydown', esc); event(text); send('calibration ' + mode + ': ' + text); stopTape(); }
    function esc(e) { if (e.key === 'Escape') stop('Calibration stopped'); }
    window.addEventListener('keydown', esc);
    function place(spot) { dot.style.left = (spot.x * 100) + '%'; dot.style.top = (spot.y * 100) + '%'; if (tape) tape.spot = spot; }

    function learn() {
      var made = [], miss = [];
      (mode === 'hand' ? ['Left', 'Right'] : ['face']).forEach(function (who) {
        var model = YM.face.fit(samples[who]); if (!model) return;
        if (mode === 'hand' && !YM.face.good(model)) { if (!quick) YM.face.store('hand-' + who, null); return; }      /* the hand did not follow the dots; a quick try keeps what was there */
        YM.face.store(mode === 'hand' ? 'hand-' + who : mode, model); made.push(who); miss.push(Math.round(model.error * 100) + '%');
      });
      if (!made.length) { YM.senses.retune(); return stop(mode === 'hand' ? quick ? 'Not saved: your finger did not follow the dots. Nothing was changed.' : 'Not saved: your finger did not follow the dots. The pointer works without it.' : 'Calibration did not work: your face was not seen enough'); }
      YM.senses.retune();
      if (!tries.length) return stop('Calibrated' + (quick ? ' in ' + Math.round((performance.now() - began) / 1000) + ' seconds' : '') + '. Average miss: ' + miss.join(', ') + ' of the screen');
      words.textContent = 'Now point at each dot and pinch.';
      later(pinchNext, 1800);
    }
    var done = 0;
    function pinchNext() {
      clear();
      if (done >= tries.length) return stop('Calibrated. Pinched ' + hits + ' of ' + tries.length + ' dots');
      var spot = tries[done++], closed = false;
      place(spot);
      collecting = function (d) {
        if (closed || !d.clicks.length) return;
        closed = true; var aim = d.clicks[0].seen.aim, off = Math.hypot(aim.x - spot.x, aim.y - spot.y);
        if (off < 0.15) hits++;
        send('pinch on dot: off by ' + Math.round(off * 100) + '%');
        later(pinchNext, 500);
      };
      later(function () { if (!closed) { send('pinch on dot: missed'); pinchNext(); } }, 6000);
    }
    function next() {
      clear();
      if (at >= spots.length) return learn();
      var spot = spots[at++], got = 0;
      place(spot);
      if (at > 1) words.textContent = '';
      later(function () {                                  /* time to find the dot, then take 20 looks */
        later(next, quick ? 4000 : mode === 'hand' ? 8000 : 4000);
        collecting = function (d) {
          var any = false;
          if (mode === 'hand') d.hands.forEach(function (h) { if (h.seen.feat) { samples[h.side].push({ f: h.seen.feat, x: spot.x, y: spot.y }); any = true; } });
          else {
            var f = d.face && YM.face.features(d.face, mode);
            if (f && !(mode === 'eyes' && f[4] < 0.12)) { samples.face.push({ f: f, x: spot.x, y: spot.y }); any = true; }     /* a blink tells nothing */
          }
          if (any && ++got >= looks) next();
        };
      }, at === 1 ? (quick ? 1500 : 3500) : quick ? 900 : mode === 'hand' ? 1300 : 900);
    }
    send('calibration ' + mode + ': started');
    if (!quick) startTape(mode, view.stream);
    next();
  }

  function apply() { YM.senses.set(settings); }
  function forgetHands() { YM.face.store('hand-Left', null); YM.face.store('hand-Right', null); }
  $('#look').addEventListener('change', function () { settings.look2 = this.value; this.blur(); apply(); });
  $('#voice').addEventListener('change', function () { settings.voice = this.checked; this.blur(); apply(); });
  $('#calibrate').addEventListener('click', function () { this.blur(); calibrate(settings.look2); });
  $('#calhand').addEventListener('click', function () { this.blur(); if (busy) return; forgetHands(); YM.senses.retune(); calibrate('hand'); });
  $('#calquick').addEventListener('click', function () { this.blur(); calibrate('hand', true); });
  $('#timeit').addEventListener('click', function () {
    var button = this; button.blur(); if (busy) return;
    busy = true; button.disabled = true;
    var was = settings.voice; settings.gestures = false; settings.voice = false; var look = settings.look2; settings.look2 = 'off'; apply();   /* nothing else running while it is timed */
    YM.bench.run(function (words) { $('#big').textContent = words; }).then(function (result) {
      var words = YM.bench.words(result); event(words); send('timing ' + JSON.stringify(result));
      try { localStorage.setItem('yutu-menu-timing', JSON.stringify(result)); } catch (e) { /* private window */ }
    }).catch(function (e) { event('Timing failed: ' + (e.message || e)); send('timing failed: ' + (e.message || e)); }).then(function () {
      busy = false; button.disabled = false; settings.gestures = true; settings.voice = was; settings.look2 = look; apply();
    });
  });
  /* the opt-in switches: kept in this browser, read by senses.js */
  Array.prototype.forEach.call(document.querySelectorAll('[data-pref]'), function (box) {
    var key = 'yutu-menu-' + box.getAttribute('data-pref');
    try { box.checked = localStorage.getItem(key) === '1'; } catch (e) { /* private window */ }
    box.addEventListener('change', function () {
      try { localStorage.setItem(key, box.checked ? '1' : '0'); } catch (e) { /* private window */ }
      box.blur(); YM.senses.restart();
    });
  });
  $('#start').addEventListener('click', function () { this.blur(); this.hidden = true; teach(); });
  $('#forget').addEventListener('click', function () { this.blur(); if (busy) return; forgetHands(); YM.face.store('head', null); YM.face.store('eyes', null); YM.senses.restart(); forgetRecordings(); });
  Array.prototype.forEach.call($('#targets').children, function (b) {
    b.addEventListener('click', function () { b.classList.toggle('hit'); event('Pressed ' + b.textContent); send('pressed ' + b.textContent); });
  });

  YM.api.init().then(function (state) {
    items = state.items || [];
    YM.senses.watch(watch);
    YM.senses.start({
      act: function (a) { event('Menu would: ' + a); },
      run: function (intent) { event('Kristal would: ' + JSON.stringify(intent)); },
      items: function () { return items; },
      busy: function () { return false; },
      failed: function (key, words) { $('#big').textContent = words; event(words); send('failed ' + words); }
    });
    apply();
  });
})(window.YM);
