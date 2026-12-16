"""A simulated ncSender + grblHAL machine for the Machine Warmup window.

Serves plugin/config.html inside a page shaped like an ncSender dialog and
answers the HTTP API the window uses. The machine keeps a position, refuses
anything outside its travel (records it as a crash), and reports Run while
a move or homing is in progress. Time runs K times faster, in the page and
here alike, so a 1-minute warmup takes a few seconds.
"""
import json
import math
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

DEFAULT_FW = {'22': '11', '23': '0', '25': '2500', '27': '1.5', '30': '24000', '31': '6000', '32': '0',
              '110': '8000', '111': '6000', '112': '2000', '130': '800', '131': '600', '132': '120'}

THEME = """
:root { --color-surface:#1c222d; --color-surface-muted:#222a37; --color-border:#3a4254;
  --color-text-primary:#e6e9ef; --color-text-secondary:#9aa3b5; --color-accent:#4090f7;
  --color-accent-hover:#2f7de0; --color-success:#43a047; --color-danger:#e53935; }
html,body { margin:0; height:100%; background:#090b0f; font-family:-apple-system,'Segoe UI',sans-serif; }
.app-bar { height:44px; background:#181c25; border-bottom:1px solid #2b3140; color:#9aa3b5; display:flex; align-items:center; padding:0 16px; font-size:14px; }
.app-bar b { color:#e6e9ef; margin-right:18px; }
.backdrop { position:fixed; inset:44px 0 0 0; background:rgba(0,0,0,.45); display:flex; align-items:flex-start; justify-content:center; overflow:auto; }
.dlg { margin:24px 12px; width:920px; max-width:calc(100vw - 24px); background:var(--color-surface); border:1px solid var(--color-border); border-radius:10px; box-shadow:0 20px 60px rgba(0,0,0,.6); }
.dlg-head { display:flex; justify-content:space-between; align-items:center; padding:12px 18px; border-bottom:1px solid var(--color-border); color:var(--color-text-primary); font-weight:600; }
.dlg-head span.x { color:var(--color-text-secondary); font-size:20px; }
"""


class Machine:
    def __init__(self, K=30.0, fw=None, saved=None):
        self.K = K
        self.lock = threading.Lock()
        self.fw = dict(DEFAULT_FW, **(fw or {}))
        self.saved = saved if saved is not None else {}
        self.reset()

    def reset(self):
        self.status = 'Idle'
        self.alarm = False
        self.job = None
        self.pos = {'x': -123.0, 'y': -45.0, 'z': -10.0}
        self.modal = 'G90'
        self.busy_until = 0.0
        self.homing_until = 0.0
        self.spindle = 0
        self.log = []          # (t, command)
        self.crashes = []
        self.relative_moves = 0
        self.firmware_fails = False
        self.put_settings = []
        self.update_info = {'hasUpdate': False, 'currentVersion': '0.4.1', 'latestVersion': '0.4.1', 'releaseNotes': ''}
        self.update_calls = 0
        self.update_checks = 0
        self.update_fails = False
        self.connected = True
        self.units = 'G21'
        self.frm = dict(self.pos)   # where the current move started
        self.move_at = 0.0
        self.override = 1.0         # feed override
        self.homing_s = 8.0
        self.held = False
        self.refuse = {}            # command prefix -> reason: ncSender answers "skipped"
        self.offline = False        # the window cannot reach ncSender
        self.requests = []          # what the window told commands.js
        self.stopped_by_watchdog = False

    # -- helpers --
    def lim(self):
        f = self.fw
        sx = 1 if int(f['23']) & 1 else -1
        sy = 1 if int(f['23']) & 2 else -1
        sz = 1 if int(f['23']) & 4 else -1
        return (float(f['130']), float(f['131']), float(f['132'])), (sx, sy, sz), float(f.get('27', 1))

    def inside(self, p):
        (lx, ly, lz), (sx, sy, sz), _ = self.lim()
        ok = True
        for v, L, s in ((p['x'], lx, sx), (p['y'], ly, sy), (p['z'], lz, sz)):
            u = s * v
            if u < -1e-6 or u > L + 1e-6:
                ok = False
        return ok

    def now_pos(self):
        now = time.time()
        if now >= self.busy_until or self.busy_until <= self.move_at:
            return dict(self.pos)
        f = (now - self.move_at) / (self.busy_until - self.move_at)
        return {a: self.frm[a] + (self.pos[a] - self.frm[a]) * f for a in 'xyz'}

    def hold(self):
        with self.lock:
            self.pos = self.now_pos()
            self.busy_until = 0.0
            self.held = True

    def user_reset(self):
        # A reset out of a finished hold: Idle where it stands, spindle off, no alarm.
        with self.lock:
            self.held = False
            self.spindle = 0
            self.units = 'G21'
            self.log.append((time.time(), '<reset>'))

    def state(self):
        with self.lock:
            now = time.time()
            if self.alarm:
                st = 'Alarm:1'
            elif self.held:
                st = 'Hold:0'
            elif now < self.homing_until:
                st = 'Home'
            elif now < self.busy_until:
                st = 'Run'
            else:
                st = 'Idle'
            return {'machineState': {'status': st, 'connected': self.connected, 'spindleActive': self.spindle > 0,
                                     'MPos': '%(x).3f,%(y).3f,%(z).3f' % self.now_pos()},
                    'jobLoaded': {'status': self.job} if self.job else None}

    def command(self, cmd):
        with self.lock:
            for prefix, why in self.refuse.items():
                if cmd.startswith(prefix):
                    self.log.append((time.time(), cmd + ' (refused)'))
                    return {'status': 'skipped', 'reason': why}
            if self.held:
                self.log.append((time.time(), cmd + ' (refused)'))
                return {'status': 'skipped', 'reason': 'Command cancelled: not allowed during HOLD'}
            self.log.append((time.time(), cmd))
            if self.alarm and cmd != '$H':
                return {'status': 'error', 'error': {'message': 'error:9 G-code locked out during alarm'}}
            for line in cmd.split('\n'):
                self._line(line.strip())
            return {'status': 'success'}

    def _line(self, line):
        now = time.time()
        if line == '$H':
            self.alarm = False
            _, (sx, sy, sz), p = self.lim()
            self.homing_until = max(now, self.busy_until) + self.homing_s / self.K
            self.busy_until = self.homing_until
            self.pos = {'x': sx * p, 'y': sy * p, 'z': sz * p}
            self.frm = dict(self.pos)
            return
        words = line.split()
        if words and all(w in ('G20', 'G21', 'G90', 'G91', 'G94') for w in words):
            for w in words:
                if w in ('G90', 'G91'):
                    self.modal = w
                if w in ('G20', 'G21'):
                    self.units = w
            return
        m = re.match(r'^M3\s*S(\d+)', line)
        if m:
            self.spindle = int(m.group(1))
            return
        if line == 'M5':
            self.spindle = 0
            return
        if 'G1' in line or 'G0' in line:
            words = dict((k, float(v)) for k, v in re.findall(r'([XYZF])(-?[\d.]+)', line))
            if self.units == 'G20':
                words = {k: v * 25.4 for k, v in words.items()}
            absolute = 'G53' in line or self.modal == 'G90'
            if not absolute:
                self.relative_moves += 1
            target = dict(self.pos)
            for a in 'xyz':
                if a.upper() in words:
                    target[a] = words[a.upper()] if absolute else self.pos[a] + words[a.upper()]
            if not self.inside(target):
                self.crashes.append((line, target))
                self.alarm = True   # hard limit
                self.spindle = 0
                return
            d = math.dist((self.pos['x'], self.pos['y'], self.pos['z']), (target['x'], target['y'], target['z']))
            feed = words.get('F', 1000)
            self.frm = dict(self.pos)
            self.move_at = max(now, self.busy_until)
            self.busy_until = self.move_at + (d / feed * 60.0) / self.K / self.override
            self.pos = target

    def sent(self):
        return [c for _, c in self.log]


def make_server(machine, port=0):
    html = (ROOT / 'plugin' / 'config.html').read_text()
    page = ('<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<style>' + THEME + '</style></head><body><div class="app-bar"><b>ncSender</b> Machine &nbsp;·&nbsp; Plugins</div>'
            '<div class="backdrop"><div class="dlg"><div class="dlg-head">Machine Warmup <span class="x">&times;</span></div>'
            + html.replace('__SERVER_PORT__', '0') + '</div></div></body></html>')

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send_json(self, obj, code=200):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            p = self.path.split('?')[0]
            if machine.offline:
                self.close_connection = True
                return
            if p == '/':
                body = page.encode()
                self.send_response(200)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif p == '/api/server-state':
                self.send_json(machine.state())
            elif p == '/api/firmware':
                if machine.firmware_fails:
                    self.send_json({'error': 'not connected'}, 500)
                else:
                    self.send_json({'settings': {k: {'value': v} for k, v in machine.fw.items() if v is not None}})
            elif p == '/api/settings':
                self.send_json({'homeLocation': 'back-right', 'senderPort': 8090})
            elif p.startswith('/api/plugins/') and p.endswith('/check-update'):
                machine.update_checks += 1
                self.send_json(machine.update_info)
            elif p.startswith('/api/plugins/') and p.endswith('/settings'):
                self.send_json(machine.saved)
            else:
                self.send_json({'error': 'not found'}, 404)

        def do_POST(self):
            n = int(self.headers.get('Content-Length', 0))
            data = json.loads(self.rfile.read(n) or b'{}')
            if machine.offline:
                self.close_connection = True
                return
            if self.path.startswith('/api/plugins/') and self.path.endswith('/request'):
                machine.requests.append(data)
                self.send_json({'ok': True, 'stopped': machine.stopped_by_watchdog or data.get('action') != 'beat'})
            elif self.path == '/api/send-command':
                self.send_json(machine.command(data.get('command', '')))
            elif self.path.startswith('/api/plugins/') and self.path.endswith('/update'):
                machine.update_calls += 1
                if machine.update_fails:
                    self.send_json({'error': 'download failed'}, 500)
                else:
                    time.sleep(0.6)
                    self.send_json({'success': True})
            else:
                self.send_json({'error': 'not found'}, 404)

        def do_PUT(self):
            n = int(self.headers.get('Content-Length', 0))
            data = json.loads(self.rfile.read(n) or b'{}')
            machine.put_settings.append(data)
            machine.saved = data
            self.send_json({'success': True})

    srv = ThreadingHTTPServer(('127.0.0.1', port), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def time_warp_script(K):
    return """(() => { const K = %s; const rn = Date.now.bind(Date); const t0 = rn();
  Date.now = () => t0 + (rn() - t0) * K;
  const st = window.setTimeout.bind(window), si = window.setInterval.bind(window);
  window.setTimeout = (f, ms, ...a) => st(f, (ms || 0) / K, ...a);
  window.setInterval = (f, ms, ...a) => si(f, (ms || 0) / K, ...a); })();""" % K
