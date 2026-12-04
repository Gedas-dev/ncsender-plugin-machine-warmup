"""Records docs/window.gif from the real window against the simulator.
Usage: python3 tests/e2e/record_gif.py  (needs ffmpeg)"""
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
frames = []


def grab(page, hold=0.0):
    p = tmp / ('f%04d.png' % len(frames))
    page.screenshot(path=str(p))
    frames.append([p, time.time(), hold])


def film(page, seconds, every=0.12):
    end = time.time() + seconds
    while time.time() < end:
        grab(page)
        time.sleep(every)


def slide(page, sel, to, steps=8):
    start = float(page.eval_on_selector(sel, 'e => e.value'))
    for i in range(1, steps + 1):
        v = start + (to - start) * i / steps
        page.eval_on_selector(sel, "(el, v) => { el.value = v; el.dispatchEvent(new Event('input')); }", v)
        grab(page)


with sync_playwright() as pw:
    m = Machine(K=8)
    srv = make_server(m)
    b = pw.chromium.launch()
    page = b.new_page(viewport={'width': 1120, 'height': 900})
    page.add_init_script(time_warp_script(8))
    page.goto('http://127.0.0.1:%d/' % srv.server_address[1])
    page.wait_for_function("document.getElementById('sw-x-limit-value').textContent.indexOf('mm') > 0")
    film(page, 1.6)
    slide(page, '#sw-duration', 1)
    slide(page, '#sw-feed-end', 5000)
    page.check('#sw-enable-z-motion'); film(page, 0.5)
    slide(page, '#sw-z-distance', 40, 4)
    film(page, 0.6)
    page.click('#sw-start-btn')
    end = time.time() + 30
    while time.time() < end and not page.is_visible('#sw-complete-overlay'):
        grab(page)
        time.sleep(0.1)
    grab(page, hold=3.0)
    b.close()
    srv.shutdown()

# Real timing between frames, capped so the GIF stays short.
lines = []
for i, (p, t, hold) in enumerate(frames):
    d = (frames[i + 1][1] - t) if i + 1 < len(frames) else 0.2
    d = min(max(d, 0.08), 0.4) + hold
    lines.append("file '%s'\nduration %.3f" % (p, d))
lines.append("file '%s'" % frames[-1][0])
(tmp / 'list.txt').write_text('\n'.join(lines))
vf = 'scale=760:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=96:stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle'
subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'concat', '-safe', '0', '-i', str(tmp / 'list.txt'),
                '-vf', vf, '-r', '10', '-loop', '0', str(OUT)], check=True)
print(len(frames), 'frames ->', OUT, round(OUT.stat().st_size / 1e6, 2), 'MB')
shutil.rmtree(tmp)
