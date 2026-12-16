"""Records docs/window.gif: one loop through every main feature, from the real window on the simulator.
Usage: python3 tests/e2e/record_gif.py  (needs Playwright, and ffmpeg or the imageio-ffmpeg package)"""
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from playwright.sync_api import sync_playwright  # noqa: E402
from sim import Machine, make_server, time_warp_script  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'docs' / 'window.gif'
tmp = Path(tempfile.mkdtemp())
frames = []   # (file, seconds shown)

STAGE = """(() => {
  const s = document.createElement('style');
  s.textContent = '#cap{position:fixed;left:50%;bottom:20px;transform:translateX(-50%);z-index:99999;background:#4090f7;color:#fff;font:700 21px -apple-system,Segoe UI,sans-serif;padding:11px 24px;border-radius:999px;box-shadow:0 6px 24px rgba(0,0,0,.6);white-space:nowrap}#ptr{position:fixed;z-index:99999;left:560px;top:500px;width:26px;height:26px;margin:-13px;border-radius:50%;background:rgba(255,255,255,.35);border:3px solid #fff;box-shadow:0 0 0 2px #4090f7}#ptr.down{background:#4090f7}';
  document.head.appendChild(s);
  for (const id of ['cap', 'ptr']) { const d = document.createElement('div'); d.id = id; d.style.pointerEvents = 'none'; document.body.appendChild(d); }
})()"""


def grab(page, sec):
    p = tmp / ('f%04d.png' % len(frames))
    page.screenshot(path=str(p))
    frames.append((p, sec))


def say(page, text, sec=1.4):
    page.evaluate("t => document.getElementById('cap').textContent = t", text)
    grab(page, sec)


def point(page, x, y):
    at = page.evaluate("[parseFloat(getComputedStyle(ptr).left), parseFloat(getComputedStyle(ptr).top)]")
    for i in range(1, 6):
        k = i / 5
        page.evaluate("p => { ptr.style.left = p[0] + 'px'; ptr.style.top = p[1] + 'px'; }", [at[0] + (x - at[0]) * k, at[1] + (y - at[1]) * k])
        grab(page, 0.07)


def press(page, sel, then=1.2):
    page.locator(sel).scroll_into_view_if_needed()
    b = page.locator(sel).bounding_box()
    point(page, b['x'] + b['width'] / 2, b['y'] + b['height'] / 2)
    page.evaluate("ptr.className = 'down'"); grab(page, 0.25)
    page.click(sel)
    page.evaluate("ptr.className = ''"); grab(page, then)


def slide(page, sel, to, then=1.2):
    page.locator(sel).scroll_into_view_if_needed()
    lo, hi, v0 = [float(page.eval_on_selector(sel, 'e => e.' + k)) for k in ('min', 'max', 'value')]
    b = page.locator(sel).bounding_box()
    x = lambda v: b['x'] + 11 + (b['width'] - 22) * (v - lo) / (hi - lo)
    point(page, x(v0), b['y'] + 17)
    page.evaluate("ptr.className = 'down'")
    for i in range(1, 9):
        v = v0 + (to - v0) * i / 8
        page.eval_on_selector(sel, "(el, v) => { el.value = v; el.dispatchEvent(new Event('input')); }", v)
        page.evaluate("x => { ptr.style.left = x + 'px'; }", x(v))
        grab(page, 0.09)
    page.evaluate("ptr.className = ''"); grab(page, then)


def open_page(b, m):
    srv = make_server(m)
    page = b.new_page(viewport={'width': 1120, 'height': 1070})
    page.add_init_script(time_warp_script(m.K))
    page.goto('http://127.0.0.1:%d/' % srv.server_address[1])
    page.wait_for_function("document.getElementById('sw-x-limit-value').textContent.indexOf('mm') > 0")
    page.evaluate(STAGE)
    return srv, page


def until(cond, sec=20):
    end = time.time() + sec
    while time.time() < end and not cond():
        time.sleep(0.02)


with sync_playwright() as pw:
    try:
        b = pw.chromium.launch()
    except Exception:
        b = pw.chromium.launch(channel='chrome')
    m = Machine(K=6)
    srv, page = open_page(b, m)
    say(page, 'Machine Warmup: warms up the spindle and the axes before a job', 2.4)
    say(page, 'Set how long the warmup takes', 1.0); slide(page, '#sw-duration', 1)
    say(page, 'The spindle ramps from a start to an end speed', 1.0); slide(page, '#sw-max-rpm', 16000)
    say(page, 'Travel and limits are read from your firmware', 1.0); slide(page, '#sw-x-distance', 600)
    say(page, 'The feed ramps up too', 1.0); slide(page, '#sw-feed-end', 5000)
    say(page, 'Optional: Z plunges at every corner', 1.0); press(page, '#sw-enable-z-motion', 0.8); slide(page, '#sw-z-distance', 40)
    say(page, 'One button starts it', 0.8); press(page, '#sw-start-btn', 0.4)
    page.evaluate("ptr.style.display = 'none'")
    say(page, 'It homes first, then moves to the center', 1.2)
    until(lambda: m.spindle > 0)
    page.evaluate("document.getElementById('cap').textContent = 'A live view shows speed, feed and the tool on its path'")
    n = 0
    while n < 400 and not page.is_visible('#sw-complete-overlay'):
        grab(page, 0.2); time.sleep(0.12); n += 1
    say(page, 'Back at the center, with a summary', 3.2)
    page.close(); srv.shutdown()

    m = Machine(K=6)
    srv, page = open_page(b, m)
    page.uncheck('#sw-enable-motion')
    page.click('#sw-start-btn'); until(lambda: m.spindle > 0); time.sleep(0.5)
    say(page, 'Stop at any time', 1.6)
    m.refuse = {'M5': 'send timed out'}
    press(page, '#sw-stop-btn', 0.3); until(lambda: page.is_visible('#sw-spindle-warn'))
    say(page, 'If the spindle does not confirm its stop, you are warned', 3.2)
    m.refuse = {}; until(lambda: not page.is_visible('#sw-spindle-warn'))
    say(page, 'It keeps trying until the spindle is off', 2.2)
    say(page, 'If the window disappears, ncSender stops the spindle itself', 2.8)
    page.close(); srv.shutdown()

    m = Machine(K=1)
    m.update_info = {'hasUpdate': True, 'currentVersion': '0.5.0', 'latestVersion': '0.5.1', 'releaseNotes': "### Improvements\n- **Example**: what is new in that version is listed here."}
    srv, page = open_page(b, m)
    until(lambda: page.is_visible('#sw-upd'))
    say(page, 'New versions are installed from the window', 1.4)
    press(page, '#sw-upd-notes', 1.8); press(page, '#sw-upd-go', 0.6)
    until(lambda: 'Updated to' in page.inner_text('#sw-upd-text')); grab(page, 2.6)
    b.close(); srv.shutdown()

ffmpeg = shutil.which('ffmpeg')
if not ffmpeg:
    import imageio_ffmpeg
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
(tmp / 'list.txt').write_text(''.join("file '%s'\nduration %.3f\n" % f for f in frames) + "file '%s'\n" % frames[-1][0])
vf = 'fps=10,mpdecimate=hi=1:lo=1:frac=1,scale=700:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=64:stats_mode=diff[p];[b][p]paletteuse=dither=none:diff_mode=rectangle'
subprocess.run([ffmpeg, '-y', '-loglevel', 'error', '-f', 'concat', '-safe', '0', '-i', str(tmp / 'list.txt'),
                '-vf', vf, '-fps_mode', 'vfr', '-loop', '0', str(OUT)], check=True)
print(len(frames), 'frames,', round(sum(f[1] for f in frames)), 's ->', OUT.name, round(OUT.stat().st_size / 1e6, 2), 'MB')
shutil.rmtree(tmp)
