#!/usr/bin/env python3
"""review self-test: two generated test-pattern clips (ffmpeg testsrc, temp dir, nothing committed) -> new page, add-version,
blind page, static check; --browser also runs lib/pagecheck.mjs (needs node + puppeteer-core, see review/README.md)."""
import json, os, shutil, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); R = os.path.join(HERE, '..', 'review.py')
d = tempfile.mkdtemp(prefix='playthru_review_'); clips = []
for i, pat in enumerate(('testsrc', 'smptebars')):
    p = os.path.join(d, f'clip{i}.mp4'); clips.append(p)
    subprocess.run(['ffmpeg', '-loglevel', 'error', '-y', '-f', 'lavfi', '-i', f'{pat}=size=320x180:rate=30:duration=2', '-pix_fmt', 'yuv420p', p], check=True)
run = lambda *a: subprocess.run([sys.executable, R, *a], check=True)
page = os.path.join(d, 'page'); blind = os.path.join(d, 'blind')
run('new', page, '--title', 'self-test', '--group', 'main:clips', f'a={clips[0]}:A')
run('add-version', page, '--group', 'main', f'b={clips[1]}:B', '--default', '--note', 'second clip')
S = json.load(open(os.path.join(page, 'review.json')))
ok = S['version'].endswith('b') and [v['id'] for v in S['groups'][0]['variants']] == ['a', 'b'] and S['groups'][0]['variants'][1]['default']
ok &= sorted(os.listdir(os.path.join(page, 'media'))) == sorted(f"main_{k}_{S['version']}.mp4" for k in 'ab')   # old-version media dropped
run('new', blind, '--title', 'blind', '--blind', f'x={clips[0]}', f'y={clips[1]}')
ok &= 'BLIND=true' in open(os.path.join(blind, 'index.html')).read()
args = ['check', page] + (['--browser'] if '--browser' in sys.argv else [])
ok &= subprocess.run([sys.executable, R, *args]).returncode == 0
if '--browser' in sys.argv: ok &= subprocess.run([sys.executable, R, 'check', blind, '--browser']).returncode == 0
shutil.rmtree(d, ignore_errors=True); print('OK' if ok else 'FAILED'); sys.exit(0 if ok else 1)
