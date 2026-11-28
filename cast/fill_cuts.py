"""Close the open holes rig.py leaves where it cut fused arm/body contact (e.g. hands resting in pockets, elbows touching the
waist in the scan) and holes left by a config "delete" mask. Called from rig.py after the bridge faces are deleted
(config "fill_cuts": true).

Per boundary loop (welded mesh, hole winding):
  - bowtie vertices (4+ boundary edges) are removed first by deleting the smaller face fan around them;
  - loop verts are classed arm / body by skin weight (arm-chain weight > 0.5). A pure loop is one patch. A mixed loop (arm and
    torso still joined by the shoulder web) is split into one patch per run, each closed by a chord, plus a small connector
    polygon through the run ends, so no patch ever spans arm and body (no strands);
  - patch = constrained Delaunay of the loop projected on its Newell plane + interior grid points; interior positions =
    biharmonic fill (boundary + outer ring fixed -> tangent continuity, no flat dent); weights = harmonic interpolation of the
    boundary weights (thigh patch -> UpLeg/Hips like the trousers around it), top-4;
  - texture: the main atlas is full, so patches get their own material 'patch' + texture (<out>_patch.png): each texel's 3D point
    takes the colour of the nearest same-side surface (inverse-distance over the 6 nearest samples of the original texture).
"""
import bpy, bmesh, math, numpy as np, mathutils
from mathutils import Vector
from mathutils.geometry import delaunay_2d_cdt
from mathutils.kdtree import KDTree


def _fans(v):
    fs = list(v.link_faces); idx = {f: i for i, f in enumerate(fs)}; par = list(range(len(fs)))
    def find(i):
        while par[i] != i: par[i] = par[par[i]]; i = par[i]
        return i
    for e in v.link_edges:
        lf = [f for f in e.link_faces if f in idx]
        if len(lf) == 2: par[find(idx[lf[0]])] = find(idx[lf[1]])
    g = {}
    for f in fs: g.setdefault(find(idx[f]), set()).add(f)
    return list(g.values())


def _boundary_degree(v): return sum(1 for e in v.link_edges if e.is_boundary)


def _cycles(bm):
    nxt = {}
    for e in bm.edges:
        if not e.is_boundary: continue
        f = e.link_faces[0]
        for l in f.loops:
            if l.edge == e: nxt[l.link_loop_next.vert] = l.vert   # hole order = reverse of the face order
    seen = set(); cyc = []
    for s in list(nxt):
        if s in seen: continue
        c = []; v = s
        while v not in seen and v in nxt:
            seen.add(v); c.append(v); v = nxt[v]
        if len(c) >= 3: cyc.append(c)
    return cyc


def _seg_inter(P):
    """True if the closed 2D polygon P self-intersects (non-adjacent edges)."""
    n = len(P); A = P; B = np.roll(P, -1, 0)
    for i in range(n):
        a, b = A[i], B[i]
        j = np.arange(n); ok = (j != i) & (j != (i + 1) % n) & (j != (i - 1) % n)
        c, d = A[ok], B[ok]
        def cr(o, p, q): return (p[..., 0] - o[..., 0]) * (q[..., 1] - o[..., 1]) - (p[..., 1] - o[..., 1]) * (q[..., 0] - o[..., 0])
        d1 = cr(c, d, a[None]); d2 = cr(c, d, b[None]); d3 = cr(a[None], b[None], c); d4 = cr(a[None], b[None], d)
        if np.any((d1 * d2 < 0) & (d3 * d4 < 0)): return True
    return False


def _inside(pts, poly):
    x, y = pts[:, 0], pts[:, 1]; ins = np.zeros(len(pts), bool)
    for i in range(len(poly)):
        x1, y1 = poly[i]; x2, y2 = poly[(i + 1) % len(poly)]
        c = ((y1 > y) != (y2 > y)) & (x < (x2 - x1) * (y - y1) / (y2 - y1 + 1e-30) + x1)
        ins ^= c
    return ins


def _dist_to_poly(pts, poly):
    A = poly; B = np.roll(poly, -1, 0); d = np.full(len(pts), 1e9)
    for a, b in zip(A, B):
        ab = b - a; t = np.clip(((pts - a) @ ab) / max(ab @ ab, 1e-18), 0, 1); d = np.minimum(d, np.linalg.norm(pts - (a + t[:, None] * ab), axis=1))
    return d


def _basis(n):
    n = n / np.linalg.norm(n); a = np.array([1.0, 0, 0]) if abs(n[0]) < 0.9 else np.array([0, 1.0, 0])
    t1 = np.cross(n, a); t1 /= np.linalg.norm(t1); t2 = np.cross(n, t1)
    return t1, t2, n


FAILS = []
DEBUG = False
def fill_cuts(ob, img, is_arm_group, out_prefix, log, tex_res=1024, min_perim=0.0):
    me = ob.data
    bm = bmesh.new(); bm.from_mesh(me)
    dl = bm.verts.layers.deform.verify(); uvl = bm.loops.layers.uv.active
    names = {g.index: g.name for g in ob.vertex_groups}
    armg = {i for i, n in names.items() if is_arm_group(n)}
    def armw(v): return sum(w for k, w in v[dl].items() if k in armg)
    # ---- colour sources: dense samples of the existing surface, classed arm/body ----
    W, H = img.size
    px = np.zeros(W * H * 4, np.float32); img.pixels.foreach_get(px); px = px.reshape(H, W, 4)
    S_P, S_C, S_A = [], [], []
    bcs = [(1 / 3, 1 / 3, 1 / 3), (2 / 3, 1 / 6, 1 / 6), (1 / 6, 2 / 3, 1 / 6), (1 / 6, 1 / 6, 2 / 3)]
    for f in bm.faces:
        if len(f.loops) != 3: continue
        cs = [l.vert.co for l in f.loops]; us = [l[uvl].uv for l in f.loops]
        fa = sum(armw(l.vert) for l in f.loops) / 3 > 0.5
        for b in bcs:
            p = cs[0] * b[0] + cs[1] * b[1] + cs[2] * b[2]; u = us[0] * b[0] + us[1] * b[1] + us[2] * b[2]
            xi = min(max(int((u.x % 1) * W), 0), W - 1); yi = min(max(int((u.y % 1) * H), 0), H - 1)
            S_P.append(p[:]); S_C.append(px[yi, xi, :3]); S_A.append(fa)
    S_P = np.array(S_P); S_C = np.array(S_C); S_A = np.array(S_A)
    kd = {}
    for side in (False, True):
        ids = np.where(S_A == side)[0]; t = KDTree(len(ids))
        for k, i in enumerate(ids): t.insert(S_P[i], k)
        t.balance(); kd[side] = (t, ids)
    patches = []; KILL = set()
    def newface(vv):
        try: return bm.faces.new(vv)
        except ValueError:
            ef = bm.faces.get(vv)
            if ef is not None: KILL.add(ef)   # a one-sided flap with the same verts: remove it, refill next pass
            return None
    nb_kill = 0
    for npass in range(5):
        # ---- bowties ----
        for it in range(20):
            bad = [v for v in bm.verts if _boundary_degree(v) > 2]
            if not bad: break
            kill = set()
            for v in bad:
                fans = sorted(_fans(v), key=len)
                for f in fans[:-1]: kill |= f
            bmesh.ops.delete(bm, geom=list(kill), context='FACES_ONLY'); nb_kill += len(kill)
            bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
        bm.verts.ensure_lookup_table(); bm.faces.ensure_lookup_table()
        # ---- loops -> polygons ----
        cycles = _cycles(bm)
        polys = []   # (list of BMVerts in hole order, side or None for connector)
        info = []
        for c in cycles:
            per = sum((c[i].co - c[(i + 1) % len(c)].co).length for i in range(len(c)))
            cls = [armw(v) > 0.5 for v in c]
            rec = dict(n=len(c), perim_cm=round(per * 100, 1), arm=int(sum(cls)), centre=[round(x, 3) for x in np.mean([v.co[:] for v in c], 0)])
            info.append(rec)
            if per < min_perim: continue
            if all(cls) or not any(cls):
                polys.append((c, cls[0])); continue
            # mixed: rotate so the cycle starts at a class change, split into runs
            k0 = next(i for i in range(len(c)) if cls[i] != cls[i - 1])
            c = c[k0:] + c[:k0]; cls = cls[k0:] + cls[:k0]
            runs = []; cur = [c[0]]
            for i in range(1, len(c)):
                if cls[i] == cls[i - 1]: cur.append(c[i])
                else: runs.append((cur, cls[i - 1])); cur = [c[i]]
            runs.append((cur, cls[-1]))
            conn = []
            for r, side in runs:
                if len(r) >= 3: polys.append((r, side))
                conn += [r[0]] if len(r) == 1 else [r[0], r[-1]]
            if len(conn) >= 3: polys.append((conn, None))
            rec['runs'] = [len(r) for r, _ in runs]
        if npass == 0: log['fill_loops_before'] = sorted(info, key=lambda r: -r['perim_cm'])
        # ---- fill ----
        KILL.clear()
        for verts, side in polys:
            P3 = np.array([v.co[:] for v in verts]); n = len(verts); c = P3.mean(0)
            nw = np.zeros(3)
            for i in range(n): nw += np.cross(P3[i] - c, P3[(i + 1) % n] - c)
            if n == 3:
                patches.append(dict(faces=[newface(list(verts))], inner=[], side=side, verts=verts)); continue
            cand = [nw]
            w_, v_ = np.linalg.eigh((P3 - c).T @ (P3 - c)); pn = v_[:, 0] * np.sign(v_[:, 0] @ nw if v_[:, 0] @ nw != 0 else 1)
            cand.append(pn)
            ok = None
            for nn in cand:
                t1, t2, nn = _basis(nn); Q = np.c_[(P3 - c) @ t1, (P3 - c) @ t2]
                area = 0.5 * np.sum(Q[:, 0] * np.roll(Q[:, 1], -1) - np.roll(Q[:, 0], -1) * Q[:, 1])
                if area > 0 and not _seg_inter(Q): ok = (t1, t2, nn, Q); break
            if ok is None:
                # fallback: centre fan (smoothing below relaxes it)
                cv = bm.verts.new(Vector(c)); fs = []
                for i in range(n):
                    fs.append(newface([verts[i], verts[(i + 1) % n], cv]))
                t1, t2, nn = _basis(nw)
                Q = np.c_[(P3 - c) @ t1, (P3 - c) @ t2]
                patches.append(dict(how='fan', faces=fs, inner=[cv], side=side, P2=np.vstack([Q, [[0, 0]]]), verts=verts + [cv], basis=(c, t1, t2)))
                continue
            t1, t2, nn, Q = ok
            h = float(np.median(np.linalg.norm(Q - np.roll(Q, -1, 0), axis=1)))
            lo, hi = Q.min(0), Q.max(0)
            gx, gy = np.meshgrid(np.arange(lo[0] + h / 2, hi[0], h), np.arange(lo[1] + h / 2, hi[1], h * 0.866))
            gx = gx + (np.arange(gx.shape[0])[:, None] % 2) * h / 2
            G = np.c_[gx.ravel(), gy.ravel()]
            G = G[_inside(G, Q)]; G = G[_dist_to_poly(G, Q) > 0.6 * h]
            # loop verts already joined by an existing (outside) edge: a Delaunay edge between them would get a 3rd face ->
            # put a Steiner point on that chord so the CDT splits it
            vi = {v: i for i, v in enumerate(verts)}; ST = []
            for i, v in enumerate(verts):
                for e in v.link_edges:
                    j = vi.get(e.other_vert(v))
                    if j is None or j <= i or (j - i) in (1, n - 1): continue
                    m2 = 0.5 * (Q[i] + Q[j])
                    if _inside(m2[None], Q)[0]: ST.append(m2)
            if ST:
                ST = np.array(ST)
                if len(G): G = G[np.min(np.linalg.norm(G[:, None] - ST[None], axis=2), 1) > 0.5 * h]
                G = np.vstack([G, ST]) if len(G) else ST
            allp = np.vstack([Q, G])
            res = delaunay_2d_cdt([Vector(p) for p in allp], [(i, (i + 1) % n) for i in range(n)], [], 1, 1e-9, True)
            ov, oe, of, oorig = res[0], res[1], res[2], res[3]
            vm = []; P2 = []; inner = []
            for k, co in enumerate(ov):
                src = [i for i in oorig[k] if i < n]
                if src: vm.append(verts[src[0]])
                else:
                    nv = bm.verts.new(Vector(c + co.x * t1 + co.y * t2)); vm.append(nv); inner.append(nv)
                P2.append((co.x, co.y))
            fs = []
            OV = np.array([(co.x, co.y) for co in ov])
            if len(of):   # the CDT output_type argument does not drop outside triangles here: keep those whose centroid is inside
                keep = _inside(np.array([OV[list(f)].mean(0) for f in of]), Q); of = [f for f, k in zip(of, keep) if k]
            for f in of:
                vv = [vm[i] for i in f]
                if len(set(vv)) < 3: continue
                fs.append(newface(vv))
            allv = list(dict.fromkeys(vm))
            p2 = {vm[k]: P2[k] for k in range(len(vm))}
            patches.append(dict(how='cdt%d' % len(of), faces=fs, inner=inner, side=side, verts=allv, p2=p2, basis=(c, t1, t2)))
        bm.verts.index_update(); bm.verts.ensure_lookup_table()
        cycles_left = len(cycles)
        if KILL:
            bmesh.ops.delete(bm, geom=[f for f in KILL if f.is_valid], context='FACES_ONLY')
            bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
        nm = sum(1 for e in bm.edges if len(e.link_faces) > 2)
        if DEBUG:
            fp = {}
            for k, pt in enumerate(patches):
                for f in pt['faces']:
                    if f is not None and f.is_valid: fp[f] = k
            from collections import Counter
            cnt = Counter()
            for e in bm.edges:
                if len(e.link_faces) > 2:
                    ks = tuple(sorted(set(fp.get(f, -1) for f in e.link_faces)))
                    cnt[ks] += 1
            shown = 0
            for e in bm.edges:
                if len(e.link_faces) > 2 and shown < 6:
                    for f in e.link_faces:
                        k = fp.get(f, -1)
                        if k >= 0:
                            vl = patches[k]['verts']; pos = [vl.index(v) if v in vl else -1 for v in e.verts]
                            print('   edge', pos, 'of', len(vl), 'inner?', [v in patches[k]['inner'] for v in e.verts], 'nfaces', len(e.link_faces), [len(f2.verts) for f2 in e.link_faces]); shown += 1
            for ks, c_ in cnt.most_common(8):
                print('  NM', c_, [(k, patches[k]['side'], len(patches[k]['verts']), patches[k].get('how')) if k >= 0 else 'orig' for k in ks])
        print('FILL pass', npass, 'nonmanifold', nm, 'loops', len(cycles), 'flaps removed', len(KILL))
        if not cycles: break
    log['fill_bowtie_faces_removed'] = nb_kill
    for pt in patches:
        pt['faces'] = [f for f in pt['faces'] if f is not None and f.is_valid]; pt['inner'] = [v for v in pt['inner'] if v.is_valid]
    bm.verts.index_update(); bm.verts.ensure_lookup_table()
    # ---- positions (biharmonic) + weights (harmonic) ----
    gnames = sorted(names)
    for pt in patches:
        inner = pt['inner']
        if not inner: continue
        pf = set(pt['faces']); I = list(inner); Iset = set(I)
        Bv = list(dict.fromkeys(v for f in pf for v in f.verts if v not in Iset))
        R = list(dict.fromkeys(u for v in Bv for e in v.link_edges for u in e.verts if u not in Iset and u not in Bv))
        allv = I + Bv + R; ix = {v: k for k, v in enumerate(allv)}; N = len(allv)
        L = np.zeros((len(I) + len(Bv), N))
        for r, v in enumerate(I + Bv):
            nb = [ix[u] for e in v.link_edges for u in e.verts if u != v and u in ix]
            L[r, ix[v]] = -1.0
            for j in nb: L[r, j] += 1.0 / len(nb)
        X = np.array([v.co[:] for v in allv]); ni = len(I)
        A = L[:, :ni]; b = -L[:, ni:] @ X[ni:]
        Xi = np.linalg.lstsq(A, b, rcond=None)[0]
        for v, p in zip(I, Xi): v.co = Vector(p)
        # weights: harmonic over the patch (interior rows only, boundary fixed)
        Wb = np.zeros((len(Bv), len(gnames)))
        for r, v in enumerate(Bv):
            for k, w in v[dl].items(): Wb[r, gnames.index(k)] = w
        Li = L[:ni]; LiI = Li[:, :ni]; LiB = Li[:, ni:ni + len(Bv)]
        Wi = np.linalg.solve(LiI, -LiB @ Wb) if ni else np.zeros((0, len(gnames)))
        Wi = np.clip(Wi, 0, None)
        for v, wrow in zip(I, Wi):
            top = np.argsort(-wrow)[:4]; top = [t for t in top if wrow[t] > 0.01]; s = sum(wrow[t] for t in top)
            d = v[dl]; d.clear()
            for t in top: d[gnames[t]] = float(wrow[t] / s)
    # ---- UVs + patch texture ----
    tex_px = []
    mats = me.materials
    base_mat = mats[0]
    pm = base_mat.copy(); pm.name = 'patch'
    me.materials.append(pm); pidx = len(me.materials) - 1
    rects = []
    for pt in patches:
        c, t1, t2 = pt.get('basis', (None, None, None))
        vs = list(dict.fromkeys(v for f in pt['faces'] for v in f.verts))
        if not vs: pt['uv2'] = {}; continue
        P3 = np.array([v.co[:] for v in vs])
        if c is None:
            cc = P3.mean(0); nw = np.zeros(3)
            for f in pt['faces']: nw += np.array(f.normal[:]) * f.calc_area()
            if np.linalg.norm(nw) < 1e-12: nw = np.array([0, 0, 1.0])
            c, t1, t2 = (cc,) + _basis(nw)[:2]
        Q = np.c_[(P3 - c) @ t1, (P3 - c) @ t2]
        pt['uv2'] = {v: Q[k] for k, v in enumerate(vs)}; pt['lo'] = Q.min(0); pt['size'] = np.ptp(Q, 0) + 1e-4
    # shelf packing with a common density (px per metre), shrink until it fits
    gut = 6
    dens = 1930.0
    while True:
        x = y = rowh = 0; ok = True
        for pt in sorted([p for p in patches if p.get('uv2')], key=lambda p: -p['size'][1]):
            w, hh = (pt['size'] * dens).astype(int) + 2 * gut
            if x + w > tex_res: x = 0; y += rowh; rowh = 0
            if y + hh > tex_res or w > tex_res: ok = False; break
            pt['rect'] = (x, y); x += w; rowh = max(rowh, hh)
        if ok: break
        dens *= 0.85
    log['fill_patch_px_per_m'] = round(dens, 1)
    T = np.zeros((tex_res, tex_res, 4), np.float32); T[..., 3] = 1; have = np.zeros((tex_res, tex_res), bool)
    for pt in patches:
        if not pt.get('uv2'): continue
        ox, oy = pt['rect']
        def uvof(v): q = (pt['uv2'][v] - pt['lo']) * dens + gut + np.array([ox, oy]); return q
        tree, ids = kd[bool(pt['side'])] if pt['side'] is not None else kd[False]
        # robust colour: dominant colour of the surface ring (<= 4 cm) around the hole; samples far from it (skin/cuff paint left
        # on the trouser by the fused hand) are ignored
        bverts = [v for v in pt['verts'] if v not in set(pt['inner'])]
        ring = set()
        for v in bverts[::max(1, len(bverts) // 60)]:
            for _, k, _ in tree.find_range(v.co, 0.04): ring.add(k)
        ring = np.array(sorted(ring)) if ring else np.zeros(0, int)
        med = np.median(S_C[ids[ring]], 0) if len(ring) else np.median(S_C[ids[:1]], 0)
        if len(ring):   # densest colour mode: median of the ring samples closest to the median
            dd = np.abs(S_C[ids[ring]] - med).max(1); med = np.median(S_C[ids[ring[dd <= np.percentile(dd, 60)]]], 0)
        pt['colour'] = [round(float(x) * 255) for x in med]
        for f in pt['faces']:
            f.material_index = pidx; f.smooth = True
            Q2 = np.array([uvof(l.vert) for l in f.loops]); P3 = np.array([l.vert.co[:] for l in f.loops])
            for l, q in zip(f.loops, Q2): l[uvl].uv = (q[0] / tex_res, q[1] / tex_res)
            x0, y0 = np.floor(Q2.min(0)).astype(int) - 1; x1, y1 = np.ceil(Q2.max(0)).astype(int) + 1
            xs, ys = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5); pp = np.c_[xs.ravel(), ys.ravel()]
            Tm = np.array([Q2[1] - Q2[0], Q2[2] - Q2[0]]).T
            if abs(np.linalg.det(Tm)) < 1e-12: continue
            lam = np.linalg.solve(Tm, (pp - Q2[0]).T).T; bc = np.c_[1 - lam.sum(1), lam]
            m = (bc >= -0.15).all(1)   # slight overdraw = gutter
            pp = pp[m]; bc = np.clip(bc[m], 0, 1); bc /= bc.sum(1, keepdims=True); X3 = bc @ P3
            pi = pp.astype(int); inb = (pi >= 0).all(1) & (pi < tex_res).all(1); pi = pi[inb]; X3 = X3[inb]
            tree_, ids_ = tree, ids
            for (a, b_), p in zip(pi, X3):
                if have[b_, a]: continue
                nn = tree_.find_n(Vector(p), 24)
                cols = np.array([S_C[ids_[k]] for _, k, _ in nn]); dd = np.array([d for _, _, d in nn])
                ok_ = np.abs(cols - med).max(1) < 0.16
                if ok_.sum() >= 2:
                    cols = cols[ok_][:8]; wts = 1.0 / (dd[ok_][:8] + 2e-3)
                    T[b_, a, :3] = (wts[:, None] * cols).sum(0) / wts.sum()
                else: T[b_, a, :3] = med
                have[b_, a] = True
    # dilate gutter
    for it in range(gut):
        nh = have.copy(); acc = np.zeros_like(T[..., :3]); cnt = np.zeros(have.shape)
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            sh = np.roll(np.roll(have, dy, 0), dx, 1); st = np.roll(np.roll(T[..., :3], dy, 0), dx, 1)
            acc += st * sh[..., None]; cnt += sh
        new = ~have & (cnt > 0); T[new, :3] = acc[new] / cnt[new][:, None]; have |= new
    pim = bpy.data.images.new(ob.name + '_patch', tex_res, tex_res, alpha=False)
    pim.pixels.foreach_set(T.ravel()); pim.filepath_raw = out_prefix + '_patch.png'; pim.file_format = 'PNG'; pim.save()
    pim2 = bpy.data.images.load(out_prefix + '_patch.png'); pim2.pack()
    for n_ in pm.node_tree.nodes:
        if n_.type == 'TEX_IMAGE': n_.image = pim2
    bm.normal_update()
    bm.to_mesh(me); bm.free(); me.update()
    # report
    bm = bmesh.new(); bm.from_mesh(me)
    nbe = sum(1 for e in bm.edges if e.is_boundary)
    left = []
    for c in _cycles(bm):
        left.append(round(100 * sum((c[i].co - c[(i + 1) % len(c)].co).length for i in range(len(c))), 1))
    bm.free()
    log['fill_patch_colours'] = [p.get('colour') for p in patches]; log['fill_patches'] = len(patches); log['fill_inner_verts'] = sum(len(p['inner']) for p in patches)
    log['fill_boundary_edges_after'] = nbe; log['fill_loops_after_cm'] = sorted(left, reverse=True)
    print('FAILS', len(FAILS), FAILS[:12])
    print('FILL patches', len(patches), 'boundary edges after', nbe, 'loops after', sorted(left, reverse=True)[:10])
    return pidx
