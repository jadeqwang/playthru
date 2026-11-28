"""make_take.py: real walk mocap (BVH) -> playthru-take-v1 in SONG time + identity timemap, for motion/retarget.py --song --align none.

Heel strikes (Zeni: max forward ankle vs pelvis) of the chosen BVH segment are placed on the project's beat grid (one step every
--step-beats beats from beat index --beat0) through a PCHIP time warp, so the walk keeps its own gait but lands on the music.
Optionally the path is bent onto a target hips track (--track, e.g. a planned formation path dumped from the engine), with stride
scaling (--stride) that keeps planted feet planted (footprints), formation spread / offsets eased in over song-time windows, upper-body
pitch correction toward a neutral reference walk (--neutral, --lean, --head-abs, --neck-extra) and thorax counter-rotation (--twist).

usage: make_take.py --bvh B.bvh --t0 SEC --dur SEC --beats BEATS.json --beat0 N --song-range S0 S1 --lchar LEG_M
                    --out-take T.json --out-tm TM.json [--clip NAME] [--profile 100style|PROFILE.json] [--step-beats 2] [--fps 60]
                    [--track TRACK.npz --track-window A B [--track-sm 1.0] [--track-deg 0]] [--stride 1.0]
                    [--spread DX DZ T0 T1] [--offset DX DZ T0 T1] [--twist g1,g2,g3,g4,g5] [--heel-tol 0.015]
                    [--neutral N.bvh [--neutral-frames 300 2700]] [--lean DEG] [--head-abs DEG] [--neck-extra DEG] [--phase SEC]
                    [--source-id CATALOG_ID]
TRACK.npz: names, pos [T][J][3] (world m, Y up), t [T] song s; the Hips xz is the target path. --lchar: the character's leg length
(hip->knee->ankle, m) for the stride scale. Units: BVH centimetres (100STYLE) -> metres (--bvh-scale 0.01).
"""
import sys, json, argparse, numpy as np

SMPL = ['Pelvis', 'L_Hip', 'R_Hip', 'Spine1', 'L_Knee', 'R_Knee', 'Spine2', 'L_Ankle', 'R_Ankle', 'Spine3', 'L_Foot', 'R_Foot', 'Neck',
        'L_Collar', 'R_Collar', 'Head', 'L_Shoulder', 'R_Shoulder', 'L_Elbow', 'R_Elbow', 'L_Wrist', 'R_Wrist']
PAR = [-1, 0, 0, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 9, 9, 12, 13, 14, 16, 17, 18, 19]
import os
# BVH joint names per SMPL-22 joint, by skeleton profile. 'pitch' = the (parent, child) joint pairs used for the upper-body pitch
# correction (Spine3, Neck, Head) and 'hips' = (left hip, right hip). Add a profile as JSON: {"map": {...}, "pitch": {...}, "hips": [...]}.
PROFILES = {
    '100style': {
        'map': {'Pelvis': 'Hips', 'L_Hip': 'LeftHip', 'R_Hip': 'RightHip', 'Spine1': 'Chest', 'Spine2': 'Chest2', 'Spine3': 'Chest4',
                'Neck': 'Neck', 'Head': 'Head', 'L_Knee': 'LeftKnee', 'R_Knee': 'RightKnee', 'L_Ankle': 'LeftAnkle', 'R_Ankle': 'RightAnkle',
                'L_Foot': 'LeftToe', 'R_Foot': 'RightToe', 'L_Collar': 'LeftCollar', 'R_Collar': 'RightCollar', 'L_Shoulder': 'LeftShoulder',
                'R_Shoulder': 'RightShoulder', 'L_Elbow': 'LeftElbow', 'R_Elbow': 'RightElbow', 'L_Wrist': 'LeftWrist', 'R_Wrist': 'RightWrist'},
        'pitch': {'Spine3': ['Chest4', 'Neck'], 'Neck': ['Neck', 'Head'], 'Head': ['Head', 'Head_End']},
        'hips': ['LeftHip', 'RightHip']},
}


def Rax(ax, a):
    c, s = np.cos(a), np.sin(a); M = np.zeros(a.shape + (3, 3)); i, j = {'X': (1, 2), 'Y': (2, 0), 'Z': (0, 1)}[ax]; k = 'XYZ'.index(ax)
    M[..., k, k] = 1; M[..., i, i] = c; M[..., j, j] = c; M[..., i, j] = -s; M[..., j, i] = s; return M


def load_bvh(path, f0, f1, unit=0.01):
    tok = open(path).read().split(); i = 0; J = []; st = []
    while tok[i] != 'MOTION':
        t = tok[i]
        if t in ('ROOT', 'JOINT'): J.append({'name': tok[i + 1], 'parent': st[-1] if st else -1, 'ch': []}); i += 2; continue
        if t == 'End': J.append({'name': J[st[-1]]['name'] + '_End', 'parent': st[-1], 'ch': []}); i += 2; continue
        if t == '{': st.append(len(J) - 1)
        elif t == '}': st.pop()
        elif t == 'OFFSET': J[st[-1]]['off'] = np.array(list(map(float, tok[i + 1:i + 4]))) * unit; i += 4; continue
        elif t == 'CHANNELS': n = int(tok[i + 1]); J[st[-1]]['ch'] = tok[i + 2:i + 2 + n]; i += 2 + n; continue
        i += 1
    nf = int(tok[i + 2]); dt = float(tok[i + 5]); ncol = sum(len(j['ch']) for j in J)
    V = np.array(tok[i + 6:i + 6 + nf * ncol], dtype=float).reshape(nf, ncol)[f0:f1]
    F = len(V); k = 0; Gr = {}; Gp = {}; rest = {}
    for jx, j in enumerate(J):
        loc = np.repeat(j['off'][None], F, 0); M = np.repeat(np.eye(3)[None], F, 0)
        for c in j['ch']:
            if c.endswith('position'): loc[:, 'XYZ'.index(c[0])] = V[:, k] * unit
            else: M = M @ Rax(c[0], np.deg2rad(V[:, k]))
            k += 1
        if j['parent'] < 0: Gr[jx], Gp[jx] = M, loc; rest[jx] = np.zeros(3)
        else:
            p = j['parent']; Gr[jx] = Gr[p] @ M; Gp[jx] = Gp[p] + np.einsum('fij,fj->fi', Gr[p], loc); rest[jx] = rest[p] + j['off']
    names = [j['name'] for j in J]
    return names, Gr, Gp, rest, 1.0 / dt


def m2q(M):  # (F,3,3) -> xyzw
    q = np.zeros(M.shape[:-2] + (4,)); tr = M[..., 0, 0] + M[..., 1, 1] + M[..., 2, 2]
    w = np.sqrt(np.maximum(0, 1 + tr)) / 2; x = np.sqrt(np.maximum(0, 1 + M[..., 0, 0] - M[..., 1, 1] - M[..., 2, 2])) / 2
    y = np.sqrt(np.maximum(0, 1 - M[..., 0, 0] + M[..., 1, 1] - M[..., 2, 2])) / 2; z = np.sqrt(np.maximum(0, 1 - M[..., 0, 0] - M[..., 1, 1] + M[..., 2, 2])) / 2
    x = np.copysign(x, M[..., 2, 1] - M[..., 1, 2]); y = np.copysign(y, M[..., 0, 2] - M[..., 2, 0]); z = np.copysign(z, M[..., 1, 0] - M[..., 0, 1])
    q[..., 0], q[..., 1], q[..., 2], q[..., 3] = x, y, z, w; return q / np.linalg.norm(q, axis=-1, keepdims=True)


def rot_axis(axis, ang):  # (F,3) unit axis, (F,) angle -> (F,3,3) Rodrigues
    K = np.zeros(axis.shape[:-1] + (3, 3)); x, y, z = axis[..., 0], axis[..., 1], axis[..., 2]
    K[..., 0, 1], K[..., 0, 2], K[..., 1, 0], K[..., 1, 2], K[..., 2, 0], K[..., 2, 1] = -z, y, z, -x, -y, x
    s, c = np.sin(ang)[..., None, None], np.cos(ang)[..., None, None]; return np.eye(3) + s * K + (1 - c) * (K @ K)


def roty(a): return rot_axis(np.tile([0, 1.0, 0], (len(a), 1)), a)


def smooth(x, w):
    w = max(1, int(w)); k = np.ones(w) / w
    if x.ndim == 1: return np.convolve(np.pad(x, (w // 2, w - 1 - w // 2), mode='edge'), k, 'valid')
    return np.stack([smooth(x[:, i], w) for i in range(x.shape[1])], 1)


def pchip(xk, yk, x):
    xk, yk = np.asarray(xk, float), np.asarray(yk, float); h = np.diff(xk); d = np.diff(yk) / h; m = np.zeros_like(yk)
    for i in range(1, len(xk) - 1):
        if d[i - 1] * d[i] > 0: w1, w2 = 2 * h[i] + h[i - 1], h[i] + 2 * h[i - 1]; m[i] = (w1 + w2) / (w1 / d[i - 1] + w2 / d[i])
    m[0], m[-1] = d[0], d[-1]; y = np.empty_like(x, dtype=float)
    for n, xv in enumerate(x):
        if xv <= xk[0]: y[n] = yk[0] + m[0] * (xv - xk[0]); continue
        if xv >= xk[-1]: y[n] = yk[-1] + m[-1] * (xv - xk[-1]); continue
        i = np.searchsorted(xk, xv) - 1; t = (xv - xk[i]) / h[i]
        h00, h10, h01, h11 = 2 * t ** 3 - 3 * t ** 2 + 1, t ** 3 - 2 * t ** 2 + t, -2 * t ** 3 + 3 * t ** 2, t ** 3 - t ** 2
        y[n] = h00 * yk[i] + h10 * h[i] * m[i] + h01 * yk[i + 1] + h11 * h[i] * m[i + 1]
    return y


def mean_pitch(names, Gp, a, b, hips_l):
    v = Gp[names.index(b)] - Gp[names.index(a)]; f = np.stack([-hips_l[:, 2], 0 * hips_l[:, 0], hips_l[:, 0]], 1); f /= np.linalg.norm(f, axis=1)[:, None]
    return np.degrees(np.arctan2(np.sum(v * f, 1), v[:, 1])).mean()


def load_beats(path):
    d = json.load(open(path)); b = d.get('beats') if isinstance(d, dict) else d
    if b is None and isinstance(d, dict) and 'beat_grid' in d: b = d['beat_grid']['beats']
    return np.array([float(x['t'] if isinstance(x, dict) else x) for x in b])


def beat_time(B, i):
    n = len(B)
    if i <= 0: return B[0] + i * (B[1] - B[0])
    if i >= n - 1: return B[-1] + (i - (n - 1)) * (B[-1] - B[-2])
    k = int(np.floor(i)); return B[k] + (i - k) * (B[k + 1] - B[k])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for k in ('bvh', 'track', 'out_take', 'out_tm', 'neutral', 'clip', 'source_id'): ap.add_argument('--' + k.replace('_', '-'), dest=k, default=None)
    ap.add_argument('--beats', required=True); ap.add_argument('--beat0', type=float, required=True)
    ap.add_argument('--step-beats', dest='step_beats', type=float, default=2.0)
    ap.add_argument('--song-range', dest='song_range', type=float, nargs=2, required=True); ap.add_argument('--fps', type=float, default=60.0)
    ap.add_argument('--profile', default='100style'); ap.add_argument('--bvh-scale', dest='bvh_scale', type=float, default=0.01)
    ap.add_argument('--t0', type=float, required=True); ap.add_argument('--dur', type=float, required=True)
    ap.add_argument('--lchar', type=float, required=True)
    ap.add_argument('--track-window', dest='track_window', type=float, nargs=2, default=None, help='song window of the track used for --track-deg fits')
    ap.add_argument('--track-sm', dest='track_sm', type=float, default=1.0, help='target track smoothing (s, box, applied twice)')
    ap.add_argument('--track-deg', dest='track_deg', type=int, default=0, help='>0: polynomial fit of the target track (straight-ish path)')
    ap.add_argument('--stride', type=float, default=1.0, help='horizontal joint offsets about the pelvis track x STRIDE (shorter steps)')
    ap.add_argument('--spread', type=float, nargs=4, default=[0, 0, 0, 1], help='formation spread DX DZ (m) eased OUT over song [T0,T1]')
    ap.add_argument('--offset', type=float, nargs=4, default=[0, 0, 0, 1], help='whole-body offset DX DZ (m) eased IN over song [T0,T1]')
    ap.add_argument('--twist', default='0,0,0,0,0', help='counter-rotation gains Spine1,Spine2,Spine3,Neck,Head')
    ap.add_argument('--heel-tol', dest='heel_tol', type=float, default=0.015, help='planted = ankle within this of its low (heel down)')
    ap.add_argument('--neutral-frames', dest='neutral_frames', type=int, nargs=2, default=[300, 2700])
    ap.add_argument('--lean', type=float, default=0.0, help='extra trunk lean back (deg) on Spine2/Spine3/Neck/Head')
    ap.add_argument('--head-abs', dest='head_abs', type=float, default=None, help='absolute mean head (Head->Head_End) pitch target, deg fwd')
    ap.add_argument('--neck-extra', dest='neck_extra', type=float, default=0.0)
    ap.add_argument('--phase', type=float, default=0.0, help='song-time shift of the step targets (s)')
    a = ap.parse_args()
    PR = PROFILES[a.profile] if a.profile in PROFILES else json.load(open(a.profile)); B2S = PR['map']
    SONG0, SONG1 = a.song_range; OFPS = a.fps; STRIDE = a.stride; TWIST = [float(x) for x in a.twist.split(',')]
    HEEL_TOL = a.heel_tol; TRACK_SM = a.track_sm; TRACK_DEG = a.track_deg; BEATS = load_beats(a.beats)
    lh, rh = PR['hips']
    fps0 = 60.0   # 100STYLE BVH rate; the BVH header rate is used after loading (frame window recomputed below)
    _hdr = open(a.bvh).read(200000); _ft = float(_hdr.split('Frame Time:')[1].split()[0]); fps0 = 1.0 / _ft
    f0 = int(a.t0 * fps0); f1 = int((a.t0 + a.dur) * fps0)
    names, Gr, Gp, rest, fps = load_bvh(a.bvh, f0, f1, a.bvh_scale); F = len(Gp[0]); ix = {n: i for i, n in enumerate(names)}
    sj = [ix[B2S[s]] for s in SMPL]
    P = np.stack([Gp[j] for j in sj], 1); G = np.stack([Gr[j] for j in sj], 1); RS = np.stack([rest[j] for j in sj], 0)
    RS = RS - RS[0]   # rest relative to pelvis
    hl = Gp[ix[lh]] - Gp[ix[rh]]
    # upper-body pitch correction (Monk bows chest/neck/head): match the neutral walk's mean pitches, + optional lean back
    corr = {}
    if a.neutral:
        nn, nGr, nGp, nrest, _ = load_bvh(a.neutral, *a.neutral_frames, a.bvh_scale); nhl = nGp[nn.index(lh)] - nGp[nn.index(rh)]
        for s, (pa, pb) in PR['pitch'].items():
            corr[s] = mean_pitch(nn, nGp, pa, pb, nhl) - mean_pitch(names, Gp, pa, pb, hl)
    if a.head_abs is not None: corr['Head'] = a.head_abs - mean_pitch(names, Gp, *PR['pitch']['Head'], hl)
    corr['Neck'] = corr.get('Neck', 0.0) + a.neck_extra
    for s in ('Spine2', 'Spine3', 'Neck', 'Head'): corr[s] = corr.get(s, 0.0) - a.lean
    left = hl.copy(); left[:, 1] = 0; left /= np.linalg.norm(left, axis=1)[:, None]
    for s, d in corr.items():
        G[:, SMPL.index(s)] = rot_axis(left, np.full(F, np.radians(d))) @ G[:, SMPL.index(s)]
    # (positions of upper joints are not used by retarget.py except QA; recompute head for consistency)
    # gait events on the real clip (Zeni): heel strike = max forward ankle vs pelvis
    H = P[:, 0]; Hs = smooth(H, fps); v = np.gradient(Hs, axis=0) * fps; v[:, 1] = 0; fw = v / np.maximum(np.linalg.norm(v, axis=1), 1e-6)[:, None]
    ev = []
    cont = {}; full = {}
    for s, (ank, toe) in {'L': ('L_Ankle', 'L_Foot'), 'R': ('R_Ankle', 'R_Foot')}.items():
        xa = smooth(np.sum((P[:, SMPL.index(ank)] - H) * fw, 1), 5); xt = smooth(np.sum((P[:, SMPL.index(toe)] - H) * fw, 1), 5); w = int(0.15 * fps)
        hs = [i for i in range(w, F - w) if xa[i] == xa[i - w:i + w + 1].max()]; to = [i for i in range(w, F - w) if xt[i] == xt[i - w:i + w + 1].min()]
        c = np.zeros(F, bool)
        for h0 in hs:
            nx = [b for b in to if b > h0]
            if nx: c[h0:nx[0]] = True
        if to and (not hs or to[0] < hs[0]): c[:to[0]] = True
        if hs and (not to or to[-1] < hs[-1]): c[hs[-1]:] = True
        full[s] = c.copy(); ay = P[:, SMPL.index(ank), 1]; c &= (ay - np.percentile(ay, 5)) < HEEL_TOL   # planted = heel down (heel rise / toe roll unlocked)
        cont[s] = c; ev += [(h0, s) for h0 in hs]
    ev.sort(); hsf = np.array([e[0] for e in ev], float); real_t = hsf / fps
    # beat-grid targets: one heel strike every step_beats beats from beat0 (project beat grid)
    song_hs = np.array([beat_time(BEATS, a.beat0 + a.step_beats * k) for k in range(len(ev))]) + a.phase
    # take time (real) as a function of song time; uniform sampling of song time
    st = np.arange(int(round((SONG1 - SONG0) * OFPS)) + 1) / OFPS + SONG0
    tau = pchip(song_hs, real_t, st)
    if tau.min() < 0 or tau.max() > (F - 1) / fps: raise SystemExit(f'segment too short: tau {tau.min():.2f}..{tau.max():.2f} of {(F - 1) / fps:.2f}')
    fi = tau * fps; i0 = np.floor(fi).astype(int); i1 = np.minimum(i0 + 1, F - 1); u = fi - i0
    Ps = P[i0] * (1 - u)[:, None, None] + P[i1] * u[:, None, None]
    qa = m2q(G[i0]); qb = m2q(G[i1]); qb[np.sum(qa * qb, -1) < 0] *= -1; Qs = qa * (1 - u)[:, None, None] + qb * u[:, None, None]; Qs /= np.linalg.norm(Qs, axis=-1, keepdims=True)
    Fs = {s: full[s][i0] & full[s][i1] for s in 'LR'}
    Cs = {s: (cont[s][i0] & cont[s][i1]) | (cont[s][i0] & (u < 0.5)) | (cont[s][i1] & (u >= 0.5)) for s in 'LR'}
    # path bending: map the real (scaled) arc length onto the target track's arc length
    Lsm = np.mean([np.linalg.norm(RS[SMPL.index(s + '_Hip')] - RS[SMPL.index(s + '_Knee')]) + np.linalg.norm(RS[SMPL.index(s + '_Knee')] - RS[SMPL.index(s + '_Ankle')]) for s in 'LR'])
    sc = a.lchar / Lsm
    spr = np.array(a.spread, float)   # formation spread (world m), eased out over [spr[2], spr[3]]
    def spread_w(tq): w = np.clip((tq - spr[2]) / max(spr[3] - spr[2], 1e-3), 0, 1); return 1 - w * w * (3 - 2 * w)
    Hr = smooth(Ps[:, 0][:, [0, 2]], OFPS * 1.0); sR = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(Hr, axis=0), axis=1))]) * sc * STRIDE
    if a.track:
        TR = np.load(a.track); tn = list(TR['names']); tt = TR['t']; th = TR['pos'][:, tn.index('Hips')][:, [0, 2]]
        ok = ~np.isnan(th).any(1); tt, th = tt[ok], th[ok]
        th = th - spr[None, :2] * spread_w(tt)[:, None]   # un-spread target; the spread goes back in as a body offset (legs absorb it)
        tsm = smooth(smooth(th, 120 * TRACK_SM), 120 * TRACK_SM)
        if TRACK_DEG > 0:   # low-order polynomial fit of the target track (straight-ish path: no heading wobble to bend the walk with)
            tw = a.track_window or [tt[0], tt[-1]]; wm = (tt >= tw[0]) & (tt <= tw[1]); tsm = np.stack([np.polyval(np.polyfit(tt[wm], th[wm, k], TRACK_DEG), tt) for k in (0, 1)], 1)
        # extend the target track linearly past its end to SONG1 + 1 s
        d_end = (tsm[-1] - tsm[-30]) / (tt[-1] - tt[-30]); ext_t = np.arange(tt[-1] + 1 / 120, SONG1 + 1.0, 1 / 120)
        tt2 = np.concatenate([tt, ext_t]); tr2 = np.concatenate([tsm, tsm[-1] + d_end * (ext_t - tt[-1])[:, None]])
        d_beg = (tsm[30] - tsm[0]) / (tt[30] - tt[0]); pre_t = np.arange(SONG0 - 1.0, tt[0], 1 / 120)
        tt2 = np.concatenate([pre_t, tt2]); tr2 = np.concatenate([tsm[0] + d_beg * (pre_t - tt[0])[:, None], tr2])
        sT = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(tr2, axis=0), axis=1))])
        mid = len(st) // 2; sT_mid = np.interp(st[mid], tt2, sT); u0 = sT_mid - sR[mid]
        target_s = sR + u0
        C = np.stack([np.interp(target_s, sT, tr2[:, 0]), np.interp(target_s, sT, tr2[:, 1])], 1)
        dC = np.gradient(C, axis=0); hT = np.unwrap(np.arctan2(dC[:, 0], dC[:, 1])); hT = smooth(smooth(hT, OFPS * 1.0), OFPS * 1.0)
        dR = np.gradient(Hr, axis=0); hR = np.unwrap(np.arctan2(dR[:, 0], dR[:, 1])); hR = smooth(smooth(hR, OFPS * 2.0), OFPS * 2.0)
        psi = hT - hR; Ry = roty(psi)
    else:   # no target track: keep the clip's own (scaled) path, heading unchanged
        C = Hr * sc; Ry = roty(np.zeros(len(st)))
    X = Ps.copy(); base = np.zeros((len(st), 3)); base[:, [0, 2]] = Hr
    rel = Ps - base[:, None]; rel[:, :, [0, 2]] *= STRIDE; track_scale = STRIDE
    X = np.einsum('fij,fkj->fki', Ry, rel) ; X[:, :, 0] += C[:, 0][:, None] / sc; X[:, :, 2] += C[:, 1][:, None] / sc
    X[:, :, 1] = Ps[:, :, 1]
    off = np.array(a.offset, float)   # dx,dz (m world) eased in over [t0,t1]
    if a.track and (spr[0] or spr[1]):
        w = spread_w(st); X[:, :, 0] += (spr[0] / sc) * w[:, None]; X[:, :, 2] += (spr[1] / sc) * w[:, None]
    if off[0] or off[1]:   # whole-body offset (planted feet are re-anchored by the footprint pass below -> the legs absorb it)
        w = np.clip((st - off[2]) / max(off[3] - off[2], 1e-3), 0, 1); w = w * w * (3 - 2 * w)
        X[:, :, 0] += (off[0] / sc) * w[:, None]; X[:, :, 2] += (off[1] / sc) * w[:, None]
    # footprints: with STRIDE != 1 the scaled mapping would drag planted feet (heel rise / toe roll) at (1-STRIDE) x speed. Each ground
    # phase (heel strike -> toe off) instead keeps the REAL (unscaled) foot motion relative to its footprint (mapped once at heel strike);
    # swing phases blend the fcorrection linearly from toe-off to the next heel strike.
    if True:
        for s in 'LR':
            js = [SMPL.index(s + '_Ankle'), SMPL.index(s + '_Foot')]; g = Fs[s]; n = len(st); fcorr = np.full((n, 3), np.nan)
            m = np.concatenate([[0], g.astype(int), [0]]); d = np.diff(m); A = np.where(d == 1)[0]; Bq = np.where(d == -1)[0]
            for a0, b0 in zip(A, Bq):
                hd = [k for k in range(a0, b0) if Cs[s][k]]; h1 = (hd[-1] + 1) if hd else a0
                for k in range(a0, b0):
                    if hd and hd[0] <= k < h1: want = X[a0, js[0]].copy()          # heel down: ankle held exactly (xz)
                    elif k >= h1 and hd: want = X[a0, js[0]] + np.einsum('ij,j->i', Ry[a0], Ps[k, js[0]] - Ps[h1 - 1, js[0]])   # heel rise: real roll
                    else: want = X[a0, js[0]] + np.einsum('ij,j->i', Ry[a0], Ps[k, js[0]] - Ps[a0, js[0]])
                    fcorr[k] = want - X[k, js[0]]
            ok = ~np.isnan(fcorr[:, 0])
            if ok.any():
                for c3 in (0, 2): fcorr[:, c3] = np.interp(np.arange(n), np.where(ok)[0], fcorr[ok, c3])
                fcorr[:, 1] = 0
                for j in js: X[:, j] += fcorr
    Gm = np.zeros(Qs.shape[:-1] + (3, 3))
    x, y, z, w = Qs[..., 0], Qs[..., 1], Qs[..., 2], Qs[..., 3]
    Gm[..., 0, 0] = 1 - 2 * (y * y + z * z); Gm[..., 0, 1] = 2 * (x * y - z * w); Gm[..., 0, 2] = 2 * (x * z + y * w)
    Gm[..., 1, 0] = 2 * (x * y + z * w); Gm[..., 1, 1] = 1 - 2 * (x * x + z * z); Gm[..., 1, 2] = 2 * (y * z - x * w)
    Gm[..., 2, 0] = 2 * (x * z - y * w); Gm[..., 2, 1] = 2 * (y * z + x * w); Gm[..., 2, 2] = 1 - 2 * (x * x + y * y)
    # thorax counter-rotation (+ head stabilisation): remove/oppose the pelvis yaw oscillation about the travel heading
    if any(TWIST):
        hv = Ps[:, SMPL.index('L_Hip')] - Ps[:, SMPL.index('R_Hip')]; pyaw = np.unwrap(np.arctan2(-hv[:, 2], hv[:, 0]))
        osc = pyaw - smooth(smooth(pyaw, OFPS * 0.8), OFPS * 0.8)
        for g, jn in zip(TWIST, ('Spine1', 'Spine2', 'Spine3', 'Neck', 'Head')):
            if g: Gm[:, SMPL.index(jn)] = roty(-g * osc) @ Gm[:, SMPL.index(jn)]
    Gm = Ry[:, None] @ Gm; Qo = m2q(Gm)
    take = {'format': 'playthru-take-v1', 'fps': OFPS, 'names': SMPL, 'parents': PAR, 'rest': RS.round(5).tolist(), 'L': len(st), 'P': X.round(5).tolist(), 'Q': Qo.round(6).tolist(),
            'contact': {s: {'flag': Cs[s].astype(int).tolist()} for s in 'RL'},
            'source': {'bvh': os.path.basename(a.bvh), 'catalog_id': a.source_id, 't0': a.t0, 'dur': a.dur, 'pitch_corr_deg': corr,
                       'scale_sc': sc, 'song0': SONG0, 'beats': [a.beat0 + a.step_beats * k for k in range(len(ev))], 'song_hs': song_hs.round(4).tolist(),
                       'real_hs': real_t.round(4).tolist(), 'warp_rate_minmax': [float(np.min(np.diff(real_t) / np.diff(song_hs))), float(np.max(np.diff(real_t) / np.diff(song_hs)))]}}
    json.dump(take, open(a.out_take, 'w'))
    # timemap: identity song<->take time (the take is already in song time); valid from song_range[0] (no pre-tA hold)
    clip = a.clip or os.path.splitext(os.path.basename(a.out_take))[0]
    TM = {'format': 'playthru-timemap-v1', 'clip': clip, 'take': os.path.basename(a.out_take), 'take_fps': OFPS, 'take_frames': len(st),
          'take_dur': float(st[-1] - SONG0), 'song_range': [SONG0, SONG1], 'rate': OFPS, 'tA': SONG0 - 0.4, 'fade_in': [SONG0 - 0.4, SONG0 - 0.1],
          'song': st.round(6).tolist(), 'take_t': (st - SONG0).round(6).tolist(), 'knots': [], 'knots_note': 'identity (take is in song time)',
          'source': 'make_take.py: ' + os.path.basename(a.bvh) + (' (catalog %s)' % a.source_id if a.source_id else '')}
    cl = {}
    for s, key in (('L', 'left'), ('R', 'right')):
        c = Cs[s]; m = np.concatenate([[0], c.astype(int), [0]]); d = np.diff(m); A = np.where(d == 1)[0]; Bq = np.where(d == -1)[0] - 1
        cl[key] = [[round(float(st[x]), 4), round(float(st[y]), 4), round(float(st[x] - SONG0), 4), round(float(st[y] - SONG0), 4)] for x, y in zip(A, Bq)]
    TM['contacts'] = cl; TM['make_take'] = take['source']
    x0 = 0.5 * (X[0, SMPL.index('L_Hip')] + X[0, SMPL.index('R_Hip')])
    TM['make_take']['place'] = [float(sc * x0[0]), float(sc * x0[2])]   # retarget.py maps xz -> sc*(x - x0): place the model here (no rigid fit)
    json.dump(TM, open(a.out_tm, 'w'))
    print(f'{clip}: steps {len(ev)} real hs {real_t.round(2).tolist()} -> song {song_hs.round(2).tolist()}  warp rate {take["source"]["warp_rate_minmax"]}'
          f'  sc {sc:.3f}  speed char {np.linalg.norm(np.diff(C, axis=0), axis=1).sum() / (st[-1] - st[0]):.2f} m/s  corr {corr}')


if __name__ == '__main__':
    main()
