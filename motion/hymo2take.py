#!/usr/bin/env python3
"""hymo2take.py: HY-Motion text-to-motion output (e.g. via fal-ai/hunyuan-motion, output_format "dict") -> playthru-take-v1
(SMPL-22 world P + global Q xyzw, identity = SMPL T-pose), for retarget.py.

    python3 -I hymo2take.py motion_json.json out_take.json --rest REST22.json [--fps 30] [--sigma 0.8]

rot6d (22 local rotations) is decoded (both 6D conventions tried; the one whose FK matches keypoints3d is kept), FK on the fixed
SMPL-H rest skeleton + transl. HY space: y up. --rest: JSON [22][3] rest joint positions (m) of the SMPL-H skeleton HY-Motion uses
(measure it once from one of HY-Motion's own exported glbs; not shipped here). Contacts: low + slow feet.
Licence of generated motion: per the model's licence and the provider's output terms (recorded in the take's source.licence).
"""
import sys, json, argparse
from pathlib import Path
import numpy as np

PAR = [-1, 0, 0, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 9, 9, 12, 13, 14, 16, 17, 18, 19]
NAMES = ['Pelvis', 'L_Hip', 'R_Hip', 'Spine1', 'L_Knee', 'R_Knee', 'Spine2', 'L_Ankle', 'R_Ankle', 'Spine3', 'L_Foot', 'R_Foot', 'Neck',
         'L_Collar', 'R_Collar', 'Head', 'L_Shoulder', 'R_Shoulder', 'L_Elbow', 'R_Elbow', 'L_Wrist', 'R_Wrist']


def r6(x, cols):
    a, b = (x[..., 0:3], x[..., 3:6]) if cols else (x[..., 0::2], x[..., 1::2])
    a = a / np.linalg.norm(a, axis=-1, keepdims=True); b = b - np.sum(a * b, -1, keepdims=True) * a; b /= np.linalg.norm(b, axis=-1, keepdims=True)
    c = np.cross(a, b); return np.stack([a, b, c], -1)   # columns


def m2q(M):
    from scipy.spatial.transform import Rotation as R
    return R.from_matrix(M.reshape(-1, 3, 3)).as_quat().reshape(M.shape[:-2] + (4,))


def fk(Rl, tr, rest):
    L = len(Rl); P = np.zeros((L, 22, 3)); G = np.zeros((L, 22, 3, 3))
    for j in range(22):
        if PAR[j] < 0: G[:, j] = Rl[:, j]; P[:, j] = tr + rest[0]
        else: G[:, j] = G[:, PAR[j]] @ Rl[:, j]; P[:, j] = P[:, PAR[j]] + np.einsum('fij,j->fi', G[:, PAR[j]], rest[j] - rest[PAR[j]])
    return P, G


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('src'); ap.add_argument('out'); ap.add_argument('--fps', type=float, default=30.0)
    ap.add_argument('--sigma', type=float, default=0.8); ap.add_argument('--rest', required=True)
    ap.add_argument('--licence', default='HY-Motion 1.0 output (Tencent Hunyuan community licence; provider output terms) - verify for your use'); a = ap.parse_args()
    d = json.load(open(a.src)); rest = np.array(json.load(open(a.rest)), float)
    x6 = np.array(d['rot6d'], float)[0]; tr = np.array(d['transl'], float)[0]; kp = np.array(d['keypoints3d'], float)[0][:, :22]
    if a.sigma > 0:
        from scipy.ndimage import gaussian_filter1d
        x6 = gaussian_filter1d(x6, a.sigma, axis=0, mode='nearest'); tr = gaussian_filter1d(tr, a.sigma, axis=0, mode='nearest')
    best = None
    for cols in (True, False):
        for transpose in (False, True):
            Rl = r6(x6, cols); Rl = np.swapaxes(Rl, -1, -2) if transpose else Rl
            P, G = fk(Rl, tr, rest)   # keypoints3d = root-rotated pose WITHOUT transl: compare pelvis-relative
            err = np.linalg.norm((P - P[:, :1]) - (kp - kp[:, :1]), axis=-1).mean()
            if best is None or err < best[0]: best = (err, cols, transpose, P, G)
    err, cols, transpose, P, G = best
    print(f'rot6d cols={cols} transpose={transpose}: FK vs keypoints3d mean err {err * 100:.2f} cm', file=sys.stderr)
    if err > 0.03: raise SystemExit('FK does not match keypoints3d (check rest skeleton / convention)')
    P[:, :, 1] -= np.percentile(np.minimum(np.minimum(P[:, 7, 1] - 0.08, P[:, 8, 1] - 0.08), np.minimum(P[:, 10, 1] - 0.03, P[:, 11, 1] - 0.03)), 5)
    cont = {}
    for sd, (ia, ib) in {'L': (7, 10), 'R': (8, 11)}.items():
        m = (P[:, ia] + P[:, ib]) / 2; v = np.zeros(len(P)); v[1:-1] = np.linalg.norm((m[2:] - m[:-2])[:, [0, 2]], axis=1) * a.fps / 2; v[0], v[-1] = v[1], v[-2]
        h = np.minimum(P[:, ia, 1] - 0.08, P[:, ib, 1] - 0.03); cont[sd] = {'flag': ((h < 0.05) & (v < 0.75)).astype(int).tolist()}
    js = {'format': 'playthru-take-v1', 'fps': a.fps, 'names': NAMES, 'parents': PAR, 'rest': rest.round(4).tolist(), 'L': int(len(P)), 'P': P.round(5).tolist(),
          'Q': m2q(G).round(6).tolist(), 'contact': cont,
          'source': {'kind': 'hy-motion', 'file': Path(a.src).name, 'text': d.get('text'), 'fk_err_cm': round(err * 100, 2),
                     'licence': a.licence}}
    json.dump(js, open(a.out, 'w')); print(f'{a.out}: L {len(P)} fps {a.fps}  travel {np.linalg.norm(P[-1, 0, [0, 2]] - P[0, 0, [0, 2]]):.2f} m', file=sys.stderr)


if __name__ == '__main__':
    main()
