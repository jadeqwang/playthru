"""render_views.py (Blender headless): render a glb from front / side / back / three-quarter with ortho cameras.
usage: blender -b --python render_views.py -- IN.glb OUT_PREFIX [EEVEE|CYCLES|WB]   -> OUT_PREFIX_{front,side,back,q34}.png
glTF Y-up => Blender Z-up; the character faces -Y in Blender (glTF +Z)."""
import bpy, sys, math, mathutils, json
argv=sys.argv[sys.argv.index('--')+1:]
src, outp = argv[0], argv[1]
eng = argv[2] if len(argv)>2 else 'EEVEE'
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=src)
sc=bpy.context.scene
meshes=[o for o in sc.objects if o.type=='MESH']
dg=bpy.context.evaluated_depsgraph_get()
mn=mathutils.Vector((1e9,)*3); mx=-mn
for o in meshes:
    e=o.evaluated_get(dg); m=e.to_mesh()
    for v in m.vertices:
        w=o.matrix_world@v.co; mn=mathutils.Vector(map(min,mn,w)); mx=mathutils.Vector(map(max,mx,w))
    e.to_mesh_clear()
c=(mn+mx)/2; h=mx.z-mn.z
sc.render.engine = 'BLENDER_EEVEE_NEXT' if eng=='EEVEE' else ('CYCLES' if eng=='CYCLES' else 'BLENDER_WORKBENCH')
if eng=='CYCLES':
    sc.cycles.samples=32; sc.cycles.device='CPU'
if eng=='WB':
    sc.display.shading.light='STUDIO'; sc.display.shading.color_type='TEXTURE'
sc.render.resolution_x=512; sc.render.resolution_y=768
world=bpy.data.worlds.new('w'); sc.world=world; world.use_nodes=True
world.node_tree.nodes['Background'].inputs[0].default_value=(0.8,0.8,0.79,1); world.node_tree.nodes['Background'].inputs[1].default_value=1.0
sun=bpy.data.objects.new('sun', bpy.data.lights.new('sun','SUN')); sc.collection.objects.link(sun)
sun.data.energy=2.5; sun.rotation_euler=(math.radians(50),0,math.radians(-30))
cam=bpy.data.objects.new('cam', bpy.data.cameras.new('cam')); sc.collection.objects.link(cam); sc.camera=cam
cam.data.type='ORTHO'; cam.data.ortho_scale=h*1.08
views={'front':(0,-1),'side':(-1,0),'back':(0,1),'q34':(-0.7,-0.7)}
for name,(dx,dy) in views.items():
    d=mathutils.Vector((dx,dy,0)).normalized()
    cam.location=c+d*10; cam.rotation_euler=(-d).to_track_quat('-Z','Y').to_euler()
    sc.render.filepath=f'{outp}_{name}.png'; bpy.ops.render.render(write_still=True)
