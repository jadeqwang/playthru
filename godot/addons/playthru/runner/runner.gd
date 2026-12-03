class_name PlaythruRunner
extends Node3D
# Generic shot runner: builds a scene from a run config (format playthru-run-v1) + command line, and plays it deterministically
# in song time (one frame per _process, Movie Maker friendly). Make it the main scene (runner/runner.tscn) of a Godot project.
#   godot --path P [--headless] [--write-movie out/f.png --fixed-fps 30] -- --run run.json [--cam NAME] [--from T --to T]
#     [--fps 30] [--preroll 0.2] [--dump pose.json --surf_every 4 --dump_sync signal|direct] [--shots t1,t2 --shot_dir D]
#     [--config LABEL] [--<option flag> <value> ...]     option flags select per-config "options" overrides (see README)
# Relative paths on the command line resolve against the working directory ($PWD), else res://.
# Run config fields: godot/README.md. The set / look are separate: "set_scene" instances any PackedScene (the project's world;
# look presets live in addons/playthru/look/).
const _Json = preload("../core/json.gd")
const _Cli = preload("../core/cli.gd")
const _Clock = preload("../core/music_clock.gd")
const _Character = preload("../character/character.gd")
const _Camera = preload("../camera/shot_camera.gd")
const _Dumper = preload("../dump/pose_dumper.gd")

var A := {}
var run := {}
var run_dir := ""
var clock
var cam
var characters := {}
var dumper = null
var shots: Array = []
var shot_dir := ""
var shot_pending := ""
var quitting := false
@export var autostart := true    # false: the owner calls build() (tests, editor tools)
var inject := {}                 # config path (as written in the run config) -> PlaythruCharacter inject dict (procedural content)

static func cli_path(p: String) -> String:
	if p == "" or p.is_absolute_path() or p.begins_with("res://") or p.begins_with("user://"): return p
	var pwd = OS.get_environment("PWD")
	return pwd.path_join(p).simplify_path() if pwd != "" else "res://" + p

func _ready() -> void:
	if not autostart: return
	A = _Cli.parse()
	var rp = cli_path(String(A.get("run", "res://run.json")))
	var r = _Json.load_file(rp)
	if not (r is Dictionary):
		push_error("playthru runner: no run config " + rp); get_tree().quit(1); return
	build(r, rp.get_base_dir(), A)

func build(r: Dictionary, base_dir: String, cli_args: Dictionary) -> void:
	A = cli_args; run = _Json.apply_options(r, A); run_dir = base_dir
	clock = _Clock.new(); clock.name = "MusicClock"; clock.auto_advance = false
	var cc: Dictionary = run.get("clock", {}).duplicate()
	for k in ["from", "to", "fps", "preroll"]:
		if A.has(k): cc[k] = float(A[k])
	clock.configure(cc)
	add_child(clock)
	if run.has("set_scene"):
		var ps = load(_Json.resolve(run_dir, String(run["set_scene"])))
		if ps is PackedScene: add_child(ps.instantiate())
	cam = _Camera.new(); cam.name = "ShotCamera"; add_child(cam); cam.current = true
	for cp in run.get("characters", []):
		var H = _Character.new()
		add_child(H)
		H.clock = clock
		H.load_config(_Json.resolve(run_dir, String(cp)), A, inject.get(String(cp), {}))
		H.physics_t0 = clock.start_time()
		characters[H.id] = H
	cam.characters = characters
	var shots_doc = {}
	if run.has("shots"): shots_doc = _Json.load_file(_Json.resolve(run_dir, String(run["shots"])))
	cam.select(shots_doc if shots_doc is Dictionary else {}, String(A.get("cam", run.get("default_shot", "main"))),
		_Json.resolve(run_dir, String(run.get("shots", "x"))).get_base_dir())
	if A.has("dump"):
		dumper = make_dumper(characters.values(), {"config": String(A.get("config", run.get("dump", {}).get("config", "godot"))),
			"surf_every": int(A.get("surf_every", run.get("dump", {}).get("surf_every", 3))), "direct": String(A.get("dump_sync", "signal")) == "direct",
			"ground_y": float(run.get("ground_y", 0.0)), "cuts": run.get("cuts", [])})
		dumper.add_camera(cam.shot_name.replace(":", "_"), cam)
	shots = _Cli.floats(A, "shots")
	shot_dir = cli_path(String(A.get("shot_dir", "out/shots")))
	if not shots.is_empty(): DirAccess.make_dir_recursive_absolute(_Json.globalize(shot_dir))
	apply(clock.start_time())

# A dumper wired to these characters and their instruments (also usable without the runner).
static func make_dumper(chars: Array, o: Dictionary = {}):
	var d = _Dumper.new()
	d.config = String(o.get("config", "godot")); d.surf_every = int(o.get("surf_every", 3)); d.direct = bool(o.get("direct", false))
	d.ground_y = float(o.get("ground_y", 0.0)); d.cuts = o.get("cuts", [])
	for H in chars:
		var opts = {"height_m": H.height_m, "mesh_root": H.model, "surface_exclude": H.cfg.get("surface_exclude", []), "visible_node": H}
		var I = H.instrument
		if I != null and I.fret != null:
			opts["extra"] = {"fret": I.fret.dump_extra()}
			opts["series"] = {"fret": I.fret.sample_world}
		for L in H.layers:   # layers may add QA series (e.g. reach: target vs achieved palm)
			if L.has_method("dump_series"):
				if not opts.has("series"): opts["series"] = {}
				var ds: Dictionary = L.dump_series()
				for k in ds.keys(): opts["series"][k] = ds[k]
		d.add_character(H.id, H.skel, opts)
		if I != null: d.add_prop("%s_%s" % [I.kind, H.id], I.prop, I.dump_options())
	return d

func apply(t: float) -> void:
	if not cam.follows(): cam.at(t)
	for H in characters.values(): H.pose_at(t)
	if cam.follows(): cam.at(t)

func _process(_dt: float) -> void:
	if clock == null: return
	if shot_pending != "":
		# the frame posed in the previous _process has been drawn now: save it
		get_viewport().get_texture().get_image().save_png(shot_pending); print("[playthru shot] ", shot_pending); shot_pending = ""
	if quitting:
		# one extra frame so the dumper records the last sample from its skeleton_updated signal (post-IK pose)
		if dumper: dumper.finish(cli_path(String(A["dump"])))
		get_tree().quit(); return
	var t: float = clock.time_at(clock.frame)
	apply(t)
	if dumper: dumper.sample(t)
	for st in shots:
		if abs(t - st) < 0.5 / clock.fps:
			shot_pending = _Json.globalize(shot_dir).path_join("%s_%s.png" % [cam.shot_name.replace(":", "_"), String.num(st, 2)])
	if not shots.is_empty() and t > shots.max() + 0.5 / clock.fps and shot_pending == "": get_tree().quit()
	clock.step()
	if clock.done:
		if dumper: quitting = true
		else: get_tree().quit()
