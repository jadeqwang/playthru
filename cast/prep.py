"""cast stage 1 (Blender headless): import a raw glb (e.g. image-to-3D output), join meshes, scale to height H (full bbox incl. any
headwear), feet at z=0, centre x/y on the torso band, weld (UV-seam splits), decimate to a face budget.
Writes the .blend (object 'body') and, unless disabled, <out>_front.png / _side.png ortho renders + <out>_cam.json (pixel<->metre).

usage:
  blender -b --python prep.py -- character.json                       (source, height, prep{faces,weld,...}, prep_blend from config)
  blender -b --python prep.py -- IN.glb OUT.blend HEIGHT_M FACES [--no-weld] [--no-renders]
"""
import bpy, sys, os, math, json, mathutils, numpy as np
a=sys.argv[sys.argv.index('--')+1:]
if a[0].endswith('.json'):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from charcfg import load
    cfg=load(a[0]); P=cfg['prep']
    src,out,H,tf=cfg['source'],cfg['prep_blend'],float(cfg['height']),int(P['faces'])
    weld,weld_dist,renders=P['weld'],P['weld_dist'],P['renders']
else:
    src,out,H,tf=a[0],a[1],float(a[2]),int(a[3]); weld='--no-weld' not in a; weld_dist=2e-5; renders='--no-renders' not in a
os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=src)
ms=[o for o in bpy.context.scene.objects if o.type=='MESH']
bpy.ops.object.select_all(action='DESELECT')
for o in ms: o.select_set(True)
bpy.context.view_layer.objects.active=ms[0]
if len(ms)>1: bpy.ops.object.join()
ob=bpy.context.view_layer.objects.active
for o in list(bpy.context.scene.objects):
    if o!=ob and o.type!='MESH': pass
bpy.ops.object.parent_clear(type='CLEAR_KEEP_TRANSFORM')
bpy.ops.object.transform_apply(location=True,rotation=True,scale=True)
V=np.array([v.co[:] for v in ob.data.vertices])
z0,z1=V[:,2].min(),V[:,2].max(); s=H/(z1-z0)
band=V[(V[:,2]>z0+0.3*(z1-z0))&(V[:,2]<z0+0.6*(z1-z0))]
cx,cy=np.median(band[:,0]),np.median(band[:,1])
ob.data.transform(mathutils.Matrix.Diagonal((s,s,s,1))@mathutils.Matrix.Translation((-cx,-cy,-z0)))
ob.name='body'; ob.data.name='body'
# weld first (image-to-3D glbs are often split at UV seams; decimating unwelded opens every seam into a crack -> see-through slits).
# UVs stay per-loop, so seams survive in the UV map.
import bmesh
if weld:
    bm=bmesh.new(); bm.from_mesh(ob.data); nv=len(bm.verts)
    bmesh.ops.remove_doubles(bm,verts=bm.verts,dist=weld_dist)
    bm.to_mesh(ob.data); bm.free(); ob.data.update(); print('weld',nv,'->',len(ob.data.vertices))
nf=len(ob.data.polygons)
if nf>tf:
    m=ob.modifiers.new('dec','DECIMATE'); m.ratio=tf/nf
    bpy.ops.object.modifier_apply(modifier='dec')
print('faces',nf,'->',len(ob.data.polygons),'scale',s)
for o in list(bpy.context.scene.objects):
    if o!=ob: bpy.data.objects.remove(o)
bpy.ops.wm.save_as_mainfile(filepath=out)
# renders (front / side ortho + pixel<->metre mapping, for placing landmarks)
if renders:
    sc=bpy.context.scene; sc.render.engine='BLENDER_EEVEE_NEXT'; R=1024
    sc.render.resolution_x=R; sc.render.resolution_y=R
    w=bpy.data.worlds.new('w'); sc.world=w; w.use_nodes=True; w.node_tree.nodes['Background'].inputs[0].default_value=(0.8,0.8,0.8,1)
    cam=bpy.data.objects.new('cam',bpy.data.cameras.new('cam')); sc.collection.objects.link(cam); sc.camera=cam
    cam.data.type='ORTHO'; S=H*1.05; cam.data.ortho_scale=S
    cams={}
    for name,d in {'front':(0,-1,0),'side':(1,0,0)}.items():
        d=mathutils.Vector(d); c=mathutils.Vector((0,0,H/2))
        cam.location=c+d*10; cam.rotation_euler=(-d).to_track_quat('-Z','Y').to_euler()
        sc.render.filepath=f'{out[:-6]}_{name}.png'; bpy.ops.render.render(write_still=True)
    cams={'R':R,'S':S,'zc':H/2,'note':'front: px x -> world X=(px-R/2)*S/R ; side (cam at +X looking -X): px x -> world Y=-(px-R/2)*S/R ... z=zc-(py-R/2)*S/R'}
    json.dump(cams,open(out[:-6]+'_cam.json','w'))
