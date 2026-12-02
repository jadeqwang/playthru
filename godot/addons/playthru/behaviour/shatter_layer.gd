class_name PlaythruShatterLayer
extends SubViewport
## Godot renderer for a PlaythruShatter: a transparent SubViewport (out_size px) holding one MultiMeshInstance2D of tile quads
## that sample the plate texture. Its texture is premultiplied rgb + coverage alpha, ready to composite after the post chain
## (col = ui.rgb + col * (1 - ui.a)). Make it a CHILD of the viewport that composites it, so it renders first in a frame.
##   var L := PlaythruShatterLayer.new(); parent.add_child(L); L.setup(shatter, plate_tex, Vector2i(960, 540))
##   L.apply(t - impact)       # then use L.get_texture()

const Sh = preload("res://addons/playthru/behaviour/shatter.gd")
var shatter: Sh
var mm: MultiMesh
var mmi: MultiMeshInstance2D
var mat: ShaderMaterial

func setup(s: Sh, plate: Texture2D, out_size: Vector2i) -> void:
	shatter = s; size = out_size; transparent_bg = true; use_hdr_2d = false
	render_target_update_mode = SubViewport.UPDATE_ALWAYS; disable_3d = true
	# design space (y up, W x H) -> pixels (y down)
	var root := Node2D.new(); add_child(root)
	root.transform = Transform2D(Vector2(out_size.x / s.W, 0), Vector2(0, -out_size.y / s.H), Vector2(0, out_size.y))
	var am := ArrayMesh.new(); var arr := []; arr.resize(Mesh.ARRAY_MAX)
	arr[Mesh.ARRAY_VERTEX] = PackedVector2Array([Vector2(-0.5, -0.5), Vector2(0.5, -0.5), Vector2(0.5, 0.5), Vector2(-0.5, 0.5)])
	arr[Mesh.ARRAY_TEX_UV] = PackedVector2Array([Vector2(0, 0), Vector2(1, 0), Vector2(1, 1), Vector2(0, 1)])
	arr[Mesh.ARRAY_INDEX] = PackedInt32Array([0, 1, 2, 0, 2, 3])
	am.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arr)
	mm = MultiMesh.new(); mm.transform_format = MultiMesh.TRANSFORM_2D; mm.use_custom_data = true; mm.mesh = am
	mm.instance_count = s.tiles.size()
	for i in s.tiles.size(): mm.set_instance_custom_data(i, s.uv_rect(i))
	mat = ShaderMaterial.new(); mat.shader = load("res://addons/playthru/behaviour/shatter_plate.gdshader")
	mat.set_shader_parameter("plate", plate)
	mmi = MultiMeshInstance2D.new(); mmi.multimesh = mm; mmi.material = mat; mmi.texture_filter = CanvasItem.TEXTURE_FILTER_NEAREST
	root.add_child(mmi)

## pose the tiles at s = t - impact; returns the state (visible false -> nothing drawn)
func apply(s: float) -> Dictionary:
	var st := shatter.state(s)
	mmi.visible = st["visible"]
	mat.set_shader_parameter("u_opacity", st["opacity"]); mat.set_shader_parameter("u_crack", st["crack"]); mat.set_shader_parameter("u_edge", st["edge"])
	for i in st["xf"].size():
		var x: Array = st["xf"][i]
		var r := Transform2D(float(x[2]), Vector2(x[3], x[4]), 0.0, Vector2(x[0], x[1]))
		mm.set_instance_transform_2d(i, r)
	return st
