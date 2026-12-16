// Machine Warmup: the part that runs inside ncSender, next to the window (config.html).
//
// The window starts the spindle and times the warmup, so if the window disappears (a tablet goes
// to sleep, WiFi drops, the page is reloaded) nobody would switch the spindle off. While the
// spindle runs the window reports here every second. When the reports stop for WATCH_LIMIT_MS,
// the spindle is stopped with M5. Nothing else is ever sent from here: no motion, no M3.
//
// Runs in ncSender's Jint engine: ES5 only, and no logging through the plugin context (it crashes the packaged app).

var WATCH_LIMIT_MS = 10000;   // this long without a report from the window: stop the spindle
var WATCH_RETRY_MS = 8000;    // wait this long for an answer to M5 before sending it again
var WATCH_GIVE_UP_MS = 300000; // stop trying after 5 minutes
var WATCH_TICK_MS = 1000;

var WATCH = { on: false, run: null, beatAt: 0, dueAt: 0, sentAt: 0, sends: 0, stoppedRun: null, tickAt: 0 };

function buildInitialConfig(raw) {
  return raw && typeof raw === 'object' ? raw : {};
}

function watchState() {
  try { return pluginContext.getServerState() || {}; } catch (e) { return {}; }
}

function watchClear() {
  WATCH.on = false; WATCH.dueAt = 0; WATCH.sentAt = 0; WATCH.sends = 0;
}

// From the window, POST /api/plugins/<id>/request:
//   beat: the spindle is running for warmup "run"; stop: switch it off now; end: the window has stopped it itself.
function onRequest(payload) {
  var action = payload && payload.action;
  var run = payload && payload.run !== undefined ? String(payload.run) : '';
  var now = Date.now();
  if (action === 'beat') {
    // Already stopped from here: a window that comes back must not count its spindle as running.
    if (run && WATCH.stoppedRun === run) return { ok: true, stopped: true };
    if (!WATCH.on || WATCH.run !== run) { watchClear(); WATCH.on = true; WATCH.run = run; }
    WATCH.beatAt = now;
    return { ok: true, stopped: WATCH.dueAt > 0 };
  }
  if (action === 'stop') {
    if (!WATCH.on || WATCH.run !== run) { watchClear(); WATCH.on = true; WATCH.run = run; }
    if (!WATCH.dueAt) WATCH.dueAt = now;
    watchTick();
    return { ok: true, stopped: true };
  }
  if (action === 'end') {
    if (WATCH.run === run) watchClear();
    return { ok: true, stopped: true };
  }
  return { ok: false, error: 'Unknown request' };
}

function watchTick() {
  var now = Date.now();
  // Another plugin's dialog can hold every plugin up for minutes. The window's reports waited too: start counting again.
  if (WATCH.tickAt && now - WATCH.tickAt > 3000 && !WATCH.dueAt) WATCH.beatAt = now;
  WATCH.tickAt = now;
  if (!WATCH.on) return;
  if (!WATCH.dueAt) {
    if (now - WATCH.beatAt < WATCH_LIMIT_MS) return;
    WATCH.dueAt = now;
  }
  WATCH.stoppedRun = WATCH.run;
  var st = watchState();
  // A job has the spindle now. Never stop it under a cut.
  if (st.jobStatus === 'running' || st.jobStatus === 'paused') { watchClear(); return; }
  if (now - WATCH.dueAt > WATCH_GIVE_UP_MS) { watchClear(); return; }
  var status = String(st.machineStatus || '').toLowerCase();
  // Not now: M5 would be refused or wait. It goes out as soon as the machine is out of it.
  if (st.connected === false || /^(hold|door|alarm)/.test(status)) return;
  if (WATCH.sentAt && now - WATCH.sentAt < WATCH_RETRY_MS) return;
  // An ncSender that never answers the third argument gets M5 three times, then it is left alone.
  if (WATCH.sends >= 3 && !WATCH.answers) { watchClear(); return; }
  WATCH.sentAt = now; WATCH.sends++;
  var run = WATCH.run;
  pluginContext.sendCommand('M5', 'M5 (Machine Warmup: the window is gone, spindle off)', function (reply) {
    WATCH.answers = true;
    if (reply && reply.ok && WATCH.on && WATCH.run === run && WATCH.dueAt) watchClear();
  });
}

pluginContext.setInterval(watchTick, WATCH_TICK_MS);
