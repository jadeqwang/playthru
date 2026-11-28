"""fret_hold helpers (engine-neutral): minimal glTF reader, guitar fretboard geometry, hand rig extraction.

Used by fret_geom.py (guitar GLB -> bakeoff/common/fret/guitars.json) and fret_solve.py (character GLB + guitar + chord
-> static chord hand pose JSON read by Godot scripts/fret_hold.gd and the engine cast_gltf_fret.js).
Conventions: guitar frame = prop GLB local frame (+X toward the headstock along the neck, +Y bass side, +Z out of the top).
Strings are numbered like guitarists do: 6 = low E (bass, +Y edge) ... 1 = high e.
"""
import json, struct
import numpy as np

# ------------------------------------------------------------------ glTF
CT = {5126: np.float32, 5123: np.uint16, 5125: np.uint32, 5121: np.uint8, 5122: np.int16, 5120: np.int8}
NC = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4, 'MAT4': 16}


class Glb:
    def __init__(self, path):
        b = open(path, 'rb').read()
        l = struct.unpack('<I', b[12:16])[0]
        self.j = json.loads(b[20:20 + l])
        self.bin = b[20 + l + 8:]

    def acc(self, i):
        a = self.j['accessors'][i]; bv = self.j['bufferViews'][a['bufferView']]
        n = NC[a['type']]; dt = CT[a['componentType']]
        off = bv.get('byteOffset', 0) + a.get('byteOffset', 0)
        stride = bv.get('byteStride', 0); isz = np.dtype(dt).itemsize * n
        if stride and stride != isz:
            raw = np.frombuffer(self.bin, np.uint8, stride * (a['count'] - 1) + isz, off)
            x = np.stack([np.frombuffer(raw[k * stride:k * stride + isz].tobytes(), dt) for k in range(a['count'])])
        else:
            x = np.frombuffer(self.bin, dt, a['count'] * n, off).reshape(-1, n)
        if a.get('normalized') and dt != np.float32:
            x = x.astype(float) / np.iinfo(dt).max
        return x if n > 1 else x[:, 0]


def quat_to_mat(q):
    x, y, z, w = q
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def mat_to_quat(R):
    # (x, y, z, w), w >= 0
    m = R; t = np.trace(m)
    if t > 0:
        s = np.sqrt(t + 1.0) * 2; w = 0.25 * s; x = (m[2, 1] - m[1, 2]) / s; y = (m[0, 2] - m[2, 0]) / s; z = (m[1, 0] - m[0, 1]) / s
    elif m[0, 0] > m[1, 1] and m[0, 0] > m[2, 2]:
        s = np.sqrt(1.0 + m[0, 0] - m[1, 1] - m[2, 2]) * 2; w = (m[2, 1] - m[1, 2]) / s; x = 0.25 * s; y = (m[0, 1] + m[1, 0]) / s; z = (m[0, 2] + m[2, 0]) / s
    elif m[1, 1] > m[2, 2]:
        s = np.sqrt(1.0 + m[1, 1] - m[0, 0] - m[2, 2]) * 2; w = (m[0, 2] - m[2, 0]) / s; x = (m[0, 1] + m[1, 0]) / s; y = 0.25 * s; z = (m[1, 2] + m[2, 1]) / s
    else:
        s = np.sqrt(1.0 + m[2, 2] - m[0, 0] - m[1, 1]) * 2; w = (m[1, 0] - m[0, 1]) / s; x = (m[0, 2] + m[2, 0]) / s; y = (m[1, 2] + m[2, 1]) / s; z = 0.25 * s
    q = np.array([x, y, z, w]); q /= np.linalg.norm(q)
    return q if q[3] >= 0 else -q


def axis_angle(ax, a):
    ax = np.asarray(ax, float); ax = ax / np.linalg.norm(ax)
    K = np.array([[0, -ax[2], ax[1]], [ax[2], 0, -ax[0]], [-ax[1], ax[0], 0]])
    return np.eye(3) + np.sin(a) * K + (1 - np.cos(a)) * K @ K


def rotvec(v):
    a = np.linalg.norm(v)
    return np.eye(3) if a < 1e-12 else axis_angle(v / a, a)


def node_local(n):
    T = np.eye(4)
    if 'matrix' in n:
        return np.array(n['matrix'], float).reshape(4, 4).T
    R = quat_to_mat(n.get('rotation', [0, 0, 0, 1])); S = np.diag(n.get('scale', [1, 1, 1]))
    T[:3, :3] = R @ S; T[:3, 3] = n.get('translation', [0, 0, 0])
    return T


# ------------------------------------------------------------------ guitar geometry (from the prop GLB)
def frets_x(G, n):
    """x of fret n (0 = nut) on guitar G (guitars.json entry): equal temperament from the string scale length"""
    return G['nut_x'] - G['scale'] * (1.0 - 2.0 ** (-n / 12.0))


def string_y(G, s):
    return G['strings'][str(s)]['y']


def board_half_w(G, x):
    b = G['board']; k = np.clip((x - b['x_body']) / (G['nut_x'] - b['x_body']), 0.0, 1.0)
    return b['half_w_body'] + (b['half_w_nut'] - b['half_w_body']) * k


def neck_sdf(G, P):
    """signed distance (m) from points P (N,3, guitar frame) to the neck+board solid (tapered box, rounded back edges),
    plus the string 'sheet' is handled separately. Positive outside."""
    P = np.atleast_2d(P)
    nk = G['neck']; b = G['board']
    x = P[:, 0]; y = P[:, 1]; z = P[:, 2]
    hw = board_half_w(G, x)
    zc = 0.5 * (nk['z_back'] + b['z_top']); hz = 0.5 * (b['z_top'] - nk['z_back'])
    rr = nk.get('round', 0.0)
    qy = np.abs(y) - hw + rr; qz = np.abs(z - zc) - hz + rr
    # only the back corners are rounded (board corners stay square): use rr on the back half only
    back = z < zc
    qy2 = np.where(back, qy, np.abs(y) - hw); qz2 = np.where(back, qz, np.abs(z - zc) - hz)
    r_ = np.where(back, rr, 0.0)
    out = np.sqrt(np.maximum(qy2, 0) ** 2 + np.maximum(qz2, 0) ** 2) + np.minimum(np.maximum(qy2, qz2), 0) - r_
    # along x: the neck runs x_body..nut_x (+ headstock beyond: treat as continuing); body side handled by caller
    qx = np.maximum(b['x_body'] - 0.08 - x, 0)
    return np.sqrt(np.maximum(out, 0) ** 2 + qx ** 2) + np.minimum(out, 0) * (qx <= 0)


# ------------------------------------------------------------------ hand rig from a character GLB
FINGERS = ['Index', 'Middle', 'Ring', 'Pinky']


class HandRig:
    """rest skeleton of one hand (side 'Left'/'Right') + skin vertex clouds per hand bone (bone-local, dominant weight)"""

    def __init__(self, path, side='Left', cloud_n=160, seed=5):
        g = Glb(path); j = g.j
        self.side = side
        nodes = j['nodes']
        par = {}
        for i, n in enumerate(nodes):
            for c in n.get('children', []): par[c] = i
        self.names = {i: n.get('name') for i, n in enumerate(nodes)}
        idx = {n: i for i, n in self.names.items()}
        self.loc = {i: node_local(n) for i, n in enumerate(nodes)}
        skin = j['skins'][0]; joints = skin['joints']

        def glob(i):
            T = self.loc[i]
            while i in par:
                i = par[i]; T = self.loc[i] @ T
            return T
        # global rest relative to the skeleton root's parent chain (armature space); Godot's skeleton space is the same up to
        # the armature node, which is identity-scaled here (checked)
        self.bones = [side + 'Hand'] + [side + 'Hand' + f + str(k) for f in FINGERS + ['Thumb'] for k in (1, 2, 3)]
        self.rest_local = {}; self.rest_global = {}
        for b in self.bones + [side + 'ForeArm', side + 'Arm']:
            i = idx[b]; self.rest_local[b] = self.loc[i]; self.rest_global[b] = glob(i)
        self.parent = {b: self.names[par[idx[b]]] for b in self.bones}
        # skin clouds
        ibm = g.acc(skin['inverseBindMatrices']).reshape(-1, 4, 4).transpose(0, 2, 1)
        jidx = {self.names[jn]: k for k, jn in enumerate(joints)}
        rng = np.random.default_rng(seed)
        clouds = {b: [] for b in self.bones}
        # mesh node global (skinned verts are in bind space already; IBM maps to joint local)
        for m in j['meshes']:
            for p in m['primitives']:
                P = g.acc(p['attributes']['POSITION']).astype(float)
                J = g.acc(p['attributes']['JOINTS_0']).astype(int); W = g.acc(p['attributes']['WEIGHTS_0']).astype(float)
                dom = J[np.arange(len(J)), W.argmax(1)]; wmax = W.max(1)
                for b in self.bones:
                    k = jidx[b]; sel = np.where((dom == k) & (wmax >= 0.5))[0]
                    if len(sel) == 0: continue
                    Q = np.c_[P[sel], np.ones(len(sel))] @ ibm[k].T
                    clouds[b].append(Q[:, :3])
        self.cloud_all = {b: (np.concatenate(v) if v else np.zeros((0, 3))) for b, v in clouds.items()}
        self.cloud = {}
        for b, Q in self.cloud_all.items():
            if len(Q) > cloud_n: Q = Q[rng.choice(len(Q), cloud_n, replace=False)]
            self.cloud[b] = Q
        # palm frame in rest (same construction as hero.gd _hand_rest): d = wrist->Middle1, n palm normal, a across
        w = self.rest_global[side + 'Hand'][:3, 3]
        i1 = self.rest_global[side + 'HandIndex1'][:3, 3]; m1 = self.rest_global[side + 'HandMiddle1'][:3, 3]; p1 = self.rest_global[side + 'HandPinky1'][:3, 3]
        d = (m1 - w); d /= np.linalg.norm(d); a = i1 - p1
        n = np.cross(a, d) if side == 'Right' else np.cross(d, a); n /= np.linalg.norm(n)
        self.d = d; self.n = n; self.kw = np.cross(d, n) / np.linalg.norm(np.cross(d, n))
        # per finger: tip length / radius of each segment from its cloud (axis = this joint -> next joint; last: cloud extent)
        self.seg = {}
        for f in FINGERS + ['Thumb']:
            for k in (1, 2, 3):
                b = side + 'Hand' + f + str(k); Q = self.cloud_all[b]
                Rg = self.rest_global[b][:3, :3]
                if k < 3:
                    nxt = side + 'Hand' + f + str(k + 1)
                    ax = np.linalg.inv(self.rest_global[b]) @ np.r_[self.rest_global[nxt][:3, 3], 1]
                    L = np.linalg.norm(ax[:3]); u = ax[:3] / L
                else:
                    prv = side + 'Hand' + f + str(k - 1)
                    u = Rg.T @ (self.rest_global[b][:3, 3] - self.rest_global[prv][:3, 3]); u /= np.linalg.norm(u)
                    L = float(np.max(Q @ u)) if len(Q) else 0.02
                t = Q @ u; perp = Q - np.outer(t, u)
                sel = (t > 0.2 * L) & (t < 0.8 * L)
                r = float(np.median(np.linalg.norm(perp[sel], axis=1))) if sel.sum() > 5 else 0.008
                self.seg[b] = {'u': u, 'L': L, 'r': r}


# ------------------------------------------------------------------ skinned hand (LBS) for mesh-true fingertip solving
class SkinHand:
    """Hand-chain bones + every skin vertex mostly weighted to them (LBS, bind space), mesh fingertip anchors.
    The rigs' finger bone chains do not line up with the mesh fingers (auto-rig: chains short and between the fingers, weights
    blended across neighbouring chains), so contacts are solved on the skinned MESH, not on bone tips."""

    def __init__(self, path, side='Left', min_w=0.97, tips=None, tip_hints=None):
        g = Glb(path); j = g.j; self.side = side
        nodes = j['nodes']; par = {}
        for i, n in enumerate(nodes):
            for c in n.get('children', []): par[c] = i
        nm = {i: n.get('name') for i, n in enumerate(nodes)}; idx = {v: k for k, v in nm.items()}
        skin = j['skins'][0]; jn = [nm[k] for k in skin['joints']]
        ibm = g.acc(skin['inverseBindMatrices']).reshape(-1, 4, 4).transpose(0, 2, 1)
        self.chain = [side + 'Hand'] + [side + 'Hand' + f + str(k) for f in FINGERS + ['Thumb'] for k in (1, 2, 3)]
        self.parent = {b: nm[par[idx[b]]] for b in self.chain}
        self.rest_q = {b: np.array(nodes[idx[b]].get('rotation', [0, 0, 0, 1]), float) for b in self.chain}
        self.rest_t = {b: np.array(nodes[idx[b]].get('translation', [0, 0, 0]), float) for b in self.chain}
        self.ibm = {b: ibm[jn.index(b)] for b in self.chain}
        self.bind = {b: np.linalg.inv(self.ibm[b]) for b in self.chain}
        for b in [side + 'ForeArm', side + 'Arm']:
            self.bind[b] = np.linalg.inv(ibm[jn.index(b)])
        self.l_upper = float(np.linalg.norm(self.bind[side + 'ForeArm'][:3, 3] - self.bind[side + 'Arm'][:3, 3]))
        self.l_fore = float(np.linalg.norm(self.bind[side + 'Hand'][:3, 3] - self.bind[side + 'ForeArm'][:3, 3]))
        Ps, Ws, Ts = [], [], []; off = 0
        cidx = np.array([jn.index(b) for b in self.chain])
        for m in j['meshes'][:1]:
            for p in m['primitives']:
                P = g.acc(p['attributes']['POSITION']).astype(float); J = g.acc(p['attributes']['JOINTS_0']).astype(int)
                W = g.acc(p['attributes']['WEIGHTS_0']).astype(float); I = g.acc(p['indices']).astype(int).reshape(-1, 3)
                Wc = np.zeros((len(P), len(self.chain)))
                for k, ci in enumerate(cidx): Wc[:, k] = (W * (J == ci)).sum(1)
                tot = Wc.sum(1); sel = tot >= min_w
                mp = -np.ones(len(P), int); mp[sel] = np.arange(sel.sum()) + off
                T = I[sel[I].all(1)]
                Ps.append(P[sel]); Ws.append(Wc[sel] / tot[sel, None]); Ts.append(mp[T]); off += sel.sum()
        self.V = np.concatenate(Ps); self.W = np.concatenate(Ws); self.T = np.concatenate(Ts)
        e = np.r_[self.T[:, [0, 1]], self.T[:, [1, 2]], self.T[:, [0, 2]]]; e.sort(1); self.E = np.unique(e, axis=0)
        self.E_len = np.linalg.norm(self.V[self.E[:, 0]] - self.V[self.E[:, 1]], axis=1)
        # palm frame (bind): d wrist->Middle1, a pinky->index across, n = palm normal (hero.gd convention)
        w = self.bind[side + 'Hand'][:3, 3]; m1 = self.bind[side + 'HandMiddle1'][:3, 3]
        i1 = self.bind[side + 'HandIndex1'][:3, 3]; p1 = self.bind[side + 'HandPinky1'][:3, 3]
        d = (m1 - w) / np.linalg.norm(m1 - w); a = i1 - p1
        n = np.cross(a, d) if side == 'Right' else np.cross(d, a); n /= np.linalg.norm(n)
        self.w0 = w; self.d = d; self.n = n; self.kw = np.cross(d, n) / np.linalg.norm(np.cross(d, n))
        aa = i1 - p1; aa -= d * (aa @ d); self.a = aa / np.linalg.norm(aa)
        self.dom = self.W.argmax(1)
        self.tips = tips or self.detect_tips()
        # hints (hands.json): {finger: [a, d]} palm-plane position of a tip the detector missed or mislabelled
        C = self.palm_coords(self.V)
        for f, (ha, hd) in (tip_hints or {}).items():
            s_ = np.where((np.abs(C[:, 0] - ha) < 0.005) & (np.abs(C[:, 1] - hd) < 0.02))[0]
            if f == 'Thumb': s_ = s_[np.argsort(-np.linalg.norm(self.V[s_] - self.bind[side + 'HandThumb1'][:3, 3], axis=1))]
            else: s_ = s_[np.argsort(-C[s_, 1])]
            self.tips[f] = int(s_[0])

    def palm_coords(self, P):
        P = np.atleast_2d(P) - self.w0
        return np.stack([P @ self.a, P @ self.d, P @ self.n], 1)

    def detect_tips(self):
        """mesh fingertip anchors (vertex index of the extreme tip): 4 fingers = peaks of the far envelope of the palm-plane
        projection (index = toward the thumb), thumb = farthest vertex from Thumb1 on the thumb side. Check with fret_solve --plot."""
        C = self.palm_coords(self.V)
        knu = np.mean([self.palm_coords(self.bind[self.side + 'Hand' + f + '1'][:3, 3])[0, 1] for f in FINGERS])
        a_th = self.palm_coords(self.bind[self.side + 'HandThumb1'][:3, 3])[0, 0]
        fin = C[:, 1] > knu
        bins = np.arange(C[:, 0].min(), C[:, 0].max() + 0.002, 0.002)
        env = np.full(len(bins), -1.0); arg = np.full(len(bins), -1)
        for i, b0 in enumerate(bins):
            s = np.where(fin & (C[:, 0] >= b0) & (C[:, 0] < b0 + 0.002))[0]
            if len(s): k = s[C[s, 1].argmax()]; env[i] = C[k, 1]; arg[i] = k
        peaks = []
        for i in np.argsort(-env):
            if env[i] < knu + 0.015: break
            if all(abs(bins[i] - bins[p]) > 0.014 for p in peaks):
                lo = env[max(0, i - 4):i + 5]
                if env[i] >= lo.max() - 1e-9: peaks.append(i)
            if len(peaks) == 6: break
        cand = sorted(peaks, key=lambda i: -bins[i])        # thumb / index side first
        self.tip_peaks = [(round(float(bins[i]), 3), round(float(env[i]), 3)) for i in cand]
        # the thumb tip shows up as the outermost peak on the index side, clearly lower (shorter) than the index finger's
        if len(cand) >= 2 and env[cand[0]] < env[cand[1]] - 0.02:
            th = int(arg[cand[0]]); cand = cand[1:5]
        else:
            t1 = self.bind[self.side + 'HandThumb1'][:3, 3]; s = np.where(C[:, 0] > a_th - 0.01)[0]
            th = int(s[np.linalg.norm(self.V[s] - t1, axis=1).argmax()]); cand = cand[:4]
        return {f: int(arg[i]) for f, i in zip(FINGERS, cand)} | {'Thumb': th}
