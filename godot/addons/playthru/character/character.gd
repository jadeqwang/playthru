class_name PlaythruCharacter
extends Node3D
# One performer: rigged glTF loaded at runtime + its song clip, driven by song time (pose_at(t)), configured by a per-character
# JSON (format playthru-character-v1, fields in godot/README.md). Motion layers, in order:
#   1. AnimationTree (MANUAL process): optional in-place walk loop (take clip, hips de-trended) before the clip start time,
#      cross-fade `fade_s`, then the song-time clip (TimeSeek nodes, so any t can be evaluated directly).
#   2. root placement: rigid yaw + translation fit of the clip's hips travel onto a given hips path, or a fixed position.
#      The node itself carries the loop's travel before the start time, plus an optional eased formation offset.
#   3. optional ballistic flights: a CharacterBody3D under real gravity drives the hips height between takeoff and landing.
#   4. TwoBoneIK3D feet: ground clamp + planted lock inside the clip's contact windows, pole from the animated knee.
#   5. SpringBoneSimulator3D on every `Spring_*` chain.
#   6. instrument (PlaythruInstrument child: strap, hands, fingers) and any extra layers (objects with pose(t)).
# Uses Godot built-ins for IK / springs / physics / animation (Principle 1); the root fit and the flight hand-over are small
# custom maths (Phase 2: root motion along a path without skating; Jolt rigid bodies / AnimationTree state machine).
const _Json = preload("../core/json.gd")
const _Gltf = preload("../core/gltf.gd")
const _Skin = preload("../core/skinning.gd")
const _Instrument = preload("../instrument/instrument.gd")
const _LegacyThrow = preload("../legacy/prop_throw.gd")

var id := ""
var cfg := {}
var cfg_dir := ""
var args := {}
var model: Node3D
var skel: Skeleton3D
var tree: AnimationTree
var song: Animation
var loopa: Animation = null
var tm := {}                    # optional timemap json (start time, contacts, strum table, marks, beats)
var tA := 0.0                   # song time the clip takes over (before: the in-place loop, or the clip's first frame held)
var fade_s := 0.3
var present_from := -1e9
var active_range := Vector2(-1e9, 1e9)
var loopw := Vector2(0, 1)
var loop_v := Vector3.ZERO      # model-space hips velocity of the walk loop (m/s)
var song_t0 := 0.0              # song time of the clip's frame 0
var bidx := {}
var rest_ankle_y := 0.09
var ground := 0.0
var height_m := 0.0
var hips_bone := "Hips"
var hips_track_path := NodePath("")
var leg_ik := {}                # side -> {ik, target, pole, lock, locked}
var feet_on := true
var lock_height := 0.03
# feet_ik.blend (default off = the original hard lock): the lock engages and releases without a step, locks at the clip's own
# planted ankle height, and never asks the leg for more reach than it has (soft reach). Fixes, seen in production: a
# 40 cm toe snap at a heel-lift release, 3 cm engage drops, knee snaps out of a straight leg.
var feet_blend := false
var fb := {"engage_s": 0.08, "release_s": Vector2(0.12, 0.35), "release_speed_mps": 1.2, "lift_m": 0.01,
	"soft_reach": Vector2(0.95, 0.995), "pole_bias_m": 0.03, "drift_m": Vector2(0.06, 0.12)}
var planted_ankle_y := 0.09     # lock height with feet_ik.blend (median of the contact windows' lowest ankle), else rest_ankle_y
var springs: SpringBoneSimulator3D = null
var offset := Vector3.ZERO      # formation offset (world m), full until offset_ease.x, eased out by offset_ease.y
var offset_ease := Vector2(1e9, 1e9)
var instrument = null           # PlaythruInstrument
var layers: Array = []          # extra objects with pose(t) run after the instrument (legacy layers, project layers)
var clock = null                # PlaythruMusicClock (for beats and the physics time base); optional
var physics_t0 := 0.0           # song time of physics tick 0 (set by the runner)
var cur_t := 0.0
var last_t := -1.0
# flights
const G = 9.81
var body: CharacterBody3D = null
var flights: Array = []         # [{takeoff, landing_plan, y0, v0, launched, landed, ...}]
var flight_i := 0
var phys_ticks := 0
var flight_dy := 0.0

# ---------------------------------------------------------------- setup
# Load a config file and build. `inject` (tests / procedural content) may give {"model": Node3D, "song": Animation,
# "take": Animation, "instrument_model": Node3D} instead of glb paths.
func load_config(path: String, cli_args: Dictionary = {}, inject: Dictionary = {}) -> void:
	var c = _Json.load_file(path)
	assert(c is Dictionary, "playthru: character config " + path)
	setup(c, path.get_base_dir(), cli_args, inject)

func setup(config: Dictionary, base_dir: String, cli_args: Dictionary = {}, inject: Dictionary = {}) -> void:
	args = cli_args
	cfg = _Json.apply_options(config, args)
	cfg_dir = base_dir
	id = String(cfg.get("id", name))
	name = id
	ground = float(cfg.get("ground_y", 0.0))
	if cfg.has("timemap"): tm = _Json.load_file(_path(cfg["timemap"]))
	if tm == null: tm = {}
	var clips: Dictionary = cfg.get("clips", {})
	song_t0 = float(_ref(clips.get("song_t0", 0.0)))
	fade_s = float(clips.get("fade_s", 0.3))
	loopw = _Json.vec2(clips.get("loop_window", [0.0, 1.0]))
	model = inject["model"] if inject.has("model") else _Gltf.load_scene(_path(cfg["model"]))
	assert(model != null, "playthru: no model for " + id)
	model.name = "model"
	add_child(model)
	skel = model.find_children("*", "Skeleton3D", true, false)[0]
	for i in skel.get_bone_count(): bidx[skel.get_bone_name(i)] = i
	hips_bone = String(cfg.get("hips_bone", "Hips"))
	song = inject["song"] if inject.has("song") else _Gltf.first_animation(_path(clips["song"]))
	assert(song != null, "playthru: no song clip for " + id)
	var take: Animation = null
	if inject.has("take"): take = inject["take"]
	elif clips.has("take"): take = _Gltf.first_animation(_path(clips["take"]))
	tA = float(_ref(cfg.get("start_t", "timemap:tA" if tm.has("tA") else song_t0)))
	present_from = float(_ref(cfg.get("present_from", -1e9)))
	var ar = cfg.get("active_range", [max(present_from, song_t0), song_t0 + song.length])
	active_range = Vector2(float(_ref(ar[0])), float(_ref(ar[1])))
	height_m = float(cfg.get("height_m", 0.0))
	for pre in cfg.get("hidden_meshes", []):
		for mi in model.find_children("*", "MeshInstance3D", true, false):
			if String(mi.name).begins_with(String(pre)): mi.visible = false
	hips_track_path = _find_hips_track(song)
	if take != null: loopa = _make_inplace_loop(take)
	_build_tree()
	_place_root()
	_ankle_ref()
	var fik: Dictionary = cfg.get("feet_ik", {})
	feet_on = bool(fik.get("enabled", true)); lock_height = float(fik.get("lock_height_m", 0.03))
	feet_blend = bool(fik.get("blend", false))
	if feet_blend:
		fb["engage_s"] = float(fik.get("engage_s", fb["engage_s"])); fb["release_s"] = _Json.vec2(fik.get("release_s", [0.12, 0.35]))
		fb["release_speed_mps"] = float(fik.get("release_speed_mps", fb["release_speed_mps"])); fb["lift_m"] = float(fik.get("lift_m", fb["lift_m"]))
		fb["soft_reach"] = _Json.vec2(fik.get("soft_reach", [0.95, 0.995])); fb["pole_bias_m"] = float(fik.get("pole_bias_m", fb["pole_bias_m"]))
		fb["drift_m"] = _Json.vec2(fik.get("drift_m", [0.06, 0.12]))
		_planted_ref()
	if feet_on: _setup_leg_ik()
	_setup_springs()
	var off: Dictionary = cfg.get("offset", {})
	if not off.is_empty():
		offset = _Json.vec3(off.get("vector", [0, 0, 0]))
		offset_ease = _Json.vec2(off.get("ease", [1e9, 1e9]))
	_setup_flights()
	if cfg.has("instrument"):
		var ic: Dictionary = cfg["instrument"]
		var base = {}; var idir = cfg_dir
		if ic.has("config"):
			var ip = _path(ic["config"]); base = _Json.load_file(ip); idir = ip.get_base_dir()
		var over = ic.duplicate(true); over.erase("config")
		instrument = _Instrument.new()
		add_child(instrument)
		instrument.setup(self, _Json.apply_options(_Json.merge(base, over), args), idir, args, inject.get("instrument_model", null))
	if cfg.has("legacy_prop_throw"):
		var L = _LegacyThrow.new(); L.setup(self, cfg["legacy_prop_throw"])
		layers.append(L)
		if instrument != null: instrument.hand_overrides.append(L)
	print("[playthru character %s] start %.3f, clip t0 %.3f len %.2f, loop %s%s" % [id, tA, song_t0, song.length,
		loopa != null, (", options " + str(cfg["_options_applied"])) if cfg.has("_options_applied") else ""])

func _path(p) -> String:
	return _Json.resolve(cfg_dir, String(p))

# a config value may be a number or "timemap:<key/path>" (looked up in the character's timemap)
func _ref(v):
	if v is String and v.begins_with("timemap:"): return _Json.at(tm, v.substr(8))
	return v

# ---------------------------------------------------------------- animation
func _find_hips_track(a: Animation) -> NodePath:
	for i in a.get_track_count():
		if a.track_get_type(i) == Animation.TYPE_POSITION_3D and String(a.track_get_path(i)).ends_with(":" + hips_bone):
			return a.track_get_path(i)
	return NodePath("")

func _hips_track(a: Animation) -> int:
	return a.find_track(hips_track_path, Animation.TYPE_POSITION_3D) if hips_track_path != NodePath("") else -1

func song_hips(t: float) -> Vector3:
	var ht = _hips_track(song)
	if ht < 0: return Vector3.ZERO
	return song.position_track_interpolate(ht, clamp(t - song_t0, 0.0, song.length))

func _make_inplace_loop(take: Animation) -> Animation:
	# walk-loop window of the take clip, hips de-trended so it walks in place; this node carries the travel
	var a = take.duplicate(true)
	var ht = _hips_track(a)
	if ht < 0: return a
	var p0: Vector3 = a.position_track_interpolate(ht, loopw.x)
	var p1: Vector3 = a.position_track_interpolate(ht, loopw.y)
	loop_v = (p1 - p0) / max(loopw.y - loopw.x, 1e-6); loop_v.y = 0
	var s0: Vector3 = song_hips(song_t0)      # the song clip's first hips pose (held before the start time)
	for k in a.track_get_key_count(ht):
		var kt = a.track_get_key_time(ht, k)
		var p: Vector3 = a.track_get_key_value(ht, k)
		var lin = p0 + loop_v * (kt - loopw.x)
		a.track_set_key_value(ht, k, Vector3(p.x - lin.x + s0.x, p.y, p.z - lin.z + s0.z))
	return a

func _build_tree() -> void:
	var lib = AnimationLibrary.new()
	lib.add_animation("song", song)
	if loopa != null: lib.add_animation("loop", loopa)
	tree = AnimationTree.new(); tree.name = "AnimationTree"
	model.add_child(tree)
	tree.root_node = NodePath("..")
	tree.add_animation_library("m", lib)
	var bt = AnimationNodeBlendTree.new()
	var a1 = AnimationNodeAnimation.new(); a1.animation = "m/song"
	bt.add_node("song", a1)
	bt.add_node("seek_song", AnimationNodeTimeSeek.new()); bt.connect_node("seek_song", 0, "song")
	if loopa != null:
		var a2 = AnimationNodeAnimation.new(); a2.animation = "m/loop"
		bt.add_node("loop", a2)
		bt.add_node("seek_loop", AnimationNodeTimeSeek.new()); bt.connect_node("seek_loop", 0, "loop")
		bt.add_node("mix", AnimationNodeBlend2.new())
		bt.connect_node("mix", 0, "seek_loop"); bt.connect_node("mix", 1, "seek_song")
		bt.connect_node("output", 0, "mix")
	else:
		bt.connect_node("output", 0, "seek_song")
	tree.tree_root = bt
	tree.callback_mode_process = AnimationMixer.ANIMATION_CALLBACK_MODE_PROCESS_MANUAL
	tree.active = true

func eval_anim(t: float) -> void:
	tree.set("parameters/seek_song/seek_request", clamp(t - song_t0, 0.0, song.length - 1e-4))
	if loopa != null:
		var w: float = clamp((t - tA) / max(fade_s, 1e-4), 0.0, 1.0)
		w = w * w * (3.0 - 2.0 * w)
		# one continuous pass through the loop window over the short pre-start stretch (no wrap inside present_from .. tA + fade)
		var pf = present_from if present_from > -1e8 else tA - (loopw.y - loopw.x)
		var tl = loopw.x + fposmod(t - (pf - 0.05), loopw.y - loopw.x)
		tree.set("parameters/seek_loop/seek_request", tl)
		tree.set("parameters/mix/blend_amount", w)
	tree.advance(0.0)

# ---------------------------------------------------------------- root placement
func _place_root() -> void:
	var pl: Dictionary = cfg.get("placement", {"mode": "none"})
	var mode = String(pl.get("mode", "none"))
	if mode == "fixed":
		var p = _ref(pl.get("position", [0.0, 0.0]))
		model.transform = Transform3D(Basis(Vector3.UP, deg_to_rad(float(pl.get("yaw_deg", 0.0)))), Vector3(float(p[0]), 0.0, float(p[1])))
		return
	if mode != "fit_path": return
	var path = pl.get("path", null)
	if path == null and pl.has("path_file"):
		path = _Json.at(_Json.load_file(_path(pl["path_file"])), String(pl.get("path_key", "")))
	if not (path is Array) or path.is_empty():
		push_warning("playthru character %s: fit_path without a path" % id); return
	# rigid 2D (yaw + translation) least-squares fit of the clip's own hips travel onto the given hips path [[t, x, z], ...]
	var f0 = float(_ref(pl.get("fit_from", tA + fade_s))); var f1 = float(_ref(pl.get("fit_to", active_range.y)))
	var A = []; var B = []
	for r in path:
		var tt: float = float(r[0])
		if r[1] == null or tt < f0 or tt > f1: continue
		var h = song_hips(tt)
		A.append(Vector2(h.x, h.z)); B.append(Vector2(float(r[1]), float(r[2])))
	if A.size() < 2: return
	var ca = Vector2.ZERO; var cb = Vector2.ZERO
	for i in A.size(): ca += A[i]; cb += B[i]
	ca /= A.size(); cb /= B.size()
	var sxx = 0.0; var sxy = 0.0
	for i in A.size():
		var a: Vector2 = A[i] - ca; var b: Vector2 = B[i] - cb
		sxx += a.dot(b); sxy += a.cross(b)
	var th = atan2(sxy, sxx)          # rotation in the x-z plane taking a -> b == rotation about +Y by -th
	var ra = Vector2(ca.x * cos(th) - ca.y * sin(th), ca.x * sin(th) + ca.y * cos(th))
	var tr = cb - ra
	model.transform = Transform3D(Basis(Vector3.UP, -th), Vector3(tr.x, 0.0, tr.y))
	var err = 0.0
	for i in A.size():
		var a: Vector2 = A[i]
		err = max(err, (Vector2(a.x * cos(th) - a.y * sin(th), a.x * sin(th) + a.y * cos(th)) + tr).distance_to(B[i]))
	print("[playthru character %s] root fit yaw %.1f deg, max dev %.2f m over %d samples" % [id, rad_to_deg(th), err, A.size()])

func _ankle_ref() -> void:
	if not (bidx.has("LeftFoot") and bidx.has("RightFoot")): return
	var miny = 1e9
	for k in 200:
		eval_anim(song_t0 + song.length * k / 199.0)
		for s in ["Left", "Right"]: miny = min(miny, skel.get_bone_global_pose(bidx[s + "Foot"]).origin.y)
	rest_ankle_y = miny
	planted_ankle_y = miny

# feet_ik.blend: planted ankle height = median over the contact windows of each window's lowest ankle (the clip-wide minimum can
# be a crouch / landing frame, which sinks the soles and over-stretches the legs)
func _planted_ref() -> void:
	if not (bidx.has("LeftFoot") and bidx.has("RightFoot")): return
	var C = cfg.get("contacts", tm.get("contacts", {}))
	var lows = []
	for s in ["Left", "Right"]:
		for c in C.get("left" if s == "Left" else "right", []):
			var c0 = max(float(c[0]), tA + fade_s); var c1 = min(float(c[1]), song_t0 + song.length)
			if c1 - c0 < 0.05: continue
			var lo = 1e9
			for k in 13:
				eval_anim(lerp(c0, c1, k / 12.0)); lo = min(lo, skel.get_bone_global_pose(bidx[s + "Foot"]).origin.y)
			lows.append(lo)
	if lows.size() > 0:
		lows.sort(); planted_ankle_y = max(rest_ankle_y, lows[lows.size() / 2])

# ---------------------------------------------------------------- IK + springs (built-ins)
func marker(n: String) -> Node3D:
	var m = Node3D.new(); m.name = n; add_child(m); return m

func _setup_leg_ik() -> void:
	for s in ["Left", "Right"]:
		if not (bidx.has(s + "UpLeg") and bidx.has(s + "Leg") and bidx.has(s + "Foot")): continue
		var ik = TwoBoneIK3D.new(); ik.name = "LegIK_" + s
		skel.add_child(ik)
		ik.setting_count = 1
		ik.set_root_bone_name(0, s + "UpLeg"); ik.set_middle_bone_name(0, s + "Leg"); ik.set_end_bone_name(0, s + "Foot")
		var tg = marker("foot_target_" + s); var pl = marker("knee_pole_" + s)
		ik.set_target_node(0, ik.get_path_to(tg)); ik.set_pole_node(0, ik.get_path_to(pl))
		leg_ik[s] = {"ik": ik, "target": tg, "pole": pl, "lock": Vector3.ZERO, "locked": false,
			"out": Vector3.ZERO, "has_out": false, "t_eng": -1e9, "eng_y": 0.0, "rel_off": Vector3.ZERO, "t_rel": -1e9, "rel_s": 0.2}

func _setup_springs() -> void:
	var sc: Dictionary = cfg.get("springs", {})
	if not bool(sc.get("enabled", true)): return
	var prefix = String(sc.get("prefix", "Spring_"))
	var roots = []
	for n in bidx.keys():
		if not String(n).begins_with(prefix): continue
		var p = skel.get_bone_parent(bidx[n])
		if p >= 0 and skel.get_bone_name(p).begins_with(prefix): continue
		roots.append(n)
	if roots.is_empty(): return
	springs = SpringBoneSimulator3D.new(); springs.name = "Springs"
	skel.add_child(springs)
	springs.setting_count = roots.size()
	for i in roots.size():
		var r: String = roots[i]
		var e = r
		while true:
			var nx = ""
			for c in skel.get_bone_children(bidx[e]):
				if skel.get_bone_name(c).begins_with(prefix): nx = skel.get_bone_name(c)
			if nx == "": break
			e = nx
		var p = {"radius": 0.02, "end_length": 0.08, "stiffness": 1.2, "drag": 0.4, "gravity": 0.3}
		for k in p.keys(): p[k] = float(sc.get(k, p[k]))
		for ov in sc.get("overrides", []):
			var key = String(ov.get("contains", ""))
			if key != "" and r.contains(key):
				for k in p.keys(): p[k] = float(ov.get(k, p[k]))
		springs.set_root_bone_name(i, r); springs.set_end_bone_name(i, e)
		springs.set_extend_end_bone(i, true); springs.set_end_bone_length(i, p["end_length"])
		springs.set_radius(i, p["radius"]); springs.set_stiffness(i, p["stiffness"])
		springs.set_drag(i, p["drag"]); springs.set_gravity(i, p["gravity"])
	print("[playthru character %s] spring chains: %s" % [id, roots])

# ---------------------------------------------------------------- flights: CharacterBody3D under real gravity
func _setup_flights() -> void:
	for f in cfg.get("flights", []):
		var tk = float(_ref(f["takeoff"])); var ld = float(_ref(f["landing"]))
		# takeoff velocity from the planned hang time; the landing then comes out of the physics step
		flights.append({"takeoff": tk, "landing_plan": ld, "y0": song_hips(tk).y, "v0": G * (ld - tk) / 2.0})
	if flights.is_empty(): return
	body = CharacterBody3D.new(); body.name = "flight_body"
	var cs = CollisionShape3D.new(); var cap = CapsuleShape3D.new(); cap.radius = 0.15; cap.height = 0.6
	cs.shape = cap; cs.position.y = 0.3; body.add_child(cs)
	add_child(body)
	var lane = _Json.vec3(cfg.get("flight_lane", [0.0, 0.0, 200.0]))   # its own lane far from the set, flat floor below
	body.top_level = true
	body.position = Vector3(lane.x, ground, lane.z)
	var fl = StaticBody3D.new(); fl.top_level = true; var fs = CollisionShape3D.new(); var bx = BoxShape3D.new(); bx.size = Vector3(4, 0.2, 4)
	fs.shape = bx; fs.position = Vector3(lane.x, ground - 0.1, lane.z); fl.add_child(fs); add_child(fl)
	body.floor_snap_length = 0.0

func _physics_process(delta: float) -> void:
	if body == null or flight_i >= flights.size(): return
	phys_ticks += 1
	var pt = physics_t0 + phys_ticks * delta
	var F: Dictionary = flights[flight_i]
	if not F.has("launched") and pt >= float(F["takeoff"]) - 1e-4:
		F["launched"] = true; body.velocity = Vector3(0, F["v0"], 0)
		body.position.y = ground + 0.002
	if F.has("launched") and not F.has("landed"):
		body.velocity.y -= G * delta
		body.move_and_slide()
		if body.is_on_floor() and body.velocity.y <= 0.0 and pt > float(F["takeoff"]) + 0.05:
			F["landed"] = pt
			print("[playthru character %s] physics landing at %.4f (plan %.4f)" % [id, pt, F["landing_plan"]])
	flight_dy = body.position.y - ground

func _apply_flights(t: float) -> void:
	if body == null: return
	var hi: int = bidx.get(hips_bone, -1)
	if hi < 0: return
	for F in flights:
		if not F.has("launched"): continue
		var hp = skel.get_bone_pose_position(hi)
		var tk: float = F["takeoff"]; var land: float = F.get("landed", 1e9)
		if t >= tk and t <= land + 0.0001:
			var target_y: float = F["y0"] + flight_dy
			F["maxdev"] = max(F.get("maxdev", 0.0), abs(target_y - hp.y)); F["last_d"] = target_y - hp.y
			skel.set_bone_pose_position(hi, Vector3(hp.x, target_y, hp.z))
		elif t > land and t < land + 0.12:
			# hand back from the physics body to the clip's landing absorb without a step
			var k: float = 1.0 - smooth01((t - land) / 0.12)
			skel.set_bone_pose_position(hi, Vector3(hp.x, hp.y + F.get("last_d", 0.0) * k, hp.z))
	if flights[flight_i].has("landed") and flight_i < flights.size() - 1 and t > float(flights[flight_i]["landed"]) + 0.12:
		flight_i += 1

# ---------------------------------------------------------------- per frame
func pose_at(t: float) -> void:
	cur_t = t
	visible = t >= present_from
	eval_anim(t)
	# before the start time the in-place loop walks; the node carries the loop's travel up to the hand-over point
	position = model.transform.basis * (loop_v * min(t - tA, 0.0)) if loopa != null else Vector3.ZERO
	if offset != Vector3.ZERO: position += offset * (1.0 - smooth01((t - offset_ease.x) / max(offset_ease.y - offset_ease.x, 1e-4)))
	_apply_flights(t)
	if feet_on: _feet(t)
	if instrument != null: instrument.pose(t)
	for L in layers: L.pose(t)
	last_t = t

func in_contact(side: String, t: float) -> bool:
	var C = cfg.get("contacts", tm.get("contacts", {}))
	for c in C.get("left" if side == "Left" else "right", []):
		if t >= float(c[0]) and t <= float(c[1]): return true
	return t < tA

func _feet(t: float) -> void:
	var gx = skel.global_transform
	for s in leg_ik.keys():
		var L: Dictionary = leg_ik[s]
		var ank: Vector3 = gx * skel.get_bone_global_pose(bidx[s + "Foot"]).origin
		var kn: Vector3 = gx * skel.get_bone_global_pose(bidx[s + "Leg"]).origin
		var hip: Vector3 = gx * skel.get_bone_global_pose(bidx[s + "UpLeg"]).origin
		var tgt = ank
		tgt.y = max(tgt.y, ground + rest_ankle_y)
		var planted = t >= tA and in_contact(s, t) and (ank.y - ground - rest_ankle_y) < lock_height
		if feet_blend:
			tgt.y = max(ank.y, ground + planted_ankle_y)
			planted = t >= tA and in_contact(s, t) and (ank.y - ground) < max(rest_ankle_y + lock_height, planted_ankle_y + float(fb["lift_m"]))
			tgt = _soft_reach(hip, kn, ank, _foot_blend(s, L, t, tgt, planted))
			L["out"] = tgt
		elif planted:
			if not L["locked"]:
				L["locked"] = true; L["lock"] = Vector3(tgt.x, ground + rest_ankle_y, tgt.z)
			tgt = L["lock"]
		else:
			L["locked"] = false
		L["target"].global_position = tgt
		# pole: push the animated knee away from the hip-ankle line (keeps the clip's own knee direction)
		var u = (ank - hip).normalized()
		var out = kn - (hip + u * (kn - hip).dot(u))
		if feet_blend and bidx.has(hips_bone):
			# a near-straight clip knee gives a tiny, noisy offset: bias it toward the pelvis forward, fading as the knee bends
			var fwd: Vector3 = (gx * skel.get_bone_global_pose(bidx[hips_bone])).basis.orthonormalized().z; fwd -= u * fwd.dot(u)
			if fwd.length() > 1e-4: out += fwd.normalized() * float(fb["pole_bias_m"])
		if out.length() < 0.01: out = model.global_transform.basis.z * 0.05
		L["pole"].global_position = kn + out.normalized() * 0.5

func next_contact(side: String, t: float) -> float:
	var C = cfg.get("contacts", tm.get("contacts", {}))
	var nx = 1e9
	for c in C.get("left" if side == "Left" else "right", []):
		if float(c[0]) > t: nx = min(nx, float(c[0]))
	return nx

# feet_ik.blend: foot target = clip ankle target + a lock offset that never steps (while planted, soft-capped horizontally at drift_m). Engage: lock xz = last frame's target (a re-lock
# during a release blend stays continuous), height eases to the planted height over engage_s. Release: offset (last target - clip
# target) eases out (smoothstep) at about release_speed_mps, within [release_s.x, min(release_s.y, time to this foot's next contact)].
func _foot_blend(s: String, L: Dictionary, t: float, clip_tgt: Vector3, planted: bool) -> Vector3:
	var o: Vector3
	var prev: Vector3 = L["out"] if L["has_out"] else clip_tgt
	if planted:
		if not L["locked"]:
			L["locked"] = true; L["t_eng"] = t; L["eng_y"] = prev.y
			L["lock"] = Vector3(prev.x, ground + planted_ankle_y, prev.z)
		o = L["lock"]
		o.y = lerp(float(L["eng_y"]), o.y, smooth01((t - float(L["t_eng"])) / float(fb["engage_s"])))
		var dm: Vector2 = fb["drift_m"]
		if dm.y > 0.0:
			# the lock tracks the clip when the clip carries the foot away (horizontal lock - clip offset soft-capped)
			var e = Vector2(o.x - clip_tgt.x, o.z - clip_tgt.z); var el = e.length()
			if el > dm.x:
				var e2 = e / el * (dm.x + (dm.y - dm.x) * tanh((el - dm.x) / (dm.y - dm.x)))
				o.x = clip_tgt.x + e2.x; o.z = clip_tgt.z + e2.y
	else:
		if L["locked"]:
			L["locked"] = false; L["t_rel"] = t; L["rel_off"] = prev - clip_tgt
			var rs: Vector2 = fb["release_s"]
			var cap = max(rs.x, min(rs.y, next_contact(s, t) - t - 0.02))
			L["rel_s"] = clamp(float(L["rel_off"].length()) / float(fb["release_speed_mps"]), rs.x, cap)
		o = clip_tgt + L["rel_off"] * (1.0 - smooth01((t - float(L["t_rel"])) / float(L["rel_s"])))
		o.y = max(o.y, ground + planted_ankle_y)
	L["out"] = o; L["has_out"] = true
	return o

# feet_ik.blend soft reach: distances up to max(soft_reach.x x leg length, the clip's own hip-ankle distance) pass unchanged;
# beyond, they approach soft_reach.y x leg length smoothly (tanh): the foot trails slightly instead of the leg locking straight
# (leaving a straight leg snaps the knee).
func _soft_reach(hip: Vector3, kn: Vector3, ank: Vector3, tgt: Vector3) -> Vector3:
	var sr: Vector2 = fb["soft_reach"]
	var lmax = hip.distance_to(kn) + kn.distance_to(ank)
	var hard = sr.y * lmax
	var d0 = min(max(sr.x * lmax, hip.distance_to(ank)), hard - 0.002)
	var v = tgt - hip; var d = v.length()
	if d <= d0 or d < 1e-6: return tgt
	var w = hard - d0
	return hip + v / d * (d0 + w * tanh((d - d0) / w))

# ---------------------------------------------------------------- data access for instruments / layers
func beats() -> Array:
	var b = []
	for e in tm.get("beats_used", []): b.append(float(e["song"]) if e is Dictionary else float(e))
	if b.is_empty() and clock != null: b = clock.beats
	return b

# strum stroke value (about -1..1) at song time t: timemap strum table {z, t0, rate}; else a 2 Hz sine
func strum_at(t: float) -> float:
	var st: Dictionary = tm.get("strum", {})
	if st.is_empty() or not st.has("z"): return sin(TAU * 2.0 * t) * 0.5
	var z: Array = st["z"]
	var t0: float = float(st.get("t0", _Json.at(tm, "song_range/0", song_t0))); var rate: float = float(st.get("rate", tm.get("rate", 120.0)))
	var f: float = clamp((t - t0) * rate, 0.0, z.size() - 1.001)
	var i = int(f)
	return lerp(float(z[i]), float(z[i + 1]), f - i)

# ---------------------------------------------------------------- bone helpers (skeleton space)
func gp(b: int) -> Transform3D:
	return skel.get_bone_global_pose(b)

func set_gbasis(b: int, B: Basis) -> void:
	var p = skel.get_bone_parent(b)
	var PB: Basis = gp(p).basis if p >= 0 else Basis()
	skel.set_bone_pose_rotation(b, (PB.inverse() * B).orthonormalized().get_rotation_quaternion())

# skeleton space: origin Hips, y = Hips->Spine2, x = character left (hip + shoulder lines), z = forward
func torso_frame() -> Transform3D:
	var hp = gp(bidx["Hips"]).origin
	var y = (gp(bidx["Spine2"]).origin - hp).normalized()
	var x = (gp(bidx["LeftUpLeg"]).origin - gp(bidx["RightUpLeg"]).origin).normalized() \
		+ (gp(bidx["LeftArm"]).origin - gp(bidx["RightArm"]).origin).normalized()
	x = (x - y * x.dot(y)).normalized()
	return Transform3D(Basis(x, y, x.cross(y).normalized()), hp)

func skin_points(pts: Array) -> PackedVector3Array:
	return _Skin.skin(skel, pts)

static func smooth01(x: float) -> float:
	x = clamp(x, 0.0, 1.0); return x * x * (3.0 - 2.0 * x)
