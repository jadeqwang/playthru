"""arm_report: arm posture + mechanical-motion report for a bakeoff-pose-v1 dump (instrument players), any engine.
usage: python arm_report.py <pose.json[.gz]> --characters a,b [--from T0 --to T1] [--json out.json] [--skip "a:t0,t1;b:t0,t1"]
  --skip: per-character window excluded from the stats (e.g. a hand off the instrument for a throw)
"""
import sys, json, gzip, argparse
import numpy as np
import os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from playthru_qa import arm_posture as AP

def load(path):
    f = gzip.open(path) if path.endswith('.gz') else open(path)
    return json.load(f)

def arr(v):
    return np.array([[np.nan if c is None else c for c in p] for p in v], float)

def char_J(D, hid):
    c = D['characters'][hid]; t = np.array(c['t'], float); P = c['pos']
    J = {n: arr([fr[i] for fr in P]) for i, n in enumerate(c['joints'])}
    h = c.get('extra', {}).get('hand')
    if h:
        for i, n in enumerate(h['names']): J[n] = arr([fr[i] for fr in h['pos']])
    return t, J

def guitar_G(D, hid):
    for pid, p in D.get('props', {}).items():
        if p.get('owner') == hid and p.get('kind') == 'guitar':
            nm = p['points']['names']; P = p['points']['pos']
            g = {k: arr([fr[nm.index(n)] for fr in P]) for k, n in [('o', 'g_origin'), ('x', 'g_xtip'), ('y', 'g_ytip'), ('z', 'g_ztip')] if n in nm}
            return np.array(p['t'], float), g
    return None, None

def report(D, hid, t0, t1, skip=None):
    t, J = char_J(D, hid); m = (t >= t0) & (t <= t1)
    if skip: m &= ~((t >= skip[0]) & (t <= skip[1]))
    Jm = {k: v[m] for k, v in J.items()}; tm = t[m]
    R = {'character': hid, 'window': [t0, t1]}
    for side in ['Right', 'Left']:
        A = AP.arm_angles(Jm, side)
        tg, G = guitar_G(D, hid)
        if G and len(G) == 4 and side == 'Right':
            Gm = {k: np.array([np.interp(tm, tg, v[:, i]) for i in range(3)]).T for k, v in G.items()}
            A.update(AP.elbow_in_guitar(Jm, Gm, side))
        R[side] = {k: {'med': float(np.nanmedian(v)), 'p5': float(np.nanpercentile(v, 5)), 'p95': float(np.nanpercentile(v, 95))} for k, v in A.items()}
        R[side + '_comfort'] = AP.comfort(A, side)
    # mechanical motion (strumming arm): elbow angle, forearm pitch, wrist ext; lag wrist vs forearm; cycles of the hand height
    A = AP.arm_angles(Jm, 'Right'); o, x, y, z = AP.torso_frame(Jm)
    Wl = AP._loc(Jm['RightHand'], o, x, y, z); El = AP._loc(Jm['RightForeArm'], o, x, y, z)
    fa_pitch = np.degrees(np.arctan2((Wl - El)[:, 1], np.linalg.norm((Wl - El)[:, [0, 2]], axis=-1)))
    mech = {'hand_y_cycles': AP.cycles(Wl[:, 1], tm), 'elbow_cycles': AP.cycles(A['elbow'], tm)}
    mech['hand_y_amp_cm'] = float(np.percentile(AP._detrend(Wl[:, 1], tm), 95) - np.percentile(AP._detrend(Wl[:, 1], tm), 5)) * 100
    mech['elbow_amp_deg'] = float(np.percentile(AP._detrend(A['elbow'], tm), 95) - np.percentile(AP._detrend(A['elbow'], tm), 5))
    mech['fa_pitch_amp_deg'] = float(np.percentile(AP._detrend(fa_pitch, tm), 95) - np.percentile(AP._detrend(fa_pitch, tm), 5))
    mech['upper_elev_amp_deg'] = float(np.percentile(AP._detrend(A['elev'], tm), 95) - np.percentile(AP._detrend(A['elev'], tm), 5))
    if 'wrist_ext' in A:
        mech['wrist_amp_deg'] = float(np.percentile(AP._detrend(A['wrist_ext'], tm), 95) - np.percentile(AP._detrend(A['wrist_ext'], tm), 5))
        mech['lag_wrist_vs_forearm_ms'], mech['lag_corr'] = AP.lag_ms(fa_pitch, -A['wrist_ext'], tm)
    mech['fret_hand_frozen'] = AP.frozen_frac(AP._loc(Jm['LeftHand'], o, x, y, z), tm, 0.01)
    mech['strum_hand_frozen'] = AP.frozen_frac(Wl, tm, 0.02)
    Sl = AP._loc(Jm['RightArm'], o, x, y, z)
    mech['shoulder_resp_mm'] = float(np.percentile(AP._detrend(Sl[:, 1], tm), 95) - np.percentile(AP._detrend(Sl[:, 1], tm), 5)) * 1000
    tg, G = guitar_G(D, hid)
    if G:
        go = np.array([np.interp(tm, tg, G['o'][:, i]) for i in range(3)]).T; gl = AP._loc(go, o, x, y, z)
        mech['guitar_vs_torso_mm'] = [float(np.ptp(AP._detrend(gl[:, i], tm)) * 1000) for i in range(3)]
        hip = Jm['Hips']; mech['hips_bounce_mm'] = float(np.ptp(AP._detrend(hip[:, 1], tm)) * 1000)
        mech['guitar_bounce_mm'] = float(np.ptp(AP._detrend(go[:, 1], tm)) * 1000)
    R['mech'] = mech
    return R

def fmt(R):
    L = [f"### {R['character']}  ({R['window'][0]}-{R['window'][1]} s)"]
    for side in ['Right', 'Left']:
        L.append(f"{side}: " + ', '.join(f"{k} {v['med']:.1f} [{v['p5']:.1f}..{v['p95']:.1f}]" for k, v in R[side].items()))
        L.append('  comfort: ' + ', '.join(f"{r['k']} {r['status']} (med {r['median']:.2f}, strain {100*r['strain_frac']:.0f}%)" for r in R[side + '_comfort']))
    L.append('mech: ' + json.dumps(R['mech'], default=lambda v: round(v, 3)))
    return '\n'.join(L)

if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('pose'); ap.add_argument('--from', dest='t0', type=float, default=-1e9)
    ap.add_argument('--to', dest='t1', type=float, default=1e9); ap.add_argument('--json'); ap.add_argument('--characters', required=True)
    ap.add_argument('--skip', default='')
    a = ap.parse_args(); D = load(a.pose); out = {}
    sk = {s.split(':')[0]: [float(v) for v in s.split(':')[1].split(',')] for s in a.skip.split(';') if s}
    for h in a.characters.split(','):
        if h in D['characters']: out[h] = report(D, h, a.t0, a.t1, sk.get(h)); print(fmt(out[h]))
    if a.json: json.dump(out, open(a.json, 'w'), indent=1, default=float)
