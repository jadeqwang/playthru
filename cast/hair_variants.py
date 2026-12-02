"""hair_variants.py -- alternate hair meshes for a cast member whose scan wears headwear (hat / cap).

Blender 4.5 (headless). Extracted from a first production and generalised: every character-specific value is config data.

What it builds (all skinned to the character's armature, exported into the same glb):
  * <name>            the "graft": the hair of a second, headwear-free scan / image-to-3D head of the same character (`source`),
                      similarity-ICP-aligned to the body's face, cut above the rim of the headwear hole (plus its dark hair down to
                      the nape at the sides / back, plus its own skin where it patches the old hair region), front band wrapped just
                      outside the forehead, other cut edges tucked into the body, texture baked and colour-matched.
  * <name>_<variant>  optional shorter / restyled versions (`variants`): a scalp shell (copy of every body face the runtime drops
                      while the headwear is off, relaxed onto a skull superellipsoid, painted skin / short hair / brows) + the graft
                      cut at a per-variant cut line and compressed toward the shell. A variant may graft its own `source` head.
The runtime shows one of them only while the headwear is off and hides the body vertices listed in the node's glTF extras
`hide_body_verts`: a flat int list [qx, qy, qz, ...] = round(glTF-space bind position * QK), QK = 5000 (1/5000 m grid); the runtime
must quantise its own vertex positions the same way (Math.round(v * 5000)). The headwear itself = body faces with a vertex
>= 0.5 weight on `headwear_bone` (runtimes split those off anyway).

Head frame. The algorithm's thresholds (heights of the brow, nape, rim, ears ...) are expressed in a REFERENCE HEAD FRAME: an adult
head whose Head joint sits at REF_ANCHOR and whose Head -> HeadTop_End length is REF_HEAD_LEN (the head the defaults were tuned on).
Before building, the body is mapped into that frame (uniform scale + translation, from the character's own Head / HeadTop_End bones
or `head_frame` overrides) and every result is mapped back, so the defaults fit any roughly adult-proportioned head; per-character
anatomy (skull ellipsoid, brow / nape heights ...) can still be overridden, in reference-frame units. Blender coords: Z up, character
faces -Y, character LEFT = +X (glTF: Y up, faces +Z).

Usage
  from rig.py:  hair_variants.build(body, arm, cfg['hair_variant'], log, base_dir) -> (hair_obj, [variant_objs])
  standalone:   blender -b --python hair_variants.py -- character.json [--preview PREFIX] [--variants a,b]
                (opens cfg['out_blend'], rebuilds, re-exports cfg['out']; paths relative to the json's directory).
                --variants builds only a subset (preview only; never use it for the export).
Config: see cast/character.schema.json, object `hair_variant`. Mask / weight expressions in `blend_regions` are numpy expressions
of x, y, z (reference head frame) evaluated with no builtins.
"""
import bpy, bmesh, sys, json, math, os, time
import numpy as np
from mathutils import Vector as V3, Matrix
from mathutils.kdtree import KDTree
from mathutils.bvhtree import BVHTree

_T0 = time.time()
def _tk(m): print('HAIR t=%.1fs %s' % (time.time() - _T0, m), flush=True)

QK = 5000.0                          # hide-list quantisation (1/QK m) of glTF-space bind positions
REF_ANCHOR = (0.0, -0.0044, 1.40)    # reference head frame: Head joint position (m, Blender coords)
REF_HEAD_LEN = 0.155                 # reference head frame: Head -> HeadTop_End length (m)

# graft defaults (reference head frame where positional)
GRAFT_DEFAULTS = dict(
    tris=40000, tex=2048, color_match=True,
    nape_z=1.36,          # dark source hair kept down to this height at the sides / back
    front_az=0.9,         # |azimuth| (rad, 0 = front) of the front sector
    near=0.03,            # old body hair hidden where the graft lies within this distance
    temple_y=0.01,        # in front of this y, old hair is hidden only where a ray from it hits the graft
    min_old=200,          # leftover old-hair islands smaller than this (verts) are hidden too
    patch_d=0.02, patch_clear=0.004, patch_z=1.33,   # graft skin that patches the old hair region; nothing kept below patch_z
    front_overlap=0.006, front_band=0.012, eye_floor=1.498, wrap_off=0.001, tuck=0.004, min_island=300,
    head_c=[0.0, 0.0, 1.47],                       # skull centre (only y is used: azimuth origin)
)
# variant (trim) defaults: GENERIC algorithm parameters + reference-head anatomy; hairline / cut / colours come from the variant data
VARIANT_DEFAULTS = dict(
    ell_c=[0.0, 0.010, 1.484], ell_r=[0.100, 0.112, 0.094], ell_ry=[0.117, 0.102], ell_n=2.6,   # skull superellipsoid
    brow_z=1.477, brow_t=0.0065, nape_lo=1.330, relax=150, merge=0.0, cut_noise=0.004, streak=[700.0, 90.0, 0.45],
    fringe_noise=0.007, tex=2048, skin_rgb=None, fade=0.008, seam=0.005, noise=0.18, tlen=0.026, detail=0.7, dclip=0.009,
    env_iter=60, tuck=0.002, tris=36000, gain=[1.0, 1.0, 1.0],
)
VARIANT_REQUIRED = ('hl', 'cut', 'hair_rgb', 'brow_rgb')
_S = {}                  # per-build state: name, headwear_bone, head_bone, PW (body vertex positions, world)
TRIM_FIX = [None]        # body verts hidden only to be repainted (brows, ear rims): the shell keeps their geometry


def _need(d, keys, where):
    miss = [k for k in keys if d.get(k) is None]
    if miss: raise SystemExit('hair_variant%s: missing required config keys %s' % (where, miss))


def _pts(v):
    """[[az, z], ...] -> list of tuples; az may be the string 'pi'"""
    return [(math.pi if a in ('pi', 'PI') else float(a), float(z)) for a, z in v]


def _palette(body):
    """hair texels (dark, on the head below the cap) and forehead-ish skin texels, sRGB 0-255"""
    m = body.data; img = None
    mat = m.materials[0]
    for nd in mat.node_tree.nodes:
        if nd.type == 'TEX_IMAGE' and nd.image: img = nd.image; break
    P = np.array([v.co[:] for v in m.vertices])
    li = np.zeros(len(m.loops), int); m.loops.foreach_get('vertex_index', li)
    luv = np.zeros(len(m.loops) * 2); m.uv_layers.active.data.foreach_get('uv', luv); vuv = np.zeros((len(P), 2)); vuv[li] = luv.reshape(-1, 2)
    W, H = img.size; px = np.zeros(W * H * 4, np.float32); img.pixels.foreach_get(px); px = px.reshape(H, W, 4)
    xi = np.clip((vuv[:, 0] % 1) * W, 0, W - 1).astype(int); yi = np.clip((vuv[:, 1] % 1) * H, 0, H - 1).astype(int)
    rgb = px[yi, xi, :3] * 255
    sel = (P[:, 2] > 1.40) & (P[:, 2] < 1.47) & (rgb.mean(1) < 80) & ((P[:, 1] > 0.02) | (np.abs(P[:, 0]) > 0.085))
    q = rgb[sel]; lum = q.mean(1)
    sk = (P[:, 2] > 1.44) & (P[:, 2] < 1.475) & (np.abs(P[:, 0]) < 0.05) & (P[:, 1] < -0.085) & (rgb.mean(1) > 120)
    return dict(img=img.name, n=int(sel.sum()), med=np.median(q, 0).round(1).tolist(),
                hi=q[lum >= np.percentile(lum, 90)].mean(0).round(1).tolist(),
                lo=q[lum <= np.percentile(lum, 10)].mean(0).round(1).tolist(),
                skin=np.median(rgb[sk], 0).round(1).tolist(), nskin=int(sk.sum()))


def _img_px(img):
    W, H = img.size; px = np.zeros(W * H * 4, np.float32); img.pixels.foreach_get(px); return px.reshape(H, W, 4), W, H


def _vert_rgb(ob, uvname=None):
    m = ob.data; img = None
    for mat in m.materials:
        if mat and mat.use_nodes:
            for nd in mat.node_tree.nodes:
                if nd.type == 'TEX_IMAGE' and nd.image: img = nd.image; break
        if img: break
    li = np.zeros(len(m.loops), int); m.loops.foreach_get('vertex_index', li)
    uvl = m.uv_layers[uvname] if uvname else m.uv_layers.active
    luv = np.zeros(len(m.loops) * 2); uvl.data.foreach_get('uv', luv); vuv = np.zeros((len(m.vertices), 2)); vuv[li] = luv.reshape(-1, 2)
    px, W, H = _img_px(img)
    xi = np.clip((vuv[:, 0] % 1) * W, 0, W - 1).astype(int); yi = np.clip((vuv[:, 1] % 1) * H, 0, H - 1).astype(int)
    return px[yi, xi, :3] * 255, img



QK = 5000.0   # hide-list quantisation (1/QK m) of glTF-space bind positions; runtimes use the same Math.round(v * 5000)


def _hide_mask(body):
    """body vertices to hide with the headwear, besides the headwear itself (faces with a vertex >= 0.5 headwear-bone weight, which the runtimes split
    off anyway): the cap-edge ring (0 < cap weight, outside the face/brow zone) and the leftover cap-coloured shards that carry no
    cap weight (beige texels above the ears/nape, outside the forehead and ear zones)"""
    m = body.data; gi = body.vertex_groups[_S['headwear_bone']].index
    P = np.array([v.co[:] for v in m.vertices]); cw = np.zeros(len(P))
    for v in m.vertices:
        for g in v.groups:
            if g.group == gi: cw[v.index] = g.weight
    rgb, _ = _vert_rgb(body); L = rgb.mean(1); x, y, z = P[:, 0], P[:, 1], P[:, 2]
    facez = (y < -0.06) & (z < 1.505)
    ear = (np.abs(x) > 0.065) & (np.abs(y) < 0.05) & (z < 1.49)
    ring = (cw > 0) & (cw < 0.5) & ~facez
    beige = (L > 95) & (rgb[:, 0] - rgb[:, 2] > 20) & (z > 1.45) & ~facez & ~ear & (np.hypot(x, y) > 0.05) & ((y > 0.0) | (z > 1.50))
    # the old (flat, black) hair below the cap: replaced by the grafted hair down to the nape; in front only above the eyes
    # the old (flat, black) hair below the cap at the sides/back: hidden where the graft covers it (build_graft); the old fringe
    # under the brim stays (it reads as the fringe tips under the graft's fringe)
    oldhair = (L < 80) & (z > 1.37) & (np.hypot(x, y) < 0.17) & (y > -0.06)
    return ring | beige, cw, P, oldhair


def _hide_keys(P, mask):
    """flat int list [qx, qy, qz, ...] of glTF-space (x, z, -y) positions"""
    G = np.c_[P[:, 0], P[:, 2], -P[:, 1]].astype(np.float32).astype(np.float64)
    K = np.unique(np.round(G[mask] * QK).astype(np.int64), axis=0)
    return K.ravel().tolist()


def _nocap_bm(body, hide=None):
    """the body as the runtimes show it while the cap is off"""
    bmb = bmesh.new(); bmb.from_mesh(body.data); dl = bmb.verts.layers.deform.active; gi = body.vertex_groups[_S['headwear_bone']].index
    bmb.verts.ensure_lookup_table()
    hide = hide if hide is not None else np.zeros(len(bmb.verts), bool)
    bmesh.ops.delete(bmb, geom=[f for f in bmb.faces if any(v[dl].get(gi, 0) >= 0.5 or hide[v.index] for v in f.verts)], context='FACES_ONLY')
    bmesh.ops.delete(bmb, geom=[v for v in bmb.verts if v.co.z < 1.25], context='VERTS')
    return bmb


def _rim_bins(bmb, cy, nb=36):
    rim = np.array([v.co[:] for v in bmb.verts if v.is_boundary and v.co.z > 1.40])
    raz = np.arctan2(rim[:, 0], -(rim[:, 1] - cy)); zr = np.full(nb, 1.47)
    for k in range(nb):
        m = np.abs(((raz - (-math.pi + (k + 0.5) * 2 * math.pi / nb)) + math.pi) % (2 * math.pi) - math.pi) < 2 * math.pi / nb
        if m.any(): zr[k] = np.percentile(rim[m, 2], 10)
    return zr


def _umeyama(A, B):
    """similarity s, R, t minimising |s R A + t - B|"""
    ma, mb = A.mean(0), B.mean(0); A0, B0 = A - ma, B - mb
    U, S, Vt = np.linalg.svd(B0.T @ A0 / len(A)); D = np.eye(3); D[2, 2] = np.sign(np.linalg.det(U @ Vt))
    R = U @ D @ Vt; s = np.trace(np.diag(S) @ D) / (A0 ** 2).sum(1).mean(); return s, R, mb - s * R @ ma


def build_graft(body, arm, hc, log):
    from mathutils.kdtree import KDTree
    from mathutils.bvhtree import BVHTree
    nm = hc.get('_name', _S['name'])
    old = bpy.data.objects.get(nm)
    if old: bpy.data.objects.remove(old, do_unlink=True)
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=hc['source'])
    new = [o for o in bpy.data.objects if o not in before]; ms = [o for o in new if o.type == 'MESH']
    for o in bpy.context.scene.objects: o.select_set(False)
    for o in ms: o.select_set(True)
    bpy.context.view_layer.objects.active = ms[0]
    if len(ms) > 1: bpy.ops.object.join()
    G = bpy.context.view_layer.objects.active
    bpy.ops.object.parent_clear(type='CLEAR_KEEP_TRANSFORM'); bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    for o in new:
        if o != G and o.name in bpy.data.objects: bpy.data.objects.remove(o, do_unlink=True)
    G.name = nm; G.data.name = nm
    bm = bmesh.new(); bm.from_mesh(G.data); bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=2e-5); bm.to_mesh(G.data); bm.free(); G.data.update()
    _tk('imported %d verts' % len(G.data.vertices))
    # ---- align G (raw units) to the body by the face/neck skin: moments, then similarity ICP on the face
    PG = np.array([v.co[:] for v in G.data.vertices]); RG, gimg = _vert_rgb(G)
    PB = np.array([v.co[:] for v in body.data.vertices]); RB, _ = _vert_rgb(body)
    def skin(rgb): return (rgb.mean(1) > 105) & (rgb[:, 0] > rgb[:, 2] + 15)
    zg0, zg1 = PG[:, 2].min(), PG[:, 2].max()
    gs = skin(RG) & (PG[:, 2] > zg0 + 0.45 * (zg1 - zg0)) & (np.abs(PG[:, 0] - np.median(PG[:, 0])) < 0.35 * (PG[:, 0].ptp()))
    bs = skin(RB) & (PB[:, 2] > 1.33) & (PB[:, 2] < 1.50) & (np.abs(PB[:, 0]) < 0.085)
    A, Bp = PG[gs], PB[bs]
    s0 = np.sqrt(((Bp - Bp.mean(0)) ** 2).sum(1).mean() / ((A - A.mean(0)) ** 2).sum(1).mean())
    s, R, t = s0, np.eye(3), Bp.mean(0) - s0 * A.mean(0)
    face_b = Bp[(Bp[:, 2] > 1.36) & (Bp[:, 1] < -0.02)]
    kd = KDTree(len(face_b))
    for i, p in enumerate(face_b): kd.insert(p, i)
    kd.balance()
    for it in range(40):
        X = (s * (R @ A.T)).T + t
        sel = (X[:, 2] > 1.36) & (X[:, 2] < 1.50) & (X[:, 1] < -0.02)
        pairs = [(i, kd.find(X[i])) for i in np.where(sel)[0][::3]]
        lim = 0.03 if it < 10 else 0.012
        src = np.array([A[i] for i, (co, j, d) in pairs if d < lim]); dst = np.array([face_b[j] for i, (co, j, d) in pairs if d < lim])
        if len(src) < 50: break
        s, R, t = _umeyama(src, dst)
    X = (s * (R @ A.T)).T + t; sel = (X[:, 2] > 1.36) & (X[:, 2] < 1.50) & (X[:, 1] < -0.02)
    rms = float(np.sqrt(np.mean([kd.find(X[i])[2] ** 2 for i in np.where(sel)[0][::5]])))
    log['graft_align'] = dict(scale=float(s), t=t.round(4).tolist(), face_rms_m=round(rms, 4), pairs=int(len(src)))
    _tk('aligned rms %.4f s %.4f' % (rms, s))
    M = np.eye(4); M[:3, :3] = s * R; M[:3, 3] = t
    G.data.transform(Matrix(M.tolist())); G.data.update()
    # ---- cut: everything above the rim of the cap hole; dark (hair) faces a little below it at the sides/back
    P = np.array([v.co[:] for v in G.data.vertices]); lum = RG.mean(1)
    hide, _, PB0, oldhair = _hide_mask(body)
    bmb = _nocap_bm(body, hide); cy = hc['head_c'][1]; zr = _rim_bins(bmb, cy); nbins = len(zr); log['rim_z'] = zr.round(3).tolist()
    OH = PB0[oldhair & ~hide]; kdo = KDTree(len(OH))     # the old hair region: the graft also patches it with its own skin
    for i, p in enumerate(OH): kdo.insert(p, i)
    kdo.balance()
    bms = _nocap_bm(body, hide | oldhair); bvs = BVHTree.FromBMesh(bms)
    bm = bmesh.new(); bm.from_mesh(G.data); bm.faces.ensure_lookup_table(); bm.verts.ensure_lookup_table()
    kill = []
    for f in bm.faces:
        idx = [v.index for v in f.verts]; c = P[idx].mean(0)
        az = math.atan2(c[0], -(c[1] - cy)); k = min(nbins - 1, int((az + math.pi) / (2 * math.pi) * nbins))
        dark = lum[idx].mean() < 70
        side = abs(az) > hc['front_az'] and c[2] > hc['patch_z']
        front = c[1] < -0.06 and abs(az) < hc['front_az']
        keep = c[2] > zr[k] + 0.001 or (front and c[2] > max(zr[k] - hc['front_overlap'], hc['eye_floor'])) or (side and ((dark and c[2] > hc['nape_z']) or kdo.find(V3(c))[2] < hc['patch_d']))
        if keep and side and not dark and c[2] < zr[k] and c[2] > 1.42 and bvs.find_nearest(V3(c))[3] < hc['patch_clear']: keep = False   # G's ears etc.
        if c[2] < hc['patch_z'] or np.hypot(c[0], c[1] - cy) > 0.2: keep = False
        if not keep: kill.append(f)
    bmesh.ops.delete(bm, geom=kill, context='FACES_ONLY')
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
    # drop small islands
    seen = set(); isl = []
    for f in bm.faces:
        if f.index in seen: continue
        st = [f]; comp = []; seen.add(f.index)
        while st:
            g = st.pop(); comp.append(g)
            for e in g.edges:
                for h in e.link_faces:
                    if h.index not in seen: seen.add(h.index); st.append(h)
        isl.append(comp)
    small = [f for c in isl if len(c) < hc['min_island'] for f in c]
    bmesh.ops.delete(bm, geom=small, context='FACES_ONLY'); bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
    bm.to_mesh(G.data); bm.free(); G.data.update()
    log['graft_cut'] = dict(islands=len(isl), dropped_small=len(small), faces=len(G.data.polygons))
    _tk('cut %d faces' % len(G.data.polygons))
    for o in bpy.context.scene.objects: o.select_set(False)
    G.select_set(True); bpy.context.view_layer.objects.active = G
    nf = len(G.data.polygons)
    if nf > hc['tris']:
        dc = G.modifiers.new('dc', 'DECIMATE'); dc.ratio = hc['tris'] / nf; bpy.ops.object.modifier_apply(modifier='dc')
    bpy.ops.object.mode_set(mode='EDIT'); bpy.ops.mesh.select_all(action='SELECT'); bpy.ops.mesh.quads_convert_to_tris(); bpy.ops.object.mode_set(mode='OBJECT')
    # ---- tuck the open cut edge (and two rings in from it) just inside the cap-less body, so no edge/lip shows
    bmb.free(); bmb = _nocap_bm(body, hide | oldhair)     # tuck against the body as it shows once the old hair is gone
    bvh = BVHTree.FromBMesh(bmb)
    bm = bmesh.new(); bm.from_mesh(G.data); bm.verts.ensure_lookup_table()
    ring = {v.index: 0 for v in bm.verts if v.is_boundary}; front = list(ring)
    for r in (1, 2):
        nxt = []
        for i in front:
            for e in bm.verts[i].link_edges:
                j = e.other_vert(bm.verts[i]).index
                if j not in ring: ring[j] = r; nxt.append(j)
        front = nxt
    wr = {0: 1.0, 1: 0.6, 2: 0.25}; ntuck = 0; nwrap = 0
    # front: the graft's lowest forehead band lies just OUTSIDE the face (covers the jagged brim edge) instead of tucking in
    for v in bm.verts:
        az = math.atan2(v.co.x, -(v.co.y - cy))
        if abs(az) >= hc['front_az'] or v.co.y > -0.04: continue
        k = min(nbins - 1, int((az + math.pi) / (2 * math.pi) * nbins)); w = (zr[k] + hc['front_band'] - v.co.z) / hc['front_band']
        if w <= 0: continue
        co, n, fi, d = bvh.find_nearest(v.co, 0.03)
        if co is None: continue
        if (v.co - co).dot(n) < hc['wrap_off']: v.co = v.co.lerp(co + n * hc['wrap_off'], min(1.0, w * 1.5)); nwrap += 1
    for i, r in ring.items():
        v = bm.verts[i]; co, n, fi, d = bvh.find_nearest(v.co)
        if co is None or d > 0.03: continue
        if abs(math.atan2(v.co.x, -(v.co.y - cy))) < hc['front_az'] and v.co.y < -0.04: continue
        tgt = co - n * hc['tuck']
        if (v.co - tgt).dot(n) > 0: v.co = v.co.lerp(tgt, wr[r]); ntuck += 1
    bm.to_mesh(G.data); bm.free(); bmb.free(); G.data.update()
    log['graft_tuck'] = dict(tucked=ntuck, front_wrapped=nwrap)
    # old black hair: hidden where the grafted hair is near (within hc['near'], either side); small leftover old-hair islands too
    bmg = bmesh.new(); bmg.from_mesh(G.data); bvg = BVHTree.FromBMesh(bmg)
    cov = np.zeros(len(PB0), bool)
    NB = np.zeros(len(body.data.vertices) * 3); body.data.vertices.foreach_get('normal', NB); NB = NB.reshape(-1, 3)
    for i in np.where(oldhair & ~hide)[0]:
        if PB0[i, 1] < hc['temple_y']:      # temples/sideburns: only where the graft really lies over it (no see-through holes)
            n = V3(NB[i]); co = bvg.ray_cast(V3(PB0[i]) + n * 0.001, n, 0.03)[0]
        else:
            co, n_, fi, d = bvg.find_nearest(V3(PB0[i]), hc['near'])
        if co is not None: cov[i] = True
    bmo = bmesh.new(); bmo.from_mesh(body.data); bmo.verts.ensure_lookup_table()
    keep_old = oldhair & ~hide & ~cov; seen = np.zeros(len(PB0), bool); nsmall = 0
    for i in np.where(keep_old)[0]:
        if seen[i]: continue
        st = [i]; comp = []; seen[i] = True
        while st:
            j = st.pop(); comp.append(j)
            for e in bmo.verts[j].link_edges:
                k = e.other_vert(bmo.verts[j]).index
                if keep_old[k] and not seen[k]: seen[k] = True; st.append(k)
        if len(comp) < hc['min_old']: cov[comp] = True; nsmall += len(comp)
    bmo.free()
    bmg.free(); hide = hide | cov
    G['hide_body_verts'] = _hide_keys(_S['PW'], hide)   # -> glTF node extras (export_extras)
    log['hide_verts'] = dict(total=int(hide.sum()), old_hair_covered=int(cov.sum()), old_hair=int(oldhair.sum()), small_islands=nsmall)
    # ---- texture: new UVs, bake the source texture to tex x tex, colour-match hair/skin to the body's texture
    me = G.data; src_uv = me.uv_layers.active.name
    nuv = me.uv_layers.new(name='bake'); me.uv_layers.active = nuv
    bpy.ops.object.mode_set(mode='EDIT'); bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.uv.smart_project(angle_limit=math.radians(66), island_margin=0.002); bpy.ops.object.mode_set(mode='OBJECT')
    img = bpy.data.images.new(nm + '_tex', hc['tex'], hc['tex'], alpha=False)
    mat = bpy.data.materials.new(nm); mat.use_nodes = True; nt = mat.node_tree
    bsdf = nt.nodes['Principled BSDF']; bsdf.inputs['Roughness'].default_value = 0.7; out = nt.nodes['Material Output']
    stx = nt.nodes.new('ShaderNodeTexImage'); stx.image = gimg; uvn = nt.nodes.new('ShaderNodeUVMap'); uvn.uv_map = src_uv
    em = nt.nodes.new('ShaderNodeEmission'); tx = nt.nodes.new('ShaderNodeTexImage'); tx.image = img; nt.nodes.active = tx
    nt.links.new(uvn.outputs['UV'], stx.inputs['Vector']); nt.links.new(stx.outputs['Color'], em.inputs['Color']); nt.links.new(em.outputs[0], out.inputs['Surface'])
    me.materials.clear(); me.materials.append(mat)
    sc = bpy.context.scene; eng = sc.render.engine; sc.render.engine = 'CYCLES'; sc.cycles.samples = 1; sc.cycles.device = 'CPU'; sc.render.bake.margin = 8
    bpy.ops.object.bake(type='EMIT'); sc.render.engine = eng
    for nd in (stx, uvn, em): nt.nodes.remove(nd)
    nt.links.new(tx.outputs['Color'], bsdf.inputs['Base Color']); nt.links.new(bsdf.outputs[0], out.inputs['Surface'])
    me.uv_layers.remove(me.uv_layers[src_uv]); me.uv_layers['bake'].name = 'UVMap'
    _tk('baked')
    if hc['color_match']:
        px, W, H = _img_px(img); rgb = px[:, :, :3] * 255; L = rgb.mean(2)
        RB_h = RB[(PB[:, 2] > 1.40) & (PB[:, 2] < 1.47) & (RB.mean(1) < 80) & ((PB[:, 1] > 0.02) | (np.abs(PB[:, 0]) > 0.085))]
        RB_s = RB[skin(RB) & (PB[:, 2] > 1.44) & (PB[:, 2] < 1.49) & (np.abs(PB[:, 0]) < 0.05) & (PB[:, 1] < -0.08)]
        valid = L > 1
        chroma = rgb[:, :, 0] - rgb[:, :, 2]
        ss = valid & (L > 110) & (chroma > 15); hs = valid & ~((L > 85) & (chroma > 12))
        gh = np.array(hc['hair_target'], float) / np.maximum(np.median(rgb[hs], 0), 1) if hs.any() else np.ones(3)
        gk = np.median(RB_s, 0) / np.maximum(np.median(rgb[ss], 0), 1) if ss.any() and len(RB_s) else np.ones(3)
        gh = np.clip(gh, 0.2, 1.6); gk = np.clip(gk, 0.8, 1.25)
        w = (np.clip((L - 85) / 30, 0, 1) * np.clip((chroma - 12) / 12, 0, 1))[:, :, None]     # 0 hair .. 1 skin
        rgb = rgb * ((1 - w) * gh + w * gk)
        px[:, :, :3] = np.clip(rgb / 255, 0, 1); img.pixels.foreach_set(px.ravel())
        log['graft_color_gain'] = dict(hair=gh.round(3).tolist(), skin=gk.round(3).tolist())
    img.pack()
    if gimg.users == 0: bpy.data.images.remove(gimg)
    for o in bpy.context.scene.objects: o.select_set(False)
    return G


def _pl(pts, a):
    a = abs(a)
    for (a0, z0), (a1, z1) in zip(pts, pts[1:]):
        if a <= a1: return z0 + (z1 - z0) * (a - a0) / (a1 - a0)
    return pts[-1][1]


def _cutn(az, x, hc):
    """irregular cut line: low-frequency wobble around the head, longer/shorter locks in the fringe"""
    a = hc['cut_noise']; fr = max(0.0, 1 - abs(az) / 0.8)
    return a * (0.6 * math.sin(7 * az + 1.3) + 0.4 * math.sin(13 * az + 0.4)) + hc['fringe_noise'] * fr * (0.6 * math.sin(x * 210 + 0.7) + 0.4 * math.sin(x * 470 + 2.1))


def _ss(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0, 1); return t * t * (3 - 2 * t)


def ell_e(P, hc):
    C = np.array(hc['ell_c']); n = hc['ell_n']; Q = (P - C)
    Q = Q / np.c_[np.full(len(Q), hc['ell_r'][0]), np.where(Q[:, 1] < 0, hc['ell_ry'][0], hc['ell_ry'][1]), np.full(len(Q), hc['ell_r'][2])]
    rho = np.hypot(Q[:, 0], Q[:, 1]); return (rho ** n + np.abs(Q[:, 2]) ** n) ** (1 / n)


def trim_hide(body, hc):
    """body verts hidden for the trims: cap ring, cap shards, ALL old flat hair (incl. the front fringe under the brim)"""
    hide, cw, P, oldhair = _hide_mask(body)
    rgb, _ = _vert_rgb(body); L = rgb.mean(1); x, y, z = P.T
    fringe = (y < -0.06) & (L < 75) & (z > hc['brow_z']) & (cw < 0.5)
    temple = (np.abs(x) > 0.055) & (y < -0.02) & (L < 75) & ((z > hc['brow_z']) | ((np.abs(x) > 0.068) & (z > 1.45)))
    allold = (L < 80) & (z > 1.37) & (np.hypot(x, y) < 0.17) & (y > -0.06)
    nape = (y > 0.0) & (z > hc['nape_lo']) & (z < 1.42) & (np.hypot(x, y) < 0.17) & ((z > 1.348) | (L > 70))   # down to the collar (not the black shirt)
    # everything on the scalp above the painted hairline (any texel colour), except the ears and the face
    az = np.arctan2(x, -(y - hc['ell_c'][1])); zhl = np.array([_pl(hc['hl'], a) for a in az])
    ear = (np.abs(x) > 0.080) & (y > -0.05) & (y < 0.035) & (z < 1.458)
    face = (y < -0.06) & (z < hc['brow_z'])
    front = (y < -0.035) & (z > hc['brow_z']) & (np.abs(x) < 0.09)    # forehead + brim leftovers: all repainted
    scalp = (z > zhl - 0.004) & (np.hypot(x, y) < 0.17) & (z > 1.37) & ~ear & ~face
    earjunk = ear & (z > 1.43) & ~((L > 110) & (rgb[:, 0] - rgb[:, 2] > 25))     # hair/cap shards on the ear tops
    extra = np.zeros(len(P), bool)
    if hc.get('browfix'):   # (option) the scan's heavy black brows: hidden + repainted on the shell (geometry kept, see build_shell)
        z0, z1, xm = hc['browfix']
        extra |= (y < -0.05) & (np.abs(x) < xm) & (z > z0 + 0.003 * _ss(0.05, 0.065, np.abs(x))) & (z < z1)
    if hc.get('earfix'):    # (option) dark scan texels on the ear rims (old hair shards): repainted skin
        earb = (np.abs(x) > 0.072) & (y > -0.045) & (y < 0.03) & (z > 1.40) & (z < 1.49)
        tmpl = (np.abs(x) > 0.066) & (y > -0.065) & (y < 0.0) & (z > 1.43) & (z < 1.49) & (L < 95)    # old sideburn/temple shards
        extra |= (earb & (L < 95)) | earjunk | tmpl     # ear-top shards too: repainted in place, not projected onto the skull
    if hc.get('repaint_box'):  # (option) a scan defect patch (|x| > x0, y0 < y < y1, z0 < z < z1, mirrored, ears excluded): hidden on the
        x0, y0, y1, z0, z1 = hc['repaint_box']   # body, geometry kept in the shell and repainted there (best with skin_diffuse)
        extra |= (np.abs(x) > x0) & (y > y0) & (y < y1) & (z > z0) & (z < z1) & ~((np.hypot(x, y - hc['ell_c'][1]) > 0.088) & (y > -0.035))
    if hc.get('ear_tuck'):  # (option) ear tops (pointed scan tips poke through the hair, elf-like from behind): copied into the shell,
        zt0 = hc['ear_tuck'][0]   # pressed toward the skull there (build_shell)
        extra |= (np.abs(x) > 0.07) & (y > -0.045) & (y < 0.055) & (z > zt0) & (z < 1.49)
    TRIM_FIX[:] = [extra & ~(hide | allold | fringe | temple | nape | scalp | front)]
    return hide | allold | fringe | temple | nape | scalp | front | earjunk | extra, cw, P, rgb


TRIM_FIX = [None]   # body verts hidden only to be repainted (brows, ear rims): the shell keeps their geometry


def build_shell(body, arm, hc, hide, cw, P, rgb, log):
    """scalp shell = the body faces the runtimes drop while the headwear is off (cap + everything touching a hidden vertex), headwear part moved onto
    the skull superellipsoid; same vertex weights as the body (cap weight -> Head) so its edge meets the body exactly"""
    bm = bmesh.new(); bm.from_mesh(body.data); bm.verts.ensure_lookup_table()
    dl = bm.verts.layers.deform.active; gi = body.vertex_groups[_S['headwear_bone']].index; hi_ = body.vertex_groups[_S['head_bone']].index
    keepf = [f for f in bm.faces if any(cw[v.index] >= 0.5 or hide[v.index] for v in f.verts)]
    ks = set(keepf)
    bmesh.ops.delete(bm, geom=[f for f in bm.faces if f not in ks], context='FACES_ONLY')
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
    bm.verts.ensure_lookup_table()
    src = np.array([v.index for v in bm.verts])     # body index per shell vertex (before any change: indices are preserved order?)
    # bmesh delete keeps the original order of the survivors -> recover body index by position match
    Ps = np.array([v.co[:] for v in bm.verts])
    kd = KDTree(len(P))
    for i, p in enumerate(P): kd.insert(p, i)
    kd.balance()
    bidx = np.array([kd.find(V3(p))[1] for p in Ps])
    log['shell'] = dict(faces=len(bm.faces), verts=len(bm.verts))
    C = np.array(hc['ell_c'])
    seam = ~hide[bidx] & (cw[bidx] < 0.5)
    kdsm = KDTree(int(seam.sum()) or 1)
    for k, i in enumerate(np.where(seam)[0]): kdsm.insert(Ps[i], k)
    kdsm.balance()
    dsm = np.array([kdsm.find(V3(p))[2] for p in Ps]) if seam.any() else np.ones(len(Ps))
    e0 = ell_e(Ps, hc)
    w = np.where(cw[bidx] >= 0.5, 1.0, _ss(0.002, 0.015, dsm) * _ss(1.43, 1.46, Ps[:, 2]) * (e0 > 1))
    w = np.maximum(w, np.clip(cw[bidx] * 2.2, 0, 1) * _ss(0.0, 0.006, dsm))
    fixv = TRIM_FIX[0][bidx] if TRIM_FIX[0] is not None else np.zeros(len(Ps), bool)    # (option) repaint-only verts keep their place
    w = np.where(fixv, 0.0, w); seam = seam | fixv
    # hidden old-hair/fringe verts sit a few mm above the skull; leave them (they meet the visible body)
    e = ell_e(Ps, hc); proj = C + (Ps - C) / e[:, None]
    Pn = Ps * (1 - w[:, None]) + proj * w[:, None]
    # relax the dome (cap part) and re-project: removes the folded brim
    E = np.array([[e_.verts[0].index, e_.verts[1].index] for e_ in bm.edges]); nv = len(Pn)
    deg = np.bincount(E.ravel(), minlength=nv).astype(float); mv = ~seam     # membrane: every non-seam vertex relaxes
    capv = cw[bidx] >= 0.5
    for it in range(hc['relax']):
        acc = np.zeros_like(Pn); np.add.at(acc, E[:, 0], Pn[E[:, 1]]); np.add.at(acc, E[:, 1], Pn[E[:, 0]])
        S = acc / np.maximum(deg, 1)[:, None]
        Pn[mv] = Pn[mv] * 0.4 + S[mv] * 0.6
        e = ell_e(Pn, hc); pr = C + (Pn - C) / e[:, None]
        wp = np.where(capv, 1.0, _ss(0.002, 0.015, dsm) * _ss(1.43, 1.46, Pn[:, 2])) * mv
        Pn = Pn * (1 - wp[:, None]) + pr * wp[:, None]
    if hc.get('ear_tuck'):   # (option) ear tops: protrusion beyond the skull fades out with height -> rounded ear top under the hair
        zt0, zt1, sq = hc['ear_tuck']; Pe = Pn
        et = fixv & (np.abs(Pe[:, 0]) > 0.07) & (Pe[:, 1] > -0.045) & (Pe[:, 1] < 0.055) & (Pe[:, 2] > zt0)
        eP = ell_e(Pe, hc); R = np.linalg.norm(Pe - C, axis=1); rsk = R / eP
        f = 1 - _ss(zt0, zt1, Pe[:, 2]); Rn = rsk + np.maximum(R - rsk, 0) * f + np.minimum(R - rsk, 0)
        Q = C + (Pe - C) / R[:, None] * Rn[:, None]
        Q[:, 2] = np.where(Q[:, 2] > zt0, zt0 + (Q[:, 2] - zt0) * sq, Q[:, 2])     # squash the tip height a little
        Pn = np.where(et[:, None], Q, Pn); log['ear_tuck'] = int(et.sum())
    if hc.get('forehead_fit'):
        # (option) the forehead is visible under the quiff: the scan's folded brim/fringe layers there (dotted crease lines, bumpy ledge)
        # -> every free front vertex goes radially onto one smooth surface: the skull superellipsoid scaled per x to meet the brow
        # seam (fixed brow-box verts), blending to the plain skull 3 cm above the brows. Fold layers collapse onto it (the inverted
        # underside faces then face inward -> culled).
        zb0, zb1 = hc['forehead_fit']
        eP = ell_e(Pn, hc); x = Pn[:, 0]
        ref = (~mv) & (Pn[:, 1] < -0.05) & (Pn[:, 2] > zb0) & (Pn[:, 2] < hc['brow_z'] + 0.002)
        xb = np.linspace(-0.09, 0.09, 19); eb = np.ones(len(xb))
        for k, xc in enumerate(xb):
            mm = ref & (np.abs(x - xc) < 0.012)
            if mm.sum() >= 3: eb[k] = np.median(eP[mm])
        es = np.interp(x, xb, eb)
        fr = mv & (Pn[:, 1] < -0.03) & (Pn[:, 2] > hc['brow_z'] - 0.004) & (np.abs(x) < 0.085)
        t = _ss(hc['brow_z'], hc['brow_z'] + zb1, Pn[:, 2])
        et = es * (1 - t) + t * 1.0
        Pn[fr] = C + (Pn[fr] - C) / eP[fr, None] * et[fr, None]
        for it in range(hc.get('forehead_relax', 120)):    # untangle the fold slivers: relax on the fitted surface
            acc = np.zeros_like(Pn); np.add.at(acc, E[:, 0], Pn[E[:, 1]]); np.add.at(acc, E[:, 1], Pn[E[:, 0]])
            S = acc / np.maximum(deg, 1)[:, None]; Pn[fr] = Pn[fr] * 0.3 + S[fr] * 0.7
            eP = ell_e(Pn, hc); t = _ss(hc['brow_z'], hc['brow_z'] + zb1, Pn[:, 2]); es = np.interp(Pn[:, 0], xb, eb)
            et = es * (1 - t) + t; Pn[fr] = C + (Pn[fr] - C) / eP[fr, None] * et[fr, None]
        # harmonic radial field between the fixed brow/seam verts and the plain skull above: no ledge at the brow line
        eP = ell_e(Pn, hc); ef = eP.copy(); t = _ss(hc['brow_z'], hc['brow_z'] + zb1, Pn[:, 2])
        free = fr & (t < 0.999); ef[fr & ~free] = 1.0
        for it in range(800):
            acc = np.zeros(len(ef)); np.add.at(acc, E[:, 0], ef[E[:, 1]]); np.add.at(acc, E[:, 1], ef[E[:, 0]])
            ef[free] = (acc / np.maximum(deg, 1))[free]
        Pn[fr] = C + (Pn[fr] - C) / eP[fr, None] * ef[fr, None]
        log['forehead_fit'] = dict(n=int(fr.sum()), e_brow=np.round(eb, 3).tolist())
    log['shell_move_mm'] = np.percentile(np.linalg.norm(Pn - Ps, axis=1) * 1000, [50, 95, 100]).round(1).tolist()
    for i, v in enumerate(bm.verts):
        v.co = V3(Pn[i])
        g = v[dl]; c = g.get(gi, 0.0)
        if c > 0:
            del g[gi]; g[hi_] = g.get(hi_, 0.0) + c
    if hc.get('forehead_fit'):     # (option) drop the inward-facing (underside) fold layers on the fitted forehead
        Cv = V3(C); frs = set(np.where(fr)[0].tolist()); inw = []
        for f in bm.faces:
            if sum(v.index in frs for v in f.verts) * 2 >= len(f.verts):
                f.normal_update()
                if f.normal.dot(f.calc_center_median() - Cv) < 0: inw.append(f)
        bmesh.ops.delete(bm, geom=inw, context='FACES_ONLY'); log['forehead_inward_dropped'] = len(inw)
    # folded brim layers (top + underside now on the same skull patch): merge near-coincident free verts, drop degenerate faces
    if hc['merge'] > 0:
        bm.verts.ensure_lookup_table(); fv = [bm.verts[i] for i in np.where(mv)[0]]
        bmesh.ops.remove_doubles(bm, verts=fv, dist=hc['merge'])
        bmesh.ops.dissolve_degenerate(bm, dist=1e-5, edges=bm.edges[:])
        log['shell_after_merge'] = dict(verts=len(bm.verts), faces=len(bm.faces))
    # subdivide once for paint resolution (deform weights + UVs interpolate)
    if hc.get('forehead_fit'):     # (option) per-vertex 'unmoved' amount (survives the subdivision) -> keep the scan normals there
        um = bm.verts.layers.float.new('unmoved'); mvd = np.linalg.norm(Pn - Ps, axis=1)
        kk = 1 - _ss(0.0005, 0.003, mvd)     # unmoved verts keep the scan normals (meets the body's shading)
        for i, v in enumerate(bm.verts): v[um] = float(kk[i])
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=hc.get('shell_cuts', 1), use_grid_fill=True)   # (option) 
    me = bpy.data.meshes.new('scalp'); bm.to_mesh(me); bm.free()
    ob = bpy.data.objects.new('scalp', me); bpy.context.scene.collection.objects.link(ob)
    if hc.get('forehead_fit') and me.has_custom_normals:
        # (option) the scan's custom normals keep the old fold creases on moved verts: auto normals there, scan normals where unmoved
        nv_ = len(me.vertices); li = np.zeros(len(me.loops), int); me.loops.foreach_get('vertex_index', li)
        cn = np.array([c.vector[:] for c in me.corner_normals]); scan = np.zeros((nv_, 3)); np.add.at(scan, li, cn)
        k = np.zeros(nv_); me.attributes['unmoved'].data.foreach_get('value', k)
        for o in bpy.context.scene.objects: o.select_set(False)
        ob.select_set(True); bpy.context.view_layer.objects.active = ob; bpy.ops.mesh.customdata_custom_splitnormals_clear()
        auto = np.array([v.normal[:] for v in me.vertices])
        scan /= np.maximum(np.linalg.norm(scan, axis=1), 1e-9)[:, None]
        n = auto * (1 - k[:, None]) + scan * k[:, None]; n /= np.maximum(np.linalg.norm(n, axis=1), 1e-9)[:, None]
        me.normals_split_custom_set_from_vertices([tuple(r) for r in n])
        me.attributes.remove(me.attributes['unmoved'])
        log['shell_normals'] = dict(unmoved=int((k > 0.5).sum()), verts=nv_)
    for g in body.vertex_groups: ob.vertex_groups.new(name=g.name)
    for m in body.data.materials: me.materials.append(m)
    return ob


def _cover(sh, G, hc):
    """(option) per shell vertex 0..1: is the hair layer G above it (ray outward from the skull centre, within 6 cm), smoothed/eroded"""
    me = sh.data; nv = len(me.vertices); Q = np.zeros(nv * 3); me.vertices.foreach_get('co', Q); Q = Q.reshape(-1, 3)
    bmg = bmesh.new(); bmg.from_mesh(G.data); bvg = BVHTree.FromBMesh(bmg)
    C = np.array(hc['ell_c']); cov = np.zeros(nv)
    for i in range(nv):
        d = V3(Q[i] - C).normalized(); co = bvg.ray_cast(V3(Q[i]) - d * 0.002, d, 0.06)[0]
        cov[i] = 1.0 if co is not None else 0.0
    bmg.free()
    E = np.array([[e.vertices[0], e.vertices[1]] for e in me.edges]); deg = np.bincount(E.ravel(), minlength=nv).astype(float)
    for it in range(hc.get('cover_smooth', 6)):
        acc = np.zeros(nv); np.add.at(acc, E[:, 0], cov[E[:, 1]]); np.add.at(acc, E[:, 1], cov[E[:, 0]])
        cov = 0.5 * cov + 0.5 * acc / np.maximum(deg, 1)
    return _ss(hc.get('cover_lo', 0.55), hc.get('cover_hi', 0.9), cov)


def paint_shell(sh, body, hc, hide, P, rgb, log, G=None):
    """vertex colours: body texture at the seam (verts shared with visible faces), skin below the painted hairline, short dark hair
    above it, soft fade between"""
    me = sh.data; nv = len(me.vertices)
    Q = np.zeros(nv * 3); me.vertices.foreach_get('co', Q); Q = Q.reshape(-1, 3)
    crgb, _ = _vert_rgb(sh)            # body texture through the copied UVs
    x, y, z = Q.T; cy = hc['ell_c'][1]
    az = np.arctan2(x, -(y - cy)); zhl = np.array([_pl(hc['hl'], a) for a in az])
    pal = _palette(body)
    skin = np.array(hc['skin_rgb'] or pal['skin'], float)
    hair = np.array(hc['hair_rgb'], float)
    rng = np.random.default_rng(3)
    nz = (rng.random(nv) - 0.5) * 2 * hc['noise']
    m = _ss(-hc['fade'], hc['fade'] * 0.5, z - zhl)        # 0 skin .. 1 hair
    stub = _ss(-hc['fade'] * 2.2, -hc['fade'] * 0.3, z - zhl) * 0.35    # trimmed edge: skin darkened toward the hairline
    if G is not None:      # (option) dark only under the hair layer; a faint shadow just outside it
        m = _cover(sh, G, hc); stub = np.zeros(nv); log['cover_frac'] = round(float(m.mean()), 3)
        if hc.get('side_hl'):   # (option) sides/back: one smooth painted hairline (hugs the ear top) instead of the ragged cover edge
            sh_ = np.array([_pl(hc['side_hl'], a) for a in az]); sd = _ss(0.75, 0.95, np.abs(az))
            band = _ss(sh_ - 0.0015, sh_ + 0.0035, z)
            m = m * (1 - sd) + np.maximum(m * band, 0.92 * band) * sd
    sk = skin * (1 - stub[:, None] * np.array([0.55, 0.6, 0.62]))
    col = sk * (1 - m[:, None]) + hair * (1 + nz[:, None]) * m[:, None]
    ax = np.abs(x); bt = hc['brow_t'] * np.clip(1.15 - (ax - 0.012) / 0.05, 0.35, 1.0)
    bz = hc['brow_z'] - 0.0015 + 0.003 * np.sin(np.clip((ax - 0.008) / 0.055, 0, 1) * math.pi)   # arch
    brow = _ss(0.006, 0.012, ax) * (1 - _ss(0.058, 0.066, ax)) * (1 - _ss(bz + bt - 0.001, bz + bt + 0.001, z)) * _ss(1.46, 1.47, z) * (y < -0.05)
    if hc.get('brow_tex'): brow = brow * 0.0      # (option) brows are painted per texel after the bake (_brow_tex)
    col = col * (1 - brow[:, None]) + np.array(hc['brow_rgb'])[None, :] * brow[:, None]
    # seam: verts on visible body faces keep the body texture exactly, blend over hc['seam']
    PB = P; vis = ~hide
    kd = KDTree(int(vis.sum())); idx = np.where(vis)[0]
    for k, i in enumerate(idx): kd.insert(PB[i], k)
    kd.balance()
    # boundary of the shell = verts whose nearest body vertex is visible (distance ~0)
    bnd = []
    for i in range(nv):
        co, k, d = kd.find(V3(Q[i]))
        if d < 1e-5: bnd.append(i)
    bnd = np.array(bnd, int); log['shell_seam_verts'] = int(len(bnd))
    kb = KDTree(len(bnd))
    for k, i in enumerate(bnd): kb.insert(Q[i], k)
    kb.balance()
    if hc.get('skin_diffuse'):
        # (option) skin = the body's own skin colours at the seam diffused across the shell (no flat palette patch / colour edge)
        sb = bnd[(crgb[bnd].mean(1) > hc.get('skin_seed_min', 105)) & (crgb[bnd, 0] > crgb[bnd, 2] + 15)]
        E = np.array([[e.vertices[0], e.vertices[1]] for e in me.edges]); deg = np.bincount(E.ravel(), minlength=nv).astype(float)
        D = np.tile(np.median(crgb[sb], 0), (nv, 1)); D[sb] = crgb[sb]
        for it in range(1500):
            acc = np.zeros((nv, 3)); np.add.at(acc, E[:, 0], D[E[:, 1]]); np.add.at(acc, E[:, 1], D[E[:, 0]])
            D = acc / np.maximum(deg, 1)[:, None]; D[sb] = crgb[sb]
        col = col + (D * hc.get('skin_gain', 1.0) - skin[None, :]) * (1 - m[:, None])
        log['skin_diffuse_seeds'] = int(len(sb))
    ws = np.zeros(nv); seamc = np.zeros((nv, 3))
    for i in range(nv):
        co, k, d = kb.find(V3(Q[i]))
        ws[i] = 1 - _ss(0, hc['seam'], np.array([d]))[0]; seamc[i] = crgb[bnd[k]]
    # only blend toward the body where the body is skin there (dark leftovers e.g. brows: keep our colour)
    ws = ws * _ss(90, 110, seamc.mean(1))     # dark body texels at the seam (brows, eye corners): keep our paint
    col = col * (1 - ws[:, None]) + seamc * ws[:, None]
    col = np.clip(col / 255, 0, 1) ** 2.2
    ca = me.color_attributes.new('hc', 'FLOAT_COLOR', 'POINT')
    ca.data.foreach_set('color', np.c_[col, m * (1 - ws)].ravel().astype(np.float32))     # alpha: painted-hair amount (streak noise in the bake)
    log['paint'] = dict(skin=skin.round(1).tolist(), hair=hair.tolist())


def curls(G, sh, hc, log):
    """G (the poofy graft, hair faces only) cut at hc['cut'] and compressed toward the scalp shell"""
    me = G.data; rgbG, _ = _vert_rgb(G); lum = rgbG.mean(1)
    P = np.array([v.co[:] for v in me.vertices]); cy = hc['ell_c'][1]
    bm = bmesh.new(); bm.from_mesh(me); bm.faces.ensure_lookup_table()
    kill = []
    for f in bm.faces:
        idx = [v.index for v in f.verts]; c = P[idx].mean(0); l = lum[idx].mean()
        az = math.atan2(c[0], -(c[1] - cy))
        chroma = (rgbG[idx, 0] - rgbG[idx, 2]).mean()
        if (l > 85 and chroma > 12) or c[2] < _pl(hc['cut'], az) + _cutn(az, c[0], hc): kill.append(f)
    bmesh.ops.delete(bm, geom=kill, context='FACES_ONLY'); bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
    # islands
    bm.faces.ensure_lookup_table(); seen = set(); small = []
    for f in bm.faces:
        if f.index in seen: continue
        st = [f]; comp = []; seen.add(f.index)
        while st:
            g = st.pop(); comp.append(g)
            for e in g.edges:
                for h in e.link_faces:
                    if h.index not in seen: seen.add(h.index); st.append(h)
        if len(comp) < hc.get('island_min', 200): small += comp
    bmesh.ops.delete(bm, geom=small, context='FACES_ONLY'); bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
    if hc.get('edge_clean'):     # (option) side/back hair edge: erode ragged peninsula faces, then smooth the open edge along itself
        ec = hc['edge_clean']; side = lambda co: abs(math.atan2(co[0], -(co[1] - cy))) > ec['az'] and co[2] < ec['zmax']
        top = lambda co: co[2] > ec.get('top_z', 9.0)      # quiff tips: open edges smoothed (spikes contract/round), no erosion
        ndel = 0
        for it in range(ec['erode']):
            pen = [f for f in bm.faces if sum(e.is_boundary for e in f.edges) >= 2 and side(f.calc_center_median())]
            if not pen: break
            ndel += len(pen); bmesh.ops.delete(bm, geom=pen, context='FACES_ONLY')
            bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
        bm.verts.ensure_lookup_table(); Pb = np.array([v.co[:] for v in bm.verts])
        nb = {}
        for v in bm.verts:
            if v.is_boundary and (side(v.co) or top(v.co)):
                js = [e.other_vert(v).index for e in v.link_edges if e.is_boundary]
                if len(js) == 2: nb[v.index] = js
        ii = np.array(list(nb), int); jj = np.array([nb[i] for i in ii], int).reshape(-1, 2)
        for it in range(ec['smooth']):
            if len(ii): Pb[ii] = 0.5 * Pb[ii] + 0.25 * (Pb[jj[:, 0]] + Pb[jj[:, 1]])
        for i in ii: bm.verts[i].co = V3(Pb[i])
        log['edge_clean'] = dict(eroded=ndel, smoothed=int(len(ii)))
    bm.verts.ensure_lookup_table()
    P = np.array([v.co[:] for v in bm.verts]); nv = len(P)
    E = np.array([[e.verts[0].index, e.verts[1].index] for e in bm.edges])
    # scalp radius along each vertex's ray from the skull centre
    bms = bmesh.new(); bms.from_mesh(sh.data); bvh = BVHTree.FromBMesh(bms)
    C = np.array(hc['ell_c']); U = P - C; r = np.linalg.norm(U, axis=1); U = U / r[:, None]
    rs = np.zeros(nv)
    e = ell_e(P, hc); rs_ell = r / e
    for i in range(nv):
        hit = bvh.ray_cast(V3(C + U[i] * (r[i] + 0.08)), V3(-U[i]), 0.2)[0]
        rs[i] = (hit - V3(C)).length if hit is not None else rs_ell[i]
    bms.free()
    h = r - rs
    deg = np.bincount(E.ravel(), minlength=nv).astype(float); H = h.copy()
    for it in range(hc['env_iter']):
        acc = np.zeros(nv); np.add.at(acc, E[:, 0], H[E[:, 1]]); np.add.at(acc, E[:, 1], H[E[:, 0]])
        H = 0.5 * H + 0.5 * acc / np.maximum(deg, 1)
    det = np.clip(h - H, -hc['dclip'], hc['dclip'])
    z = P[:, 2]; az = np.arctan2(P[:, 0], -(P[:, 1] - cy)); zc = np.array([_pl(hc['cut'], a) + _cutn(a, xx, hc) for a, xx in zip(az, P[:, 0])])
    zh = np.array([_pl(hc['hl'], a) for a in az])
    # thinner at the sides/back toward the hairline, full on top
    reg = 0.45 + 0.55 * _ss(0.0, 0.06, z - zh)
    T = hc['tlen'] * reg
    Hn = T * (1 - np.exp(-np.maximum(H, 0) / T))
    hn = Hn + hc['detail'] * det
    if not hc.get('compress', True): hn = h.copy()     # (option) keep the source's own length/shape
    if hc.get('spike'):      # (option) sharp quiff tips: thin tips standing far above the local envelope are pulled down (soft knee)
        sk, sg, szz = hc['spike']; d = hn - H; over = np.maximum(d - sk, 0) * (z > szz)
        hn = hn - over * (1 - sg); log['spike'] = dict(n=int((over > 0).sum()), max_mm=round(float(over.max() * 1000), 1))
    ramp = _ss(0.0, 0.014, z - zc)
    if hc.get('front_notuck'):   # (option) fringe strand tips over the forehead: no tuck into the skin (that left a dark fleck)
        fz = hc['front_notuck']; fnt = (np.abs(az) < 0.75) & (z < fz)
        ramp = np.where(fnt, 1.0, ramp)
    hn = np.maximum(hn, 0.0015) * ramp - hc['tuck'] * (1 - ramp)
    Pn = C + U * (rs + hn)[:, None]
    # open edges + 2 rings: into the scalp
    ring = {v.index: 0 for v in bm.verts if v.is_boundary}; fr = list(ring)
    for rr in (1, 2):
        nx = []
        for i in fr:
            for ed in bm.verts[i].link_edges:
                j = ed.other_vert(bm.verts[i]).index
                if j not in ring: ring[j] = rr; nx.append(j)
        fr = nx
    wr = {0: 1.0, 1: 0.6, 2: 0.25}
    for i, rr in ring.items():
        if hc.get('front_notuck') and fnt[i]: continue
        tgt = C + U[i] * (rs[i] - hc['tuck']); Pn[i] = Pn[i] * (1 - wr[rr]) + tgt * wr[rr]
    if hc.get('tip_blunt'):    # (option) sharp quiff tips (closed thin flakes): verts far from their neighbours' mean retract toward it
        tz, thr, nit = hc['tip_blunt']; nmv = 0
        for it in range(nit):
            acc = np.zeros_like(Pn); np.add.at(acc, E[:, 0], Pn[E[:, 1]]); np.add.at(acc, E[:, 1], Pn[E[:, 0]])
            Lp = acc / np.maximum(deg, 1)[:, None] - Pn; mag = np.linalg.norm(Lp, axis=1)
            sel = (Pn[:, 2] > tz) & (mag > thr); nmv = max(nmv, int(sel.sum()))
            Pn[sel] += 0.6 * Lp[sel]
        log['tip_blunt'] = nmv
    for i, v in enumerate(bm.verts): v.co = V3(Pn[i])
    bm.to_mesh(me); bm.free(); me.update()
    log['curls'] = dict(verts=nv, h_pct=np.percentile(h, [5, 50, 95]).round(4).tolist(), hn_pct=np.percentile(hn, [5, 50, 95]).round(4).tolist())
    return G


def weights_from(dst, src):
    """dst vertex groups = nearest src vertex's"""
    ps = np.array([v.co[:] for v in src.data.vertices]); kd = KDTree(len(ps))
    for i, p in enumerate(ps): kd.insert(p, i)
    kd.balance()
    for g in list(dst.vertex_groups): dst.vertex_groups.remove(g)
    names = {g.index: g.name for g in src.vertex_groups}; grp = {}
    for v in dst.data.vertices:
        j = kd.find(v.co)[1]
        for ge in src.data.vertices[j].groups:
            if ge.weight < 1e-4: continue
            nm = names[ge.group]
            if nm not in grp: grp[nm] = dst.vertex_groups.new(name=nm)
            grp[nm].add([v.index], ge.weight, 'REPLACE')


def bake_joined(sh, G, hc, name):
    """join shell (vertex colours) + curls (G texture), one UV + one texture"""
    gimg = None
    for nd in G.data.materials[0].node_tree.nodes:
        if nd.type == 'TEX_IMAGE': gimg = nd.image
    # flag attribute: 1 on shell
    for ob, f in ((sh, 1.0), (G, 0.0)):
        if 'hc' not in ob.data.color_attributes:
            ca = ob.data.color_attributes.new('hc', 'FLOAT_COLOR', 'POINT')
            ca.data.foreach_set('color', np.zeros(len(ob.data.vertices) * 4, np.float32))
        fa = ob.data.attributes.new('isshell', 'FLOAT', 'POINT'); fa.data.foreach_set('value', np.full(len(ob.data.vertices), f, np.float32))
        ob.data.uv_layers.active.name = 'src'
    sh.data.materials.clear(); G.data.materials.clear()
    mat = bpy.data.materials.new(name); mat.use_nodes = True; nt = mat.node_tree
    bsdf = nt.nodes['Principled BSDF']; bsdf.inputs['Roughness'].default_value = 0.85; out = nt.nodes['Material Output']
    sh.data.materials.append(mat); G.data.materials.append(mat)
    for o in bpy.context.scene.objects: o.select_set(False)
    sh.select_set(True); G.select_set(True); bpy.context.view_layer.objects.active = G
    for o in (sh, G):
        for m in list(o.modifiers): o.modifiers.remove(m)
    bpy.ops.object.join(); J = bpy.context.view_layer.objects.active; J.name = name; J.data.name = name
    me = J.data; nuv = me.uv_layers.new(name='bake'); me.uv_layers.active = nuv
    bpy.ops.object.mode_set(mode='EDIT'); bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.uv.smart_project(angle_limit=math.radians(66), island_margin=0.002); bpy.ops.object.mode_set(mode='OBJECT')
    img = bpy.data.images.new(name + '_tex', hc['tex'], hc['tex'], alpha=False)
    uvn = nt.nodes.new('ShaderNodeUVMap'); uvn.uv_map = 'src'
    stx = nt.nodes.new('ShaderNodeTexImage'); stx.image = gimg
    gain = nt.nodes.new('ShaderNodeMix'); gain.data_type = 'RGBA'; gain.blend_type = 'MULTIPLY'; gain.inputs['Factor'].default_value = 1.0
    gain.inputs[7].default_value = (*hc['gain'], 1)
    vc = nt.nodes.new('ShaderNodeVertexColor'); vc.layer_name = 'hc'
    fl = nt.nodes.new('ShaderNodeAttribute'); fl.attribute_name = 'isshell'
    mx = nt.nodes.new('ShaderNodeMix'); mx.data_type = 'RGBA'
    em = nt.nodes.new('ShaderNodeEmission'); tx = nt.nodes.new('ShaderNodeTexImage'); tx.image = img; nt.nodes.active = tx
    L = nt.links.new
    L(uvn.outputs['UV'], stx.inputs['Vector']); L(stx.outputs['Color'], gain.inputs[6]); L(gain.outputs[2], mx.inputs[6])
    # painted short hair: strand-like streaks (noise stretched along z, object space) scaled by the vertex alpha
    tc = nt.nodes.new('ShaderNodeTexCoord'); mp = nt.nodes.new('ShaderNodeMapping'); mp.inputs['Scale'].default_value = (hc['streak'][0], hc['streak'][0], hc['streak'][1])
    nz = nt.nodes.new('ShaderNodeTexNoise'); nz.inputs['Scale'].default_value = 1.0; nz.inputs['Detail'].default_value = 4.0
    mr = nt.nodes.new('ShaderNodeMapRange'); mr.inputs[1].default_value = 0.3; mr.inputs[2].default_value = 0.7   # MapRange float inputs: 1 from-min, 2 from-upper, 3 to-min, 4 to-upper
    mr.inputs[3].default_value = 1 - hc['streak'][2]; mr.inputs[4].default_value = 1 + hc['streak'][2]
    one = nt.nodes.new('ShaderNodeMix'); one.data_type = 'FLOAT'; one.inputs[2].default_value = 1.0
    vm = nt.nodes.new('ShaderNodeVectorMath'); vm.operation = 'SCALE'
    L(tc.outputs['Object'], mp.inputs['Vector']); L(mp.outputs['Vector'], nz.inputs['Vector']); L(nz.outputs['Fac'], mr.inputs['Value'])
    L(vc.outputs['Alpha'], one.inputs['Factor']); L(mr.outputs['Result'], one.inputs[3])
    L(vc.outputs['Color'], vm.inputs[0]); L(one.outputs[0], vm.inputs['Scale'])
    L(vm.outputs['Vector'], mx.inputs[7]); L(fl.outputs['Fac'], mx.inputs['Factor']); L(mx.outputs[2], em.inputs['Color']); L(em.outputs[0], out.inputs['Surface'])
    sc = bpy.context.scene; eng = sc.render.engine; sc.render.engine = 'CYCLES'; sc.cycles.samples = 1; sc.cycles.device = 'CPU'; sc.render.bake.margin = 8
    bpy.ops.object.bake(type='EMIT')
    if hc.get('brow_tex'): _brow_tex(nt, tx, img, em, tc, fl, mx, hc)
    if hc.get('hairzone'): _hairzone_tex(nt, tx, img, em, tc, fl, mx, hc, ob=J)
    sc.render.engine = eng
    for nd in (uvn, stx, gain, vc, fl, mx, em, tc, mp, nz, mr, one, vm): nt.nodes.remove(nd)
    L(tx.outputs['Color'], bsdf.inputs['Base Color']); L(bsdf.outputs[0], out.inputs['Surface'])
    me.uv_layers.remove(me.uv_layers['src']); me.uv_layers['bake'].name = 'UVMap'
    if hc.get('shell_matte'):     # (option) shell faces (skin/scalp) matte like the body (glTF specular 0, rough 1): the default
        # Principled specular made the repainted skin read as a pale patch next to the body in Godot/three; hair keeps a low sheen
        sp, rg = hc['shell_matte']; bsdf.inputs['Specular IOR Level'].default_value = sp; bsdf.inputs['Roughness'].default_value = rg
        m2 = mat.copy(); m2.name = name + '_skin'; b2 = m2.node_tree.nodes['Principled BSDF']
        b2.inputs['Specular IOR Level'].default_value = 0.0; b2.inputs['Roughness'].default_value = 1.0
        me.materials.append(m2); fl_ = np.zeros(len(me.vertices)); me.attributes['isshell'].data.foreach_get('value', fl_)
        mi = np.array([1 if fl_[list(pg.vertices)].min() > 0.5 else 0 for pg in me.polygons], np.int32)
        me.polygons.foreach_set('material_index', mi)
    me.color_attributes.remove(me.color_attributes['hc']); me.attributes.remove(me.attributes['isshell'])
    img.pack()
    return J


def _brow_tex(nt, tx, img, em, tc, fl, mx, hc):
    """(option) natural brows painted per texel: bake object position + shell flag, draw a tapered arched brow (lighter than the
    hair, soft edge, fine stroke variation) over the baked texture"""
    W = img.size[0]; L = nt.links.new; bt = hc['brow_tex']
    def bake_to(sock):
        im = bpy.data.images.new('tmp_bake', W, W, alpha=False, float_buffer=True); tx.image = im
        for l in list(em.inputs['Color'].links): nt.links.remove(l)
        L(sock, em.inputs['Color']); bpy.ops.object.bake(type='EMIT')
        a = np.zeros(W * W * 4, np.float32); im.pixels.foreach_get(a); bpy.data.images.remove(im); return a.reshape(W, W, 4)
    off = nt.nodes.new('ShaderNodeVectorMath'); off.operation = 'ADD'; off.inputs[1].default_value = (1.0, 1.0, 0.0)
    L(tc.outputs['Object'], off.inputs[0])
    pos = bake_to(off.outputs['Vector'])[:, :, :3] - np.array([1.0, 1.0, 0.0])
    shf = bake_to(fl.outputs['Fac'])[:, :, 0]
    nt.nodes.remove(off); tx.image = img
    for l in list(em.inputs['Color'].links): nt.links.remove(l)
    L(mx.outputs[2], em.inputs['Color'])
    x, y, z = pos[:, :, 0], pos[:, :, 1], pos[:, :, 2]; ax = np.abs(x)
    u = (ax - bt['x0']) / (bt['x1'] - bt['x0']); uc = np.clip(u, 0, 1)
    zc = bt['zc'] + bt['arch'] * np.sin(np.pi * np.clip(uc * 1.15, 0, 1)) + bt['tilt'] * uc
    th = bt['t'] * (1.0 - 0.5 * uc ** 1.5) * (0.75 + 0.25 * _ss(-0.02, 0.12, u))
    d = np.abs(z - zc) - th / 2
    m = 1 - _ss(-0.0006, 0.0008, d)
    m = m * _ss(-0.04, 0.06, u) * (1 - _ss(0.9, 1.04, u)) * (y < -0.045) * (shf > 0.5)
    stroke = 0.86 + 0.14 * np.sin(z * 5200 + 2.5 * np.sin(ax * 180)) * np.sin(ax * 700 + 1.3)    # fine hair strokes along the brow
    a = (m * bt['a'] * stroke)[:, :, None]
    px = np.zeros(W * W * 4, np.float32); img.pixels.foreach_get(px); px = px.reshape(W, W, 4)
    px[:, :, :3] = px[:, :, :3] * (1 - a) + (np.array(bt['rgb']) / 255.0)[None, None, :] * a
    img.pixels.foreach_set(px.ravel()); print('BROW texels', int((m > 0.5).sum()), flush=True)


def _poly_sd(Y, Z, poly):
    """signed distance (m, + inside) of points (Y, Z) to a closed polygon [(y, z), ...]"""
    Pq = np.array(poly, float); A = Pq; B = np.roll(Pq, -1, 0)
    d = np.full(Y.shape, np.inf); inside = np.zeros(Y.shape, bool)
    for (ay, az_), (by, bz) in zip(A, B):
        ey, ez = by - ay, bz - az_; L2 = ey * ey + ez * ez
        t = np.clip(((Y - ay) * ey + (Z - az_) * ez) / max(L2, 1e-12), 0, 1)
        d = np.minimum(d, np.hypot(Y - ay - t * ey, Z - az_ - t * ez))
        c = ((az_ > Z) != (bz > Z)) & (Y < (by - ay) * (Z - az_) / np.where(bz - az_ == 0, 1e-12, bz - az_) + ay)
        inside ^= c
    return np.where(inside, d, -d)


def hairzone_mask(pos, shf, hc):
    """(option) per-texel 0..1: shell scalp that is hair on the real head (decide it from reference photos) but the cover paint left skin:
    temple, short sideburn in front of the ear, above + behind the ear, nape under the graft edge; side-view (y, z) polygon minus the
    ear polygon, both sides; + an optional FRONT hairline (front_mask). Coordinates in the reference head frame."""
    z_ = hc['hairzone']; x, y, z = pos[..., 0], pos[..., 1], pos[..., 2]; ax = np.abs(x)
    yy = y + np.where(x > 0, z_.get('dy_l', 0.0), z_.get('dy_r', 0.0))      # per-side ear offset (asymmetric scan)
    wob = z_['wobble'] * (0.6 * np.sin(z * 2300 + 1.1) + 0.4 * np.sin(yy * 3100 + 0.3))   # fine irregular hairline, not a ruled edge
    if z_.get('strand'):    # instead of the fine sine sawtooth: slow wander + pseudo-random hair strokes along the edge
        wob = z_['wobble'] * (0.6 * np.sin(z * 330 + 1.1) + 0.4 * np.sin(yy * 790 + 0.3))
        k = np.floor((z - 0.5 * yy + 0.2) / z_['strand'][0]); r = np.modf(np.abs(np.sin(k * 78.233 + 1.7) * 43758.5453))[0]
        wob = wob - z_['strand'][1] * r ** 2
    sd = _poly_sd(yy, z, z_['poly']) + wob
    m = _ss(-z_['soft'], z_['soft'], sd)
    # sideburn (in front of the ear, yy < sb_y): its bottom fades out over soft_sb (the polygon reaches a little lower)
    m = m * np.where(yy < z_['sb_y'], _ss(z_['sb_z'] - z_['soft_sb'], z_['sb_z'] + z_['soft_sb'], z + wob), 1.0)
    ear = _poly_sd(yy, z, z_['ear'])
    m = m * (1 - _ss(-0.0008, 0.0008, ear))                                # never on the ear
    side = np.maximum(_ss(z_['ax'][0], z_['ax'][1], ax), _ss(0.045, 0.06, yy))    # sides only (+ the back of the head)
    m = m * side
    if z_.get('front'):     # (option) FRONT hairline: forehead + forehead corners above a photo hairline z(|x|)
        m = np.maximum(m, front_mask(pos, z_['front']))
    if z_.get('ledge'):     # (option) GEOMETRIC lift-off line: the protruding plateau above a measured ledge = hair (never the ear);
        lh, lf = ledge_mask(pos, z_['ledge'], both=True)     # the flush skin below it = skin (overrides the poly there)
        m = np.maximum(m * (1 - lf), lh * (1 - _ss(-0.0008, 0.0008, ear)))
    return m * (shf > 0.5)


def ledge_mask(pos, lg, both=False):
    """(option) per-texel 0..1: shell above the geometric lift-off line lg['l'|'r'] = [(az_deg, z_base, r_base)]
    (the base of the outward ledge where the hair volume stands off the face skin, measured from the surface). The edge sits dz above
    the base (the step face itself is hair); at the front/back ends of the measured span it rises by lg['rise'] (no colour blend:
    the hairline curves up into the front hairline / stops at the ear)."""
    x, y, z = pos[..., 0], pos[..., 1], pos[..., 2]
    az = np.degrees(np.arctan2(np.abs(x), -(y - lg['cy'])))
    out = np.zeros(z.shape); flush = np.zeros(z.shape)
    for side, sel in (('l', x > 0), ('r', x <= 0)):
        t = np.array(lg[side], float); zb = np.interp(az, t[:, 0], t[:, 1])
        k = _ss(lg['a_front'][0], lg['a_front'][1], az) * (1 - _ss(lg['a_back'][0], lg['a_back'][1], az))
        ze = zb + lg['dz'] + (1 - k) * lg['rise']
        m = _ss(-lg['soft'], lg['soft'], z - ze)
        if lg.get('shelf'):   # the ledge underside (a near-horizontal shelf, normal down) below z_base: hair where it stands out
            rb = np.interp(az, t[:, 0], t[:, 2]); r = np.hypot(x, y - lg['cy'])    # past the base radius (face skin below it)
            m = np.maximum(m, _ss(-lg['soft'], lg['soft'], r - rb - lg['shelf'][1]) * (z > zb - lg['shelf'][0]) * (k > 0.5))
        span = (az > t[0, 0] - 2) * (az < t[-1, 0] + 2)
        out = np.where(sel, m * span, out)
        # flush skin under the lift-off line in the full-strength span (k): continuous with the face, below the ledge
        flush = np.where(sel, (1 - m) * k * (z < zb + 0.002) * (z > zb - lg.get('flush_dz', 0.04)) * span, flush)
    return (out, flush) if both else out


def front_mask(pos, fr):
    """(option) per-texel 0..1 above the front hairline fr['hl'] = [(|x|, z), ...] (from reference photos; rounded down at the
    forehead corners into the side hairzone poly). Replaces the ray-cast cover edge there (a soft beige L 60-120 gradient, and skin-painted shell slivers poking out
    under the fringe). Only on the front of the head (y < fr['y'] ...), never below fr['zmin'] (brows / real forehead)."""
    x, y, z = pos[..., 0], pos[..., 1], pos[..., 2]; ax = np.abs(x)
    hl = np.array(fr['hl'], float); zf = np.interp(ax, hl[:, 0], hl[:, 1])
    # irregular, not ruled: slow wander (~1-2 cm) + fine hair strokes (pseudo-random length per ~0.6 mm strand) reaching down
    wob = fr['wobble'] * (0.6 * np.sin(x * 330 + 0.4) + 0.4 * np.sin(x * 790 + 2.2))
    k = np.floor((x + 0.2) / fr['strand'][0]); r = np.modf(np.abs(np.sin(k * 12.9898 + 4.1) * 43758.5453))[0]
    m = _ss(-fr['soft'], fr['soft'], z - zf + wob + fr['strand'][1] * r ** 2)
    return m * (1 - _ss(fr['y'][0], fr['y'][1], y)) * (z > fr['zmin'])


def _hairzone_tex(nt, tx, img, em, tc, fl, mx, hc, ob=None):
    """(option) paint the hair zone (hairzone_mask) on the baked shell texels: measured shell-hair colour + strand streaks"""
    W = img.size[0]; L = nt.links.new
    def bake_to(sock):
        im = bpy.data.images.new('tmp_bake', W, W, alpha=False, float_buffer=True); tx.image = im
        for l in list(em.inputs['Color'].links): nt.links.remove(l)
        L(sock, em.inputs['Color']); bpy.ops.object.bake(type='EMIT')
        a = np.zeros(W * W * 4, np.float32); im.pixels.foreach_get(a); bpy.data.images.remove(im); return a.reshape(W, W, 4)
    off = nt.nodes.new('ShaderNodeVectorMath'); off.operation = 'ADD'; off.inputs[1].default_value = (1.0, 1.0, 0.0)
    L(tc.outputs['Object'], off.inputs[0])
    pos = bake_to(off.outputs['Vector'])[:, :, :3] - np.array([1.0, 1.0, 0.0])
    shf = bake_to(fl.outputs['Fac'])[:, :, 0]
    nt.nodes.remove(off); tx.image = img
    for l in list(em.inputs['Color'].links): nt.links.remove(l)
    L(mx.outputs[2], em.inputs['Color'])
    px = np.zeros(W * W * 4, np.float32); img.pixels.foreach_get(px); px = px.reshape(W, W, 4)
    extra = face_ledge_mask(ob, W, pos, hc) if (ob is not None and hc['hairzone'].get('ledge')) else None
    px[:, :, :3], n = hairzone_paint(px[:, :, :3], pos, shf, hc, extra=extra)
    img.pixels.foreach_set(px.ravel()); print('HAIRZONE texels', n, flush=True)


def face_ledge_mask(ob, W, pos, hc):
    """(option, with ledge) per-texel 0/1 from the FACES (not the one baked position per texel): the scan's folded layers share
    UV texels (an inner temple-skin layer ~14 mm under the protruding plateau maps onto the same texels as the plateau), so the
    position bake paints those texels by whichever layer baked last. Every shell triangle classified hair by ledge_mask (any of its
    corners) marks the texels its UV triangle covers, if the texel's baked position is within 25 mm (the same local fold, never a
    far-away face)."""
    me = ob.data; me.calc_loop_triangles(); nt_ = len(me.loop_triangles)
    tl = np.zeros(nt_ * 3, np.int32); me.loop_triangles.foreach_get('loops', tl); tl = tl.reshape(-1, 3)
    tv = np.zeros(nt_ * 3, np.int32); me.loop_triangles.foreach_get('vertices', tv); tv = tv.reshape(-1, 3)
    nv = len(me.vertices); co = np.zeros(nv * 3); me.vertices.foreach_get('co', co); co = co.reshape(-1, 3)
    uv = np.zeros(len(me.loops) * 2); me.uv_layers.active.data.foreach_get('uv', uv); uv = uv.reshape(-1, 2)
    sh = np.ones(nv)
    if 'isshell' in me.attributes: me.attributes['isshell'].data.foreach_get('value', sh)
    else:   # (exported glb: shell = faces with the _skin material)
        ski = [i for i, m in enumerate(me.materials) if m and '_skin' in m.name]; pm = np.zeros(len(me.polygons), np.int32)
        me.polygons.foreach_get('material_index', pm); tp = np.zeros(nt_, np.int32); me.loop_triangles.foreach_get('polygon_index', tp)
        sh = None; tsh = np.isin(pm[tp], ski)
    if sh is not None: tsh = sh[tv].min(1) > 0.5
    lg = hc['hairzone']['ledge']; P = co[tv]                                  # (T, 3, 3)
    lm = ledge_mask(P.reshape(-1, 3), lg).reshape(-1, 3).max(1)
    sel = tsh & (lm > 0.5); P = P[sel]; U = uv[tl[sel]] * W - 0.5; cen = P.mean(1)
    out = np.zeros((W, W)); hit = 0
    lo = np.floor(U.min(1)).astype(int); hi = np.ceil(U.max(1)).astype(int); span = np.clip(hi - lo, 0, 8)
    for dy in range(9):
        for dx in range(9):
            ok = (dx <= span[:, 0]) & (dy <= span[:, 1]); qx = lo[:, 0] + dx; qy = lo[:, 1] + dy
            # point-in-triangle with a half-texel tolerance (barycentric in texel units)
            a, b, c = U[:, 0], U[:, 1], U[:, 2]; q = np.c_[qx, qy].astype(float)
            def ed(p0, p1):
                e = p1 - p0; n_ = np.hypot(e[:, 0], e[:, 1]) + 1e-9; return (e[:, 0] * (q[:, 1] - p0[:, 1]) - e[:, 1] * (q[:, 0] - p0[:, 0])) / n_
            s0, s1, s2 = ed(a, b), ed(b, c), ed(c, a); sg = np.sign(s0 + s1 + s2 + 1e-12)
            inside = (s0 * sg > -0.5) & (s1 * sg > -0.5) & (s2 * sg > -0.5)
            m = ok & inside & (qx >= 0) & (qx < W) & (qy >= 0) & (qy < W)
            near = np.linalg.norm(pos[qy[m], qx[m]] - cen[m], axis=1) < 0.025
            out[qy[m][near], qx[m][near]] = 1.0; hit += int(near.sum())
    print('HAIRZONE face_ledge tris', int(sel.sum()), 'texel hits', hit, 'texels', int(out.sum()), flush=True)
    return out


def hairzone_paint(rgb, pos, shf, hc, extra=None):
    """rgb: (H, W, 3) stored sRGB 0..1 texels; returns (painted rgb, #texels > .5). Hair = hc['hairzone']['rgb'] (the shell's own painted
    short hair / graft median) with fine strands running back-and-down (sideburn flow)"""
    z_ = hc['hairzone']; m = hairzone_mask(pos, shf, hc)
    if extra is not None: m = np.maximum(m, extra * (shf > 0.5))      # face_ledge_mask: folded layers sharing texels
    x, y, z = pos[..., 0], pos[..., 1], pos[..., 2]
    u = z * 0.85 - y * 0.5                                                 # across the strands
    st = 1 + z_['streak'] * (0.55 * np.sin(u * 2300 + 3 * np.sin(y * 260)) + 0.45 * np.sin(u * 5100 + 1.7 + 2 * np.sin(z * 410))) \
        * (0.55 + 0.45 * np.sin(y * 310 + z * 170 + 0.8))      # strand contrast varies (no regular corduroy)
    hair = (np.array(z_['rgb']) / 255.0)[None, None, :] * st[..., None]
    a = m[..., None]
    out = rgb * (1 - a) + hair * a
    if z_.get('graft_fix'):  # the few light/warm graft texels on the fringe lock edges (L > lmax, R > B): graft median
        gf = z_['graft_fix']; L = rgb.mean(-1) * 255; warm = (rgb[..., 0] - rgb[..., 2]) * 255 > gf['warm']
        g = (shf < 0.5) & np.isfinite(pos).all(-1) & (pos[..., 2] > 1.3)
        bad = g & (L > gf['lmax']) & warm & (y < gf['ymax'])
        med = np.median(rgb[g & (L < gf['lmax'])], 0) if (g & (L < gf['lmax'])).any() else np.array(z_['rgb']) / 255.0
        out[bad] = med; print('HAIRZONE graft_fix texels', int(bad.sum()), 'median', (med * 255).round(1).tolist(), flush=True)
    return out, int((m > 0.5).sum())


def build_trim(body, arm, G0, var, hc, log):
    """one variant (hc = VARIANT_DEFAULTS + variant data, already merged): scalp shell + compressed hair layer -> node <name>_<var>"""
    name = _S['name'] + '_' + var
    old = bpy.data.objects.get(name)
    if old: bpy.data.objects.remove(old, do_unlink=True)
    G = G0.copy(); G.data = G0.data.copy(); bpy.context.scene.collection.objects.link(G)
    for m in list(G.modifiers): G.modifiers.remove(m)
    G.parent = None
    hide, cw, P, rgb = trim_hide(body, hc)
    sh = build_shell(body, arm, hc, hide, cw, P, rgb, log)
    if hc.get('cover'):     # (option) paint the scalp dark only where the hair layer covers it -> needs the curls first
        curls(G, sh, hc, log); paint_shell(sh, body, hc, hide, P, rgb, log, G)
    else:
        paint_shell(sh, body, hc, hide, P, rgb, log)
        curls(G, sh, hc, log)
    if len(G.data.polygons) > hc['tris']:
        for o in bpy.context.scene.objects: o.select_set(False)
        G.select_set(True); bpy.context.view_layer.objects.active = G
        dc = G.modifiers.new('dc', 'DECIMATE'); dc.ratio = hc['tris'] / len(G.data.polygons); bpy.ops.object.modifier_apply(modifier='dc')
    weights_from(G, sh)
    J = bake_joined(sh, G, hc, name)
    J.parent = arm; md = J.modifiers.new('Armature', 'ARMATURE'); md.object = arm
    if 'hide_body_verts' in J: del J['hide_body_verts']
    J['hide_body_verts'] = _hide_keys(_S['PW'], hide)
    log['trim_' + var] = dict(hide=int(hide.sum()), tris=len(J.data.polygons))
    print('TRIM', var, json.dumps(log), flush=True)
    return J


def _skin_hair(ob, arm, regions, head_bone):
    """head_bone + optional blend regions [{bone, mask, w}] (numpy exprs of x, y, z in the reference head frame), applied in order,
    each taking at most the weight left over by the previous ones (e.g. back / nape hair follows the body's back-hair spring bones)"""
    me = ob.data; P = np.array([v.co[:] for v in me.vertices]); x, y, z = P[:, 0], P[:, 1], P[:, 2]
    env = dict(x=x, y=y, z=z); left = np.ones(len(P)); W = []
    for rg in regions or []:
        m = np.asarray(eval(rg.get('mask', 'x==x'), {'__builtins__': {}, 'np': np}, env), bool)
        w = np.clip(np.asarray(eval(rg.get('w', '1.0+0*x'), {'__builtins__': {}, 'np': np}, env), float), 0, 1) * m
        w = np.minimum(w, left); left = left - w; W.append((rg['bone'], w))
    for g in list(ob.vertex_groups): ob.vertex_groups.remove(g)
    for nm, w in [(head_bone, left)] + W:
        if nm not in arm.data.bones: continue
        g = ob.vertex_groups.new(name=nm)
        for i in np.where(w > 1e-4)[0]: g.add([int(i)], float(w[i]), 'REPLACE')
    for m in list(ob.modifiers): ob.modifiers.remove(m)
    ob.parent = arm; md = ob.modifiers.new('Armature', 'ARMATURE'); md.object = arm
    return P


def _resolve(p, base_dir):
    return p if os.path.isabs(p) or base_dir is None else os.path.normpath(os.path.join(base_dir, p))


def _head_frame(arm, hcfg):
    """Matrix world -> reference head frame (uniform scale + translation)"""
    hf = hcfg.get('head_frame') or {}
    hb, tb = hcfg.get('head_bone', 'Head'), hcfg.get('head_top_bone', 'HeadTop_End')
    bones = arm.data.bones
    anchor = np.array(hf['anchor'], float) if hf.get('anchor') else (np.array((arm.matrix_world @ bones[hb].head_local)[:]) if hb in bones else np.array(REF_ANCHOR))
    if hf.get('scale'): k = float(hf['scale'])
    elif hb in bones and tb in bones:
        k = (arm.matrix_world @ bones[tb].head_local - arm.matrix_world @ bones[hb].head_local).length / REF_HEAD_LEN
    else: k = 1.0
    ref = np.array(hf.get('ref_anchor', REF_ANCHOR), float)
    M = np.eye(4); M[:3, :3] /= k; M[:3, 3] = ref - anchor / k
    return Matrix(M.tolist()), k


def build(body, arm, hcfg, log=None, base_dir=None, only=None):
    """-> (graft object, [variant objects]). hcfg = the character config's `hair_variant` object."""
    log = log if log is not None else {}
    _need(hcfg, ('source', 'headwear_bone', 'hair_target'), '')
    hb = hcfg.get('head_bone', 'Head')
    if hcfg['headwear_bone'] not in body.vertex_groups: raise SystemExit('hair_variant: body has no vertex group %s' % hcfg['headwear_bone'])
    _S.clear(); _S.update(name=hcfg.get('node_name', 'hair_alt'), headwear_bone=hcfg['headwear_bone'], head_bone=hb)
    hc = {**GRAFT_DEFAULTS, **{k: v for k, v in hcfg.items() if k not in ('variants', 'blend_regions', 'head_frame')}}
    hc['source'] = _resolve(hc['source'], base_dir)
    # map the body into the reference head frame (exact identity when the head already matches it)
    T, k = _head_frame(arm, hcfg); ident = abs(k - 1) < 1e-9 and (np.abs(np.array(T)[:3, 3]) < 1e-9).all()
    nv = len(body.data.vertices); PW = np.zeros(nv * 3); body.data.vertices.foreach_get('co', PW); PW = PW.reshape(-1, 3)
    _S['PW'] = PW.copy(); log['head_frame'] = dict(scale=round(k, 5), identity=bool(ident))
    if not ident: body.data.transform(T); body.data.update()
    ob, extras = None, []
    try:
        ob = build_graft(body, arm, hc, log)
        P = _skin_hair(ob, arm, hcfg.get('blend_regions'), hb)
        x, y, z = P[:, 0], P[:, 1], P[:, 2]
        log['hair_graft'] = dict(src=os.path.basename(hc['source']), verts=len(P), tris=len(ob.data.polygons),
                                 bbox=[P.min(0).round(4).tolist(), P.max(0).round(4).tolist()],
                                 over_eyes_verts=int(((z < 1.497) & (y < -0.085) & (np.abs(x) < 0.075)).sum()))
        print('HAIR', json.dumps({kk: v for kk, v in log.items() if kk != 'rim_z'}), flush=True)
        variants = hcfg.get('variants') or {}
        ids = [v for v in variants if only is None or v in only]
        def vcfg(v):
            d = {**VARIANT_DEFAULTS, **{kk: vv for kk, vv in variants[v].items() if kk not in ('source', 'graft')}}
            _need(d, VARIANT_REQUIRED, '.variants.' + v)
            for kk in ('hl', 'cut', 'side_hl'):
                if d.get(kk) is not None: d[kk] = _pts(d[kk])
            return d
        extras += [build_trim(body, arm, ob, v, vcfg(v), log) for v in ids if not variants[v].get('source')]
        # variants with their own graft source: graft that head the same way, then trim it
        for v in ids:
            if not variants[v].get('source'): continue
            gname = 'hair_src_' + v
            G2 = build_graft(body, arm, {**hc, 'source': _resolve(variants[v]['source'], base_dir), '_name': gname,
                                         **(variants[v].get('graft') or {})}, log)
            extras.append(build_trim(body, arm, G2, v, vcfg(v), log))
            me2 = G2.data; bpy.data.objects.remove(G2, do_unlink=True); bpy.data.meshes.remove(me2)
    finally:
        if not ident:      # back to world: results by the inverse map, the body exactly as it was
            Ti = T.inverted()
            for o in [ob] + extras:
                if o is not None: o.data.transform(Ti); o.data.update()
            body.data.vertices.foreach_set('co', _S['PW'].ravel()); body.data.update()
    return ob, extras


def export(cfg, arm, body, hair, extras):
    for o in bpy.context.scene.objects: o.select_set(o in (arm, body, hair) or o in extras)
    bpy.ops.export_scene.gltf(filepath=cfg['out'], export_format='GLB', use_selection=True, export_animations=False,
                              export_skins=True, export_yup=True, export_apply=False, export_extras=True,
                              export_image_format='JPEG' if cfg.get('jpeg') else 'AUTO', export_jpeg_quality=92)


def main():
    a = sys.argv[sys.argv.index('--') + 1:]
    cpath = os.path.abspath(a[0]); base = os.path.dirname(cpath); cfg = json.load(open(cpath))
    for kk in ('out', 'out_blend'): cfg[kk] = _resolve(cfg[kk], base)
    only = a[a.index('--variants') + 1].split(',') if '--variants' in a else None
    bpy.ops.wm.open_mainfile(filepath=cfg['out_blend'])
    body = bpy.data.objects['body']; arm = next(o for o in bpy.data.objects if o.type == 'ARMATURE')
    log = {}
    hair, extras = build(body, arm, cfg['hair_variant'], log, base, only)
    if '--preview' in a:
        bpy.ops.wm.save_as_mainfile(filepath=a[a.index('--preview') + 1] + '.blend', copy=True)
    else:
        if only is not None: raise SystemExit('--variants is for previews only (the export must contain every variant)')
        export(cfg, arm, body, hair, extras)
        json.dump(log, open(os.path.splitext(cfg['out_blend'])[0] + '_hair_log.json', 'w'), indent=1)
        print('DONE', cfg['out'])


if __name__ == '__main__':
    main()
