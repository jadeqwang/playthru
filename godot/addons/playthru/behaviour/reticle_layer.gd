class_name PlaythruReticleLayer
extends SubViewport
## An aim reticle (first-person crosshair: dark rim + dot + an outer ring that snaps onto a target and pops) as a transparent 2D layer
## to composite after the post chain (premultiplied rgb + coverage alpha: col = ui.rgb + col * (1 - ui.a)), like a game HUD.
## Sizes are in y-normalised device units (screen height = 2). Make it a CHILD of the viewport that composites it.
##   var R := PlaythruReticleLayer.new(); parent.add_child(R); R.setup(Vector2i(1920, 1080))
##   R.apply({"on": true, "x": ndc_x, "y": ndc_y, "dot_op": .95, "ring_op": .75, "ring_scale": 1.2})   # then R.get_texture()
## Pure helper: PlaythruReticleLayer.project(p, cam) -> NDC [x, y] of a world point for a three.js-style camera
## {p: [x, y, z], q: [x, y, z, w], fov (vertical, deg)} at an aspect (what a snap-to-target needs, without a Camera3D).

var mat: ShaderMaterial
var rect: ColorRect
var cols := {"u_dot_col": Vector4(1, 1, 1, 0.9), "u_rim_col": Vector4(0, 0, 0, 0.45), "u_ring_col": Vector4(1, 1, 1, 0)}

func setup(out_size: Vector2i, style: Dictionary = {}) -> void:
	size = out_size; transparent_bg = true; use_hdr_2d = false
	render_target_update_mode = SubViewport.UPDATE_ALWAYS; disable_3d = true
	mat = ShaderMaterial.new(); mat.shader = load("res://addons/playthru/behaviour/reticle.gdshader")
	mat.set_shader_parameter("u_aspect", float(out_size.x) / float(out_size.y))
	mat.set_shader_parameter("u_px", Vector2(2.0 / out_size.x, 2.0 / out_size.y))
	for k in style:   # u_dot_r, u_rim, u_ring, u_*_col (Vector4 rgba)
		mat.set_shader_parameter(k, style[k])
		if cols.has(k): cols[k] = style[k]
	rect = ColorRect.new(); rect.size = Vector2(out_size); rect.material = mat; rect.color = Color(1, 1, 1, 1)
	add_child(rect)

## st: {on, x, y (NDC centre), dot_op, rim_op, ring_op, ring_scale}; returns on
func apply(st: Dictionary) -> bool:
	var on := bool(st.get("on", false))
	rect.visible = on
	if not on: return false
	mat.set_shader_parameter("u_centre", Vector2(float(st.get("x", 0.0)), float(st.get("y", 0.0))))
	for kk in [["u_dot_col", "dot_op"], ["u_rim_col", "rim_op"], ["u_ring_col", "ring_op"]]:
		var c: Vector4 = cols[kk[0]]
		if st.has(kk[1]): c.w = float(st[kk[1]])
		mat.set_shader_parameter(kk[0], c)
	mat.set_shader_parameter("u_ring_scale", float(st.get("ring_scale", 1.0)))
	return true

## NDC of world point p for a camera {p, q (world rotation, looks down its -Z), fov (vertical deg)} at aspect (three.js Vector3.project)
static func project(p: Array, cam: Dictionary, aspect: float) -> Array:
	var q: Array = cam["q"]; var c: Array = cam["p"]
	var B := Basis(Quaternion(float(q[0]), float(q[1]), float(q[2]), float(q[3])))
	var v: Vector3 = B.inverse() * Vector3(float(p[0]) - float(c[0]), float(p[1]) - float(c[1]), float(p[2]) - float(c[2]))
	var f := 1.0 / tan(deg_to_rad(float(cam["fov"])) * 0.5)
	if absf(v.z) < 1e-9: return [0.0, 0.0]
	return [f / aspect * v.x / -v.z, f * v.y / -v.z]
