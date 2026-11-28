#!/usr/bin/env python3
"""bake.py: bake a project's animation clips (data-driven replacement of per-project bake shell scripts).

usage: python3 motion/bake.py PROJECT/motion_bakes.json [--only CLIP[,CLIP]] [--render]
motion_bakes.json (paths relative to the file):
  {"out_dir": "anim", "fps": 60,
   "bakes": [{"clip": "char_a_walk", "char": "chars/char_a.glb", "take": "takes/walk.json",
              "timemap": "takes/walk_tm.json",            (optional: also bake <clip>_song in song time)
              "timemap_config": "takes/walk_tm_cfg.json",  (optional: run timemap.py --config first)
              "align": "travel"|"none", "jump": false, "reach": 0.995, "ground": null,
              "render_song_times": [12.0, 12.5]}]}          (optional: contact frames at these song times, with --render)
Per bake: OUT/<clip>.glb (take time) and, with a timemap, OUT/<clip>_song.glb (t=0 <-> song_range[0]) + .report.json each.
Blender: env PLAYTHRU_BLENDER, else `blender` on PATH.
"""
import argparse, json, os, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('bakes'); ap.add_argument('--only'); ap.add_argument('--render', action='store_true'); a = ap.parse_args()
    B = json.load(open(a.bakes)); base = os.path.dirname(os.path.abspath(a.bakes))
    R = lambda p: p if p is None or os.path.isabs(p) else os.path.join(base, p)
    out = R(B.get('out_dir', 'anim')); os.makedirs(out, exist_ok=True); fps = B.get('fps', 60)
    bl = os.environ.get('PLAYTHRU_BLENDER') or shutil.which('blender')
    if not bl: sys.exit('Blender not found: set PLAYTHRU_BLENDER or put blender on PATH')
    only = set(a.only.split(',')) if a.only else None
    for b in B['bakes']:
        if only and b['clip'] not in only: continue
        if not os.path.exists(R(b['char'])): print('skip', b['clip'], ': no character', b['char']); continue
        common = ['--char', R(b['char']), '--take', R(b['take']), '--align', b.get('align', 'travel'), '--reach', str(b.get('reach', 0.995))]
        if b.get('ground') is not None: common += ['--ground', str(b['ground'])]
        if b.get('jump'): common += ['--jump']
        def run(extra):
            cmd = [bl, '-b', '--factory-startup', '--python', os.path.join(HERE, 'retarget.py'), '--', *common, *extra]
            r = subprocess.run(cmd, capture_output=True, text=True)
            for l in r.stdout.splitlines():
                if l.startswith(('RETARGET', 'RENDERED')) or 'Error' in l or 'Traceback' in l: print(l[:300])
            if r.returncode: sys.exit(f'retarget failed for {b["clip"]}: {r.stderr[-2000:]}')
        run(['--clip', b['clip'], '--out', os.path.join(out, b['clip'] + '.glb')])
        if b.get('timemap_config'):
            subprocess.run([sys.executable, os.path.join(HERE, 'timemap.py'), '--config', R(b['timemap_config'])], check=True)
        if b.get('timemap'):
            extra = ['--clip', b['clip'] + '_song', '--timemap', R(b['timemap']), '--song', '--fps', str(fps),
                     '--out', os.path.join(out, b['clip'] + '_song.glb')]
            if a.render and b.get('render_song_times'):
                s0 = json.load(open(R(b['timemap'])))['song_range'][0]
                extra += ['--render', os.path.join(out, 'sheets', b['clip']), '--frames', ','.join(str(round((t - s0) * fps)) for t in b['render_song_times'])]
            run(extra)


if __name__ == '__main__':
    main()
