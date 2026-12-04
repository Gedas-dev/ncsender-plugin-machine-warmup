"""Records docs/update.gif: the update banner, What's new, Update now, done.
Usage: python3 tests/e2e/record_update_gif.py  (needs ffmpeg)"""
import shutil, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from playwright.sync_api import sync_playwright  # noqa: E402
from sim import Machine, make_server  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'docs' / 'update.gif'
tmp = Path(tempfile.mkdtemp())
frames = []


def grab(page, hold=0.0):
    p = tmp / ('f%04d.png' % len(frames))
    page.screenshot(path=str(p), clip={'x': 170, 'y': 60, 'width': 940, 'height': 330})
    frames.append((p, 0.25 + hold))


with sync_playwright() as pw:
    m = Machine(K=1)
    m.update_info = {'hasUpdate': True, 'currentVersion': '0.4.0', 'latestVersion': '0.4.1',
                     'releaseNotes': (ROOT / 'latest_release.md').read_text()}
    srv = make_server(m)
    b = pw.chromium.launch()
    page = b.new_page(viewport={'width': 1280, 'height': 900})
    page.goto('http://127.0.0.1:%d/' % srv.server_address[1])
    grab(page, 0.5)
    page.wait_for_selector('#sw-upd', state='visible')
    grab(page, 1.8)
    page.click('#sw-upd-notes'); grab(page, 3.0)
    page.click('#sw-upd-notes'); grab(page, 0.6)
    page.click('#sw-upd-go'); grab(page, 0.8)
    page.wait_for_function("document.getElementById('sw-upd-text').textContent.indexOf('Updated to') === 0")
    grab(page, 3.0)
    b.close(); srv.shutdown()

lines = ["file '%s'\nduration %.2f" % (p, d) for p, d in frames] + ["file '%s'" % frames[-1][0]]
(tmp / 'list.txt').write_text('\n'.join(lines))
vf = 'scale=760:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=96[p];[b][p]paletteuse=dither=bayer:bayer_scale=4'
subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'concat', '-safe', '0', '-i', str(tmp / 'list.txt'),
                '-vf', vf, '-r', '10', '-loop', '0', str(OUT)], check=True)
print(len(frames), 'frames ->', OUT, round(OUT.stat().st_size / 1e6, 2), 'MB')
shutil.rmtree(tmp)
