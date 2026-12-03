#!/usr/bin/env python3
"""take_layer.py: layer part of one take (e.g. a keyed upper-body action dumped from another engine) over a base take (e.g. a
canonical locomotion sequence), by song time, with eased in/out windows. Joint rotations of the layered joints are carried over
RELATIVE to a reference joint (default Spine1), so the action rides on the base body's pelvis / lower spine (the legs, root and
contacts stay the base's). The two takes may use different rest poses (each take's Q is relative to its own `rest`): rotations are
rest-corrected per bone so bone directions carry over. Both takes need `t0` (song time of frame 0).

usage: take_layer.py --base B.json --over O.json --out T.json --window A B [--window C D ...] [--blend 0.15]
                     [--joints upper|arms|J1,J2,...] [--ref Spine1] [--weight 1.0] [--fk]
"""
import sys, json, argparse, numpy as np
SETS = {'upper': ['Spine2', 'Spine3', 'Neck', 'L_Collar', 'R_Collar', 'Head', 'L_Shoulder', 'R_Shoulder', 'L_Elbow', 'R_Elbow', 'L_Wrist', 'R_Wrist'],
        'arms': ['L_Collar', 'R_Collar', 'L_Shoulder', 'R_Shoulder', 'L_Elbow', 'R_Elbow', 'L_Wrist', 'R_Wrist']}


def qmul(a, b):
    x1, y1, z1, w1 = np.moveaxis(a, -1, 0); x2, y2, z2, w2 = np.moveaxis(b, -1, 0)
    return np.stack([w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2, w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2, w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
                     w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2], -1)


def qinv(q): return q * np.array([-1, -1, -1, 1.0])


def qrot(q, v):
    u = q[..., :3]; w = q[..., 3:]; t = 2 * np.cross(u, v); return v + w * t + np.cross(u, t)


def swing(a, b):   # unit quaternion (xyzw) of the minimal rotation taking direction a onto b
    a = a / np.linalg.norm(a); b = b / np.linalg.norm(b); c = np.cross(a, b); w = 1 + np.dot(a, b)
    if w < 1e-6: ax = np.cross(a, [1, 0, 0]) if abs(a[0]) < 0.9 else np.cross(a, [0, 1, 0]); return np.r_[ax / np.linalg.norm(ax), 0.0]
    q = np.r_[c, w]; return q / np.linalg.norm(q)


def rest_fix(names, par, rest_base, rest_over):
    """per joint: S_j with S_j * (base rest bone dir) = (over rest bone dir). Takes may use different rest poses (identity = each
    take's own rest), so a rotation is carried as Q_over . S (bone direction preserved). Bone = joint -> its main child."""
    kids = {}
    for j, p in enumerate(par):
        if p >= 0: kids.setdefault(p, []).append(j)
    pref = {names.index(n): names.index(c) for n, c in (('Spine3', 'Neck'), ('Pelvis', 'Spine1')) if n in names and c in names}
    S = {}
    for j in range(len(names)):
        c = pref.get(j, kids[j][0] if j in kids else None)
        if c is None: continue
        S[j] = swing(np.subtract(rest_base[c], rest_base[j]), np.subtract(rest_over[c], rest_over[j]))
    for j in range(len(names)):   # leaves (wrists, head, feet): their parent's
        if j not in S: S[j] = S.get(par[j], np.array([0, 0, 0, 1.0]))
    return S


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--base', required=True); ap.add_argument('--over', required=True); ap.add_argument('--out', required=True)
    ap.add_argument('--window', type=float, nargs=2, action='append', required=True); ap.add_argument('--blend', type=float, default=0.15)
    ap.add_argument('--joints', default='upper'); ap.add_argument('--ref', default='Spine1')
    ap.add_argument('--weight', type=float, default=1.0, help='peak layer weight (e.g. 0.5 = half of the action, e.g. a torso twist)')
    ap.add_argument('--fk', action='store_true', help='rebuild the layered joints\' positions by forward kinematics from the BASE rest '
                    '(bone lengths of the base body; Q is what retarget uses, so P then agrees with what the character will show)'); a = ap.parse_args()
    Bt = json.load(open(a.base)); Ot = json.load(open(a.over)); names = Bt['names']
    js = SETS.get(a.joints, a.joints.split(',')); ji = [names.index(j) for j in js]; r = names.index(a.ref)
    P = np.array(Bt['P']); Q = np.array(Bt['Q']); n = len(P); t = Bt['t0'] + np.arange(n) / Bt['fps']
    OP = np.array(Ot['P']); OQ = np.array(Ot['Q']); to = Ot['t0'] + np.arange(len(OP)) / Ot['fps']
    w = np.zeros(n)
    for w0, w1 in a.window:
        x = np.minimum(np.clip((t - w0) / a.blend + 1, 0, 1), np.clip((w1 - t) / a.blend + 1, 0, 1)); w = np.maximum(w, x * x * (3 - 2 * x))
    w[(t < to[0]) | (t > to[-1])] = 0; w *= a.weight
    par = Bt['parents']; S = rest_fix(names, par, np.array(Bt['rest']), np.array(Ot['rest']))
    for i in np.where(w > 0)[0]:
        k = np.clip(np.searchsorted(to, t[i]), 1, len(to) - 1); u = (t[i] - to[k - 1]) / (to[k] - to[k - 1])
        oq = OQ[k - 1] * (1 - u) + OQ[k] * u * np.where(np.sum(OQ[k - 1] * OQ[k], -1, keepdims=True) < 0, -1, 1); oq /= np.linalg.norm(oq, axis=-1, keepdims=True)
        op = OP[k - 1] * (1 - u) + OP[k] * u
        D = qmul(Q[i, r], qinv(qmul(oq[r], S[r])))   # over -> base body frame at the reference joint (rest-corrected)
        for j in ji:
            qn = qmul(D, qmul(oq[j], S[j])); qb = Q[i, j]
            if np.dot(qn, qb) < 0: qn = -qn
            q = qb * (1 - w[i]) + qn * w[i]; Q[i, j] = q / np.linalg.norm(q)
            pn = P[i, r] + qrot(D, op[j] - op[r]); P[i, j] = P[i, j] * (1 - w[i]) + pn * w[i]
    if a.fk:
        RS = np.array(Bt['rest'])
        def depth(j): return 0 if par[j] < 0 else 1 + depth(par[j])
        order = sorted(ji, key=depth)   # parents before children
        for i in np.where(w > 0)[0]:
            for j in order:
                pj = par[j]; P[i, j] = P[i, pj] + qrot(Q[i, pj], RS[j] - RS[pj])
    Bt['P'] = P.round(5).tolist(); Bt['Q'] = Q.round(6).tolist()
    Bt.setdefault('source', {})['layers'] = Bt.get('source', {}).get('layers', []) + [{'over': a.over, 'joints': js, 'ref': a.ref, 'windows': a.window, 'blend': a.blend}]
    json.dump(Bt, open(a.out, 'w')); print(f'layered {len(js)} joints over {int((w > 0).sum())} frames')


if __name__ == '__main__':
    main()
