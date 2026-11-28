extends Node3D
# Addon smoke test (headless, synthetic content only):
#   1. every .gd of the addon (outside look/, which has its own smoke test) loads and can be instantiated (= parses),
#      and every global class_name resolves;
#   2. a PlaythruRunner is built from a synthetic run config written to user://smoke/: two procedural humanoids
#      (synthetic_humanoid.gd), one with a ballistic flight + in-place loop + fixed placement, both carrying placeholder
#      instruments (one with a static fret hold + a legacy prop throw, one with the legacy natural layer), a keyed track
#      camera, the pose dumper in signal (post-IK) mode;
#   3. it runs 0.0 .. 0.5 s song time at 30 fps and writes a bakeoff-pose-v1 file to --dump (default user://smoke.pose.json).
# Prints "SMOKE OK" / "SMOKE FAIL: ..." and quits by itself (also bounded by --quit-after).
const Humanoid = preload("synthetic_humanoid.gd")

var fails := []

func _ready() -> void:
	_parse_all("res://addons/playthru")
	for cn in ["PlaythruJson", "PlaythruCli", "PlaythruGltf", "PlaythruSkinning", "PlaythruMusicClock", "PlaythruCharacter",
			"PlaythruInstrument", "PlaythruFretHold", "PlaythruStrapSurface", "PlaythruShotCamera", "PlaythruPoseDumper", "PlaythruRunner"]:
		var found = false
		for c in ProjectSettings.get_global_class_list():
			if c["class"] == cn: found = true
		if not found: fails.append("class_name not registered: " + cn)
	var args = PlaythruCli.parse()
	if PlaythruCli.parse(PackedStringArray(["--a", "1", "--b", "--c=x"])) != {"a": "1", "b": "1", "c": "x"}: fails.append("cli parse")
	_build(args)

func _parse_all(dir: String) -> void:
	var d = DirAccess.open(dir)
	if d == null:
		fails.append("cannot open " + dir); return
	for sub in d.get_directories():
		if dir.ends_with("/playthru") and sub == "look": continue      # owned + tested by tests/look_smoke
		_parse_all(dir.path_join(sub))
	for f in d.get_files():
		if not f.ends_with(".gd"): continue
		var p = dir.path_join(f)
		var s = load(p)
		if s == null or not (s is GDScript) or not s.can_instantiate(): fails.append("does not parse: " + p)
		else: print("[smoke] parsed ", p)

func _write(p: String, doc) -> void:
	var f = FileAccess.open(p, FileAccess.WRITE); f.store_string(JSON.stringify(doc, " ")); f.close()

func _build(args: Dictionary) -> void:
	DirAccess.make_dir_recursive_absolute("user://smoke")
	var beats = []
	for k in 8: beats.append({"song": 0.1 + 0.25 * k})
	var tmap = {"tA": 0.1, "song_range": [0.0, 1.0], "rate": 120,
		"contacts": {"left": [[0.1, 0.25], [0.5, 0.7]], "right": [[0.3, 0.45]]}, "beats_used": beats,
		"strum": {"z": [0.0, 0.5, 1.0, 0.5, 0.0, -0.5, -1.0, -0.5, 0.0], "t0": 0.0, "rate": 16}}
	_write("user://smoke/timemap_char_a.json", tmap)
	_write("user://smoke/fret_pose.json", {"side": "Left", "chord": "example", "hand": {"q": [0, 0, 0, 1], "p": [0.30, -0.06, -0.05]},
		"elbow_pole": [0.22, -0.03, -0.30], "bones": {"LeftHandIndex1": [0.2, 0, 0, 0.98]},
		"sample_pts": [{"label": "tip_Index", "bones": ["LeftHandIndex3"], "off": [[0.0, 0.0, 0.02]], "w": [1.0]}], "cam_x": 0.33})
	var guitar = {"format": "playthru-instrument-v1", "id": "guitar_example", "kind": "guitar",
		"points": {"grip_neck": [0.40, 0, 0.02], "grip_body": [0.0, 0.10, 0.03], "strum": [0.0, 0.0, 0.04], "strap_top": [0.72, 0.02, -0.01],
			"strap_bottom": [-0.23, 0.0, 0.0], "body_bottom": [-0.22, 0, 0], "body_top": [0.12, 0, 0], "headstock_end": [0.95, 0, 0]},
		"chords": [{"dx": 0.0, "curl": [[38, 62, 30], [48, 66, 32], [44, 64, 30], [40, 58, 28]], "thumb": [12, 8]},
			{"dx": -0.04, "curl": [[46, 66, 34], [40, 60, 28], [50, 68, 34], [36, 54, 26]], "thumb": [16, 10]}],
		"strap": {"mode": "surface", "width_m": 0.05}}
	_write("user://smoke/guitar_example.json", guitar)
	var ca = {"format": "playthru-character-v1", "id": "char_a", "height_m": 1.6, "timemap": "timemap_char_a.json",
		"clips": {"song_t0": 0.0, "loop_window": [0.2, 0.75], "fade_s": 0.1}, "present_from": 0.0,
		"placement": {"mode": "fixed", "position": [0.5, 0.0], "yaw_deg": 0.0},
		"offset": {"vector": [0, 0, 0.1], "ease": [0.2, 0.4]},
		"flights": [{"takeoff": 0.2, "landing": 0.4}],
		"springs": {"overrides": [{"contains": "Cap", "stiffness": 4.0}]},
		"instrument": {"config": "guitar_example.json", "placement": {"cx": -0.10, "cy": 0.12, "up": 16, "fw": 14, "tilt": 10, "strum_x": 0.0},
			"fret_hold": {"pose": "fret_pose.json", "apply": true}},
		"legacy_prop_throw": {"bone": "Spring_Cap1", "hand": "Right", "window": [0.15, 0.45], "release": 0.25, "tag": 0.32, "catch": 0.42,
			"path_offsets_s": [0.0, 0.05, 0.08, 0.10, 0.14, 0.30], "target": [1.5, 1.0, 0.0]},
		"options": {"variant": {"b": {"offset": {"vector": [0, 0, 0.2]}}}}}
	_write("user://smoke/char_a.json", ca)
	var cb = {"format": "playthru-character-v1", "id": "char_b", "height_m": 1.6, "start_t": 0.0,
		"clips": {"song_t0": 0.0}, "placement": {"mode": "fit_path", "path": [[0.1, -0.5, 0.1], [0.3, -0.5, 0.26], [0.5, -0.5, 0.42], [0.7, -0.5, 0.58]]},
		"feet_ik": {"enabled": true},
		"instrument": {"config": "guitar_example.json", "legacy_layer": "natural", "strap": {"mode": "ribbon"},
			"natural": {"beat_period_s": 0.25, "beat_offset_s": 0.1, "params": {"gap": 0.05}},
			"free_hands": [{"hand": "Left", "window": [0.3, 0.45]}]}}
	_write("user://smoke/char_b.json", cb)
	var track = {"t": [], "pos": [], "quat_xyzw": [], "fov_y_deg": []}
	for k in 31:
		var q = Basis.looking_at(Vector3(0, 1.0, 0) - Vector3(3, 1.4, 3), Vector3.UP).get_rotation_quaternion()
		track["t"].append(k / 30.0); track["pos"].append([3, 1.4, 3 + 0.01 * k]); track["quat_xyzw"].append([q.x, q.y, q.z, q.w]); track["fov_y_deg"].append(40)
	_write("user://smoke/shots.json", {"format": "playthru-shots-v1", "camera_fps": 30, "shots": {"main": track,
		"close": {"mode": "follow", "target": "char_a", "view": "front", "dist": 1.2}}})
	var run = {"format": "playthru-run-v1", "clock": {"from": 0.0, "to": 0.5, "fps": 30, "beats": {"period_s": 0.25, "offset_s": 0.1}},
		"characters": ["char_a.json", "char_b.json"], "shots": "shots.json", "default_shot": "main", "dump": {"config": "smoke"}}
	var R = PlaythruRunner.new()
	R.autostart = false
	R.inject = {"char_a.json": {"model": Humanoid.build(), "song": Humanoid.walk(1.0, 0.8), "take": Humanoid.walk(1.5, 0.8)},
		"char_b.json": {"model": Humanoid.build(), "song": Humanoid.walk(1.0, 0.8)}}
	add_child(R)
	if not args.has("dump"): args["dump"] = "user://smoke.pose.json"
	args["variant"] = "b"
	R.build(run, "user://smoke", args)
	var H = R.characters.get("char_a")
	if H == null: fails.append("char_a not built")
	elif not is_equal_approx(H.offset.z, 0.2): fails.append("options override not applied")
	if H != null and H.instrument.fret == null: fails.append("fret hold not loaded")
	if R.characters.has("char_b") and R.characters["char_b"].instrument.layer == null: fails.append("legacy natural layer not set")
	if not fails.is_empty(): print("SMOKE FAIL (setup): ", fails)

func _exit_tree() -> void:
	if fails.is_empty(): print("SMOKE OK")
	else: print("SMOKE FAIL: ", fails)
