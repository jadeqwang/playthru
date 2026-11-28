"""feet calibration: the core (c) feet logic on joints only (sole = min heel/toe height over its 5th pct; pivot speed = min heel/toe horizontal speed),
scaled to a common leg length (cm per 0.8 m leg) so real reference walks and the cast compare (thresholds.json debt.feet_heel_toe_roll). usage: feet_calib.py clip.npz[:t0:t1] ..."""
import sys, numpy as np
import os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')); from playthru_qa import gaitlib as gait
for spec in sys.argv[1:]:
    lab, names, t, P, G = gait.load(spec); J = lambda n: P[:, names.index(n)]
    L = np.median(np.linalg.norm(J('LeftUpLeg') - J('LeftLeg'), axis=1) + np.linalg.norm(J('LeftLeg') - J('LeftFoot'), axis=1)); k = 0.8 / L
    res = []
    for sd in ('Left', 'Right'):
        F, Tb = J(sd + 'Foot') * k, J(sd + 'ToeBase') * k
        hs = lambda X: np.r_[0, np.linalg.norm(np.diff(X[:, [0, 2]], axis=0), axis=1) * 120]
        vh = np.fmin(hs(F), hs(Tb)); sole = np.fmin(F[:, 1] - np.percentile(F[:, 1], 5), Tb[:, 1] - np.percentile(Tb[:, 1], 5))
        c = (sole < 0.025) & (vh < 0.5)
        for a, b in gait.runs(c):
            if b - a < 12: continue
            v = vh[a + 2:b - 2]; res.append(v.sum() / 120 * 100)
    res = np.array(res); print(f'{lab:22s} contacts {len(res):2d}  slide cm (per 0.8 m leg) med {np.median(res):.2f}  worst {res.max():.2f}  over2cm {np.sum(res > 2)}')
