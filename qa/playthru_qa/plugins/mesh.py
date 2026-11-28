"""(h) mesh integrity: open boundaries / see-through faces, per character (plugin key 'mesh').

The pose file has no topology, so this reads each character's glb (character `extra.glb` in the pose file, else the project's
qa.mesh.glb template, e.g. "assets/characters/{id}.glb") and, for the skinned part, a baked animation clip (qa.mesh.anim_glob,
e.g. "assets/anim/{id}_*_song.glb"; node animation applied to the character's own skin; runtime IK on top is not included).
- static (rest): all primitives merged, welded by position (1e-5 m; glTF splits vertices at UV/material seams):
  boundary edges, open loops (holes, >= min_loop_cm perimeter), non-manifold edges (> 2 faces), flipped edges (two faces traverse
  the edge in the same direction = inconsistent winding -> a back face shows = see-through under backface culling).
- skinned (clip, skin_samples samples): linear blend skinning on the CPU; per sample the largest hole perimeter (holes open up when
  limbs move away), and strand edges (edge length > strand_ratio x rest and > rest + strand_grow_m = a face bridging two bones).
Thresholds: qa/thresholds.json "mesh" (WARN, FAIL). Standalone: python -m playthru_qa.plugins.mesh char.glb [anim.glb]
"""
import glob, json, os, struct, sys
import numpy as np

KEY = 'mesh'
RESULT_KEY = 'h_mesh'
MESH_TH = {'open_holes': (1, 3), 'min_loop_cm': 1.0, 'flipped_edges': (1, 50), 'nonmanifold_edges': (1, 50),
           'strand_edges': (20, 200), 'strand_ratio': 3.0, 'strand_grow_m': 0.03, 'skin_samples': 30}   # overwritten by configure()
ROOT = os.getcwd()          # project dir (relative report paths)
GLB_TMPL = None             # qa.mesh.glb, e.g. "assets/characters/{id}.glb"
ANIM_GLOB = None            # qa.mesh.anim_glob, e.g. "assets/anim/{id}_*_song.glb"
CT = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
NC = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4, 'MAT4': 16}
_CACHE = {}


def _st(v, th):
    return 'FAIL' if v >= th[1] else 'WARN' if v >= th[0] else 'PASS'


def load_glb(fn):
    b = open(fn, 'rb').read(); n = struct.unpack('<I', b[12:16])[0]; J = json.loads(b[20:20 + n])
    off = 20 + n; bl = struct.unpack('<I', b[off:off + 4])[0]; BIN = b[off + 8:off + 8 + bl]
    def acc(i):
        a = J['accessors'][i]; bv = J['bufferViews'][a['bufferView']]; dt = np.dtype(CT[a['componentType']]); k = NC[a['type']]
        o = bv.get('byteOffset', 0) + a.get('byteOffset', 0); st = bv.get('byteStride', 0) or dt.itemsize * k
        raw = np.frombuffer(BIN, np.uint8, count=st * (a['count'] - 1) + dt.itemsize * k, offset=o)
        out = np.lib.stride_tricks.as_strided(raw, (a['count'], dt.itemsize * k), (st, 1)).copy().view(dt).reshape(a['count'], k)
        if a.get('normalized') and dt != np.float32: out = out.astype(np.float32) / np.iinfo(dt).max
        return out
    return J, acc


def _q2m(q):
    x, y, z, w = q
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def _trs(nd):
    M = np.eye(4)
    if 'matrix' in nd: return np.array(nd['matrix']).reshape(4, 4).T
    S = np.diag(nd.get('scale', [1, 1, 1])); R = _q2m(nd.get('rotation', [0, 0, 0, 1]))
    M[:3, :3] = R @ S; M[:3, 3] = nd.get('translation', [0, 0, 0]); return M


def _globals(J, local):
    par = {}
    for i, nd in enumerate(J['nodes']):
        for c in nd.get('children', []): par[c] = i
    G = {}
    def g(i):
        if i not in G: G[i] = (g(par[i]) @ local[i]) if i in par else local[i]
        return G[i]
    for i in range(len(J['nodes'])): g(i)
    return G


def mesh_of(fn):
    J, acc = load_glb(fn)
    mi = next(i for i, nd in enumerate(J['nodes']) if 'mesh' in nd and 'skin' in nd)
    nd = J['nodes'][mi]; V, F, JT, WT = [], [], [], []; o = 0
    for p in J['meshes'][nd['mesh']]['primitives']:
        a = p['attributes']; P = acc(a['POSITION']); V.append(P)
        F.append(acc(p['indices']).reshape(-1, 3).astype(np.int64) + o); o += len(P)
        JT.append(acc(a['JOINTS_0']).astype(int)); WT.append(acc(a['WEIGHTS_0']).astype(np.float64))
    V = np.vstack(V).astype(np.float64); F = np.vstack(F); JT = np.vstack(JT); WT = np.vstack(WT)
    sk = J['skins'][nd['skin']]; IBM = acc(sk['inverseBindMatrices']).reshape(-1, 4, 4).transpose(0, 2, 1)
    return dict(J=J, V=V, F=F, JT=JT, WT=WT, joints=sk['joints'], IBM=IBM)


def topology(m):
    V, F = m['V'], m['F']
    q = np.round(V / 1e-5).astype(np.int64); _, first, inv = np.unique(q, axis=0, return_index=True, return_inverse=True); inv = inv.ravel()
    Fw = inv[F]; Fw = Fw[(Fw[:, 0] != Fw[:, 1]) & (Fw[:, 1] != Fw[:, 2]) & (Fw[:, 2] != Fw[:, 0])]
    D = np.concatenate([Fw[:, [0, 1]], Fw[:, [1, 2]], Fw[:, [2, 0]]])
    E = np.sort(D, 1); ue, ec = np.unique(E, axis=0, return_counts=True)
    _, dc = np.unique(D, axis=0, return_counts=True)
    bnd = ue[ec == 1]
    # loops = connected components of boundary edges (union-find)
    par = {}
    def fd(a):
        while par.setdefault(a, a) != a: par[a] = par[par[a]]; a = par[a]
        return a
    for a, b in bnd: par[fd(a)] = fd(b)
    Vw = V[first]; loops = {}
    for a, b in bnd: loops.setdefault(fd(a), []).append((a, b))
    L = []
    for es in loops.values():
        es = np.array(es); vs = np.unique(es)
        per = float(np.linalg.norm(Vw[es[:, 0]] - Vw[es[:, 1]], axis=1).sum())
        L.append(dict(edges=es, verts=vs, perim_cm=round(100 * per, 2)))
    L.sort(key=lambda r: -r['perim_cm'])
    return dict(inv=inv, first=first, Vw=Vw, Fw=Fw, edges=ue, boundary_edges=int(len(bnd)), nonmanifold_edges=int((ec > 2).sum()),
                flipped_edges=int((dc > 1).sum()), loops=L)


def configure(cfg):
    global MESH_TH, ROOT, GLB_TMPL, ANIM_GLOB
    MESH_TH = dict(MESH_TH); MESH_TH.update(cfg.th('mesh')); ROOT = cfg.project_dir
    s = cfg.section('mesh'); GLB_TMPL = cfg.path(s.get('glb')) if s.get('glb') else None
    ANIM_GLOB = cfg.path(s.get('anim_glob')) if s.get('anim_glob') else None


def anim_clip(cid):
    if not ANIM_GLOB: return None
    c = sorted(glob.glob(ANIM_GLOB.format(id=cid)))
    return c[0] if c else None


def scene(chars, props, d, ctx):
    return {RESULT_KEY: check_meshes(chars, d)}


def skinned_samples(m, anim_fn, n=30):
    J, acc = load_glb(anim_fn); Jc = m['J']
    name2c = {nd.get('name'): i for i, nd in enumerate(Jc['nodes'])}
    tracks = {}; t1 = 0.0
    for a in J.get('animations', [])[:1]:
        for ch in a['channels']:
            s = a['samplers'][ch['sampler']]; nm = J['nodes'][ch['target']['node']].get('name')
            if nm not in name2c: continue
            ti = acc(s['input'])[:, 0].astype(np.float64); vo = acc(s['output']).astype(np.float64); t1 = max(t1, ti[-1])
            tracks.setdefault(name2c[nm], {})[ch['target']['path']] = (ti, vo)
    base = [dict(nd) for nd in Jc['nodes']]
    for t in np.linspace(0, t1, n):
        local = []
        for i, nd in enumerate(base):
            nd2 = dict(nd)
            for path, (ti, vo) in tracks.get(i, {}).items():
                k = int(np.clip(np.searchsorted(ti, t) - 1, 0, len(ti) - 1)); k2 = min(k + 1, len(ti) - 1)
                u = 0.0 if k2 == k else float(np.clip((t - ti[k]) / (ti[k2] - ti[k]), 0, 1))
                v = vo[k] * (1 - u) + vo[k2] * u
                if path == 'rotation': v = v / np.linalg.norm(v)
                nd2[path] = list(v)
            nd2.pop('matrix', None) if any(p in nd2 for p in ('translation', 'rotation', 'scale')) and 'matrix' in nd else None
            local.append(_trs(nd2))
        G = _globals(Jc, local)
        Mj = np.stack([G[j] @ m['IBM'][k] for k, j in enumerate(m['joints'])])
        yield float(t), Mj


def check_character(cid, glb, n=None, anim=None):
    n = n or int(MESH_TH.get('skin_samples', 30))
    key = (glb, os.path.getmtime(glb))
    if key in _CACHE: return _CACHE[key]
    m = mesh_of(glb); T = topology(m)
    mt = MESH_TH['min_loop_cm']; holes = [l for l in T['loops'] if l['perim_cm'] >= mt]
    jn = [m['J']['nodes'][j].get('name') for j in m['joints']]
    def bone_of(vs):
        idx = T['first'][vs]; w = np.zeros(len(jn))
        np.add.at(w, m['JT'][idx].ravel(), m['WT'][idx].ravel())
        return [jn[k] for k in np.argsort(-w)[:2] if w[k] > 0]
    r = dict(glb=glb, boundary_edges=T['boundary_edges'], open_loops=len(T['loops']), open_holes=len(holes),
             nonmanifold_edges=T['nonmanifold_edges'], flipped_edges=T['flipped_edges'],
             holes=[dict(perim_cm=h['perim_cm'], centre=[round(float(x), 3) for x in T['Vw'][h['verts']].mean(0)], bones=bone_of(h['verts']))
                    for h in holes[:10]],
             hole_perim_total_cm=round(sum(h['perim_cm'] for h in holes), 1))
    an = anim or anim_clip(cid)
    if an:
        idx = T['first']; P0 = m['V'][idx]; JT = m['JT'][idx]; WT = m['WT'][idx]; WT = WT / np.maximum(WT.sum(1, keepdims=True), 1e-9)
        E = T['edges']; L0 = np.linalg.norm(P0[E[:, 0]] - P0[E[:, 1]], axis=1) + 1e-6
        Ph = np.c_[P0, np.ones(len(P0))]; worst = dict(n=-1); hp = 0.0
        for t, Mj in skinned_samples(m, an, n):
            Pt = np.zeros((len(P0), 3))
            for k in range(4): Pt += WT[:, k:k + 1] * np.einsum('nij,nj->ni', Mj[JT[:, k]], Ph)[:, :3]
            Lt = np.linalg.norm(Pt[E[:, 0]] - Pt[E[:, 1]], axis=1); ratio = Lt / L0
            sm = (ratio > MESH_TH['strand_ratio']) & (Lt - L0 > MESH_TH['strand_grow_m']); ns = int(sm.sum())
            if ns > worst['n']: worst = dict(n=ns, t_clip=round(t, 3), max_grow_cm=round(100 * float((Lt - L0).max()), 1),
                                             at=[round(float(x), 3) for x in P0[E[sm, 0]].mean(0)] if ns else None)
            for h in holes:
                es = h['edges']; hp = max(hp, float(np.linalg.norm(Pt[es[:, 0]] - Pt[es[:, 1]], axis=1).sum()) * 100)
        r['skinned'] = dict(clip=os.path.relpath(an, ROOT), samples=n, strand_edges_worst=worst['n'], strand_t_clip=worst.get('t_clip'),
                            max_edge_grow_cm=worst.get('max_grow_cm'), strand_at_rest_pos=worst.get('at'), max_hole_perim_cm=round(hp, 1))
    else: r['skinned'] = None
    st = [_st(r['open_holes'], MESH_TH['open_holes']), _st(r['flipped_edges'], MESH_TH['flipped_edges']),
          _st(r['nonmanifold_edges'], MESH_TH['nonmanifold_edges'])]
    if r['skinned']: st.append(_st(r['skinned']['strand_edges_worst'], MESH_TH['strand_edges']))
    r['status'] = 'FAIL' if 'FAIL' in st else 'WARN' if 'WARN' in st else 'PASS'
    h3 = st[:3]; r['holes_status'] = 'FAIL' if 'FAIL' in h3 else 'WARN' if 'WARN' in h3 else 'PASS'
    r['strands_status'] = st[3] if len(st) > 3 else '-'
    _CACHE[key] = r
    return r


def check_meshes(chars, d):
    out = {}
    for C in chars:
        cid = C.id if hasattr(C, 'id') else C
        ex = (d.get('characters', {}).get(cid, {}) or {}).get('extra') or {}
        glb = ex.get('glb') if isinstance(ex, dict) and ex.get('glb') else (GLB_TMPL.format(id=cid) if GLB_TMPL else None)
        if not glb or not os.path.exists(glb): out[cid] = dict(status='SKIP', note=f'no glb {glb or "(qa.mesh.glb not set)"}'); continue
        try: out[cid] = check_character(cid, glb)
        except Exception as e: out[cid] = dict(status='ERROR', note=repr(e))
    return out


def md(R):
    M = R.get('h_mesh')
    if not M: return []
    L = ['## (h) mesh integrity: open holes / see-through faces (character glb + baked song clip)', '',
         '| character | status | open holes >= 1 cm (total perim cm) | boundary edges | flipped / non-manifold edges | skinned: worst hole perim cm, strand edges (> 3x and > +3 cm) @clip t, max edge growth cm |',
         '|---|---|---|---|---|---|']
    for cid, r in M.items():
        if 'open_holes' not in r: L.append(f"| {cid} | {r['status']} | {r.get('note')} | | | |"); continue
        s = r.get('skinned') or {}
        L.append(f"| {cid} | {r['status']} (holes {r['holes_status']}, strands {r['strands_status']}) | {r['open_holes']} ({r['hole_perim_total_cm']}) | {r['boundary_edges']} | {r['flipped_edges']} / {r['nonmanifold_edges']} | "
                 f"{s.get('max_hole_perim_cm', '-')}, {s.get('strand_edges_worst', '-')} @{s.get('strand_t_clip', '-')}, {s.get('max_edge_grow_cm', '-')} |")
    for cid, r in M.items():
        if r.get('holes'): L.append(f"- {cid} biggest holes: " + '; '.join(f"{h['perim_cm']} cm at {h['centre']} ({'/'.join(h['bones'])})" for h in r['holes'][:5]))
    return L + ['']


def compare_rows(Rs, labs):
    names = sorted(set(h for r in Rs for h in (r.get("h_mesh") or {})))
    L = []
    for h in names:
        def cell(r):
            q = (r.get('h_mesh') or {}).get(h)
            return '-' if not q or 'open_holes' not in q else f"holes {q['holes_status']} {q['open_holes']} / bnd {q['boundary_edges']} / flip {q['flipped_edges']}"
        L.append(f'| {h} mesh holes (h) | ' + ' | '.join(cell(r) for r in Rs) + ' |')
    return L


if __name__ == '__main__':
    if len(sys.argv) < 2: sys.exit('usage: python -m playthru_qa.plugins.mesh character.glb [anim_clip.glb]')
    fn = sys.argv[1]; cid = os.path.basename(fn).split('.')[0]
    r = check_character(cid, fn, anim=sys.argv[2] if len(sys.argv) > 2 else None)
    print(json.dumps(r, indent=None, default=str)[:1500])
