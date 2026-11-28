extends Node
# playthru look smoke test: builds synthetic content (Godot primitives only) under the PlaythruLook node, then quits after a few
# output frames. Args after "--": --frames N (default 2), --save FILE.png, --param target.key=value, --preset res://...json, --resolution WxH (overrides the preset).

const Look := preload("res://addons/playthru/look/playthru_look.gd")
var look: Look
var want := 2
var done := 0
var save_path := ""   # --save /abs/file.png: write the last frame (keep it OUTSIDE the repo)

func _enter_tree() -> void:
	# runs before the children's _ready: build content + pick preset options so PlaythruLook sees them in its _ready
	look = $Look
	var a := OS.get_cmdline_user_args()
	for i in a.size():
		if a[i] == "--frames" and i + 1 < a.size(): want = int(a[i + 1])
		if a[i] == "--save" and i + 1 < a.size(): save_path = a[i + 1]
		if a[i] == "--preset" and i + 1 < a.size(): look.preset_path = a[i + 1]
		if a[i] == "--resolution" and i + 1 < a.size():
			var p := a[i + 1].split("x")
			var path: String = look.preset_path if look.preset_path != "" else "res://addons/playthru/look/presets/voxel_v1.json"
			look.preset = Look.load_preset(path)
			look.preset.resolution = Vector2i(int(p[0]), int(p[1]))
	var ground := MeshInstance3D.new(); var pm := PlaneMesh.new(); pm.size = Vector2(40, 40); ground.mesh = pm
	ground.material_override = _voxel(Vector3(0.55, 0.5, 0.42), false)
	look.add_child(ground)
	for i in 5:
		var b := MeshInstance3D.new(); var bm := BoxMesh.new(); bm.size = Vector3(1, 1 + i * 0.5, 1); b.mesh = bm
		b.position = Vector3(i * 1.6 - 3.2, (1 + i * 0.5) * 0.5, -i * 0.7)
		b.material_override = _voxel(Vector3(0.2 + 0.15 * i, 0.4, 0.8 - 0.12 * i), false)
		look.add_child(b)
	# a "cast" stand-in: exempt from the colour script (group from the preset's mask.group)
	var c := MeshInstance3D.new(); var cm := CapsuleMesh.new(); c.mesh = cm; c.position = Vector3(1.0, 1.0, 2.0)
	c.material_override = _voxel(Vector3(0.9, 0.2, 0.15), true)
	c.add_to_group("playthru_cs_exempt")
	look.add_child(c)
	var sea := MeshInstance3D.new(); var sp := PlaneMesh.new(); sp.size = Vector2(400, 400); sea.mesh = sp; sea.position.y = -0.5
	var sm := ShaderMaterial.new(); sm.shader = load("res://addons/playthru/look/shaders/sea.gdshader"); sea.material_override = sm
	look.add_child(sea)
	sea.set_meta("sea", true)
	# transparency regression (turn-join bug, 2026-11): an alpha-tested cutout (yellow stripes) and a blended glow (cyan) must
	# both survive the post quad. Before the fix the post quad painted transparent content out.
	var img := Image.create(16, 16, false, Image.FORMAT_RGBA8)
	for y in 16:
		for x in 16: img.set_pixel(x, y, Color(1, 1, 1, 1.0 if (x / 4) % 2 == 0 else 0.0))
	var cut := MeshInstance3D.new(); var cq := QuadMesh.new(); cq.size = Vector2(3, 1.5); cut.mesh = cq; cut.position = Vector3(-2.0, 1.2, 2.5)
	var cmat := ShaderMaterial.new(); cmat.shader = load("res://addons/playthru/look/shaders/voxel_world_unlit_cutout.gdshader")
	cmat.set_shader_parameter("u_color", Vector3(1.0, 0.85, 0.1)); cmat.set_shader_parameter("u_use_map", true)
	cmat.set_shader_parameter("u_map", ImageTexture.create_from_image(img)); cut.material_override = cmat
	look.add_child(cut)
	var glow := MeshInstance3D.new(); var gq := QuadMesh.new(); gq.size = Vector2(1.5, 1.5); glow.mesh = gq; glow.position = Vector3(2.5, 1.5, 2.5)
	var gmat := StandardMaterial3D.new(); gmat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	gmat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA; gmat.albedo_color = Color(0.1, 0.9, 1.0, 0.6); glow.material_override = gmat
	look.add_child(glow)

func _ready() -> void:
	var a := OS.get_cmdline_user_args()
	for i in a.size():
		if a[i] == "--param" and i + 1 < a.size():   # --param target.key=value (float), e.g. post3d.ao=0
			var kv := a[i + 1].split("=")
			var tk := kv[0].split(".")
			look.set_param(tk[0], tk[1], float(kv[1]))
	for n in look.get_content_root().get_children():
		if n.has_meta("sea"): look.apply_sky(n.material_override)
	look.frame_completed.connect(_on_frame)
	print("[smoke] look ready: preset %s, %s, mblur %d" % [look.preset.preset_name, look.preset.resolution, look.preset.mblur_samples])

func _voxel(col: Vector3, cast: bool) -> ShaderMaterial:
	var m := ShaderMaterial.new()
	m.shader = load("res://addons/playthru/look/shaders/%s.gdshader" % ("voxel_cast" if cast else "voxel_world"))
	m.set_shader_parameter("u_color", col)
	m.set_shader_parameter("u_rough", 0.75 if cast else 0.9)
	return m

func _on_frame(f: int, tex: Texture2D) -> void:
	done += 1
	var img: Image = null if DisplayServer.get_name() == "headless" else tex.get_image()   # dummy renderer: no pixels
	var c := img.get_pixel(img.get_width() / 2, img.get_height() / 2) if img != null else Color()
	print("[smoke] frame %d complete, %s, centre px %s" % [f, img.get_size() if img != null else "no image", c])
	if done >= want:
		if save_path != "" and img != null: img.save_png(save_path)
		print("[smoke] OK"); get_tree().quit()
