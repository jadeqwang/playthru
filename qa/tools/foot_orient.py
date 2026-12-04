#!/usr/bin/env python3
"""Foot orientation QA on mocap takes: yaw SPLAY of the feet vs the pelvis heading (the "butterfly stretch" turn-out) and high-frequency
foot orientation jitter (FLUTTER), on the SOURCE take and, with --char, on the same take RETARGETED onto a character (motion/retarget.py
solve, no Blender). Rejects takes over the thresholds in qa/thresholds.json "foot_orient" (see playthru_qa/footorient.py).

usage:
  python3 qa/tools/foot_orient.py TAKE.take.json[:t0:t1] ... [--char C.glb] [--json OUT.json] [--md OUT.md] [--profile planted|dance] [--retarget-args '{"noflat": true}']
    t0 / t1 are TAKE seconds (the take's t0-based clock); omit for the whole take.
exit code: 0 all PASS/WARN, 1 any FAIL (source or retargeted).
"""
import argparse, json, os, sys, types
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'qa')); sys.path.insert(0, os.path.join(ROOT, 'motion'))
from playthru_qa import footorient as fo


def thresholds():
    p = os.path.join(ROOT, 'qa', 'thresholds.json')
    try: return json.load(open(p)).get('foot_orient', {})
    except Exception: return {}


def q2m(q):
    q = np.asarray(q, float); x, y, z, w = q[..., 0], q[..., 1], q[..., 2], q[..., 3]
    return np.stack([np.stack([1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)], -1),
                     np.stack([2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)], -1),
                     np.stack([2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)], -1)], -2)


def source_joints(T):
    P = np.array(T['P'], float); Q = np.array(T['Q'], float); ix = {n: i for i, n in enumerate(T['names'])}
    J = {k: P[:, ix[k]] for k in ('L_Hip', 'R_Hip', 'L_Knee', 'R_Knee', 'L_Ankle', 'R_Ankle')}
    J['L_Toe'] = P[:, ix['L_Foot']]; J['R_Toe'] = P[:, ix['R_Foot']]
    R = {'L': q2m(Q[:, ix['L_Ankle']]), 'R': q2m(Q[:, ix['R_Ankle']])}
    return J, R, float(T.get('ground_m', np.nan))


def retarget_joints(take_path, char, extra):
    import retarget as rt
    C = rt.Char(char); T, P, Q, RS, CT = rt.load_take(take_path); fps = float(T['fps'])
    ground = min(C.pos(n)[1] for n in C.p0 if n.endswith(('Toe_End', 'ToeBase', 'Foot'))) - 0.02
    a = types.SimpleNamespace(calib=None, noflat=False, noik=False, reach=0.995, place='clip', world_ground=None)
    for k, v in (extra or {}).items(): setattr(a, k, v)
    Rw, ph, p, W, info, tmap = rt.solve(C, P, Q, RS, CT, fps, a, ground, 0.0, None)
    J = {'L_Hip': p['LeftUpLeg'], 'R_Hip': p['RightUpLeg'], 'L_Knee': p['LeftLeg'], 'R_Knee': p['RightLeg'], 'L_Ankle': p['LeftFoot'], 'R_Ankle': p['RightFoot'],
         'L_Toe': p.get('LeftToeBase', p['LeftFoot']), 'R_Toe': p.get('RightToeBase', p['RightFoot'])}
    R = {'L': Rw['LeftFoot'] @ C.R0['LeftFoot'].T[None], 'R': Rw['RightFoot'] @ C.R0['RightFoot'].T[None]}
    return J, R, ground


def run(spec, char=None, extra=None, th=None, profile='planted'):
    path, *win = spec.split(':'); T = json.load(open(path)); fps = float(T['fps']); t0 = float(T.get('t0', 0.0))
    F = len(T['P']); t = t0 + np.arange(F) / fps
    m = np.ones(F, bool)
    if len(win) == 2: m = (t >= float(win[0])) & (t <= float(win[1]))
    th = thresholds() if th is None else th
    J, R, g = source_joints(T)
    out = {'take': path, 'window': [float(t[m][0]), float(t[m][-1])], 'source': fo.check(J, fps, t, R, None, th, m, profile)}
    if char:
        J2, R2, g2 = retarget_joints(path, char, extra)
        out['retarget'] = fo.check(J2, fps, t, R2, None, th, m, profile); out['char'] = os.path.basename(char)
    order = {'PASS': 0, 'WARN': 1, 'FAIL': 2}
    out['verdict'] = max([out['source']['verdict']] + ([out['retarget']['verdict']] if char else []), key=lambda v: order.get(v, 0))
    return out


def row(lab, r):
    c = []
    for s in 'LR':
        f = r['feet'].get(s)
        if not f: c.append('-'); continue
        sp = '-' if f['splay_max_deg'] is None else f"{f['splay_max_deg']:.0f}"; tw = '-' if f['twist_deg'] is None else f"{f['twist_deg']:.0f}"
        bad = ','.join(k for k, v in f['verdict'].items() if v in ('WARN', 'FAIL'))
        c.append(f"{s}: splay {sp} swing {f['swing_deg']:.0f} flutter {f['flutter_deg']:.1f} (t {f['flutter_t']:.2f}) twist {tw}" + (f" [{bad}]" if bad else ''))
    return f"| {lab} | {' / '.join(c)} | {r['verdict']} |"


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('specs', nargs='+'); ap.add_argument('--char'); ap.add_argument('--json'); ap.add_argument('--md')
    ap.add_argument('--retarget-args', default=None); ap.add_argument('--profile', default='planted', choices=['planted', 'dance']); a = ap.parse_args()
    extra = json.loads(a.retarget_args) if a.retarget_args else None
    res = [run(s, a.char, extra, None, a.profile) for s in a.specs]
    lines = ['| take (window) | per foot (deg): splay vs pelvis, outward swing in 0.5 s, flutter (3rd-largest kink in 0.34 s), knee-foot twist | verdict |', '|---|---|---|']
    for r in res:
        nm = os.path.basename(r['take']).replace('.take.json', '') + f" {r['window'][0]:.2f}-{r['window'][1]:.2f}"
        lines.append(row(nm + ' SOURCE', r['source']))
        if 'retarget' in r: lines.append(row(nm + ' RETARGET', r['retarget']))
    print('\n'.join(lines))
    if a.json: json.dump(res, open(a.json, 'w'), indent=1)
    if a.md: open(a.md, 'w').write('\n'.join(lines) + '\n')
    sys.exit(1 if any(r['verdict'] == 'FAIL' for r in res) else 0)


if __name__ == '__main__':
    main()
