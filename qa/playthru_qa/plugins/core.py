"""core motion checks (a-f) on a bakeoff-pose-v1 file (any engine): integrity, geometry, interpenetration, feet, pops,
gravity, joint angles. Thresholds: qa/thresholds.json sections "core" + "params". Format + check descriptions: qa/README.md.
Plugin key 'core' (see plugins/__init__.py). Ported verbatim (numerics unchanged) from the first production's check.py.
"""
import json, os, time, warnings
warnings.filterwarnings('ignore', category=RuntimeWarning)
import numpy as np
from .. import posefmt as PF
from ..posefmt import seg_dist, seg_seg_dist

KEY = 'core'
TH = {}          # set by configure(): thresholds.json "core"
PARAMS = {}      # thresholds.json "params"
G = 9.81
CORE = 0.7
LEGIT_ACC = {'hips': 30.0, 'limb': 150.0}   # m/s^2 allowance in the pop test (x dt^2): smooth motion this hard is not a pop


def configure(cfg):
    global TH, PARAMS, G, CORE, LEGIT_ACC
    TH = cfg.th('core'); PARAMS = cfg.T.get('params', {})
    G = PARAMS.get('gravity', 9.81); CORE = PARAMS.get('core_radius_frac', 0.7); LEGIT_ACC = dict(PARAMS.get('legit_acc_mps2', LEGIT_ACC))


def _p(group, key, default):
    return (PARAMS.get(group) or {}).get(key, default)


def status(v, th, higher_bad=True):
    if v is None or (isinstance(v, float) and not np.isfinite(v)): return 'PASS'
    w, f = th
    if higher_bad: return 'FAIL' if v >= f else 'WARN' if v >= w else 'PASS'
    return 'FAIL' if v <= f else 'WARN' if v <= w else 'PASS'


def worst(*ss):
    o = {'PASS': 0, 'INFO': 0, 'WARN': 1, 'FAIL': 2}
    return max(ss, key=lambda s: o[s]) if ss else 'PASS'


def runs(mask, minlen=1):
    m = np.r_[False, np.asarray(mask, bool), False]; d = np.diff(m.astype(int)); a = np.where(d == 1)[0]; b = np.where(d == -1)[0] - 1
    return [(i, j) for i, j in zip(a, b) if j - i + 1 >= minlen]


def unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-9)


def angle(a, b):
    return np.degrees(np.arccos(np.clip((unit(a) * unit(b)).sum(-1), -1, 1)))


def rot_between(a, b):
    """batched rotation matrices taking unit a -> unit b (minimal); antiparallel -> 180 deg about an axis perpendicular to a"""
    a = unit(a); b = unit(b); v = np.cross(a, b); c = (a * b).sum(-1); s = np.linalg.norm(v, axis=-1)
    K = np.zeros(a.shape[:-1] + (3, 3)); K[..., 0, 1] = -v[..., 2]; K[..., 0, 2] = v[..., 1]; K[..., 1, 0] = v[..., 2]; K[..., 1, 2] = -v[..., 0]; K[..., 2, 0] = -v[..., 1]; K[..., 2, 1] = v[..., 0]
    I = np.broadcast_to(np.eye(3), K.shape)
    f = np.where(s > 1e-6, (1 - c) / np.maximum(s * s, 1e-12), 0.0)[..., None, None]
    R = I + K + K @ K * f
    anti = c < -0.9999
    if anti.any():
        p = np.cross(a[anti], [1, 0, 0]); bad = np.linalg.norm(p, axis=-1) < 1e-3; p[bad] = np.cross(a[anti][bad], [0, 0, 1]); p = unit(p)
        R[anti] = 2 * p[..., :, None] * p[..., None, :] - np.eye(3)
    return R


class Char:
    def __init__(self, cid, c, doc):
        self.id = cid; self.names = list(c['joints']); self.ix = {n: i for i, n in enumerate(self.names)}; self.t = c['t']; self.P = c['pos']
        self.present = np.isfinite(self.P[:, self.ix['Hips']]).all(1) if 'Hips' in self.ix else np.zeros(len(self.t), bool)
        self.rate = 1 / np.median(np.diff(self.t)); self.ground = c.get('ground_y', doc.get('ground_y'))
        self.H = c.get('height_m') or float(np.nanpercentile(self.P[self.present][:, self.ix.get('HeadTop_End', self.ix.get('Head', 0)), 1], 90))
        self.surf = c.get('surface'); self.c = c
        self.R = c.get('radii') or PF.estimate_radii({**c, 'height_m': self.H})
        self.bones = [(b, ch) for b, ch in PF.bone_segments(self.names) if not b.startswith('Spring_')]
        if self.ground is None:
            self.ground = float(np.nanpercentile(np.nanmin(self.P[self.present][:, :, 1], 1), 3))

    def j(self, n):
        return self.P[:, self.ix[n]] if n in self.ix else None

    def has(self, *ns):
        return all(n in self.ix for n in ns)

    def seg(self, b):
        """(a, b) endpoints [T,3] of bone b; Hand without HandMiddle1: 0.08 m along the forearm"""
        c = PF.PRIMARY_CHILD.get(b)
        if c in self.ix: return self.j(b), self.j(c)
        if b.endswith('Hand') and self.has(b, b.replace('Hand', 'ForeArm')):
            a = self.j(b); return a, a + unit(a - self.j(b.replace('Hand', 'ForeArm'))) * 0.08
        return None

    def r(self, b):
        return self.R.get(b, PF.DEFAULT_RADIUS_FRAC.get(b.replace('Left', '').replace('Right', ''), 0.025) * self.H)

    def at(self, ts):
        """joint sample index nearest to each time in ts"""
        i = np.clip(np.searchsorted(self.t, ts), 1, len(self.t) - 1); return np.where(np.abs(self.t[i - 1] - ts) < np.abs(self.t[i] - ts), i - 1, i)


def tstr(t):
    return f'{t:.3f}'


# ------------------------------------------------------------------ (a) integrity, bone lengths, detached geometry, stray skin
def check_integrity(C):
    out = {}
    miss = [n for n in PF.REQUIRED if n not in C.ix]; rec = [n for n in PF.RECOMMENDED if n not in C.ix]
    pres = C.present; nanrows = 0; nanj = {}
    for n in PF.REQUIRED:
        if n in C.ix:
            bad = ~np.isfinite(C.j(n)).all(1) & pres
            if bad.any(): nanj[n] = int(bad.sum()); nanrows += int(bad.sum())
    out['missing_required'] = miss; out['missing_recommended'] = rec; out['nan_samples'] = nanrows; out['nan_by_joint'] = nanj
    out['present_s'] = [float(C.t[pres][0]), float(C.t[pres][-1])] if pres.any() else None
    out['cuts'] = C.c.get('_cuts', [])
    st = 'FAIL' if miss else status(nanrows, TH['nan_samples'])
    bl = {}
    for b, c in C.bones:
        L = np.linalg.norm(C.j(c) - C.j(b), axis=1)[pres]; L = L[np.isfinite(L)]
        if len(L) and np.median(L) > 1e-4: bl[b] = float((L.max() - L.min()) / np.median(L))
    wb = max(bl, key=bl.get) if bl else None
    out['bone_len_change_worst'] = {'bone': wb, 'rel': bl.get(wb)}
    out['status'] = worst(st, status(bl.get(wb), TH['bone_len_change']))
    return out


def skin_mask(cols):
    """generic skin-tone test in sRGB (HSV band); refined per character by the character's own hand / face colours"""
    c = cols.astype(float) / 255; mx = c.max(1); mn = c.min(1); v = mx; s = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1e-6), 0)
    r, g, b = c.T; h = np.where(mx == r, (60 * (g - b) / np.maximum(mx - mn, 1e-6)) % 360, np.where(mx == g, 60 * (b - r) / np.maximum(mx - mn, 1e-6) + 120, 60 * (r - g) / np.maximum(mx - mn, 1e-6) + 240))
    return (h >= 0) & (h <= 50) & (s > 0.1) & (s < 0.65) & (v > 0.3) & (r > g) & (g >= b)


def chroma(cols):
    c = cols.astype(float); return c / np.maximum(c.sum(1, keepdims=True), 1)


def skin_refs(C):
    """the character's skin chroma: median chroma of its skin-toned hand points (fallback: head / neck)"""
    s = C.surf; lab = np.array(s['labels']); sk = skin_mask(s['colors'])
    for labs in (['LeftHand', 'RightHand'], ['Neck', 'Head']):
        m = sk & np.isin(lab, labs)
        if m.sum() >= 5: return np.median(chroma(s['colors'][m]), axis=0)[None]
    return np.zeros((0, 3))


def is_skin(cols, refs, tol=None):
    """HSV skin band AND chroma within tol of the character's own hand skin (orange trims, wood, hair fail the chroma gate)"""
    tol = _p('skin', 'chroma_tol', 0.07) if tol is None else tol
    sk = skin_mask(cols)
    if not len(refs) or not sk.any(): return sk
    d = np.min(np.linalg.norm(chroma(cols)[:, None, :] - refs[None], axis=2), axis=1)
    return sk & (d < tol)


TORSO_AX = ['Hips', 'Spine', 'Spine1', 'Spine2', 'Neck']


def protrusion(C, P, j, q, region):
    """how far cluster points q stick out of the surrounding (non-cluster) torso surface: radial distance to the torso axis minus the
    median radial distance of region points within 8 cm (p75 over the cluster). Flush bare skin (midriff, neckline) ~ 0, a baked limb > 0."""
    from scipy.spatial import cKDTree
    ax = [a for a in TORSO_AX if a in C.ix]
    rho = np.min([seg_dist(P, C.j(a)[j], C.j(b)[j]) for a, b in zip(ax[:-1], ax[1:])], axis=0)
    non = np.where(region & ~np.isin(np.arange(len(P)), q) & np.isfinite(P).all(1))[0]
    if len(non) < 10: return None
    tr = cKDTree(P[non]); pr = []
    for p in q:
        nb = tr.query_ball_point(P[p], 0.08)
        if len(nb) >= 3: pr.append(rho[p] - np.median(rho[non[nb]]))
    return float(np.percentile(pr, 75)) if pr else None


def clusters(X, link):
    from scipy.spatial import cKDTree
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    if len(X) == 0: return np.zeros(0, int), 0
    pr = cKDTree(X).query_pairs(link, output_type='ndarray')
    A = coo_matrix((np.ones(len(pr)), (pr[:, 0], pr[:, 1])), shape=(len(X), len(X)))
    return connected_components(A, directed=False)[1], None


def arm_cover(C, X, ti):
    """for points X [F,n,3] at joint indices ti: per frame median distance of the cluster to the nearest real arm capsule surface"""
    ds = []
    for b in ('LeftArm', 'LeftForeArm', 'LeftHand', 'RightArm', 'RightForeArm', 'RightHand'):
        sg = C.seg(b)
        if sg is None: continue
        a, e = sg; ds.append(seg_dist(X, a[ti][:, None], e[ti][:, None]) - C.r(b))
    return np.nanmedian(np.min(ds, axis=0), axis=1)


def stray_skin(C, ptsF, cols, labels, ti, region, refs, neck_ok, is_prop=False):
    """skin-coloured clusters among the points of `region` (mask) -> list of clusters (unexplained ones flagged)"""
    sk = is_skin(cols, refs) & region
    res = []
    vis = np.isfinite(ptsF[..., 0])
    groups = {}
    for p in np.where(sk)[0]:
        f = np.where(vis[:, p])[0]
        if len(f): groups.setdefault(int(f[len(f) // 2]), []).append(p)
    for f, ps in groups.items():
        ps = np.array(ps); X = ptsF[f, ps]; lab, _ = clusters(X, _p('skin', 'cluster_link_m', 0.05))
        for k in np.unique(lab):
            q = ps[lab == k]
            if len(q) < _p('skin', 'cluster_min_pts', 6): continue
            ext = float(np.ptp(ptsF[f, q], axis=0).max())
            fr = np.where(vis[:, q].all(1))[0]
            if not len(fr): continue
            Xq = ptsF[fr][:, q]
            cen = np.nanmean(Xq, axis=1)
            neck = None
            if neck_ok and C.has('Neck', 'Spine2'):
                dn = np.minimum(seg_dist(cen, C.j('Spine2')[ti[fr]], C.j('Neck')[ti[fr]]), seg_dist(cen, C.j('Neck')[ti[fr]], C.j('Head')[ti[fr]]))
                neck = float(np.nanmedian(dn) - C.r('Neck'))
            cov = arm_cover(C, Xq, ti[fr]); covered = float(np.mean(cov < _p('skin', 'arm_cover_m', 0.03)))
            prot = None if is_prop else protrusion(C, ptsF[f], ti[f], q, region)
            frac = len(q) / max(1, int(region.sum()))
            expl = (neck is not None and neck < _p('skin', 'neckline_ok_m', 0.06)) or (prot is not None and prot < _p('skin', 'flush_protrusion_m', 0.03)) or \
                (is_prop and (frac > _p('skin', 'prop_trim_frac', 0.25) or ext > _p('skin', 'prop_trim_len_m', 0.25)))
            res.append({'n': int(len(q)), 'extent_m': round(ext, 3), 'rgb_median': np.median(cols[q], axis=0).astype(int).tolist(), 'labels': {str(a): int(b) for a, b in zip(*np.unique(np.array(labels)[q], return_counts=True))},
                        'centroid_rest': [round(float(v), 3) for v in np.nanmean(ptsF[f, q], axis=0)], 't_ref': None,
                        'neckline_dist_m': None if neck is None else round(neck, 3), 'frac_frames_covered_by_real_arm': round(covered, 2),
                        'protrusion_m': None if prot is None else round(prot, 3), 'frac_of_region': round(frac, 3),
                        'unexplained': bool(not expl and covered < _p('skin', 'covered_frac', 0.8)), 'frames': int(len(fr))})
    return res


def check_detached(C, props):
    out = {'status': 'PASS'}
    s = C.surf
    if not s:
        out['note'] = 'no surface points: geometry checks skipped'; return out
    lab = np.array(s['labels']); X = s['pos']; ts = s['t']; ti = C.at(ts)
    # residual distance to own / adjacent bone axis
    adj = {}
    for b, c in C.bones:
        par = next((p for p, cc in C.bones if cc == b), None)
        if par is None:
            par = C.c['parents'][C.ix[b]] if C.c.get('parents') else None
        kids = [bb for bb, cc in C.bones if C.c.get('parents') and C.c['parents'][C.ix[bb]] == b]
        adj[b] = [x for x in [b, par] + kids if x and C.seg(x) is not None and not x.startswith('Spring_')]
    for n in C.names:   # springs / ends: their parent bone
        if n not in adj and C.c.get('parents'):
            p = C.c['parents'][C.ix[n]]
            if p: adj[n] = [x for x in [p] + adj.get(p, []) if C.seg(x) is not None]
    res = np.full(X.shape[:2], np.nan)
    for L in np.unique(lab):
        if L not in adj or not adj[L]: continue
        m = lab == L; ds = []
        for b in adj[L]:
            a, e = C.seg(b); ds.append(seg_dist(X[:, m], a[ti][:, None], e[ti][:, None]) - C.r(b))
        res[:, m] = np.min(ds, axis=0)
    with np.errstate(all='ignore'):
        med = np.nanmedian(res, axis=0); var = np.nanmax(res, axis=0) - np.nanmin(res, axis=0)
    det = np.where(med > TH['detached_m'])[0]
    out['detached_pts'] = int(len(det)); out['detached_worst_m'] = round(float(np.nanmax(med)), 3) if np.isfinite(med).any() else None
    out['detached_by_label'] = {str(a): int(b) for a, b in zip(*np.unique(lab[det], return_counts=True))}
    st1 = status(len(det), TH['detached_pts'])
    sv = np.nanmax(var) if np.isfinite(var).any() else 0
    out['skin_stretch_worst_m'] = round(float(sv), 3); out['skin_stretch_label'] = str(lab[np.nanargmax(var)]) if np.isfinite(var).any() else None
    st2 = status(sv, TH['skin_stretch_m'])
    # stray skin-coloured clusters on the torso and on held props
    refs = skin_refs(C)
    torso = np.isin(lab, ['Hips', 'Spine', 'Spine1', 'Spine2', 'LeftShoulder', 'RightShoulder'])
    cl = stray_skin(C, X, s['colors'], lab, ti, torso, refs, True)
    for p in props:
        if p.get('owner') == C.id and p.get('surface'):
            ps = p['surface']; tip = C.at(ps['t'])
            for q in stray_skin(C, ps['pos'], ps['colors'], np.array([p['_id']] * len(ps['colors'])), tip, np.ones(len(ps['colors']), bool), refs, False, is_prop=True):
                q['on_prop'] = p['_id']; cl.append(q)
    # the same geometry in several figure variants (e.g. hat / no-hat swaps) -> one entry
    ded = []
    for q in cl:
        twin = next((u for u in ded if abs(u['n'] - q['n']) <= max(2, 0.1 * q['n']) and set(u['labels']) == set(q['labels']) and u.get('on_prop') == q.get('on_prop')
                     and abs(u['extent_m'] - q['extent_m']) < 0.05 and u['frames'] + q['frames'] <= len(ts) + 1), None)
        if twin: twin['variants'] = twin.get('variants', 1) + 1; twin['unexplained'] = twin['unexplained'] or q['unexplained']
        else: ded.append(q)
    cl = ded
    out['skin_clusters'] = cl
    un = [q for q in cl if q['unexplained']]
    ext = max([q['extent_m'] for q in un], default=0.0)
    out['stray_skin_clusters'] = len(un); out['stray_skin_worst_extent_m'] = ext
    st3 = status(ext, TH['stray_skin_cluster_m']) if un else 'PASS'
    out['status'] = worst(st1, st2, st3); out['status_parts'] = {'detached': st1, 'stretch': st2, 'stray_skin': st3}
    return out


# ------------------------------------------------------------------ (b) interpenetration
TORSO = ['Hips', 'Spine', 'Spine1', 'Spine2']


def rpen(C, b):
    """penetration radius: core fraction of the bone radius, capped at 1.25 x the anatomical default (loose cloth is not body)"""
    return CORE * min(C.r(b), 1.25 * PF.DEFAULT_RADIUS_FRAC.get(b.replace('Left', '').replace('Right', ''), 0.025) * C.H)


def caps(C, bones):
    S = [(b,) + C.seg(b) for b in bones if C.seg(b) is not None]
    return [b for b, _, _ in S], np.stack([a for _, a, _ in S], 1), np.stack([e for _, _, e in S], 1), np.array([rpen(C, b) for b, _, _ in S])


def pen_events(depth, t, names_a, names_b, thr):
    """depth [T,Na,Nb] -> worst value, time, pair, and event count (runs above WARN)"""
    if depth.size == 0: return {'worst_m': 0.0, 'events': 0}
    dm = np.nanmax(depth.reshape(len(t), -1), axis=1); dm = np.where(np.isfinite(dm), dm, -1)
    k = int(np.argmax(dm)); ij = np.unravel_index(np.nanargmax(np.where(np.isfinite(depth[k]), depth[k], -9)), depth.shape[1:])
    ev = runs(dm > thr[0])
    return {'worst_m': round(float(max(dm[k], 0)), 3), 't': round(float(t[k]), 3), 'pair': [names_a[ij[0]], names_b[ij[1]]], 'events': len(ev),
            'event_times': [[round(float(t[a]), 3), round(float(t[b]), 3)] for a, b in ev[:8]], 'time_above_warn_s': round(float((dm > thr[0]).sum() / max(1, len(t)) * (t[-1] - t[0] if len(t) > 1 else 0)), 3)}


def check_self(C):
    out = {}
    arms = [s + b for s in ('Left', 'Right') for b in ('ForeArm', 'Hand')]
    na, A1, A2, ra = caps(C, arms); nt, T1, T2, rt = caps(C, TORSO)
    d = seg_seg_dist(A1[:, :, None], A2[:, :, None], T1[:, None], T2[:, None]); dep = ra[:, None] + rt[None] - d
    dep[~C.present] = np.nan
    out['arm_torso'] = pen_events(dep, C.t, na, nt, TH['self_pen_m'])
    nl, L1, L2, rl = caps(C, ['LeftUpLeg', 'LeftLeg', 'LeftFoot']); nr, R1, R2, rr = caps(C, ['RightUpLeg', 'RightLeg', 'RightFoot'])
    d = seg_seg_dist(L1[:, :, None], L2[:, :, None], R1[:, None], R2[:, None]); dep = rl[:, None] + rr[None] - d; dep[~C.present] = np.nan
    dep[:, 0, 0] = np.nan   # the two thighs meet at the pelvis by construction
    out['leg_leg'] = pen_events(dep, C.t, nl, nr, TH['self_pen_m'])
    out['status'] = worst(status(out['arm_torso']['worst_m'], TH['self_pen_m']), status(out['leg_leg']['worst_m'], TH['self_pen_m']))
    return out


def resample(C, ts):
    return C.at(ts)


def depth_in_caps(P, a, b, r, ok, pad=0.05):
    """P [F,n,3] points, capsules a,b [F,K,3] radii r [K] -> max penetration depth per point [F,n] (-inf outside; NaN frame if not ok);
    only points inside the capsules' padded bounding box are tested (fast when the bodies are apart)"""
    F = len(P); dd = np.full(P.shape[:2], -np.inf)
    for f in range(F):
        if not ok[f]: dd[f] = np.nan; continue
        lo = np.minimum(a[f], b[f]).min(0) - r.max() - pad; hi = np.maximum(a[f], b[f]).max(0) + r.max() + pad
        m = np.where(((P[f] > lo) & (P[f] < hi)).all(1))[0]
        if not len(m): continue
        dk = r[None] - seg_dist(P[f, m][:, None], a[f][None], b[f][None])   # [m, K]
        dd[f, m] = dk.max(1)
    return dd


def check_pairs(chars, t_common):
    """character vs character: capsule-capsule (core radii) on a common time grid; surface points inside the other's core capsules"""
    res = {}
    for i in range(len(chars)):
        for j in range(i + 1, len(chars)):
            A, B = chars[i], chars[j]; ia, ib = A.at(t_common), B.at(t_common)
            ok = A.present[ia] & B.present[ib] & (np.abs(A.t[ia] - t_common) < 0.02) & (np.abs(B.t[ib] - t_common) < 0.02)
            na, a1, a2, ra = caps(A, [b for b, _ in A.bones]); nb, b1, b2, rb = caps(B, [b for b, _ in B.bones])
            d = seg_seg_dist(a1[ia][:, :, None], a2[ia][:, :, None], b1[ib][:, None], b2[ib][:, None]); dep = ra[:, None] + rb[None] - d; dep[~ok] = np.nan
            r = {'capsules': pen_events(dep, t_common, na, nb, TH['char_pen_m'])}
            # min distance between hip centres (formation hint)
            hd = np.linalg.norm(A.j('Hips')[ia] - B.j('Hips')[ib], axis=1); hd[~ok] = np.nan
            r['min_hips_dist_m'] = round(float(np.nanmin(hd)), 3) if np.isfinite(hd).any() else None
            r['min_hips_dist_t'] = round(float(t_common[np.nanargmax(-hd)]), 3) if np.isfinite(hd).any() else None
            # surface points of each inside the other's core
            pd = []
            for X, Y in ((A, B), (B, A)):
                if not X.surf: continue
                s = X.surf; iy = Y.at(s['t']); okk = Y.present[iy]
                ny, y1, y2, ry = caps(Y, [b for b, _ in Y.bones]); P = s['pos']
                dd = depth_in_caps(P, y1[iy], y2[iy], ry, okk)
                # robust per frame: 3rd-largest depth (single stray points ignored)
                srt = np.sort(np.where(np.isfinite(dd), dd, -9), axis=1)
                d3 = srt[:, -3] if srt.shape[1] >= 3 else srt[:, -1]
                k = int(np.argmax(d3)); pd.append({'points_of': X.id, 'inside': Y.id, 'worst_m': round(float(max(d3[k], 0)), 3), 't': round(float(s['t'][k]), 3),
                                                   'frames_above_warn': int((d3 > TH['char_pen_m'][0]).sum())})
            r['surface'] = pd
            sw = max([r['capsules']['worst_m']] + [q['worst_m'] for q in pd])
            r['worst_m'] = sw; r['status'] = status(sw, TH['char_pen_m'])
            res[f'{A.id}-{B.id}'] = r
    return res


def check_props(chars, props):
    """hand through prop (not at a grip), prop through owner torso / thighs, prop through other characters (prop surface points)"""
    res = {}
    byid = {c.id: c for c in chars}
    for p in props:
        if not p.get('surface'): continue
        s = p['surface']; P = s['pos']; ts = s['t']; r = {}
        vis = np.ones(len(ts), bool)
        if p.get('visible') is not None:
            vis = np.asarray(p['visible'])[np.clip(np.searchsorted(p['t'], ts), 0, len(p['t']) - 1)]
        names = p['points']['names']; pt_t = p['t']; PP = p['points']['pos']; pi = np.clip(np.searchsorted(pt_t, ts), 0, len(pt_t) - 1)
        for C in chars:
            ic = C.at(ts); ok = C.present[ic] & vis & (np.abs(C.t[ic] - ts) < 0.02)
            if not ok.any(): continue
            own = p.get('owner') == C.id
            groups = {'hands': ['LeftHand', 'RightHand', 'LeftForeArm', 'RightForeArm']}
            if own: groups['torso'] = TORSO; groups['thighs'] = ['LeftUpLeg', 'RightUpLeg']
            else: groups['body'] = [b for b, _ in C.bones]
            for gname, bones in groups.items():
                nb, b1, b2, rb = caps(C, bones)
                worstv, wt, wb, frames = 0.0, None, None, 0
                dep_all = np.full((len(ts), len(nb)), -np.inf)
                for k, b in enumerate(nb):
                    dk = depth_in_caps(P, b1[ic, k:k + 1], b2[ic, k:k + 1], rb[k:k + 1], ok)   # [F, n]
                    if own and gname == 'hands':   # allowed contact: the bone's hand is at one of its grips
                        hand = b.replace('ForeArm', 'Hand'); gp = p.get('grips', {}).get(hand, [])
                        if gp:
                            hp = C.seg(hand)[1][ic]
                            dg = np.min([np.linalg.norm(hp - PP[pi, names.index(g)], axis=1) for g in gp if g in names], axis=0)
                            dk[dg < p.get('grip_radius_m', 0.12)] = -np.inf
                    srt = np.sort(np.where(np.isfinite(dk), dk, -9), axis=1); d3 = srt[:, -3] if srt.shape[1] >= 3 else srt[:, -1]
                    dep_all[:, k] = np.where(ok, d3, -np.inf)
                dm = dep_all.max(1); k = int(np.argmax(dm))
                thr = TH['hand_prop_pen_m'] if gname == 'hands' else TH['prop_body_pen_m'] if own else TH['prop_other_pen_m']
                r[f'{C.id}.{gname}'] = {'worst_m': round(float(max(dm[k], 0)), 3), 't': round(float(ts[k]), 3), 'bone': nb[int(np.argmax(dep_all[k]))] if np.isfinite(dm[k]) else None,
                                        'frames_above_warn': int((dm > thr[0]).sum()), 'status': status(max(dm[k], 0), thr),
                                        'event_times': [[round(float(ts[a]), 3), round(float(ts[b]), 3)] for a, b in runs(dm > thr[0])[:8]]}
        r['status'] = worst(*[v['status'] for v in r.values() if isinstance(v, dict)])
        res[p['_id']] = r
    return res


# ------------------------------------------------------------------ (c) feet
def soles(C):
    """per side: sole height above ground [T] (surface foot points if present, else joints relative to their planted percentile)"""
    out = {}
    for sd in ('Left', 'Right'):
        F, Tb = C.j(sd + 'Foot'), C.j(sd + 'ToeBase')
        low = np.fmin(F[:, 1], Tb[:, 1])
        sole = None
        if C.surf:
            lab = np.array(C.surf['labels']); m = np.isin(lab, [sd + 'Foot', sd + 'ToeBase'])
            if m.sum() >= 10:
                with np.errstate(all='ignore'):
                    sy = np.nanmin(C.surf['pos'][:, m, 1], axis=1)
                ti = C.at(C.surf['t']); off = sy - low[ti]; okk = np.isfinite(off)
                if okk.sum() > 3:
                    sole = low + np.interp(C.t, C.surf['t'][okk], off[okk]) - C.ground
        if sole is None:
            h0 = np.nanpercentile(F[C.present, 1], 5); h1 = np.nanpercentile(Tb[C.present, 1], 5)
            sole = np.fmin(F[:, 1] - h0, Tb[:, 1] - h1) + (np.fmin(h0, h1) - C.ground) * 0
        out[sd] = sole
    return out


def hspeed(X, rate):
    v = np.full(len(X), np.nan); d = np.linalg.norm(np.diff(X[:, [0, 2]], axis=0), axis=1) * rate; v[1:] = d; v[0] = d[0] if len(d) else np.nan
    return v


def check_feet(C):
    S = soles(C); out = {'contacts': []}; allv = []; worst_slide = 0.0; hov = []; sink = []
    dt = 1 / C.rate; trim = max(2, int(round(_p('feet', 'trim_s', 0.02) * C.rate)))
    for sd in ('Left', 'Right'):
        F, Tb = C.j(sd + 'Foot'), C.j(sd + 'ToeBase'); vh = np.fmin(hspeed(F, C.rate), hspeed(Tb, C.rate))
        sole = S[sd]
        contact = (sole < _p('feet', 'contact_sole_m', 0.025)) & (vh < _p('feet', 'contact_speed_mps', 0.5)) & C.present
        for a, b in runs(contact, int(_p('feet', 'min_contact_s', 0.1) * C.rate)):
            a2, b2 = a + trim, b - trim
            if b2 <= a2: continue
            v = vh[a2:b2 + 1]; v = v[np.isfinite(v)]; allv.append(v)
            slide = float(v.sum() * dt * 100); worst_slide = max(worst_slide, slide)
            out['contacts'].append({'foot': sd, 't0': round(float(C.t[a]), 3), 't1': round(float(C.t[b]), 3), 'slide_cm': round(slide, 2),
                                    'mean_speed_cms': round(float(v.mean() * 100), 2), 'max_speed_cms': round(float(v.max() * 100), 2)})
        # hover / sink while stationary
        stat = (vh < _p('feet', 'stationary_speed_mps', 0.1)) & C.present
        for a, b in runs(stat, int(_p('feet', 'min_stationary_s', 0.15) * C.rate)):
            h = float(np.nanmedian(sole[a:b + 1]))
            if h > TH['foot_hover_m'][0] and h < _p('feet', 'hover_max_m', 0.12): hov.append({'foot': sd, 't0': round(float(C.t[a]), 3), 't1': round(float(C.t[b]), 3), 'sole_m': round(h, 3)})
            if h < -TH['foot_sink_m'][0]: sink.append({'foot': sd, 't0': round(float(C.t[a]), 3), 't1': round(float(C.t[b]), 3), 'sole_m': round(h, 3)})
    av = np.concatenate(allv) if allv else np.zeros(0)
    out['n_contacts'] = len(out['contacts']); out['worst_slide_cm'] = round(worst_slide, 2)
    wc = max(out['contacts'], key=lambda q: q['slide_cm']) if out['contacts'] else None
    out['worst_contact'] = wc
    out['contacts_over_warn'] = sum(q['slide_cm'] >= TH['foot_slide_cm'][0] for q in out['contacts'])
    out['median_speed_cms'] = round(float(np.median(av) * 100), 2) if len(av) else None
    out['p90_speed_cms'] = round(float(np.percentile(av, 90) * 100), 2) if len(av) else None
    out['hover'] = hov; out['sink'] = sink
    hv = max([q['sole_m'] for q in hov], default=0.0); sk = max([-q['sole_m'] for q in sink], default=0.0)
    out['worst_hover_m'] = hv; out['worst_sink_m'] = sk
    out['status'] = worst(status(worst_slide, TH['foot_slide_cm']), status(out['median_speed_cms'], TH['foot_slide_speed_cms']),
                          status(hv, TH['foot_hover_m']), status(sk, TH['foot_sink_m']))
    out['_soles'] = S
    return out


# ------------------------------------------------------------------ (d) pops
def check_pops(C):
    out = {}; dt = 1 / C.rate; evs = []; hipdev = None
    for n in C.names:
        if n.startswith('Spring_'): continue
        X = C.j(n); d = np.diff(X, axis=0)
        # step into sample k = i + 2 (d[i+1] = x_k - x_{k-1}) must differ from BOTH neighbouring steps d[i], d[i+2]: a position
        # discontinuity (pop) does, a velocity kink (impact / landing) does not
        dv = np.minimum(np.linalg.norm(d[1:-1] - d[:-2], axis=1), np.linalg.norm(d[1:-1] - d[2:], axis=1))
        kind = 'hips' if n == 'Hips' else 'limb'
        thr = np.array(TH['pop_hips_m' if kind == 'hips' else 'pop_limb_m']) + LEGIT_ACC[kind] * dt ** 2
        pr = C.present; ok = pr[:-3] & pr[1:-2] & pr[2:-1] & pr[3:] & np.isfinite(dv)
        for i in np.where(ok & (dv > thr[0]))[0]:
            evs.append((i + 2, n, float(dv[i]), kind, float(thr[0]), float(thr[1]), float(np.linalg.norm(d[i + 1]))))
        if n == 'Hips': hipdev = np.r_[np.nan, np.nan, dv, np.nan]
    # merge into events (within 2 samples)
    evs.sort(); E = []
    for e in evs:
        if E and e[0] - E[-1]['_i1'] <= 2:
            E[-1]['_i1'] = e[0]; E[-1]['joints'].add(e[1]);
            if e[2] > E[-1]['size_m']: E[-1].update(size_m=e[2], joint=e[1], kind=e[3], warn=e[4], fail=e[5])
        else:
            E.append({'_i0': e[0], '_i1': e[0], 'joints': {e[1]}, 'size_m': e[2], 'joint': e[1], 'kind': e[3], 'warn': e[4], 'fail': e[5]})
    for e in E:
        e['t'] = round(float(C.t[e['_i0']]), 4); e['joints'] = sorted(e['joints']); e['size_cm'] = round(e.pop('size_m') * 100, 1)
        e['status'] = 'FAIL' if e['size_cm'] / 100 >= e['fail'] else 'WARN'; e['hips'] = 'Hips' in e['joints']
        if hipdev is not None: e['hips_cm'] = round(float(np.nanmax(hipdev[max(0, e['_i0'] - 2):e['_i1'] + 3])) * 100, 1)
        for k in ('_i0', '_i1', 'warn', 'fail'): e.pop(k)
    out['events'] = E; out['n_events'] = len(E); out['n_hips_events'] = sum(e['hips'] for e in E)
    out['n_fail'] = sum(e['status'] == 'FAIL' for e in E)
    hp = [e for e in E if e['hips']]
    out['worst_hips_cm'] = max([e.get('hips_cm', 0.0) for e in hp], default=0.0)
    out['worst'] = max(E, key=lambda e: e['size_cm']) if E else None
    # raw pelvis numbers (comparable with motion_r14/r15): max step per native sample and per 30 fps frame, max |dy| per sample
    H = C.j('Hips'); pr = C.present
    st = np.linalg.norm(np.diff(H, axis=0), axis=1); st[~(pr[1:] & pr[:-1])] = np.nan
    out['hips_max_step_per_sample_cm'] = round(float(np.nanmax(st) * 100), 2)
    k = max(1, int(round(C.rate / 30))); i30 = np.arange(np.argmax(pr), len(pr), k); H30 = H[i30]   # 30 fps grid; NaN (absent / cut) breaks it
    st30 = np.linalg.norm(np.diff(H30, axis=0), axis=1) * 100
    out['hips_max_step_per_30fps_frame_cm'] = round(float(np.nanmax(st30)), 2) if np.isfinite(st30).any() else None
    a30 = np.linalg.norm(H30[2:] - 2 * H30[1:-1] + H30[:-2], axis=1) * 30 * 30 if len(H30) > 2 else np.zeros(0)
    ok30 = np.isfinite(a30)
    out['hips_max_acc_30fps_mps2'] = round(float(np.nanmax(a30)), 1) if ok30.any() else None
    out['hips_max_acc_t'] = round(float(C.t[i30[1:-1]][np.nanargmax(np.where(ok30, a30, -1))]), 3) if ok30.any() else None
    out['status'] = worst('FAIL' if out['n_fail'] else 'WARN' if E else 'PASS', status(out['hips_max_acc_30fps_mps2'], TH['hips_acc_mps2']))
    return out


# ------------------------------------------------------------------ (e) gravity
def com(C):
    j = C.j; W = []
    head = 0.5 * (j('Head') + j('HeadTop_End')) if C.has('HeadTop_End') else j('Head')
    W.append((0.081, head)); W.append((0.497, 0.5 * j('Hips') + 0.5 * j('Spine2')))
    for s in ('Left', 'Right'):
        hand = 0.5 * (j(s + 'Hand') + j(s + 'HandMiddle1')) if C.has(s + 'HandMiddle1') else j(s + 'Hand')
        W += [(0.028, 0.5 * j(s + 'Arm') + 0.5 * j(s + 'ForeArm')), (0.016, 0.5 * j(s + 'ForeArm') + 0.5 * j(s + 'Hand')), (0.006, hand),
              (0.10, 0.57 * j(s + 'UpLeg') + 0.43 * j(s + 'Leg')), (0.0465, 0.56 * j(s + 'Leg') + 0.44 * j(s + 'Foot')), (0.0145, 0.5 * j(s + 'Foot') + 0.5 * j(s + 'ToeBase'))]
    return sum(w * p for w, p in W) / sum(w for w, _ in W)


def check_gravity(C, S):
    out = {'phases': []}; cm = com(C); hp = C.j('Hips')[:, 1]
    lo_m, ti_m = _p('airborne', 'loose_sole_m', 0.04), _p('airborne', 'tight_sole_m', 0.07)
    loose = (S['Left'] > lo_m) & (S['Right'] > lo_m) & C.present
    tight = (S['Left'] > ti_m) & (S['Right'] > ti_m) & C.present
    for a, b in runs(loose, int(_p('airborne', 'min_loose_s', 0.1) * C.rate)):
        tr = [(i, j) for i, j in runs(tight[a:b + 1], int(_p('airborne', 'min_tight_s', 0.12) * C.rate))]
        ph = {'t0': round(float(C.t[a]), 3), 't1': round(float(C.t[b]), 3), 'dur_s': round(float(C.t[b] - C.t[a]), 3)}
        if tr:
            i, j = max(tr, key=lambda q: q[1] - q[0]); i += a; j += a; tt = C.t[i:j + 1]
            c2 = np.polyfit(tt - tt.mean(), cm[i:j + 1, 1], 2); p2 = np.polyfit(tt - tt.mean(), hp[i:j + 1], 2)
            g = -2 * c2[0]; ph.update({'tight_t0': round(float(tt[0]), 3), 'tight_t1': round(float(tt[-1]), 3), 'g_com': round(float(g), 2), 'g_hips': round(float(-2 * p2[0]), 2),
                                       'apex_rise_cm': round(float((cm[i:j + 1, 1].max() - cm[i, 1]) * 100), 1),
                                       'rms_cm': round(float(np.sqrt(np.mean((cm[i:j + 1, 1] - np.polyval(c2, tt - tt.mean())) ** 2)) * 100), 2)})
            ph['status'] = status(abs(g - G) / G, TH['gravity_rel'])
        else:
            ph['status'] = 'INFO'; ph['note'] = 'airborne < 0.12 s above 7 cm: no fit'
        out['phases'].append(ph)
    fits = [p for p in out['phases'] if 'g_com' in p]
    out['n_airborne'] = len(out['phases']); out['n_fitted'] = len(fits)
    if fits:
        w = max(fits, key=lambda p: abs(p['g_com'] - G)); out['worst_g_com'] = w['g_com']; out['worst_t'] = w['tight_t0']
    out['status'] = worst(*[p['status'] for p in out['phases']]) if out['phases'] else 'PASS'
    return out


# ------------------------------------------------------------------ (f) joint angles
def frames(C):
    up = unit(C.j('Neck') - C.j('Spine')) if C.has('Neck', 'Spine') else np.tile([0, 1, 0], (len(C.t), 1))
    right = C.j('RightArm') - C.j('LeftArm'); right = unit(right - (right * up).sum(-1, keepdims=True) * up)
    fwd = np.cross(up, right)
    return up, right, fwd


def ang_report(v, t, ok, th, higher_bad=True):
    v = np.where(ok, v, np.nan)
    if not np.isfinite(v).any(): return {'worst_deg': None, 'status': 'PASS'}
    k = int(np.nanargmax(v)); ev = runs(np.nan_to_num(v, nan=-1) > th[0])
    return {'worst_deg': round(float(v[k]), 1), 't': round(float(t[k]), 3), 'events': len(ev), 'samples_over_warn': int(np.nansum(v > th[0])),
            'event_times': [[round(float(t[a]), 3), round(float(t[b]), 3)] for a, b in ev[:8]], 'status': status(float(v[k]), th)}


def check_angles(C):
    out = {}; up, right, fwd = frames(C); pr = C.present; t = C.t
    for s in ('Left', 'Right'):
        if not C.has(s + 'Arm', s + 'ForeArm', s + 'Hand'): continue
        u = C.j(s + 'ForeArm') - C.j(s + 'Arm'); f = C.j(s + 'Hand') - C.j(s + 'ForeArm')
        flex = angle(u, f)
        b = f - (f * unit(u)).sum(-1, keepdims=True) * unit(u)
        neutral = (rot_between(-up, unit(u)) @ fwd[..., None])[..., 0]
        dev = angle(b, neutral)
        overhead = angle(u, -up) > 150
        out[s + 'Elbow_flex'] = ang_report(flex, t, pr, TH['elbow_flex_deg'])
        out[s + 'Elbow_backward'] = ang_report(dev, t, pr & (flex > 15) & ~overhead, TH['elbow_back_deg'])
        if C.has(s + 'HandMiddle1'):
            out[s + 'Wrist'] = ang_report(angle(f, C.j(s + 'HandMiddle1') - C.j(s + 'Hand')), t, pr, TH['wrist_deg'])
    for s in ('Left', 'Right'):
        if not C.has(s + 'UpLeg', s + 'Leg', s + 'Foot'): continue
        u = C.j(s + 'Leg') - C.j(s + 'UpLeg'); f = C.j(s + 'Foot') - C.j(s + 'Leg'); flex = angle(u, f)
        # knee 'forward' = pelvis forward carried along by the thigh (minimal rotation from hanging down to the thigh direction);
        # normal flexion swings the shank to the back of it; a bend toward the front (> 120 deg off) = knee bent backward
        pu = unit(C.j('Spine') - C.j('Hips')); pr_ = C.j('RightUpLeg') - C.j('LeftUpLeg'); pr_ = unit(pr_ - (pr_ * pu).sum(-1, keepdims=True) * pu); pf = np.cross(pu, pr_)
        ref = (rot_between(-pu, unit(u)) @ pf[..., None])[..., 0]
        b = f - (f * unit(u)).sum(-1, keepdims=True) * unit(u)
        dev = angle(b, -ref); hyper = np.where((dev > 120) & (flex > 3), flex, 0.0)
        ref = np.where((angle(u, -pu) > 150)[:, None], np.nan, ref)
        out[s + 'Knee_flex'] = ang_report(flex, t, pr, TH['knee_flex_deg'])
        out[s + 'Knee_hyperext'] = ang_report(hyper, t, pr & np.isfinite(ref).all(-1), TH['knee_hyper_deg'])
    if C.has('Spine2', 'Neck'):
        top = C.j('HeadTop_End') if C.has('HeadTop_End') else C.j('Head')
        out['Neck'] = ang_report(angle(C.j('Neck') - C.j('Spine2'), top - C.j('Neck')), t, pr, TH['neck_deg'])
    if C.has('Hips', 'Spine', 'Neck'):
        out['Spine_bend'] = ang_report(angle(C.j('Spine') - C.j('Hips'), C.j('Neck') - C.j('Spine')), t, pr, TH['spine_bend_deg'])
    if C.has('LeftUpLeg', 'RightUpLeg', 'LeftArm', 'RightArm'):
        hl = C.j('RightUpLeg') - C.j('LeftUpLeg'); hl = hl - (hl * up).sum(-1, keepdims=True) * up
        out['Spine_twist'] = ang_report(angle(hl, right), t, pr, TH['spine_twist_deg'])
    out['status'] = worst(*[v['status'] for v in out.values()])
    return out


# ------------------------------------------------------------------ plugin API (driver: playthru_qa/runner.py)
def prepare(d, t0=None, t1=None):
    """pose doc -> (chars, props): window mask, cut / teleport breaks, Char objects"""
    chars = []
    jump = PARAMS.get('cut_jump_m', 0.5); blank = PARAMS.get('cut_blank_s', 1 / 30)
    for cid, c in d['characters'].items():
        if t0 is not None or t1 is not None:
            m = np.ones(len(c['t']), bool)
            if t0 is not None: m &= c['t'] >= t0
            if t1 is not None: m &= c['t'] <= t1
            c['pos'][~m] = np.nan
        # cuts / teleports (whole body moves > cut_jump_m in one sample): break the track there (that sample -> NaN), report as INFO
        P = c['pos']; st = np.nanmedian(np.linalg.norm(np.diff(P, axis=0), axis=2), axis=1)
        cuts = list(c.get('cuts', d.get('cuts', [])))
        for i in np.where(st > jump)[0]: cuts.append(float(c['t'][i + 1]))
        for tc in cuts:
            P[np.abs(c['t'] - tc) <= blank + 1e-6] = np.nan
        c['_cuts'] = sorted(set(round(x, 4) for x in cuts))
        chars.append(Char(cid, c, d))
    props = []
    for pid, p in d.get('props', {}).items():
        p['_id'] = pid; props.append(p)
    return chars, props


def per_character(C, chars, props, d, ctx):
    r = {'height_m': round(C.H, 3), 'rate_hz': round(float(C.rate), 2), 'radii_m': {k: round(v, 3) for k, v in C.R.items()}}
    r['a_integrity'] = check_integrity(C)
    r['a_geometry'] = check_detached(C, props)
    r['b_self'] = check_self(C)
    fe = check_feet(C); S = fe.pop('_soles'); r['c_feet'] = fe
    ctx.setdefault('soles', {})[C.id] = S
    r['d_pops'] = check_pops(C)
    r['e_gravity'] = check_gravity(C, S)
    r['f_angles'] = check_angles(C)
    return r


def scene(chars, props, d, ctx):
    hz = PARAMS.get('pair_grid_hz', 60.0)
    tc = np.arange(max(c.t[0] for c in chars), min(c.t[-1] for c in chars), 1 / hz) if chars else np.zeros(0)
    return {'b_characters': check_pairs(chars, tc), 'b_props': check_props(chars, props)}


def md(R, cfg=None):
    L = [f"# QA: {R.get('config') or os.path.basename(R['file'])}", '', f"file `{R['file']}`  ", f"source: {R.get('source')}  ", f"checked in {R['elapsed_s']} s; thresholds {R.get('thresholds_file', 'qa/thresholds.json')} (see qa/README.md)", '']
    L += ['## Summary', '', '| check | ' + ' | '.join(R['characters']) + ' |', '|---|' + '---|' * len(R['characters'])]
    rows = [('a integrity (joints, NaN, bone length)', lambda r: f"{r['a_integrity']['status']} nan {r['a_integrity']['nan_samples']}, bone len {fmt(r['a_integrity']['bone_len_change_worst']['rel'], '%')}"),
            ('a geometry: detached pts / stray skin clusters', lambda r: f"{r['a_geometry']['status']} det {r['a_geometry'].get('detached_pts', '-')}, stray {r['a_geometry'].get('stray_skin_clusters', '-')} (max {r['a_geometry'].get('stray_skin_worst_extent_m', '-')} m)"),
            ('b self: arm-torso / leg-leg (m)', lambda r: f"{r['b_self']['status']} {r['b_self']['arm_torso']['worst_m']} / {r['b_self']['leg_leg']['worst_m']}"),
            ('c feet: worst slide cm, med cm/s, hover m', lambda r: f"{r['c_feet']['status']} {r['c_feet']['worst_slide_cm']}, {r['c_feet']['median_speed_cms']}, {r['c_feet']['worst_hover_m']}"),
            ('d pops: events (hips), worst hips cm, acc30', lambda r: f"{r['d_pops']['status']} {r['d_pops']['n_events']} ({r['d_pops']['n_hips_events']}), {r['d_pops']['worst_hips_cm']}, {r['d_pops']['hips_max_acc_30fps_mps2']}"),
            ('e gravity: g_com per airborne phase', lambda r: f"{r['e_gravity']['status']} " + (', '.join(f"{p.get('g_com', '-')}@{p.get('tight_t0', p['t0'])}" for p in r['e_gravity']['phases']) or 'none')),
            ('f angles (worst)', lambda r: f"{r['f_angles']['status']} " + ', '.join(f"{k} {v['worst_deg']}" for k, v in r['f_angles'].items() if isinstance(v, dict) and v.get('status') in ('WARN', 'FAIL')))]
    for name, fn in rows:
        L.append(f'| {name} | ' + ' | '.join(fn(r) for r in R['characters'].values()) + ' |')
    L += ['', '| pair | status | capsule worst m (t, bones) | surface worst m | min hips dist m |', '|---|---|---|---|---|']
    for k, v in R['b_characters'].items():
        c = v['capsules']; L.append(f"| {k} | {v['status']} | {c['worst_m']} ({c.get('t')}, {'/'.join(c.get('pair', []))}) | " + ', '.join(f"{q['points_of']} in {q['inside']} {q['worst_m']}@{q['t']}" for q in v['surface']) + f" | {v['min_hips_dist_m']} @{v['min_hips_dist_t']} |")
    L += ['', '| prop | vs | status | worst m | t | bone | frames > warn |', '|---|---|---|---|---|---|---|']
    for k, v in R['b_props'].items():
        for kk, q in v.items():
            if isinstance(q, dict): L.append(f"| {k} | {kk} | {q['status']} | {q['worst_m']} | {q['t']} | {q['bone']} | {q['frames_above_warn']} |")
    L += ['', '## Details', '']
    for cid, r in R['characters'].items():
        L += [f'### {cid} (height {r["height_m"]} m, {r["rate_hz"]} Hz)', '']
        g = r['a_geometry']
        if g.get('skin_clusters') is not None:
            L.append('- skin-coloured clusters on torso / held props (unexplained = not neckline and not covered by a real arm in >= 80% of frames):')
            for q in g['skin_clusters']:
                L.append(f"  - {'**UNEXPLAINED**' if q['unexplained'] else 'explained'} n {q['n']}{' x' + str(q['variants']) + ' variants' if q.get('variants') else ''} extent {q['extent_m']} m rgb {q['rgb_median']} on {q.get('on_prop') or q['labels']}, neckline {q['neckline_dist_m']}, protrusion {q['protrusion_m']}, covered by arm {q['frac_frames_covered_by_real_arm']}")
            L.append(f"- detached points (> {TH['detached_m']} m outside own/adjacent bone): {g['detached_pts']} {g['detached_by_label']}; worst {g['detached_worst_m']} m; skin stretch worst {g['skin_stretch_worst_m']} m ({g['skin_stretch_label']})")
        else: L.append(f"- geometry: {g.get('note')}")
        ig = r['a_integrity']; L.append(f"- integrity: missing required {ig['missing_required']}, missing recommended {ig['missing_recommended']}, worst bone length change {ig['bone_len_change_worst']}")
        s = r['b_self']; L.append(f"- self: arm-torso {s['arm_torso']}; leg-leg {s['leg_leg']}")
        f = r['c_feet']; L.append(f"- feet: {f['n_contacts']} contacts, {f['contacts_over_warn']} over {TH['foot_slide_cm'][0]} cm; worst {f['worst_contact']}; median/p90 planted speed {f['median_speed_cms']}/{f['p90_speed_cms']} cm/s; hover {f['hover'][:4]}; sink {f['sink'][:4]}")
        p = r['d_pops']; L.append(f"- pops: {p['n_events']} events ({p['n_fail']} FAIL, {p['n_hips_events']} with Hips); hips max step/sample {p['hips_max_step_per_sample_cm']} cm, /30fps frame {p['hips_max_step_per_30fps_frame_cm']} cm, max acc {p['hips_max_acc_30fps_mps2']} m/s2 @{p['hips_max_acc_t']}")
        for e in sorted(p['events'], key=lambda e: -e['size_cm'])[:8]: L.append(f"  - {e['status']} t {e['t']} {e['size_cm']} cm {e['joint']} ({len(e['joints'])} joints)")
        for ph in r['e_gravity']['phases']: L.append(f"- airborne {ph}")
        a = r['f_angles']; L.append('- angles: ' + '; '.join(f"{k} {v['worst_deg']}@{v.get('t')} {v['status']}" for k, v in a.items() if isinstance(v, dict)))
        L.append('')
    return L


def fmt(v, kind=''):
    if v is None: return '-'
    return f'{100 * v:.1f}%' if kind == '%' else f'{v}'


KEYS = [('integrity', lambda r: r['a_integrity']['status']), ('stray skin clusters', lambda r: r['a_geometry'].get('stray_skin_clusters')),
        ('stray max extent m', lambda r: r['a_geometry'].get('stray_skin_worst_extent_m')), ('detached pts', lambda r: r['a_geometry'].get('detached_pts')),
        ('arm-torso pen m', lambda r: r['b_self']['arm_torso']['worst_m']), ('leg-leg pen m', lambda r: r['b_self']['leg_leg']['worst_m']),
        ('foot worst slide cm', lambda r: r['c_feet']['worst_slide_cm']), ('foot planted speed med cm/s', lambda r: r['c_feet']['median_speed_cms']),
        ('foot hover worst m', lambda r: r['c_feet']['worst_hover_m']), ('pop events (hips)', lambda r: f"{r['d_pops']['n_events']} ({r['d_pops']['n_hips_events']})"),
        ('hips worst pop cm', lambda r: r['d_pops']['worst_hips_cm']), ('hips max step/sample cm', lambda r: r['d_pops']['hips_max_step_per_sample_cm']),
        ('hips max acc30 m/s2', lambda r: r['d_pops']['hips_max_acc_30fps_mps2']),
        ('g_com airborne', lambda r: ', '.join(f"{p['g_com']}@{p['tight_t0']}" for p in r['e_gravity']['phases'] if 'g_com' in p) or '-'),
        ('angles WARN/FAIL', lambda r: ', '.join(f"{k} {v['worst_deg']}" for k, v in r['f_angles'].items() if isinstance(v, dict) and v.get('status') in ('WARN', 'FAIL')) or '-')]


def compare_rows(Rs, labs):
    L = []
    for h in list(Rs[0]['characters']):
        L += [f'## {h}', '', '| metric | ' + ' | '.join(labs) + ' |', '|---|' + '---|' * len(Rs)]
        for name, fn in KEYS:
            L.append(f'| {name} | ' + ' | '.join(str(fn(r['characters'][h])) if h in r['characters'] else '-' for r in Rs) + ' |')
        L.append('| status a/b/c/d/e/f | ' + ' | '.join('/'.join(r['characters'][h][k]['status'] for k in ('a_geometry', 'b_self', 'c_feet', 'd_pops', 'e_gravity', 'f_angles')) for r in Rs) + ' |')
        L.append('')
    L += ['## pairs / props', '', '| item | ' + ' | '.join(labs) + ' |', '|---|' + '---|' * len(Rs)]
    for k in [k for k in Rs[0]['b_characters'] if all(k in r['b_characters'] for r in Rs)]:   # pair keys present in every file
        L.append(f'| {k} worst m (status) | ' + ' | '.join(f"{r['b_characters'][k]['worst_m']} ({r['b_characters'][k]['status']})" for r in Rs) + ' |')
        L.append(f'| {k} min hips dist m | ' + ' | '.join(f"{r['b_characters'][k]['min_hips_dist_m']}@{r['b_characters'][k]['min_hips_dist_t']}" for r in Rs) + ' |')
    for k, v in Rs[0]['b_props'].items():
        for kk in v:
            if kk == 'status' or not all(kk in r['b_props'].get(k, {}) for r in Rs): continue
            L.append(f'| {k} {kk} worst m (status) | ' + ' | '.join(f"{r['b_props'][k][kk]['worst_m']}@{r['b_props'][k][kk]['t']} ({r['b_props'][k][kk]['status']})" for r in Rs) + ' |')
    return L
