"""check_pose.py: test-pose shots of a rigged character glb (imports the EXPORTED glb, as an engine would); contact.py assembles them.
usage: blender -b --python check_pose.py -- char.glb out_dir name
Row 1: rest front / side / back (textured). Row 2: test pose (left arm overhead, right arm guitar-like bend + finger curl,
left hip flexed + knee 95 deg, right knee 50 deg, spine twist, head tilt): front, q34, side, + dominant-bone colour map (rest)."""
import bpy, sys, math, mathutils, os
from mathutils import Vector as V3, Matrix
a = sys.argv[sys.argv.index('--') + 1:]
src, od, name = a[0], a[1], a[2]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=src)
sc = bpy.context.scene
arm = [o for o in sc.objects if o.type == 'ARMATURE'][0]
body = [o for o in sc.objects if o.type == 'MESH'][0]
sc.render.engine = 'BLENDER_EEVEE_NEXT'; R = 640; sc.render.resolution_x = 448; sc.render.resolution_y = R
w = bpy.data.worlds.new('w'); sc.world = w; w.use_nodes = True; w.node_tree.nodes['Background'].inputs[0].default_value = (0.75, 0.75, 0.74, 1)
sun = bpy.data.objects.new('sun', bpy.data.lights.new('sun', 'SUN')); sc.collection.objects.link(sun); sun.data.energy = 2.0
sun.rotation_euler = (math.radians(50), 0, math.radians(-30))
cam = bpy.data.objects.new('cam', bpy.data.cameras.new('cam')); sc.collection.objects.link(cam); sc.camera = cam
cam.data.type = 'ORTHO'; cam.data.ortho_scale = 2.1; cam.data.clip_end = 100
def shot(fn, d, c=V3((0, 0, 0.85)), S=2.1):
    d = V3(d).normalized(); cam.data.ortho_scale = S; cam.location = c + d * 10
    cam.rotation_euler = (-d).to_track_quat('-Z', 'Y').to_euler()
    sc.render.filepath = os.path.join(od, fn); bpy.ops.render.render(write_still=True)
shots = []
for v, d in (('front', (0, -1, 0)), ('side', (1, 0, 0)), ('back', (0, 1, 0))):
    shot(f'{name}_rest_{v}.png', d); shots.append(f'{name}_rest_{v}.png')
# pose
bpy.context.view_layer.objects.active = arm; bpy.ops.object.mode_set(mode='POSE')
PB = arm.pose.bones
def rot(bn, axis, deg):
    pb = PB.get(bn)
    if pb is None: return
    bpy.context.view_layer.update()
    h = arm.matrix_world @ pb.head
    Rm = Matrix.Translation(h) @ Matrix.Rotation(math.radians(deg), 4, V3(axis)) @ Matrix.Translation(-h)
    pb.matrix = arm.matrix_world.inverted() @ Rm @ arm.matrix_world @ pb.matrix
    bpy.context.view_layer.update()
rot('Spine1', (0, 0, 1), 15); rot('Head', (1, 0, 0), -12)
rot('LeftArm', (0, 1, 0), -115)                 # raise left arm overhead
rot('LeftForeArm', (0, 1, 0), -25)
rot('RightArm', (1, 0, 0), 45); rot('RightArm', (0, 1, 0), -20)
rot('RightForeArm', (1, 0, 0), 80)
def curl(side, deg):
    # curl about the axis perpendicular to the finger and the hand's across direction (index1 -> pinky1)
    bpy.context.view_layer.update()
    if f'{side}HandIndex1' not in PB or f'{side}HandPinky1' not in PB: return
    i1 = arm.matrix_world @ PB[f'{side}HandIndex1'].head; p1 = arm.matrix_world @ PB[f'{side}HandPinky1'].head
    acr = (i1 - p1).normalized()
    for f in ('Index', 'Middle', 'Ring', 'Pinky'):
        for i in (1, 2, 3):
            pb = PB.get(f'{side}Hand{f}{i}')
            if pb: rot(pb.name, acr, deg)
    for i in (2, 3):
        pb = PB.get(f'{side}HandThumb{i}')
        if pb: rot(pb.name, acr, deg * 0.5)
curl('Right', 50); curl('Left', 50)
rot('LeftUpLeg', (1, 0, 0), 70); rot('LeftLeg', (1, 0, 0), -95)
rot('RightUpLeg', (1, 0, 0), 25); rot('RightLeg', (1, 0, 0), -50)
bpy.ops.object.mode_set(mode='OBJECT')
for v, d in (('front', (0, -1, 0)), ('q34', (0.7, -0.7, 0)), ('side', (1, 0, 0))):
    shot(f'{name}_pose_{v}.png', d); shots.append(f'{name}_pose_{v}.png')
for sd, dv in (('L', (0.3, -1, 0.1)), ('R', (-1, -0.4, 0.2))):
    hb = PB.get(('Left' if sd == 'L' else 'Right') + 'HandMiddle1') or PB.get(('Left' if sd == 'L' else 'Right') + 'Hand')
    shot(f'{name}_pose_hand{sd}.png', dv, c=(arm.matrix_world @ hb.head), S=0.3); shots.append(f'{name}_pose_hand{sd}.png')
# dominant-bone colour map (posed q34 first, then rest)
import colorsys, random
me = body.data
gnames = {g.index: g.name for g in body.vertex_groups}
random.seed(3); cols = {}
for g in body.vertex_groups:
    cols[g.name] = colorsys.hsv_to_rgb(random.random(), 0.8, 1.0)
ca = me.color_attributes.new('dom', 'BYTE_COLOR', 'POINT')
for v in me.vertices:
    if v.groups:
        g = max(v.groups, key=lambda x: x.weight); c = cols[gnames[g.group]]
        ca.data[v.index].color = (*c, 1)
mt = bpy.data.materials.new('dom'); mt.use_nodes = True
at = mt.node_tree.nodes.new('ShaderNodeVertexColor'); at.layer_name = 'dom'
em = mt.node_tree.nodes.new('ShaderNodeEmission')
mt.node_tree.links.new(at.outputs[0], em.inputs[0]); mt.node_tree.links.new(em.outputs[0], mt.node_tree.nodes['Material Output'].inputs[0])
me.materials.clear(); me.materials.append(mt)
shot(f'{name}_pose_bones_q34.png', (0.7, -0.7, 0)); shots.append(f'{name}_pose_bones_q34.png')
for pb in PB: pb.matrix_basis = Matrix.Identity(4)
bpy.context.view_layer.update()
shot(f'{name}_bones_front.png', (0, -1, 0)); shots.append(f'{name}_bones_front.png')
shot(f'{name}_bones_back.png', (0, 1, 0)); shots.append(f'{name}_bones_back.png')
print('SHOTS', ' '.join(shots))
