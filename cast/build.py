#!/usr/bin/env python3
"""build.py: run the cast pipeline for one or more character configs.

usage: python3 cast/build.py CHAR.json [CHAR2.json ...] [--steps prep,rig,verify,check] [--sheets DIR]
  prep   : blender prep.py   (source glb -> prep_blend: scale, centre, weld, decimate; landmark renders)
  rig    : blender rig.py    (prep_blend -> rigged out glb)
  verify : verify_glb.py     (structure: required bones, no neutral_bone, height)
  check  : blender check_pose.py + contact.py (test-pose contact sheet in --sheets, default <work_dir>/check)
Blender: env PLAYTHRU_BLENDER, else `blender` on PATH (tested with Blender 4.5).
"""
import argparse, os, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from charcfg import load  # noqa: E402


def blender():
    b = os.environ.get('PLAYTHRU_BLENDER') or shutil.which('blender')
    if not b: raise SystemExit('Blender not found: set PLAYTHRU_BLENDER or put blender on PATH')
    return b


def run(cmd):
    print('+', ' '.join(cmd), flush=True)
    r = subprocess.run(cmd)
    if r.returncode: raise SystemExit(f'step failed ({r.returncode}): {cmd[0]}')


def bl(script, *args):
    run([blender(), '-b', '--factory-startup', '--python', os.path.join(HERE, script), '--', *args])


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('configs', nargs='+')
    ap.add_argument('--steps', default='prep,rig,verify'); ap.add_argument('--sheets', default=None)
    a = ap.parse_args(); steps = a.steps.split(',')
    for c in a.configs:
        cfg = load(c)
        if 'prep' in steps: bl('prep.py', c)
        if 'rig' in steps: bl('rig.py', c)
        if 'verify' in steps: run([sys.executable, os.path.join(HERE, 'verify_glb.py'), cfg['out']])
        if 'check' in steps:
            d = a.sheets or os.path.join(cfg['work_dir'], 'check'); os.makedirs(d, exist_ok=True)
            bl('check_pose.py', cfg['out'], d, cfg['id'])
            run([sys.executable, os.path.join(HERE, 'contact.py'), os.path.join(d, cfg['id'] + '_contact.png'), d, cfg['id']])


if __name__ == '__main__':
    main()
