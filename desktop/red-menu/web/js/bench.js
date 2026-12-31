/* Times hand reading on the graphics chip and on the processor, on this computer, with its own camera stream and
   its own worker (vision-worker.js), so that nothing else is running. Also counts how often a hand was found:
   a way that is quick but finds no hands is no use. Used by the tracking screen only. */
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  var WARM = 10, TIMED = 60, LIMIT = 30000;

  function median(list) { var s = list.slice().sort(function (a, b) { return a - b; }); return s.length ? s[s.length >> 1] : 0; }
  /* {GPU: {ms, hands, of} or {failed}, CPU: ...} -> 'GPU', 'CPU', or '' when no hand was seen or both failed */
  function pick(r) {
    var ok = ['GPU', 'CPU'].filter(function (k) { return r[k] && !r[k].failed; });
    var most = Math.max.apply(null, ok.map(function (k) { return r[k].hands; }).concat(0));
    if (!most) return '';
    return ok.filter(function (k) { return r[k].hands >= most * 0.8; }).sort(function (a, b) { return r[a].ms - r[b].ms; })[0] || '';
  }
  function words(r) {
    var part = ['GPU', 'CPU'].map(function (k) {
      var q = r[k], name = k === 'GPU' ? 'graphics chip' : 'processor';
      return !q ? name + ' not timed' : q.failed ? name + ' failed' : name + ' ' + q.ms + ' ms (hand in ' + q.hands + ' of ' + q.of + ')';
    }).join(', ');
    return part + (r.faster ? '. Faster: ' + (r.faster === 'GPU' ? 'graphics chip' : 'processor') : '. Hold your hand up and time it again');
  }

  function one(video, delegate, say) {
    return new Promise(function (done) {
      var worker = new Worker('js/vision-worker.js'), times = [], hands = 0, count = 0, over = false;
      var timer = setTimeout(function () { finish({ failed: 'took too long' }); }, LIMIT);
      function finish(out) { if (over) return; over = true; clearTimeout(timer); worker.terminate(); done(out); }
      function send() {
        var go = function () {
          createImageBitmap(video).then(function (bitmap) {
            if (over) { bitmap.close(); return; }
            worker.postMessage({ type: 'picture', bitmap: bitmap, at: performance.now() }, [bitmap]);
          }).catch(function (e) { finish({ failed: String(e.message || e) }); });
        };
        if (video.requestVideoFrameCallback) video.requestVideoFrameCallback(go); else setTimeout(go, 33);
      }
      worker.onerror = function (e) { finish({ failed: String(e.message || 'the tracking thread stopped') }); };
      worker.onmessage = function (e) {
        var m = e.data;
        if (m.type === 'ready') send();
        else if (m.type === 'failed' || m.type === 'bad') finish({ failed: m.message });
        else if (m.type === 'result') {
          if (++count > WARM) { times.push(m.ms); if (m.hand.landmarks && m.hand.landmarks.length) hands++; }
          say('Timing the ' + (delegate === 'GPU' ? 'graphics chip' : 'processor') + ': keep your hand up (' + Math.min(times.length, TIMED) + ' of ' + TIMED + ')');
          if (times.length >= TIMED) finish({ ms: Math.round(median(times) * 10) / 10, hands: hands, of: TIMED }); else send();
        }
      };
      worker.postMessage({ type: 'load', delegate: delegate, face: false });
    });
  }

  function run(say) {
    var stream = null, video = document.createElement('video'), result = {};
    video.muted = true; video.playsInline = true;
    function close() { if (stream) stream.getTracks().forEach(function (t) { t.stop(); }); video.srcObject = null; }
    return navigator.mediaDevices.getUserMedia({ video: { width: 640, height: 480, frameRate: 30, facingMode: 'user' }, audio: false }).then(function (s) {
      stream = s; video.srcObject = s; return video.play();
    }).then(function () { return one(video, 'GPU', say); }).then(function (gpu) {
      result.GPU = gpu; return one(video, 'CPU', say);
    }).then(function (cpu) {
      result.CPU = cpu; result.faster = pick(result); result.when = new Date().toISOString(); close(); return result;
    }, function (error) { close(); throw error; });
  }

  YM.bench = { run: run, pick: pick, words: words };
})(window.YM);
