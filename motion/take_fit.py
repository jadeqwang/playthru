#!/usr/bin/env python3
"""take_fit.py: place a locomotion take (e.g. motion-matched mocap in its own frame) into a scene's world so it hits blocking marks.

Why: a scene's blocking says where a character stands at given times (marks: the master's / director's positions); the capture says
how a body gets there. Snapping the root to a path makes the legs run on a treadmill. Here the capture keeps its own root motion and
is only (1) scaled to the character (s = character leg length / capture leg length, the same factor retarget.py uses), (2) rotated
and moved as a whole (least squares over the marks), and (3) the small leftover error at each mark is spread over the TRAVEL between
marks (proportional to the distance the pelvis covers, i.e. a slight stride lengthening / steering), never over standing frames, so
planted feet do not slide. The implied stride scale per stretch is reported (keep it within ~0.9-1.1).

Heights: the take is written with its ground added (each joint's height + the body's ground under it), so retarget.py --place world
--world_ground G maps it like a terrain-aware engine dump. The per-foot ground track comes from --ground-ref (a take in the same world
that carries ground_track, e.g. the scene's original dump: ground at each foot = that of the nearest reference foot sample in xz,
preferring samples near in time) or from --ground (one flat level).

usage: take_fit.py --take T.json --out O.json --scale S --mark T X Z [W] [--mark ...] [--yaw DEG] [--fix-yaw]
                   [--ground-ref REF.json | --ground Y] [--hipmid] [--report R.json]
  marks are world xz (metres) of the pelvis (or the hip midpoint with --hipmid) at song time T; W = weight (default 1).
  --warp: turn (body + path) and scale the stride between marks (orientation / stride warping) before spreading the residual.
  one mark: rotation = --yaw (default 0, i.e. the take's own heading); --fix-yaw keeps --yaw with several marks too.
"""
import json, argparse, numpy as np


def roty(a):
    c, s = np.cos(a), np.sin(a); return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


def m2q(M):
    w = np.sqrt(np.maximum(0, 1 + M[..., 0, 0] + M[..., 1, 1] + M[..., 2, 2])) / 2; x = np.sqrt(np.maximum(0, 1 + M[..., 0, 0] - M[..., 1, 1] - M[..., 2, 2])) / 2
    y = np.sqrt(np.maximum(0, 1 - M[..., 0, 0] + M[..., 1, 1] - M[..., 2, 2])) / 2; z = np.sqrt(np.maximum(0, 1 - M[..., 0, 0] - M[..., 1, 1] + M[..., 2, 2])) / 2
    x = np.copysign(x, M[..., 2, 1] - M[..., 1, 2]); y = np.copysign(y, M[..., 0, 2] - M[..., 2, 0]); z = np.copysign(z, M[..., 1, 0] - M[..., 0, 1])
    q = np.stack([x, y, z, w], -1); return q / np.linalg.norm(q, axis=-1, keepdims=True)


def qmul(a, b):
    x1, y1, z1, w1 = np.moveaxis(a, -1, 0); x2, y2, z2, w2 = np.moveaxis(b, -1, 0)
    return np.stack([w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2, w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2, w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
                     w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2], -1)


def smooth(x, sig):
    if sig < 1: return x
    R = int(3 * sig) + 1; k = np.exp(-0.5 * (np.arange(-R, R + 1) / sig) ** 2); k /= k.sum()
    return np.convolve(np.pad(x, R, mode='edge'), k, mode='valid')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--take', required=True); ap.add_argument('--out', required=True); ap.add_argument('--scale', type=float, required=True)
    ap.add_argument('--mark', type=float, nargs='+', action='append', required=True); ap.add_argument('--yaw', type=float, default=None)
    ap.add_argument('--fix-yaw', action='store_true'); ap.add_argument('--ground-ref'); ap.add_argument('--ground', type=float, default=0.0)
    ap.add_argument('--hipmid', action='store_true'); ap.add_argument('--report')
    ap.add_argument('--warp', action='store_true', help='orientation + stride warping between marks before the residual spread')
    ap.add_argument('--max-stride', type=float, default=0.12, help='--warp: stride scale clamp 1 -/+ this')
    ap.add_argument('--warp-anchor', action='store_true', help='--warp: keep the pose at the FIRST mark unturned (turn ramps in from there)')
    ap.add_argument('--max-spread', type=float, default=None, help='cap the residual spread per stretch (stride scale <= 1 + this); default no cap')
    ap.add_argument('--warp-min', type=float, default=0.3, help='--warp: only stretches whose straight displacement (take and marks) is at least this (m)'); a = ap.parse_args()
    T = json.load(open(a.take)); names = T['names']; ix = {n: i for i, n in enumerate(names)}; fps = T['fps']
    P = np.array(T['P'], float); Q = np.array(T['Q'], float); n = len(P); t = T['t0'] + np.arange(n) / fps; s = a.scale
    ref = 0.5 * (P[:, ix['L_Hip']] + P[:, ix['R_Hip']]) if a.hipmid else P[:, 0]
    M = np.array([m[:3] for m in a.mark]); W = np.array([m[3] if len(m) > 3 else 1.0 for m in a.mark])
    k = np.array([int(np.argmin(abs(t - m))) for m in M[:, 0]]); src = ref[k][:, [0, 2]] * s; dst = M[:, 1:3]
    # rigid 2D fit (scale fixed): yaw + translation
    if len(M) == 1 or a.fix_yaw: th = np.radians(a.yaw or 0.0)
    else:
        cs = (W[:, None] * src).sum(0) / W.sum(); cd = (W[:, None] * dst).sum(0) / W.sum(); A = src - cs; B = dst - cd
        # rotation about +Y in xz: [x', z'] = [c x + s z, -s x + c z] (roty)
        num = np.sum(W * (A[:, 0] * B[:, 1] - A[:, 1] * B[:, 0])); den = np.sum(W * (A[:, 0] * B[:, 0] + A[:, 1] * B[:, 1])); th = np.arctan2(-num, den)
    R = roty(th); X = np.einsum('ij,fkj->fki', R, P * [s, 1, s])
    rr = np.einsum('ij,fj->fi', R, ref * [s, 1, s])[:, [0, 2]]
    T2 = (W[:, None] * (dst - rr[k])).sum(0) / W.sum(); X[..., 0] += T2[0]; X[..., 2] += T2[1]; rr = rr + T2
    phi = np.zeros(n); kst = []
    if a.warp and len(M) > 1:
        # orientation + stride warping between consecutive marks (as a game's motion warping): the travel between two marks is
        # turned by phi_i (body and path together) and its stride scaled by k_i (clamped to 1 -/+ --max-stride), both interpolated
        # over the travel parameter (so nothing turns or stretches while the character stands)
        ref3 = rr.copy(); u0 = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(ref3, axis=0), axis=1))]); o_ = np.argsort(k); kk = k[o_]; dd_ = dst[o_]
        mids, phis, ks = [], [], []
        for i in range(len(kk) - 1):
            a0, a1 = kk[i], kk[i + 1]; Dt = ref3[a1] - ref3[a0]; Dd = dd_[i + 1] - dd_[i]
            if u0[a1] - u0[a0] < 0.2 or min(np.linalg.norm(Dt), np.linalg.norm(Dd)) < a.warp_min or u0[a1] - u0[a0] > 1.6 * np.linalg.norm(Dt): continue   # shuffles / turns in place / loops: no heading to warp
            ph = np.arctan2(Dd[0], Dd[1]) - np.arctan2(Dt[0], Dt[1]); ph = (ph + np.pi) % (2 * np.pi) - np.pi
            mids.append(0.5 * (u0[a0] + u0[a1])); phis.append(ph); ks.append(float(np.clip(np.linalg.norm(Dd) / np.linalg.norm(Dt), 1 - a.max_stride, 1 + a.max_stride)))
        if mids and a.warp_anchor:   # (warp-anchor) no turn / stretch at the first mark (e.g. a junction with another clip there)
            u_first = u0[kk[0]]
            if mids[0] - u_first > 1e-3: mids = [u_first] + mids; phis = [0.0] + phis; ks = [1.0] + ks
        if mids:
            phi = np.interp(u0, mids, np.unwrap(phis)); ku_ = np.interp(u0, mids, ks); dp = np.diff(ref3, axis=0); newp = np.zeros_like(ref3); newp[0] = ref3[0]
            for i in range(1, n):
                c_, s_ = np.cos(phi[i]), np.sin(phi[i]); newp[i] = newp[i - 1] + ku_[i] * np.array([c_ * dp[i - 1, 0] + s_ * dp[i - 1, 1], -s_ * dp[i - 1, 0] + c_ * dp[i - 1, 1]])
            for i in range(n):
                Rr = roty(phi[i]); rel = X[i] - np.array([ref3[i, 0], 0.0, ref3[i, 1]]); X[i] = rel @ Rr.T + np.array([newp[i, 0], 0.0, newp[i, 1]])
            T3 = (W[:, None] * (dst - newp[k])).sum(0) / W.sum(); X[..., 0] += T3[0]; X[..., 2] += T3[1]; rr = newp + T3
            kst = [{'yaw_deg': round(float(np.degrees(p_)), 1), 'stride_k': round(k_, 3)} for p_, k_ in zip(phis, ks)]
    # residuals spread over travel (cumulative pelvis distance), constant while standing
    res = dst - rr[k]; u = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(rr, axis=0), axis=1))])
    order = np.argsort(k); ku = u[k[order]]; rs = res[order]; c = np.zeros((n, 2))
    if len(M) > 1:
        # merge marks with (almost) the same travel position (standing): their mean residual
        uu, cc = [], []
        for x, r_ in zip(ku, rs):
            if uu and x - uu[-1] < 0.02: cc[-1] = 0.5 * (cc[-1] + r_)
            else: uu.append(x); cc.append(r_)
        uu = np.array(uu); cc = np.array(cc)
        if a.max_spread is not None:   # cap the stretch the residual spread may add per stretch (stride scale <= 1 + max_spread); the
            pu = np.array([rr[int(np.argmin(abs(u - x)))] for x in uu])   # rest is left as a miss at the later marks (better short of a mark than skating)
            for i in range(len(uu) - 1):   # only real travel (> 0.3 m) and only the lengthening part (along the travel) is capped
                d0 = uu[i + 1] - uu[i]; dl = cc[i + 1] - cc[i]; dv = pu[i + 1] - pu[i]; nd = np.linalg.norm(dv)
                if d0 < 0.3 or nd < 1e-3: continue
                e = dv / nd; al = float(dl @ e)
                if al > a.max_spread * d0: cc[i + 1:] -= e * (al - a.max_spread * d0)
        for d in range(2): c[:, d] = np.interp(u, uu, cc[:, d]) if len(uu) > 1 else cc[0, d]
    else: c[:] = res[0]
    X[..., 0] += c[:, None, 0]; X[..., 2] += c[:, None, 1]
    hc = rr + c; stretch = []
    for i in range(len(ku) - 1):
        i0, i1 = k[order][i], k[order][i + 1]; d0 = ku[i + 1] - ku[i]
        if d0 > 0.2:
            d1 = float(np.sum(np.linalg.norm(np.diff(hc[i0:i1 + 1], axis=0), axis=1)))
            stretch.append({'from_t': round(float(t[i0]), 3), 'to_t': round(float(t[i1]), 3), 'travel_m': round(float(d0), 3), 'stride_scale': round(float(d1 / d0), 3)})
    qy = m2q(R); Q = qmul(np.broadcast_to(qy, Q.shape), Q)
    if np.any(phi): qp = m2q(np.stack([roty(x) for x in phi])); Q = qmul(np.broadcast_to(qp[:, None], Q.shape), Q)
    # ground per foot (+ body ground added to every joint height)
    gL = np.full(n, a.ground); gR = np.full(n, a.ground)
    if a.ground_ref:
        G = json.load(open(a.ground_ref)); GP = np.array(G['P'], float); gt = G['t0'] + np.arange(len(GP)) / G['fps']; gix = {nm: i for i, nm in enumerate(G['names'])}
        for side, out in (('L', gL), ('R', gR)):
            if not G.get('ground_track'): break
            gx = np.concatenate([GP[:, gix['L_Ankle'], :][:, [0, 2]], GP[:, gix['R_Ankle'], :][:, [0, 2]]]); gg = np.concatenate([G['ground_track']['L'], G['ground_track']['R']])
            gtt = np.concatenate([gt, gt]); fx = X[:, ix[side + '_Ankle']][:, [0, 2]]
            for i in range(n):
                dd = np.linalg.norm(gx - fx[i], axis=1) + 0.15 * np.abs(gtt - t[i]); out[i] = gg[int(np.argmin(dd))]
    sig = max(1.0, 0.08 * fps); gB = smooth(0.5 * (gL + gR), sig)
    X[..., 1] += gB[:, None]
    T['P'] = X.round(5).tolist(); T['Q'] = Q.round(6).tolist(); T['ground_track'] = {'L': np.round(gL, 4).tolist(), 'R': np.round(gR, 4).tolist()}
    hm = (0.5 * (X[:, ix['L_Hip']] + X[:, ix['R_Hip']]) if a.hipmid else X[:, 0])[:, [0, 2]]
    err = [round(float(np.linalg.norm(hm[k[j]] - dst[j])), 4) for j in range(len(M))]
    rep = {'scale': s, 'yaw_deg': round(float(np.degrees(th)), 2), 'translation': np.round(T2, 4).tolist(), 'residual_before_m': np.round(np.linalg.norm(res, axis=1), 3).tolist(),
           'mark_error_after_m': err, 'stretches': stretch, 'warp': kst}
    T.setdefault('source', {})['fit'] = rep
    json.dump(T, open(a.out, 'w'))
    if a.report: json.dump(rep, open(a.report, 'w'), indent=1)
    print(f"take_fit: yaw {np.degrees(th):.1f} deg, residuals {np.round(np.linalg.norm(res, axis=1), 2).tolist()} m spread over travel; "
          f"stride scales {[x['stride_scale'] for x in stretch]}")


if __name__ == '__main__':
    main()
