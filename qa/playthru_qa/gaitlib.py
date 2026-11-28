"""Gait "weight" metrics on world joint positions (Mixamo names, metres, +Y up, 120 Hz).
Library for plugins/gait.py; also a CLI for clip files (calibration on real mocap):
  python -m playthru_qa.gaitlib OUT.json CLIP.npz[:t0:t1[:label]][@guitar_mass_frac] ...
  (npz: names [J], pos [T][J][3], fps, optional t / guitar / guitar_t; t0/t1 in the clip's own time)
Per clip: gait events (Zeni et al. 2008: heel strike = max forward ankle vs pelvis, toe off = min forward toe), steps, per-step and
stride metrics (cadence, step length / CV, double support, pelvis bob size + phase, lateral sway, counter-rotation, knee at heel
strike, foot pitch, crab angle, ...).
"""
import sys, json, numpy as np

SEG = {  # approx segment mass fractions (Dempster / Winter), centre as fraction a->b
    'head': (0.081, 'Neck', 'HeadTop_End', 0.5), 'trunk': (0.497, 'Hips', 'Neck', 0.5),
    'uarmL': (0.028, 'LeftArm', 'LeftForeArm', 0.436), 'uarmR': (0.028, 'RightArm', 'RightForeArm', 0.436),
    'farmL': (0.022, 'LeftForeArm', 'LeftHand', 0.682), 'farmR': (0.022, 'RightForeArm', 'RightHand', 0.682),
    'thighL': (0.100, 'LeftUpLeg', 'LeftLeg', 0.433), 'thighR': (0.100, 'RightUpLeg', 'RightLeg', 0.433),
    'shankL': (0.0465, 'LeftLeg', 'LeftFoot', 0.433), 'shankR': (0.0465, 'RightLeg', 'RightFoot', 0.433),
    'footL': (0.0145, 'LeftFoot', 'LeftToeBase', 0.5), 'footR': (0.0145, 'RightFoot', 'RightToeBase', 0.5)}
FS = 120.0
YAW_MAX = 20.0   # deg/s: steps only while the body heading turns slower than this (plugins/gait.py sets it from thresholds.json)


def load(spec):
    parts = spec.split(':'); path = parts[0]
    d = np.load(path, allow_pickle=False); names = list(d['names']); P = d['pos'].astype(float); fps = float(d['fps'])
    t = d['t'].astype(float) if 't' in d else np.arange(len(P)) / fps
    g = d['guitar'].astype(float) if 'guitar' in d else None
    t0 = float(parts[1]) if len(parts) > 1 and parts[1] else t[0]; t1 = float(parts[2]) if len(parts) > 2 and parts[2] else t[-1]
    label = parts[3] if len(parts) > 3 else path.split('/')[-1].replace('.npz', '')
    # resample to 120 Hz on [t0,t1]
    tt = np.arange(t0, t1 + 1e-9, 1 / FS)
    ok = ~np.isnan(P).any(axis=(1, 2))
    R = np.stack([np.stack([np.interp(tt, t[ok], P[ok, j, k]) for k in range(3)], -1) for j in range(len(names))], 1)
    G = None
    if g is not None:
        gt = d['guitar_t'].astype(float); gok = ~np.isnan(g).any(1)
        G = np.stack([np.interp(tt, gt[gok], g[gok, k]) for k in range(3)], -1)
    return label, names, tt, R, G


def smooth(x, w):
    w = max(1, int(w)); k = np.ones(w) / w
    if x.ndim == 1:
        xp = np.pad(x, (w // 2, w - 1 - w // 2), mode='edge'); return np.convolve(xp, k, 'valid')
    return np.stack([smooth(x[:, i], w) for i in range(x.shape[1])], 1)


def runs(mask):
    m = np.concatenate([[0], mask.astype(int), [0]]); d = np.diff(m)
    return list(zip(np.where(d == 1)[0], np.where(d == -1)[0]))


def ang(a, b):
    c = np.sum(a * b, -1) / (np.linalg.norm(a, axis=-1) * np.linalg.norm(b, axis=-1)); return np.degrees(np.arccos(np.clip(c, -1, 1)))


def analyse(label, names, t, P, G, guitar_frac=0.0, yaw_max=None):
    J = {n: P[:, names.index(n)] for n in names}
    H = J['Hips']; n = len(t)
    ground = np.percentile(np.minimum(np.minimum(J['LeftFoot'][:, 1], J['RightFoot'][:, 1]),
                                      np.minimum(J['LeftToeBase'][:, 1], J['RightToeBase'][:, 1])), 2)
    Lleg = np.median(np.linalg.norm(J['LeftUpLeg'] - J['LeftLeg'], axis=1) + np.linalg.norm(J['LeftLeg'] - J['LeftFoot'], axis=1)) + \
        np.median(J['LeftFoot'][:, 1]) * 0 + 0.0
    Lleg += np.percentile(J['LeftFoot'][:, 1] - ground, 5)  # + ankle height
    height = np.percentile(J['HeadTop_End'][:, 1] - ground, 90) if 'HeadTop_End' in J else np.nan
    # heading frame from smoothed pelvis travel
    Hs = smooth(H, FS * 1.0); v = np.gradient(Hs, axis=0) * FS; v[:, 1] = 0
    sp = np.linalg.norm(v, axis=1); f = v / np.maximum(sp, 1e-6)[:, None]
    l = np.stack([f[:, 2], 0 * f[:, 0], -f[:, 0]], 1)  # up x f = character's left
    yaw = np.unwrap(np.arctan2(f[:, 0], f[:, 2])); yawrate = np.degrees(np.abs(np.gradient(yaw) * FS))
    ftr = f.copy()  # travel direction
    hv = smooth(J['LeftUpLeg'] - J['RightUpLeg'], FS * 0.6); fb = np.stack([-hv[:, 2], 0 * hv[:, 0], hv[:, 0]], 1)  # body facing (left x up)
    fb /= np.maximum(np.linalg.norm(fb, axis=1), 1e-6)[:, None]
    if np.mean(np.sum(fb * ftr, 1)) < 0: fb = -fb
    crab = np.degrees(np.arccos(np.clip(np.sum(fb * ftr, 1), -1, 1)))
    f = fb; l = np.stack([f[:, 2], 0 * f[:, 0], -f[:, 0]], 1)
    fyaw = np.unwrap(np.arctan2(f[:, 0], f[:, 2])); yawrate = np.degrees(np.abs(np.gradient(fyaw) * FS))
    valid = (sp > 0.2) & (yawrate < float(YAW_MAX if yaw_max is None else yaw_max))
    # COM
    com = np.zeros_like(H); msum = 0
    for k, (m, a, b, c) in SEG.items():
        if a in J and b in J:
            com += m * (J[a] + c * (J[b] - J[a])); msum += m
    com /= msum
    if G is not None and guitar_frac > 0:
        com = (com * (1 - guitar_frac) + G * guitar_frac)
    # gait events (Zeni et al. 2008): heel strike = max forward ankle vs pelvis, toe off = min forward toe vs pelvis
    st = {}; feet = {}; hs = []
    for s in ('Left', 'Right'):
        A = J[s + 'Foot']; T = J[s + 'ToeBase']
        va = np.linalg.norm(np.gradient(smooth(A, 5), axis=0)[:, [0, 2]], axis=1) * FS
        vt = np.linalg.norm(np.gradient(smooth(T, 5), axis=0)[:, [0, 2]], axis=1) * FS
        xa = smooth(np.sum((A - H) * f, 1), 7); xt = smooth(np.sum((T - H) * f, 1), 7)
        w = int(0.15 * FS)
        hsi = [i for i in range(w, n - w) if xa[i] == xa[i - w:i + w + 1].max() and xa[i] > np.median(xa) + 0.03]
        toi = [i for i in range(w, n - w) if xt[i] == xt[i - w:i + w + 1].min() and xt[i] < np.median(xt) - 0.03]
        c = np.zeros(n, bool)
        for a in hsi:
            nx = [b for b in toi if b > a]
            if nx and nx[0] - a < 1.5 * FS: c[a:nx[0]] = True
        if toi and hsi and toi[0] < hsi[0]: c[:toi[0]] = True
        if hsi and (not toi or toi[-1] < hsi[-1]): c[hsi[-1]:] = True
        st[s] = c; feet[s] = (A, T, va, vt); hs += [(a, s) for a in hsi]
    hs.sort()
    # steps: consecutive heel strikes of alternating feet
    steps = []
    for (a, s), (b, s2) in zip(hs, hs[1:]):
        if s2 != s and b - a > 0.25 * FS and b - a < 1.2 * FS and valid[a:b].all():
            steps.append((a, b, s))
    R = {'label': label, 'speed': float(np.mean(sp[valid])) if valid.any() else np.nan, 'Lleg': float(Lleg), 'height': float(height),
         'n_steps': len(steps), 'valid_frac': float(valid.mean()),
         'crab_deg': float(np.median(crab[valid])) if valid.any() else np.nan, 'turn_rate': float(np.median(yawrate))}
    if not steps:
        return R, None
    rows = []
    hipv = J['LeftUpLeg'] - J['RightUpLeg']; shv = J['LeftArm'] - J['RightArm']
    obl = np.degrees(np.arcsin(np.clip(hipv[:, 1] / np.linalg.norm(hipv, axis=1), -1, 1)))  # + = left hip higher
    def yaw_rel(vec):
        x = np.sum(vec * l, 1); z = np.sum(vec * f, 1); return np.degrees(np.arctan2(z, x))  # + = left side forward
    pyaw = yaw_rel(hipv); tyaw = yaw_rel(shv)
    lat_p = np.sum((H - Hs) * l, 1); lat_c = np.sum((com - Hs) * l, 1)
    trunk = J['Neck'] - J['Hips']; pitch = np.degrees(np.arctan2(np.sum(trunk * f, 1), trunk[:, 1]))
    head_up = (J['HeadTop_End'] - J['Head']) if 'HeadTop_End' in J else None
    hpitch = np.degrees(np.arctan2(np.sum(head_up * f, 1), head_up[:, 1])) if head_up is not None else None
    knee = {s: 180 - ang(J[s + 'UpLeg'] - J[s + 'Leg'], J[s + 'Foot'] - J[s + 'Leg']) for s in ('Left', 'Right')}
    fp = {s: np.degrees(np.arctan2(J[s + 'ToeBase'][:, 1] - J[s + 'Foot'][:, 1],
                                   np.linalg.norm((J[s + 'ToeBase'] - J[s + 'Foot'])[:, [0, 2]], axis=1))) for s in ('Left', 'Right')}
    vf = np.sum(np.gradient(H, axis=0) * FS * f, 1)
    for a, b, s in steps:
        o = 'Right' if s == 'Left' else 'Left'; idx = np.arange(a, b); ph = (idx - a) / (b - a)
        y = H[a:b, 1]; ydt = y - np.interp(idx, [a, b - 1], [y[0], y[-1]])
        stance_end = a + next((k for k in range(b - a, 3 * (b - a)) if a + k >= n or not st[s][a + k]), b - a)
        mid = (a + b) // 2
        A_s = feet[s][0]; A_o = feet[o][0]
        sl = float(np.sum((A_s[a] - A_o[a]) * f[a]))  # step length at heel strike of s (s ahead of o)
        sw = float(abs(np.sum((A_s[a] - A_o[a]) * l[a])))
        side = 1 if s == 'Left' else -1
        # single support of s: after o's toe-off until b
        ss = idx[~st[o][a:b]] if (~st[o][a:b]).any() else idx[len(idx) // 3:2 * len(idx) // 3]
        ds_frac = float(np.mean(st[o][a:b]))
        # foot slide: s foot during its stance in this step window (20-80 % of the step = mostly its stance)
        q = idx[(ph > 0.15) & (ph < 0.85)]
        slide = float(np.median(np.minimum(feet[s][2][q], feet[s][3][q])) * 100)
        stance_len = min(stance_end, n - 1) - a
        r = dict(t=float(t[a]), side=s, dur=float((b - a) / FS), step_len=sl, step_w=sw,
                 bob=float(np.ptp(ydt)), bob_min_ph=float(ph[np.argmin(ydt)]), bob_max_ph=float(ph[np.argmax(ydt)]),
                 lat_toward_stance=float(side * np.mean(lat_p[ss])), com_toward_stance=float(side * np.mean(lat_c[ss])),
                 com_to_stance_foot_lat=float(np.mean(np.abs(np.sum((com[ss] - A_s[ss]) * l[ss], 1)))),
                 obl_swingdrop=float(side * np.mean(obl[ss] - np.mean(obl[a:b]))),  # + = swing side (o) lower than stance side
                 obl_ptp=float(np.ptp(obl[a:b])), pyaw=float(np.mean(pyaw[a:b])), tyaw=float(np.mean(tyaw[a:b])),
                 knee_hs=float(knee[s][a]), knee_load=float(np.max(knee[s][a:a + int(0.4 * (b - a))])),
                 knee_mid=float(np.min(knee[s][a + int(0.3 * (b - a)):b])), knee_swing_o=float(np.max(knee[o][a:b])),
                 foot_pitch_hs=float(fp[s][a] - np.median(fp[s][idx[(ph > 0.3) & (ph < 0.7)]])),
                 foot_pitch_to=float(fp[o][min(a + int(np.argmax(~st[o][a:b])) if (~st[o][a:b]).any() else a, n - 1)] - np.median(fp[s][idx[(ph > 0.3) & (ph < 0.7)]])),
                 slide_cms=slide, ds_frac=ds_frac, vf_ptp=float(np.ptp(vf[a:b]) / max(np.mean(vf[a:b]), 1e-3)),
                 vf_min_ph=float(ph[np.argmin(vf[a:b])]),
                 trunk_pitch=float(np.mean(pitch[a:b])), head_pitch_ptp=float(np.ptp(hpitch[a:b])) if hpitch is not None else np.nan,
                 head_bob=float(np.ptp(J['Head'][a:b, 1] - np.interp(idx, [a, b - 1], [J['Head'][a, 1], J['Head'][b - 1, 1]]))),
                 com_fwd=float(np.mean(np.sum((com[a:b] - 0.5 * (A_s[a:b] + A_o[a:b])) * f[a:b], 1))),
                 speed=float(np.mean(sp[a:b])), stance_s=float(stance_len / FS))
        r['speed_vs_stride'] = r['speed'] / max(abs(sl) / r['dur'], 1e-3)
        rows.append(r)
    # stride-level (per pair of steps): pelvis/thorax yaw range, counter-rotation correlation, lateral ptp
    vv = valid.copy(); i0, i1 = steps[0][0], steps[-1][1]
    seg = slice(i0, i1)
    def hp(x):  # remove slow drift (2 s) to isolate the stride oscillation
        return x - smooth(x, FS * 1.2)
    R.update({k: float(np.median([r[k] for r in rows])) for k in rows[0] if k not in ('t', 'side')})
    R['bob_norm'] = R['bob'] / R['Lleg']; R['step_len_norm'] = R['step_len'] / R['Lleg']
    R['froude'] = R['speed'] ** 2 / (9.81 * R['Lleg'])
    R['cadence'] = 60 / R['dur']
    PY, TY, CC, RT = [], [], [], []
    for (a, _, _), (_, b, _) in zip(steps, steps[1:]):
        if steps and b - a < 2.6 * FS:
            ii = np.arange(a, b)
            def dt(x): return x[a:b] - np.interp(ii, [a, b - 1], [x[a], x[b - 1]])
            p_, q_ = dt(pyaw), dt(tyaw); PY.append(np.ptp(p_)); TY.append(np.ptp(q_)); RT.append(np.ptp(q_ - p_))
            if np.std(p_) > 0 and np.std(q_) > 0: CC.append(np.corrcoef(p_, q_)[0, 1])
    R['pyaw_ptp'] = float(np.median(PY)) if PY else np.nan; R['tyaw_ptp'] = float(np.median(TY)) if TY else np.nan
    R['counter_corr'] = float(np.median(CC)) if CC else np.nan; R['rel_twist_ptp'] = float(np.median(RT)) if RT else np.nan
    R['lat_ptp'] = float(np.percentile(lat_p[seg], 95) - np.percentile(lat_p[seg], 5))
    R['com_lat_ptp'] = float(np.percentile(lat_c[seg], 95) - np.percentile(lat_c[seg], 5))
    R['head_lat_ptp'] = float(np.percentile(np.sum((J['Head'] - Hs) * l, 1)[seg], 95) - np.percentile(np.sum((J['Head'] - Hs) * l, 1)[seg], 5))
    R['dur_cv'] = float(np.std([r['dur'] for r in rows]) / np.mean([r['dur'] for r in rows]))
    R['step_len_cv'] = float(np.std([r['step_len'] for r in rows]) / max(np.mean([r['step_len'] for r in rows]), 1e-3))
    # walk-ratio: step length / cadence (normal adults ~ 0.0065 m/(steps/min) ... normalised by leg)
    curves = dict(t=t[seg].tolist(), bob=(H[seg, 1] - smooth(H[:, 1], FS * 1.2)[seg]).tolist(), lat=lat_p[seg].tolist(), lat_com=lat_c[seg].tolist(),
                  obl=hp(obl)[seg].tolist(), pyaw=hp(pyaw)[seg].tolist(), tyaw=hp(tyaw)[seg].tolist(),
                  kneeL=knee['Left'][seg].tolist(), kneeR=knee['Right'][seg].tolist(),
                  stL=st['Left'][seg].astype(int).tolist(), stR=st['Right'][seg].astype(int).tolist(),
                  hs=[(float(t[a]), s) for a, b, s in steps])
    R['steps'] = rows
    return R, curves


KEYS = ['valid_frac', 'turn_rate', 'crab_deg', 'speed', 'froude', 'cadence', 'step_len_norm', 'ds_frac', 'bob', 'bob_norm', 'bob_min_ph', 'bob_max_ph', 'lat_ptp', 'com_lat_ptp',
        'lat_toward_stance', 'com_toward_stance', 'com_to_stance_foot_lat', 'step_w', 'obl_ptp', 'obl_swingdrop', 'pyaw_ptp', 'tyaw_ptp',
        'counter_corr', 'rel_twist_ptp', 'knee_hs', 'knee_load', 'knee_mid', 'knee_swing_o', 'foot_pitch_hs', 'foot_pitch_to', 'slide_cms',
        'speed_vs_stride', 'vf_ptp', 'vf_min_ph', 'trunk_pitch', 'com_fwd', 'head_bob', 'head_lat_ptp', 'head_pitch_ptp', 'dur_cv', 'step_len_cv']

if __name__ == '__main__':
    import os
    YAW_MAX = float(os.environ.get('YAWMAX', YAW_MAX))
    out = sys.argv[1]; res = []; curves = {}
    for spec in sys.argv[2:]:
        gf = 0.0
        if '@' in spec: spec, gf = spec.split('@'); gf = float(gf)
        lab, names, t, P, G = load(spec)
        R, C = analyse(lab, names, t, P, G, gf)
        res.append(R); curves[lab] = C
    print('metric'.ljust(22) + ''.join(r['label'][:11].rjust(12) for r in res))
    for k in ['n_steps', 'Lleg'] + KEYS:
        print(k.ljust(22) + ''.join((f"{r.get(k, np.nan):12.3f}" if isinstance(r.get(k), (int, float)) else ' ' * 12) for r in res))
    json.dump({'clips': res, 'curves': curves}, open(out, 'w'))
