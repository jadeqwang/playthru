class_name PlaythruCharacter
extends Node3D
# One performer: rigged glTF loaded at runtime + its song clip, driven by song time (pose_at(t)), configured by a per-character
# JSON (format playthru-character-v1, fields in godot/README.md). Motion layers, in order:
#   1. AnimationTree (MANUAL process): optional in-place walk loop (take clip, hips de-trended) before the clip start time,
#      cross-fade `fade_s`, then the song-time clip (TimeSeek nodes, so any t can be evaluated directly). Several clips joined in
#      time: clips.segments [{id, song (glb), song_t0, from, blend_s}] (segment i takes over from `from` with a smoothstep cross-fade
#      of blend_s; each segment names its own motion source, so one stretch can be swapped without rebaking the others).
#   2. root placement: rigid yaw + translation fit of the clip's hips travel onto a given hips path, or a fixed position.
#      The node itself carries the loop's travel before the start time, plus an optional eased formation offset.
#   3. optional ballistic flights: a CharacterBody3D under real gravity drives the hips height between takeoff and landing.
#   4. TwoBoneIK3D feet: ground clamp + planted lock inside the clip's contact windows, pole from the animated knee.
#   5. SpringBoneSimulator3D on every `Spring_*` chain.
#   6. instrument (PlaythruInstrument child: strap, hands, fingers) and any extra layers (objects with pose(t)); config "layers":
#      [{type: "reach" | "worn_prop" | "groove", ...}] (groove.gd: on-beat pelvis dip + head nod, applied before the feet IK) (reach.gd: hand IK to world / instrument / bone points; worn_prop.gd: a detachable
#      worn prop such as a cap).
#   7. anchors (config "anchors" {name: {bone, offset} | {instrument_point}}): Node3D children (anchors/<name>) updated last, for
#      effects that start at a hand / prop (anchor(name)).
# Per-foot ground: timemap "ground_track" {t0, rate, L: [...], R: [...]} (sole level per foot, world m, added to ground_y) for decks /
# slopes / steps; else the flat ground_y.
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
var segs: Array = []            # [{id, anim, t0, from, blend_s, len}] (clips.segments; one entry = the plain song clip)
var clip_range := Vector2.ZERO  # song time covered by the clips
var gtrack := {}                # per-foot ground track (timemap ground_track): {t0, rate, L: PackedFloat32Array, R: ...}
var anchors := {}               # name -> {node, bone, offset, point}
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
	"soft_reach": Vector2(0.95, 0.995), "pole_bias_m": 0.03, "drift_m": Vector2(0.06, 0.12), "release_lift_m": 0.0}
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
	if clips.has("segments"):
		var cache = {}
		for sg in clips["segments"]:
			var sp = String(sg["song"])
			if not cache.has(sp): cache[sp] = _Gltf.first_animation(_path(sp))
			var an: Animation = cache[sp]
			assert(an != null, "playthru: no clip " + sp + " for " + id)
			var st0 = float(_ref(sg.get("song_t0", 0.0)))
			segs.append({"id": String(sg.get("id", "seg%d" % segs.size())), "anim": an, "t0": st0, "from": float(_ref(sg.get("from", st0))),
				"blend_s": float(sg.get("blend_s", 0.1)), "len": an.length})
		song = segs[0]["anim"]; song_t0 = segs[0]["t0"]
	else:
		song = inject["song"] if inject.has("song") else _Gltf.first_animation(_path(clips["song"]))
		assert(song != null, "playthru: no song clip for " + id)
		segs.append({"id": "song", "anim": song, "t0": song_t0, "from": -1e9, "blend_s": 0.0, "len": song.length})
	clip_range = Vector2(song_t0, segs[segs.size() - 1]["t0"] + segs[segs.size() - 1]["len"])
	var gt = tm.get("ground_track", {})
	if gt is Dictionary and gt.has("L"):
		gtrack = {"t0": float(gt.get("t0", 0.0)), "rate": float(gt.get("rate", 120.0)), "L": PackedFloat32Array(gt["L"]), "R": PackedFloat32Array(gt["R"])}
	var take: Animation = null
	if inject.has("take"): take = inject["take"]
	elif clips.has("take"): take = _Gltf.first_animation(_path(clips["take"]))
	tA = float(_ref(cfg.get("start_t", "timemap:tA" if tm.has("tA") else song_t0)))
	present_from = float(_ref(cfg.get("present_from", -1e9)))
	var ar = cfg.get("active_range", [max(present_from, song_t0), clip_range.y])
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
		fb["release_lift_m"] = float(fik.get("release_lift_m", 0.0))   # the released foot clears the ground by up to this (sine over the release
		# blend): a clip that shuffles a foot along the ground at a step start reads as a small step instead of a skate
		_planted_ref()
	if cfg.get("feet_ik", {}).get("print_refs", false): print("[playthru character %s] feet refs rest %.6f planted %.6f" % [id, rest_ankle_y, planted_ankle_y])
	_ref_sets_setup()   # (ref_ranges)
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
	for lc in cfg.get("layers", []):
		var L = null
		match String(lc.get("type", "")):
			"reach": L = load(get_script().resource_path.get_base_dir().path_join("reach.gd")).new()
			"worn_prop": L = load(get_script().resource_path.get_base_dir().path_join("worn_prop.gd")).new()
			"hand_prop": L = load(get_script().resource_path.get_base_dir().path_join("../prop/hand_prop.gd").simplify_path()).new()   # (hand_prop) prop/hand_prop.gd
			"hide_bones": L = load(get_script().resource_path.get_base_dir().path_join("hide_bones.gd")).new()   # (hide_bones) first-person body hiding
			"prop_pin": L = load(get_script().resource_path.get_base_dir().path_join("prop_pin.gd")).new()   # (prop_pin) small held prop pinned along a bigger held object
			"groove": L = load(get_script().resource_path.get_base_dir().path_join("groove.gd")).new()   # (groove) on-beat hip dip + head nod over planted motion
			_: push_warning("playthru character %s: unknown layer type %s" % [id, lc.get("type", "")])
		if L != null: L.setup(self, lc); layers.append(L)
	_setup_anchors()
	if cfg.has("legacy_prop_throw"):
		var L = _LegacyThrow.new(); L.setup(self, cfg["legacy_prop_throw"])
		layers.append(L)
		if instrument != null: instrument.hand_overrides.append(L)
	print("[playthru character %s] start %.3f, clips %.3f..%.3f (%d segment(s) %s), loop %s%s" % [id, tA, clip_range.x, clip_range.y, segs.size(),
		segs.map(func(e): return e["id"]), loopa != null, (", options " + str(cfg["_options_applied"])) if cfg.has("_options_applied") else ""])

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
	var p = Vector3.ZERO
	var W = seg_weights(t)
	for i in segs.size():
		if W[i] <= 0.0: continue
		var a: Animation = segs[i]["anim"]; var ht = _hips_track(a)
		if ht < 0: continue
		p += W[i] * a.position_track_interpolate(ht, clamp(t - float(segs[i]["t0"]), 0.0, float(segs[i]["len"])))
	return p

# segment weights at song time t (sum 1): segment i fades in over [from_i, from_i + blend_s_i] on top of everything before it
func seg_weights(t: float) -> Array:
	var W = []; W.resize(segs.size()); W.fill(0.0); W[0] = 1.0
	for i in range(1, segs.size()):
		var w = smooth01((t - float(segs[i]["from"])) / max(float(segs[i]["blend_s"]), 1e-4))
		for j in i: W[j] *= (1.0 - w)
		W[i] = w
	return W

# which segment (id) drives song time t (the strongest weight)
func segment_at(t: float) -> String:
	var W = seg_weights(t); var b = 0
	for i in W.size():
		if W[i] > W[b]: b = i
	return segs[b]["id"]

# ground under one foot ("Left" / "Right") at song time t: ground_y + the timemap ground track
func gnd(side: String, t: float) -> float:
	if gtrack.is_empty(): return ground
	var arr: PackedFloat32Array = gtrack["L" if side == "Left" else "R"]
	var f = clamp((t - float(gtrack["t0"])) * float(gtrack["rate"]), 0.0, arr.size() - 1.001)
	var i = int(f)
	return ground + lerp(arr[i], arr[min(i + 1, arr.size() - 1)], f - i)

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
	for i in segs.size(): lib.add_animation("seg%d" % i, segs[i]["anim"])
	if loopa != null: lib.add_animation("loop", loopa)
	tree = AnimationTree.new(); tree.name = "AnimationTree"
	model.add_child(tree)
	tree.root_node = NodePath("..")
	tree.add_animation_library("m", lib)
	var bt = AnimationNodeBlendTree.new()
	# segments: seek_seg<i> per clip, chained Blend2 nodes (join<i> = blend(previous chain, seg<i>)); "seek_song" = the chain's end
	for i in segs.size():
		var a1 = AnimationNodeAnimation.new(); a1.animation = "m/seg%d" % i
		bt.add_node("seg%d" % i, a1)
		bt.add_node("seek_seg%d" % i, AnimationNodeTimeSeek.new()); bt.connect_node("seek_seg%d" % i, 0, "seg%d" % i)
	var chain = "seek_seg0"
	for i in range(1, segs.size()):
		bt.add_node("join%d" % i, AnimationNodeBlend2.new())
		bt.connect_node("join%d" % i, 0, chain); bt.connect_node("join%d" % i, 1, "seek_seg%d" % i); chain = "join%d" % i
	var song_out = chain
	if loopa != null:
		var a2 = AnimationNodeAnimation.new(); a2.animation = "m/loop"
		bt.add_node("loop", a2)
		bt.add_node("seek_loop", AnimationNodeTimeSeek.new()); bt.connect_node("seek_loop", 0, "loop")
		bt.add_node("mix", AnimationNodeBlend2.new())
		bt.connect_node("mix", 0, "seek_loop"); bt.connect_node("mix", 1, song_out)
		bt.connect_node("output", 0, "mix")
	else:
		bt.connect_node("output", 0, song_out)
	tree.tree_root = bt
	tree.callback_mode_process = AnimationMixer.ANIMATION_CALLBACK_MODE_PROCESS_MANUAL
	tree.active = true

func eval_anim(t: float) -> void:
	for i in segs.size():
		tree.set("parameters/seek_seg%d/seek_request" % i, clamp(t - float(segs[i]["t0"]), 0.0, float(segs[i]["len"]) - 1e-4))
	for i in range(1, segs.size()):
		tree.set("parameters/join%d/blend_amount" % i, smooth01((t - float(segs[i]["from"])) / max(float(segs[i]["blend_s"]), 1e-4)))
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
	var miny = _min_ankle(_ref_range())
	rest_ankle_y = miny
	planted_ankle_y = miny

func _min_ankle(rr: Vector2) -> float:
	var miny = 1e9
	for k in 200:
		var tk = rr.x + (rr.y - rr.x) * k / 199.0
		eval_anim(tk)
		for s in ["Left", "Right"]: miny = min(miny, skel.get_bone_global_pose(bidx[s + "Foot"]).origin.y - (gnd(s, tk) - ground))
	return miny

# (ref_ranges) feet_ik.ref_ranges [[t0, t1], ...] (t1 may be "end_before:<segment id>"): one set of ankle references per range, each
# measured like ref_range over its own range (entry 0 exactly as ref_range = entry 0; later entries count only the contact windows
# inside their range; an entry may instead give the values: {"from": t, "rest": y, "planted": y}); at time t the feet use the set of the
# last range starting at or before t (before the first: entry 0). Appending a
# segment with its own range moves neither the earlier feet nor (with a later entry) its own by anything earlier. Overrides ref_range.
var ref_sets := []      # [{a, rest, planted}]
func _ref_sets_setup() -> void:
	var rs = cfg.get("feet_ik", {}).get("ref_ranges", null)
	if not (rs is Array) or rs.is_empty() or not (bidx.has("LeftFoot") and bidx.has("RightFoot")): return
	for k in rs.size():
		if rs[k] is Dictionary:   # explicit values {"from": t, "rest": y, "planted": y} (e.g. copied from another build's log line below)
			ref_sets.append({"a": float(_ref(rs[k]["from"])), "rest": float(rs[k]["rest"]), "planted": float(rs[k].get("planted", rs[k]["rest"]))})
			continue
		var rr = _resolve_range(rs[k])
		var rest = _min_ankle(rr)
		var pl = _planted_over(-1e9 if k == 0 else rr.x, rr.y, rest) if feet_blend else rest
		ref_sets.append({"a": float(_ref(rs[k][0])), "rest": rest, "planted": pl})
	rest_ankle_y = ref_sets[0]["rest"]; planted_ankle_y = ref_sets[0]["planted"]
	for e in ref_sets: print("[playthru character %s] feet ref set from %.4f: rest %.6f planted %.6f" % [id, e["a"], e["rest"], e["planted"]])

func _use_ref_set(t: float) -> void:
	if ref_sets.is_empty(): return
	var e = ref_sets[0]
	for r in ref_sets:
		if t >= r["a"]: e = r
	rest_ankle_y = e["rest"]; planted_ankle_y = e["planted"]

# (ref_range) feet_ik.ref_range [t0, t1]: the song range the ankle references above are measured over (default the clip range), so
# appending a later segment cannot move the feet of the earlier ones
func _ref_range() -> Vector2:
	# an end given as "end_before:<segment id>" = the clip end of the segment listed before that one (the range a build without it had)
	var r = cfg.get("feet_ik", {}).get("ref_range", null)
	if not (r is Array): return clip_range
	return _resolve_range(r)

func _resolve_range(r: Array) -> Vector2:
	var e = r[1]
	if e is String and e.begins_with("end_before:"):
		var sid = e.substr(11); e = clip_range.y
		for i in range(1, segs.size()):
			if segs[i]["id"] == sid: e = segs[i - 1]["t0"] + segs[i - 1]["len"]; break
	return Vector2(max(float(_ref(r[0])), clip_range.x), min(float(_ref(e)), clip_range.y))

# feet_ik.blend: planted ankle height = median over the contact windows of each window's lowest ankle (the clip-wide minimum can
# be a crouch / landing frame, which sinks the soles and over-stretches the legs)
func _planted_ref() -> void:
	if not (bidx.has("LeftFoot") and bidx.has("RightFoot")): return
	planted_ankle_y = _planted_over(-1e9, _ref_range().y, rest_ankle_y)

func _planted_over(r_lo: float, r_hi: float, rest: float) -> float:
	var C = cfg.get("contacts", tm.get("contacts", {}))
	var lows = []
	for s in ["Left", "Right"]:
		for c in C.get("left" if s == "Left" else "right", []):
			var c0 = max(max(float(c[0]), tA + fade_s), r_lo); var c1 = min(float(c[1]), r_hi)
			if c1 - c0 < 0.05: continue
			var lo = 1e9
			for k in 13:
				var tk = lerp(c0, c1, k / 12.0)
				eval_anim(tk); lo = min(lo, skel.get_bone_global_pose(bidx[s + "Foot"]).origin.y - (gnd(s, tk) - ground))
			lows.append(lo)
	if lows.size() > 0:
		lows.sort(); return max(rest, lows[lows.size() / 2])
	return rest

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
	# (spring_colliders) optional body capsules the chains cannot enter (e.g. long hair vs the back):
	#   springs.colliders = [{"bone", "radius", "height", "offset": [x,y,z] bone-local, "rotation_deg": [x,y,z]}], applied to the chains
	#   whose root name contains one of springs.collide_chains (default: all)
	var cols: Array = sc.get("colliders", [])
	for cc in cols:
		var col = SpringBoneCollisionCapsule3D.new(); col.bone_name = String(cc["bone"])
		col.radius = float(cc.get("radius", 0.1)); col.height = float(cc.get("height", 0.3))
		col.position_offset = _Json.vec3(cc.get("offset", [0, 0, 0]))
		var rd = _Json.vec3(cc.get("rotation_deg", [0, 0, 0])) * (PI / 180.0)
		col.rotation_offset = Quaternion.from_euler(rd)
		springs.add_child(col)
	if not cols.is_empty():
		var only: Array = sc.get("collide_chains", [])
		for i in roots.size():
			var on = only.is_empty()
			for k in only: on = on or String(roots[i]).contains(String(k))
			springs.set_enable_all_child_collisions(i, on)
	print("[playthru character %s] spring chains: %s%s" % [id, roots, (" (%d colliders)" % cols.size()) if cols.size() else ""])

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
	for hw in cfg.get("hidden", []):   # config "hidden": [[t0, t1], ...] song-time windows the character is not shown (still posed)
		if t >= float(hw[0]) and t < float(hw[1]): visible = false
	eval_anim(t)
	# before the start time the in-place loop walks; the node carries the loop's travel up to the hand-over point
	position = model.transform.basis * (loop_v * min(t - tA, 0.0)) if loopa != null else Vector3.ZERO
	if offset != Vector3.ZERO: position += offset * (1.0 - smooth01((t - offset_ease.x) / max(offset_ease.y - offset_ease.x, 1e-4)))
	for ow in cfg.get("offsets", []):   # config "offsets": [{vector [x, y, z] (world m), window [t0, t1], blend_s}]: a placement nudge eased in
		# from t0 and out to t1 (e.g. clearance between two retargeted bodies bigger than the source's); best eased while hidden / airborne
		var a0 = float(_ref(ow["window"][0])); var a1 = float(_ref(ow["window"][1])); var bl = max(float(ow.get("blend_s", 0.3)), 1e-4)
		position += _Json.vec3(ow["vector"]) * smooth01((t - a0) / bl) * (1.0 - smooth01((t - (a1 - bl)) / bl))
	_apply_flights(t)
	for L in layers:
		if L.has_method("pre_feet"): L.pre_feet(t)   # e.g. a groove dipping the pelvis (the feet IK below keeps planted feet locked)
	if feet_on: _feet(t)
	for L in layers:
		if L.has_method("pre_pose"): L.pre_pose(t)   # e.g. a reach leaning the upper body (before the instrument follows the torso)
	if instrument != null: instrument.pose(t)
	for L in layers: L.pose(t)
	_update_anchors()
	last_t = t

func in_contact(side: String, t: float) -> bool:
	var C = cfg.get("contacts", tm.get("contacts", {}))
	for c in C.get("left" if side == "Left" else "right", []):
		if t >= float(c[0]) and t <= float(c[1]): return true
	return t < tA

func _feet(t: float) -> void:
	_use_ref_set(t)   # (ref_ranges)
	var gx = skel.global_transform
	for s in leg_ik.keys():
		var L: Dictionary = leg_ik[s]
		var gl = gnd(s, t)      # per-foot ground (ground track)
		var ank: Vector3 = gx * skel.get_bone_global_pose(bidx[s + "Foot"]).origin
		var kn: Vector3 = gx * skel.get_bone_global_pose(bidx[s + "Leg"]).origin
		var hip: Vector3 = gx * skel.get_bone_global_pose(bidx[s + "UpLeg"]).origin
		var tgt = ank
		tgt.y = max(tgt.y, gl + rest_ankle_y)
		var planted = t >= tA and in_contact(s, t) and (ank.y - gl - rest_ankle_y) < lock_height
		if feet_blend:
			tgt.y = max(ank.y, gl + planted_ankle_y)
			planted = t >= tA and in_contact(s, t) and (ank.y - gl) < max(rest_ankle_y + lock_height, planted_ankle_y + float(fb["lift_m"]))
			tgt = _soft_reach(hip, kn, ank, _foot_blend(s, L, t, tgt, planted, gl))
			L["out"] = tgt
		elif planted:
			if not L["locked"]:
				L["locked"] = true; L["lock"] = Vector3(tgt.x, gl + rest_ankle_y, tgt.z)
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
func _foot_blend(s: String, L: Dictionary, t: float, clip_tgt: Vector3, planted: bool, gl: float) -> Vector3:
	var o: Vector3
	var prev: Vector3 = L["out"] if L["has_out"] else clip_tgt
	if L["has_out"] and prev.distance_to(clip_tgt) > float(fb.get("teleport_m", 0.35)):
		# (teleport) the clip jumped (a hard cut / room change between motion segments): start fresh from the clip, never ease the
		# foot over from where it was in the previous place (a 0.1 s slide / sink across the cut)
		prev = clip_tgt; L["locked"] = false; L["rel_off"] = Vector3.ZERO; L["t_rel"] = t - 1.0; L["rel_s"] = 0.1
	if planted:
		if not L["locked"]:
			L["locked"] = true; L["t_eng"] = t; L["eng_y"] = prev.y
			L["lock"] = Vector3(prev.x, gl + planted_ankle_y, prev.z)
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
		var ur = clamp((t - float(L["t_rel"])) / float(L["rel_s"]), 0.0, 1.0)
		o = clip_tgt + L["rel_off"] * (1.0 - smooth01(ur))
		o.y = max(o.y, gl + planted_ankle_y) + float(fb["release_lift_m"]) * sin(PI * ur)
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

# ---------------------------------------------------------------- anchors (for effects: a beam from the guitar, a cable to the hand)
# config "anchors": {name: {"bone": B, "offset": [x, y, z] (bone-local m)} | {"instrument_point": P} (a named empty of the instrument)}.
# Default anchors (when the bones exist): hand_l / hand_r (palm centre), head; with an instrument: strum (+ every named empty the
# config lists). Nodes: <character>/anchors/<name> (top_level Node3D, global transform = bone frame at the point), set every pose_at.
func _setup_anchors() -> void:
	var A = {}
	if bidx.has("RightHandPinky1"): A["hand_r"] = {"palm": "Right"}
	if bidx.has("LeftHandPinky1"): A["hand_l"] = {"palm": "Left"}
	if bidx.has("Head"): A["head"] = {"bone": "Head", "offset": [0, 0.08, 0]}
	if instrument != null: A["strum"] = {"instrument_point": "strum"}
	for k in cfg.get("anchors", {}).keys(): A[k] = cfg["anchors"][k]
	var root = Node3D.new(); root.name = "anchors"; add_child(root)
	for k in A.keys():
		var a: Dictionary = A[k]
		var n = Node3D.new(); n.name = k; n.top_level = true; root.add_child(n)
		anchors[k] = {"node": n, "bone": bidx.get(String(a.get("bone", "")), -1), "toward": bidx.get(String(a.get("toward", "")), -1),
			"f": float(a.get("f", 0.5)), "offset": _Json.vec3(a.get("offset", [0, 0, 0])), "point": String(a.get("instrument_point", "")),
			"layer": null, "palm": null}
		if a.has("palm"):   # palm frame: origin = palm centre (between the wrist and the knuckles), x = fingers, y = palm normal (out of
			# the palm), z = x cross y (index side of a right hand, pinky side of a left); "offset" in that frame (e.g. a plug tip in the fist)
			var sd = String(a["palm"]); var g = func(nm): return skel.get_bone_global_rest(bidx[sd + nm])
			var H: Transform3D = g.call("Hand"); var wr = H.origin
			var i1 = g.call("HandIndex1").origin; var m1 = g.call("HandMiddle1").origin; var p1 = g.call("HandPinky1").origin
			var d = (m1 - wr).normalized(); var ax = i1 - p1
			var nn = (ax.cross(d) if sd == "Right" else d.cross(ax)).normalized()
			var Fb = Basis(d, nn, d.cross(nn).normalized())   # proper rotation: z = index side (right hand) / pinky side (left hand)
			anchors[k]["bone"] = bidx[sd + "Hand"]
			anchors[k]["palm"] = Transform3D(H.basis.inverse() * Fb, H.affine_inverse() * (0.5 * wr + 0.5 * (i1 + m1 + p1) / 3.0))
		if a.has("layer"):   # {"layer": "worn_prop"}: the first layer of that type that reports a prop transform (prop_xf)
			for L in layers:
				if "prop_xf" in L and L.get_script().resource_path.get_file().get_basename() == String(a["layer"]): anchors[k]["layer"] = L; break

func _update_anchors() -> void:
	var gx = skel.global_transform
	for k in anchors.keys():
		var a: Dictionary = anchors[k]; var n: Node3D = a["node"]
		if a["layer"] != null:
			n.global_transform = a["layer"].prop_xf * Transform3D(Basis(), a["offset"]); continue
		if a["point"] != "" and instrument != null:
			n.global_transform = instrument.gpts[a["point"]].global_transform if instrument.gpts.has(a["point"]) else instrument.prop.global_transform
			continue
		if a["bone"] < 0: continue
		var B: Transform3D = gx * gp(a["bone"])
		if a["palm"] != null:
			var Pf: Transform3D = B * (a["palm"] as Transform3D)
			n.global_transform = Transform3D(Pf.basis.orthonormalized(), Pf * a["offset"]); continue
		var o: Vector3 = B * a["offset"]
		if a["toward"] >= 0: o = B.origin.lerp(gx * gp(a["toward"]).origin, a["f"]) + B.basis * a["offset"]
		n.global_transform = Transform3D(B.basis.orthonormalized(), o)

func anchor(name_: String) -> Node3D:
	return anchors[name_]["node"] if anchors.has(name_) else null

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
