#!/usr/bin/env python3
"""QA self-test on synthetic data (no project, no assets): python3 qa/tests/test_smoke.py   (exit 0 = OK)"""
import json, os, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import synth

d = tempfile.mkdtemp(prefix='playthru_qa_')
clean = synth.make(os.path.join(d, 'clean.pose.json')); glitch = synth.make(os.path.join(d, 'pop.pose.json'), pop_at=12.0)
run = os.path.join(HERE, '..', 'run.py')
for p in (clean, glitch):
    subprocess.run([sys.executable, run, p, '--out', p[:-10]], check=True)
A = json.load(open(clean[:-10] + '.json'))['characters']['char_a']; B = json.load(open(glitch[:-10] + '.json'))['characters']['char_a']
ok = True
def chk(cond, msg):
    global ok; print(('ok   ' if cond else 'FAIL ') + msg); ok &= bool(cond)
chk(not A['a_integrity']['missing_required'] and A['a_integrity']['nan_samples'] == 0, 'clean: all required joints, no NaN')
chk(A['d_pops']['n_events'] == 0, f"clean: no pops ({A['d_pops']['n_events']})")
chk(B['d_pops']['n_events'] >= 1 and abs(B['d_pops']['worst']['t'] - 12.0) < 0.02 and B['d_pops']['worst']['joint'] == 'LeftHand', 'glitch: LeftHand pop found at 12.0 s')
chk(B['d_pops']['status'] == 'FAIL', 'glitch: pops FAIL')
r = subprocess.run([sys.executable, run, '--compare', clean[:-10] + '.json', glitch[:-10] + '.json', '--out', os.path.join(d, 'cmp')])
chk(r.returncode == 0 and os.path.exists(os.path.join(d, 'cmp.md')), 'compare table written')
r = subprocess.run([sys.executable, run, '--gate', glitch[:-10] + '.json'], capture_output=True, text=True)
chk(r.returncode == 1 and 'char_a.d_pops' in r.stdout, 'gate fails on the glitch')
import shutil; shutil.rmtree(d, ignore_errors=True); sys.exit(0 if ok else 1)
