"""(i) gait: is a WALK weighted like a real walk? (plugin key 'gait'; result R['i_gait'][character])

Per character (all, or the project's qa.gait.characters) over its present span (or qa.gait.windows[id] = [[t0, t1], ...], the
first window is used): resample joints to 120 Hz, gaitlib.analyse (Zeni gait events, body-facing frame), then grade the stride
medians against real-walk bands (qa/thresholds.json "gait": bands ok / fail, cadence_vs_speed). Too few steps -> SKIP.
Also reports (INFO) a heel/toe-phase-aware foot drift (drift within the heel-down phase and within the toe phase separately, the
candidate replacement for the core feet-slide pivot; see thresholds.json debt.feet_heel_toe_roll).
Only meaningful for ordinary walking: list choreographed / dancing characters out via qa.gait.characters, or qa.disable ['gait'].
"""
import numpy as np
from .. import gaitlib as GL

KEY = 'gait'
RESULT_KEY = 'i_gait'
GT = {}
SEL = {}


def configure(cfg):
    global GT, SEL
    GT = cfg.T.get('gait', {}); SEL = cfg.section('gait')
    GL.YAW_MAX = float(GT.get('yaw_max_deg_s', 60.0))


def _band(v, b):
    if v is None or not np.isfinite(v): return 'SKIP'
    lo, hi = b['ok']; flo, fhi = b.get('fail', b['ok'])
    if lo <= v <= hi: return 'PASS'
    return 'WARN' if flo <= v <= fhi else 'FAIL'


def _worst(ss):
    o = {'PASS': 0, 'SKIP': 0, 'INFO': 0, 'WARN': 1, 'FAIL': 2}
    return max(ss, key=lambda s: o[s]) if ss else 'SKIP'


def phase_drift(names, P):
    """per ground phase (heel within 1.5 cm / toe within 1.2 cm of its floor): horizontal drift of the planted point, summed
    separately within heel and toe sub-phases (a heel-to-toe roll is not drift). cm per phase."""
    out = []
    for s in ('Left', 'Right'):
        A = P[:, names.index(s + 'Foot')]; T = P[:, names.index(s + 'ToeBase')]
        ha = A[:, 1] - np.percentile(A[:, 1], 3); ht = T[:, 1] - np.percentile(T[:, 1], 3)
        heel = ha < 0.015; toe = (ht < 0.012) & ~heel
        pt = np.where(heel[:, None], A, T); low = heel | toe
        for a, b in GL.runs(low):
            if b - a < 12: continue
            seg = pt[a:b][:, [0, 2]]; sw = np.where(np.diff(heel[a:b].astype(int)) != 0)[0]; d = 0; prev = 0
            for c in list(sw + 1) + [b - a]:
                d += np.linalg.norm(seg[c - 1] - seg[prev]); prev = c
            out.append(d * 100)
    return np.array(out)


def analyse_char(C):
    need = ['Hips', 'Neck', 'Head', 'LeftArm', 'RightArm', 'LeftForeArm', 'RightForeArm', 'LeftHand', 'RightHand'] + \
           [s + n for s in ('Left', 'Right') for n in ('UpLeg', 'Leg', 'Foot', 'ToeBase')]
    if not C.has(*need): return {'status': 'SKIP', 'note': 'missing joints for gait'}
    win = (SEL.get('windows') or {}).get(C.id)
    ok = C.present & np.isfinite(C.P[:, [C.ix[n] for n in need]]).all((1, 2))
    if not ok.sum() > 60: return {'status': 'SKIP', 'note': 'too few samples'}
    t0, t1 = (win[0] if win else (C.t[ok][0], C.t[ok][-1]))
    tt = np.arange(t0, t1 + 1e-9, 1 / GL.FS); m = ok & (C.t >= t0 - 0.02) & (C.t <= t1 + 0.02)
    names = [n for n in C.names if n in need or n == 'HeadTop_End' or n == 'Spine2']
    R = np.stack([np.stack([np.interp(tt, C.t[m], C.P[m, C.ix[n], k]) for k in range(3)], -1) for n in names], 1)
    res, _curves = GL.analyse(C.id, names, tt, R, None)
    out = {'window_s': [round(float(t0), 3), round(float(t1), 3)], 'n_steps': res.get('n_steps', 0)}
    if res.get('n_steps', 0) < int(GT.get('min_steps', 4)):
        out.update(status='SKIP', note=f"{res.get('n_steps', 0)} steps < min_steps (not walking in this window?)"); return out
    rows = {}
    for k, b in (GT.get('bands') or {}).items():
        v = res.get(k); v = float(v) if v is not None else None
        rows[k] = {'value': None if v is None or not np.isfinite(v) else round(v, 3), 'ok': b['ok'], 'status': _band(v, b)}
    cv = GT.get('cadence_vs_speed')
    if cv and np.isfinite(res.get('speed', np.nan)):
        pts = np.array(cv['points'], float); exp = float(np.interp(res['speed'], pts[:, 0], pts[:, 1])); rel = abs(res['cadence'] - exp) / exp
        rows['cadence_vs_speed'] = {'value': round(float(res['cadence']), 1), 'expected_spm': round(exp, 1), 'speed_mps': round(float(res['speed']), 3),
                                    'rel_dev': round(rel, 3), 'status': 'PASS' if rel <= cv['warn_rel'] else 'WARN' if rel <= cv['fail_rel'] else 'FAIL'}
    out['bands'] = rows
    out['metrics'] = {k: (round(float(v), 4) if isinstance(v, (int, float)) and np.isfinite(v) else v) for k, v in res.items() if k not in ('steps', 'label')}
    dr = phase_drift(names, R)
    if len(dr): out['phase_drift_cm'] = {'phases': int(len(dr)), 'median': round(float(np.median(dr)), 2), 'p90': round(float(np.percentile(dr, 90)), 2),
                                         'max_cm': round(float(dr.max()), 2), 'status': 'INFO'}
    out['status'] = _worst([r['status'] for r in rows.values()])
    return out


def scene(chars, props, d, ctx):
    sel = SEL.get('characters')
    return {RESULT_KEY: {C.id: analyse_char(C) for C in chars if sel is None or C.id in sel}}


def md(R):
    G = R.get(RESULT_KEY)
    if not G: return []
    L = ['## (i) gait vs real walks (qa/thresholds.json "gait")', '']
    keys = sorted({k for g in G.values() for k in (g.get('bands') or {})})
    L += ['| item | ' + ' | '.join(G) + ' |', '|---|' + '---|' * len(G)]
    L.append('| status (steps) | ' + ' | '.join(f"{g['status']} ({g.get('n_steps', 0)})" + (f" {g['note']}" if g.get('note') else '') for g in G.values()) + ' |')
    for k in keys:
        L.append(f'| {k} | ' + ' | '.join((f"{g['bands'][k]['status']} {g['bands'][k]['value']}" + (f" (exp {g['bands'][k]['expected_spm']})" if 'expected_spm' in g['bands'][k] else '')) if k in (g.get('bands') or {}) else '-' for g in G.values()) + ' |')
    L.append('| phase-aware foot drift cm med/p90/max (INFO) | ' + ' | '.join((lambda q: f"{q['median']}/{q['p90']}/{q['max_cm']}" if q else '-')(g.get('phase_drift_cm')) for g in G.values()) + ' |')
    return L + ['']


def compare_rows(Rs, labs):
    ids = sorted({c for R in Rs for c in (R.get(RESULT_KEY) or {})})
    L = []
    for c in ids:
        L.append(f'| {c} gait (i) | ' + ' | '.join((lambda g: f"{g['status']} cad {g.get('bands', {}).get('cadence_vs_speed', {}).get('value', '-')}, knee@HS {g.get('bands', {}).get('knee_hs', {}).get('value', '-')}" if g else '-')((R.get(RESULT_KEY) or {}).get(c)) for R in Rs) + ' |')
    return L
