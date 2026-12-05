/* Runs the window's core logic (the MW-CORE block of plugin/config.html) on its
   own, plus checks across the plugin files. Usage: node tests/warmup.test.cjs */
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const assert = require('assert');

const ROOT = path.join(__dirname, '..');
const HTML = fs.readFileSync(path.join(ROOT, 'plugin', 'config.html'), 'utf8');
const MANIFEST = JSON.parse(fs.readFileSync(path.join(ROOT, 'plugin', 'manifest.json'), 'utf8'));
const INDEX = fs.readFileSync(path.join(ROOT, 'plugin', 'index.js'), 'utf8');
const README = fs.readFileSync(path.join(ROOT, 'README.md'), 'utf8');
const NOTES = fs.readFileSync(path.join(ROOT, 'latest_release.md'), 'utf8');

const core = /\/\* MW-CORE-START[\s\S]*?\/\* MW-CORE-END \*\//.exec(HTML);
assert(core, 'config.html has an MW-CORE block');
const sandbox = {};
vm.runInNewContext(core[0] + '\nthis.MW = MW;', sandbox);
const MW = sandbox.MW;

let passed = 0;
function test(name, fn) {
  try { fn(); passed++; console.log('ok   ' + name); }
  catch (e) { console.log('FAIL ' + name + '\n     ' + (e && e.stack || e)); process.exitCode = 1; }
}
const near = (a, b, msg) => assert(Math.abs(a - b) < 1e-6, (msg || '') + ' expected ' + b + ', got ' + a);

// A typical grblHAL machine: homes to back-right-top ($23 = 0), origin 0 on ($22 = 1 + 8 + 2).
function firmware(over) {
  const s = { 22: '11', 23: '0', 25: '2500', 27: '1.5', 30: '24000', 31: '6000', 32: '0',
    110: '8000', 111: '6000', 112: '2000', 130: '800', 131: '600', 132: '120' };
  Object.assign(s, over || {});
  const settings = {};
  for (const k of Object.keys(s)) if (s[k] !== undefined) settings[k] = { value: s[k] };
  return { settings };
}
const plain = (o) => JSON.parse(JSON.stringify(o));

test('firmware: limits, signs, pull-off, speeds and spindle range are read', () => {
  const c = MW.parseFirmware(firmware());
  assert.strictEqual(c.motionOk, true);
  assert.deepStrictEqual(plain(c.limits), { x: 800, y: 600, z: 120 });
  assert.deepStrictEqual(plain(c.signs), { x: -1, y: -1, z: -1 });
  near(c.pulloff, 1.5);
  assert.strictEqual(c.seekRate, 2500);
  assert.strictEqual(c.xyRate, 6000, 'feed ceiling is the SLOWER of X and Y, never Z');
  assert.strictEqual(c.rpmMin, 6000);
  assert.strictEqual(c.rpmMax, 24000);
  assert.strictEqual(c.laserMode, false);
});

test('firmware: "$"-prefixed keys and bare values work too', () => {
  const c = MW.parseFirmware({ settings: { $22: 9, $23: 3, $130: '300', $131: 300, $132: '80', $110: 1000, $111: 1000 } });
  assert.strictEqual(c.motionOk, true);
  assert.deepStrictEqual(plain(c.signs), { x: 1, y: 1, z: -1 });
  near(c.pulloff, 1, 'pull-off defaults to 1 mm when $27 is missing');
});

test('firmware: missing travel, $23 or $22 blocks motion with a reason', () => {
  let c = MW.parseFirmware(firmware({ 131: undefined }));
  assert.strictEqual(c.motionOk, false);
  assert(/\$130\/\$131\/\$132/.test(c.motionProblems.join()));
  c = MW.parseFirmware(firmware({ 23: undefined }));
  assert(/\$23/.test(c.motionProblems.join()));
  c = MW.parseFirmware(firmware({ 22: '3' })); // origin-to-0 bit off
  assert.strictEqual(c.motionOk, false);
  assert(/Set machine origin to 0/.test(c.motionProblems.join()));
  c = MW.parseFirmware(firmware({ 22: '8' })); // homing itself off
  assert(/homing is turned off/.test(c.motionProblems.join()));
  c = MW.parseFirmware(firmware({ 130: '-5' }));
  assert.strictEqual(c.motionOk, false, 'a negative travel is not a travel');
});

test('firmware: nothing at all, or garbage, never throws', () => {
  for (const fw of [null, undefined, {}, { settings: null }, { settings: 'x' }, { settings: { 130: { value: 'abc' } } }, 42]) {
    const c = MW.parseFirmware(fw);
    assert.strictEqual(c.motionOk, false);
    assert.strictEqual(c.rpmMax, 24000);
    assert.strictEqual(c.rpmMin, 0);
  }
  assert.strictEqual(MW.parseFirmware(null).loaded, false);
});

test('firmware: laser mode ($32 = 1) is detected, lathe mode is not laser', () => {
  assert.strictEqual(MW.parseFirmware(firmware({ 32: '1' })).laserMode, true);
  assert.strictEqual(MW.parseFirmware(firmware({ 32: '2' })).laserMode, false);
  assert.strictEqual(MW.parseFirmware(firmware({ 32: undefined })).laserMode, false);
});

test('firmware: $31 at or above $30 falls back to 0', () => {
  const c = MW.parseFirmware(firmware({ 30: '10000', 31: '10000' }));
  assert.strictEqual(c.rpmMin, 0);
  assert.strictEqual(c.rpmMax, 10000);
});

test('path: home at the max end ($23 = 0) keeps every point inside -travel..0', () => {
  const c = MW.parseFirmware(firmware());
  const p = MW.planPath(c, { xDistance: 2000, yDistance: 2000, zDistance: 500, zEnabled: true });
  near(p.center.x, -400); near(p.center.y, -300); near(p.center.z, -1.5);
  for (const k of p.corners) {
    assert(k.x <= -1.5 && k.x >= -800 + 2, 'x inside travel: ' + k.x);
    assert(k.y <= -1.5 && k.y >= -600 + 2, 'y inside travel: ' + k.y);
    assert(k.z < 0 && k.z >= -120 + 2, 'z inside travel: ' + k.z);
  }
});

test('path: Z plunges AWAY from its home switch, whichever way $23 says (old bug: always -Z)', () => {
  const down = MW.planPath(MW.parseFirmware(firmware({ 23: '0' })), { xDistance: 100, yDistance: 100, zDistance: 30, zEnabled: true });
  assert(down.corners[0].z < down.center.z, 'switch at the top: plunge is negative');
  near(down.corners[0].z - down.center.z, -30);
  const up = MW.planPath(MW.parseFirmware(firmware({ 23: '7' })), { xDistance: 100, yDistance: 100, zDistance: 30, zEnabled: true });
  assert(up.corners[0].z > up.center.z, 'switch at the bottom: plunge is positive');
  near(up.corners[0].z - up.center.z, 30);
  for (const k of up.corners) assert(k.x > 0 && k.y > 0, 'X/Y envelope positive too');
});

test('path: corners are half the total distance from center, visiting all four', () => {
  const p = MW.planPath(MW.parseFirmware(firmware()), { xDistance: 400, yDistance: 300, zDistance: 0, zEnabled: false });
  near(p.halfX, 200); near(p.halfY, 150); near(p.depth, 0);
  const set = new Set(p.corners.map((k) => Math.sign(k.x - p.center.x) + ',' + Math.sign(k.y - p.center.y)));
  assert.strictEqual(set.size, 4);
  for (const k of p.corners) near(k.z, p.center.z, 'no Z motion when Z is off');
});

test('path: a small machine (old bug: 100 mm minimum went past an 80 mm travel)', () => {
  const c = MW.parseFirmware(firmware({ 130: '80', 131: '80', 132: '40' }));
  const b = MW.bounds(c);
  const s = MW.normalizeSettings({ xDistance: 100, yDistance: 100, zDistance: 80 }, b);
  const p = MW.planPath(c, { xDistance: s.xDistance, yDistance: s.yDistance, zDistance: s.zDistance, zEnabled: true });
  for (const k of p.corners) {
    assert(k.x <= -2 && k.x >= -78, 'x ' + k.x);
    assert(k.y <= -2 && k.y >= -78, 'y ' + k.y);
    assert(k.z >= -38, 'z ' + k.z);
  }
});

test('gcode: moves are absolute machine moves (G53 G1), never relative', () => {
  const cmd = MW.moveCommand({ x: -400, y: -300.12345, z: -31.5 }, 2500.4, true);
  assert.strictEqual(cmd, 'G53 G1 X-400.000 Y-300.123 Z-31.500 F2500');
  assert.strictEqual(MW.moveCommand({ x: 1, y: 2, z: 3 }, 1000, false), 'G53 G1 X1.000 Y2.000 F1000');
  assert(!/G91/.test(HTML.replace(/<!--[\s\S]*?-->/g, '').replace(/\/\/.*$/gm, '')), 'config.html never sends G91');
});

test('timeout: a long corner move gets enough time (old bug: fixed 15 s)', () => {
  // 237.5 mm diagonal on X and Y at 1000 mm/min takes about 20 s.
  const t = MW.moveTimeoutMs({ x: 0, y: 0, z: 0 }, { x: 237.5, y: 237.5, z: 0 }, 1000, {}, false);
  assert(t > 20150 * 1.5, 'timeout ' + t);
  near(MW.moveDurationMs({ x: 0, y: 0, z: 0 }, { x: 0, y: 100, z: 0 }, 1000, {}, false), 6000);
});

test('timeout: a slow Z axis stretches the time', () => {
  const fast = MW.moveDurationMs({ x: 0, y: 0, z: 0 }, { x: 10, y: 0, z: 50 }, 5000, { z: 5000 }, true);
  const slow = MW.moveDurationMs({ x: 0, y: 0, z: 0 }, { x: 10, y: 0, z: 50 }, 5000, { z: 500 }, true);
  near(slow, 6000);
  assert(slow > fast);
});

test('segments: a long leg is split into short moves that end exactly on the target', () => {
  const from = { x: 0, y: 0, z: 0 }, to = { x: 300, y: 400, z: -50 };
  let p = from, n = 0, last = null;
  while (p !== to && n < 100) {
    const next = MW.stepToward(p, to, 1000, { z: 1000 }, true, 5000);
    assert(MW.moveDurationMs(p, next, 1000, { z: 1000 }, true) <= 6000 + 1, 'each piece about 5 s');
    last = p; p = next; n++;
  }
  assert.strictEqual(p, to, 'reaches the target object itself');
  assert(n >= 6 && n <= 7, 'pieces ' + n);
  const short = { x: 10, y: 0, z: 0 };
  assert.strictEqual(MW.stepToward(from, short, 1000, {}, false, 5000), short, 'a short leg is one move');
  const flat = MW.stepToward({ x: 0, y: 0, z: -7 }, { x: 900, y: 0, z: -40 }, 1000, {}, false, 5000);
  assert.strictEqual(flat.z, -7, 'Z stays put when Z motion is off');
});

test('ramp: start, middle, end and out of range', () => {
  assert.strictEqual(MW.ramp(0, 1000, 5000), 1000);
  assert.strictEqual(MW.ramp(0.5, 1000, 5000), 3000);
  assert.strictEqual(MW.ramp(1, 1000, 5000), 5000);
  assert.strictEqual(MW.ramp(7, 1000, 5000), 5000);
  assert.strictEqual(MW.ramp(-1, 1000, 5000), 1000);
  assert.strictEqual(MW.ramp(0.3, 4000, 4000), 4000);
});

test('start: refused while a job runs or is paused, or the machine is busy', () => {
  const idle = { machineState: { status: 'Idle' } };
  assert.strictEqual(MW.startBlocker(idle, true), null);
  assert.strictEqual(MW.startBlocker(idle, false), null);
  assert(/job/.test(MW.startBlocker({ machineState: { status: 'Idle' }, jobLoaded: { status: 'running' } }, false)));
  assert(/job/.test(MW.startBlocker({ machineState: { status: 'Hold' }, jobLoaded: { status: 'paused' } }, true)));
  assert(/busy/.test(MW.startBlocker({ machineState: { status: 'Run' } }, true)));
  assert(/busy/.test(MW.startBlocker({ machineState: { status: 'Check' } }, false)), 'Check mode refused');
  assert.strictEqual(MW.startBlocker({ machineState: { status: 'Alarm' } }, true), null, 'homing clears an alarm');
  assert(/alarm/.test(MW.startBlocker({ machineState: { status: 'Alarm' } }, false)), 'spindle only: no homing to clear it');
  assert(MW.startBlocker(null, true));
  assert(/not connected/.test(MW.startBlocker({}, true)));
  assert.strictEqual(MW.startBlocker({ machineState: { status: 'Idle' }, jobLoaded: { status: 'completed' } }, true), null);
});

test('settings: 0.3.0 settings load unchanged, new RPM and feed get defaults', () => {
  const b = MW.bounds(MW.parseFirmware(firmware()));
  const old = { spindleEnabled: false, motionEnabled: true, zMotionEnabled: true, durationMinutes: 12, xDistance: 500, yDistance: 400, zDistance: 60 };
  const s = MW.normalizeSettings(old, b);
  assert.strictEqual(s.spindleEnabled, false);
  assert.strictEqual(s.motionEnabled, true);
  assert.strictEqual(s.zMotionEnabled, true);
  assert.strictEqual(s.durationMinutes, 12);
  assert.strictEqual(s.xDistance, 500);
  assert.strictEqual(s.yDistance, 400);
  assert.strictEqual(s.zDistance, 60);
  assert.strictEqual(s.minRpm, 6000, '5000 default lifted to the firmware minimum $31');
  assert.strictEqual(s.maxRpm, 20000);
  assert.strictEqual(s.feedStart, 1000);
  assert.strictEqual(s.feedEnd, 3600, '60 % of the slower X/Y rate');
});

test('settings: empty or nonsense settings never throw and stay in range', () => {
  const b = MW.bounds(MW.parseFirmware(firmware()));
  for (const saved of [null, undefined, {}, 'x', 5, { durationMinutes: 'abc', minRpm: -5, maxRpm: 1e9, feedStart: null, feedEnd: 'x', xDistance: 1e6, yDistance: -3, zDistance: NaN, spindleEnabled: 'yes' }]) {
    const s = MW.normalizeSettings(saved, b);
    assert(s.durationMinutes >= 1 && s.durationMinutes <= 30);
    assert(s.minRpm >= 6000 && s.maxRpm <= 24000 && s.minRpm <= s.maxRpm);
    assert(s.feedStart >= b.feedMin && s.feedEnd <= b.feedMax && s.feedStart <= s.feedEnd);
    assert(s.xDistance >= 20 && s.xDistance <= b.xMax);
    assert(s.yDistance >= 20 && s.yDistance <= b.yMax);
    assert(s.zDistance >= 5 && s.zDistance <= b.zMax);
    assert.strictEqual(typeof s.spindleEnabled, 'boolean');
  }
  const swapped = MW.normalizeSettings({ minRpm: 20000, maxRpm: 8000, feedStart: 5000, feedEnd: 2000 }, b);
  assert(swapped.minRpm <= swapped.maxRpm && swapped.feedStart <= swapped.feedEnd);
});

test('bounds: a machine slower than 1000 mm/min still gets a usable feed range', () => {
  const b = MW.bounds(MW.parseFirmware(firmware({ 110: '800', 111: '900' })));
  assert.strictEqual(b.feedMax, 800);
  assert(b.feedMin > 0 && b.feedMin < b.feedMax, 'min ' + b.feedMin);
});

test('files: the window scripts parse', () => {
  const scripts = [...HTML.matchAll(/<script>([\s\S]*?)<\/script>/g)].map((m) => m[1]);
  assert(scripts.length >= 1);
  for (const s of scripts) new vm.Script(s);
});

test('files: no ctx.log / pluginContext.log calls in index.js', () => {
  assert(!/\b(ctx|pluginContext)\.log\(/.test(INDEX));
});

test('files: one version everywhere, plugin id unchanged', () => {
  const v = MANIFEST.version;
  assert.strictEqual(MANIFEST.id, 'com.yourname.machinewarmup', 'id must not change, or updates would not install in place');
  assert(/^\d+\.\d+\.\d+(-beta\.\d+)?$/.test(v));
  assert(HTML.includes('build ' + v), 'build label in the window');
  assert(README.includes('**Version ' + v + '**'), 'README version line');
  const reg = JSON.parse(fs.readFileSync(path.join(ROOT, 'docs', 'registry-entry.json'), 'utf8'));
  assert.strictEqual(reg.version, v);
  assert.strictEqual(reg.id, MANIFEST.id);
  assert(NOTES.startsWith("## What's Changed"));
  const m = /releases\/download\/v[^/]+\/[^)\s]+_v([\d.]+[^)\s]*)\.zip/.exec(README);
  if (m) assert.strictEqual(m[1], v);
});

test('files: icon and every picture the README names exist', () => {
  assert(fs.existsSync(path.join(ROOT, 'plugin', MANIFEST.icon)));
  for (const m of README.matchAll(/\]\((docs\/[^)\s]+|plugin\/[^)\s]+)\)/g)) assert(fs.existsSync(path.join(ROOT, m[1])), m[1]);
  for (const m of README.matchAll(/src="((?:docs|plugin)\/[^"]+)"/g)) assert(fs.existsSync(path.join(ROOT, m[1])), m[1]);
});

test('files: the icon at the top of the repository is the plugin icon (the registry links to it)', () => {
  const top = path.join(ROOT, 'icon.png');
  assert(fs.existsSync(top), 'icon.png at the repository top');
  assert(fs.readFileSync(top).equals(fs.readFileSync(path.join(ROOT, 'plugin', MANIFEST.icon))), 'same picture as plugin/' + MANIFEST.icon);
});

console.log('\n' + passed + ' passed' + (process.exitCode ? ', some FAILED' : ''));
