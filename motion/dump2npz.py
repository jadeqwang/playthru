#!/usr/bin/env python3
"""dump2npz.py: pose dump in the qa pose format (bakeoff-pose-v1, see qa/; written by engine / Godot dumpers) -> one npz per character (joints + optional prop origin), for
gait analysis next to mocap npz files from bvh2npz.py / amc2npz.py.

usage: dump2npz.py POSE.json[.gz] OUTPREFIX [--prop-point g_origin]
Writes OUTPREFIX_<character>.npz: names, pos [T][J][3], t, fps (+ prop, prop_t if a prop owned by that character has the point).
Self-contained reader: inline arrays (null = NaN) or {"$npz": key} into the sidecar named by the top-level "npz" field.
"""
import argparse, gzip, json, os
import numpy as np


def load(path):
    op = gzip.open if path.endswith('.gz') else open
    with op(path, 'rt') as f: d = json.load(f)
    side = None
    if d.get('npz'):
        side = np.load(os.path.join(os.path.dirname(os.path.abspath(path)), d['npz']))
    def arr(v):
        if isinstance(v, dict) and '$npz' in v: return np.asarray(side[v['$npz']], float)
        return np.array(v, dtype=float)   # None -> nan
    return d, arr


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('pose'); ap.add_argument('outprefix'); ap.add_argument('--prop-point', default='g_origin')
    a = ap.parse_args()
    d, arr = load(a.pose)
    for k, c in d['characters'].items():
        t = arr(c['t']); ex = {}
        for pk, p in (d.get('props') or {}).items():
            if p.get('owner') == k and a.prop_point in p.get('points', {}).get('names', []):
                n = p['points']['names']; ex['prop'] = arr(p['points']['pos'])[:, n.index(a.prop_point)]; ex['prop_t'] = arr(p['t']); break
        np.savez(f'{a.outprefix}_{k}.npz', names=np.array(c['joints']), pos=arr(c['pos']), t=t, fps=1 / np.median(np.diff(t)), **ex)
        print(k, arr(c['pos']).shape)


if __name__ == '__main__':
    main()
