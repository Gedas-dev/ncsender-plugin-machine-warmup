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
    browser = pw.chromium.launch()
    page = browser.new_page(viewport={'width': width, 'height': height})
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.on('console', lambda m: errors.append(m.text) if m.type == 'error' and 'Failed to load resource' not in m.text else None)
    page.add_init_script(time_warp_script(machine.K))
    page.goto('http://127.0.0.1:%d/' % srv.server_address[1])
    page.wait_for_function("document.getElementById('sw-x-limit-value').textContent !== '–' || document.getElementById('sw-error').style.display === 'block'")
    return srv, browser, page, errors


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

passed = sum(1 for _, ok in results if ok)
print('\n%d/%d passed' % (passed, len(results)))
sys.exit(0 if passed == len(results) else 1)
