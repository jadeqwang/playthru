"""bakeoff-pose-v1 loader / writer / helpers (see README.md). numpy only.

A pose file is JSON (optionally .gz). Any array value may be inline (nested lists, null = NaN) or a reference
{"$npz": "<key>"} into the sidecar .npz named by the top-level "npz" field (path relative to the JSON file).
"""
import gzip, json, os
import numpy as np

FORMAT = 'bakeoff-pose-v1'
SIDES = ('Left', 'Right')
# primary child of each Mixamo joint: bone "X" = capsule from joint X to its primary child (glTF/Godot convention: bone named by its head)
PRIMARY_CHILD = {'Hips': 'Spine', 'Spine': 'Spine1', 'Spine1': 'Spine2', 'Spine2': 'Neck', 'Neck': 'Head', 'Head': 'HeadTop_End'}
for _s in SIDES:
    PRIMARY_CHILD.update({f'{_s}Shoulder': f'{_s}Arm', f'{_s}Arm': f'{_s}ForeArm', f'{_s}ForeArm': f'{_s}Hand', f'{_s}Hand': f'{_s}HandMiddle1',
                          f'{_s}UpLeg': f'{_s}Leg', f'{_s}Leg': f'{_s}Foot', f'{_s}Foot': f'{_s}ToeBase', f'{_s}ToeBase': f'{_s}Toe_End'})
REQUIRED = ['Hips', 'Spine', 'Spine2', 'Neck', 'Head'] + [f'{s}{n}' for s in SIDES for n in ('Arm', 'ForeArm', 'Hand', 'UpLeg', 'Leg', 'Foot', 'ToeBase')]
RECOMMENDED = ['Spine1', 'HeadTop_End'] + [f'{s}{n}' for s in SIDES for n in ('Shoulder', 'HandMiddle1', 'Toe_End')]
# default capsule radii as a fraction of standing height (used when neither "radii" nor surface points are given)
DEFAULT_RADIUS_FRAC = {'Hips': 0.075, 'Spine': 0.08, 'Spine1': 0.085, 'Spine2': 0.085, 'Neck': 0.03, 'Head': 0.06,
                       'Shoulder': 0.03, 'Arm': 0.027, 'ForeArm': 0.022, 'Hand': 0.022, 'UpLeg': 0.04, 'Leg': 0.03, 'Foot': 0.025, 'ToeBase': 0.02}


def _npz_cache(path):
    return dict(np.load(path, allow_pickle=False))


def _resolve(obj, npz):
    if isinstance(obj, dict):
        if set(obj) == {'$npz'}:
            return npz[obj['$npz']]
        return {k: _resolve(v, npz) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_resolve(v, npz) for v in obj]
    return obj


def arr(x, dtype=np.float64):
    """inline nested list (None = NaN) or ndarray -> ndarray"""
    if isinstance(x, np.ndarray):
        return x.astype(dtype) if dtype is not None and x.dtype != dtype and x.dtype.kind == 'f' else x
    a = np.array(x, dtype=object)
    if dtype is None:
        return np.array(x)
    return np.where(a == None, np.nan, a).astype(dtype)  # noqa: E711


def load(path):
    op = gzip.open if str(path).endswith('.gz') else open
    with op(path, 'rt') as f:
        d = json.load(f)
    if d.get('format') != FORMAT:
        raise ValueError(f'{path}: format {d.get("format")!r} != {FORMAT}')
    npz = {}
    if d.get('npz'):
        npz = _npz_cache(os.path.join(os.path.dirname(os.path.abspath(path)), d['npz']))
    d = _resolve(d, npz)
    for c in d.get('characters', {}).values():
        c['t'] = arr(c['t']); c['pos'] = arr(c['pos'])
        if c.get('surface'):
            s = c['surface']; s['t'] = arr(s['t']); s['pos'] = arr(s['pos']); s['colors'] = arr(s['colors'], np.int32)
    for p in d.get('props', {}).values():
        p['t'] = arr(p['t']); p['points']['pos'] = arr(p['points']['pos'])
        if p.get('visible') is not None: p['visible'] = arr(p['visible'], None).astype(bool)
        if p.get('surface'):
            s = p['surface']; s['t'] = arr(s['t']); s['pos'] = arr(s['pos']); s['colors'] = arr(s['colors'], np.int32)
    for c in d.get('cameras', {}).values():
        for k in ('t', 'pos', 'quat', 'fov_y_deg', 'aspect'):
            if k in c and not np.isscalar(c[k]): c[k] = arr(c[k])
    return d


def save(path, doc, arrays):
    """doc: JSON-able dict with {"$npz": key} placeholders; arrays: key -> ndarray, written to <path minus .json>.npz"""
    base = str(path)[:-5] if str(path).endswith('.json') else str(path)
    npzp = base + '.npz'; doc = dict(doc); doc['npz'] = os.path.basename(npzp)
    np.savez_compressed(npzp, **arrays)
    with open(path, 'w') as f:
        json.dump(doc, f, indent=1)


def seg_dist(p, a, b):
    """distance from points p [...,3] to segments a-b [...,3] (broadcast)"""
    ab = b - a; l2 = np.maximum((ab * ab).sum(-1), 1e-12)
    t = np.clip(((p - a) * ab).sum(-1) / l2, 0, 1)
    return np.linalg.norm(p - (a + ab * t[..., None]), axis=-1)


def seg_seg_dist(p1, q1, p2, q2):
    """closest distance between segments p1-q1 and p2-q2 (broadcast over leading dims); Ericson 5.1.9, clamped"""
    d1 = q1 - p1; d2 = q2 - p2; r = p1 - p2
    a = (d1 * d1).sum(-1); e = (d2 * d2).sum(-1); f = (d2 * r).sum(-1)
    c = (d1 * r).sum(-1); b = (d1 * d2).sum(-1); den = a * e - b * b
    eps = 1e-12
    s = np.where(den > eps, np.clip((b * f - c * e) / np.maximum(den, eps), 0, 1), 0.0)
    t = (b * s + f) / np.maximum(e, eps)
    t0 = t < 0; t1 = t > 1
    s = np.where(t0, np.clip(-c / np.maximum(a, eps), 0, 1), np.where(t1, np.clip((b - c) / np.maximum(a, eps), 0, 1), s))
    t = np.clip(t, 0, 1)
    c1 = p1 + d1 * s[..., None]; c2 = p2 + d2 * t[..., None]
    return np.linalg.norm(c1 - c2, axis=-1)


def bone_segments(names):
    """[(bone, child)] for every joint whose primary child is present; Hand falls back to a virtual end (handled by caller)"""
    idx = {n: i for i, n in enumerate(names)}
    return [(b, c) for b, c in PRIMARY_CHILD.items() if b in idx and c in idx]


def estimate_radii(char):
    """capsule radius per bone: median distance of that bone's surface points to its segment (first sample with surface), else defaults"""
    names = char['joints']; idx = {n: i for i, n in enumerate(names)}; H = char.get('height_m') or 1.7
    R = {}
    for b, c in bone_segments(names):
        key = b.replace('Left', '').replace('Right', '')
        R[b] = DEFAULT_RADIUS_FRAC.get(key, 0.025) * H
    s = char.get('surface')
    if s is not None and len(s['t']):
        lab = np.array(s['labels'])
        for b, c in bone_segments(names):
            m = lab == b
            if m.sum() < 8: continue
            ds = []
            for k in range(0, len(s['t']), max(1, len(s['t']) // 12)):
                j = np.searchsorted(char['t'], s['t'][k]); j = min(j, len(char['t']) - 1)
                P = char['pos'][j]; pts = s['pos'][k][m]
                if not np.isfinite(P[[idx[b], idx[c]]]).all(): continue
                pts = pts[np.isfinite(pts).all(1)]
                if len(pts) < 8: continue
                ds.append(seg_dist(pts, P[idx[b]], P[idx[c]]))
            if ds:
                R[b] = float(np.median(np.concatenate(ds)))
    return R
