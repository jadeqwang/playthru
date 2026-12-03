#!/usr/bin/env python3
"""take_gaze.py: aim a take's head at world targets over song-time windows (a look-at layer baked into the take).

People look at what they react to and where they are about to go; heads that simply follow the torso read as mannequins. This
rotates Spine3 / Neck / Head (shares of the turn, default 0.15 / 0.35 / 0.5) so the face points at the target, with yaw / pitch limits,
eased windows, and a short follow lag (the head trails a new target by ~0.1-0.2 s, eyes lead). Bodies and contacts are unchanged.
Head forward is derived from the take's own rest (hips' left axis), so it works for any rest convention.

usage: take_gaze.py --take T.json --out O.json --look FROM TO X Y Z [--look ...] [--blend 0.25] [--lag 0.12] [--pitch-offset DEG]
                    [--max-yaw 70] [--max-pitch 35] [--share 0.15 0.35 0.5]
  targets are in the TAKE's coordinates (metres, same frame as P); a later --look window overrides an earlier one where both apply.
"""
import json, argparse, numpy as np


def qmul(a, b):
    x1, y1, z1, w1 = np.moveaxis(a, -1, 0); x2, y2, z2, w2 = np.moveaxis(b, -1, 0)
    return np.stack([w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2, w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2, w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
                     w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2], -1)


def qrot(q, v):
    u = q[..., :3]; w = q[..., 3:]; t = 2 * np.cross(u, v); return v + w * t + np.cross(u, t)


def qaxis(ax, ang):
    ax = np.asarray(ax, float); ax = ax / np.linalg.norm(ax, axis=-1, keepdims=True); h = np.asarray(ang)[..., None] / 2
    return np.concatenate([ax * np.sin(h), np.cos(h)], -1)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--take', required=True); ap.add_argument('--out', required=True)
    ap.add_argument('--look', type=float, nargs=5, action='append', required=True); ap.add_argument('--blend', type=float, default=0.25)
    ap.add_argument('--lag', type=float, default=0.12); ap.add_argument('--max-yaw', type=float, default=70); ap.add_argument('--max-pitch', type=float, default=35)
    ap.add_argument('--share', type=float, nargs=3, default=[0.15, 0.35, 0.5])
    ap.add_argument('--pitch-offset', type=float, default=0.0, help='deg the target character adds to head pitch after retarget (e.g. a '
                    'rest_pitch calibration of Neck+Head): subtracted so the RETARGETED head ends on the target'); a = ap.parse_args()
    T = json.load(open(a.take)); N = T['names']; ix = {n: i for i, n in enumerate(N)}; P = np.array(T['P']); Q = np.array(T['Q'])
    fps = T['fps']; n = len(P); t = T['t0'] + np.arange(n) / fps; rest = np.array(T['rest'])
    hl = rest[ix['L_Hip']] - rest[ix['R_Hip']]; f_rest = np.array([-hl[2], 0.0, hl[0]]); f_rest /= np.linalg.norm(f_rest)
    H, Nk, S3 = ix['Head'], ix['Neck'], ix['Spine3']
    yaw_e = np.zeros(n); pit_e = np.zeros(n); w = np.zeros(n)
    for (t0, t1, x, y, z) in a.look:
        x_ = np.minimum(np.clip((t - t0) / a.blend + 1, 0, 1), np.clip((t1 - t) / a.blend + 1, 0, 1)); ww = x_ * x_ * (3 - 2 * x_)
        f = qrot(Q[:, H], np.tile(f_rest, (n, 1))); d = np.array([x, y, z])[None] - P[:, H]
        ye = np.arctan2(d[:, 0], d[:, 2]) - np.arctan2(f[:, 0], f[:, 2]); ye = (ye + np.pi) % (2 * np.pi) - np.pi
        pe = np.arctan2(d[:, 1], np.linalg.norm(d[:, [0, 2]], axis=1)) - np.arctan2(f[:, 1], np.linalg.norm(f[:, [0, 2]], axis=1)) - np.radians(a.pitch_offset)
        m = ww > 0
        yaw_e[m] = yaw_e[m] * (1 - ww[m]) + ye[m] * ww[m]; pit_e[m] = pit_e[m] * (1 - ww[m]) + pe[m] * ww[m]; w = np.maximum(w, ww)
    yaw_e = np.clip(yaw_e, -np.radians(a.max_yaw), np.radians(a.max_yaw)); pit_e = np.clip(pit_e, -np.radians(a.max_pitch), np.radians(a.max_pitch))
    if a.lag > 0:   # follow lag: first-order filter forward in time (critically damped would overshoot less; this is enough at 0.1 s)
        k = 1 - np.exp(-1 / (fps * a.lag))
        for arr in (yaw_e, pit_e):
            for i in range(1, n): arr[i] = arr[i - 1] + k * (arr[i] - arr[i - 1])
    cum = np.cumsum(a.share) / np.sum(a.share)
    for i in range(n):
        if abs(yaw_e[i]) < 1e-5 and abs(pit_e[i]) < 1e-5: continue
        f = qrot(Q[i, H], f_rest); right = np.cross([0, 1.0, 0], f); right[1] = 0
        right = right / max(np.linalg.norm(right), 1e-6)
        rots = [qmul(qaxis([0, 1.0, 0], yaw_e[i] * c), qaxis(right, -pit_e[i] * c)) for c in cum]
        p3 = P[i, S3].copy(); pn = P[i, Nk].copy(); ph = P[i, H].copy()
        Q[i, S3] = qmul(rots[0], Q[i, S3]); Q[i, Nk] = qmul(rots[1], Q[i, Nk]); Q[i, H] = qmul(rots[2], Q[i, H])
        pn2 = p3 + qrot(rots[0], pn - p3); P[i, Nk] = pn2; P[i, H] = pn2 + qrot(rots[1], ph - pn)
    T['P'] = P.round(5).tolist(); T['Q'] = (Q / np.linalg.norm(Q, axis=-1, keepdims=True)).round(6).tolist()
    T.setdefault('source', {})['gaze'] = {'look': a.look, 'share': a.share, 'lag': a.lag}
    json.dump(T, open(a.out, 'w'))
    print(f'gaze: {int((w > 0).sum())} frames, max yaw {np.degrees(np.abs(yaw_e).max()):.0f} deg, max pitch {np.degrees(np.abs(pit_e).max()):.0f} deg')


if __name__ == '__main__':
    main()
