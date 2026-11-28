#!/usr/bin/env python3
"""texfix_voxpaint.py: project paint edits made on a VOXEL version of a character back onto the textured mesh's texture.

Use case: the character was voxelised (e.g. for a voxel-look engine), an artist repainted some voxels (canon fixes: a logo, eye
whites, a removed stripe), and the textured glb must get the same fixes. Only texels whose surface point maps to a voxel that the
edit CHANGED (occupied in both grids, max RGB difference > --thresh) are repainted, with the edited voxel colour.

usage: python3 -I texfix_voxpaint.py MESH.glb RAW_VOX.npz EDITED_VOX.npz OUT_TEXTURE.png
           [--thresh 12] [--dilate 2] [--exclude "EXPR"] [--align bbox|none]
  *.npz: occ (X,Y,Z bool), rgb (X,Y,Z,3 uint8); EDITED also voxel_size (m) and origin (3,) in the voxeliser's frame.
  --align bbox: the voxeliser placed the mesh with its bbox centre x/z and min y at the grid frame origin (as most voxelisers that
    'drop the model on the floor' do); none: mesh coordinates are already in the grid frame.
  --exclude: numpy expression over voxel index grids xx, yy, zz (broadcast) of voxels never repainted, e.g. a prop zone rebuilt as
    geometry: "(yy>=480)&(zz<=50)".
Needs numpy, trimesh, Pillow. The output texture replaces the mesh's base-colour texture (cast config "texture").
"""
import argparse
import numpy as np


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('mesh'); ap.add_argument('raw'); ap.add_argument('edited'); ap.add_argument('out')
    ap.add_argument('--thresh', type=int, default=12); ap.add_argument('--dilate', type=int, default=2)
    ap.add_argument('--exclude', default=None); ap.add_argument('--align', default='bbox', choices=['bbox', 'none'])
    a = ap.parse_args()
    import trimesh
    from PIL import Image
    raw = np.load(a.raw); new = np.load(a.edited)
    vs = float(new['voxel_size']); org = np.asarray(new['origin'], float)
    occ = new['occ']
    ch = occ & raw['occ'] & (np.abs(new['rgb'].astype(int) - raw['rgb'].astype(int)).max(-1) > a.thresh)
    X, Y, Z = occ.shape
    if a.exclude:
        xx = np.arange(X)[:, None, None]; yy = np.arange(Y)[None, :, None]; zz = np.arange(Z)[None, None, :]
        ch &= ~eval(a.exclude, {'__builtins__': {}, 'np': np}, dict(xx=xx, yy=yy, zz=zz))
    print('changed voxels', int(ch.sum()))
    chd = ch.copy()
    for _ in range(a.dilate):
        c2 = chd.copy()
        for ax in range(3):
            for s in (1, -1): c2 |= np.roll(chd, s, axis=ax)
        chd = c2
    sc = trimesh.load(a.mesh); geo = list(sc.geometry.values())[0]
    M = sc.graph.get(sc.graph.nodes_geometry[0])[0]
    V = trimesh.transformations.transform_points(geo.vertices, M); F = geo.faces; UV = geo.visual.uv
    mat = geo.visual.material
    img = np.array(mat.baseColorTexture.convert('RGB')) if getattr(mat, 'baseColorTexture', None) is not None else np.array(mat.image.convert('RGB'))
    TH, TW = img.shape[:2]; out = img.copy()
    mn, mx = V.min(0), V.max(0)
    off = np.array([0.5 * (mn[0] + mx[0]), mn[1], 0.5 * (mn[2] + mx[2])]) if a.align == 'bbox' else np.zeros(3)
    def idx(P): return np.floor((P - off - org) / vs).astype(int)
    cen = V[F].mean(1); ci = np.clip(idx(cen), 0, np.array([X - 1, Y - 1, Z - 1]))
    sel = np.where(chd[ci[:, 0], ci[:, 1], ci[:, 2]])[0]
    print('faces', len(sel), 'of', len(F))
    offs = np.array([(i, j, k) for i in range(-2, 3) for j in range(-2, 3) for k in range(-2, 3)]); offs = offs[np.argsort((offs ** 2).sum(1))]
    RGBN = new['rgb']; PX = []; PP = []
    for f in sel:
        t = UV[F[f]] * [TW, TH]; t[:, 1] = TH - t[:, 1]   # uv -> pixel (v flipped)
        x0, y0 = np.floor(t.min(0)).astype(int); x1, y1 = np.ceil(t.max(0)).astype(int)
        xs, ys = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5); p = np.stack([xs.ravel(), ys.ravel()], 1)
        A, B, C = t; T = np.array([B - A, C - A]).T
        if abs(np.linalg.det(T)) < 1e-12: continue
        l = np.linalg.solve(T, (p - A).T).T; w = np.c_[1 - l.sum(1), l]
        ok = (w >= -0.02).all(1)
        if not ok.any(): continue
        PX.append(p[ok].astype(int)); PP.append(w[ok] @ V[F[f]])
    if not PX:
        Image.fromarray(out).save(a.out); print('nothing to repaint'); return
    PX = np.concatenate(PX); PP = np.concatenate(PP)
    ok = (PX[:, 0] >= 0) & (PX[:, 0] < TW) & (PX[:, 1] >= 0) & (PX[:, 1] < TH); PX = PX[ok]; PP = PP[ok]
    I = idx(PP); done = np.zeros(len(I), bool); hitch = np.zeros(len(I), bool); col = np.zeros((len(I), 3), np.uint8)
    for o in offs:   # nearest occupied voxel of the edited grid
        q = I + o; inb = (q >= 0).all(1) & (q[:, 0] < X) & (q[:, 1] < Y) & (q[:, 2] < Z) & ~done
        qq = q[inb]; oc = occ[qq[:, 0], qq[:, 1], qq[:, 2]]
        ids = np.where(inb)[0][oc]; qq = qq[oc]
        done[ids] = True; c_ = ch[qq[:, 0], qq[:, 1], qq[:, 2]]; hitch[ids[c_]] = True; col[ids[c_]] = RGBN[qq[c_, 0], qq[c_, 1], qq[c_, 2]]
    out[PX[hitch, 1], PX[hitch, 0]] = col[hitch]
    print('texels', len(PX), 'repainted', int(hitch.sum()))
    Image.fromarray(out).save(a.out)


if __name__ == '__main__':
    main()
