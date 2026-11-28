"""inspect_glb.py (Blender headless): print objects, dimensions, parents, mesh stats, bbox, bones and images of a glb as Blender imports it.
usage: blender -b --python inspect_glb.py -- IN.glb"""
import bpy, sys
argv = sys.argv[sys.argv.index('--') + 1:]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=argv[0])
for o in bpy.data.objects:
    print(o.name, o.type, tuple(round(v, 3) for v in o.dimensions), [round(v, 3) for v in o.location], o.parent.name if o.parent else None)
    if o.type == 'MESH':
        print('  verts', len(o.data.vertices), 'faces', len(o.data.polygons), 'mats', [m.name for m in o.data.materials],
              'vcols', [a.name for a in o.data.color_attributes], 'uv', [u.name for u in o.data.uv_layers])
        ws = [o.matrix_world @ v.co for v in o.data.vertices]
        print('  bbox', [round(min(w[i] for w in ws), 3) for i in range(3)], [round(max(w[i] for w in ws), 3) for i in range(3)])
    if o.type == 'ARMATURE':
        for b in o.data.bones: print('   bone', b.name, [round(v, 3) for v in b.head_local], b.parent.name if b.parent else None)
for im in bpy.data.images: print('img', im.name, im.size[:])
