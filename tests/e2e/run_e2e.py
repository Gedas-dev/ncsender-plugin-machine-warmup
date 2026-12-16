"""End-to-end checks of the real Machine Warmup window against the simulated
ncSender and machine in sim.py. Needs Python Playwright with Chromium.
Usage: python3 tests/e2e/run_e2e.py [screenshot-folder]"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from playwright.sync_api import sync_playwright  # noqa: E402
from sim import Machine, make_server, time_warp_script  # noqa: E402

SHOTS = Path(sys.argv[1]) if len(sys.argv) > 1 else None
results = []


def check(name, cond, detail=''):
    results.append((name, bool(cond)))
    print(('ok   ' if cond else 'FAIL ') + name + ('' if cond else '  -> ' + str(detail)))


def open_window(pw, machine, width=1280, height=900):
    srv = make_server(machine)
    browser = launch(pw)
    page = browser.new_page(viewport={'width': width, 'height': height})
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.on('console', lambda m: errors.append(m.text) if m.type == 'error' and 'Failed to load resource' not in m.text else None)
    page.add_init_script(time_warp_script(machine.K))
    page.goto('http://127.0.0.1:%d/' % srv.server_address[1])
    page.wait_for_function("document.getElementById('sw-x-limit-value').textContent !== '–' || document.getElementById('sw-error').style.display === 'block'")
    return srv, browser, page, errors


def launch(pw):
    try:
        return pw.chromium.launch()
    except Exception:  # no Playwright browser here: use the installed Chrome
        return pw.chromium.launch(channel='chrome')


def set_range(page, sel, value):
    page.eval_on_selector(sel, "(el, v) => { el.value = v; el.dispatchEvent(new Event('input')); }", value)


def shot(page, name):
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(SHOTS / (name + '.png')))


def wait(cond, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


def corner_moves(m):
    return [c for c in m.sent() if c.startswith('G53 G1')]


with sync_playwright() as pw:
    # 1. A full run: spindle + motion + Z, 1 minute.
    m = Machine(K=30)
    srv, b, page, errs = open_window(pw, m)
    shot(page, '01-window')
    check('config read: X travel shown', page.inner_text('#sw-x-limit-value') == '800 mm')
    check('feed ceiling = slower of X/Y', page.get_attribute('#sw-feed-end', 'max') == '6000')
    check('RPM floor from $31', page.get_attribute('#sw-min-rpm', 'min') == '6000')
    page.check('#sw-enable-z-motion')
    set_range(page, '#sw-duration', 1)
    set_range(page, '#sw-z-distance', 40)
    page.click('#sw-start-btn')
    wait(lambda: page.is_visible('#sw-focus-overlay'), 5)
    wait(lambda: len(corner_moves(m)) >= 4, 20)
    shot(page, '02-running')
    ok = wait(lambda: page.is_visible('#sw-complete-overlay'), 60)
    check('run completes and shows the summary', ok, page.inner_text('#sw-error'))
    shot(page, '03-complete')
    s = m.sent()
    check('homes first', s[0] == '$H', s[:3])
    check('no G91 ever sent', not any('G91' in c for c in s), s)
    check('no relative moves', m.relative_moves == 0)
    check('never outside travel', not m.crashes, m.crashes)
    first_m3 = next(i for i, c in enumerate(s) if c.startswith('M3'))
    center_i = next(i for i, c in enumerate(s) if c.startswith('G53 G1'))
    check('spindle starts only after the move to center', first_m3 > center_i)
    check('spindle stopped at the end', m.spindle == 0 and s.count('M5') >= 1)
    check('ends at center', abs(m.pos['x'] + 400) < 1e-6 and abs(m.pos['y'] + 300) < 1e-6 and abs(m.pos['z'] + 1.5) < 1e-6, m.pos)
    zs = sorted(set(round(float(c.split(' Z')[1].split()[0]), 3) for c in corner_moves(m) if ' Z' in c))
    check('Z plunges 40 mm below its home', zs[0] == -41.5 and zs[-1] == -1.5, zs)
    feeds = [int(c.split(' F')[1]) for c in corner_moves(m)[1:]]
    check('feed ramps up', feeds[0] < feeds[-2] and feeds == sorted(feeds[:-1]) + feeds[-1:], feeds)
    check('settings saved with RPM and feed', m.put_settings and 'feedEnd' in m.put_settings[-1] and 'minRpm' in m.put_settings[-1])
    check('no page errors', not errs, errs)
    page.click('#sw-complete-ok-btn')
    b.close(); srv.shutdown()

    # 2. Stop in the middle: spindle off at once, back to center, no new corners.
    m = Machine(K=30)
    srv, b, page, errs = open_window(pw, m)
    page.click('#sw-start-btn')
    wait(lambda: len(corner_moves(m)) >= 3, 20)
    t_stop = time.time()
    page.click('#sw-stop-btn')
    wait(lambda: 'M5' in [c for t, c in m.log if t >= t_stop], 2)
    check('Stop sends M5 at once', 'M5' in [c for t, c in m.log if t >= t_stop])
    busy_text = page.inner_text('#sw-start-btn')
    wait(lambda: page.inner_text('#sw-start-btn') == 'Start Warmup', 20)
    check('Start is locked while returning to center', 'Returning' in busy_text or page.inner_text('#sw-start-btn') == 'Start Warmup', busy_text)
    after = [c for t, c in m.log if t >= t_stop and c.startswith('G53')]
    check('after Stop at most one move: back to center', len(after) <= 1, after)
    check('stopped at center', abs(m.pos['x'] + 400) < 1e-6 and abs(m.pos['y'] + 300) < 1e-6, m.pos)
    check('no completion popup after Stop', not page.is_visible('#sw-complete-overlay'))
    check('no page errors (stop)', not errs, errs)
    b.close(); srv.shutdown()

    # 3. Alarm during the run: error shown, spindle stopped.
    m = Machine(K=30)
    srv, b, page, errs = open_window(pw, m)
    page.click('#sw-start-btn')
    wait(lambda: len(corner_moves(m)) >= 3 and m.spindle > 0, 20)
    m.alarm = True
    m.spindle = 0  # a controller in alarm has switched its spindle off
    ok = wait(lambda: page.is_visible('#sw-error'), 10)
    check('alarm shows an error', ok and 'alarm' in page.inner_text('#sw-error').lower(), page.inner_text('#sw-error'))
    check('alarm: M5 sent (old bug: spindle kept running)', m.sent()[-1] == 'M5' or 'M5' in m.sent()[-3:], m.sent()[-4:])
    shot(page, '04-alarm')
    b.close(); srv.shutdown()

    # 4. Job running: Start refused, nothing sent.
    m = Machine(K=30)
    m.job = 'running'
    srv, b, page, errs = open_window(pw, m)
    page.click('#sw-start-btn')
    wait(lambda: page.is_visible('#sw-error'), 5)
    check('job running: refused', 'job' in page.inner_text('#sw-error').lower() and not m.sent(), m.sent())
    b.close(); srv.shutdown()

    # 5. Laser mode: spindle locked off, no M3 ever, motion still works.
    m = Machine(K=30, fw={'32': '1'})
    srv, b, page, errs = open_window(pw, m)
    check('laser: spindle box off and locked', not page.is_checked('#sw-enable-spindle') and page.is_disabled('#sw-enable-spindle'))
    check('laser: note shown', page.is_visible('#sw-spindle-note'))
    shot(page, '05-laser')
    set_range(page, '#sw-duration', 1)
    page.click('#sw-start-btn')
    wait(lambda: page.is_visible('#sw-complete-overlay'), 60)
    check('laser: never M3', not any(c.startswith('M3') for c in m.sent()), m.sent())
    b.close(); srv.shutdown()

    # 5b. Laser mode and no usable travel: both locked, Start explains both.
    m = Machine(K=30, fw={'32': '1', '130': None})
    srv, b, page, errs = open_window(pw, m)
    page.click('#sw-start-btn')
    err = page.inner_text('#sw-error')
    check('laser + no travel: Start names both reasons', 'laser' in err.lower() and '$130' in err and not m.sent(), err)
    b.close(); srv.shutdown()
    m = Machine(K=30, fw={'32': '1'})
    srv, b, page, errs = open_window(pw, m)
    page.uncheck('#sw-enable-motion')
    page.click('#sw-start-btn')
    err = page.inner_text('#sw-error')
    check('laser, motion unticked: asks to tick Motion only', err == 'Tick Motion Warmup before starting.' and not m.sent(), err)
    b.close(); srv.shutdown()

    # 6. Homing direction reversed ($23 = 7): all moves inside the positive envelope.
    m = Machine(K=30, fw={'23': '7'})
    srv, b, page, errs = open_window(pw, m)
    page.check('#sw-enable-z-motion')
    set_range(page, '#sw-duration', 1)
    page.click('#sw-start-btn')
    wait(lambda: page.is_visible('#sw-complete-overlay'), 60)
    check('$23=7: no crash', not m.crashes and page.is_visible('#sw-complete-overlay'), m.crashes)
    b.close(); srv.shutdown()

    # 7. Old 0.3.0 settings load unchanged.
    m = Machine(K=30, saved={'spindleEnabled': False, 'motionEnabled': True, 'zMotionEnabled': True, 'durationMinutes': 12,
                             'xDistance': 500, 'yDistance': 400, 'zDistance': 60})
    srv, b, page, errs = open_window(pw, m)
    vals = page.evaluate("['sw-duration','sw-x-distance','sw-y-distance','sw-z-distance'].map(id => document.getElementById(id).value)")
    check('0.3.0 settings kept', vals == ['12', '500', '400', '60'] and not page.is_checked('#sw-enable-spindle') and page.is_checked('#sw-enable-z-motion'), vals)
    b.close(); srv.shutdown()

    # 8. Firmware unreachable: motion and spindle off, clear message, no commands.
    m = Machine(K=30)
    m.firmware_fails = True
    srv, b, page, errs = open_window(pw, m)
    check('no firmware: motion off', page.is_disabled('#sw-enable-motion') and not page.is_checked('#sw-enable-motion'))
    check('no firmware: spindle off', page.is_disabled('#sw-enable-spindle'))
    page.click('#sw-start-btn')
    check('no firmware: nothing sent', not m.sent())
    err = page.inner_text('#sw-error')
    check('no firmware: Start says why nothing can run (old bug: "Enable ..." with both boxes locked)', 'Nothing can run' in err and 'firmware' in err and 'Enable' not in err, err)
    shot(page, '06-no-firmware')
    b.close(); srv.shutdown()

    # 9. Update banner: hidden when up to date; shown, notes, refused during a job, then installs.
    NOTES = (Path(__file__).resolve().parents[2] / 'latest_release.md').read_text()
    m = Machine(K=1)
    srv, b, page, errs = open_window(pw, m)
    time.sleep(1.6)
    check('update: no banner when up to date', not page.is_visible('#sw-upd'))
    b.close(); srv.shutdown()
    m = Machine(K=1)
    m.update_info = {'hasUpdate': True, 'currentVersion': '0.4.0', 'latestVersion': '0.4.1', 'releaseNotes': NOTES}
    srv, b, page, errs = open_window(pw, m)
    ok = wait(lambda: page.is_visible('#sw-upd'), 5)
    check('update: banner shows the new version', ok and '0.4.1' in page.inner_text('#sw-upd-text') and '0.4.0' in page.inner_text('#sw-upd-text'), page.inner_text('#sw-upd-text') if ok else '')
    shot(page, '08-update-banner')
    page.click('#sw-upd-notes')
    check("update: What's new lists the notes", page.is_visible('#sw-upd-list') and page.locator('#sw-upd-list li').count() >= 1 and page.locator('#sw-upd-list h5').count() >= 1)
    shot(page, '09-update-notes')
    m.job = 'running'
    page.click('#sw-upd-go')
    wait(lambda: 'job' in page.inner_text('#sw-upd-text').lower(), 5)
    check('update: refused while a job runs', m.update_calls == 0 and 'job' in page.inner_text('#sw-upd-text').lower())
    m.job = None
    page.click('#sw-upd-go')
    ok = wait(lambda: 'Updated to' in page.inner_text('#sw-upd-text'), 10)
    check('update: installs through ncSender and says so', ok and m.update_calls == 1 and page.inner_text('#sw-upd-go') == 'Close')
    shot(page, '10-update-done')
    check('update: no page errors', not errs, errs)
    b.close(); srv.shutdown()
    m = Machine(K=1)
    m.update_info = {'hasUpdate': True, 'currentVersion': '0.4.0', 'latestVersion': '0.4.1', 'releaseNotes': ''}
    m.update_fails = True
    srv, b, page, errs = open_window(pw, m)
    wait(lambda: page.is_visible('#sw-upd'), 5)
    check("update: no What's new button without notes", not page.is_visible('#sw-upd-notes'))
    page.click('#sw-upd-go')
    ok = wait(lambda: 'did not work' in page.inner_text('#sw-upd-text'), 10)
    check('update: a failed update is reported', ok and page.inner_text('#sw-upd-go') == 'Try again')
    b.close(); srv.shutdown()

    # 10. Closing the window mid-run (ncSender removes it from its page): stops like Stop, timers end.
    m = Machine(K=30)
    srv, b, page, errs = open_window(pw, m)
    page.click('#sw-start-btn')
    wait(lambda: len(corner_moves(m)) >= 3 and m.spindle > 0, 20)
    t_close = time.time()
    page.evaluate("document.querySelector('.dlg').remove()")
    ok = wait(lambda: 'M5' in [c for t, c in m.log if t >= t_close], 3)
    check('closed window: spindle stopped (old bug: warmup kept running unseen)', ok and m.spindle == 0)
    wait(lambda: m.state()['machineState']['status'] == 'Idle', 10)
    time.sleep(1.0)
    after = [c for t, c in m.log if t >= t_close and c.startswith('G53')]
    check('closed window: back to center, no more corners', len(after) <= 1 and abs(m.pos['x'] + 400) < 1e-6 and abs(m.pos['y'] + 300) < 1e-6, (after, m.pos))
    n = m.update_checks
    time.sleep(2.5)  # 30 min of page time at K=30 is 60 s; checks before close only
    check('closed window: no page errors', not errs, errs)
    b.close(); srv.shutdown()
    m = Machine(K=3000)  # 30 min of page time = 0.6 s
    srv, b, page, errs = open_window(pw, m)
    time.sleep(2.0)
    open_checks = m.update_checks
    page.evaluate("document.querySelector('.dlg').remove()")
    time.sleep(0.5)
    n = m.update_checks
    time.sleep(3.0)
    check('closed window: update checks stop (old bug: a timer per opening)', open_checks >= 2 and m.update_checks == n, (open_checks, n, m.update_checks))
    b.close(); srv.shutdown()

    # 11. Screen sizes: nothing scrolls sideways, buttons reachable, no errors.
    for w, h in ((3840, 2160), (1920, 1080), (1280, 800), (1024, 700), (800, 600), (390, 844)):
        m = Machine(K=30)
        srv, b, page, errs = open_window(pw, m, w, h)
        over = page.evaluate("document.querySelector('.sw-dialog').scrollWidth - document.querySelector('.sw-dialog').clientWidth")
        page.click('#sw-start-btn')
        wait(lambda: page.is_visible('#sw-stop-btn'), 5)
        stop_box = page.locator('#sw-stop-btn').bounding_box()
        stop_ok = stop_box is not None
        if stop_ok:
            page.locator('#sw-stop-btn').scroll_into_view_if_needed()
            stop_ok = page.locator('#sw-stop-btn').is_visible()
        shot(page, '07-size-%dx%d' % (w, h))
        check('%dx%d: no sideways scroll, Stop reachable, no errors' % (w, h), over <= 1 and stop_ok and not errs, (over, stop_box, errs))
        page.click('#sw-stop-btn')
        b.close(); srv.shutdown()

    # 12. What 0.5.0 fixed. Each of these failed on 0.4.5.
    def error(page):
        return ' '.join(page.locator('#sw-error, .sw-spindle-warn').all_inner_texts()) if page.locator('#sw-error').count() else ''

    def run_motion(m, moves=3, **kw):
        w = open_window(pw, m, **kw)
        w[2].click('#sw-start-btn')
        wait(lambda: len(corner_moves(m)) >= moves and (m.spindle > 0 or m.fw['32'] == '1'), 20)
        return w

    def run_spindle(m):
        w = open_window(pw, m)
        w[2].uncheck('#sw-enable-motion')
        w[2].click('#sw-start-btn')
        wait(lambda: m.spindle > 0, 10)
        return w

    def since(m, t):
        return [c for at, c in m.log if at > t]

    m = Machine(K=30)
    m.units = 'G20'
    srv, b, page, errs = open_window(pw, m)
    set_range(page, '#sw-duration', 1)
    page.click('#sw-start-btn')
    ok = wait(lambda: page.is_visible('#sw-complete-overlay') or m.crashes, 60)
    check('inch mode left on by a program: the warmup still runs in mm', ok and not m.crashes, m.crashes)
    b.close(); srv.shutdown()

    m = Machine(K=10)
    srv, b, page, errs = run_motion(m)
    time.sleep(0.15); m.hold(); time.sleep(0.5); m.user_reset(); t = time.time()
    wait(lambda: page.is_visible('#sw-error'), 5); time.sleep(1.0)
    after = [c for c in since(m, t) if c[:2] in ('M3', 'G5', '$H')]
    check('hold and reset during motion: no move, no M3 afterwards, and it says so', not after and m.spindle == 0 and 'reset' in error(page), (after, error(page)))
    b.close(); srv.shutdown()

    m = Machine(K=10)
    srv, b, page, errs = run_spindle(m)
    time.sleep(0.5); m.user_reset(); t = time.time()
    wait(lambda: page.is_visible('#sw-error'), 5); time.sleep(1.5)
    after = [c for c in since(m, t) if c.startswith('M3')]
    check('reset while only the spindle runs: it is not started again', not after and m.spindle == 0 and 'reset' in error(page), (after, error(page)))
    b.close(); srv.shutdown()

    m = Machine(K=10)
    srv, b, page, errs = run_spindle(m)
    m.offline = True
    wait(lambda: page.is_visible('#sw-error'), 5)
    warned = wait(lambda: 'may still be running' in error(page), 5)
    m.offline = False
    ok = wait(lambda: m.spindle == 0, 5)
    cleared = wait(lambda: 'may still be running' not in error(page), 5)
    check('connection lost: warns, and stops the spindle as soon as it is back', warned and ok and cleared, error(page))
    b.close(); srv.shutdown()

    for name, kind in (('only the spindle', run_spindle), ('motion too', run_motion)):
        m = Machine(K=10)
        srv, b, page, errs = kind(m)
        m.refuse = {'M5': 'send timed out'}
        page.click('#sw-stop-btn')
        warned = wait(lambda: 'may still be running' in error(page) and 'send timed out' in error(page), 10)
        asked = wait(lambda: any(r.get('action') == 'stop' for r in m.requests), 3)
        m.refuse = {}
        ok = wait(lambda: m.spindle == 0 and 'may still be running' not in error(page), 10)
        check('Stop refused (%s): warns, asks the watchdog, keeps trying until it is off' % name, warned and asked and ok, (warned, asked, m.spindle, error(page)))
        b.close(); srv.shutdown()

    m = Machine(K=10)
    srv, b, page, errs = run_spindle(m)
    m.hold()
    page.click('#sw-stop-btn')
    warned = wait(lambda: 'may still be running' in error(page) and 'HOLD' in error(page), 5)
    m.held = False
    check('Stop during a feed hold: says the spindle still runs, stops it after the hold', warned and wait(lambda: m.spindle == 0, 5), error(page))
    b.close(); srv.shutdown()

    m = Machine(K=30)
    srv, b, page, errs = open_window(pw, m)
    page.uncheck('#sw-enable-motion'); set_range(page, '#sw-duration', 1)
    m.refuse = {'M5': 'send timed out'}
    page.click('#sw-start-btn')
    wait(lambda: any('refused' in c for c in m.sent()), 20); time.sleep(0.4)
    early = page.is_visible('#sw-complete-overlay')
    m.refuse = {}
    ok = wait(lambda: page.is_visible('#sw-complete-overlay'), 5)
    check('normal end: "Complete" only after the spindle has really stopped', not early and ok and m.spindle == 0, (early, ok))
    b.close(); srv.shutdown()

    m = Machine(K=30, fw={'32': '1'})
    m.spindle = 100  # beam on at low power for focusing
    srv, b, page, errs = open_window(pw, m)
    set_range(page, '#sw-duration', 1)
    page.click('#sw-start-btn')
    wait(lambda: len(corner_moves(m)) >= 2, 20)
    s = m.sent()
    check('laser: a beam that was on is off before anything moves', m.spindle == 0 and s[0] == 'M5' and s.index('$H') == 1 and 'M5' in s[2:4], s[:5])
    b.close(); srv.shutdown()

    for name, kind in (('only the spindle', run_spindle), ('motion too', run_motion)):
        m = Machine(K=10)
        srv, b, page, errs = kind(m)
        m.job = 'running'; m.spindle = 18000
        time.sleep(0.25); t = time.time()  # one look at the machine every second, 0.1 s here
        wait(lambda: page.is_visible('#sw-error'), 5); time.sleep(1.5)
        check('a job started elsewhere (%s): the warmup ends and sends nothing into it' % name, not since(m, t) and m.spindle == 18000 and 'job' in error(page).lower(), (since(m, t), m.spindle, error(page)))
        b.close(); srv.shutdown()

    m = Machine(K=30)
    m.override = 0.25
    srv, b, page, errs = open_window(pw, m)
    page.click('#sw-start-btn')
    ok = wait(lambda: len(corner_moves(m)) >= 4, 40)
    check('25 % feed override: slow moves are waited for', ok and not page.is_visible('#sw-error'), error(page))
    b.close(); srv.shutdown()

    m = Machine(K=60)
    m.homing_s = 150.0
    srv, b, page, errs = open_window(pw, m)
    page.click('#sw-start-btn')
    ok = wait(lambda: len(corner_moves(m)) >= 2, 20)
    check('homing that takes 150 s is waited for', ok and not page.is_visible('#sw-error'), error(page))
    b.close(); srv.shutdown()

    m = Machine(K=30)
    srv, b, page, errs = run_motion(m)
    target = dict(m.pos); m.hold(); time.sleep(1.5)  # 45 s of hold
    quiet = not page.is_visible('#sw-error')
    with m.lock:
        m.held = False; m.frm = dict(m.pos); m.pos = target
    n = len(corner_moves(m))
    ok = wait(lambda: len(corner_moves(m)) > n, 10)
    check('a long feed hold ("Hold:0") is waited for, then the warmup goes on', quiet and ok and not page.is_visible('#sw-error'), error(page))
    b.close(); srv.shutdown()

    m = Machine(K=30)
    m.homing_s = 60.0
    srv, b, page, errs = open_window(pw, m)
    page.click('#sw-start-btn')
    wait(lambda: '$H' in m.sent(), 5)
    page.click('#sw-stop-btn')
    text = page.inner_text('#sw-start-btn')
    wait(lambda: page.inner_text('#sw-start-btn') == 'Start Warmup', 10)
    check('Stop during homing: says homing is finishing, then nothing more moves', 'homing' in text.lower() and not corner_moves(m), (text, m.sent()))
    b.close(); srv.shutdown()

    m = Machine(K=10)
    srv, b, page, errs = run_motion(m)
    page.goto('about:blank')
    ok = wait(lambda: m.spindle == 0 and any(r.get('action') == 'stop' for r in m.requests), 5)
    check('page reloaded or closed: spindle off, and the watchdog is asked to make sure', ok, (m.spindle, m.requests[-2:]))
    beats = [r for r in m.requests if r.get('action') == 'beat']
    check('the window reports to the watchdog while the spindle runs, under one name', beats and len(set(r['run'] for r in beats)) == 1 and beats[0]['run'], beats[:3])
    b.close(); srv.shutdown()

    m = Machine(K=10)
    srv, b, page, errs = run_spindle(m)
    m.stopped_by_watchdog = True; t = time.time()
    wait(lambda: page.is_visible('#sw-error'), 5); time.sleep(1.0)
    check('spindle stopped by the watchdog: the window ends its warmup too', 'ncSender' in error(page) and not [c for c in since(m, t + 0.3) if c.startswith('M3')], (error(page), since(m, t)))
    b.close(); srv.shutdown()

    m = Machine(K=30, fw={'32': '1'}, saved={'spindleEnabled': True, 'motionEnabled': True, 'minRpm': 7000})
    srv, b, page, errs = open_window(pw, m)
    page.click('#sw-start-btn')
    wait(lambda: m.put_settings, 5)
    check('laser mode: the saved Spindle Warmup choice is kept for later', m.put_settings and m.put_settings[-1]['spindleEnabled'] is True, m.put_settings)
    b.close(); srv.shutdown()
    m = Machine(K=30, fw={'131': None}, saved={'motionEnabled': True, 'xDistance': 500, 'yDistance': 400, 'zDistance': 60})
    srv, b, page, errs = open_window(pw, m)
    page.click('#sw-start-btn')
    wait(lambda: m.put_settings, 5)
    last = m.put_settings[-1] if m.put_settings else {}
    check('motion unavailable: its saved choice and distances are kept', last.get('motionEnabled') is True and last.get('xDistance') == 500 and last.get('zDistance') == 60, last)
    b.close(); srv.shutdown()

    m = Machine(K=30)
    srv, b, page, errs = open_window(pw, m)
    for at in ('max', 'min'):
        page.eval_on_selector_all('#sw-min-rpm, #sw-max-rpm', "(els, at) => els.forEach(e => { e.value = e[at]; e.dispatchEvent(new Event('input')); })", at)
        box = page.locator('#sw-min-rpm').bounding_box()
        x = box['x'] + (box['width'] - 11 if at == 'max' else 11); y = box['y'] + 16
        page.mouse.move(x, y); page.mouse.down(); page.mouse.move(box['x'] + box['width'] / 2, y, steps=5); page.mouse.up()
        lo, hi = [int(page.input_value(q)) for q in ('#sw-min-rpm', '#sw-max-rpm')]
        check('both RPM handles at the %s can be pulled apart again' % at, hi - lo > 5000, (lo, hi))
    b.close(); srv.shutdown()

    m = Machine(K=30)
    m.connected = False
    srv, b, page, errs = open_window(pw, m)
    page.click('#sw-start-btn')
    wait(lambda: page.is_visible('#sw-error'), 5)
    check('not connected, last state Idle: Start is refused', 'not connected' in error(page) and not m.sent(), m.sent())
    b.close(); srv.shutdown()

    m = Machine(K=10)
    srv, b, page, errs = open_window(pw, m, 844, 390)
    page.uncheck('#sw-enable-motion'); page.click('#sw-start-btn')
    wait(lambda: m.spindle > 0, 10)
    top = page.locator('.sw-focus-title').bounding_box()['y']
    m.refuse = {'M5': 'send timed out'}
    page.click('#sw-stop-btn')
    wait(lambda: page.is_visible('#sw-spindle-warn'), 5); time.sleep(0.2)
    box = page.locator('#sw-spindle-warn').bounding_box()
    check('phone on its side: running screen not cut off at the top, the spindle warning is in view', top >= 0 and 0 <= box['y'] <= 390 - box['height'], (top, box))
    b.close(); srv.shutdown()

    # 13. Buttons: one size, Close last in the top bar and reachable on every page.
    for w, h in ((1280, 800), (390, 844)):
        m = Machine(K=10)
        m.update_info = {'hasUpdate': True, 'currentVersion': '0.4.5', 'latestVersion': '0.5.0', 'releaseNotes': '- **A**: b.'}
        srv, b, page, errs = open_window(pw, m, w, h)
        wait(lambda: page.is_visible('#sw-upd'), 5)
        size = "els => els.filter(e => e.offsetParent).map(e => { const c = getComputedStyle(e); return [c.fontSize, c.padding, Math.round(e.getBoundingClientRect().height)].join(' '); })"
        sizes = set(page.eval_on_selector_all('.sw-btn', size))
        last = page.evaluate("(() => { const t = document.querySelector('.sw-top-bar'); return t.lastElementChild.id; })()")
        page.click('#sw-start-btn')
        wait(lambda: page.is_visible('#sw-stop-btn'), 5)
        sizes |= set(page.eval_on_selector_all('#sw-focus-overlay .sw-btn', size))
        hit = page.evaluate("(() => { const r = document.querySelector('#sw-focus-overlay .sw-overlay-close').getBoundingClientRect(); const e = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2); return e && e.className; })()")
        check('%dx%d: one button size, Close last in the top bar and free while running' % (w, h), len(sizes) == 1 and last == 'sw-close-btn' and 'sw-overlay-close' in str(hit), (sizes, last, hit))
        shot(page, '11-running-%dx%d' % (w, h))
        page.click('#sw-focus-overlay .sw-overlay-close')
        check('%dx%d: Close while running stops the warmup' % (w, h), wait(lambda: not page.is_visible('#sw-focus-overlay'), 5))
        b.close(); srv.shutdown()

passed = sum(1 for _, ok in results if ok)
print('\n%d/%d passed' % (passed, len(results)))
sys.exit(0 if passed == len(results) else 1)
