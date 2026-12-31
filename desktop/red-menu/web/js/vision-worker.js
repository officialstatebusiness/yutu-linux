/* Reads the camera pictures on a thread of its own, so that the menu goes on drawing while a picture is read.
   senses.js sends one picture at a time and gets back points; no picture is kept. Ending the worker frees it all. */
'use strict';
var hands = null, face = null, body = null, frames = 0;

async function load(delegate, wantFace) {
  var lib = await import('../vendor/mediapipe/vision_bundle.mjs');
  var files = await lib.FilesetResolver.forVisionTasks('../vendor/mediapipe/wasm');
  function base(file, more) {
    return Object.assign({ baseOptions: { modelAssetPath: '../vendor/models/' + file, delegate: delegate }, runningMode: 'VIDEO', canvas: new OffscreenCanvas(1, 1) }, more);
  }
  hands = await lib.GestureRecognizer.createFromOptions(files, base('gesture_recognizer.task',
    { numHands: 1,       /* one: looking for a second hand that is not there costs time on every picture */ minHandDetectionConfidence: 0.4, minHandPresenceConfidence: 0.4, minTrackingConfidence: 0.4 }));
  if (wantFace) face = await lib.FaceLandmarker.createFromOptions(files, base('face_landmarker.task', { numFaces: 1 }));
  postMessage({ type: 'ready' });
  /* the body, to tell the person's own hands from anyone else's; without it all hands count */
  try { body = await lib.PoseLandmarker.createFromOptions(files, base('pose_landmarker.task', { numPoses: 1 })); }
  catch (e) { postMessage({ type: 'note', message: 'body tracing: ' + String(e.message || e).slice(0, 160) }); }
}

function read(bitmap, at) {
  var r = hands.recognizeForVideo(bitmap, at), out = { type: 'result', at: at,
    hand: { landmarks: r.landmarks, worldLandmarks: r.worldLandmarks, handedness: r.handedness || r.handednesses, gestures: r.gestures } };
  /* the body moves slowly next to a hand: every fifteenth picture leaves the time to the hands */
  if (body && frames++ % 15 === 0) { var b = body.detectForVideo(bitmap, at); out.pose = (b.landmarks && b.landmarks[0]) || null; }
  if (face) { var f = face.detectForVideo(bitmap, at); out.face = (f.faceLandmarks && f.faceLandmarks[0]) || null; }
  return out;
}

onmessage = function (e) {
  var m = e.data;
  if (m.type === 'load') load(m.delegate, m.face).catch(function (err) { postMessage({ type: 'failed', message: String(err.message || err).slice(0, 160) }); });
  if (m.type === 'picture') {
    var began = performance.now();
    try { var out = read(m.bitmap, m.at); out.ms = performance.now() - began; postMessage(out); }
    catch (err) { postMessage({ type: 'bad', message: String(err.message || err).slice(0, 160) }); }
    finally { m.bitmap.close(); }
  }
};
