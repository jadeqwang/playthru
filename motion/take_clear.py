#!/usr/bin/env python3
"""take_clear.py: keep a take's arms out of its own torso (self-collision clearance for layered / retargeted upper bodies).

An action layered from another skeleton (e.g. a keyed slash dumped from another engine) keeps its arm directions but lands on a body
with different shoulder width / chest depth, so the forearm can pass through the chest. This swings each upper arm about its shoulder
(minimal rotation, children carried) just enough that the elbow, the forearm middle and the wrist stay `--radius` away from the
torso axis (pelvis -> neck segment), then smooths the correction in time so it never pops. Legs, root and contacts are unchanged.

usage: take_clear.py --take T.json --out O.json [--radius 0.17] [--sigma 0.04] [--from A --to B]
"""
import json, argparse, numpy as np


def qmul(a, b):
    x1, y1, z1, w1 = np.moveaxis(a, -1, 0); x2, y2, z2, w2 = np.moveaxis(b, -1, 0)
    return np.stack([w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2, w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2, w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
                     w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2], -1)


def qrot(q, v):
    u = q[..., :3]; w = q[..., 3:]; t = 2 * np.cross(u, v); return v + w * t + np.cross(u, t)


def rotvec_q(v):
    a = np.linalg.norm(v, axis=-1, keepdims=True); ax = v / np.maximum(a, 1e-12)
    return np.concatenate([ax * np.sin(a / 2), np.cos(a / 2)], -1)


def closest_on_seg(p, a, b):
    ab = b - a; u = np.clip(np.sum((p - a) * ab, -1) / np.sum(ab * ab, -1), 0, 1); return a + u[..., None] * ab


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--take', required=True); ap.add_argument('--out', required=True); ap.add_argument('--radius', type=float, default=0.17)
    ap.add_argument('--sigma', type=float, default=0.04); ap.add_argument('--from', dest='t0', type=float, default=-1e9); ap.add_argument('--to', dest='t1', type=float, default=1e9)
    a = ap.parse_args(); T = json.load(open(a.take)); ix = {n: i for i, n in enumerate(T['names'])}; P = np.array(T['P']); Q = np.array(T['Q'])
    fps = T['fps']; n = len(P); t = T['t0'] + np.arange(n) / fps; m = (t >= a.t0) & (t <= a.t1); log = {}
    for s in 'LR':
        sh, el, wr = ix[s + '_Shoulder'], ix[s + '_Elbow'], ix[s + '_Wrist']
        corr = np.zeros((n, 3))
        for i in np.where(m)[0]:
            A, B = P[i, ix['Pelvis']], P[i, ix['Neck']]; S0 = P[i, sh]; worst = None
            for p in (P[i, el], (P[i, el] + P[i, wr]) / 2, P[i, wr]):
                c = closest_on_seg(p, A, B); d = p - c; dist = np.linalg.norm(d)
                if dist < a.radius and (worst is None or a.radius - dist > worst[0]): worst = (a.radius - dist, p, d / max(dist, 1e-6))
            if worst is None: continue
            pen, p, nrm = worst; r = p - S0; target = p + nrm * pen
            v0 = r / np.linalg.norm(r); v1 = (target - S0) / np.linalg.norm(target - S0); ax = np.cross(v0, v1)
            corr[i] = ax / max(np.linalg.norm(ax), 1e-12) * np.arcsin(np.clip(np.linalg.norm(ax), -1, 1))
        if a.sigma > 0 and corr.any():   # smooth in time; use the max envelope so smoothing never reduces a needed push
            k = int(3 * a.sigma * fps); g = np.exp(-0.5 * (np.arange(-k, k + 1) / (a.sigma * fps)) ** 2); g /= g.sum()
            mag = np.linalg.norm(corr, axis=1); env = np.array([mag[max(0, i - k):i + k + 1].max() for i in range(n)])
            sm = np.stack([np.convolve(corr[:, c], g, 'same') for c in range(3)], 1); smag = np.linalg.norm(sm, axis=1)
            corr = sm * (np.convolve(env, g, 'same') / np.maximum(smag, 1e-9))[:, None]; corr[smag < 1e-9] = 0
        dq = rotvec_q(corr); log[s] = round(float(np.degrees(np.linalg.norm(corr, axis=1).max())), 1)
        for i in np.where(np.linalg.norm(corr, axis=1) > 1e-6)[0]:
            S0 = P[i, sh]
            for j in (sh, el, wr):
                Q[i, j] = qmul(dq[i], Q[i, j])
                if j != sh: P[i, j] = S0 + qrot(dq[i], P[i, j] - S0)
    T['P'] = P.round(5).tolist(); T['Q'] = (Q / np.linalg.norm(Q, axis=-1, keepdims=True)).round(6).tolist()
    T.setdefault('source', {})['clear'] = {'radius': a.radius, 'max_swing_deg': log}
    json.dump(T, open(a.out, 'w')); print('clear: max upper-arm swing (deg)', log)


if __name__ == '__main__':
    main()
