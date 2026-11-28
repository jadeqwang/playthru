"""cast stage 2 (Blender headless): build a Mixamo-named armature from rough landmarks (character config), refine joints to mesh
cross-section centres, fingers from hand PCA, heat-weight on a voxel-remesh proxy (scaled up: heat fails at metre scale), transfer to the
textured mesh, clean (side lock, arm connected-component region, optional armpit split, spring regions, Laplacian smoothing, top-4),
cut faces that bridge arm and body (fused scan contact) and optionally fill the holes (fill_cuts.py), add prop geometry, optional
alternate hair variants (hair_variants.py), export glb.

usage: blender -b --python rig.py -- character.json
Config schema: cast/character.schema.json (paths relative to the config file). Input: cfg prep_blend (from prep.py), object 'body'.
Blender coords: Z up, character faces -Y, character LEFT = +X (glTF export => Y up, faces +Z, left +X).
Outputs: cfg out (glb), cfg out_blend, <out_blend>_log.json (joints, bones, per-step counts).
"""
import bpy, bmesh, sys, os, json, math, mathutils, numpy as np
from mathutils import Vector as V3
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from charcfg import load as load_cfg, safe_eval

cfg = load_cfg(sys.argv[sys.argv.index('--') + 1])
os.makedirs(cfg['work_dir'], exist_ok=True); os.makedirs(os.path.dirname(cfg['out']), exist_ok=True)
bpy.ops.wm.open_mainfile(filepath=cfg['prep_blend'])
body = bpy.data.objects['body']
me = body.data
P = np.array([v.co[:] for v in me.vertices])
NV = len(P)
log = {}

# ---------------- vertex colours from texture (for region rules) ----------------
def vertex_rgb(obj):
    m = obj.data
    img = None
    for mat in m.materials:
        if mat and mat.use_nodes:
            for n in mat.node_tree.nodes:
                if n.type == 'TEX_IMAGE' and n.image: img = n.image
    uv = m.uv_layers.active.data
    vuv = np.zeros((len(m.vertices), 2))
    li = np.zeros(len(m.loops), int); m.loops.foreach_get('vertex_index', li)
    luv = np.zeros(len(m.loops) * 2); uv.foreach_get('uv', luv); luv = luv.reshape(-1, 2)
    vuv[li] = luv
    W, H = img.size
    px = np.zeros(W * H * 4, np.float32); img.pixels.foreach_get(px); px = px.reshape(H, W, 4)
    xi = np.clip((vuv[:, 0] % 1) * W, 0, W - 1).astype(int); yi = np.clip((vuv[:, 1] % 1) * H, 0, H - 1).astype(int)
    return (px[yi, xi, :3] * 255).astype(np.float32), img

def swap_texture(path):
    new = bpy.data.images.load(path); new.pack()
    for mat in bpy.data.materials:
        if mat.use_nodes:
            for n in mat.node_tree.nodes:
                if n.type == 'TEX_IMAGE' and n.image and n.image != new: n.image = new
if cfg.get('texture'): swap_texture(cfg['texture'])
RGB, IMG = vertex_rgb(body)
LUM = RGB.mean(1)

# ---------------- optional: delete vertices (e.g. a scanned accessory that is rebuilt as prop geometry) ----------------
def evalmask(expr, Pp, rgb):
    x, y, z = Pp[:, 0], Pp[:, 1], Pp[:, 2]; r, g, b = rgb[:, 0], rgb[:, 1], rgb[:, 2]; lum = rgb.mean(1)
    return safe_eval(expr, dict(x=x, y=y, z=z, r=r, g=g, b=b, lum=lum))

PROXY_SRC = body.copy(); PROXY_SRC.data = body.data.copy()   # proxy built from the closed mesh (before deletions)
if cfg.get('delete'):
    dm = evalmask(cfg['delete'], P, RGB)
    bm = bmesh.new(); bm.from_mesh(me); bm.verts.ensure_lookup_table()
    bmesh.ops.delete(bm, geom=[bm.verts[i] for i in np.where(dm)[0]], context='VERTS')
    # drop tiny loose islands left behind
    bm.to_mesh(me); bm.free()
    bpy.context.view_layer.objects.active = body; body.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT'); bpy.ops.mesh.select_all(action='DESELECT')
    bpy.ops.object.mode_set(mode='OBJECT')
    print('deleted', dm.sum())
    P = np.array([v.co[:] for v in me.vertices]); NV = len(P); RGB, IMG = vertex_rgb(body); LUM = RGB.mean(1)

# ---------------- landmarks ----------------
L = cfg['lm']  # rough positions, LEFT side (+X); right side mirrored
def slice_centre(p, t, r, thick=0.012, side=None, keep_y=None):
    p = np.array(p, float); t = np.array(t, float); t /= np.linalg.norm(t)
    d = P - p; ax = d @ t; perp = d - np.outer(ax, t)
    m = (np.abs(ax) < thick) & (np.linalg.norm(perp, axis=1) < r)
    if side is not None: m &= (P[:, 0] * side > 0)
    if m.sum() < 8: return p, 0
    Q = P[m]; c = 0.5 * (Q.min(0) + Q.max(0))
    c = c - t * ((c - p) @ t)   # stay on the slice plane
    return c, m.sum()

J = {}
def _ny():
    m = (np.abs(P[:, 0]) < 0.03) & (np.abs(P[:, 2] - cfg['lm']['clav_z']) < 0.03)
    return 0.5 * (P[m, 1].min() + P[m, 1].max()) if m.sum() > 5 else 0.0
J['_neck_y'] = np.array(_ny())
def ymid(p, r=0.03):
    m = (np.abs(P[:, 0] - p[0]) < r) & (np.abs(P[:, 2] - p[2]) < r)
    if m.sum() < 5: return p[1]
    return 0.5 * (P[m, 1].min() + P[m, 1].max())
def put(n, v): J[n] = np.array(v, float)
H = cfg['height']
for s, sg in (('Left', 1), ('Right', -1)):
    def mir(v): return np.array([v[0] * sg, v[1], v[2]], float)
    sh, el, wr, tip = mir(L['arm']), mir(L['elbow']), mir(L['wrist']), mir(L['handtip'])
    for q in (sh, el, wr, tip): q[1] = ymid(q, 0.025)
    # refine arm joints: slice perpendicular to limb
    el, _ = slice_centre(el, wr - sh, cfg.get('r_arm', 0.07), side=sg)
    wr, _ = slice_centre(wr, wr - el, cfg.get('r_wrist', 0.05), side=sg)
    put(s + 'Arm', sh); put(s + 'ForeArm', el); put(s + 'Hand', wr); put(s + '_handtip', tip)
    # legs
    hp, kn, an = mir(L['upleg']), mir(L['knee']), mir(L['ankle'])
    for q in (kn, an): q[1] = ymid(q, 0.03)
    kn, _ = slice_centre(kn, (0, 0, 1), cfg.get('r_knee', 0.09), side=sg)
    an2, _ = slice_centre(an, (0, 0, 1), cfg.get('r_ankle', 0.08), side=sg)
    hp[1] = kn[1] * 0.5 + hp[1] * 0.5 if L.get('upleg_y') is None else L['upleg_y']
    put(s + 'UpLeg', hp); put(s + 'Leg', kn)
    # foot: verts on this side below ankle height
    fm = (P[:, 2] < an[2] * 0.9) & (P[:, 0] * sg > 0.02)
    F = P[fm]
    toe_y, heel_y = F[:, 1].min(), F[:, 1].max()
    an2[1] = heel_y + 0.3 * (toe_y - heel_y) if 'ankle_frac' not in cfg else heel_y + cfg['ankle_frac'] * (toe_y - heel_y)
    an2[2] = an[2]
    put(s + 'Foot', an2)
    fx = np.median(F[F[:, 1] < toe_y + 0.06][:, 0])
    put(s + 'ToeBase', [fx, heel_y + 0.72 * (toe_y - heel_y), max(0.02, an[2] * 0.3)])
    put(s + 'Toe_End', [fx, toe_y, max(0.015, an[2] * 0.25)])
    put(s + 'Shoulder', [sg * L['clav_x'], J['_neck_y'] if '_neck_y' in J else 0.0, L['clav_z']])
# spine: refine y to torso slice centre
for n in ('Hips', 'Spine', 'Spine1', 'Spine2', 'Neck', 'Head'):
    p = np.array([0, 0, L['spine'][n]], float)
    c, k = slice_centre(p, (0, 0, 1), cfg.get('r_torso', 0.12) if n not in ('Neck', 'Head') else 0.06)
    p[1] = c[1] + L.get('spine_dy', {}).get(n, 0.0)
    put(n, p)
put('HeadTop_End', [0, J['Head'][1], L['spine']['HeadTop_End']])
for s, sg in (('Left', 1), ('Right', -1)):
    J[s + 'UpLeg'][2] = min(J[s + 'UpLeg'][2], J['Hips'][2] - 0.01)

# ---------------- fingers ----------------
FING = ['Thumb', 'Index', 'Middle', 'Ring', 'Pinky']
for s, sg in (('Left', 1), ('Right', -1)):
    wr, tip = J[s + 'Hand'], J[s + '_handtip']
    a = tip - wr; Lh = np.linalg.norm(a); a /= Lh
    hm = ((P - wr) @ a > 0.0) & (np.linalg.norm(P - wr, axis=1) < Lh * 1.15) & (P[:, 0] * sg > 0)
    _d = P - wr; _perp = np.linalg.norm(_d - np.outer(_d @ a, a), axis=1)
    hm &= _perp < cfg.get('hand_perp', 0.055)
    if cfg.get('not_arm'): hm &= ~evalmask(cfg['not_arm'], P, RGB)
    Q = P[hm]; Qc = Q - Q.mean(0)
    w_, v_ = np.linalg.eigh(Qc.T @ Qc); nrm = v_[:, 0]          # smallest variance = palm normal
    nrm -= a * (nrm @ a); nrm /= np.linalg.norm(nrm)
    if nrm @ np.array([-sg, 0, 0]) < 0: nrm = -nrm               # palm faces the body
    acr = np.cross(a, nrm); acr /= np.linalg.norm(acr)
    if acr @ np.array([0, -1, 0]) < 0: acr = -acr                # thumb side = front (-Y)
    kn = wr + a * 0.45 * Lh
    ks = Q[np.abs((Q - kn) @ a) < 0.01]
    Wd = (np.ptp((ks - kn) @ acr) if len(ks) > 5 else 0.08 * Lh / 0.19) * 0.85
    # recentre knuckle line on the slice (thickness centre)
    if len(ks) > 5:
        kn = kn + acr * (0.5 * (((ks - kn) @ acr).max() + ((ks - kn) @ acr).min())) + nrm * (0.5 * (((ks - kn) @ nrm).max() + ((ks - kn) @ nrm).min()))
    tipc = cfg.get('finger_curl', 0.25)
    for i, (fn, off, ln) in enumerate([('Index', 0.36, 0.50), ('Middle', 0.12, 0.55), ('Ring', -0.12, 0.52), ('Pinky', -0.36, 0.42)]):
        base = kn + acr * off * Wd
        d = a * math.cos(tipc) + nrm * math.sin(tipc) * 0.5; d /= np.linalg.norm(d)
        d = d + acr * off * 0.15; d /= np.linalg.norm(d)
        fl = ln * Lh
        put(f'{s}Hand{fn}1', base); put(f'{s}Hand{fn}2', base + d * fl * 0.45); put(f'{s}Hand{fn}3', base + d * fl * 0.75)
        put(f'{s}Hand{fn}4', base + d * fl)
    tb = wr + a * 0.12 * Lh + acr * 0.30 * Wd + nrm * 0.15 * Wd
    td = a * 0.55 + acr * 0.65 + nrm * 0.35; td /= np.linalg.norm(td)
    tl = 0.50 * Lh
    put(f'{s}HandThumb1', tb); put(f'{s}HandThumb2', tb + td * tl * 0.40); put(f'{s}HandThumb3', tb + td * tl * 0.70); put(f'{s}HandThumb4', tb + td * tl)
    log[s + '_hand'] = dict(len=float(Lh), width=float(Wd), n_verts=int(hm.sum()))

# ---------------- armature ----------------
arm_d = bpy.data.armatures.new('Armature'); arm = bpy.data.objects.new('Armature', arm_d)
bpy.context.scene.collection.objects.link(arm)
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode='EDIT')
EB = arm_d.edit_bones
def bone(n, head, tail, parent=None, conn=False, deform=True):
    b = EB.new(n); b.head = V3(head); b.tail = V3(tail)
    if (b.tail - b.head).length < 1e-4: b.tail = b.head + V3((0, 0, 0.02))
    if parent: b.parent = EB[parent]; b.use_connect = conn
    b.use_deform = deform
    return b
bone('Hips', J['Hips'], J['Spine'])
bone('Spine', J['Spine'], J['Spine1'], 'Hips')
bone('Spine1', J['Spine1'], J['Spine2'], 'Spine')
bone('Spine2', J['Spine2'], J['Neck'], 'Spine1')
bone('Neck', J['Neck'], J['Head'], 'Spine2')
bone('Head', J['Head'], J['HeadTop_End'], 'Neck')
bone('HeadTop_End', J['HeadTop_End'], J['HeadTop_End'] + [0, 0, 0.05], 'Head', deform=False)
for s in ('Left', 'Right'):
    bone(s + 'Shoulder', J[s + 'Shoulder'], J[s + 'Arm'], 'Spine2')
    bone(s + 'Arm', J[s + 'Arm'], J[s + 'ForeArm'], s + 'Shoulder')
    bone(s + 'ForeArm', J[s + 'ForeArm'], J[s + 'Hand'], s + 'Arm')
    bone(s + 'Hand', J[s + 'Hand'], J[s + 'HandMiddle1'], s + 'ForeArm')
    for f in FING:
        for i in (1, 2, 3):
            bone(f'{s}Hand{f}{i}', J[f'{s}Hand{f}{i}'], J[f'{s}Hand{f}{i+1}'], s + 'Hand' if i == 1 else f'{s}Hand{f}{i-1}')
    bone(s + 'UpLeg', J[s + 'UpLeg'], J[s + 'Leg'], 'Hips')
    bone(s + 'Leg', J[s + 'Leg'], J[s + 'Foot'], s + 'UpLeg')
    bone(s + 'Foot', J[s + 'Foot'], J[s + 'ToeBase'], s + 'Leg')
    bone(s + 'ToeBase', J[s + 'ToeBase'], J[s + 'Toe_End'], s + 'Foot')
    bone(s + 'Toe_End', J[s + 'Toe_End'], J[s + 'Toe_End'] + [0, -0.03, 0], s + 'ToeBase', deform=False)
# spring chains: list of {names:[...], pts:[[x,y,z],...] (len names+1), parent}
for ch in cfg.get('springs', []):
    for i, n in enumerate(ch['names']):
        bone(n, ch['pts'][i], ch['pts'][i + 1], ch['parent'] if i == 0 else ch['names'][i - 1], conn=i > 0)
# rolls: recalc with global axes for a consistent rest frame
bpy.ops.armature.select_all(action='SELECT')
bpy.ops.armature.calculate_roll(type='GLOBAL_NEG_Y')
bpy.ops.object.mode_set(mode='OBJECT')
spring_names = [n for ch in cfg.get('springs', []) for n in ch['names']]

# ---------------- heat weights on proxy ----------------
prox = PROXY_SRC; prox.name = 'proxy'
bpy.context.scene.collection.objects.link(prox)
for o in bpy.context.scene.objects: o.select_set(False)
bpy.context.view_layer.objects.active = prox; prox.select_set(True)
rm = prox.modifiers.new('rm', 'REMESH'); rm.mode = 'VOXEL'; rm.voxel_size = cfg.get('voxel', 0.006)
bpy.ops.object.modifier_apply(modifier='rm')
nf = len(prox.data.polygons)
if nf > cfg['proxy_faces']:
    dc = prox.modifiers.new('dc', 'DECIMATE'); dc.ratio = cfg['proxy_faces'] / nf; bpy.ops.object.modifier_apply(modifier='dc')
print('proxy faces', len(prox.data.polygons))
# springs + end bones excluded from heat
for b in arm_d.bones:
    if b.name in spring_names: b.use_deform = False
HS = cfg.get('heat_scale', 20.0)   # heat weighting is unreliable at metre scale -> do it scaled up
prox.scale = (HS,) * 3; arm.scale = (HS,) * 3
bpy.context.view_layer.update()
prox.select_set(True); arm.select_set(True); bpy.context.view_layer.objects.active = arm
bpy.ops.object.parent_set(type='ARMATURE_AUTO')
prox.parent = None; prox.matrix_world = mathutils.Matrix.Identity(4); arm.scale = (1, 1, 1)
bpy.context.view_layer.update()
for b in arm_d.bones:
    if b.name in spring_names: b.use_deform = True
empty_groups = [g.name for g in prox.vertex_groups if not any(g.index in [x.group for x in v.groups] for v in prox.data.vertices[:1])]
# transfer to body
for o in bpy.context.scene.objects: o.select_set(False)
body.vertex_groups.clear()
for g in prox.vertex_groups: body.vertex_groups.new(name=g.name)
dt = body.modifiers.new('dt', 'DATA_TRANSFER'); dt.object = prox; dt.use_vert_data = True
dt.data_types_verts = {'VGROUP_WEIGHTS'}; dt.vert_mapping = 'POLYINTERP_NEAREST'
dt.layers_vgroup_select_src = 'ALL'; dt.layers_vgroup_select_dst = 'NAME'
bpy.context.view_layer.objects.active = body; body.select_set(True)
bpy.ops.object.modifier_apply(modifier='dt')
bpy.data.objects.remove(prox)

# ---------------- weights to numpy ----------------
bones = [b.name for b in arm_d.bones if b.use_deform]
for n in bones:
    if n not in body.vertex_groups: body.vertex_groups.new(name=n)
gi = {g.name: g.index for g in body.vertex_groups}
Wt = np.zeros((NV, len(bones)), np.float32); bi = {n: i for i, n in enumerate(bones)}
inv = {g.index: g.name for g in body.vertex_groups}
for v in body.data.vertices:
    for g in v.groups:
        n = inv[g.group]
        if n in bi: Wt[v.index, bi[n]] = g.weight
print('verts with no weight', int((Wt.sum(1) < 1e-4).sum()))

def cols(pred): return [bi[n] for n in bones if pred(n)]
armL = cols(lambda n: n.startswith('Left') and any(k in n for k in ('Arm', 'Hand')) )   # LeftArm, LeftForeArm, LeftHand*
armR = cols(lambda n: n.startswith('Right') and any(k in n for k in ('Arm', 'Hand')))
legL = cols(lambda n: n.startswith('Left') and any(k in n for k in ('Leg', 'Foot', 'Toe')))
legR = cols(lambda n: n.startswith('Right') and any(k in n for k in ('Leg', 'Foot', 'Toe')))
allL = cols(lambda n: n.startswith('Left')); allR = cols(lambda n: n.startswith('Right'))
x, y, z = P[:, 0], P[:, 1], P[:, 2]
ALLOW = np.ones_like(Wt, bool)
class _A:
    def __setitem__(self, k, v): ALLOW[k] = False
# 1) side lock
m = x > cfg.get('side_band', 0.02); ALLOW[np.ix_(m, allR)] = False
m = x < -cfg.get('side_band', 0.02); ALLOW[np.ix_(m, allL)] = False
# 2) arm region: vertices beyond the armpit plane get arm weights; others lose them (below shoulder level)
def seg_dist(Pp, a, b):
    ab = b - a; t = np.clip(((Pp - a) @ ab) / (ab @ ab), 0, 1); return np.linalg.norm(Pp - (a + np.outer(t, ab)), axis=1)
for s, sg, ac, lc in (('Left', 1, armL, legL), ('Right', -1, armR, legR)):
    da = np.minimum.reduce([seg_dist(P, J[s + 'Arm'], J[s + 'ForeArm']), seg_dist(P, J[s + 'ForeArm'], J[s + 'Hand']),
                            seg_dist(P, J[s + 'Hand'], J[s + '_handtip'])])
    db = np.minimum.reduce([seg_dist(P, J['Hips'], J['Neck']), seg_dist(P, J[s + 'UpLeg'], J[s + 'Leg']), seg_dist(P, J[s + 'Leg'], J[s + 'Foot'])])
    isarm = (da * cfg.get('arm_bias', 1.0) < db) & (x * sg > 0)
    # arm = connected component (mesh edges) of the hand seed inside {below a cut plane across the upper arm, near the arm chain,
    # not excluded by colour}; vertices above the cut keep heat weights (shoulder blend)
    chain = [J[s + 'Arm'], J[s + 'ForeArm'], J[s + 'Hand'], J[s + '_handtip']]
    ax_ = chain[1] - chain[0]; ax_ /= np.linalg.norm(ax_)
    p0 = chain[0] + ax_ * cfg.get('cut_d', 0.09)
    dch = np.minimum.reduce([seg_dist(P, chain[i], chain[i + 1]) for i in range(3)])
    C = ((P - p0) @ ax_ > 0) & (x * sg > 0) & (dch < cfg.get('arm_r_max', 0.09))
    if cfg.get('not_arm'): C &= ~evalmask(cfg['not_arm'], P, RGB)
    # voxel connectivity (bridges separate shells that touch; a background gap > ~vox separates)
    if 'SAMP' not in globals():
        FV = np.array([pl.vertices[:3] for pl in me.polygons])
        bc = np.array([(a_, b_, 1 - a_ - b_) for a_ in np.linspace(0, 1, 5) for b_ in np.linspace(0, 1, 5) if a_ + b_ <= 1.0001])
        SAMP = np.einsum('kj,fjd->fkd', bc, P[FV]).reshape(-1, 3)
    vx = cfg.get('comp_vox', 0.004)
    fsel = C[FV].any(1)
    ng = cfg.get('samp_n', 12)
    bc2 = np.array([(a_, b_, 1 - a_ - b_) for a_ in np.linspace(0, 1, ng) for b_ in np.linspace(0, 1, ng) if a_ + b_ <= 1.0001])
    SA = np.einsum('kj,fjd->fkd', bc2, P[FV[fsel]]).reshape(-1, 3)
    sd = np.minimum.reduce([seg_dist(SA, chain[i], chain[i + 1]) for i in range(3)])
    SC = ((SA - p0) @ ax_ > 0) & (SA[:, 0] * sg > 0) & (sd < cfg.get('arm_r_max', 0.09))
    SAMP_ = SA
    if cfg.get('not_arm'):
        # colour of samples = colour of nearest vertex of their face: approximate by excluding samples near excluded vertices later
        pass
    Pc = P[C]; lo = np.minimum(SAMP_[SC].min(0), Pc.min(0)) - 2 * vx
    gi_ = lambda Q: np.floor((Q - lo) / vx).astype(int)
    S = gi_(SAMP_[SC]); Vc = gi_(Pc); dims = np.maximum(S.max(0), Vc.max(0)) + 2
    occ = np.zeros(dims, bool); occ[S[:, 0], S[:, 1], S[:, 2]] = True; occ[Vc[:, 0], Vc[:, 1], Vc[:, 2]] = True
    if cfg.get('not_arm'):
        nb = ~C & evalmask(cfg['not_arm'], P, RGB) & (x * sg > 0)
        Vn = gi_(P[nb]); ok = ((Vn >= 0) & (Vn < dims)).all(1); Vn = Vn[ok]
        occ[Vn[:, 0], Vn[:, 1], Vn[:, 2]] = False
    cand = np.where(C)[0]
    seed = cand[np.argmin(np.linalg.norm(P[cand] - (chain[2] * 0.5 + chain[3] * 0.5), axis=1))]
    fill = np.zeros_like(occ); sv = gi_(P[seed]); fill[tuple(sv)] = True
    for it in range(2000):
        g = fill.copy()
        g[1:] |= fill[:-1]; g[:-1] |= fill[1:]; g[:, 1:] |= fill[:, :-1]; g[:, :-1] |= fill[:, 1:]; g[:, :, 1:] |= fill[:, :, :-1]; g[:, :, :-1] |= fill[:, :, 1:]
        g &= occ
        if g.sum() == fill.sum(): break
        fill = g
    comp = np.zeros(NV, bool); comp[cand] = fill[Vc[:, 0], Vc[:, 1], Vc[:, 2]]
    comp |= C & (seg_dist(P, chain[2], chain[3]) < cfg.get('hand_r', 0.05)) & (x * sg > 0)
    # fused torso/arm contact: torso-side surface (normal pointing out toward the arm, inside the arm axis) is not arm
    NRM = np.array([v.normal[:] for v in me.vertices])
    best = np.full(NV, 1e9); cpx = np.zeros(NV)
    for a0, a1 in zip(chain[:-1], chain[1:]):
        ab = a1 - a0; t = np.clip(((P - a0) @ ab) / (ab @ ab), 0, 1); q = a0 + np.outer(t, ab); d = np.linalg.norm(P - q, axis=1)
        m_ = d < best; best[m_] = d[m_]; cpx[m_] = q[m_, 0]
    torsoish = (x * sg < np.abs(cpx) - cfg.get('arm_r_in', 0.03)) & (NRM[:, 0] * sg > cfg.get('torso_nx', 0.2)) & (z > chain[1][2] + cfg.get('torsoish_dz', 0.02))
    zone = (z > chain[1][2] - 0.02) & (z < cfg['lm']['armpit_z'] + 0.03)
    if cfg.get('sep_mode', 'plane') == 'plane':
        comp &= ~(zone & (x * sg < np.abs(cpx) - cfg.get('arm_r_up', 0.042)))
    else:
        comp &= ~(torsoish & (best > cfg.get('arm_r_in', 0.03)))
    log[s + '_armcomp'] = dict(size=int(comp.sum()), cand=int(C.sum()), maxdist=float(dch[comp].max()), torso_leak=int((comp & (x * sg < cfg.get('torso_x', 0.18)) & (z < cfg['lm']['armpit_z'] - 0.03)).sum()))
    above = (P - p0) @ ax_ <= 0
    isarm = comp | (above & isarm & (x * sg > cfg['lm']['clav_x'] + 0.05))
    if cfg.get('not_arm'): isarm &= ~evalmask(cfg['not_arm'], P, RGB)
    if cfg.get('force_arm'): isarm |= evalmask(cfg['force_arm'], P, RGB) & (x * sg > 0)
    # cfg "armpit_split": a fused armpit (no inner-sleeve wall above the cut, arm and torso joined at a front and a back crease)
    # is split along the crease plane up to the armpit apex, so no face bridges sleeve and torso there
    WG = cfg.get('armpit_split')
    if WG:
        apex_z = cfg['lm']['armpit_z'] + WG.get('apex_dz', 0.02)
        band = ~((P - p0) @ ax_ > 0) & (z < apex_z) & (z > chain[1][2]) & (x * sg > 0) & (dch < cfg.get('arm_r_max', 0.09) + 0.03)
        plane_arm = x * sg >= np.abs(cpx) - WG.get('plane_in', cfg.get('arm_r_up', 0.042))
        isarm = np.where(band, plane_arm, isarm)
        if WG.get('med_x') is not None:   # no arm verts medial of the shoulder joint - med_x below the shoulder (strays on the back)
            isarm &= ~((x * sg < J[s + 'Arm'][0] * sg - WG['med_x']) & (z < J[s + 'Arm'][2]) & (z > chain[1][2] - 0.05))
        log[s + '_armpit_band'] = dict(verts=int(band.sum()), arm=int((band & plane_arm).sum()), apex_z=apex_z)
        # stray single verts (arm-classed on the back, torso-classed on the sleeve): majority of mesh neighbours, near the shoulder
        if 'EG' not in globals(): EG = np.zeros((len(me.edges), 2), int); me.edges.foreach_get('vertices', EG.ravel())
        nearz = (x * sg > 0) & (z < apex_z + 0.08) & (z > chain[1][2] - 0.05); nfl = 0
        for it in range(3):
            fa_ = isarm.astype(float); acc_ = np.zeros(NV); cnt_ = np.zeros(NV)
            np.add.at(acc_, EG[:, 0], fa_[EG[:, 1]]); np.add.at(acc_, EG[:, 1], fa_[EG[:, 0]]); np.add.at(cnt_, EG[:, 0], 1); np.add.at(cnt_, EG[:, 1], 1)
            fr = acc_ / np.maximum(cnt_, 1)
            flip = nearz & (cnt_ > 0) & ((isarm & (fr < 0.25)) | (~isarm & (fr > 0.75)))
            if not flip.any(): break
            isarm = isarm ^ flip; nfl += int(flip.sum())
        log[s + '_armpit_band']['flipped'] = nfl
    below = z < J[s + 'Arm'][2] - 0.05
    ALLOW[np.ix_(below & ~isarm, ac)] = False
    ALLOW[np.ix_(isarm, lc)] = False
    # arm verts below the armpit: no spine/hips weights except near the shoulder
    # arm bones never reach medially past the shoulder joint (keeps chest/jacket front on the spine)
    ALLOW[np.ix_(x * sg < J[s + 'Arm'][0] * sg - cfg.get('arm_med', 0.035), ac)] = False
    nonarm = [j for j in range(len(bones)) if j not in ac]
    far = ((P - J[s + 'Arm']) @ ax_ > cfg.get('cut_d', 0.13) + 0.03)
    ALLOW[np.ix_(isarm & far, nonarm)] = False
    sp = [bi[n] for n in ('Hips', 'Spine', 'Spine1')]
    ALLOW[np.ix_(isarm & (z < J[s + 'Arm'][2] - 0.12), sp)] = False
    log[s + '_armverts'] = int(isarm.sum())
    if WG: ISARM = (ISARM if 'ISARM' in globals() else {}); ISARM[s] = isarm.copy()
    # faces bridging arm and body below the cut (fused contact) are deleted after skinning (else they stretch into strands)
    if 'FV' not in globals(): FV = np.array([pl.vertices[:3] for pl in me.polygons])
    fa = isarm[FV]; fz = ((P[FV] - p0) @ ax_ > 0).all(1)
    if WG: fz |= (band[FV] | ((P[FV] - p0) @ ax_ > 0)).all(1)
    mixed = fa.any(1) & ~fa.all(1) & fz & (x[FV] * sg > 0).all(1)
    DELF = mixed if 'DELF' not in globals() else (DELF | mixed)
    log[s + '_bridge_faces'] = int(mixed.sum())
    if cfg['debug_npz']: np.savez(cfg['out_blend'][:-6] + f'_arm_{s}.npz', P=P, isarm=isarm, comp=comp, torsoish=torsoish, C=C, rgb=RGB)
if (cfg.get('armpit_split') or {}).get('upleg_zmax'):   # no thigh weights high on the back/chest (heat leak; tore strands on the upper back)
    ALLOW[np.ix_(z > cfg['armpit_split']['upleg_zmax'], [bi[n] for n in bones if 'UpLeg' in n or n.endswith(('Leg', 'Foot', 'ToeBase'))])] = False
Wt *= ALLOW
# 3) spring regions: {bone, mask expr, w expr}
for rg in cfg.get('regions', []):
    msk = evalmask(rg['mask'], P, RGB)
    w = np.clip(evalmask(rg.get('w', '1.0+0*x'), P, RGB), 0, 1) * msk
    k = bi[rg['bone']]
    Wt[:, :] *= (1 - w)[:, None]; Wt[:, k] += w; ALLOW[w > 0, k] = True
    log['region_' + rg['bone']] = int(msk.sum())
# 4) orphans: nearest bone by segment distance
heads = {n: (J.get(n), None) for n in bones}
orph = Wt.sum(1) < 1e-4
if orph.any():
    segs = []
    for b in arm_d.bones:
        if b.use_deform and b.name not in spring_names: segs.append((b.name, np.array(b.head_local), np.array(b.tail_local)))
    D = np.stack([seg_dist(P[orph], a, b) for _, a, b in segs], 1)
    D[~ALLOW[np.ix_(orph, [bi[n] for n, _, _ in segs])]] = 1e9
    nn = D.argmin(1); idx = np.where(orph)[0]
    for i, j in zip(idx, nn): Wt[i, bi[segs[j][0]]] = 1
    log['orphans'] = int(orph.sum())
# 5) smooth over mesh edges (few Laplacian passes), then keep top-4, normalise
E = np.zeros((len(me.edges), 2), int); me.edges.foreach_get('vertices', E.ravel())
lock = np.zeros(NV, bool)
for rg in cfg.get('regions', []):
    if rg.get('rigid'): lock |= evalmask(rg['mask'], P, RGB)
for it in range(cfg.get('smooth', 3)):
    acc = np.zeros_like(Wt); cnt = np.zeros(NV)
    np.add.at(acc, E[:, 0], Wt[E[:, 1]]); np.add.at(acc, E[:, 1], Wt[E[:, 0]])
    np.add.at(cnt, E[:, 0], 1); np.add.at(cnt, E[:, 1], 1)
    nw = 0.5 * Wt + 0.5 * acc / np.maximum(cnt, 1)[:, None]
    # keep side/arm locks: never introduce weights where they were zeroed for the other side
    nw *= ALLOW
    Wt = np.where(lock[:, None], Wt, nw)
if cfg.get('armpit_split'):
    # extra smoothing over the shoulder / upper-torso band, never across the sleeve/torso slit: soft gradients between
    # Shoulder / Arm / Spine* (orphans got a hard 1.0 to the nearest bone; hard steps stretch into strands when the arm moves)
    WG = cfg['armpit_split']; IA = ISARM['Left'] | ISARM['Right']
    zmid = 0.5 * (z[E[:, 0]] + z[E[:, 1]])
    keepE = ~((IA[E[:, 0]] != IA[E[:, 1]]) & (zmid < cfg['lm']['armpit_z'] + WG.get('apex_dz', 0.02)))
    E2 = E[keepE]
    rz = (z > WG.get('smooth_z0', 0.95)) & (z < WG.get('smooth_z1', 1.30)) & ~lock
    for rg in cfg.get('regions', []): rz &= ~evalmask(rg['mask'], P, RGB)
    for it in range(WG.get('smooth_extra', 10)):
        acc = np.zeros_like(Wt); cnt = np.zeros(NV)
        np.add.at(acc, E2[:, 0], Wt[E2[:, 1]]); np.add.at(acc, E2[:, 1], Wt[E2[:, 0]])
        np.add.at(cnt, E2[:, 0], 1); np.add.at(cnt, E2[:, 1], 1)
        nw = (0.5 * Wt + 0.5 * acc / np.maximum(cnt, 1)[:, None]) * ALLOW
        Wt = np.where(rz[:, None], nw, Wt)
    log['armpit_smooth'] = dict(passes=WG.get('smooth_extra', 10), verts=int(rz.sum()), edges_cut=int((~keepE).sum()))
order = np.argsort(-Wt, 1)
keep = np.zeros_like(Wt, bool); np.put_along_axis(keep, order[:, :4], True, 1)
Wt = np.where(keep & (Wt > 0.01), Wt, 0)
# never leave a vertex unweighted (glTF exporter would bind it to an un-animated 'neutral_bone'): nearest of Hips/Spine*/Neck/Head
zero = Wt.sum(1) < 1e-6
if zero.any():
    core = ['Hips', 'Spine', 'Spine1', 'Spine2', 'Neck', 'Head']
    D = np.stack([seg_dist(P[zero], np.array(arm_d.bones[n].head_local), np.array(arm_d.bones[n].tail_local)) for n in core], 1)
    Wt[np.where(zero)[0], [bi[core[k]] for k in D.argmin(1)]] = 1.0
    if cfg.get('armpit_split'):   # unweighted verts copy the weights of the nearest weighted vertex on the same side of the
        # sleeve/torso split (a hard 1.0 to one bone, spine or arm, tears into a strand when the arm moves)
        from mathutils.kdtree import KDTree as _KDT
        def _nn(A, B):
            t = _KDT(len(A))
            for k, p in enumerate(A): t.insert(p, k)
            t.balance(); return np.array([t.find(p)[1] for p in B], int)
        IA = ISARM['Left'] | ISARM['Right']; zi = np.where(zero)[0]; okv = ~zero
        for cls in (False, True):
            src = np.where(okv & (IA == cls))[0]; dst = zi[IA[zi] == cls]
            if len(src) and len(dst): Wt[dst] = Wt[src[_nn(P[src], P[dst])]]
        log['zero_fallback_copy'] = int(len(zi))
    log['zero_fallback'] = int(zero.sum())
Wt /= np.maximum(Wt.sum(1, keepdims=True), 1e-8)
body.vertex_groups.clear()
for n in bones: body.vertex_groups.new(name=n)
for j, n in enumerate(bones):
    g = body.vertex_groups[n]; nz = np.where(Wt[:, j] > 0)[0]
    for w in np.unique(np.round(Wt[nz, j], 3)):
        ids = nz[np.round(Wt[nz, j], 3) == w].tolist()
        g.add(ids, float(w), 'REPLACE')
if cfg['cut_bridges'] and 'DELF' in globals() and DELF.any():
    bm = bmesh.new(); bm.from_mesh(me); bm.faces.ensure_lookup_table()
    bmesh.ops.delete(bm, geom=[bm.faces[i] for i in np.where(DELF)[0]], context='FACES_ONLY')
    loose = [v for v in bm.verts if not v.link_faces]
    bmesh.ops.delete(bm, geom=loose, context='VERTS')
    bm.to_mesh(me); bm.free(); me.update()
# ---------------- close the holes left by the cut (fill_cuts.py) ----------------
if cfg.get('fill_cuts'):
    from fill_cuts import fill_cuts
    fill_cuts(body, IMG, lambda n: n.startswith(('Left', 'Right')) and ('Arm' in n or 'Hand' in n), cfg['out_blend'][:-6], log)
# ---------------- extra geometry (props joined into the mesh, rigidly weighted to one bone) ----------------
# cfg "props": [{name, bone, a, b, radius, segments:[{length|null, color "rrggbb", radius_scale, verts, cone}]}]: a capped cylinder
# from a to b built of coloured segments laid end to end from a (length in m; one segment with length null takes the rest).
def add_cyl(name, a, b, r, col, bone_name, verts=8, cone=False):
    a, b = V3(a), V3(b); d = b - a
    bpy.ops.mesh.primitive_cone_add(vertices=verts, radius1=r, radius2=(0.0005 if cone else r), depth=d.length,
                                    location=(a + b) / 2)
    o = bpy.context.active_object; o.rotation_euler = d.to_track_quat('Z', 'Y').to_euler(); o.name = name
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    mt = bpy.data.materials.get('mat_' + col) or bpy.data.materials.new('mat_' + col)
    mt.use_nodes = True; c = [int(col[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    mt.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (*[cc ** 2.2 for cc in c], 1)
    mt.node_tree.nodes['Principled BSDF'].inputs['Roughness'].default_value = 0.6
    o.data.materials.append(mt)
    g = o.vertex_groups.new(name=bone_name); g.add(list(range(len(o.data.vertices))), 1.0, 'REPLACE')
    return o
extra = []
for pi_, pr in enumerate(cfg.get('props', [])):
    a, b = np.array(pr['a'], float), np.array(pr['b'], float); Lp = np.linalg.norm(b - a); d = (b - a) / Lp
    r = pr.get('radius', 0.0045); segs = pr.get('segments') or [{'length': None, 'color': pr.get('color', '808080')}]
    fixed = sum(sg['length'] for sg in segs if sg.get('length') is not None); rest = max(0.0, Lp - fixed); t = 0.0
    for k, sg in enumerate(segs):
        ln = sg['length'] if sg.get('length') is not None else rest
        if ln <= 0: continue
        extra.append(add_cyl(f"{pr.get('name', 'prop%d' % pi_)}_{k}", a + d * t, a + d * (t + ln), r * sg.get('radius_scale', 1.0),
                             sg.get('color', '808080'), pr['bone'], verts=sg.get('verts', 8), cone=sg.get('cone', False)))
        t += ln
if extra:
    for o in bpy.context.scene.objects: o.select_set(False)
    for o in extra: o.select_set(True)
    body.select_set(True); bpy.context.view_layer.objects.active = body
    bpy.ops.object.join()
# ---------------- parent + export ----------------
mod = body.modifiers.get('Armature') or body.modifiers.new('Armature', 'ARMATURE'); mod.object = arm
body.parent = arm
# alternate hair (cfg "hair_variant" -> hair_variants.py): extra skinned meshes the runtime shows while a headwear item is off; node
# extras list the body vertices to hide together with the headwear (see hair_variants.py)
hair, hair_extra = None, []
if cfg.get('hair_variant') is not None:
    import hair_variants
    hair, hair_extra = hair_variants.build(body, arm, cfg['hair_variant'], log, cfg['_base'])
bpy.ops.wm.save_as_mainfile(filepath=cfg['out_blend'])
keep = {arm, body} | ({hair} if hair is not None else set()) | set(hair_extra)
for o in bpy.context.scene.objects: o.select_set(o in keep)
EX = cfg['export']
bpy.ops.export_scene.gltf(filepath=cfg['out'], export_format='GLB', use_selection=True, export_animations=False,
                          export_skins=True, export_yup=True, export_apply=False, export_image_format='JPEG' if EX['jpeg'] else 'AUTO',
                          export_jpeg_quality=EX['jpeg_quality'], export_extras=hair is not None)
log['joints'] = {k: [round(float(c), 4) for c in np.atleast_1d(v)] for k, v in J.items()}
log['bones'] = [b.name for b in arm_d.bones]
json.dump(log, open(cfg['out_blend'][:-6] + '_log.json', 'w'), indent=1)
print('DONE', cfg['out'])
