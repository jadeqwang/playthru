"""arm_posture: strumming/fretting arm ergonomics + "mechanical motion" measures from joint positions (2026-11-27).

Works on ANY source that gives 3D joint positions over time (bakeoff-pose-v1 dumps from any engine, GVHMR + hand model on real footage):
    J = {name: np.array (T,3)} with names Hips, Spine2, Neck, {Left,Right}{Arm,ForeArm,Hand,HandIndex1,HandMiddle1,HandPinky1}
        (Arm = shoulder joint, ForeArm = elbow, Hand = wrist). Optional guitar frame: G = {'o','x','y','z'} (T,3) points
        (origin + unit-tip points: x along the neck, y in the top plane, z out of the top), t (T,) seconds.
Frames: torso T = origin Spine2, y = Hips->Neck, x = RightArm->LeftArm (character's left), z = forward.
All angles in degrees.
"""
import numpy as np

def _n(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-9)

def torso_frame(J):
    y = _n(J['Neck'] - J['Hips'])
    x = J['LeftArm'] - J['RightArm']; x = _n(x - (x * y).sum(-1, keepdims=True) * y)
    z = np.cross(x, y)
    return J['Spine2'], x, y, z

def _loc(p, o, x, y, z):
    d = p - o
    return np.stack([(d * x).sum(-1), (d * y).sum(-1), (d * z).sum(-1)], -1)

def _ang(a, b):
    return np.degrees(np.arccos(np.clip((_n(a) * _n(b)).sum(-1), -1, 1)))

def arm_angles(J, side):
    """per-frame posture of one arm. side 'Right'|'Left'. Returns dict of (T,) arrays."""
    o, x, y, z = torso_frame(J)
    sgn = -1.0 if side == 'Right' else 1.0     # outward = -x for the right arm
    S, E, W = J[side + 'Arm'], J[side + 'ForeArm'], J[side + 'Hand']
    u = _loc(E, o, x, y, z) - _loc(S, o, x, y, z)          # upper arm in torso frame
    f = _loc(W, o, x, y, z) - _loc(E, o, x, y, z)
    out = {}
    out['elev'] = _ang(u, np.array([0, -1.0, 0]))           # 0 = hanging straight down
    out['abd'] = np.degrees(np.arctan2(sgn * u[:, 0], -u[:, 1]))     # frontal plane, + = elbow out to the side
    out['flex'] = np.degrees(np.arctan2(u[:, 2], -u[:, 1]))          # sagittal plane, + = elbow forward
    out['elbow'] = _ang(S - E, W - E)                         # interior angle, 180 = straight
    # shoulder girdle: shoulder joint height above Spine2 (torso frame) and lateral offset
    sl = _loc(S, o, x, y, z); out['sh_y'] = sl[:, 1]; out['sh_out'] = sgn * sl[:, 0]
    # elbow lateral offset from the torso side (+ = winged out), height rel Spine2
    el = _loc(E, o, x, y, z); out['el_out'] = sgn * el[:, 0]; out['el_y'] = el[:, 1]; out['el_z'] = el[:, 2]
    out['el_out_sh'] = out['el_out'] - out['sh_out']   # elbow lateral beyond the shoulder joint
    if side + 'HandMiddle1' in J and side + 'HandIndex1' in J and side + 'HandPinky1' in J:
        d = _n(J[side + 'HandMiddle1'] - W); a = J[side + 'HandIndex1'] - J[side + 'HandPinky1']
        fa = _n(W - E)
        # palm normal (palm side): right hand a x d, left d x a  (matches cast_gltf_guitar handRest)
        nrm = _n(np.cross(a, d) if side == 'Right' else np.cross(d, a))
        a = _n(np.cross(nrm, d) if side == 'Left' else np.cross(d, nrm))
        # wrist: decompose forearm direction in the hand frame (d, nrm, a): ext + = back of hand toward forearm (dorsiflexion)
        fd, fn, fa_ = (fa * d).sum(-1), (fa * nrm).sum(-1), (fa * a).sum(-1)
        out['wrist_ext'] = np.degrees(np.arctan2(fn, fd))        # forearm dir seen from the hand: + = forearm on the palm side -> hand extended
        out['wrist_dev'] = np.degrees(np.arctan2(fa_ * (1 if side == 'Right' else 1), fd))  # + = toward index (radial)
        out['wrist_tot'] = _ang(fa, d)
        # forearm rotation: palm normal about the forearm axis relative to the elbow plane normal (upper x forearm)
        pn = _n(np.cross(-u, f) if side == 'Right' else np.cross(f, -u))   # elbow plane normal in torso frame
        pn_w = pn[:, 0:1] * x + pn[:, 1:2] * y + pn[:, 2:3] * z
        np_ = nrm - (nrm * fa).sum(-1, keepdims=True) * fa
        ref = pn_w - (pn_w * fa).sum(-1, keepdims=True) * fa
        s = (np.cross(_n(ref), _n(np_)) * fa).sum(-1)
        out['pron'] = np.degrees(np.arctan2(s, (_n(ref) * _n(np_)).sum(-1)))
    return out

def elbow_in_guitar(J, G, side='Right'):
    """elbow + wrist in the guitar frame (x along neck, y in top plane up, z out of the top), and forearm-vs-top angle"""
    o = G['o']; gx, gy, gz = _n(G['x'] - o), _n(G['y'] - o), _n(G['z'] - o)
    E = _loc(J[side + 'ForeArm'], o, gx, gy, gz); W = _loc(J[side + 'Hand'], o, gx, gy, gz)
    f = W - E; top = np.degrees(np.arcsin(np.clip(-f[:, 2] / np.maximum(np.linalg.norm(f, axis=-1), 1e-9), -1, 1)))
    return {'el_gx': E[:, 0], 'el_gy': E[:, 1], 'el_gz': E[:, 2], 'w_gx': W[:, 0], 'w_gy': W[:, 1], 'w_gz': W[:, 2], 'fa_dive': top}

# ---------------------------------------------------------------- relaxed ranges (strumming arm, standing player; from real-player measures,
# calibration notes in qa/thresholds.json "arm_ergonomics"). (lo, hi) for the median; sustained = fraction of frames outside the wider strain band.
RELAX = {'Right': {'elev': (25, 55), 'abd': (15, 50), 'flex': (-10, 36), 'elbow': (70, 115), 'wrist_ext': (-20, 35), 'wrist_dev': (-30, 20), 'el_out_sh': (0.0, 0.25)},
         'Left':  {'elev': (10, 50), 'abd': (0, 45), 'flex': (-15, 40), 'elbow': (80, 125), 'wrist_ext': (-30, 25), 'wrist_dev': (-30, 25)}}
STRAIN = {'Right': {'elev': (10, 70), 'abd': (-10, 65), 'flex': (-25, 50), 'elbow': (55, 140), 'wrist_ext': (-35, 50), 'wrist_dev': (-40, 30), 'el_out_sh': (-0.05, 0.32)},
          'Left':  {'elev': (0, 70), 'abd': (-10, 60), 'flex': (-30, 55), 'elbow': (60, 145), 'wrist_ext': (-45, 40), 'wrist_dev': (-40, 35)}}
# ranges from real players (8 CC-BY players, GVHMR + MediaPipe; pooled medians strumming arm
# elev 41 abd 33 flex 8 (weak depth) elbow 79-98 wrist_ext +5..+12, elbow 12-23 cm outside the shoulder; fretting elbow 95, wrist -1)

def configure(cfg):
    """take RELAX / STRAIN / MECH from qa/thresholds.json "arm_ergonomics" (defaults above = the same calibration)"""
    global RELAX, STRAIN, MECH
    E = cfg.T.get('arm_ergonomics') or {}
    if E.get('relax'): RELAX = {s: {k: tuple(v) for k, v in d.items()} for s, d in E['relax'].items()}
    if E.get('strain'): STRAIN = {s: {k: tuple(v) for k, v in d.items()} for s, d in E['strain'].items()}
    if E.get('mech'): MECH = {k: (tuple(v) if v is not None else None) for k, v in E['mech'].items()}


def comfort(A, side):
    rows = []
    for k, (lo, hi) in RELAX[side].items():
        if k not in A: continue
        v = A[k]; v = v[np.isfinite(v)]
        if not len(v): continue
        med = float(np.median(v)); slo, shi = STRAIN[side][k]; frac = float(np.mean((v < slo) | (v > shi)))
        st = 'PASS' if lo <= med <= hi and frac < 0.05 else ('FAIL' if frac > 0.5 or not (slo <= med <= shi) else 'WARN')
        rows.append({'k': k, 'median': med, 'p5': float(np.percentile(v, 5)), 'p95': float(np.percentile(v, 95)), 'relax': [lo, hi],
                     'strain': [slo, shi], 'strain_frac': frac, 'status': st})
    return rows

# ---------------------------------------------------------------- mechanical-motion measures
def _detrend(v, t, win=0.6):
    """remove slow drift (moving average over win s)"""
    dt = np.median(np.diff(t)); k = max(1, int(round(win / dt)))
    pad = np.pad(v, (k, k), mode='edge'); ma = np.convolve(pad, np.ones(2 * k + 1) / (2 * k + 1), mode='same')[k:-k]
    return v - ma

def lag_ms(a, b, t, maxlag=0.15):
    """lag of b behind a (ms) at max cross-correlation of the detrended velocities; + = b lags"""
    dt = np.median(np.diff(t)); va = np.gradient(_detrend(a, t), dt); vb = np.gradient(_detrend(b, t), dt)
    va = (va - va.mean()) / (va.std() + 1e-9); vb = (vb - vb.mean()) / (vb.std() + 1e-9)
    L = int(maxlag / dt); best, bl = -2, 0
    for l in range(-L, L + 1):
        if l >= 0: c = np.mean(va[:len(va) - l] * vb[l:])
        else: c = np.mean(va[-l:] * vb[:len(vb) + l])
        if c > best: best, bl = c, l
    return bl * dt * 1000, best

def cycles(v, t):
    """strum cycles: peaks of the detrended signal -> periods, amplitudes, their CVs, and cycle-shape similarity"""
    x = _detrend(v, t); dt = np.median(np.diff(t))
    pk = [i for i in range(1, len(x) - 1) if x[i] > x[i - 1] and x[i] >= x[i + 1] and x[i] > 0.25 * np.max(x)]
    tr = [i for i in range(1, len(x) - 1) if x[i] < x[i - 1] and x[i] <= x[i + 1] and x[i] < 0.25 * np.min(x)]
    if len(pk) < 3: return {'n': len(pk)}
    per = np.diff(t[pk]); amp = []
    for a, b in zip(pk[:-1], pk[1:]):
        seg = x[a:b + 1]; amp.append(x[a] - seg.min())
    amp = np.array(amp)
    # shape similarity: resample each cycle to 32 samples, mean pairwise correlation
    S = [np.interp(np.linspace(0, 1, 32), np.linspace(0, 1, b - a + 1), x[a:b + 1]) for a, b in zip(pk[:-1], pk[1:])]
    S = np.array([(s - s.mean()) / (s.std() + 1e-9) for s in S]); C = S @ S.T / 32; iu = np.triu_indices(len(S), 1)
    # down/up asymmetry: down-stroke duration share (peak->trough) of the cycle
    asym = []
    for a, b in zip(pk[:-1], pk[1:]): m = a + int(np.argmin(x[a:b + 1])); asym.append((m - a) / max(b - a, 1))
    return {'n': len(pk), 'period_med': float(np.median(per)), 'period_cv': float(np.std(per) / np.mean(per)),
            'amp_med': float(np.median(amp)), 'amp_cv': float(np.std(amp) / (np.mean(amp) + 1e-9)),
            'shape_corr': float(C[iu].mean()) if len(iu[0]) else 1.0, 'down_share': float(np.median(asym))}

def frozen_frac(P, t, thr=0.02, win=0.5):
    """fraction of windows (win s) in which a point (T,3) moves less than thr m (peak-to-peak) relative to its own window mean"""
    dt = np.median(np.diff(t)); k = int(win / dt); fr = []
    for i in range(0, len(P) - k, k // 2):
        seg = P[i:i + k]; fr.append(np.max(np.linalg.norm(seg - seg.mean(0), axis=-1)) * 2 < thr)
    return float(np.mean(fr)) if fr else 0.0

# ---------------------------------------------------------------- QA hook (guitar_qa.check_guitars): ergonomics + mechanical-motion rows
# thresholds for the strumming arm's motion: (lo, hi) acceptable; outside = WARN. Set from real players (qa/thresholds.json arm_ergonomics).
MECH = {'hand_y_amp_cm': (4.0, 20.0), 'elbow_amp_deg': (4.0, 40.0), 'wrist_amp_deg': (8.0, 80.0), 'upper_elev_amp_deg': (0.0, 8.0),
        'hand_period_cv': (0.0, 0.5), 'hand_shape_corr': (0.0, 0.97), 'hand_amp_cv': (0.04, 0.9), 'fret_hand_frozen': (0.0, 0.5),
        'strum_hand_frozen': (0.0, 0.3), 'lag_wrist_vs_forearm_ms': None}   # None = reported only (lag estimate not robust on real footage either)

def qa_rows(J, t, ok):
    """J joint dict (T,3) incl hand points, t (T,), ok mask -> {'ergo_<side>_<k>': row, 'mech_<k>': row}"""
    Jm = {k: v[ok] for k, v in J.items()}; tm = t[ok]; out = {}
    if len(tm) < 60: return out
    for side in ['Right', 'Left']:
        if not all(side + n in Jm for n in ['Arm', 'ForeArm', 'Hand']): continue
        A = arm_angles(Jm, side)
        for r in comfort(A, side):
            out[f"ergo_{side}_{r['k']}"] = {'median': round(r['median'], 3), 'lo': round(r['p5'], 3), 'hi': round(r['p95'], 3), 'relax': r['relax'],
                                           'strain_pct': round(100 * r['strain_frac'], 1), 'status': r['status']}
    A = arm_angles(Jm, 'Right'); o, x, y, z = torso_frame(Jm)
    Wl = _loc(Jm['RightHand'], o, x, y, z); El = _loc(Jm['RightForeArm'], o, x, y, z)
    fa_pitch = np.degrees(np.arctan2((Wl - El)[:, 1], np.linalg.norm((Wl - El)[:, [0, 2]], axis=-1)))
    p = lambda v: float(np.percentile(_detrend(v, tm), 95) - np.percentile(_detrend(v, tm), 5))
    cy = cycles(Wl[:, 1], tm)
    M = {'hand_y_amp_cm': p(Wl[:, 1]) * 100, 'elbow_amp_deg': p(A['elbow']), 'hand_period_cv': cy.get('period_cv', 1.0), 'hand_shape_corr': cy.get('shape_corr', 0.0),
         'hand_amp_cv': cy.get('amp_cv', 1.0), 'upper_elev_amp_deg': p(A['elev']), 'fret_hand_frozen': frozen_frac(_loc(Jm['LeftHand'], o, x, y, z), tm, 0.01), 'strum_hand_frozen': frozen_frac(Wl, tm, 0.02)}
    if 'wrist_ext' in A:
        M['wrist_amp_deg'] = p(A['wrist_ext']); M['lag_wrist_vs_forearm_ms'], _c = lag_ms(fa_pitch, -A['wrist_ext'], tm)
    for k, v in M.items():
        if MECH.get(k) is None: out['mech_' + k] = {'value': round(float(v), 3), 'ok_range': 'info', 'status': 'PASS'}; continue
        lo, hi = MECH[k]; out['mech_' + k] = {'value': round(float(v), 3), 'ok_range': [lo, hi], 'status': 'PASS' if lo <= v <= hi else 'WARN'}
    return out
