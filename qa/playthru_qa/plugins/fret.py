"""(j) fret hold: fretting-hand checks per frame (plugin key 'fret'; result R['j_fret'][character]); engine-neutral.

Runs when the project sets qa.fret {guitars, chords, cast[, from_s]} and a character carries extra.fret in the dump.
Needs, per guitarist: characters[id].extra.fret {labels, pos (world sample points of the fretting-hand skin: tip_<Finger>, mid_*,
palm, skin), chord, guitar, targets, thumb_style, side}; the owner's guitar prop with frame points g_origin/g_xtip/g_ytip/g_ztip;
joints <side>ForeArm + extra.hand <side>Hand/Index1/Middle1/Pinky1. Geometry: guitars.json (fretboard per instrument), chords.json
(finger -> [string, fret]), cast.json (character -> guitar, chord, hand).
Rows: tips on strings (soft-lowest point of each pressing finger's tip pad vs its string, behind its fret), neck penetration (any
hand sample inside the neck/board solid), palm gap, thumb behind/over the neck, wrist flex/deviation vs the forearm, rigidity (hand
points vs the guitar over the shot). Thresholds: qa/thresholds.json "fret" ([PASS limit, WARN limit]; *_min = higher is better).
Multi-run table (before/after): qa/tools/fret_report.py label=dump.json ...
"""
import json, os
import numpy as np
from ..fretlib import frets_x, board_half_w, neck_sdf

KEY = 'fret'
RESULT_KEY = 'j_fret'
FTH = {'tips_p95_mm': (4, 10), 'pen_p95_mm': (1, 3), 'palm_gap_p5_mm_min': (3, 0), 'thumb_placed_pct_min': (95, 80),
       'wrist_flex_p95_deg': (30, 45), 'wrist_dev_abs_p95_deg': (25, 35), 'rigid_p95_mm': (1.5, 5)}
FILES = {}        # guitars / chords / cast json paths (project qa.fret)
T_FROM = -np.inf  # qa.fret.from_s (null = whole dump)
FINGERS = ['Index', 'Middle', 'Ring', 'Pinky']


def configure(cfg):
    global FTH, FILES, T_FROM
    FTH = dict(FTH); FTH.update(cfg.th('fret')); s = cfg.section('fret')
    FILES = {k: cfg.path(s[k]) for k in ('guitars', 'chords', 'cast') if s.get(k)}
    T_FROM = s.get('from_s') if s.get('from_s') is not None else -np.inf


def scene(chars, props, d, ctx):
    if len(FILES) < 3 or not any((c.get('extra') or {}).get('fret') for c in d['characters'].values()): return {}
    raw = json.load(open(ctx.get('path')))          # unwindowed copy (core prepare() blanks samples outside --from/--to and at cuts)
    out = analyse(raw, T_FROM)
    for r in out.values(): r['status'] = _worst(r['grades'].values())
    return {RESULT_KEY: out}


def _worst(ss):
    o = {'PASS': 0, 'n/a': 0, 'WARN': 1, 'FAIL': 2}
    return max(ss, key=lambda s: o[s]) if ss else 'PASS'


def grade(v, ok, warn, higher_better=False):
    if v is None or not np.isfinite(v): return 'n/a'
    if higher_better: return 'PASS' if v >= ok else ('WARN' if v >= warn else 'FAIL')
    return 'PASS' if v <= ok else ('WARN' if v <= warn else 'FAIL')


def softlow(P, ax, tau=0.0015):
    s = P @ ax; w = np.exp(-(s - s.min()) / tau); w /= w.sum(); return w @ P


def analyse(dump, t_from=None, files=None):
    """dump: path or raw (json-loaded) bakeoff-pose-v1 dict"""
    t_from = T_FROM if t_from is None else t_from; files = files or FILES
    d = json.load(open(dump)) if isinstance(dump, str) else dump; out = {}
    GG = json.load(open(files['guitars'])); CH = json.load(open(files['chords'])); CAST = json.load(open(files['cast']))
    for h, c in d['characters'].items():
        fr = c.get('extra', {}).get('fret')
        if not fr: continue
        cc = CAST.get(h, {}); chn = cc.get('chord', fr['chord'])          # score every run against the CURRENT cast chord
        G = GG[cc.get('guitar', fr['guitar'])]; chord = CH[chn]; side = fr.get('side', 'Left')
        pr = [p for p in d['props'].values() if p.get('owner') == h][0]
        nm = pr['points']['names']; PP = np.array(pr['points']['pos'], dtype=float)
        o = PP[:, nm.index('g_origin')]; X = (PP[:, nm.index('g_xtip')] - o) / 0.1; Y = (PP[:, nm.index('g_ytip')] - o) / 0.1; Z = (PP[:, nm.index('g_ztip')] - o) / 0.1
        t = np.array(c['t']); labels = np.array(fr['labels'])
        rows = [r for r in fr['pos']]
        ok = np.array([len(r) == len(labels) and r[0][0] is not None for r in rows]) & (t >= t_from)
        idx = np.where(ok)[0]
        W = np.array([rows[i] for i in idx], float)                      # (F, N, 3) world
        Pg = np.einsum('fnk,fk->fn', W - o[idx, None], X[idx])[..., None]
        Pg = np.concatenate([Pg, np.einsum('fnk,fk->fn', W - o[idx, None], Y[idx])[..., None], np.einsum('fnk,fk->fn', W - o[idx, None], Z[idx])[..., None]], 2)
        F = len(idx); res = {'frames': F, 'chord': chn, 'guitar': fr['guitar'], 'on': fr.get('on')}
        # tips
        tip_err = {}
        for f, (s, k) in chord['fingers'].items():
            sel = labels == 'tip_' + f
            xf = frets_x(G, k); xp = frets_x(G, k - 1); lo, hi = xf + 0.002, xf + 0.7 * (xp - xf)
            st = G['strings'][str(s)]; e = []
            for i in range(F):
                cpt = softlow(Pg[i][sel], np.array([0, 0, 1.0]))
                xv = max(0.0, cpt[0] - hi, lo - cpt[0])
                e.append(np.sqrt(xv ** 2 + (cpt[1] - st['y']) ** 2 + (cpt[2] - (st['z_top'] - 0.0004)) ** 2) * 1000)
            tip_err[f] = np.array(e)
        allt = np.max(np.stack(list(tip_err.values())), 0)
        res['tip_mm'] = {f: [round(float(np.median(v)), 1), round(float(np.percentile(v, 95)), 1)] for f, v in tip_err.items()}
        res['tip_worst_p95'] = round(float(np.percentile(allt, 95)), 1)
        # penetration (whole hand sample set), palm gap
        sdf = neck_sdf(G, Pg.reshape(-1, 3)).reshape(F, -1)
        pen = np.maximum(0.0, -sdf.min(1)) * 1000
        res['pen_mm'] = [round(float(np.median(pen)), 2), round(float(np.percentile(pen, 95)), 2), round(float(pen.max()), 2)]
        thumb_l = labels == 'tip_Thumb'
        res['thumb_pen_mm_p95'] = round(float(np.percentile(np.maximum(0, -sdf[:, thumb_l].min(1)) * 1000, 95)), 2)
        palm = labels == 'palm'
        pg = sdf[:, palm].min(1) * 1000; res['palm_gap_mm'] = [round(float(np.percentile(pg, 5)), 1), round(float(np.median(pg)), 1)]
        # thumb behind / over the neck: tip pad centre beside the neck back (z below the board, y within the neck +- 1.5 cm) or over the bass edge
        th = Pg[:, thumb_l].mean(1); hw = board_half_w(G, th[:, 0])
        behind = (th[:, 2] < G['board']['z_top'] - 0.004) & (th[:, 1] > -hw + 0.002) & (th[:, 1] < hw + 0.02) & (th[:, 2] > G['neck']['z_back'] - 0.03)
        res['thumb_placed_pct'] = round(float(behind.mean() * 100), 1)
        # rigidity in the guitar frame
        med = np.median(Pg, 0); dev = np.linalg.norm(Pg - med, axis=2).max(1) * 1000
        res['rigid_mm'] = [round(float(np.median(dev)), 2), round(float(np.percentile(dev, 95)), 2)]
        # wrist from joints
        J = c['joints']; hn = c['extra']['hand']['names']
        jp = np.array([[p if p[0] is not None else [np.nan] * 3 for p in row] for row in c['pos']], float)[idx]
        hp = np.array([[p if p[0] is not None else [np.nan] * 3 for p in row] for row in c['extra']['hand']['pos']], float)[idx]
        Wr = hp[:, hn.index(side + 'Hand')]; M1 = hp[:, hn.index(side + 'HandMiddle1')]; I1 = hp[:, hn.index(side + 'HandIndex1')]; P1 = hp[:, hn.index(side + 'HandPinky1')]
        E = jp[:, J.index(side + 'ForeArm')]
        dd = M1 - Wr; dd /= np.linalg.norm(dd, axis=1, keepdims=True); a = I1 - P1; a -= dd * np.sum(a * dd, 1, keepdims=True); a /= np.linalg.norm(a, axis=1, keepdims=True)
        n = np.cross(dd, a) if side == 'Left' else np.cross(a, dd)
        f_ = Wr - E; f_ /= np.linalg.norm(f_, axis=1, keepdims=True)
        flex = -np.degrees(np.arctan2(np.sum(f_ * n, 1), np.sum(f_ * dd, 1))); devw = np.degrees(np.arctan2(np.sum(f_ * a, 1), np.sum(f_ * dd, 1)))
        res['wrist_flex'] = [round(float(np.median(flex)), 1), round(float(np.percentile(flex, 95)), 1)]
        res['wrist_dev_abs_p95'] = round(float(np.percentile(np.abs(devw), 95)), 1)
        res['grades'] = {'tips': grade(res['tip_worst_p95'], *FTH['tips_p95_mm']), 'pen': grade(res['pen_mm'][1], *FTH['pen_p95_mm']),
                         'palm': grade(res['palm_gap_mm'][0], *FTH['palm_gap_p5_mm_min'], True),
                         'thumb': grade(res['thumb_placed_pct'], *FTH['thumb_placed_pct_min'], True), 'wrist_flex': grade(res['wrist_flex'][1], *FTH['wrist_flex_p95_deg']),
                         'wrist_dev': grade(res['wrist_dev_abs_p95'], *FTH['wrist_dev_abs_p95_deg']), 'rigid': grade(res['rigid_mm'][1], *FTH['rigid_p95_mm'])}
        out[h] = res
    return out


def table(runs):
    L = ['| character | run | chord | tips on strings p95 mm (median per finger) | neck pen. mm med/p95/max (thumb p95) | palm gap p5 mm | thumb behind/over % | wrist flex med/p95 deg (|dev| p95) | rigid p95 mm |',
         '|---|---|---|---|---|---|---|---|---|']
    for h in sorted({h for r in runs.values() for h in r}):
        for lab, r in runs.items():
            if h not in r: continue
            x = r[h]; g = x['grades']
            tips = ', '.join(f'{f[0]} {v[0]}' for f, v in x['tip_mm'].items())
            L.append(f"| {h} | {lab} | {x['chord']} | **{x['tip_worst_p95']}** {g['tips']} ({tips}) | {x['pen_mm'][0]}/{x['pen_mm'][1]}/{x['pen_mm'][2]} {g['pen']} ({x['thumb_pen_mm_p95']}) | "
                     f"{x['palm_gap_mm'][0]} {g['palm']} | {x['thumb_placed_pct']} {g['thumb']} | {x['wrist_flex'][0]}/{x['wrist_flex'][1]} {g['wrist_flex']} ({x['wrist_dev_abs_p95']} {g['wrist_dev']}) | "
                     f"{x['rigid_mm'][1]} {g['rigid']} |")
    return '\n'.join(L)


def md(R):
    F = R.get(RESULT_KEY)
    if not F: return []
    return ['## (j) fret hold (qa/thresholds.json "fret")', '', table({R.get('config') or 'run': F}), '']


def compare_rows(Rs, labs):
    ids = sorted({c for R in Rs for c in (R.get(RESULT_KEY) or {})}); L = []
    for c in ids:
        L.append(f'| {c} fret hold (j) tips p95 mm / wrist flex p95 | ' + ' | '.join((lambda x: f"{x['tip_worst_p95']} / {x['wrist_flex'][1]} {x.get('status')}" if x else '-')((R.get(RESULT_KEY) or {}).get(c)) for R in Rs) + ' |')
    return L
