"""guitar playing checks (plugin key 'guitar') (hands on the instrument), per frame. Called from check.py (section g_guitar).

Needs, per guitar prop: points g_origin/g_xtip/g_ytip/g_ztip (guitar-local frame: +X neck, +Y bass side, +Z top) and
`guitar_shape` (body ellipse + slab, neck capsule, strum zone, string height; metres in that frame), `fretting_hand`,
`strumming_hand`, optional `free_windows` {hand: [[t0, t1]]} (hand allowed off the guitar, e.g. a throw-and-catch).
Per character (owner): extra.hand {names, pos[T][K][3]} with <Side>Hand + finger joints (Mixamo). Older files without these
are reported as 'skipped'.

Checks (WARN / FAIL thresholds: qa/thresholds.json "guitar"; arm rows: "arm_ergonomics"):
- fret_gap_m: fretting palm surface point -> neck surface (neck axis distance - neck radius); palm must hold the neck.
- fret_palm_deg: angle between the fretting palm normal and the direction palm -> neck axis (palm faces the neck).
- strum_gap_m: pick point (between thumb tip and index middle joint) -> strum zone box over the strings.
- strum_palm_deg: angle between the strumming palm normal and the guitar top's inward normal (palm faces the strings).
- pen_body_m / pen_neck_m: forearm + hand capsules (core radius) into the guitar body slab / neck capsule, per arm. The fretting
  hand's own palm may touch the neck (allowance) but not pass through it.
- straight_arm: elbow flexion < 10 deg or reach > 98.5% of upper + fore arm while gripping (= IK target out of reach).
- torso: guitar back vs the owner's torso surface (Hips/Spine*): penetration depth and air gap (guitar should rest on the belly).
- finger curl: median flexion of the fretting / strumming fingers (mitten = no curl).
"""
import numpy as np
from .. import arm_posture as AP

KEY = 'guitar'
RESULT_KEY = 'g_guitar'
GTH = {}                # thresholds.json "guitar" (set by configure)
ARM_T0 = None           # project qa.guitar.arm_checks_from_s: arm ergonomics only from this song time (before: standing / blend-in)
STRAIGHT_FLEX_DEG = 10.0
STRAIGHT_REACH = 0.985


def configure(cfg):
    global GTH, ARM_T0, STRAIGHT_FLEX_DEG, STRAIGHT_REACH
    GTH = cfg.th('guitar'); STRAIGHT_FLEX_DEG = GTH.pop('straight_flex_deg', 10.0); STRAIGHT_REACH = GTH.pop('straight_reach', 0.985)
    ARM_T0 = cfg.section('guitar').get('arm_checks_from_s')
    AP.configure(cfg)


def scene(chars, props, d, ctx):
    return {RESULT_KEY: check_guitars(chars, props, d)}
FINGERS = ('Index', 'Middle', 'Ring', 'Pinky')


def _unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-9)


def _ang(a, b):
    return np.degrees(np.arccos(np.clip((_unit(a) * _unit(b)).sum(-1), -1, 1)))


def _status(v, th, higher_bad=True):
    if v is None or not np.isfinite(v): return 'PASS'
    w, f = th
    if higher_bad: return 'FAIL' if v >= f else 'WARN' if v >= w else 'PASS'
    return 'FAIL' if v <= f else 'WARN' if v <= w else 'PASS'


def _worst(*ss):
    o = {'PASS': 0, 'INFO': 0, 'SKIP': 0, 'WARN': 1, 'FAIL': 2}
    return max(ss, key=lambda s: o[s]) if ss else 'PASS'


def _runs(mask):
    m = np.r_[False, np.asarray(mask, bool), False]; d = np.diff(m.astype(int))
    return list(zip(np.where(d == 1)[0], np.where(d == -1)[0] - 1))


def _series(v, t, ok, th, higher_bad=True):
    """per-frame metric -> summary (median, p95, worst + time, frames over warn / fail, events)"""
    v = np.where(ok, v, np.nan)
    if not np.isfinite(v).any(): return {'status': 'PASS', 'n': 0}
    k = int(np.nanargmax(v) if higher_bad else np.nanargmin(v))
    over_w = (v >= th[0]) if higher_bad else (v <= th[0]); over_f = (v >= th[1]) if higher_bad else (v <= th[1])
    over_w = np.nan_to_num(over_w, nan=0).astype(bool) & np.isfinite(v); over_f = np.nan_to_num(over_f, nan=0).astype(bool) & np.isfinite(v)
    n = int(np.isfinite(v).sum())
    # status from the p95 (one bad frame is a WARN, a sustained problem FAILs)
    p = float(np.nanpercentile(v, 95 if higher_bad else 5))
    st = _status(p, th, higher_bad)
    if st == 'PASS' and over_w.any(): st = 'WARN'
    return {'median': round(float(np.nanmedian(v)), 3), 'p95': round(p, 3), 'worst': round(float(v[k]), 3), 't': round(float(t[k]), 3),
            'n': n, 'frames_over_warn': int(over_w.sum()), 'frames_over_fail': int(over_f.sum()),
            'pct_over_warn': round(100.0 * over_w.sum() / max(n, 1), 1), 'pct_over_fail': round(100.0 * over_f.sum() / max(n, 1), 1),
            'events': [[round(float(t[a]), 3), round(float(t[b]), 3)] for a, b in _runs(over_w)[:10]], 'status': st}


def _seg_seg(p1, q1, p2, q2):
    d1 = q1 - p1; d2 = q2 - p2; r = p1 - p2
    a = (d1 * d1).sum(-1); e = (d2 * d2).sum(-1); f = (d2 * r).sum(-1); c = (d1 * r).sum(-1); b = (d1 * d2).sum(-1); den = a * e - b * b
    s = np.where(den > 1e-12, np.clip((b * f - c * e) / np.maximum(den, 1e-12), 0, 1), 0.0)
    tt = (b * s + f) / np.maximum(e, 1e-12)
    s = np.where(tt < 0, np.clip(-c / np.maximum(a, 1e-12), 0, 1), np.where(tt > 1, np.clip((b - c) / np.maximum(a, 1e-12), 0, 1), s))
    tt = np.clip(tt, 0, 1)
    return np.linalg.norm(p1 + d1 * s[..., None] - (p2 + d2 * tt[..., None]), axis=-1)


def _pt_seg(p, a, b):
    ab = b - a; l2 = np.maximum((ab * ab).sum(-1), 1e-12); u = np.clip(((p - a) * ab).sum(-1) / l2, 0, 1)
    return p - (a + ab * u[..., None]), u


def _local(P, O, R):
    """world points P [T,...,3] -> guitar-local (R [T,3,3] rows = local axes in world)"""
    sh = P.shape; Q = (P - O.reshape((sh[0],) + (1,) * (len(sh) - 2) + (3,))).reshape(sh[0], -1, 3)
    return np.einsum('tij,tnj->tni', R, Q).reshape(sh)


def _body_depth(L, r, B):
    """capsule-ish depth of points L [...,3] (guitar-local) with radius r into the body: ellipse footprint (a, b around cx) x slab z0..z1"""
    x = (L[..., 0] - B['cx']) / B['a']; y = L[..., 1] / B['b']; e = np.sqrt(x * x + y * y)
    rim = np.maximum(e - 1.0, 0.0) * min(B['a'], B['b'])                   # approx distance outside the rim
    zc = 0.5 * (B['z0'] + B['z1']); hz = 0.5 * (B['z1'] - B['z0'])
    dz = np.abs(L[..., 2] - zc) - hz                                       # > 0 outside the slab
    inside = (rim <= 0) & (dz <= 0)
    dist = np.sqrt(rim ** 2 + np.maximum(dz, 0) ** 2)
    return np.where(inside, r - dz, r - dist)                              # inside: r + depth into slab




def check_guitars(chars, props, doc=None):
    out = {}
    byid = {c.id: c for c in chars}
    for p in props:
        if p.get('kind') != 'guitar': continue
        pid = p['_id']; C = byid.get(p.get('owner'))
        names = p['points']['names']; S = p.get('guitar_shape') or {}
        hx = (C.c.get('extra') or {}).get('hand') if C is not None else None
        need = ('g_origin', 'g_xtip', 'g_ytip', 'g_ztip')
        if C is None or not S or not hx or not all(n in names for n in need):
            out[pid] = {'status': 'SKIP', 'note': 'needs guitar frame points + guitar_shape + owner extra.hand (see qa/README.md: guitar props)'}
            continue
        r = {'owner': C.id}
        t = C.t
        pi = np.clip(np.searchsorted(p['t'], t), 0, len(p['t']) - 1)
        PP = np.asarray(p['points']['pos'], float)[pi]
        g = lambda n: PP[:, names.index(n)]
        O = g('g_origin'); X = _unit(g('g_xtip') - O); Y = _unit(g('g_ytip') - O); Z = _unit(g('g_ztip') - O)
        R = np.stack([X, Y, Z], 1)
        hn = list(hx['names']); HP = np.asarray(np.where(np.array(hx['pos'], dtype=object) == None, np.nan, hx['pos']), float)  # noqa: E711
        h = lambda n: HP[:, hn.index(n)] if n in hn else None
        ok0 = C.present & np.isfinite(O).all(1)
        free = p.get('free_windows') or {}

        def held(hand):
            m = ok0.copy()
            for a, b in free.get(hand, []): m &= ~((t >= a) & (t <= b))
            return m

        def palm(side):
            w = h(side + 'Hand'); i1 = h(side + 'HandIndex1'); m1 = h(side + 'HandMiddle1'); p1 = h(side + 'HandPinky1')
            d = _unit(m1 - w); a = _unit(i1 - p1)
            n = _unit(np.cross(a, d) if side == 'Right' else np.cross(d, a))
            c = 0.5 * w + 0.5 * (i1 + m1 + p1) / 3.0
            return c, n, d
        fr = p.get('fretting_hand', 'LeftHand'); sr = p.get('strumming_hand', 'RightHand')
        fs = fr.replace('Hand', ''); ss = sr.replace('Hand', '')
        N = S['neck']; B = S['body']; Z0 = S['strum_zone']
        # neck axis (world)
        na = O + X * N['x0'] + Z * N['zc']; nb = O + X * N['x1'] + Z * N['zc']
        # --- fretting hand
        c, n, d = palm(fs); okf = held(fr)
        surf = c + n * 0.012                                                # palm skin
        v, u = _pt_seg(surf, na, nb)
        gap = np.linalg.norm(v, axis=-1) - N['r']
        r['fret_gap_m'] = _series(np.maximum(gap, 0), t, okf, GTH['fret_gap_m'])
        r['fret_palm_deg'] = _series(_ang(n, -v), t, okf, GTH['fret_palm_deg'])
        cl = _local(c, O, R)
        r['fret_pos_x_m'] = {'median': round(float(np.nanmedian(np.where(okf, cl[:, 0], np.nan))), 3),
                             'range': [round(float(np.nanmin(np.where(okf, cl[:, 0], np.nan))), 3), round(float(np.nanmax(np.where(okf, cl[:, 0], np.nan))), 3)]}
        # --- strumming hand: pick between thumb tip and index middle joint
        th3 = h(ss + 'HandThumb3'); ix2 = h(ss + 'HandIndex2')
        pick = 0.5 * (th3 + ix2) if th3 is not None and ix2 is not None else palm(ss)[0]
        L = _local(pick, O, R); oks = held(sr)
        zs = S.get('strings_z', B['z1'])
        dx = np.maximum(np.maximum(Z0['x0'] - L[:, 0], L[:, 0] - Z0['x1']), 0)
        dy = np.maximum(np.abs(L[:, 1]) - Z0['y'], 0)
        dzz = np.maximum(np.maximum(zs - 0.01 - L[:, 2], L[:, 2] - (zs + 0.05)), 0)
        r['strum_gap_m'] = _series(np.sqrt(dx ** 2 + dy ** 2 + dzz ** 2), t, oks, GTH['strum_gap_m'])
        cs, ns, ds = palm(ss)
        r['strum_palm_deg'] = _series(_ang(ns, -Z), t, oks, GTH['strum_palm_deg'])
        r['strum_pick_local_median'] = [round(float(np.nanmedian(np.where(oks, L[:, k], np.nan))), 3) for k in range(3)]
        # --- penetration (forearm + hand capsules, 9 samples each, core radius 0.7 r)
        for side in ('Left', 'Right'):
            fa = C.j(side + 'ForeArm'); hd = C.j(side + 'Hand'); m1 = h(side + 'HandMiddle1')
            if m1 is None: m1 = hd + _unit(hd - fa) * 0.08
            rf = 0.7 * C.r(side + 'ForeArm'); rh = 0.7 * C.r(side + 'Hand')
            s9 = np.linspace(0, 1, 9)[None, :, None]
            segF = fa[:, None] + (hd - fa)[:, None] * s9; segH = hd[:, None] + (m1 - hd)[:, None] * s9
            LF = _local(segF, O, R); LH = _local(segH, O, R)
            dbF = _body_depth(LF, rf, B).max(1); dbH = _body_depth(LH, rh, B).max(1)
            dnF = rf + N['r'] - _seg_seg(fa, hd, na, nb); dnH = rh + N['r'] - _seg_seg(hd, m1, na, nb)
            hand = side + 'Hand'; okh = ok0
            if hand == fr: dnH = dnH - (N['r'] + rh) * 0.6         # fretting palm wraps the neck: contact allowed, passing through is not
            if hand == sr: dbH = dbH - 0.01                         # strumming palm heel may brush the top / bridge
            r[f'pen_body_{side}ForeArm_m'] = _series(np.maximum(dbF, 0), t, okh, GTH['pen_m'])
            r[f'pen_body_{side}Hand_m'] = _series(np.maximum(dbH, 0), t, okh, GTH['pen_m'])
            r[f'pen_neck_{side}ForeArm_m'] = _series(np.maximum(dnF, 0), t, okh, GTH['pen_m'])
            r[f'pen_neck_{side}Hand_m'] = _series(np.maximum(dnH, 0), t, okh, GTH['pen_m'])
            # straight arm while gripping
            ar = C.j(side + 'Arm'); flex = _ang(fa - ar, hd - fa)
            reach = np.linalg.norm(hd - ar, axis=-1) / np.maximum(np.linalg.norm(fa - ar, axis=-1) + np.linalg.norm(hd - fa, axis=-1), 1e-6)
            okg = held(hand)
            st = okg & ((flex < STRAIGHT_FLEX_DEG) | (reach > STRAIGHT_REACH))
            r[f'straight_{side}'] = {'samples': int(st.sum()), 'pct': round(100.0 * st.sum() / max(okg.sum(), 1), 1),
                                    'min_flex_deg': round(float(np.nanmin(np.where(okg, flex, np.nan))), 1) if okg.any() else None,
                                    'median_flex_deg': round(float(np.nanmedian(np.where(okg, flex, np.nan))), 1) if okg.any() else None,
                                    'max_reach': round(float(np.nanmax(np.where(okg, reach, np.nan))), 3) if okg.any() else None,
                                    'events': [[round(float(t[a]), 3), round(float(t[b]), 3)] for a, b in _runs(st)[:10]],
                                    'status': _status(int(st.sum()), GTH['straight_samples'])}
            # finger curl (median over fingers of the summed flexion at joints 2 and 3)
            curls = []
            for f in FINGERS:
                a1, a2, a3 = h(side + f'Hand{f}1'), h(side + f'Hand{f}2'), h(side + f'Hand{f}3')
                if a1 is None or a2 is None or a3 is None: continue
                curls.append(_ang(a1 - hd, a2 - a1) + _ang(a2 - a1, a3 - a2))
            if curls:
                cv = np.nanmedian(np.stack(curls, 1), 1); cv = np.where(ok0, cv, np.nan)
                med = float(np.nanmedian(cv))
                r[f'finger_curl_{side}_deg'] = {'median': round(med, 1), 'p10': round(float(np.nanpercentile(cv, 10)), 1), 'p90': round(float(np.nanpercentile(cv, 90)), 1),
                                               'status': _status(med, GTH['finger_curl_min_deg'], higher_bad=False)}
        # --- guitar vs owner torso surface
        sf = C.surf
        if sf is not None and len(sf['t']):
            lab = np.array(sf['labels']); m = np.isin(lab, ['Hips', 'Spine', 'Spine1', 'Spine2'])
            ts = np.asarray(sf['t']); ii = C.at(ts); okk = C.present[ii]
            pj = np.clip(np.searchsorted(p['t'], ts), 0, len(p['t']) - 1); PS = np.asarray(p['points']['pos'], float)[pj]
            Os = PS[:, names.index('g_origin')]; Rs = np.stack([_unit(PS[:, names.index(k)] - Os) for k in ('g_xtip', 'g_ytip', 'g_ztip')], 1)
            Ls = _local(np.asarray(sf['pos'], float)[:, m], Os, Rs)
            x = (Ls[..., 0] - B['cx']) / B['a']; y = Ls[..., 1] / B['b']; foot = (x * x + y * y) < 0.8 ** 2
            zr = np.where(foot & np.isfinite(Ls[..., 2]) & (Ls[..., 2] < B['z1']), Ls[..., 2], np.nan)
            srt = -np.sort(-np.nan_to_num(zr, nan=-9), axis=1); z3 = srt[:, 2]          # 3rd frontmost torso point under the body
            z3 = np.where(z3 < -8, np.nan, z3)
            pen = z3 - B['z0']; gapv = B['z0'] - z3
            r['torso_pen_m'] = _series(np.maximum(pen, 0), ts, okk, GTH['torso_pen_m'])
            r['torso_gap_m'] = _series(np.maximum(gapv, 0), ts, okk & np.isfinite(gapv), GTH['torso_gap_m'])
        # --- (strap_fix) strap on the body: floating over the shoulder / back, penetration
        if p.get('strap') and len(p['strap'].get('t', [])):
            try: r.update(_strap_rows(C, p['strap'], sf))
            except Exception as e:  # noqa: BLE001
                r['strap_error'] = repr(e)
        # --- (guitar_natural) arm ergonomics (relaxed ranges) + mechanical-motion checks: playthru_qa/arm_posture.py
        try:
            J = {n: C.j(n) for n in ['Hips', 'Spine2', 'Neck', 'LeftArm', 'LeftForeArm', 'LeftHand', 'RightArm', 'RightForeArm', 'RightHand'] if C.j(n) is not None}
            for side in ['Left', 'Right']:
                for f in ['Index1', 'Middle1', 'Pinky1']:
                    v = h(side + 'Hand' + f)
                    if v is not None: J[side + 'Hand' + f] = v
            okA = ok0 & np.isfinite(np.stack([v[:, 0] for v in J.values()], 1)).all(1) & (np.asarray(t) >= (ARM_T0 if ARM_T0 is not None else -np.inf))
            for w in (free.values() if isinstance(free, dict) else []):
                for ww in (w if w and isinstance(w[0], (list, tuple)) else [w]):
                    okA &= ~((np.asarray(t) >= ww[0] - 0.05) & (np.asarray(t) <= ww[1] + 0.1))
            r.update(AP.qa_rows(J, np.asarray(t, float), okA))
        except Exception as e:  # noqa: BLE001
            r['arm_error'] = repr(e)
        r['status'] = _worst(*[v['status'] for v in r.values() if isinstance(v, dict) and 'status' in v])
        out[pid] = r
    return out


def _strap_rows(C, ST, sf):
    """(strap_fix) strap ribbon {t, rows, pos[F][V][3], gap[F][V]} (V = samples * rows, row-major along the strap; gap = engine signed
    distance to the full CPU-skinned body surface, + outside). Zones from the owner's joints in the torso frame (origin Hips, y Hips->Spine2,
    x left): shoulder = within 7 cm (horizontal) of the LeftShoulder-LeftArm 45% point and above it - 8 cm; back = behind Spine2 by 3 cm and
    above Spine1. Without engine gaps (other dumpers) the gap is the unsigned distance to the nearest dumped torso surface point (coarse)."""
    ts = np.asarray(ST['t'], float); rows = int(ST.get('rows', 2)); P = np.asarray(ST['pos'], float); F, V, _ = P.shape; n = V // rows
    P = P.reshape(F, n, rows, 3); ctr = P[:, :, 1] if rows == 3 else P.mean(2)
    ii = C.at(ts); ok = C.present[ii]
    J = lambda k: C.j(k)[ii]
    hp = J('Hips'); y = _unit(J('Spine2') - hp)
    x = _unit(J('LeftUpLeg') - J('RightUpLeg')) + _unit(J('LeftArm') - J('RightArm')); x = _unit(x - y * (x * y).sum(-1, keepdims=True)); z = np.cross(x, y)
    R = np.stack([x, y, z], 1)
    loc = lambda q: _local(q, hp, R)
    L = loc(ctr); sh = loc(0.55 * J('LeftShoulder') + 0.45 * J('LeftArm'))[:, None]; s1 = loc(J('Spine1'))[:, None]; s2 = loc(J('Spine2'))[:, None]
    inner = np.zeros(n, bool); inner[2:n - 2] = True
    zsh = (np.hypot(L[..., 0] - sh[..., 0], L[..., 2] - sh[..., 2]) < 0.07) & (L[..., 1] > sh[..., 1] - 0.08) & inner
    zbk = (L[..., 2] < s2[..., 2] - 0.03) & (L[..., 1] > s1[..., 1]) & inner
    out = {}
    if ST.get('gap') is not None and np.asarray(ST['gap'], dtype=object).size:   # headless dumpers may write [] (no exact gaps)
        G = np.asarray(ST['gap'], float).reshape(F, n, rows); gc = G[:, :, 1] if rows == 3 else G.mean(2)
        pen = np.where(inner[None, :, None], np.maximum(-G, 0), 0).max((1, 2)); src = 'engine exact'
    else:
        lab = np.array(sf['labels']); m = np.isin(lab, ['Hips', 'Spine', 'Spine1', 'Spine2', 'Neck', 'LeftShoulder', 'RightShoulder', 'LeftArm'])
        SP = np.asarray(sf['pos'], float)[:, m]; k = np.clip(np.searchsorted(sf['t'], ts), 0, len(sf['t']) - 1)
        gc = np.stack([np.linalg.norm(ctr[f][:, None] - SP[k[f]][None], axis=-1).min(1) for f in range(F)]); pen = np.full(F, np.nan); src = 'nearest dumped surface point (coarse, unsigned)'
    shg = np.where(zsh.any(1), np.where(zsh, gc, np.inf).min(1), np.nan)
    rz = zsh | zbk; rest = np.array([np.median(np.maximum(gc[f][rz[f]], 0)) if rz[f].any() else np.nan for f in range(F)])
    out['strap_shoulder_gap_m'] = _series(shg, ts, ok & np.isfinite(shg), GTH['strap_shoulder_gap_m'])
    out['strap_rest_gap_m'] = _series(rest, ts, ok & np.isfinite(rest), GTH['strap_rest_gap_m'])
    if np.isfinite(pen).any(): out['strap_pen_m'] = _series(pen, ts, ok, GTH['strap_pen_m'])
    # (mc_wings strap C) flutter / looseness: torso-local strap centre, motion normal to the strap between consecutive dump frames
    if F >= 3:
        dt = np.diff(ts); okc = np.zeros(F, bool); okc[1:-1] = ok[1:-1] & ok[:-2] & ok[2:] & (np.abs(dt[1:] - dt[:-1]) < 0.25 * np.maximum(dt[1:], 1e-6))
        tg = np.gradient(L, axis=1); tg = tg / np.maximum(np.linalg.norm(tg, axis=-1, keepdims=True), 1e-9)
        A = np.zeros((F, n)); Vv = np.zeros((F, n)); h = np.r_[dt[:1], dt]
        A[1:-1] = (lambda a: np.linalg.norm(a - tg[1:-1] * (a * tg[1:-1]).sum(-1, keepdims=True), axis=-1))(L[:-2] - 2 * L[1:-1] + L[2:]) / np.maximum(h[1:-1, None] ** 2, 1e-9)
        Vv[1:-1] = (lambda a: np.linalg.norm(a - tg[1:-1] * (a * tg[1:-1]).sum(-1, keepdims=True), axis=-1))(L[2:] - L[:-2]) / np.maximum(2 * h[1:-1, None], 1e-9)
        jz = rz & (np.arange(n)[None, :] >= 3) & (np.arange(n)[None, :] < n - 3)
        jit = np.where(jz.any(1), np.where(jz, A, 0).max(1), np.nan); vel = np.where(jz.any(1), np.where(jz, Vv, 0).max(1), np.nan)
        out['strap_jitter_ms2'] = _series(jit, ts, okc & np.isfinite(jit), GTH['strap_jitter_ms2'])
        out['strap_vel_ms'] = _series(vel, ts, okc & np.isfinite(vel), GTH['strap_vel_ms'])
    out['strap_info'] = {'gap_source': src, 'frames': int(ok.sum()), 'frames_no_shoulder_contact_zone': int((ok & ~zsh.any(1)).sum()),
                         'back_samples_median': float(np.median(zbk.sum(1)))}
    return out


def md(R):
    G = R.get('g_guitar')
    if not G: return []
    L = ['## Guitar playing (g)', '', 'thresholds WARN/FAIL: ' + ', '.join(f'{k} {v}' for k, v in GTH.items()), '']
    for pid, r in G.items():
        L.append(f"### {pid}: {r['status']}")
        if r['status'] == 'SKIP': L += [f"- {r.get('note')}", '']; continue
        L += ['', '| metric | status | median | p95 | worst (t) | % frames > warn | % > fail | events |', '|---|---|---|---|---|---|---|---|']
        for k, v in r.items():
            if isinstance(v, dict) and 'p95' in v:
                L.append(f"| {k} | {v['status']} | {v['median']} | {v['p95']} | {v['worst']} ({v['t']}) | {v['pct_over_warn']} | {v['pct_over_fail']} | {v['events'][:4]} |")
        for k, v in r.items():
            if k.startswith('straight_'):
                L.append(f"- {k}: {v['status']} {v['samples']} samples ({v['pct']}%), flex min/median {v['min_flex_deg']}/{v['median_flex_deg']} deg, reach max {v['max_reach']}, events {v['events'][:4]}")
            if k.startswith('finger_curl_'):
                L.append(f"- {k}: {v['status']} median {v['median']} (p10 {v['p10']}, p90 {v['p90']})")
        L.append(f"- fretting palm along neck x (m): {r.get('fret_pos_x_m')}; strum pick local median {r.get('strum_pick_local_median')}")
        er = [(k, v) for k, v in r.items() if k.startswith('ergo_')]
        if er:
            L += ['', '| arm ergonomics (guitar_natural) | status | median | p5..p95 | relaxed | % frames strained |', '|---|---|---|---|---|---|']
            L += [f"| {k} | {v['status']} | {v['median']} | {v['lo']}..{v['hi']} | {v['relax']} | {v['strain_pct']} |" for k, v in er]
        mc = [(k, v) for k, v in r.items() if k.startswith('mech_')]
        if mc:
            L += ['', '| strum/fret motion (guitar_natural) | status | value | ok range |', '|---|---|---|---|']
            L += [f"| {k} | {v['status']} | {v['value']} | {v['ok_range']} |" for k, v in mc]
        if r.get('arm_error'): L.append(f"- arm checks error: {r['arm_error']}")
        if r.get('strap_info'): L.append(f"- strap (strap_fix): {r['strap_info']}")
        if r.get('strap_error'): L.append(f"- strap checks error: {r['strap_error']}")
        L.append('')
    return L


KEYS = ['fret_gap_m', 'fret_palm_deg', 'strum_gap_m', 'strum_palm_deg', 'pen_body_LeftForeArm_m', 'pen_body_RightForeArm_m', 'pen_body_RightHand_m',
        'pen_neck_LeftForeArm_m', 'pen_neck_LeftHand_m', 'pen_neck_RightForeArm_m', 'torso_pen_m', 'torso_gap_m', 'strap_shoulder_gap_m', 'strap_rest_gap_m', 'strap_pen_m', 'strap_jitter_ms2', 'strap_vel_ms']


def compare_rows(Rs, labs):
    L = []
    pids = []
    for R in Rs:
        for pid in (R.get('g_guitar') or {}):
            if pid not in pids: pids.append(pid)
    if not pids: return L
    L += ['', '## guitar playing (median / p95, % frames > warn)', '', '| item | ' + ' | '.join(labs) + ' |', '|---|' + '---|' * len(Rs)]
    for pid in pids:
        def cell(R, k):
            r = (R.get('g_guitar') or {}).get(pid)
            if not r or r.get('status') == 'SKIP' or k not in r: return '-'
            v = r[k]
            if k.startswith('straight_'): return f"{v['samples']} ({v['pct']}%) {v['status']}"
            if k.startswith('finger_curl'): return f"{v['median']} {v['status']}"
            return f"{v.get('median')} / {v.get('p95')}, {v.get('pct_over_warn')}% {v['status']}"
        for k in KEYS + ['straight_Left', 'straight_Right', 'finger_curl_Left_deg', 'finger_curl_Right_deg']:
            L.append(f'| {pid} {k} | ' + ' | '.join(cell(R, k) for R in Rs) + ' |')
    return L
