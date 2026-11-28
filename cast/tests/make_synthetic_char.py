"""Synthetic test character (Blender headless): a featureless 1.6 m humanoid made with a skin modifier over a stick skeleton
(A-pose arms, separate fingers block, feet), voxel-remeshed into one closed surface, smart-UV unwrapped and painted with a generated
texture (torso / legs / skin colour bands), exported as glb. No scan, no likeness: geometry is generated from the numbers below.
Matches cast/examples/char_a.json landmarks.

usage: blender -b --python cast/tests/make_synthetic_char.py -- OUT.glb
"""
import bpy, bmesh, sys, math
from mathutils import Vector

out = sys.argv[sys.argv.index('--') + 1]
bpy.ops.wm.read_factory_settings(use_empty=True)
# stick skeleton (Blender Z-up, facing -Y, left = +X): point -> (position, skin radius)
P = {'pelvis': ((0, 0, 0.90), 0.13), 'chest': ((0, 0, 1.15), 0.14), 'neck': ((0, 0, 1.36), 0.05), 'head': ((0, 0, 1.47), 0.10),
     'crown': ((0, 0, 1.56), 0.06)}
E = [('pelvis', 'chest'), ('chest', 'neck'), ('neck', 'head'), ('head', 'crown')]
for s, sx in (('L', 1), ('R', -1)):
    a = math.radians(45); d = Vector((math.cos(a) * sx, 0, -math.sin(a)))
    sh = Vector((0.17 * sx, 0, 1.31)); el = sh + 0.27 * d; wr = el + 0.24 * d; tip = wr + 0.17 * d
    P.update({s + 'clav': ((0.05 * sx, 0, 1.31), 0.05), s + 'sh': (tuple(sh), 0.05), s + 'el': (tuple(el), 0.04), s + 'wr': (tuple(wr), 0.03),
              s + 'tip': (tuple(tip), 0.022), s + 'hip': ((0.09 * sx, 0, 0.86), 0.075), s + 'kn': ((0.10 * sx, 0, 0.47), 0.055),
              s + 'an': ((0.11 * sx, 0.0, 0.09), 0.045), s + 'toe': ((0.11 * sx, -0.16, 0.03), 0.035)})
    E += [('chest', s + 'clav'), (s + 'clav', s + 'sh'), (s + 'sh', s + 'el'), (s + 'el', s + 'wr'), (s + 'wr', s + 'tip'),
          ('pelvis', s + 'hip'), (s + 'hip', s + 'kn'), (s + 'kn', s + 'an'), (s + 'an', s + 'toe')]
names = list(P)
me = bpy.data.meshes.new('stick'); me.from_pydata([P[n][0] for n in names], [(names.index(a), names.index(b)) for a, b in E], [])
ob = bpy.data.objects.new('body', me); bpy.context.scene.collection.objects.link(ob)
bpy.context.view_layer.objects.active = ob; ob.select_set(True)
sk = ob.modifiers.new('skin', 'SKIN')
for i, n in enumerate(names):
    r = P[n][1]; ob.data.skin_vertices[0].data[i].radius = (r, r)
ob.data.skin_vertices[0].data[names.index('pelvis')].use_root = True
sub = ob.modifiers.new('sub', 'SUBSURF'); sub.levels = 2
bpy.ops.object.modifier_apply(modifier='skin'); bpy.ops.object.modifier_apply(modifier='sub')
rm = ob.modifiers.new('rm', 'REMESH'); rm.mode = 'VOXEL'; rm.voxel_size = 0.008; bpy.ops.object.modifier_apply(modifier='rm')
bpy.ops.object.mode_set(mode='EDIT'); bpy.ops.mesh.select_all(action='SELECT')
bpy.ops.uv.smart_project(angle_limit=1.15, island_margin=0.01); bpy.ops.object.mode_set(mode='OBJECT')
# texture: colour by height band, painted per texel via the UV map (generated, 512 px)
W = 512; img = bpy.data.images.new('char_tex', W, W); px = [0.5] * (W * W * 4)
uv = ob.data.uv_layers.active.data
cols = lambda z: (0.85, 0.7, 0.6) if z > 1.33 else (0.2, 0.45, 0.75) if z > 0.88 else (0.3, 0.3, 0.32) if z > 0.12 else (0.9, 0.9, 0.9)
for poly in ob.data.polygons:
    z = poly.center.z; c = cols(z)
    if abs(poly.center.x) > 0.45: c = (0.85, 0.7, 0.6)   # hands
    for li in poly.loop_indices:
        u, v = uv[li].uv; x = min(W - 1, max(0, int(u * W))); y = min(W - 1, max(0, int(v * W)))
        for dx in (-2, -1, 0, 1, 2):
            for dy in (-2, -1, 0, 1, 2):
                xx = min(W - 1, max(0, x + dx)); yy = min(W - 1, max(0, y + dy)); k = (yy * W + xx) * 4
                px[k:k + 4] = [c[0], c[1], c[2], 1.0]
img.pixels = px; img.pack()
mt = bpy.data.materials.new('char_mat'); mt.use_nodes = True
tx = mt.node_tree.nodes.new('ShaderNodeTexImage'); tx.image = img
mt.node_tree.links.new(tx.outputs[0], mt.node_tree.nodes['Principled BSDF'].inputs['Base Color'])
ob.data.materials.append(mt)
bpy.ops.export_scene.gltf(filepath=out, export_format='GLB', export_yup=True)
print('SYNTHETIC', out, len(ob.data.vertices), 'verts')
