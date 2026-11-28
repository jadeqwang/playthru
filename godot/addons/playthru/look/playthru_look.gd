class_name PlaythruLook
extends Node
## Reusable post stack for a 3D scene ("look"). Wraps any 3D content (its children, or `content` instanced) in a chain of
## nested SubViewports:
##   SV3D (HDR, MSAA; Godot lighting + shadows; in-3D post quad: DOF -> GTAO -> atmosphere -> god rays)
##   -> bloom (high-pass + 5 separable blur mips + composite)
##   -> ACCUM (sub-frame accumulation motion blur: mblur_samples x shutter)
##   -> screen passes (default: final = ACES / grade / colour script with a mask pass / vignette / grain)
## All numbers come from a PlaythruLookPreset (JSON or .tres). See README.md.
##
## Nesting rule: every consumer viewport is an ANCESTOR of the viewports it reads, because Godot draws child viewports first
## (no one-frame lag):  PASS_n { ... PASS_0 { MASK ; ACCUM { accum ; BLOOMCOMP { BV4 { BH4 { ... BH0 { BHP { SV3D }}}}}}}}

const Preset := preload("playthru_look_preset.gd")

signal sub_frame(t: float, frame: int, sub: int)       ## before each Godot frame is drawn: drive your animation to time t
signal frame_completed(frame: int, texture: Texture2D)  ## the output frame `frame` is fully accumulated in `texture`

const SUN_GROUP := "playthru_sun"
const TIMED_GROUP := "playthru_timed"   ## nodes in this group get set_look_time(t) before each sub-frame

## Preset file (JSON). Empty = presets/voxel_v1.json next to this script. Ignored if `preset` is set.
@export_file("*.json") var preset_path: String = ""
@export var preset: Preset
## Optional content scene, instanced inside the 3D viewport. Without it, this node's own children are moved there at _ready.
@export var content: PackedScene
## Camera / lights, as paths from THIS node (before the move). Empty: first Camera3D; sun = first DirectionalLight3D in
## group "playthru_sun" else the first one casting shadows; fill only if given.
@export var camera_path: NodePath
@export var sun_path: NodePath
@export var fill_path: NodePath
## Apply preset.lights (colour, energy, shadow settings) to the sun / fill.
@export var apply_lights: bool = true
## Show the output full-window (a TextureRect child). Off when you only read get_output_texture().
@export var show_output: bool = true
## Look clock: t = start_time + (frame + sub * shutter / N) / fps. auto_advance off = you call step() yourself.
@export var start_time: float = 0.0
@export var auto_advance: bool = true

var sv3d: SubViewport
var svacc: SubViewport
var svmask: SubViewport
var pass_viewports: Array[SubViewport] = []
var pass_materials: Dictionary = {}     # pass name -> ShaderMaterial
var post_mat: ShaderMaterial
var accum_mat: ShaderMaterial
var bloom_hp: ShaderMaterial
var bloom_comp: ShaderMaterial
var sky_mat: ShaderMaterial
var camera: Camera3D
var mask_camera: Camera3D
var sun: DirectionalLight3D
var fill: DirectionalLight3D
var content_root: Node3D
var frame: int = 0
var sub: int = 0
var time: float = 0.0
var _size: Vector2i
var _sky_targets: Array = []           # materials that get the sky_* uniforms
var _mask_shader: Shader
var _mask_bit: int = 0
var _completed_pending: int = -1
var _step_count: int = 0
var _dir: String


func _ready() -> void:
	_dir = (get_script() as Script).resource_path.get_base_dir()
	if preset == null:
		var path := preset_path if preset_path != "" else _dir.path_join("presets/voxel_v1.json")
		preset = load_preset(path)
		if preset == null:
			return
	_size = preset.resolution
	if _size.x <= 0 or _size.y <= 0:
		_size = Vector2i(get_viewport().get_visible_rect().size)
	var moved: Array[Node] = []
	for c in get_children():
		moved.append(c)
	# resolve paths before the move
	camera = get_node_or_null(camera_path) as Camera3D if camera_path != NodePath("") else null
	sun = get_node_or_null(sun_path) as DirectionalLight3D if sun_path != NodePath("") else null
	fill = get_node_or_null(fill_path) as DirectionalLight3D if fill_path != NodePath("") else null
	_apply_render_settings()
	_build_viewports()
	content_root = Node3D.new()
	content_root.name = "Content"
	sv3d.add_child(content_root)
	for c in moved:
		c.reparent(content_root, false)
	if content != null:
		content_root.add_child(content.instantiate())
	_find_scene_nodes()
	_setup_camera()
	_setup_environment()
	if apply_lights:
		_apply_lights()
	if bool(preset.mask.get("enabled", false)):
		refresh_mask()
	_apply_all_params()
	if show_output:
		var tr := TextureRect.new()
		tr.name = "Output"
		tr.texture = get_output_texture()
		tr.set_anchors_preset(Control.PRESET_FULL_RECT)
		tr.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
		tr.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
		add_child(tr)
	time = start_time


# ------------------------------------------------------------------ public API

## Load a preset JSON file (null on error).
static func load_preset(path: String) -> Preset:
	var p := Preset.new()
	return p if p.load_json(path) == OK else null


## The final image (last screen pass). With motion blur it holds the last COMPLETED output frame.
func get_output_texture() -> ViewportTexture:
	return pass_viewports[pass_viewports.size() - 1].get_texture()


## The 3D viewport (HDR) and the node that holds the content.
func get_3d_viewport() -> SubViewport:
	return sv3d


func get_content_root() -> Node3D:
	return content_root


## Set one shader parameter. target: "post3d", "bloom" (strength, radius), "bloom_hp" (threshold, smooth_width), "accum",
## "sky" (sky material + post3d + every apply_sky() material), or a screen pass name (e.g. "final").
func set_param(target: String, key: String, value) -> void:
	var v = Preset.to_variant(value)
	match target:
		"post3d": post_mat.set_shader_parameter(key, v)
		"bloom": bloom_comp.set_shader_parameter(key, v)
		"bloom_hp": bloom_hp.set_shader_parameter(key, v)
		"accum": accum_mat.set_shader_parameter(key, v)
		"sky":
			for m in _sky_targets:
				m.set_shader_parameter(key, v)
		_:
			if pass_materials.has(target):
				pass_materials[target].set_shader_parameter(key, v)
			else:
				push_warning("PlaythruLook.set_param: unknown target '%s'" % target)


## Copy the preset's sky uniforms (and keep them updated: sun direction, time) onto a material that includes
## shaders/sky_common.gdshaderinc, e.g. a sea.gdshader material. Also sets unit_scale if the shader has it.
func apply_sky(mat: ShaderMaterial) -> void:
	if mat == null or _sky_targets.has(mat):
		return
	_sky_targets.append(mat)
	for k in preset.sky.keys():
		mat.set_shader_parameter(k, Preset.to_variant(preset.sky[k]))
	mat.set_shader_parameter("unit_scale", preset.unit_scale)
	_push_sun_dir()


## (Re)build the colour-script mask duplicates for everything under `root` (default: all content). Geometry in group
## preset.mask.group (or under a node in it) is exempt (mask 1, keeps its colour); everything else is an occluder (mask 0)
## when preset.mask.occluders is on.
func refresh_mask(root: Node = null) -> void:
	if svmask == null:
		return
	if root == null:
		root = content_root
	var group := str(preset.mask.get("group", "playthru_cs_exempt"))
	var occl := bool(preset.mask.get("occluders", true))
	for gi in root.find_children("*", "GeometryInstance3D", true, false):
		if gi.has_meta("playthru_mask_dupe"):
			continue
		var exempt := _in_group_chain(gi, group)
		if not exempt and not occl:
			continue
		_mask_dupe(gi, 1.0 if exempt else 0.0)


## Mark a subtree as exempt from (or subject to) the colour script, then rebuild its mask duplicates.
func mark_exempt(node: Node, exempt: bool = true) -> void:
	var group := str(preset.mask.get("group", "playthru_cs_exempt"))
	if exempt:
		node.add_to_group(group)
	elif node.is_in_group(group):
		node.remove_from_group(group)
	var gis: Array = node.find_children("*", "GeometryInstance3D", true, false)
	if node is GeometryInstance3D:
		gis.append(node)
	for gi in gis:
		for c in gi.get_children(true):
			if c.has_meta("playthru_mask_dupe") and c.name.begins_with("PlaythruMask"):
				c.queue_free()
	_clear_mask_meta(node)
	refresh_mask(node)


## Premultiplied overlay plate drawn after the post chain (null = off). Applies to the "final" pass.
func set_overlay(tex: Texture2D) -> void:
	if not pass_materials.has("final"):
		return
	pass_materials["final"].set_shader_parameter("u_overlay", tex)
	pass_materials["final"].set_shader_parameter("overlay_on", tex != null)


## The time of sub-frame `s` of output frame `f` on the look clock.
func sub_time(f: int, s: int) -> float:
	var n := maxi(preset.mblur_samples, 1)
	var off: float = (float(s) * preset.shutter / float(n)) if n > 1 else 0.0
	return start_time + (float(f) + off) / preset.fps


## Advance the look by one Godot frame (= one sub-frame). Called from _process when auto_advance is on.
func step() -> void:
	if _completed_pending >= 0:
		frame_completed.emit(_completed_pending, get_output_texture())
		_completed_pending = -1
	var n := maxi(preset.mblur_samples, 1)
	time = sub_time(frame, sub)
	sub_frame.emit(time, frame, sub)
	get_tree().call_group(TIMED_GROUP, "set_look_time", time)
	_push_sun_dir()
	for m in _sky_targets:
		m.set_shader_parameter("sky_time", time)
	post_mat.set_shader_parameter("noise_seed", float(_step_count % maxi(preset.noise_period, 1)))
	_sync_mask_camera()
	if sub == 0:
		svacc.render_target_clear_mode = SubViewport.CLEAR_MODE_ONCE
	accum_mat.set_shader_parameter("u_inv_n", 1.0 / float(n))
	if sub == n - 1:
		# the screen passes (and the mask) draw only on the last sub-frame: the output always shows a complete frame
		var ft := sub_time(frame, 0)
		for m in pass_materials.values():
			m.set_shader_parameter("u_time", ft)
		for vp in pass_viewports:
			vp.render_target_update_mode = SubViewport.UPDATE_ONCE
		if svmask != null:
			svmask.render_target_update_mode = SubViewport.UPDATE_ONCE
		_completed_pending = frame
	_step_count += 1
	sub += 1
	if sub >= n:
		sub = 0
		frame += 1


func _process(_dt: float) -> void:
	if auto_advance and sv3d != null:
		step()


# ------------------------------------------------------------------ build

func _sv(hdr: bool, parent: Node, sz: Vector2i, nm: String) -> SubViewport:
	var v := SubViewport.new()
	v.name = nm
	v.size = sz
	v.use_hdr_2d = hdr
	v.render_target_update_mode = SubViewport.UPDATE_ALWAYS
	parent.add_child(v)
	return v


func _shader_path(s: String, default_name: String) -> String:
	if s == "":
		s = default_name
	if s.begins_with("res://") or s.begins_with("uid://"):
		return s
	if not s.ends_with(".gdshader"):
		s += ".gdshader"
	return _dir.path_join("shaders").path_join(s)


func _rect(vp: SubViewport, shader_path: String) -> ShaderMaterial:
	var cr := ColorRect.new()
	cr.size = Vector2(vp.size)
	var m := ShaderMaterial.new()
	m.shader = load(shader_path)
	cr.material = m
	vp.add_child(cr)
	return m


func _build_viewports() -> void:
	var parent: Node = self
	var passes: Array = preset.passes
	if passes.is_empty():
		passes = [{"name": "final", "shader": "final"}]
	# screen passes: outermost = last pass
	var pv: Array[SubViewport] = []
	for j in range(passes.size() - 1, -1, -1):
		var P: Dictionary = passes[j]
		var vp := _sv(bool(P.get("hdr", false)), parent, _size, "PASS_%s" % str(P.get("name", j)))
		pv.push_front(vp)
		parent = vp
	pass_viewports = pv
	var inner := pv[0]
	if bool(preset.mask.get("enabled", false)):
		svmask = _sv(false, inner, _size, "MASK")
		svmask.transparent_bg = false
		_mask_bit = 1 << (clampi(int(preset.mask.get("layer", 20)), 1, 20) - 1)
		_mask_shader = load(_dir.path_join("shaders/mask.gdshader"))
	svacc = _sv(true, inner, _size, "ACCUM")
	svacc.transparent_bg = true
	svacc.render_target_clear_mode = SubViewport.CLEAR_MODE_NEVER
	var half := Vector2i(maxi(_size.x >> 1, 1), maxi(_size.y >> 1, 1))
	var bloom_on := bool(preset.bloom.get("enabled", false))
	var comp: SubViewport = null
	var hp: SubViewport = null
	var vs: Array[SubViewport] = []
	var hs: Array[SubViewport] = []
	var p2: Node = svacc
	if bloom_on:
		comp = _sv(true, svacc, half, "BLOOMCOMP")
		p2 = comp
		for i in range(4, -1, -1):
			var sz := Vector2i(maxi(_size.x >> (i + 1), 1), maxi(_size.y >> (i + 1), 1))
			var v := _sv(true, p2, sz, "BV%d" % i)
			var h := _sv(true, v, sz, "BH%d" % i)
			vs.push_front(v)
			hs.push_front(h)
			p2 = h
		hp = _sv(true, p2, _size, "BHP")
		p2 = hp
	sv3d = _sv(true, p2, _size, "SV3D")
	sv3d.msaa_3d = {0: Viewport.MSAA_DISABLED, 2: Viewport.MSAA_2X, 4: Viewport.MSAA_4X, 8: Viewport.MSAA_8X}.get(preset.msaa_3d, Viewport.MSAA_4X)
	if bloom_on:
		bloom_hp = _rect(hp, _shader_path("bloom_hp", ""))
		bloom_hp.set_shader_parameter("u_src", sv3d.get_texture())
		var kr: Array = preset.bloom.get("kernel_radii", [3, 5, 7, 9, 11])
		for i in 5:
			var mh := _rect(hs[i], _shader_path("bloom_blur", ""))
			mh.set_shader_parameter("u_src", hp.get_texture() if i == 0 else vs[i - 1].get_texture())
			mh.set_shader_parameter("u_dir", Vector2(1, 0))
			mh.set_shader_parameter("u_inv", Vector2(1.0 / hs[i].size.x, 1.0 / hs[i].size.y))
			mh.set_shader_parameter("u_kr", int(kr[i]))
			var mv := _rect(vs[i], _shader_path("bloom_blur", ""))
			mv.set_shader_parameter("u_src", hs[i].get_texture())
			mv.set_shader_parameter("u_dir", Vector2(0, 1))
			mv.set_shader_parameter("u_inv", Vector2(1.0 / vs[i].size.x, 1.0 / vs[i].size.y))
			mv.set_shader_parameter("u_kr", int(kr[i]))
		bloom_comp = _rect(comp, _shader_path("bloom_comp", ""))
		for i in 5:
			bloom_comp.set_shader_parameter("b%d" % i, vs[i].get_texture())
	else:
		bloom_hp = ShaderMaterial.new()
		bloom_comp = ShaderMaterial.new()
	accum_mat = _rect(svacc, _shader_path("accum", ""))
	accum_mat.set_shader_parameter("u_src", sv3d.get_texture())
	accum_mat.set_shader_parameter("u_bloom_on", bloom_on)
	if bloom_on:
		accum_mat.set_shader_parameter("u_bloom", comp.get_texture())
	for j in passes.size():
		var P: Dictionary = passes[j]
		var nm := str(P.get("name", j))
		var m := _rect(pv[j], _shader_path(str(P.get("shader", "final")), "final"))
		m.set_shader_parameter("u_src", svacc.get_texture() if j == 0 else pv[j - 1].get_texture())
		if svmask != null:
			m.set_shader_parameter("u_mask", svmask.get_texture())
		m.set_shader_parameter("u_res", Vector2(_size))
		pass_materials[nm] = m
	post_mat = ShaderMaterial.new()
	post_mat.shader = load(_shader_path(preset.post3d_shader, "post3d"))
	# The post quad reads the screen texture (opaque pass only). Draw it FIRST among transparents so blended content
	# (glows, fades) composites over it instead of being painted out. Alpha-tested content: use voxel_world_unlit_cutout.
	post_mat.render_priority = -128
	_sky_targets.append(post_mat)


func _find_scene_nodes() -> void:
	if camera == null:
		var cams := content_root.find_children("*", "Camera3D", true, false)
		if cams.is_empty():
			camera = Camera3D.new()
			camera.name = "PlaythruCamera"
			content_root.add_child(camera)
			push_warning("PlaythruLook: no Camera3D in the content; added a default one")
		else:
			camera = cams[0]
	if sun == null:
		var lights := content_root.find_children("*", "DirectionalLight3D", true, false)
		for l in lights:
			if l.is_in_group(SUN_GROUP):
				sun = l
				break
		if sun == null:
			for l in lights:
				if l.shadow_enabled:
					sun = l
					break
		if sun == null and not lights.is_empty():
			sun = lights[0]


func _setup_camera() -> void:
	camera.cull_mask &= ~_mask_bit
	camera.make_current()
	var q := MeshInstance3D.new()
	q.name = "PlaythruPost3D"
	var qm := QuadMesh.new()
	qm.size = Vector2(1, 1)
	q.mesh = qm
	q.material_override = post_mat
	q.extra_cull_margin = 16384.0
	q.position = Vector3(0, 0, -1)
	q.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	var cm := camera.cull_mask
	var bit := 1
	while bit <= cm and (cm & bit) == 0:
		bit <<= 1
	q.layers = bit if (cm & bit) != 0 else 1
	q.set_meta("playthru_mask_dupe", true)   # never masked
	camera.add_child(q)
	if svmask != null:
		mask_camera = Camera3D.new()
		mask_camera.name = "MaskCamera"
		mask_camera.cull_mask = _mask_bit
		var menv := Environment.new()
		menv.background_mode = Environment.BG_COLOR
		menv.background_color = Color(0, 0, 0)
		menv.tonemap_mode = Environment.TONE_MAPPER_LINEAR
		menv.ambient_light_source = Environment.AMBIENT_SOURCE_DISABLED
		menv.reflected_light_source = Environment.REFLECTION_SOURCE_DISABLED
		mask_camera.environment = menv
		svmask.add_child(mask_camera)
		mask_camera.make_current()
		_sync_mask_camera()


func _sync_mask_camera() -> void:
	if mask_camera == null or camera == null:
		return
	mask_camera.global_transform = camera.global_transform
	mask_camera.projection = camera.projection
	mask_camera.fov = camera.fov
	mask_camera.size = camera.size
	mask_camera.near = camera.near
	mask_camera.far = camera.far
	mask_camera.keep_aspect = camera.keep_aspect
	mask_camera.h_offset = camera.h_offset
	mask_camera.v_offset = camera.v_offset
	mask_camera.frustum_offset = camera.frustum_offset


func _setup_environment() -> void:
	var E: Dictionary = preset.environment
	var env: Environment = null
	var wes := content_root.find_children("*", "WorldEnvironment", true, false)
	if not wes.is_empty() and wes[0].environment != null:
		env = wes[0].environment
	elif camera.environment != null:
		env = camera.environment
	else:
		env = Environment.new()
		if str(E.get("sky", "playthru")) == "playthru":
			var sky := Sky.new()
			sky_mat = ShaderMaterial.new()
			sky_mat.shader = load(_dir.path_join("shaders/sky.gdshader"))
			sky.sky_material = sky_mat
			sky.process_mode = Sky.PROCESS_MODE_REALTIME
			sky.radiance_size = {32: Sky.RADIANCE_SIZE_32, 64: Sky.RADIANCE_SIZE_64, 128: Sky.RADIANCE_SIZE_128, 256: Sky.RADIANCE_SIZE_256,
				512: Sky.RADIANCE_SIZE_512}.get(int(E.get("radiance_size", 256)), Sky.RADIANCE_SIZE_256)
			env.background_mode = Environment.BG_SKY
			env.sky = sky
			env.ambient_light_source = Environment.AMBIENT_SOURCE_SKY
			env.ambient_light_sky_contribution = 1.0
			env.reflected_light_source = Environment.REFLECTION_SOURCE_SKY
			_sky_targets.append(sky_mat)
		else:
			env.background_mode = Environment.BG_COLOR
			env.background_color = Color(Preset.to_variant(E.get("background_color", [0, 0, 0])).x,
				Preset.to_variant(E.get("background_color", [0, 0, 0])).y, Preset.to_variant(E.get("background_color", [0, 0, 0])).z)
			env.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
		env.ambient_light_energy = float(E.get("ambient_energy", 1.0))
		var we := WorldEnvironment.new()
		we.name = "PlaythruEnvironment"
		we.environment = env
		content_root.add_child(we)
	if env.tonemap_mode != Environment.TONE_MAPPER_LINEAR or env.glow_enabled or env.ssao_enabled:
		if not wes.is_empty():
			push_warning("PlaythruLook: the content's Environment tonemap / glow / SSAO are turned off (the post stack does them)")
	env.tonemap_mode = Environment.TONE_MAPPER_LINEAR
	env.tonemap_exposure = 1.0
	env.glow_enabled = false
	env.ssao_enabled = false


func _apply_render_settings() -> void:
	var R: Dictionary = preset.render
	if R.has("directional_shadow_size"):
		RenderingServer.directional_shadow_atlas_set_size(int(R["directional_shadow_size"]), true)
	if R.has("soft_shadow_filter_quality"):
		RenderingServer.directional_soft_shadow_filter_set_quality(int(R["soft_shadow_filter_quality"]))


func _apply_lights() -> void:
	for pair in [[sun, "sun"], [fill, "fill"]]:
		var l: DirectionalLight3D = pair[0]
		if l == null or not preset.lights.has(pair[1]):
			continue
		var L: Dictionary = preset.lights[pair[1]]
		if L.has("color_linear"):
			var c = L["color_linear"]
			l.light_color = Color(c[0], c[1], c[2]).linear_to_srgb()   # Godot light colours are sRGB
		if L.has("intensity_ref"):
			l.light_energy = float(L["intensity_ref"]) / PI          # reference intensity I lights albedo * I / PI
		var S: Dictionary = L.get("shadow", {})
		if S.has("enabled"): l.shadow_enabled = bool(S["enabled"])
		if S.has("splits"):
			l.directional_shadow_mode = {1: DirectionalLight3D.SHADOW_ORTHOGONAL, 2: DirectionalLight3D.SHADOW_PARALLEL_2_SPLITS}.get(int(S["splits"]), DirectionalLight3D.SHADOW_PARALLEL_4_SPLITS)
		if S.has("blur"): l.shadow_blur = float(S["blur"])
		if S.has("bias"): l.shadow_bias = float(S["bias"])
		if S.has("normal_bias"): l.shadow_normal_bias = float(S["normal_bias"])
		if S.has("blend_splits"): l.directional_shadow_blend_splits = bool(S["blend_splits"])
		if float(S.get("max_distance", 0.0)) > 0.0: l.directional_shadow_max_distance = float(S["max_distance"]) / preset.unit_scale


func _apply_all_params() -> void:
	for k in preset.post3d.keys():
		post_mat.set_shader_parameter(k, Preset.to_variant(preset.post3d[k]))
	post_mat.set_shader_parameter("unit_scale", preset.unit_scale)
	for k in ["threshold", "smooth_width"]:
		if preset.bloom.has(k): bloom_hp.set_shader_parameter(k, float(preset.bloom[k]))
	for k in ["strength", "radius"]:
		if preset.bloom.has(k): bloom_comp.set_shader_parameter(k, float(preset.bloom[k]))
	for P in preset.passes:
		var nm := str(P.get("name", ""))
		if not pass_materials.has(nm):
			continue
		var prm: Dictionary = P.get("params", {})
		for k in prm.keys():
			pass_materials[nm].set_shader_parameter(k, Preset.to_variant(prm[k]))
	for m in _sky_targets:
		for k in preset.sky.keys():
			m.set_shader_parameter(k, Preset.to_variant(preset.sky[k]))
	_push_sun_dir()


func _push_sun_dir() -> void:
	if sun == null or not sun.is_inside_tree():
		return
	var d := sun.global_transform.basis.z.normalized()   # a DirectionalLight3D shines along -Z: +Z points toward the sun
	for m in _sky_targets:
		m.set_shader_parameter("sky_sun_dir", d)


# ------------------------------------------------------------------ mask duplicates

func _in_group_chain(n: Node, group: String) -> bool:
	var x := n
	while x != null and x != content_root:
		if x.is_in_group(group):
			return true
		x = x.get_parent()
	return false


func _clear_mask_meta(node: Node) -> void:
	for gi in node.find_children("*", "GeometryInstance3D", true, false):
		if gi.has_meta("playthru_masked"):
			gi.remove_meta("playthru_masked")
	if node.has_meta("playthru_masked"):
		node.remove_meta("playthru_masked")


func _mask_dupe(gi: GeometryInstance3D, value: float) -> void:
	if gi.has_meta("playthru_masked"):
		return
	var d: GeometryInstance3D = null
	if gi is MeshInstance3D and gi.mesh != null:
		var mi := gi as MeshInstance3D
		var dm := MeshInstance3D.new()
		dm.mesh = mi.mesh
		dm.skin = mi.skin
		d = dm
	elif gi is MultiMeshInstance3D and gi.multimesh != null:
		var dmm := MultiMeshInstance3D.new()
		dmm.multimesh = (gi as MultiMeshInstance3D).multimesh
		d = dmm
	else:
		return   # CSG, particles, labels: not masked (see README)
	gi.set_meta("playthru_masked", true)
	d.name = "PlaythruMask"
	d.set_meta("playthru_mask_dupe", true)
	var m := ShaderMaterial.new()
	m.shader = _mask_shader
	m.set_shader_parameter("mask_value", value)
	d.material_override = m
	d.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	d.layers = _mask_bit
	d.extra_cull_margin = gi.extra_cull_margin
	gi.add_child(d, false, Node.INTERNAL_MODE_BACK)   # child: follows the original's transform and visibility
	if gi is MeshInstance3D:
		var sk := (gi as MeshInstance3D).get_node_or_null((gi as MeshInstance3D).skeleton)
		if sk != null:
			(d as MeshInstance3D).skeleton = d.get_path_to(sk)
