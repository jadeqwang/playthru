#!/usr/bin/env python3
"""Synthetic test take (playthru-take-v1): a procedural sinusoid walk on an approximate SMPL-22 rest skeleton (no mocap data), plus a
synthetic beat grid. For smoke tests of timemap.py / retarget.py only; it is not meant to look good.

usage: python3 motion/tests/make_synthetic_take.py OUT_TAKE.json OUT_BEATS.json [--secs 4] [--fps 24] [--bpm 120] [--cadence 100]
"""
import argparse, json, math
import numpy as np

NAMES = ['Pelvis', 'L_Hip', 'R_Hip', 'Spine1', 'L_Knee', 'R_Knee', 'Spine2', 'L_Ankle', 'R_Ankle', 'Spine3', 'L_Foot', 'R_Foot', 'Neck',
         'L_Collar', 'R_Collar', 'Head', 'L_Shoulder', 'R_Shoulder', 'L_Elbow', 'R_Elbow', 'L_Wrist', 'R_Wrist']
PAR = [-1, 0, 0, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 9, 9, 12, 13, 14, 16, 17, 18, 19]
REST = {'Pelvis': (0, 0.93, 0), 'L_Hip': (0.07, 0.84, 0), 'Spine1': (0, 1.03, 0), 'L_Knee': (0.08, 0.47, 0), 'Spine2': (0, 1.16, 0),
        'L_Ankle': (0.08, 0.08, -0.02), 'Spine3': (0, 1.22, 0), 'L_Foot': (0.09, 0.02, 0.11), 'Neck': (0, 1.44, 0), 'L_Collar': (0.07, 1.36, 0),
        'Head': (0, 1.52, 0.02), 'L_Shoulder': (0.18, 1.39, 0), 'L_Elbow': (0.44, 1.39, 0), 'L_Wrist': (0.70, 1.39, 0)}


def rest():
    R = np.zeros((22, 3))
    for i, n in enumerate(NAMES):
        if n in REST: R[i] = REST[n]
        else: x, y, z = REST['L_' + n[2:]]; R[i] = (-x, y, z)
    return R


def rx(a): c, s = math.cos(a), math.sin(a); return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])
def rz(a): c, s = math.cos(a), math.sin(a); return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


def m2q(M):
    tr = M[0, 0] + M[1, 1] + M[2, 2]
    if tr > 0: s = math.sqrt(tr + 1) * 2; q = [(M[2, 1] - M[1, 2]) / s, (M[0, 2] - M[2, 0]) / s, (M[1, 0] - M[0, 1]) / s, 0.25 * s]
    elif M[0, 0] > M[1, 1] and M[0, 0] > M[2, 2]: s = math.sqrt(1 + M[0, 0] - M[1, 1] - M[2, 2]) * 2; q = [0.25 * s, (M[0, 1] + M[1, 0]) / s, (M[0, 2] + M[2, 0]) / s, (M[2, 1] - M[1, 2]) / s]
    elif M[1, 1] > M[2, 2]: s = math.sqrt(1 + M[1, 1] - M[0, 0] - M[2, 2]) * 2; q = [(M[0, 1] + M[1, 0]) / s, 0.25 * s, (M[1, 2] + M[2, 1]) / s, (M[0, 2] - M[2, 0]) / s]
    else: s = math.sqrt(1 + M[2, 2] - M[0, 0] - M[1, 1]) * 2; q = [(M[0, 2] + M[2, 0]) / s, (M[1, 2] + M[2, 1]) / s, 0.25 * s, (M[1, 0] - M[0, 1]) / s]
    q = np.array(q); return q / np.linalg.norm(q)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('take'); ap.add_argument('beats'); ap.add_argument('--secs', type=float, default=4.0)
    ap.add_argument('--fps', type=float, default=24.0); ap.add_argument('--bpm', type=float, default=120.0); ap.add_argument('--cadence', type=float, default=100.0)
    a = ap.parse_args()
    RS = rest(); F = int(a.secs * a.fps) + 1; w = math.pi * a.cadence / 60.0   # one stride = 2 steps
    P = np.zeros((F, 22, 3)); Q = np.zeros((F, 22, 4)); cL = []; cR = []
    for f in range(F):
        t = f / a.fps; ph = w * t; L = {}
        L[0] = np.eye(3)
        for s, sg in (('L', 1), ('R', -1)):
            hip = 0.35 * math.sin(ph + (0 if s == 'L' else math.pi))
            knee = 0.25 * (1 + math.cos(ph + (0 if s == 'L' else math.pi) - 0.6))
            L[NAMES.index(s + '_Hip')] = rx(-hip); L[NAMES.index(s + '_Knee')] = rx(knee)
            L[NAMES.index(s + '_Shoulder')] = rz(-sg * math.radians(75)) @ rx(0.25 * math.sin(ph + (math.pi if s == 'L' else 0)))
            # stance while the hip angle decreases (foot moving back relative to the pelvis)
            (cL if s == 'L' else cR).append(int(math.cos(ph + (0 if s == 'L' else math.pi)) < 0.15))
        G = np.zeros((22, 3, 3)); pos = np.zeros((22, 3))
        for j in range(22):
            Lj = L.get(j, np.eye(3))
            if PAR[j] < 0: G[j] = Lj; pos[j] = RS[0] + np.array([0, 0.02 * math.cos(2 * ph), 1.1 * t])
            else: G[j] = G[PAR[j]] @ Lj; pos[j] = pos[PAR[j]] + G[PAR[j]] @ (RS[j] - RS[PAR[j]])
        P[f] = pos; Q[f] = [m2q(g) for g in G]
    P[:, :, 1] -= P[:, [7, 8], 1].min() - 0.08
    take = {'format': 'playthru-take-v1', 'fps': a.fps, 'names': NAMES, 'parents': PAR, 'rest': (RS - RS[0]).round(5).tolist(), 'L': F,
            'P': P.round(5).tolist(), 'Q': Q.round(6).tolist(), 'contact': {'L': {'flag': cL}, 'R': {'flag': cR}},
            'source': {'kind': 'synthetic', 'note': 'procedural test walk, no mocap'}}
    json.dump(take, open(a.take, 'w'))
    beats = [round(0.5 + i * 60.0 / a.bpm, 4) for i in range(int((a.secs + 20) * a.bpm / 60))]
    json.dump({'format': 'playthru-beats-v1', 'bpm': a.bpm, 'beats': beats}, open(a.beats, 'w'))
    print('take', a.take, F, 'frames; beats', len(beats))


if __name__ == '__main__':
    main()
