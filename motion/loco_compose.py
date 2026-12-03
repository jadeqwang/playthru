#!/usr/bin/env python3
"""loco_compose.py: a character's LOCOMOTION SET (idle / walk / run ... states, each a mocap segment) + a beat-grid SEQUENCE of states
-> one playthru-take-v1 in song time (+ identity timemap with contacts), ready for retarget.py --timemap TM --song --align none.

The game-style idea: a character owns one canonical set of locomotion clips (its idle, walk, run, maybe a dance-walk), reused in every
scene; a scene only says which state plays on which beats. Each gait state is ONE seamless stride found automatically in the source
(left heel strike -> next left heel strike; lowest loop error, straight, optional speed preference; the residual is spread over the
stride), looped with root motion (stride vector per cycle, so planted feet do not slide) and time-warped onto the beat grid: left strike on
a beat, right strike `step_beats` later. Idle states play at real speed with the slow drift removed. Consecutive states are joined with a
root-continuous crossfade centred on the boundary beat; the incoming gait is phased so the SAME foot strikes on that beat on both sides
(a synced blend, as in a game's locomotion blend space), so legs never scissor.

usage: loco_compose.py --set SET.json --seq SEQ.json --out-take T.json --out-tm TM.json

SET (playthru-loco-set-v1, paths relative to the file):
  {"id": "...", "lchar": 0.75, "profile": "100style", "credit": "...",
   "states": {"idle": {"bvh": "X_ID.bvh", "t0": 2.0, "dur": 5.0},
              "walk": {"bvh": "X_FW.bvh", "step_beats": 2},
              "run":  {"bvh": "X_FR.bvh", "step_beats": 1, "speed_weight": 5}}}
  gait options: t0 / dur (search window in the source, default whole file), min_speed, speed_weight (prefer faster strides),
  heel_tol, contact_speed (contact flags).
SEQ (playthru-loco-seq-v1): {"beats": "timing.json", "start_beat": 230, "xfade_s": 0.3, "pre_s": 0.5, "heading_deg": 0,
   "seq": [["idle", 4], ["walk", 8], ["run", 8, {"heading_deg": 30}], ["idle", 4]]}
   (state, length in beats (may be fractional: a state can start between beats; strikes stay on whole beats), optional per-state
   heading; heading 0 = travel along +X, i.e. world yaw atan2(x, z) = heading + 90 deg; turns happen inside the crossfade)
"""
import sys, os, json, argparse, subprocess, numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import make_take as MT   # noqa: E402  (BVH loader, profiles, quaternion helpers, beat grid)

SM = MT.SMPL


def qmat(Q):
    x, y, z, w = Q[..., 0], Q[..., 1], Q[..., 2], Q[..., 3]; M = np.zeros(Q.shape[:-1] + (3, 3))
    M[..., 0, 0] = 1 - 2 * (y * y + z * z); M[..., 0, 1] = 2 * (x * y - z * w); M[..., 0, 2] = 2 * (x * z + y * w)
    M[..., 1, 0] = 2 * (x * y + z * w); M[..., 1, 1] = 1 - 2 * (x * x + z * z); M[..., 1, 2] = 2 * (y * z - x * w)
    M[..., 2, 0] = 2 * (x * z - y * w); M[..., 2, 1] = 2 * (y * z + x * w); M[..., 2, 2] = 1 - 2 * (x * x + y * y); return M


def facing(P):   # body forward yaw (rad, atan2(x, z)) from the hips' left axis
    hl = P[:, SM.index('L_Hip')] - P[:, SM.index('R_Hip')]; f = np.stack([-hl[:, 2], hl[:, 0]], 1)   # (fx, fz)
    return np.arctan2(f[:, 0], f[:, 1])


def rot_take(P, Q, yaw, pivot):
    R = MT.roty(np.full(len(P), yaw)); X = P - pivot; X = np.einsum('fij,fkj->fki', R, X) + pivot
    G = R[:, None] @ qmat(Q); return X, MT.m2q(G)


def idle_take(st, base, song, fps, prof, heading):
    """idle: the stillest window of the source (least foot travel) of the needed length, real speed, facing the heading."""
    P0, G0, RS, fps0 = load_seg(os.path.join(base, st['bvh']), st.get('t0', 0.0), st.get('dur', 0), prof)
    n = len(song); need = int(np.ceil((n - 1) / fps * fps0)) + 2
    if need >= len(P0): raise SystemExit(f"idle source too short: need {need / fps0:.2f} s, have {len(P0) / fps0:.2f}")
    A = np.stack([P0[:, SM.index('L_Ankle'), :], P0[:, SM.index('R_Ankle'), :], P0[:, SM.index('L_Foot'), :], P0[:, SM.index('R_Foot'), :]], 1)[:, :, [0, 2]]
    best = None
    for s0 in range(0, len(P0) - need, max(1, int(fps0 / 10))):
        w = A[s0:s0 + need]; sc = np.linalg.norm(w - w[:1], axis=-1).max(axis=0).sum()
        if best is None or sc < best[0]: best = (sc, s0)
    s0 = best[1]; P = P0[s0:s0 + need]; Q = MT.m2q(G0[s0:s0 + need])
    tt = np.arange(n) / fps; fi = tt * fps0; i0 = np.floor(fi).astype(int); i1 = np.minimum(i0 + 1, len(P) - 1); u = (fi - i0)[:, None, None]
    Ps = P[i0] * (1 - u) + P[i1] * u; qa, qb = Q[i0], Q[i1].copy(); qb[np.sum(qa * qb, -1) < 0] *= -1; Qs = qa * (1 - u) + qb * u
    Qs /= np.linalg.norm(Qs, axis=-1, keepdims=True)
    yaw = heading - np.median(facing(Ps)); Ps, Qs = rot_take(Ps, Qs, yaw, Ps[0, 0])
    con = {}
    for s in 'LR':
        a = Ps[:, SM.index(s + '_Ankle')]; v = np.linalg.norm(np.gradient(a[:, [0, 2]], axis=0), axis=1) * fps
        con[s] = ((a[:, 1] - np.percentile(a[:, 1], 5)) < 0.03) & (v < 0.25)
    info = {'bvh': st['bvh'], 'src_t': [round((st.get('t0', 0) * fps0 + s0) / fps0, 3), round((st.get('t0', 0) * fps0 + s0 + need) / fps0, 3)],
            'foot_travel_cm': round(float(best[0]) * 100, 1)}
    return Ps, Qs, con, RS, info


def rotvec(M):   # (...,3,3) -> rotation vectors
    c = np.clip((M[..., 0, 0] + M[..., 1, 1] + M[..., 2, 2] - 1) / 2, -1, 1); ang = np.arccos(c)
    v = np.stack([M[..., 2, 1] - M[..., 1, 2], M[..., 0, 2] - M[..., 2, 0], M[..., 1, 0] - M[..., 0, 1]], -1)
    s = np.sin(ang); f = np.where(s > 1e-6, ang / (2 * np.maximum(s, 1e-9)), 0.5); return v * f[..., None]


def rvmat(v):
    ang = np.linalg.norm(v, axis=-1); ax = v / np.maximum(ang, 1e-12)[..., None]; return MT.rot_axis(ax.reshape(-1, 3), ang.reshape(-1)).reshape(v.shape[:-1] + (3, 3))


def load_seg(path, t0, dur, prof):
    hdr = open(path).read(200000); fps0 = 1.0 / float(hdr.split('Frame Time:')[1].split()[0])
    f0 = int(t0 * fps0); f1 = int((t0 + dur) * fps0) if dur else 10 ** 9
    names, Gr, Gp, rest, _ = MT.load_bvh(path, f0, f1); ix = {n: i for i, n in enumerate(names)}; sj = [ix[prof['map'][s]] for s in SM]
    P = np.stack([Gp[j] for j in sj], 1); G = np.stack([Gr[j] for j in sj], 1); RS = np.stack([rest[j] for j in sj], 0); RS -= RS[0]
    return P, G, RS, fps0


def heel_strikes(P, fps):   # Zeni: heel strike = max forward ankle vs pelvis (travel direction from the smoothed pelvis)
    H = P[:, 0]; Hs = MT.smooth(H, fps); v = np.gradient(Hs, axis=0) * fps; v[:, 1] = 0; fw = v / np.maximum(np.linalg.norm(v, axis=1), 1e-6)[:, None]
    out = {}; w = int(0.12 * fps)
    for s in 'LR':
        xa = MT.smooth(np.sum((P[:, SM.index(s + '_Ankle')] - H) * fw, 1), 5)
        out[s] = [i for i in range(w, len(P) - w) if xa[i] == xa[i - w:i + w + 1].max()]
    return out


def find_cycle(st, base, prof):
    """best seamless stride (L heel strike -> next L heel strike) in the state's source window: low loop error, straight, at speed."""
    P, G, RS, fps0 = load_seg(os.path.join(base, st['bvh']), st.get('t0', 0.0), st.get('dur', 0), prof)
    hs = heel_strikes(P, fps0); L, R = hs['L'], hs['R']; best = None
    for a, c in zip(L[:-1], L[1:]):
        bs = [b for b in R if a < b < c]
        if len(bs) != 1 or not (0.3 * fps0 < c - a < 2.5 * fps0): continue
        H = P[a:c + 1, 0, [0, 2]]; d = H[-1] - H[0]; sp = np.linalg.norm(d) / ((c - a) / fps0)
        if sp < st.get('min_speed', 0.3): continue
        dd = np.diff(H[::max(1, int(fps0 / 15))], axis=0); hd = np.unwrap(np.arctan2(dd[:, 0], dd[:, 1])); turn = np.degrees(np.ptp(hd)) if len(hd) > 1 else 0
        yaw = np.arctan2(d[0], d[1])
        ra = np.einsum('ij,kjl->kil', MT.roty(np.array([-yaw]))[0], G[a]); rc = np.einsum('ij,kjl->kil', MT.roty(np.array([-yaw]))[0], G[c])
        err = np.degrees(np.linalg.norm(rotvec(rc @ ra.transpose(0, 2, 1)), axis=-1)).mean() + 100 * abs(P[c, 0, 1] - P[a, 0, 1])
        score = err + 0.3 * turn - st.get('speed_weight', 0.0) * sp
        if best is None or score < best[0]: best = (score, a, bs[0], c, err, turn, sp)
    if best is None: raise SystemExit(f"no clean stride in {st['bvh']}")
    _, a, b, c, err, turn, sp = best
    N = c - a; Pc = P[a:c + 1].copy(); Gc = G[a:c + 1].copy(); d = Pc[-1, 0, [0, 2]] - Pc[0, 0, [0, 2]]; yaw = np.arctan2(d[0], d[1])
    Ry = MT.roty(np.array([-yaw]))[0]; o = Pc[0, 0].copy(); o[1] = 0
    Pc = np.einsum('ij,fkj->fki', Ry, Pc - o); Gc = np.einsum('ij,fkjl->fkil', Ry, Gc)   # travel now along +Z, start at the origin
    stride = np.array([0.0, 0.0, np.linalg.norm(d)]); u = (np.arange(N + 1) / N)[:, None, None]
    Pc = Pc - u * ((Pc[-1] - Pc[0]) - stride)[None]                      # close the loop: positions
    r = rotvec(Gc[-1] @ Gc[0].transpose(0, 2, 1))                         # close the loop: rotations (residual spread over the stride)
    Gc = rvmat(-u * r[None]) @ Gc
    con = {}
    for s in 'LR':
        an = Pc[:, SM.index(s + '_Ankle')]; vel = np.linalg.norm(np.gradient(an[:, [0, 2]], axis=0), axis=1) * fps0
        con[s] = ((an[:, 1] - an[:, 1].min()) < st.get('heel_tol', 0.03)) & (vel < st.get('contact_speed', 0.5))
    info = {'bvh': st['bvh'], 'src_t': [round((st.get('t0', 0) * fps0 + a) / fps0, 3), round((st.get('t0', 0) * fps0 + c) / fps0, 3)],
            'cycle_s': round(N / fps0, 3), 'r_strike_frac': round((b - a) / N, 3), 'speed_mps': round(float(sp), 3),
            'cadence_spm': round(120 * fps0 / N, 1), 'loop_err_deg': round(float(err), 2), 'turn_deg': round(float(turn), 1)}
    return {'P': Pc, 'Q': MT.m2q(Gc), 'con': con, 'N': N, 'b': (b - a) / N, 'stride': stride, 'RS': RS, 'info': info}


def beat_index(B, t):   # inverse of make_take.beat_time
    if t <= B[0]: return (t - B[0]) / (B[1] - B[0])
    if t >= B[-1]: return len(B) - 1 + (t - B[-1]) / (B[-1] - B[-2])
    k = int(np.searchsorted(B, t) - 1); return k + (t - B[k]) / (B[k + 1] - B[k])


def gait_take(cy, song, B, anchor, step_beats, heading):
    """loop the stride on the beat grid: L strike on beat `anchor` + 2k*step_beats, R strike half a stride later (also on a beat)."""
    n = len(song); N = cy['N']; P = np.zeros((n, 22, 3)); Q = np.zeros((n, 22, 4)); con = {s: np.zeros(n, bool) for s in 'LR'}
    for i, t in enumerate(song):
        c = (beat_index(B, t) - anchor) / (2 * step_beats); k = np.floor(c); ph = c - k
        fr = (ph / 0.5 * cy['b'] if ph < 0.5 else cy['b'] + (ph - 0.5) / 0.5 * (1 - cy['b'])) * N
        j0 = int(np.floor(fr)); j1 = min(j0 + 1, N); u = fr - j0
        P[i] = cy['P'][j0] * (1 - u) + cy['P'][j1] * u + k * cy['stride']
        qa, qb = cy['Q'][j0], cy['Q'][j1].copy(); qb[np.sum(qa * qb, -1) < 0] *= -1; q = qa * (1 - u) + qb * u; Q[i] = q / np.linalg.norm(q, axis=-1, keepdims=True)
        jj = j0 if u < 0.5 else j1
        for s in 'LR': con[s][i] = cy['con'][s][jj]
    R = MT.roty(np.full(n, heading)); P = np.einsum('fij,fkj->fki', R, P); Q = MT.m2q(R[:, None] @ qmat(Q))
    return P, Q, con


def strike_at(anchor, step_beats, bb):   # which foot strikes on beat bb for a loop anchored at `anchor` (None if no strike on bb)
    c = (bb - anchor) / step_beats
    if abs(c - round(c)) > 1e-6: return None
    return 'L' if int(round(c)) % 2 == 0 else 'R'


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--set', required=True); ap.add_argument('--seq', required=True); ap.add_argument('--out-take', required=True)
    ap.add_argument('--out-tm', required=True); ap.add_argument('--fps', type=float, default=60.0)
    a = ap.parse_args()
    S = json.load(open(a.set)); base = os.path.dirname(os.path.abspath(a.set)); Q_ = json.load(open(a.seq)); qbase = os.path.dirname(os.path.abspath(a.seq))
    beats_path = os.path.join(qbase, Q_['beats']); B = MT.load_beats(beats_path); fps = a.fps
    prof_name = S.get('profile', '100style'); prof = MT.PROFILES[prof_name]; lchar = float(S.get('lchar', 0.75))
    heading = np.radians(Q_.get('heading_deg', 0.0)); heading = np.pi / 2 + heading   # 0 deg = travel along +X (yaw atan2(x,z) = 90)
    xf = float(Q_.get('xfade_s', 0.3)); pre = float(Q_.get('pre_s', 0.5))
    b = float(Q_['start_beat']); segs = []
    for ent in Q_['seq']:
        st_name, nb = ent[0], float(ent[1]); opt = ent[2] if len(ent) > 2 else {}
        segs.append((st_name, b, b + nb, opt)); b += nb
    T0 = MT.beat_time(B, segs[0][1]) - pre; T1 = MT.beat_time(B, segs[-1][2]); song = np.arange(int(round((T1 - T0) * fps)) + 1) / fps + T0; n = len(song)
    parts = []; log = []; cycles = {}
    for k, (nm, ba, bb, opt) in enumerate(segs):
        hd = np.pi / 2 + np.radians(opt['heading_deg']) if 'heading_deg' in opt else heading
        st = dict(S['states'][nm]); sa = (song[0] - 1 if k == 0 else MT.beat_time(B, ba) - xf); sb = song[-1] + 1 if k == len(segs) - 1 else MT.beat_time(B, bb) + xf
        m = (song >= sa - 1e-9) & (song <= sb + 1e-9); idx = np.where(m)[0]; ssa, ssb = song[idx[0]], song[idx[-1]]
        if 'step_beats' not in st:
            P, Qq, con, RS, src = idle_take(st, base, song[idx], fps, prof, hd); log.append(f'{nm} beats {ba:g}-{bb:g}: {json.dumps(src)}')
        else:
            sb_ = float(st['step_beats']); cy = cycles.setdefault(nm, find_cycle(st, base, prof)); want = 'L'
            if parts and parts[-1].get('anchor') is not None:
                want = strike_at(parts[-1]['anchor'], parts[-1]['step_beats'], ba) or 'L'
            b1 = float(np.ceil(ba - 1e-6))   # strikes stay on whole beats; a state may start between beats (push-off)
            anchor = b1 if want == 'L' else b1 - sb_
            P, Qq, con = gait_take(cy, song[idx], B, anchor, sb_, hd); RS = cy['RS']; src = cy['info']
            rate = cy['info']['cycle_s'] / (MT.beat_time(B, ba + 2 * sb_) - MT.beat_time(B, ba))
            log.append(f"{nm} beats {ba:g}-{bb:g}: {json.dumps(cy['info'])}  strike {want} on beat {ba:g}, play rate {rate:.2f}")
        parts.append({'anchor': (anchor if 'step_beats' in st else None), 'step_beats': st.get('step_beats'), 'state': nm, 'idx': idx, 'song': song[idx], 'P': P, 'Q': Qq, 'con': con, 'RS': RS, 'beats': (ba, bb), 'src': src})
    # root continuity: each part translated so its pelvis xz meets the previous part's at the boundary beat (centre of the crossfade)
    for k in range(1, len(parts)):
        p0, p1 = parts[k - 1], parts[k]; tb = MT.beat_time(B, p1['beats'][0])
        i0 = int(np.argmin(np.abs(p0['song'] - tb))); i1 = int(np.argmin(np.abs(p1['song'] - tb)))
        d = p0['P'][i0, 0] - p1['P'][i1, 0]; d[1] = 0; p1['P'] = p1['P'] + d
    # blend
    P = np.zeros((n, 22, 3)); Qo = np.zeros((n, 22, 4)); W = np.zeros(n); con = {s: np.zeros(n, bool) for s in 'LR'}
    acc = None
    for k, p in enumerate(parts):
        w = np.ones(len(p['idx']))
        if k > 0:
            tb = MT.beat_time(B, p['beats'][0]); x = np.clip((p['song'] - (tb - xf / 2)) / xf, 0, 1); w = np.minimum(w, x * x * (3 - 2 * x))
        if k < len(parts) - 1:
            tb = MT.beat_time(B, p['beats'][1]); x = np.clip(((tb + xf / 2) - p['song']) / xf, 0, 1); w = np.minimum(w, x * x * (3 - 2 * x))
        p['w'] = w
    for i in range(n):
        ws = [];
        for p in parts:
            j = np.searchsorted(p['idx'], i)
            if j < len(p['idx']) and p['idx'][j] == i and p['w'][j] > 0: ws.append((p, j, p['w'][j]))
        if not ws: raise SystemExit(f"frame {i} t {song[i]:.3f} not covered: " + str([(p["state"], round(p["song"][0], 3), round(p["song"][-1], 3)) for p in parts]))
        tot = sum(x[2] for x in ws)
        pp = np.zeros((22, 3)); qq = np.zeros((22, 4)); ref = ws[0][0]['Q'][ws[0][1]]
        for p, j, w in ws:
            q = p['Q'][j].copy(); q[np.sum(q * ref, -1) < 0] *= -1; pp += w / tot * p['P'][j]; qq += w / tot * q
        P[i] = pp; Qo[i] = qq / np.linalg.norm(qq, axis=-1, keepdims=True)
        top = max(ws, key=lambda x: x[2])
        for s in 'LR': con[s][i] = bool(top[0]['con'][s][top[1]])
    RS = parts[0]['RS']
    take = {'format': 'playthru-take-v1', 'fps': fps, 'names': SM, 'parents': MT.PAR, 'rest': np.round(RS, 5).tolist(), 'L': n, 'P': P.round(5).tolist(),
            'Q': Qo.round(6).tolist(), 'contact': {s: {'flag': con[s].astype(int).tolist()} for s in 'RL'}, 't0': float(T0),
            'source': {'kind': 'loco_compose', 'set': S.get('id'), 'credit': S.get('credit'), 'seq': Q_['seq'], 'start_beat': Q_['start_beat'],
                       'parts': [{'state': p['state'], 'beats': p['beats'], 'src': p['src']} for p in parts]}}
    json.dump(take, open(a.out_take, 'w'))
    cl = {}
    for s, key in (('L', 'left'), ('R', 'right')):
        c = con[s].astype(int); d = np.diff(np.concatenate([[0], c, [0]])); A = np.where(d == 1)[0]; Bq = np.where(d == -1)[0] - 1
        cl[key] = [[round(float(song[x]), 4), round(float(song[y]), 4), round(float(song[x] - T0), 4), round(float(song[y] - T0), 4)] for x, y in zip(A, Bq)]
    TM = {'format': 'playthru-timemap-v1', 'clip': os.path.splitext(os.path.basename(a.out_take))[0], 'take_fps': fps, 'take_frames': n,
          'song_range': [float(T0), float(song[-1])], 'rate': fps, 'tA': float(T0), 'song': song.round(6).tolist(), 'take_t': (song - T0).round(6).tolist(),
          'contacts': cl, 'states': [{'state': p['state'], 'from': float(MT.beat_time(B, p['beats'][0])), 'to': float(MT.beat_time(B, p['beats'][1]))} for p in parts],
          'source': 'loco_compose.py ' + str(S.get('id'))}
    json.dump(TM, open(a.out_tm, 'w'))
    print('\n'.join(log)); print(f'{S.get("id")}: {n} frames {T0:.3f}-{song[-1]:.3f}, travel {np.linalg.norm(P[-1, 0, [0, 2]] - P[0, 0, [0, 2]]):.2f} m (source units)')


if __name__ == '__main__':
    main()
