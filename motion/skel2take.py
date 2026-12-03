# playthru motion/skel2take.py: evaluated skeleton tracks of ANY rig (per-frame joint world matrices, e.g. dumped from another engine's
# final pose, every procedural layer baked in) -> playthru-take-v1 (SMPL-22 P / Q / contacts), ready for retarget.py.
#
#   python3 skel2take.py --skel S.json --char ID --map MAP.json --out T.json [--from t --to t] [--contact-h 0.02 --contact-v 0.3]
#
# Input `playthru-skel-v1` (one file, any number of characters):
#   {"format": "playthru-skel-v1", "fps": 120, "t0": <time of frame 0, song s>, "units_per_m": 1.0,
#    "characters": {ID: {"joints": [names], "rest": {name: [x, y, z]}  (character frame, source units: the rig's rest pose, in which
#                         every joint frame is aligned with the character frame (+Y up)),
#                        "soles": {"L": {"joint": name, "points": [[x, y, z], ...]}, "R": {...}}  (sole points, joint-local, source units),
#                        "frames": [[16 floats per joint, column-major world matrix, in "joints" order], ...] (F frames),
#                        "visible": [F bools] (optional),
#                        "ground": {"L": [F heights], "R": [F heights]} (optional, source units: the ground under each foot per frame,
#                                  e.g. the source engine's own terrain query; contacts are then measured per foot from it and the take
#                                  carries it as "ground_track" (m) for retarget.py --place world)}}}
# Map `playthru-skelmap-v1` (project data): {"map": {SMPL joint: {"pos": SPEC, "rot": SPEC}}} for all 22 SMPL joints, SPEC =
#   "joint" | {"lerp": [a, b, w]} (positions) | {"slerp": [a, b, w]} (rotations) | {"point": [joint, [x, y, z]]} (joint-local point).
#   Rest positions use the same SPECs on the rest pose.
# Output: Q = joint world rotation (identity = the source rest pose, which is what retarget.py's per-bone alignment needs: it only uses
# rest DIRECTIONS + lengths, so any rest pose works), P = world positions in metres, rest = rest positions (m, pelvis-relative),
# contact flags from the sole points: planted = lowest sole point within --contact-h of the ground AND moving slower than --contact-v
# (m/s), runs shorter than --min-run frames dropped, gaps shorter than --min-gap filled. Ground = --ground (m) or the 5th percentile
# of slow sole heights. Also writes "t0", "ground_m" and per-frame "visible".
import argparse, json, math
import numpy as np

SMPL = ['Pelvis', 'L_Hip', 'R_Hip', 'Spine1', 'L_Knee', 'R_Knee', 'Spine2', 'L_Ankle', 'R_Ankle', 'Spine3', 'L_Foot', 'R_Foot', 'Neck',
        'L_Collar', 'R_Collar', 'Head', 'L_Shoulder', 'R_Shoulder', 'L_Elbow', 'R_Elbow', 'L_Wrist', 'R_Wrist']
PARENTS = [-1, 0, 0, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 9, 9, 12, 13, 14, 16, 17, 18, 19]

def m2q(M):
    """rotation matrices (..., 3, 3) -> quaternions xyzw"""
    M = np.asarray(M, float); out = np.empty(M.shape[:-2] + (4,)); f = M.reshape(-1, 3, 3); o = out.reshape(-1, 4)
    for i, m in enumerate(f):
        tr = m[0, 0] + m[1, 1] + m[2, 2]
        if tr > 0:
            s = math.sqrt(tr + 1) * 2; o[i] = [(m[2, 1] - m[1, 2]) / s, (m[0, 2] - m[2, 0]) / s, (m[1, 0] - m[0, 1]) / s, 0.25 * s]
        elif m[0, 0] > m[1, 1] and m[0, 0] > m[2, 2]:
            s = math.sqrt(1 + m[0, 0] - m[1, 1] - m[2, 2]) * 2; o[i] = [0.25 * s, (m[0, 1] + m[1, 0]) / s, (m[0, 2] + m[2, 0]) / s, (m[2, 1] - m[1, 2]) / s]
        elif m[1, 1] > m[2, 2]:
            s = math.sqrt(1 + m[1, 1] - m[0, 0] - m[2, 2]) * 2; o[i] = [(m[0, 1] + m[1, 0]) / s, 0.25 * s, (m[1, 2] + m[2, 1]) / s, (m[0, 2] - m[2, 0]) / s]
        else:
            s = math.sqrt(1 + m[2, 2] - m[0, 0] - m[1, 1]) * 2; o[i] = [(m[0, 2] + m[2, 0]) / s, (m[1, 2] + m[2, 1]) / s, 0.25 * s, (m[1, 0] - m[0, 1]) / s]
    return out / np.linalg.norm(out, axis=-1, keepdims=True)

def slerp(qa, qb, w):
    qb = np.where((np.sum(qa * qb, -1) < 0)[..., None], -qb, qb)
    d = np.clip(np.sum(qa * qb, -1), -1, 1); th = np.arccos(d)[..., None]; s = np.sin(th)
    small = s < 1e-6
    a = np.where(small, 1 - w, np.sin((1 - w) * th) / np.where(small, 1, s)); b = np.where(small, w, np.sin(w * th) / np.where(small, 1, s))
    q = a * qa + b * qb; return q / np.linalg.norm(q, axis=-1, keepdims=True)

def runs(flag):
    r = []; i = 0; n = len(flag)
    while i < n:
        if flag[i]:
            j = i
            while j + 1 < n and flag[j + 1]: j += 1
            r.append([i, j]); i = j
        i += 1
    return r

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--skel', required=True); ap.add_argument('--char', required=True); ap.add_argument('--map', required=True); ap.add_argument('--out', required=True)
    ap.add_argument('--from', dest='t_from', type=float, default=None); ap.add_argument('--to', dest='t_to', type=float, default=None)
    ap.add_argument('--ground', type=float, default=None, help='ground height (m); default: estimated from slow sole points')
    ap.add_argument('--contact-h', type=float, default=0.02); ap.add_argument('--contact-v', type=float, default=0.3)
    ap.add_argument('--min-run', type=int, default=3); ap.add_argument('--min-gap', type=int, default=3)
    ap.add_argument('--contact-ankle', type=float, default=None, help='also require the ankle joint within this height (m) of its usual '
                    'planted height (a toe pivot / toe-off with the heel high is not a flat contact: retargeting flattens contacts)')
    ap.add_argument('--max-deg-s', type=float, default=None, help='despike: where a joint turns faster than this (deg/s), its rotation '
                    '(and the joint positions) are replaced by a Gaussian-smoothed version (--despike-sigma s), feathered over --despike-pad s')
    ap.add_argument('--despike-sigma', type=float, default=0.02); ap.add_argument('--despike-pad', type=float, default=0.05)
    ap.add_argument('--max-acc', type=float, default=None, help='root despike: where the pelvis accelerates faster than this (m/s^2: '
                    'a pose layer stepping the root height in one frame), the whole skeleton is shifted onto a Gaussian-smoothed root '
                    'path (--root-sigma s), feathered over --despike-pad s; rotations untouched')
    ap.add_argument('--root-sigma', type=float, default=0.04)
    a = ap.parse_args()
    S = json.load(open(a.skel)); MP = json.load(open(a.map))['map']; ch = S['characters'][a.char]
    fps = float(S['fps']); upm = float(S.get('units_per_m', 1.0)); t0 = float(S.get('t0', 0.0))
    names = ch['joints']; ji = {n: i for i, n in enumerate(names)}
    Fm = np.array(ch['frames'], float).reshape(len(ch['frames']), len(names), 4, 4).transpose(0, 1, 3, 2)   # column-major -> M[r][c]
    T = t0 + np.arange(len(Fm)) / fps
    sel = np.ones(len(Fm), bool)
    if a.t_from is not None: sel &= T >= a.t_from - 1e-9
    if a.t_to is not None: sel &= T <= a.t_to + 1e-9
    Fm = Fm[sel]; T = T[sel]; vis = np.array(ch.get('visible', [True] * len(sel)), bool)[sel]
    F = len(Fm)
    pos = Fm[:, :, :3, 3] / upm
    R = Fm[:, :, :3, :3] / np.linalg.norm(Fm[:, :, :3, :3], axis=-2, keepdims=True)
    qj = m2q(R)                                                                                             # (F, J, 4)
    rest = {n: np.array(v, float) / upm for n, v in ch['rest'].items()}
    def P_of(spec, rest_pose=False):
        if isinstance(spec, str): return rest[spec] if rest_pose else pos[:, ji[spec]]
        if 'lerp' in spec:
            x, y, w = spec['lerp']; return P_of(x, rest_pose) * (1 - w) + P_of(y, rest_pose) * w
        if 'point' in spec:
            j, p = spec['point']; p = np.array(p, float) / upm
            if rest_pose: return rest[j] + p
            return pos[:, ji[j]] + np.einsum('fij,j->fi', R[:, ji[j]], p)
        raise SystemExit('bad pos spec %s' % spec)
    def Q_of(spec):
        if isinstance(spec, str): return qj[:, ji[spec]]
        if 'slerp' in spec:
            x, y, w = spec['slerp']; return slerp(Q_of(x), Q_of(y), w)
        raise SystemExit('bad rot spec %s' % spec)
    P = np.stack([P_of(MP[n]['pos']) for n in SMPL], 1); Q = np.stack([Q_of(MP[n]['rot']) for n in SMPL], 1)
    gtrack = None
    if ch.get('ground'): gtrack = {s: np.array(ch['ground'][s], float)[sel] / upm for s in ('L', 'R')}
    for k in range(1, F):   # hemisphere continuity
        flip = np.sum(Q[k] * Q[k - 1], -1) < 0; Q[k][flip] *= -1
    RS = np.stack([P_of(MP[n]['pos'], True) for n in SMPL], 0); RS = RS - RS[0]
    despiked = {}
    if a.max_deg_s:   # source poses that switch faster than a body can move (keyed pose snaps) -> local Gaussian smoothing
        sg = max(1, int(round(a.despike_sigma * fps))); ker = np.exp(-0.5 * (np.arange(-3 * sg, 3 * sg + 1) / sg) ** 2); ker /= ker.sum()
        pad = max(1, int(round(a.despike_pad * fps)))
        def gs(x): return np.apply_along_axis(lambda c: np.convolve(np.pad(c, 3 * sg, mode='edge'), ker, mode='valid'), 0, x)
        for j in range(len(SMPL)):
            w = np.degrees(2 * np.arccos(np.clip(np.abs(np.sum(Q[1:, j] * Q[:-1, j], -1)), 0, 1))) * fps
            bad = np.zeros(F); bad[1:] = w > a.max_deg_s
            if not bad.any(): continue
            m = np.convolve(bad, np.ones(2 * pad + 1), mode='same') > 0
            wt = np.clip(np.convolve(m.astype(float), np.ones(2 * pad + 1) / (2 * pad + 1), mode='same') * 2, 0, 1)[:, None]
            Qs = gs(Q[:, j]); Qs /= np.linalg.norm(Qs, axis=-1, keepdims=True)
            q = Q[:, j] * (1 - wt) + Qs * wt; Q[:, j] = q / np.linalg.norm(q, axis=-1, keepdims=True)
            P[:, j] = P[:, j] * (1 - wt) + gs(P[:, j]) * wt
            despiked[SMPL[j]] = round(float(w.max()), 0)
    root_fix = {}
    if a.max_acc and F > 4:   # root steps (a pose layer switching the pelvis height in one frame) -> rigid shift onto a smoothed root path
        sg = max(1, int(round(a.root_sigma * fps))); ker = np.exp(-0.5 * (np.arange(-3 * sg, 3 * sg + 1) / sg) ** 2); ker /= ker.sum()
        pad = max(1, int(round(a.despike_pad * fps)))
        r = P[:, 0]; acc = np.zeros(F); acc[1:-1] = np.linalg.norm(r[2:] - 2 * r[1:-1] + r[:-2], axis=1) * fps * fps
        bad = (acc > a.max_acc).astype(float)
        if bad.any():
            m = np.convolve(bad, np.ones(2 * pad + 1), mode='same') > 0
            wt = np.clip(np.convolve(m.astype(float), np.ones(2 * pad + 1) / (2 * pad + 1), mode='same') * 2, 0, 1)[:, None]
            rs = np.apply_along_axis(lambda c: np.convolve(np.pad(c, 3 * sg, mode='edge'), ker, mode='valid'), 0, r)
            P += ((rs - r) * wt)[:, None, :]
            ii = np.nonzero(bad)[0]; root_fix = {'frames': int(len(ii)), 'max_acc': round(float(acc.max()), 0), 't': sorted({round(float(T[i]), 2) for i in ii})[:20]}
    # contacts from the sole points
    low = {}; spd = {}; ank = {}
    for s, so in ch['soles'].items():
        j = ji[so['joint']]; pts = np.array(so['points'], float) / upm; ank[s] = pos[:, j, 1]
        w = pos[:, j][:, None] + np.einsum('fij,kj->fki', R[:, j], pts)                                    # (F, K, 3)
        k = np.argmin(w[:, :, 1], 1); lp = w[np.arange(F), k]; low[s] = lp[:, 1]
        v = np.zeros(F); v[1:] = np.linalg.norm(np.diff(w[:, :, [0, 2]], axis=0), axis=2).min(1) * fps; v[0] = v[1] if F > 1 else 0; spd[s] = v
    base = gtrack if gtrack is not None else {s: 0.0 for s in ('L', 'R')}   # with a ground track, g = the soles' offset above it
    g = a.ground
    if g is None:
        hs = np.concatenate([(low[s] - base[s])[spd[s] < a.contact_v] for s in low]) if low else np.zeros(1)
        g = float(np.percentile(hs, 5)) if len(hs) else float(min((low[s] - base[s]).min() for s in low))
    contact = {}
    for s in ('L', 'R'):
        fl = (low[s] - base[s] - g < a.contact_h) & (spd[s] < a.contact_v)
        if a.contact_ankle is not None:
            ah = ank[s] - base[s]; aref = float(np.percentile(ah[fl], 20)) if fl.any() else float(ah.min())
            fl &= ah - aref < a.contact_ankle
        for i0, i1 in runs(~fl):   # fill short gaps between planted runs
            if i0 > 0 and i1 < F - 1 and i1 - i0 + 1 < a.min_gap: fl[i0:i1 + 1] = True
        for i0, i1 in runs(fl):
            if i1 - i0 + 1 < a.min_run: fl[i0:i1 + 1] = False
        contact[s] = {'flag': fl.astype(int).tolist()}
    out = {'format': 'playthru-take-v1', 'fps': fps, 't0': float(T[0]), 'names': SMPL, 'parents': PARENTS, 'rest': RS.round(5).tolist(),
           'P': P.round(5).tolist(), 'Q': Q.round(6).tolist(), 'contact': contact, 'ground_m': g, 'visible': vis.astype(int).tolist(),
           'source': {'kind': 'skel', 'file': a.skel, 'char': a.char, 'map': a.map}}
    if gtrack is not None: out['ground_track'] = {s: (gtrack[s] + g).round(5).tolist() for s in ('L', 'R')}   # sole level per foot (m)
    json.dump(out, open(a.out, 'w'))
    cw = {s: [[round(float(T[i0]), 4), round(float(T[i1]), 4)] for i0, i1 in runs(np.array(contact[s]['flag'], bool))] for s in ('L', 'R')}
    print('SKEL2TAKE', json.dumps({'char': a.char, 'frames': F, 't': [round(float(T[0]), 4), round(float(T[-1]), 4)], 'ground_m': round(g, 4),
                                   'contacts': cw, 'despiked_max_deg_s': despiked, 'root_fix': root_fix}))

if __name__ == '__main__':
    main()
