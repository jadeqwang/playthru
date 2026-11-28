"""per ground phase (lowest foot point within 1.5 cm heel / 1.2 cm toe of its floor): horizontal drift of the planted point, summed
within the heel and toe sub-phases separately (heel-toe roll is not drift). Candidate pivot for the core feet check (debt).
usage: footslide.py clip.npz[:t0:t1] ..."""
import sys, numpy as np
import os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')); from playthru_qa import gaitlib as gait
for spec in sys.argv[1:]:
    lab, names, t, P, G = gait.load(spec); out = []
    for s in ('Left', 'Right'):
        A = P[:, names.index(s + 'Foot')]; T = P[:, names.index(s + 'ToeBase')]
        ha = A[:, 1] - np.percentile(A[:, 1], 3); ht = T[:, 1] - np.percentile(T[:, 1], 3)
        heel = ha < 0.015; toe = (ht < 0.012) & ~heel
        pt = np.where(heel[:, None], A, T); low = heel | toe
        for a, b in gait.runs(low):
            if b - a < 12: continue
            seg = pt[a:b][:, [0, 2]]; sw = np.where(np.diff(heel[a:b].astype(int)) != 0)[0]
            # drift within the heel phase and within the toe phase separately
            d = 0; prev = 0
            for c in list(sw + 1) + [b - a]:
                d += np.linalg.norm(seg[c - 1] - seg[prev]); prev = c
            out.append(d * 100)
    out = np.array(out); print(f'{lab:14s} phases {len(out):2d}  drift cm med {np.median(out):.2f} p90 {np.percentile(out, 90):.2f} max {out.max():.2f}')
