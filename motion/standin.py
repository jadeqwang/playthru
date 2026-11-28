# Blender 4.5 headless: a 1.6 m Mixamo-named stand-in character (A-pose, arbitrary bone rolls to exercise the rest-independence of
# retarget.py), box mesh skinned rigidly (left side blue, right side red, centre grey, yellow nose). Exports glTF Y-up, facing +Z.
# Synthetic test content: use it to test retargeting / engines without any real character.
#   blender -b --python motion/standin.py -- --out OUT/standin.glb [--height 1.6] [--tpose] [--roll 0.7]
import bpy, bmesh, math, sys, argparse
from mathutils import Vector, Matrix

ap = argparse.ArgumentParser(); ap.add_argument('--out', required=True); ap.add_argument('--height', type=float, default=1.6)
ap.add_argument('--tpose', action='store_true'); ap.add_argument('--roll', type=float, default=0.7)
a = ap.parse_args(sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else [])
bpy.ops.wm.read_factory_settings(use_empty=True)
k = a.height / 1.6
F = -1  # Blender forward (glTF +Z) = -Y
J = {   # head positions (m, Blender Z-up) for a 1.6 m figure
    'Hips': (0, 0, 0.92), 'Spine': (0, 0.0, 0.99), 'Spine1': (0, 0.0, 1.09), 'Spine2': (0, 0.0, 1.20), 'Neck': (0, 0.01, 1.37),
    'Head': (0, 0.0, 1.45), 'HeadTop_End': (0, 0.0, 1.60),
}
for s, sx in (('Left', 1), ('Right', -1)):
    J[s + 'UpLeg'] = (0.085 * sx, 0.0, 0.85); J[s + 'Leg'] = (0.09 * sx, -0.01, 0.46); J[s + 'Foot'] = (0.095 * sx, 0.02, 0.075)
    J[s + 'ToeBase'] = (0.10 * sx, -0.11, 0.022); J[s + 'Toe_End'] = (0.10 * sx, -0.18, 0.022)
    J[s + 'Shoulder'] = (0.035 * sx, 0.0, 1.32); sh = Vector((0.17 * sx, 0.0, 1.32)); J[s + 'Arm'] = tuple(sh)
    ang = 0 if a.tpose else math.radians(45); d = Vector((math.cos(ang) * sx, 0, -math.sin(ang)))
    el = sh + 0.27 * d; wr = el + 0.24 * d; J[s + 'ForeArm'] = tuple(el); J[s + 'Hand'] = tuple(wr); J[s + 'HandMiddle1'] = tuple(wr + 0.09 * d)
    J[s + 'HandMiddle4'] = tuple(wr + 0.17 * d)
PAR = {'Spine': 'Hips', 'Spine1': 'Spine', 'Spine2': 'Spine1', 'Neck': 'Spine2', 'Head': 'Neck', 'HeadTop_End': 'Head'}
for s in ('Left', 'Right'):
    PAR.update({s + 'UpLeg': 'Hips', s + 'Leg': s + 'UpLeg', s + 'Foot': s + 'Leg', s + 'ToeBase': s + 'Foot', s + 'Toe_End': s + 'ToeBase',
                s + 'Shoulder': 'Spine2', s + 'Arm': s + 'Shoulder', s + 'ForeArm': s + 'Arm', s + 'Hand': s + 'ForeArm', s + 'HandMiddle1': s + 'Hand',
                s + 'HandMiddle4': s + 'HandMiddle1'})
CH = {}
for c, p in PAR.items(): CH.setdefault(p, []).append(c)
MAINCH = {'Hips': 'Spine', 'Spine2': 'Neck', 'Head': 'HeadTop_End'}
arm = bpy.data.armatures.new('Armature'); ob = bpy.data.objects.new('Armature', arm); bpy.context.scene.collection.objects.link(ob)
bpy.context.view_layer.objects.active = ob; bpy.ops.object.mode_set(mode='EDIT')
order = ['Hips'] + [n for n in J if n != 'Hips']
for i, n in enumerate(order):
    eb = arm.edit_bones.new(n); eb.head = Vector(J[n]) * k
    kids = CH.get(n, []); c = MAINCH.get(n, kids[0] if kids else None)
    if c: eb.tail = Vector(J[c]) * k
    else: eb.tail = eb.head + (eb.head - Vector(J[PAR[n]]) * k).normalized() * 0.04
    if (eb.tail - eb.head).length < 1e-3: eb.tail = eb.head + Vector((0, 0, 0.05))
    eb.roll = a.roll * ((i * 37) % 11 - 5) / 5.0   # arbitrary rolls
for n, p in PAR.items(): arm.edit_bones[n].parent = arm.edit_bones[p]
bpy.ops.object.mode_set(mode='OBJECT')
# mesh: a box per bone (head -> tail of its main child), rigid weights
me = bpy.data.meshes.new('Body'); mo = bpy.data.objects.new('Body', me); bpy.context.scene.collection.objects.link(mo)
bm = bmesh.new(); groups = []
W = {'Hips': 0.13, 'Spine': 0.12, 'Spine1': 0.13, 'Spine2': 0.14, 'Neck': 0.05, 'Head': 0.09, 'Shoulder': 0.045, 'Arm': 0.045, 'ForeArm': 0.038,
     'Hand': 0.03, 'UpLeg': 0.07, 'Leg': 0.052, 'Foot': 0.04, 'ToeBase': 0.04}
mats = []
for nm, col in (('L', (0.2, 0.35, 0.9, 1)), ('R', (0.9, 0.25, 0.2, 1)), ('C', (0.75, 0.75, 0.72, 1)), ('F', (0.95, 0.85, 0.2, 1))):
    m = bpy.data.materials.new(nm); m.diffuse_color = col; mats.append(m); me.materials.append(m)
segs = []
for n in J:
    key = n.replace('Left', '').replace('Right', '')
    if key not in W: continue
    hd = Vector(J[n]) * k; kids = CH.get(n, []); c = MAINCH.get(n, kids[0] if kids else None)
    if n == 'Hips': tl = Vector(J['Spine']) * k; hd = hd - Vector((0, 0, 0.1)) * k
    elif key == 'Hand': tl = Vector(J[n.replace('Hand', 'HandMiddle4')]) * k
    else: tl = Vector(J[c]) * k
    segs.append((n, hd, tl, W[key] * k, 0 if n.startswith('Left') else 1 if n.startswith('Right') else 2))
vg_index = {}
verts_of = []
for n, hd, tl, w, mi in segs:
    d = tl - hd; L = d.length; z = d.normalized(); x = z.cross(Vector((0, 1, 0)) if abs(z.y) < 0.9 else Vector((1, 0, 0))).normalized(); y = z.cross(x)
    if n.endswith('Foot') or n.endswith('ToeBase'): x = Vector((1, 0, 0)); y = z.cross(x).normalized(); x = y.cross(z).normalized()
    hw = w; hh = w * (0.55 if 'Foot' in n or 'Toe' in n else 1.0); vs = []
    for zz in (0.0, 1.0):
        for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            vs.append(bm.verts.new(hd + d * zz + x * sx * hw + y * sy * hh))
    for f in ((0, 1, 2, 3), (7, 6, 5, 4), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)):
        fc = bm.faces.new([vs[i] for i in f]); fc.material_index = mi
    verts_of.append((n, vs))
    if n == 'Head':   # a nose so facing is visible
        nb = hd + Vector((0, -1, 0)) * w * 1.0 + Vector((0, 0, 0.05)) * k; ns = []
        for sx, sz in ((-1, -1), (1, -1), (1, 1), (-1, 1)): ns.append(bm.verts.new(nb + Vector((sx * 0.015, 0, sz * 0.015)) * k))
        tip = bm.verts.new(nb + Vector((0, -0.05, 0)) * k); fc = bm.faces.new(ns); fc.material_index = 3
        for i in range(4): f2 = bm.faces.new([ns[i], ns[(i + 1) % 4], tip]); f2.material_index = 3
        verts_of.append((n, ns + [tip]))
bm.verts.index_update(); VI = [(n, [v.index for v in vs]) for n, vs in verts_of]
bm.to_mesh(me); bm.free()
for n, ids in VI:
    g = mo.vertex_groups.get(n) or mo.vertex_groups.new(name=n)
    g.add(ids, 1.0, 'REPLACE')
mo.parent = ob; md = mo.modifiers.new('Armature', 'ARMATURE'); md.object = ob
bpy.ops.object.select_all(action='SELECT')
bpy.ops.export_scene.gltf(filepath=a.out, export_format='GLB', export_animations=False, export_yup=True, use_selection=False)
print('STANDIN', a.out)
