"""Foot ORIENTATION checks (engine-neutral, numpy only): the two foot glitches a reviewer described on a squat / set-down take as
"the feet rotate outward like a butterfly stretch" (yaw splay) and "then flutter like tissue paper in the wind" (high-frequency foot
orientation jitter). Positions-only inputs work; per-frame foot rotation matrices (if given) add roll to the flutter measure.

Conventions: metres, +Y up (glTF / take space), arrays per frame.
  heading   body forward on the ground plane, from the hip axis: fwd = normalize((L_hip - R_hip) x up)   (left = +X, fwd = +Z rest)
  foot dir  ankle -> toe (ball) on the ground plane
  splay     signed yaw of the foot dir vs heading, + = toe turned toward that foot's OUTSIDE (degrees)
  swing     largest OUTWARD turn of a low foot within swing_window_s, in world yaw or vs the pelvis heading, whichever is larger
            (the turn-out itself; a planted / set-down foot neither turns in place nor opens up against the body)
  flutter   kink = angle between the foot frame and the midpoint of its neighbours (second difference; ~0 for any smooth turn);
            flutter = 3rd-largest kink inside a 0.34 s window: one kink is a step / heel strike, repeated kinks are a rattle (marker
            noise, a contact / flat-foot blend flickering on and off)
  twist     foot yaw vs where the bent knee points (anatomy keeps them within ~30 deg; a knee pushed in while the foot stays turned out
            twists the shin)
Everything is resampled to the render rate (eval_fps) first. Thresholds: qa/thresholds.json "foot_orient" ([WARN, FAIL]).
"""
import numpy as np

DEFAULTS = {   # [WARN, FAIL]; calibrated values live in qa/thresholds.json "foot_orient" (these are fallbacks)
    'splay_deg': [55.0, 70.0],            # planted profile: worst outward yaw of a low foot vs the pelvis heading
    'swing_deg': [40.0, 55.0],            # planted profile: largest OUTWARD turn of a low foot (world or vs pelvis) within swing_window_s
    'flutter_deg': [5.0, 7.0],            # planted: 3rd-largest foot kink (second-difference angle) within flutter_window_s = repeated kinks
    'flutter_dance_deg': [18.0, 25.0],    # dance profile: fast footwork kinks a lot legitimately
    'knee_foot_twist_deg': [40.0, 55.0],  # foot yaw vs the knee's pointing direction on a bent leg (anatomy: ~0-30)
    'params': {'eval_fps': 30.0, 'flutter_window_s': 0.34, 'flutter_speed_floor_dps': 60.0, 'swing_window_s': 1.0, 'airborne_m': 0.12, 'min_flat_frac': 0.5},
}


def _nrm(v):
    v = np.asarray(v, float); n = np.linalg.norm(v, axis=-1, keepdims=True); return v / np.maximum(n, 1e-12)


def _gauss(x, sig_frames):
    if sig_frames < 0.3: return x.copy()
    R = int(3 * sig_frames) + 1; k = np.exp(-0.5 * (np.arange(-R, R + 1) / sig_frames) ** 2); k /= k.sum()
    pad = np.pad(x, [(R, R)] + [(0, 0)] * (x.ndim - 1), mode='edge')
    return np.apply_along_axis(lambda c: np.convolve(c, k, mode='valid'), 0, pad)


def heading(hipL, hipR):
    a = np.asarray(hipL, float) - np.asarray(hipR, float); a[:, 1] = 0
    return _nrm(np.cross(_nrm(a), [0, 1.0, 0]))


def splay(ankle, toe, fwd, side):
    """signed outward yaw (deg) of ankle->toe vs heading; side = 'L' or 'R'"""
    d = np.asarray(toe, float) - np.asarray(ankle, float); d[:, 1] = 0; d = _nrm(d)
    yaw = np.degrees(np.arctan2(np.cross(fwd, d)[:, 1], np.sum(fwd * d, 1)))   # + = turned counter-clockwise seen from above = toward +X (left)
    return yaw if side == 'L' else -yaw


def foot_frames(ankle, toe, fwd, R=None):
    """(F,3,3) foot frame: given rotations R, else built from ankle->toe + heading-left (no roll info)"""
    if R is not None: return np.asarray(R, float)
    x = _nrm(np.asarray(toe, float) - np.asarray(ankle, float)); left = np.cross([0, 1.0, 0], fwd)
    y = _nrm(np.cross(x, left)); z = np.cross(x, y)
    return np.stack([x, y, z], -1)


def resample(X, fps, out_fps):
    """linear resample of a (F, ...) array from fps to out_fps (rotation matrices: re-orthonormalised by the caller)"""
    F = len(X); tn = np.arange(int(np.floor((F - 1) / fps * out_fps)) + 1) / out_fps; f = np.clip(tn * fps, 0, F - 1)
    i = np.minimum(F - 2, np.floor(f).astype(int)); a = (f - i).reshape((-1,) + (1,) * (X.ndim - 1))
    return X[i] * (1 - a) + X[i + 1] * a


def _orth(R):
    U, _, Vt = np.linalg.svd(R); return U @ Vt


def _ang(A, B):
    """geodesic angle (deg) between rotation stacks"""
    D = np.swapaxes(A, -1, -2) @ B; return np.degrees(np.arccos(np.clip((np.trace(D, axis1=-2, axis2=-1) - 1) / 2, -1, 1)))


def flutter(Rf, fps, win_s, speed_floor_dps):
    """Rf (F,3,3) at the evaluation rate. jerk[i] = angle between frame i and the rotation midway between frames i-1 and i+1 (the
    second difference: ~0 for any smooth turn, large where the foot kinks). A single kink (heel strike, a step) is normal; a RATTLE kinks
    again and again: flutter[i] = the 3rd-largest jerk within the window of win_s starting at i. Also returns frame angular speed."""
    M = _orth(Rf[:-2] + Rf[2:]); jerk = np.concatenate([[0], _ang(M, Rf[1:-1]), [0]])
    n = max(3, int(round(win_s * fps))); F = len(Rf); fl = np.zeros(F)
    for i in range(max(1, F - n + 1)): fl[i] = np.sort(jerk[i:i + n])[-3] if F >= 3 else 0.0
    step = np.concatenate([[0], _ang(Rf[:-1], Rf[1:])]) * fps
    return fl, jerk, step


def knee_foot_twist(H, K, A, T, side):
    """signed yaw (deg) of the foot (ankle -> toe) vs the knee's pointing direction (knee forward of the hip-ankle line), both on the
    ground plane; + = toe turned OUTSIDE of where the knee points. NaN where the leg is nearly straight (knee direction undefined)."""
    u = _nrm(A - H); kv = (K - H) - np.sum((K - H) * u, 1)[:, None] * u; bend = np.degrees(np.arccos(np.clip(np.sum(_nrm(K - H) * _nrm(A - K), 1), -1, 1)))
    kv[:, 1] = 0; d = T - A; d[:, 1] = 0; kv = _nrm(kv); d = _nrm(d)
    yaw = np.degrees(np.arctan2(np.cross(kv, d)[:, 1], np.sum(kv * d, 1))); yaw = yaw if side == 'L' else -yaw
    yaw[bend < 35] = np.nan
    return yaw


def _grade(v, th):
    if v is None or (isinstance(v, float) and np.isnan(v)): return 'n/a'
    return 'FAIL' if v >= th[1] else 'WARN' if v >= th[0] else 'PASS'


def check(J, fps, t=None, R=None, floor=None, thresholds=None, mask=None, profile='planted'):
    """J: dict of (F,3) arrays 'L_Hip','R_Hip','L_Knee','R_Knee','L_Ankle','R_Ankle','L_Toe','R_Toe' (toe = ball / toe base).
    R: optional {'L','R'}: (F,3,3) foot world rotations (adds roll to flutter). mask: bool (F,) frames to judge.
    profile 'planted' (carry / set-down / standing beats: the foot-yaw SWING gates) or 'dance' (pivots and spins are the move: swing
    and pelvis splay are reported only). Everything is evaluated at params.eval_fps (the render rate)."""
    th = {k: v for k, v in DEFAULTS.items() if k != 'params'}; th.update({k: v for k, v in (thresholds or {}).items() if k not in ('params',) and not k.startswith('_')})
    pr = dict(DEFAULTS['params']); pr.update((thresholds or {}).get('params', {}))
    F0 = len(J['L_Hip']); t = np.arange(F0) / fps if t is None else np.asarray(t, float)
    m0 = np.ones(F0, bool) if mask is None else np.asarray(mask, bool)
    ef = float(pr['eval_fps']); rs = lambda X: resample(np.asarray(X, float), fps, ef)
    J = {k: rs(v) for k, v in J.items()}; t = rs(t); m = rs(m0.astype(float)) > 0.5
    R = None if R is None else {s: _orth(rs(R[s])) for s in 'LR'}
    fwd = _nrm(_gauss(heading(J['L_Hip'], J['R_Hip']), 0.05 * ef))
    floor_given = floor is not None
    out = {'eval_fps': ef, 'frames': int(m.sum()), 'profile': profile, 'feet': {}}
    idx = np.nonzero(m)[0]
    if len(idx) < 4: out['verdict'] = 'n/a'; return out
    a, b = idx[0], idx[-1] + 1; win = max(2, int(round(pr['swing_window_s'] * ef)))
    for s in 'LR':
        A, T = J[s + '_Ankle'], J[s + '_Toe']
        dv = T - A; hfrac = np.linalg.norm(dv[:, [0, 2]], axis=1) / np.maximum(np.linalg.norm(dv, axis=1), 1e-9)
        # judge yaw only where it is defined: the foot near the floor AND not pointing steeply up/down (a kicked-back or pointed foot's
        # ground projection flips direction; that is not a turn-out)
        fl_s = min(floor, float(np.percentile(A[:, 1], 2))) if floor_given else float(np.percentile(A[:, 1], 2))   # each foot's own floor
        sp = splay(A, T, fwd, s); low = ((A[:, 1] - fl_s) < pr['airborne_m']) & (hfrac > pr.get('min_flat_frac', 0.6))
        d = T - A; d[:, 1] = 0; d = _nrm(d); wy = np.degrees(np.unwrap(np.arctan2(d[:, 0], d[:, 2])))   # world yaw of the foot
        outward = 1.0 if s == 'L' else -1.0
        sw, sw_t = 0.0, None
        for i in range(a, b):
            j = min(b, i + win)
            if not low[i:j].all(): continue
            dd = max(np.max((wy[i:j] - wy[i]) * outward), np.max(sp[i:j] - sp[i]))   # world turn-out, or turn-out vs the pelvis
            if dd > sw: sw, sw_t = float(dd), float(t[i])
        Rf = foot_frames(A, T, fwd, None if R is None else R[s])
        fl, jerk, spd = flutter(Rf, ef, pr['flutter_window_s'], pr['flutter_speed_floor_dps'])
        tw = knee_foot_twist(J[s + '_Hip'], J[s + '_Knee'], A, T, s) if s + '_Knee' in J else np.full(len(A), np.nan)
        tw[~low] = np.nan
        spm = np.where(low, sp, np.nan)[a:b]; flw = fl[a:max(a + 1, b - int(round(pr['flutter_window_s'] * ef)) + 1)]; tww = tw[a:b]
        dur = (b - a) / ef
        f = {'splay_max_deg': float(np.nanmax(spm)) if np.isfinite(spm).any() else None,
             'splay_max_t': float(t[a + int(np.nanargmax(spm))]) if np.isfinite(spm).any() else None,
             'swing_deg': sw, 'swing_t': sw_t,
             'flutter_deg': float(flw.max()), 'flutter_t': float(t[a + int(np.argmax(flw))]),
             'jerk_max_deg': float(jerk[a:b].max()),
             'twist_deg': float(np.nanmax(np.abs(tww))) if np.isfinite(tww).any() else None,
             'twist_t': float(t[a + int(np.nanargmax(np.abs(tww)))]) if np.isfinite(tww).any() else None,
             'ang_speed_p99_dps': float(np.percentile(spd[a:b], 99))}
        v = {'flutter': _grade(f['flutter_deg'], th['flutter_deg' if profile == 'planted' else 'flutter_dance_deg'])}
        if profile == 'planted':   # dance pivots / spins legitimately turn feet vs pelvis and knee: reported, not graded
            v['twist'] = _grade(f['twist_deg'], th['knee_foot_twist_deg'])
            v['swing'] = _grade(f['swing_deg'], th['swing_deg']); v['splay'] = _grade(f['splay_max_deg'], th['splay_deg'])
        f['verdict'] = v; out['feet'][s] = f
    order = {'PASS': 0, 'n/a': 0, 'WARN': 1, 'FAIL': 2}
    out['verdict'] = max([x for f in out['feet'].values() for x in f['verdict'].values()] or ['PASS'], key=lambda x: order[x])
    out['thresholds'] = th; out['params'] = pr
    return out
