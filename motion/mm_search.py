#!/usr/bin/env python3
"""mm_search.py: offline motion matching over a small mocap database (BVH files of one performer / style).

Why: crossfading a looped walk into a still idle (or snapping a keyed run onto a path) is what makes stops, starts and arrivals read
as fake. Real people decelerate over 2-3 steps, settle, shift weight and lean into a start. A capture database (100STYLE TR / FW / FR /
ID takes are full of real stops and starts at the room's walls) already contains those transitions; this tool finds them.

A QUERY is a desired pelvis-speed profile over a window plus optional constraints; every source window (at play rates within a band
kept near 1, so gravity still reads right: apparent g = rate^2 g) is scored, and the best windows are returned. A SCRIPT is a list of
queries placed on song time: the chosen windows are cut, joined at standing / matching poses (pose-matched junction search +
short inertialisation-style blend), turned so their travel follows the script headings, and written as one playthru-take-v1 in song
time (+ identity timemap with contacts) for retarget.py --timemap TM --song --align none.

Feature per source frame: smoothed pelvis xz speed, travel heading, body facing, feet contact (ankle height + speed), pelvis height.
Cost of a window = mean (v_src - v_des)^2 over the profile samples (m/s)^2
                 + w_rate (rate - 1)^2 + w_turn (unwanted travel-heading change, rad)^2 + w_face (facing change vs wanted, rad)^2
                 + constraint terms (still_at: both feet planted and v < 0.15 at the given times; move_at: v > given).

usage:
  mm_search.py --db A.bvh B.bvh ... --script SCRIPT.json --out-take T.json --out-tm TM.json [--top 5] [--report R.json]
SCRIPT (playthru-mm-script-v1):
  {"fps": 60, "t0": 85.6, "t1": 88.3, "lchar": 0.87, "rates": [0.9, 1.1],
   "segments": [
     {"name": "arrive", "from": 85.6, "to": 87.3, "profile": [[85.6, 1.2], [86.3, 1.2], [86.8, 0.0], [87.3, 0.0]],
      "still_after": 86.9, "heading_deg": 0, "pick": 0},
     {"name": "start", "from": 87.2, "to": 88.3, "profile": [[87.2, 0], [87.8, 0], [88.1, 2.2], [88.3, 2.4]],
      "turn_deg": -40, "heading_deg": -40, "exclude_src": [], "only_src": ["Neutral_FR"], "rates": [0.9, 1.1]}]}
  profile = [song_t, speed m/s] knots (linear); heading_deg = travel yaw of the segment's moving part (0 = +Z, atan2(x, z));
  turn_deg = wanted change of facing inside the window (e.g. a turning start); pick = rank of the result to use (default 0);
  only_src = source file name prefixes this segment may use (a character's set can mix styles per state: e.g. a hands-in-pockets
  walk and a plain run); rates = per-segment play-rate band (default: the script's);
  segments must overlap by >= 0.15 s: the junction frame is searched inside the overlap (lowest feet + pose mismatch).
"""
import sys, os, json, argparse, numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import make_take as MT   # noqa: E402

SM = MT.SMPL
J = {n: i for i, n in enumerate(SM)}


def qmat(Q):
    x, y, z, w = Q[..., 0], Q[..., 1], Q[..., 2], Q[..., 3]; M = np.zeros(Q.shape[:-1] + (3, 3))
    M[..., 0, 0] = 1 - 2 * (y * y + z * z); M[..., 0, 1] = 2 * (x * y - z * w); M[..., 0, 2] = 2 * (x * z + y * w)
    M[..., 1, 0] = 2 * (x * y + z * w); M[..., 1, 1] = 1 - 2 * (x * x + z * z); M[..., 1, 2] = 2 * (y * z - x * w)
    M[..., 2, 0] = 2 * (x * z - y * w); M[..., 2, 1] = 2 * (y * z + x * w); M[..., 2, 2] = 1 - 2 * (x * x + y * y); return M


def facing(P):   # body forward yaw (atan2(x, z)) from the hips' left axis
    hl = P[:, J['L_Hip']] - P[:, J['R_Hip']]; return np.arctan2(-hl[:, 2], hl[:, 0])


def load(path, prof):
    names, Gr, Gp, rest, fps = MT.load_bvh(path, 0, 10 ** 9); ix = {n: i for i, n in enumerate(names)}; sj = [ix[prof['map'][s]] for s in SM]
    P = np.stack([Gp[j] for j in sj], 1); G = np.stack([Gr[j] for j in sj], 1); RS = np.stack([rest[j] for j in sj], 0); RS = RS - RS[0]
    H = MT.smooth(P[:, 0, [0, 2]], 7); v = np.gradient(H, axis=0) * fps; sp = np.linalg.norm(v, axis=1)
    fa = np.unwrap(MT.smooth(np.unwrap(facing(P))[:, None], 9)[:, 0])
    con = {}
    for s in 'LR':
        a = P[:, J[s + '_Ankle']]; f = P[:, J[s + '_Foot']]; va = np.linalg.norm(np.gradient(a[:, [0, 2]], axis=0), axis=1) * fps
        vf = np.linalg.norm(np.gradient(f[:, [0, 2]], axis=0), axis=1) * fps
        lo = np.percentile(a[:, 1], 3); lf = np.percentile(f[:, 1], 3)
        con[s] = (((a[:, 1] - lo) < 0.035) & (va < 0.35)) | (((f[:, 1] - lf) < 0.03) & (vf < 0.35))
    d = {'path': path, 'name': os.path.basename(path), 'P': P, 'G': G, 'RS': RS, 'fps': fps, 'sp': sp, 'v': v, 'face': fa, 'con': con}
    d['feat'] = feats(P); return d


def feats(P):   # per-frame pose features (feet, ankles, wrists, head relative to the pelvis, in the body's facing frame)
    f = facing(P); c, s_ = np.cos(-f), np.sin(-f); X = P - P[:, :1]
    x = X[..., 0] * c[:, None] + X[..., 2] * s_[:, None]; z = -X[..., 0] * s_[:, None] + X[..., 2] * c[:, None]
    Y = np.stack([x, X[..., 1], z], -1)[:, [J['L_Foot'], J['R_Foot'], J['L_Ankle'], J['R_Ankle'], J['L_Wrist'], J['R_Wrist'], J['Head']]]
    return Y.reshape(len(P), -1)


def profile_at(knots, t):
    k = np.array(knots, float); return np.interp(t, k[:, 0], k[:, 1])


def search(db, seg, rates, top=5, w_rate=2.0, w_turn=0.6, w_face=0.8, step=2, prev=None, w_pose=None):
    """score every (file, start frame, rate); returns the best `top` windows (non-overlapping per file)."""
    ta, tb = float(seg['from']), float(seg['to']); ts = np.arange(ta, tb + 1e-9, 0.05); vd = profile_at(seg['profile'], ts)
    still_after = seg.get('still_after'); move_after = seg.get('move_after'); still_before = seg.get('still_before')
    want_turn = np.radians(seg.get('turn_deg', 0.0)); res = []; w_pose = float(seg.get('w_pose', 3.0)) if w_pose is None else w_pose
    # pose continuity (motion matching's pose term): the candidate's pose at the overlap reference time vs the previous part's pose
    t_ref = None if prev is None else float(seg.get('match_at', min(prev['song'][-1], ta + 0.1)))
    pf = None if prev is None else feats(prev['P'][[int(round((t_ref - prev['song'][0]) * (len(prev['song']) - 1) / (prev['song'][-1] - prev['song'][0])))]])[0]
    only = seg.get('only_src'); rates = seg.get('rates', rates)
    for di, d in enumerate(db):
        fps = d['fps']; F = len(d['sp']); excl = seg.get('exclude_src', [])
        if only and not any(d['name'].startswith(o) for o in only): continue   # e.g. a style per state: walk from one style, run from another
        for r in np.arange(rates[0], rates[1] + 1e-9, 0.05):
            off = (ts - ta) * r * fps; span = int(np.ceil(off[-1])) + 1
            lo, hi = d.get('valid', (0, F - 1))
            for s0 in range(lo, min(F, hi) - span - 1, step):
                if any(e[0] == d['name'] and e[1] <= s0 / fps <= e[2] for e in excl): continue
                fi = (s0 + off).astype(int); vs = d['sp'][fi] * r   # distance per song second = v_src * rate
                c = np.mean((vs - vd) ** 2) + w_rate * (r - 1) ** 2
                fa = d['face'][fi]; turn = fa[-1] - fa[0]; c += w_face * (turn - want_turn) ** 2
                mv = vd > 0.3
                if mv.sum() > 3:   # travel heading should stay steady while moving (no unwanted curves)
                    vv = d['v'][fi[mv]]; hd = np.unwrap(np.arctan2(vv[:, 0], vv[:, 1])); c += w_turn * np.ptp(hd) ** 2 * 0.25
                    if not seg.get('side_ok'):   # travel forward (along the body's facing), not side- or back-stepping
                        rel = (hd - d['face'][fi[mv]] + np.pi) % (2 * np.pi) - np.pi; c += 0.5 * np.mean(rel ** 2)
                if still_after is not None:
                    m = ts >= still_after
                    if m.any():
                        both = d['con']['L'][fi[m]] & d['con']['R'][fi[m]]; c += 0.5 * np.mean(~both) + 2 * np.mean(np.maximum(vs[m] - 0.12, 0) ** 2)
                if still_before is not None:
                    m = ts <= still_before
                    if m.any():
                        both = d['con']['L'][fi[m]] & d['con']['R'][fi[m]]; c += 0.5 * np.mean(~both)
                if pf is not None:
                    k = min(int(s0 + (t_ref - ta) * r * fps), F - 1); c += w_pose * np.linalg.norm(d['feat'][k] - pf) ** 2
                res.append((float(c), di, s0, float(r), float(turn)))
    res.sort(key=lambda x: x[0]); out = []
    for c in res:
        if any(o[1] == c[1] and abs(o[2] - c[2]) < db[c[1]]['fps'] * 0.6 for o in out): continue
        out.append(c)
        if len(out) >= top: break
    return out


def cut(d, s0, r, song):
    """source window starting at frame s0 played at rate r, sampled at the song times (song[0] -> s0)."""
    fps = d['fps']; fi = s0 + (song - song[0]) * r * fps; i0 = np.clip(np.floor(fi).astype(int), 0, len(d['P']) - 2); u = (fi - i0)
    P = d['P'][i0] * (1 - u)[:, None, None] + d['P'][i0 + 1] * u[:, None, None]
    Q0 = MT.m2q(d['G'][i0].reshape(-1, 3, 3)).reshape(len(i0), 22, 4); Q1 = MT.m2q(d['G'][i0 + 1].reshape(-1, 3, 3)).reshape(len(i0), 22, 4)
    Q1[np.sum(Q0 * Q1, -1) < 0] *= -1; Q = Q0 * (1 - u)[:, None, None] + Q1 * u[:, None, None]; Q /= np.linalg.norm(Q, axis=-1, keepdims=True)
    ii = np.round(fi).astype(int).clip(0, len(d['P']) - 1); con = {s: d['con'][s][ii].copy() for s in 'LR'}
    return P, Q, con


def rot_about(P, Q, yaw, pivot):
    R = MT.roty(np.array([yaw]))[0]; X = np.einsum('ij,fkj->fki', R, P - pivot) + pivot; G = np.einsum('ij,fkjl->fkil', R, qmat(Q))
    return X, MT.m2q(G.reshape(-1, 3, 3)).reshape(Q.shape)


def steer(P, Q, song, ang, ta, tb):
    x = np.clip((song - ta) / max(tb - ta, 1e-6), 0, 1); th = ang * x * x * (3 - 2 * x)
    pel = P[:, 0].copy(); out = P.copy(); Qo = Q.copy(); cur = pel[0].copy()
    for i in range(len(P)):
        if i: cur = cur + MT.roty(np.array([th[i]]))[0] @ (pel[i] - pel[i - 1]) * [1, 0, 1] + [0, pel[i, 1] - pel[i - 1, 1], 0]
        R = MT.roty(np.array([th[i]]))[0]; out[i] = (P[i] - pel[i]) @ R.T + cur; Qo[i] = MT.m2q(np.einsum('ij,kjl->kil', R, qmat(Q[i])))
    return out, Qo


def feat(P, i):   # pose feature at frame i: feet + hands + head relative to the pelvis in its facing frame
    f = facing(P[i:i + 1])[0]; R = MT.roty(np.array([-f]))[0]; X = (P[i] - P[i, 0]) @ R.T
    return X[[J['L_Foot'], J['R_Foot'], J['L_Ankle'], J['R_Ankle'], J['L_Wrist'], J['R_Wrist'], J['Head']]].ravel()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--db', nargs='+', required=True); ap.add_argument('--script', required=True); ap.add_argument('--out-take')
    ap.add_argument('--out-tm'); ap.add_argument('--top', type=int, default=5); ap.add_argument('--report'); ap.add_argument('--profile', default='100style')
    ap.add_argument('--blend', type=float, default=0.25, help='junction blend (s)')
    ap.add_argument('--cuts', help='100STYLE Frame_Cuts.csv: only frames inside <TYPE>_START..<TYPE>_STOP are used (outside = capture '
                    'setup: the actor walks to the start mark with T-pose arms)')
    a = ap.parse_args(); S = json.load(open(a.script)); prof = MT.PROFILES[a.profile]
    db = [load(p, prof) for p in a.db]
    if a.cuts:
        import csv
        rows = {r['STYLE_NAME']: r for r in csv.DictReader(open(a.cuts))}
        for d in db:
            st, ty = os.path.splitext(d['name'])[0].rsplit('_', 1); r = rows.get(st, {})
            if r.get(ty + '_START', 'N/A') not in ('N/A', ''): d['valid'] = (int(r[ty + '_START']), int(r[ty + '_STOP']))
    fps = float(S.get('fps', 60)); rates = S.get('rates', [0.9, 1.1])
    rep = {'segments': []}; parts = []
    for seg in S['segments']:
        top = search(db, seg, rates, a.top, prev=parts[-1] if parts else None); pick = top[min(int(seg.get('pick', 0)), len(top) - 1)]
        rep['segments'].append({'name': seg.get('name'), 'top': [{'cost': round(c, 4), 'file': db[di]['name'], 'src_t': round(s0 / db[di]['fps'], 3), 'rate': round(r, 2),
                                'turn_deg': round(np.degrees(tn), 1)} for c, di, s0, r, tn in top], 'picked': int(seg.get('pick', 0))})
        c, di, s0, r, tn = pick; song = np.arange(seg['from'], seg['to'] + 1e-9, 1 / fps)
        P, Q, con = cut(db[di], s0, r, song)
        # turn the window so its moving part travels along heading_deg (or, if it never moves, faces heading_deg at its start)
        vd = profile_at(seg['profile'], song); mv = vd > 0.3
        if mv.sum() > 3:
            d = P[np.where(mv)[0][-1], 0, [0, 2]] - P[np.where(mv)[0][0], 0, [0, 2]]; cur = np.arctan2(d[0], d[1])
        else: cur = facing(P[:1])[0]
        want = np.radians(seg.get('heading_deg', 0.0)); P, Q = rot_about(P, Q, want - cur, P[0, 0] * [1, 0, 1])
        if seg.get('steer_deg'):   # orientation warping: extra yaw eased in over [steer_from, steer_to]; root displacement rotated with it
            P, Q = steer(P, Q, song, np.radians(seg['steer_deg']), *seg.get('steer_window', [song[0], song[-1]]))
        parts.append({'seg': seg, 'song': song, 'P': P, 'Q': Q, 'con': con, 'src': db[di]['name'], 'src_t': s0 / db[di]['fps'], 'rate': r, 'RS': db[di]['RS']})
        print(f"{seg.get('name')}: {db[di]['name']} @ {s0 / db[di]['fps']:.2f}s rate {r:.2f} cost {c:.4f}  (next: " +
              ', '.join(f"{db[x[1]]['name']}@{x[2] / db[x[1]]['fps']:.1f} {x[0]:.3f}" for x in top[1:3]) + ')')
    # junctions: inside each overlap pick the frame with the lowest pose mismatch, align part k (yaw about the pelvis + xz) to part k-1
    for k in range(1, len(parts)):
        A, B = parts[k - 1], parts[k]; lo, hi = max(A['song'][0], B['song'][0]), min(A['song'][-1], B['song'][-1])
        if hi - lo < 0.1: raise SystemExit(f'segments {k - 1}/{k} overlap only {hi - lo:.2f} s (need >= 0.15)')
        cand = np.arange(lo + a.blend / 2, hi - a.blend / 2 + 1e-9, 1 / fps) if hi - lo > a.blend else np.array([(lo + hi) / 2])
        best = None
        for tj in cand:
            ia = int(round((tj - A['song'][0]) * fps)); ib = int(round((tj - B['song'][0]) * fps))
            e = np.linalg.norm(feat(A['P'], ia) - feat(B['P'], ib)); e += 0.3 * abs(np.linalg.norm(np.gradient(A['P'][:, 0, [0, 2]], axis=0)[ia]) - np.linalg.norm(np.gradient(B['P'][:, 0, [0, 2]], axis=0)[ib])) * fps
            if best is None or e < best[0]: best = (e, tj, ia, ib)
        e, tj, ia, ib = best; B['junction'] = tj; B['junction_err'] = e
        dy = facing(A['P'][ia:ia + 1])[0] - facing(B['P'][ib:ib + 1])[0]
        if not B['seg'].get('keep_heading'):
            B['P'], B['Q'] = rot_about(B['P'], B['Q'], dy, B['P'][ib, 0] * [1, 0, 1])
        dd = A['P'][ia, 0] - B['P'][ib, 0]; dd[1] = 0; B['P'] = B['P'] + dd
        rep['segments'][k]['junction'] = {'t': round(tj, 3), 'pose_err': round(float(e), 3), 'yaw_fix_deg': round(float(np.degrees(dy)), 1)}
    t0 = parts[0]['song'][0]; t1 = parts[-1]['song'][-1]; song = np.arange(t0, t1 + 1e-9, 1 / fps); n = len(song)
    P = np.zeros((n, 22, 3)); Qo = np.zeros((n, 22, 4)); con = {s: np.zeros(n, bool) for s in 'LR'}
    for i, t in enumerate(song):
        ws = []
        for k, p in enumerate(parts):
            j = int(round((t - p['song'][0]) * fps))
            if j < 0 or j >= len(p['song']): continue
            w = 1.0
            if k > 0:
                x = np.clip((t - (p['junction'] - a.blend / 2)) / a.blend, 0, 1); w = min(w, x * x * (3 - 2 * x))
            if k < len(parts) - 1:
                x = np.clip(((parts[k + 1]['junction'] + a.blend / 2) - t) / a.blend, 0, 1); w = min(w, x * x * (3 - 2 * x))
            if w > 0: ws.append((p, j, w))
        tot = sum(x[2] for x in ws); pp = np.zeros((22, 3)); qq = np.zeros((22, 4)); ref = ws[0][0]['Q'][ws[0][1]]
        for p, j, w in ws:
            q = p['Q'][j].copy(); q[np.sum(q * ref, -1) < 0] *= -1; pp += w / tot * p['P'][j]; qq += w / tot * q
        P[i] = pp; Qo[i] = qq / np.linalg.norm(qq, axis=-1, keepdims=True); top = max(ws, key=lambda x: x[2])
        for s in 'LR': con[s][i] = bool(top[0]['con'][s][top[1]])
    # global placement: optional mark = pelvis xz at song time (applied by the caller's character placement otherwise)
    if a.report:
        rep['take'] = {'t0': float(t0), 't1': float(t1), 'travel_m': round(float(np.linalg.norm(P[-1, 0, [0, 2]] - P[0, 0, [0, 2]])), 3)}
        json.dump(rep, open(a.report, 'w'), indent=1)
    if not a.out_take: return
    take = {'format': 'playthru-take-v1', 'fps': fps, 'names': SM, 'parents': MT.PAR, 'rest': np.round(parts[0]['RS'], 5).tolist(), 'L': n,
            'P': P.round(5).tolist(), 'Q': Qo.round(6).tolist(), 'contact': {s: {'flag': con[s].astype(int).tolist()} for s in 'RL'}, 't0': float(t0),
            'source': {'kind': 'mm_search', 'credit': S.get('credit'), 'parts': [{'name': p['seg'].get('name'), 'src': p['src'], 'src_t': round(p['src_t'], 3),
                       'rate': round(p['rate'], 2), 'song': [round(p['song'][0], 3), round(p['song'][-1], 3)], 'junction': round(p.get('junction', p['song'][0]), 3)} for p in parts]}}
    json.dump(take, open(a.out_take, 'w'))
    cl = {}
    for s, key in (('L', 'left'), ('R', 'right')):
        c = con[s].astype(int); d = np.diff(np.concatenate([[0], c, [0]])); A_ = np.where(d == 1)[0]; B_ = np.where(d == -1)[0] - 1
        cl[key] = [[round(float(song[x]), 4), round(float(song[y]), 4), round(float(song[x] - t0), 4), round(float(song[y] - t0), 4)] for x, y in zip(A_, B_)]
    TM = {'format': 'playthru-timemap-v1', 'clip': os.path.splitext(os.path.basename(a.out_take))[0], 'take_fps': fps, 'take_frames': n,
          'song_range': [float(t0), float(song[-1])], 'rate': fps, 'tA': float(t0), 'song': song.round(6).tolist(), 'take_t': (song - t0).round(6).tolist(),
          'contacts': cl, 'source': 'mm_search.py'}
    json.dump(TM, open(a.out_tm, 'w'))


if __name__ == '__main__':
    main()
