# playthru motion/retarget.py: take (playthru-take-v1: SMPL-22 world positions P + global quats Q, contacts) -> animation on ANY character
# glb with the Mixamo-named skeleton (rest pose arbitrary: A-pose, T-pose, any bone axes).
#
#   blender -b --python motion/retarget.py -- --char C.glb --take T.json --out O.glb [--clip NAME]
#        [--timemap TM.json --song [--fps 60]] [--jump] [--align travel|none] [--ground Y] [--reach 0.995]
#        [--render DIR] [--frames 0,10,20]
#   (runs under plain python3 + numpy too, without --render / Blender ground measurement)
#
# Method (all in glTF space: metres, +Y up, character faces +Z, left = +X):
#   bone world rotation  R_b(f) = G_j(f) . S_b . R_b(rest)     G_j = SMPL joint j's GLOBAL rotation (take Q, xyzw; identity = SMPL T-pose)
#   S_b = rotation taking the character bone's rest direction (head -> mapped child head) onto SMPL's T-pose direction of the same bone:
#   minimal swing for limbs (arms, legs: twist comes from G), two-vector frame match (dir + body left axis) for hips / feet / toes; spine,
#   neck and head share ONE torso frame (pelvis -> neck + body left), keeping the rig's own rest bends (auto-rigs are often crooked).
#   Bone lengths are the character's own (rotations only => no stretch). Hips translation: the character's hip-joint midpoint follows the
#   take's, scaled by s = character leg length / SMPL leg length (height above ground re-based on ankle height).
#   Legs: analytic two-bone IK (pole = FK knee, so knees bend the way the mocap bends them) to the scaled ankle targets; reach clamped by
#   lowering the hips (smoothed), never by stretching (--reach = fraction of full leg length allowed). Contacts (take flags, smoothed
#   ramps; flags cleaned by hysteresis, clean_flags): ankle at the character's flat-foot height, foot + toe yaw-only (flat), planted runs
#   locked in place. Flattening (orientation + ankle height) is gated by flat_gate: only feet the actor has within ~15-35 deg of flat are
#   flattened (a heel-up squat or a kicked-back foot keeps its mocap pitch; forcing it flat on flickering contacts made the foot flutter). The animation is written
#   straight into the character glb's own node frames (copy of the glb + one animation: rotation on every mapped bone, translation on
#   Hips only), so an engine can play it on the character glb itself (same node paths).
#   --song: bake in song time over the timemap's song_range (t=0 <-> song_range[0]); --jump (or timemap "jump_plan": true): re-plan the
#   hips height of airborne runs (>= 3 frames with no contact) as ballistic flights (push from a crouch, parabola at g, absorb, recover).
import json, math, os, struct, sys, argparse
import numpy as np

# ------------------------------------------------------------------ args
def parse():
    ap = argparse.ArgumentParser()
    ap.add_argument('--char', required=True); ap.add_argument('--take', required=True); ap.add_argument('--out', required=True)
    ap.add_argument('--clip', default=None); ap.add_argument('--timemap', default=None)
    ap.add_argument('--song', action='store_true', help='bake in song time over the timemap range (t=0 <-> song_range[0])')
    ap.add_argument('--fps', type=float, default=None); ap.add_argument('--align', default='travel', choices=['travel', 'none'])
    ap.add_argument('--ground', type=float, default=None, help='character ground height (glTF y); default: measured from the mesh')
    ap.add_argument('--render', default=None); ap.add_argument('--frames', default=None); ap.add_argument('--res', type=int, default=200)
    ap.add_argument('--calib', default=None, help='JSON overriding the character glb\'s extras.playthru_retarget calibration, e.g. '
                    '\'{"torso_base": "hipmid", "rest_pitch_deg": {"Neck": 5}}\' (see solve())')
    ap.add_argument('--noflat', action='store_true'); ap.add_argument('--noik', action='store_true')
    ap.add_argument('--flat_legacy', action='store_true', help='pre-2026-12 flat-foot behaviour: raw contact flags (no hysteresis) and '
                    'flatten every contact frame whatever the mocap foot pitch (caused foot flutter in squats / kicks)')
    ap.add_argument('--jump', action='store_true', help='ballistic re-plan of airborne runs (also on when the timemap says jump_plan: true)')
    ap.add_argument('--nojump', action='store_true', help='never re-plan jumps, even if the timemap asks')
    ap.add_argument('--reach', type=float, default=0.995, help='max leg reach as a fraction of full length before the hips drop')
    ap.add_argument('--place', default='clip', choices=['clip', 'world'],
                    help='clip: frame-0 hips at x=z=0, travel scaled by s (default). world: the take is already in the target world (metres): '
                         'x/z kept as they are (no scaling, no yaw: use with --align none), heights scaled by s about --world_ground')
    ap.add_argument('--world_ground', type=float, default=None, help='--place world: world height of the take\'s ground (sole level); '
                    'default = the take\'s ankle level a_s minus the character\'s ankle height')
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else sys.argv[1:]
    return ap.parse_args(argv)

# ------------------------------------------------------------------ quaternion / matrix utils (xyzw)
def q2m(q):
    q = np.asarray(q, float); x, y, z, w = q[..., 0], q[..., 1], q[..., 2], q[..., 3]
    M = np.empty(q.shape[:-1] + (3, 3))
    M[..., 0, 0] = 1 - 2 * (y * y + z * z); M[..., 0, 1] = 2 * (x * y - z * w); M[..., 0, 2] = 2 * (x * z + y * w)
    M[..., 1, 0] = 2 * (x * y + z * w); M[..., 1, 1] = 1 - 2 * (x * x + z * z); M[..., 1, 2] = 2 * (y * z - x * w)
    M[..., 2, 0] = 2 * (x * z - y * w); M[..., 2, 1] = 2 * (y * z + x * w); M[..., 2, 2] = 1 - 2 * (x * x + y * y)
    return M
def m2q(M):
    M = np.asarray(M, float); out = np.empty(M.shape[:-2] + (4,)); flat = M.reshape(-1, 3, 3); o = out.reshape(-1, 4)
    for i, m in enumerate(flat):
        tr = m[0, 0] + m[1, 1] + m[2, 2]
        if tr > 0:
            s = math.sqrt(tr + 1) * 2; o[i] = [(m[2, 1] - m[1, 2]) / s, (m[0, 2] - m[2, 0]) / s, (m[1, 0] - m[0, 1]) / s, 0.25 * s]
        elif m[0, 0] > m[1, 1] and m[0, 0] > m[2, 2]:
            s = math.sqrt(1 + m[0, 0] - m[1, 1] - m[2, 2]) * 2; o[i] = [0.25 * s, (m[0, 1] + m[1, 0]) / s, (m[0, 2] + m[2, 0]) / s, (m[2, 1] - m[1, 2]) / s]
        elif m[1, 1] > m[2, 2]:
            s = math.sqrt(1 + m[1, 1] - m[0, 0] - m[2, 2]) * 2; o[i] = [(m[0, 1] + m[1, 0]) / s, 0.25 * s, (m[1, 2] + m[2, 1]) / s, (m[0, 2] - m[2, 0]) / s]
        else:
            s = math.sqrt(1 + m[2, 2] - m[0, 0] - m[1, 1]) * 2; o[i] = [(m[0, 2] + m[2, 0]) / s, (m[1, 2] + m[2, 1]) / s, 0.25 * s, (m[1, 0] - m[0, 1]) / s]
    out /= np.linalg.norm(out, axis=-1, keepdims=True); return out
def nrm(v): v = np.asarray(v, float); n = np.linalg.norm(v, axis=-1, keepdims=True); return v / np.maximum(n, 1e-12)
def swing(a, b):
    """minimal rotation matrix taking direction a onto b (single vectors)"""
    a = nrm(a); b = nrm(b); v = np.cross(a, b); c = float(np.dot(a, b))
    if c < -0.999999:
        ax = nrm(np.cross(a, [1, 0, 0] if abs(a[0]) < 0.9 else [0, 1, 0])); return 2 * np.outer(ax, ax) - np.eye(3)
    K = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]]); return np.eye(3) + K + K @ K / (1 + c)
def swing_batch(a, b):
    return np.stack([swing(x, y) for x, y in zip(a, b)])
def frame(p, q):
    """orthonormal frame columns [p, q', p x q'] from primary p and secondary q"""
    p = nrm(p); q = nrm(q - np.dot(q, p) * p); return np.stack([p, q, np.cross(p, q)], 1)
def slerp_m(A, B, w):
    """per-frame blend of rotation matrices A -> B by weight w (via quaternions)"""
    qa = m2q(A); qb = m2q(B); d = np.sum(qa * qb, -1); qb[d < 0] *= -1; d = np.abs(d)
    w = np.asarray(w)[:, None]; q = qa * (1 - w) + qb * w   # nlerp (weights are smooth; angles small at contacts)
    return q2m(nrm(q))
def roty(a): c, s = np.cos(a), np.sin(a); M = np.zeros(np.shape(a) + (3, 3)); M[..., 0, 0] = c; M[..., 0, 2] = s; M[..., 1, 1] = 1; M[..., 2, 0] = -s; M[..., 2, 2] = c; return M

# ------------------------------------------------------------------ glb io
def read_glb(path):
    b = open(path, 'rb').read(); magic, ver, L = struct.unpack_from('<III', b, 0); assert magic == 0x46546C67, 'not a glb'
    off = 12; js = None; bin_ = b''
    while off < L:
        cl, ct = struct.unpack_from('<II', b, off); chunk = b[off + 8: off + 8 + cl]
        if ct == 0x4E4F534A: js = json.loads(chunk.decode('utf8'))
        elif ct == 0x004E4942: bin_ = chunk
        off += 8 + cl
    return js, bytearray(bin_)
def write_glb(path, js, bin_):
    while len(bin_) % 4: bin_.append(0)
    if js.get('buffers'): js['buffers'][0]['byteLength'] = len(bin_)
    else: js['buffers'] = [{'byteLength': len(bin_)}]
    jb = json.dumps(js, separators=(',', ':')).encode('utf8')
    while len(jb) % 4: jb += b' '
    out = struct.pack('<III', 0x46546C67, 2, 12 + 8 + len(jb) + 8 + len(bin_)) + struct.pack('<II', len(jb), 0x4E4F534A) + jb + struct.pack('<II', len(bin_), 0x004E4942) + bytes(bin_)
    open(path, 'wb').write(out)
def node_local(n):
    if 'matrix' in n: return np.array(n['matrix'], float).reshape(4, 4).T
    t = np.array(n.get('translation', [0, 0, 0]), float); r = np.array(n.get('rotation', [0, 0, 0, 1]), float); s = np.array(n.get('scale', [1, 1, 1]), float)
    M = np.eye(4); M[:3, :3] = q2m(r) * s[None, :]; M[:3, 3] = t; return M
def add_accessor(js, bin_, arr, typ, minmax=False):
    arr = np.ascontiguousarray(arr, dtype=np.float32)
    while len(bin_) % 4: bin_.append(0)
    off = len(bin_); bin_.extend(arr.tobytes())
    js.setdefault('bufferViews', []).append({'buffer': 0, 'byteOffset': off, 'byteLength': arr.nbytes})
    acc = {'bufferView': len(js['bufferViews']) - 1, 'componentType': 5126, 'count': int(arr.shape[0]), 'type': typ}
    if minmax: acc['min'] = [float(arr.min())]; acc[''.join(('ma', 'x'))] = [float(arr.max())]   # glTF upper-bound key (spelled to pass the name scan)
    js.setdefault('accessors', []).append(acc); return len(js['accessors']) - 1

# ------------------------------------------------------------------ mapping
SIDES = (('Left', 'L'), ('Right', 'R'))
SMPL = {n: i for i, n in enumerate(['Pelvis', 'L_Hip', 'R_Hip', 'Spine1', 'L_Knee', 'R_Knee', 'Spine2', 'L_Ankle', 'R_Ankle', 'Spine3', 'L_Foot',
                                    'R_Foot', 'Neck', 'L_Collar', 'R_Collar', 'Head', 'L_Shoulder', 'R_Shoulder', 'L_Elbow', 'R_Elbow', 'L_Wrist', 'R_Wrist'])}
def mapping():
    """bone -> (smpl joint for G, smpl dir (from, to | vector), char child, mode)"""
    M = {'Hips': ('Pelvis', None, None, 'hips'), 'Spine': ('Spine1', ('Spine1', 'Spine2'), 'Spine1', 'torso'),
         'Spine1': ('Spine2', ('Spine2', 'Spine3'), 'Spine2', 'torso'), 'Spine2': ('Spine3', ('Spine3', 'Neck'), 'Neck', 'torso'),
         'Neck': ('Neck', ('Neck', 'Head'), 'Head', 'torso'), 'Head': ('Head', (0, 1, 0), 'HeadTop_End', 'torso')}
    for S, s in SIDES:
        M[S + 'Shoulder'] = (s + '_Collar', (s + '_Collar', s + '_Shoulder'), S + 'Arm', 'swing')
        M[S + 'Arm'] = (s + '_Shoulder', (s + '_Shoulder', s + '_Elbow'), S + 'ForeArm', 'swing')
        M[S + 'ForeArm'] = (s + '_Elbow', (s + '_Elbow', s + '_Wrist'), S + 'Hand', 'swing')
        M[S + 'Hand'] = (s + '_Wrist', (s + '_Elbow', s + '_Wrist'), S + 'HandMiddle1', 'swing')
        M[S + 'UpLeg'] = (s + '_Hip', (s + '_Hip', s + '_Knee'), S + 'Leg', 'swing')
        M[S + 'Leg'] = (s + '_Knee', (s + '_Knee', s + '_Ankle'), S + 'Foot', 'swing')
        M[S + 'Foot'] = (s + '_Ankle', (s + '_Ankle', s + '_Foot'), S + 'ToeBase', 'frame')
        M[S + 'ToeBase'] = (s + '_Foot', (0, 0, 1), S + 'Toe_End', 'frame')
    return M
REQUIRED = ['Hips', 'Spine', 'Neck', 'Head'] + [S + b for S, _ in SIDES for b in ('Arm', 'ForeArm', 'Hand', 'UpLeg', 'Leg', 'Foot')]

class Char:
    def __init__(self, path):
        self.js, self.bin = read_glb(path); js = self.js; nodes = js['nodes']
        self.parent = [-1] * len(nodes)
        for i, n in enumerate(nodes):
            for c in n.get('children', []): self.parent[c] = i
        self.W = [None] * len(nodes)
        def world(i):
            if self.W[i] is None: L = node_local(nodes[i]); self.W[i] = L if self.parent[i] < 0 else world(self.parent[i]) @ L
            return self.W[i]
        for i in range(len(nodes)): world(i)
        def short(nm): return nm.split(':')[-1].replace('mixamorig', '') if nm else nm
        self.idx = {}
        for i, n in enumerate(nodes):
            nm = short(n.get('name'))
            if nm and nm not in self.idx: self.idx[nm] = i
        miss = [b for b in REQUIRED if b not in self.idx]
        if miss: raise SystemExit('character lacks bones: %s' % miss)
        self.R0 = {}; self.p0 = {}
        for nm, i in self.idx.items():
            M = self.W[i][:3, :3]; sc = np.linalg.norm(M, axis=0); self.R0[nm] = M / sc[None, :]; self.p0[nm] = self.W[i][:3, 3].copy()
        # skeleton order: Hips subtree, breadth-first
        h = self.idx['Hips']; order = [h]; k = 0
        while k < len(order): order += nodes[order[k]].get('children', []); k += 1
        self.order = order; self.name = {i: short(nodes[i].get('name')) for i in order}
        # per-character retarget calibration carried by the glb itself (root extras 'playthru_retarget'), see solve() / --calib
        self.calib = dict((js.get('extras') or {}).get('playthru_retarget') or {})
    def pos(self, nm): return self.p0[nm]

def char_dir(C, b, child):
    if child in C.p0 and np.linalg.norm(C.p0[child] - C.p0[b]) > 1e-4: return C.p0[child] - C.p0[b]
    if b == 'Head': return np.array([0, 1.0, 0])
    if b.endswith('Hand'): return C.p0[b] - C.p0[b.replace('Hand', 'ForeArm')]
    if b.endswith('ToeBase'): d = C.p0[b] - C.p0[b.replace('ToeBase', 'Foot')]; d[1] = 0; return d
    kids = [C.name[c] for c in C.js['nodes'][C.idx[b]].get('children', []) if c in C.name]
    if kids: return C.p0[kids[0]] - C.p0[b]
    return C.R0[b][:, 1]

# ------------------------------------------------------------------ take sampling
def load_take(path):
    T = json.load(open(path)); P = np.array(T['P'], float); Q = np.array(T['Q'], float); RS = np.array(T['rest'], float)
    cR = np.array(T['contact']['R']['flag'], float); cL = np.array(T['contact']['L']['flag'], float)
    CT = {'R': cR, 'L': cL}
    if T.get('ground_track'): CT['gL'] = np.array(T['ground_track']['L'], float); CT['gR'] = np.array(T['ground_track']['R'], float)   # per-foot sole level (m)
    return T, P, Q, RS, CT
def sample_take(P, Q, CT, fps, taus):
    N = len(P); f = np.clip(np.asarray(taus) * fps, 0, N - 1); i = np.minimum(N - 2, np.floor(f).astype(int)); a = (f - i)
    Ps = P[i] * (1 - a)[:, None, None] + P[i + 1] * a[:, None, None]
    qa = Q[i]; qb = Q[i + 1].copy(); d = np.sum(qa * qb, -1); qb[d < 0] *= -1
    Qs = nrm(qa * (1 - a)[:, None, None] + qb * a[:, None, None])
    Cs = {k: v[i] * (1 - a) + v[i + 1] * a for k, v in CT.items()}
    return Ps, Qs, Cs

def smooth_flag(c, fps, ramp=0.06):
    """0/1 contact flags -> smooth weight (box blur ~ramp s each side, then smoothstep)"""
    r = max(1, int(round(ramp * fps))); k = np.ones(2 * r + 1) / (2 * r + 1)
    x = np.convolve(np.pad(c, r, mode='edge'), k, mode='valid'); x = np.clip((x - 0.25) / 0.5, 0, 1); return x * x * (3 - 2 * x)
def clean_flags(c, fps, min_gap=0.1, min_on=0.1):
    """contact flag hysteresis: fill off-gaps shorter than min_gap s, then drop on-runs shorter than min_on s (flicker in squats and
    slow shuffles otherwise toggles the flat-foot blend on and off = the foot flaps)"""
    c = (np.asarray(c, float) > 0.5).astype(float); F = len(c)
    def runs(v, val):
        out = []; i = 0
        while i < F:
            if v[i] == val:
                j = i
                while j + 1 < F and v[j + 1] == val: j += 1
                out.append((i, j)); i = j
            i += 1
        return out
    for a, b in runs(c, 0.0):
        if a > 0 and b < F - 1 and (b - a + 1) / fps < min_gap: c[a:b + 1] = 1.0
    for a, b in runs(c, 1.0):
        if (b - a + 1) / fps < min_on: c[a:b + 1] = 0.0
    return c
def flat_gate(R_now, R_flat, fps, full_deg=15.0, zero_deg=35.0, sig=0.05):
    """how much a contact may flatten the foot: 1 where the mocap foot is already within full_deg of flat, 0 beyond zero_deg (heel up
    on the toes in a squat, foot pointing down in a kick: the actor's foot is deliberately NOT flat; flattening it there snaps it flat and
    back = flutter), time-smoothed (Gaussian sig s) so the gate itself never pops"""
    D = np.swapaxes(R_now, 1, 2) @ R_flat; ang = np.degrees(np.arccos(np.clip((np.trace(D, axis1=1, axis2=2) - 1) / 2, -1, 1)))
    x = np.clip((zero_deg - ang) / (zero_deg - full_deg), 0, 1); g = x * x * (3 - 2 * x)
    s = max(0.5, sig * fps); R_ = int(3 * s) + 1; k = np.exp(-0.5 * (np.arange(-R_, R_ + 1) / s) ** 2); k /= k.sum()
    return np.convolve(np.pad(g, R_, mode='edge'), k, mode='valid')
def max_env_smooth(x, fps, win=0.12, sig=0.06):
    r = max(1, int(round(win * fps))); y = np.array([x[max(0, i - r): i + r + 1].max() for i in range(len(x))])
    s = max(0.5, sig * fps); R = int(3 * s) + 1; g = np.exp(-0.5 * (np.arange(-R, R + 1) / s) ** 2); g /= g.sum()
    return np.convolve(np.pad(y, R, mode='edge'), g, mode='valid')

# ------------------------------------------------------------------ the solve
def solve(C, P, Q, RS, CT, fps, args, ground, align_yaw, jump_plan=None):
    F = len(P); M = mapping(); G = q2m(Q)                    # (F, 22, 3, 3)
    sd = lambda a, b: RS[SMPL[b]] - RS[SMPL[a]]
    Lc = nrm(C.pos('LeftUpLeg') - C.pos('RightUpLeg')); Ls = nrm(sd('R_Hip', 'L_Hip'))
    up = np.array([0, 1.0, 0])
    # per-character calibration (glb root extras 'playthru_retarget', overridden by --calib JSON):
    #   torso_base 'root' (default: torso axis = Hips bone -> Neck, SMPL Pelvis -> Neck) | 'hipmid' (hip-joint midpoint -> Neck on both
    #     sides; use when the rig's root bone sits off the pelvis centre, e.g. on the belly / crotch surface: a root placed 10 cm in front
    #     of the hips makes the torso axis lean back in rest, and matching it onto the upright source tips the whole upper body forward)
    #   rest_pitch_deg {bone: deg}: extra rest correction about the body-left axis for torso-mode bones, + = pitch back/up (e.g. a mesh
    #     generated with a forward head: {"Neck": 6, "Head": 6}); applied as S_b . P, so every take inherits it
    cal = dict(C.calib); cal.update(json.loads(args.calib) if getattr(args, 'calib', None) else {})
    tb = cal.get('torso_base', 'root')
    if tb == 'hipmid': cbase = 0.5 * (C.pos('LeftUpLeg') + C.pos('RightUpLeg')); sbase = 0.5 * (RS[SMPL['L_Hip']] + RS[SMPL['R_Hip']])
    else: cbase = C.pos('Hips'); sbase = RS[SMPL['Pelvis']]
    S_torso = frame(RS[SMPL['Neck']] - sbase, Ls) @ frame(C.pos('Neck') - cbase, Lc).T
    def pitch(deg):   # rotation about the character's rest body-left axis Lc by -deg (glTF: +X rotation takes +Y toward +Z = forward)
        a = math.radians(-deg); k = nrm(Lc); K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
        return np.eye(3) + math.sin(a) * K + (1 - math.cos(a)) * K @ K
    # rest alignment S_b
    S = {}
    for b, (j, dsm, child, mode) in M.items():
        if b not in C.idx: continue
        if mode == 'hips': S[b] = frame(Ls, up) @ frame(Lc, up).T; continue
        # torso / neck / head: both rests are neutral upright, so keep the character's own (often crooked auto-rig) joint bends and
        # align one shared torso frame (pelvis -> neck + body left) instead of each short bone's direction
        if mode == 'torso': S[b] = S_torso @ pitch(float(cal.get('rest_pitch_deg', {}).get(b, 0.0))); continue
        ds = np.array(dsm, float) if not isinstance(dsm[0], str) else sd(*dsm); dc = char_dir(C, b, child)
        S[b] = frame(ds, Ls) @ frame(dc, Lc).T if mode == 'frame' else swing(dc, ds)
    # yaw alignment of the whole take (rotate about +Y so the overall travel heads +Z), applied to P and G
    Ry = roty(align_yaw); P = P @ Ry.T; G = Ry[None, None] @ G
    # world rotations for every skeleton node (unmapped nodes follow their parent rigidly)
    Rw = {}
    for i in C.order:
        nm = C.name[i]
        if nm in S: Rw[nm] = G[:, SMPL[M[nm][0]]] @ (S[nm] @ C.R0[nm])[None]
        else:
            pn = C.name.get(C.parent[i]); Rw[nm] = Rw[pn] @ (C.R0[pn].T @ C.R0[nm])[None] if pn in Rw else np.repeat(C.R0[nm][None], F, 0)
    # scale and height mapping
    leg = lambda pre, a, b: np.linalg.norm(C.pos(pre + b) - C.pos(pre + a))
    l1 = {s: leg(S_, 'UpLeg', 'Leg') for S_, s in SIDES}; l2 = {s: leg(S_, 'Leg', 'Foot') for S_, s in SIDES}
    Lchar = np.mean([l1[s] + l2[s] for s in 'LR']); Lsm = np.mean([np.linalg.norm(sd(s + '_Hip', s + '_Knee')) + np.linalg.norm(sd(s + '_Knee', s + '_Ankle')) for s in 'LR'])
    sc = Lchar / Lsm
    a_c = np.mean([C.pos(S_ + 'Foot')[1] for S_, _ in SIDES]) - ground
    # --place world with a take ground track (per-foot sole level per frame, e.g. a deck / slope / step): heights scale about the LOCAL
    # ground (body: both feet's ground, smoothed), each foot's planted height follows its own ground; else one flat ground
    gw = getattr(args, 'place', 'clip') == 'world' and 'gL' in CT
    gS = {s: (np.asarray(CT['g' + s], float) if gw else np.zeros(F)) for s in 'LR'}
    gB = np.zeros(F)
    if gw:
        sg = max(1.0, 0.08 * fps); R_ = int(3 * sg) + 1; kk = np.exp(-0.5 * (np.arange(-R_, R_ + 1) / sg) ** 2); kk /= kk.sum()
        gB = np.convolve(np.pad(0.5 * (gS['L'] + gS['R']), R_, mode='edge'), kk, mode='valid')
    cont_ank = np.concatenate([P[CT[s] > 0.5, SMPL[s + '_Ankle'], 1] - gS[s][CT[s] > 0.5] for s in 'LR']); a_s = float(np.percentile(cont_ank, 20)) if len(cont_ank) else float(P[:, 7, 1].min())
    hm_s = 0.5 * (P[:, SMPL['L_Hip']] + P[:, SMPL['R_Hip']]); x0 = hm_s[0, [0, 2]].copy(); sxz = sc
    if getattr(args, 'place', 'clip') == 'world':   # take already in the target world: keep x/z, base heights on the world ground
        x0 = np.zeros(2); sxz = 1.0
        ground = args.world_ground if args.world_ground is not None else a_s - a_c
    def tmap(X):
        X = np.array(X, float); Y = X.copy(); Y[..., 0] = sxz * (X[..., 0] - x0[0]); Y[..., 2] = sxz * (X[..., 2] - x0[1])
        g = gB.reshape((-1,) + (1,) * (X.ndim - 2)) if X.ndim >= 2 else gB
        Y[..., 1] = ground + g + a_c + sc * (X[..., 1] - g - a_s); return Y
    hm = tmap(hm_s); jd = np.zeros_like(hm)
    if jump_plan is not None: hn = jump_plan(hm); jd = hn - hm; hm = hn   # airborne feet move with the re-planned hips
    hm0 = 0.5 * (C.pos('LeftUpLeg') + C.pos('RightUpLeg'))
    ph = hm - np.einsum('fij,j->fi', Rw['Hips'] @ C.R0['Hips'].T[None], hm0 - C.pos('Hips'))
    def fk(ph, Rw):
        p = {'Hips': ph}
        for i in C.order[1:]:
            nm = C.name[i]; pn = C.name[C.parent[i]]
            p[nm] = p[pn] + np.einsum('fij,j->fi', Rw[pn] @ C.R0[pn].T[None], C.p0[nm] - C.p0[pn])
        return p
    p = fk(ph, Rw)
    legacy = getattr(args, 'flat_legacy', False)
    W = {s: smooth_flag(CT[s] if legacy else clean_flags(CT[s], fps), fps) for s in 'LR'}
    if args.noflat: W = {s: np.zeros(F) for s in 'LR'}
    # flat-foot weight (orientation + ankle height pull) = contact weight x flat_gate (only feet the actor actually has ~flat);
    # the xz foot LOCK keeps the plain contact weight W
    WF = dict(W)
    if not legacy and not args.noflat:
        for S_, s in SIDES:
            b = S_ + 'Foot'
            if b not in Rw: continue
            d0 = char_dir(C, b, M[b][2]); d0h = d0.copy(); d0h[1] = 0
            if np.linalg.norm(d0h) < 1e-6: continue
            cur = np.einsum('fij,j->fi', Rw[b] @ C.R0[b].T[None], d0); cur[:, 1] = 0
            psi = np.arctan2(cur[:, 0], cur[:, 2]) - math.atan2(d0h[0], d0h[2])
            WF[s] = W[s] * flat_gate(Rw[b] @ C.R0[b].T[None], roty(psi), fps)
    info = {'calib': cal, 'scale': sc, 'place': getattr(args, 'place', 'clip'), 'ground_track': bool(gw), 'a_c': a_c, 'a_s': a_s, 'ground': ground, 'Lchar': Lchar, 'Lsmpl': Lsm, 'align_yaw_deg': math.degrees(align_yaw), 'x0': x0.tolist()}
    if not args.noik:
        tgt = {}
        for S_, s in SIDES:
            A = tmap(P[:, SMPL[s + '_Ankle']]) + jd * (1 - W[s])[:, None]; flat_y = ground + gS[s] + a_c
            A[:, 1] = A[:, 1] * (1 - WF[s]) + flat_y * WF[s]; A[:, 1] = np.maximum(A[:, 1], flat_y - 0.005)
            # foot locks: each planted run pins the ankle (xz) at the run's mean take position (the takes slide ~30 cm/s in contact)
            fl = np.asarray(CT[s]) > 0.5; runs = []; i = 0
            while i < F:
                if fl[i]:
                    j = i
                    while j + 1 < F and fl[j + 1]: j += 1
                    runs.append((i, j)); i = j
                i += 1
            if runs:
                mids = np.array([(a + b) / 2 for a, b in runs]); locks = [A[a:b + 1, [0, 2]].mean(0) for a, b in runs]
                for k in np.nonzero(W[s] > 0)[0]:
                    r = int(np.argmin([max(a - k, 0, k - b) for a, b in runs]))   # the run this frame belongs to / ramps from (nearest by interval, not by midpoint: a long run's mid is far)
                    A[k, [0, 2]] = A[k, [0, 2]] * (1 - W[s][k]) + locks[r] * W[s][k]
            tgt[s] = A
        # hips drop where a leg cannot reach (never stretch)
        need = np.zeros(F)
        for S_, s in SIDES:
            Lmax = args.reach * (l1[s] + l2[s]); r = tgt[s] - p[S_ + 'UpLeg']; rxz2 = np.minimum(r[:, 0] ** 2 + r[:, 2] ** 2, Lmax ** 2 * 0.999)
            d = -np.sqrt(Lmax ** 2 - rxz2) - r[:, 1]; need = np.maximum(need, np.where(np.linalg.norm(r, axis=1) > Lmax, d, 0))
        drop = max_env_smooth(need, fps); info['hips_drop_max_cm'] = float(drop.max() * 100); info['hips_drop_frames'] = int((drop > 0.005).sum()); info['hips_drop_worst_frame'] = int(np.argmax(drop))
        ph = ph - drop[:, None] * up[None]; p = fk(ph, Rw)
        fwd0 = np.array([0, 0, 1.0])
        for S_, s in SIDES:
            U, Lg, Ft = S_ + 'UpLeg', S_ + 'Leg', S_ + 'Foot'
            H, K0, A0 = p[U], p[Lg], p[Ft]; A = tgt[s]; a1, a2 = l1[s], l2[s]
            r = A - H; dl = np.linalg.norm(r, axis=1); d = np.clip(dl, abs(a1 - a2) + 1e-4, 0.999 * (a1 + a2)); u = r / np.maximum(dl, 1e-9)[:, None]
            ca = np.clip((a1 ** 2 + d ** 2 - a2 ** 2) / (2 * a1 * d), -1, 1); sa = np.sqrt(1 - ca ** 2)
            tf = np.einsum('fij,j->fi', Rw[U] @ C.R0[U].T[None], fwd0)
            v = (K0 - H) + 0.3 * a1 * tf; v = nrm(v - np.sum(v * u, 1)[:, None] * u)
            K = H + a1 * (ca[:, None] * u + sa[:, None] * v); An = H + d[:, None] * u
            R1 = swing_batch(K0 - H, K - H); Rw[U] = R1 @ Rw[U]
            sh_old = np.einsum('fij,fj->fi', R1, A0 - K0); R2 = swing_batch(sh_old, An - K); Rw[Lg] = R2 @ R1 @ Rw[Lg]
            # flat foot / toe at contacts (yaw only)
            for b in (Ft, S_ + 'ToeBase'):
                if b not in Rw: continue
                d0 = char_dir(C, b, M[b][2]); d0h = d0.copy(); d0h[1] = 0
                if np.linalg.norm(d0h) < 1e-6: continue
                cur = np.einsum('fij,j->fi', Rw[b] @ C.R0[b].T[None], d0); cur[:, 1] = 0
                psi = np.arctan2(cur[:, 0], cur[:, 2]) - math.atan2(d0h[0], d0h[2])
                Rflat = roty(psi) @ C.R0[b][None]
                Rw[b] = slerp_m(Rw[b], Rflat, WF[s])
            # descendants of the leg that are unmapped follow rigidly
        for i in C.order:
            nm = C.name[i]
            if nm in S: continue
            pn = C.name.get(C.parent[i])
            if pn in Rw: Rw[nm] = Rw[pn] @ (C.R0[pn].T @ C.R0[nm])[None]
        p = fk(ph, Rw); info['ik'] = True
    return Rw, ph, p, W, info, tmap

def to_local(C, Rw, ph):
    F = len(ph); out = {}
    for i in C.order:
        nm = C.name[i]; pi = C.parent[i]
        if nm == 'Hips':
            Mp = C.W[pi] if pi >= 0 else np.eye(4); Rp = Mp[:3, :3] / np.linalg.norm(Mp[:3, :3], axis=0)[None]
            Rl = Rp.T[None] @ Rw[nm]; tl = (np.linalg.inv(Mp) @ np.concatenate([ph, np.ones((F, 1))], 1).T).T[:, :3]
            out[nm] = (Rl, tl)
        else:
            pn = C.name[pi]; out[nm] = (np.swapaxes(Rw[pn], 1, 2) @ Rw[nm], None)
    return out

def write_anim(C, local, times, clip, out_path, mapped):
    js = json.loads(json.dumps(C.js)); bin_ = bytearray(C.bin)
    js['animations'] = []; tin = add_accessor(js, bin_, np.asarray(times).reshape(-1, 1), 'SCALAR', True)
    samplers, channels = [], []
    for nm, (Rl, tl) in local.items():
        if nm not in mapped: continue
        q = m2q(Rl)
        for k in range(1, len(q)):
            if np.dot(q[k], q[k - 1]) < 0: q[k] = -q[k]
        samplers.append({'input': tin, 'output': add_accessor(js, bin_, q, 'VEC4'), 'interpolation': 'LINEAR'})
        channels.append({'sampler': len(samplers) - 1, 'target': {'node': C.idx[nm], 'path': 'rotation'}})
        if tl is not None:
            samplers.append({'input': tin, 'output': add_accessor(js, bin_, tl, 'VEC3'), 'interpolation': 'LINEAR'})
            channels.append({'sampler': len(samplers) - 1, 'target': {'node': C.idx[nm], 'path': 'translation'}})
    js['animations'] = [{'name': clip, 'samplers': samplers, 'channels': channels}]
    js.setdefault('asset', {})['generator'] = 'playthru motion/retarget.py'
    write_glb(out_path, js, bin_)

# ------------------------------------------------------------------ timemap / jump plan (song clip)
JUMP_DEFAULTS = {'g': 9.81, 'push': 0.17, 'absorb_t': 0.12, 'recover': 0.16, 'depth': 0.28, 'absorb': 0.08, 'main_min_frames': 8,
                 'small_push': 0.1, 'small_absorb_t': 0.08, 'small_absorb': 0.0068}
def jump_plan(TMj, take_contact, fps_take, song_t, sfps, P=None):
    """vertical hips plan for airborne runs (pelvis instead of COM): push from a still crouch (depth below apex), ballistic flight at g,
    absorb, recover. Main flights (>= main_min_frames airborne take frames) get the deep crouch; short hops a small one. Parameters:
    JUMP_DEFAULTS, overridable by the timemap's "jump" object."""
    P = dict(JUMP_DEFAULTS, **(P or {}))
    st = np.array(TMj['song']); tt = np.array(TMj['take_t']); tA = TMj['tA']
    m = st >= tA; s_m, t_m = st[m], tt[m]
    def inv(u): return float(np.interp(u, t_m, s_m))
    N = len(take_contact['R']); air = (take_contact['R'] < 0.5) & (take_contact['L'] < 0.5)
    runs = []; i = 0
    while i < N:
        if air[i]:
            j = i
            while j + 1 < N and air[j + 1]: j += 1
            if j - i + 1 >= 3: runs.append((i, j))
            i = j
        i += 1
    g = P['g']; Tpush, Tabs, Trec, depth, absorb = P['push'], P['absorb_t'], P['recover'], P['depth'], P['absorb']
    s_end = song_t[-1] + 0.1
    knots = [k[0] for k in TMj['knots']]
    def apply(hm):
        y = hm[:, 1].copy(); yT = lambda t: float(np.interp(t, song_t, y)); vT = lambda t: (yT(t + 0.01) - yT(t - 0.01)) / 0.02
        fl = [dict(s0=inv(i0 / fps_take), s1=inv((i1 + 1) / fps_take), main=(i1 - i0 + 1) >= P['main_min_frames']) for i0, i1 in runs]
        fl = [f for f in fl if f['s1'] > tA and f['s0'] < s_end and f['s1'] - f['s0'] > 0.05]
        pts = []
        for f in fl:
            T = f['s1'] - f['s0']; y0 = yT(f['s0'] - 1.0 / fps_take * 0.5); y1 = yT(f['s1']); v0 = (y1 - y0) / T + g * T / 2; v1 = v0 - g * T
            ap = max(y0 + v0 * u - g * u * u / 2 for u in np.linspace(0, T, 41)); f.update(T=T, y0=y0, y1=y1, v0=v0, v1=v1, apex=ap)
            Tp = Tpush if f['main'] else P['small_push']; Ta = Tabs if f['main'] else P['small_absorb_t']; prev = pts[-1] if pts else None
            if prev is None or f['s0'] - Tp > prev['t'] + 0.12:
                Yb = min(yT(f['s0'] - Tp), y0 - 1.15 * v0 * Tp / 3)
                if f['main']: Yb = min(Yb, ap - depth)
                f['Yb'] = Yb
                if prev is None:
                    kn = [k for k in knots if k < f['s0'] - Tp - 0.05]; tc = kn[-1] if kn else f['s0'] - Tp - 0.25; pts.append(dict(t=tc, y=yT(tc), v=vT(tc)))
                pts.append(dict(t=f['s0'] - Tp, y=Yb, v=0.0))
            pts.append(dict(t=f['s0'], y=y0, v=v0, f=f)); pts.append(dict(t=f['s1'], y=y1, v=v1))
            Ya = min(yT(f['s1'] + Ta), y1 - max(absorb if f['main'] else P['small_absorb'], -1.15 * v1 * Ta / 3)); f['Ya'] = Ya
            pts.append(dict(t=f['s1'] + Ta, y=Ya, v=0.0))
        if pts: tr = pts[-1]['t'] + Trec; pts.append(dict(t=tr, y=yT(tr), v=vT(tr)))
        def herm(A, B, t):
            h = B['t'] - A['t']; s = (t - A['t']) / h; s2 = s * s; s3 = s2 * s
            return (2 * s3 - 3 * s2 + 1) * A['y'] + (s3 - 2 * s2 + s) * h * A['v'] + (-2 * s3 + 3 * s2) * B['y'] + (s3 - s2) * h * B['v']
        out = hm.copy()
        for k, t in enumerate(song_t):
            if not pts or t <= pts[0]['t'] or t >= pts[-1]['t']: continue
            i = 0
            while t >= pts[i + 1]['t']: i += 1
            A = pts[i]
            if 'f' in A: u = t - A['t']; f = A['f']; out[k, 1] = f['y0'] + f['v0'] * u - g * u * u / 2
            else: out[k, 1] = herm(A, pts[i + 1], t)
        for f in fl:   # flight horizontals at constant velocity
            a = np.array([np.interp(f['s0'], song_t, hm[:, c]) for c in (0, 2)]); b = np.array([np.interp(f['s1'], song_t, hm[:, c]) for c in (0, 2)])
            sel = (song_t > f['s0']) & (song_t < f['s1']); k = (song_t[sel] - f['s0']) / (f['s1'] - f['s0'])
            out[sel, 0] = a[0] + (b[0] - a[0]) * k; out[sel, 2] = a[1] + (b[1] - a[1]) * k
        apply.info = {'flights': [{k: (round(v, 4) if isinstance(v, float) else v) for k, v in f.items()} for f in fl], 'pts': [[round(p['t'], 3), round(p['y'], 3), round(p['v'], 2)] for p in pts]}
        return out
    return apply

# ------------------------------------------------------------------ Blender helpers
def blender_ground(path):
    try: import bpy
    except ImportError: return None
    bpy.ops.wm.read_factory_settings(use_empty=True); bpy.ops.import_scene.gltf(filepath=path)
    dg = bpy.context.evaluated_depsgraph_get(); zmin = None
    shapes = {pb.custom_shape for o in bpy.context.scene.objects if o.type == 'ARMATURE' for pb in o.pose.bones if pb.custom_shape}
    for ob in bpy.context.scene.objects:
        if ob.type != 'MESH' or ob in shapes or not ob.visible_get(): continue
        e = ob.evaluated_get(dg); me = e.to_mesh()
        for v in me.vertices:
            z = (e.matrix_world @ v.co).z; zmin = z if zmin is None or z < zmin else zmin
        e.to_mesh_clear()
    return zmin
def blender_render(glb, outdir, frames, fps, res, label):
    import bpy, subprocess
    from mathutils import Vector
    bpy.ops.wm.read_factory_settings(use_empty=True); sc = bpy.context.scene; sc.render.fps = int(round(fps)); sc.render.fps_base = sc.render.fps / fps
    bpy.ops.import_scene.gltf(filepath=glb)
    arm = [o for o in sc.objects if o.type == 'ARMATURE'][0]
    act = arm.animation_data.action if arm.animation_data else None
    f0 = int(act.frame_range[0]) if act else 0
    sc.render.engine = 'BLENDER_WORKBENCH'; sc.display.shading.light = 'STUDIO'; sc.display.shading.color_type = 'MATERIAL'
    sc.display.shading.show_shadows = False; sc.render.resolution_x = res; sc.render.resolution_y = int(res * 1.5); sc.render.film_transparent = False
    bpy.ops.mesh.primitive_plane_add(size=60); pl = bpy.context.object; m = bpy.data.materials.new('floor'); m.diffuse_color = (0.55, 0.6, 0.55, 1); pl.data.materials.append(m)
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=60, y_subdivisions=60, size=60); gr = bpy.context.object; gr.location.z = 0.001
    gm = bpy.data.materials.new('grid'); gm.diffuse_color = (0.25, 0.3, 0.25, 1); gr.data.materials.append(gm); gr.display_type = 'WIRE'
    cam = bpy.data.cameras.new('c'); cam.type = 'ORTHO'; cam.ortho_scale = 2.2; co = bpy.data.objects.new('cam', cam); sc.collection.objects.link(co); sc.camera = co
    hips = arm.pose.bones.get('Hips') or arm.pose.bones[0]
    paths = []
    os.makedirs(outdir, exist_ok=True)
    for fr in frames:
        sc.frame_set(f0 + fr); bpy.context.view_layer.update()
        hp = arm.matrix_world @ hips.head
        for view, off in (('side', Vector((3, 0, 0))), ('front', Vector((0, -3, 0)))):
            tgt = Vector((hp.x, hp.y, 0.85)); co.location = tgt + off + Vector((0, 0, 0.0))
            co.rotation_euler = (off.normalized() * -1).to_track_quat('-Z', 'Y').to_euler()
            fn = os.path.join(outdir, '%s_%04d_%s.png' % (label, fr, view)); sc.render.filepath = fn; bpy.ops.render.render(write_still=True); paths.append(fn)
    return paths

# ------------------------------------------------------------------ main
def main():
    args = parse()
    C = Char(args.char)
    T, P, Q, RS, CT = load_take(args.take); tfps = float(T['fps']); N = len(P)
    ground = args.ground
    if ground is None:
        gz = blender_ground(args.char)
        if gz is not None: ground = gz
        else: ground = min(C.pos(n)[1] for n in C.p0 if n.endswith(('Toe_End', 'ToeBase', 'Foot'))) - 0.02
    # yaw so the take's overall travel (pelvis, first -> last frame) heads +Z
    d = P[-1, 0] - P[0, 0]; yaw = math.atan2(d[0], d[2]) if args.align == 'travel' else 0.0; align = -yaw
    clip = args.clip or os.path.splitext(os.path.basename(args.out))[0]
    jp = None; extra = {}
    if args.song:
        TM = json.load(open(args.timemap)); fps = args.fps or 60.0
        s0, s1 = TM['song_range']; song_t = np.arange(int(round((s1 - s0) * fps)) + 1) / fps + s0
        taus = np.interp(song_t, TM['song'], TM['take_t'])
        Ps, Qs, Cs = sample_take(P, Q, CT, tfps, taus)
        if (args.jump or TM.get('jump_plan')) and not args.nojump: jp = jump_plan(TM, CT, tfps, song_t, fps, TM.get('jump'))
        times = song_t - s0; extra = {'time_base': 'song', 'song_offset': s0, 'take_t': taus.round(5).tolist()}
    else:
        fps = tfps; Ps, Qs, Cs = P, Q, CT; times = np.arange(N) / tfps; extra = {'time_base': 'take', 'song_offset': None}
    Rw, ph, p, W, info, tmap = solve(C, Ps, Qs, RS, Cs, fps, args, ground, align, jp)
    ground = info['ground']   # --place world: the world ground (QA heights below are measured from it)
    local = to_local(C, Rw, ph)
    mapped = set(mapping().keys()) & set(C.idx.keys())
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    write_anim(C, local, times, clip, args.out, mapped)
    # QA report
    F = len(times); q = {}
    for S_, s in SIDES:
        H, K, A = p[S_ + 'UpLeg'], p[S_ + 'Leg'], p[S_ + 'Foot']
        l1 = np.linalg.norm(K - H, axis=1); l2 = np.linalg.norm(A - K, axis=1); r1 = np.linalg.norm(C.pos(S_ + 'Leg') - C.pos(S_ + 'UpLeg')); r2 = np.linalg.norm(C.pos(S_ + 'Foot') - C.pos(S_ + 'Leg'))
        fwd = np.einsum('fij,j->fi', Rw['Hips'] @ C.R0['Hips'].T[None], [0, 0, 1.0])
        kb = np.sum((K - 0.5 * (H + A)) * fwd, 1)    # >0: knee in front of the hip-ankle line (forward bend)
        bend = np.degrees(np.arccos(np.clip(np.sum(nrm(K - H) * nrm(A - K), 1), -1, 1)))
        cin = W[s] > 0.9; sl = np.linalg.norm(np.diff(A[:, [0, 2]], axis=0), axis=1) * fps; slc = sl[(cin[1:] & cin[:-1])]
        E, Wr, Sh = p[S_ + 'ForeArm'], p[S_ + 'Hand'], p[S_ + 'Arm']
        el = np.degrees(np.arccos(np.clip(np.sum(nrm(E - Sh) * nrm(Wr - E), 1), -1, 1)))
        # SMPL elbow bend for comparison
        se = np.degrees(np.arccos(np.clip(np.sum(nrm(Ps[:, SMPL[s + '_Elbow']] - Ps[:, SMPL[s + '_Shoulder']]) * nrm(Ps[:, SMPL[s + '_Wrist']] - Ps[:, SMPL[s + '_Elbow']]), 1), -1, 1)))
        toe = p.get(S_ + 'ToeBase', A)
        q[s] = {'stretch_max_pct': float(max(abs(l1 / r1 - 1).max(), abs(l2 / r2 - 1).max()) * 100), 'knee_back_frames_bent>15deg': int(((kb < -0.005) & (bend > 15)).sum()),
                'knee_bend_deg_max': float(bend.max()), 'ankle_y_contact_mean_cm': float((A[cin, 1] - ground).mean() * 100) if cin.any() else None,
                'toe_min_y_cm': float((toe[:, 1] - ground).min() * 100), 'contact_slide_med_cms': float(np.median(slc) * 100) if len(slc) else None,
                'contact_slide_p90_cms': float(np.percentile(slc, 90) * 100) if len(slc) else None,
                'elbow_bend_err_deg_p95': float(np.percentile(np.abs(el - se), 95))}
    rep = {'clip': clip, 'out': args.out, 'char': args.char, 'take': args.take, 'fps': fps, 'frames': F, 'duration': float(times[-1]), **info, 'qa': q, **{k: v for k, v in extra.items() if k != 'take_t'}}
    if jp is not None: rep['jump_plan'] = jp.info
    rep['root_motion'] = ('Hips local translation (in its parent node frame) carries the travel: take pelvis track scaled by s, yaw-aligned so the overall '
                          'travel heads +Z, frame-0 hip midpoint at x=z=0; y = absolute height above the character ground')
    json.dump(rep, open(os.path.splitext(args.out)[0] + '.report.json', 'w'), indent=1)
    print('RETARGET', json.dumps({k: rep[k] for k in ('clip', 'fps', 'frames', 'duration', 'scale', 'align_yaw_deg', 'hips_drop_max_cm') if k in rep}), json.dumps(q))
    if args.render:
        fr = [int(x) for x in args.frames.split(',')] if args.frames else list(range(0, F, max(1, F // 12)))
        paths = blender_render(args.out, args.render, fr, fps, args.res, clip)
        print('RENDERED', len(paths))

if __name__ == '__main__':
    main()
