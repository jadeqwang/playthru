class_name PlaythruShotCamera
extends Camera3D
# Camera driven by song time from a shot list (format playthru-shots-v1, fields in godot/README.md). Modes:
#   track              keyed per frame: t[], pos[][3], quat_xyzw[][4], fov_y_deg[] (vertical), near, far; looks down local -Z
#                      (same convention as bakeoff-pose-v1 cameras). Inline, or {"file": "...", "key": "cameras/show"} into
#                      any json (e.g. a scene file exported from another engine); `fps` (or file key "camera_fps") = key rate.
#   follow             close-up following a character bone: target, bone (Spine), view front|right|left|top, dist, fov
#   follow_head        head close-up: target, view front|q34|side|back|lside, dist, fov
#   follow_instrument  fretting-hand close-up in the instrument frame: target, view face|player|top|below|side, dist, fov
# CLI shorthand (no shot list entry needed): --cam close:<id>[:view[:dist]] | head:<id>[:view[:dist]] | fret:<id>[:view[:dist]]
# Phase 2: dolly / orbit / handheld-noise rigs keyed from the shot list.
const _Json = preload("../core/json.gd")

var shot := {}
var shot_name := ""
var characters := {}             # id -> PlaythruCharacter (follow modes)
var _track := {}

func set_shot(s: Dictionary, base_dir: String = "") -> void:
	shot = s
	if String(shot.get("mode", "track")) == "track":
		_track = shot
		if shot.has("file"):
			var doc = _Json.load_file(_Json.resolve(base_dir, String(shot["file"])))
			_track = _Json.at(doc, String(shot.get("key", "")), {})
			if not _track.has("fps"): _track["fps"] = float(_Json.at(doc, String(shot.get("fps_key", "camera_fps")), shot.get("fps", 30.0)))
	keep_aspect = Camera3D.KEEP_HEIGHT

# shot by name from a shots document, or a CLI shorthand
func select(shots_doc: Dictionary, nm: String, base_dir: String = "") -> void:
	shot_name = nm
	var parts = nm.split(":")
	if parts.size() > 1 and parts[0] in ["close", "head", "fret"]:
		var s = {"mode": {"close": "follow", "head": "follow_head", "fret": "follow_instrument"}[parts[0]], "target": parts[1]}
		if parts.size() > 2: s["view"] = parts[2]
		if parts.size() > 3: s["dist"] = float(parts[3])
		set_shot(s, base_dir); return
	var shots: Dictionary = shots_doc.get("shots", {})
	if not shots.has(nm):
		push_error("playthru: no shot '%s' (have %s)" % [nm, shots.keys()]); return
	var s: Dictionary = shots[nm]
	if not s.has("fps") and shots_doc.has("camera_fps"): s = s.duplicate(); s["fps"] = shots_doc["camera_fps"]
	set_shot(s, base_dir)

func at(t: float) -> void:
	match String(shot.get("mode", "track")):
		"track": _at_track(t)
		"follow", "follow_head", "follow_instrument": _at_follow()

func _at_track(t: float) -> void:
	var ts: Array = _track.get("t", [])
	if ts.size() < 2: return
	var n = ts.size()
	var f: float = clamp((t - float(ts[0])) * float(_track.get("fps", 30.0)), 0.0, n - 1.0001)
	var i0 = int(floor(f)); var w = f - i0
	var pos = _Json.vec3(_track["pos"][i0]).lerp(_Json.vec3(_track["pos"][i0 + 1]), w)
	var q = _Json.quat_xyzw(_track["quat_xyzw"][i0]).slerp(_Json.quat_xyzw(_track["quat_xyzw"][i0 + 1]), w)
	global_transform = Transform3D(Basis(q), pos)
	var fv: Array = _track.get("fov_y_deg", [])
	if fv.size() > i0 + 1: fov = lerp(float(fv[i0]), float(fv[i0 + 1]), w)
	near = float(_n(_track.get("near", 0.05))); far = float(_n(_track.get("far", 400.0)))

static func _n(v):
	return v[0] if v is Array else v

func _at_follow() -> void:
	var hn = String(shot.get("target", ""))
	if not characters.has(hn): return
	var H = characters[hn]
	var mode = String(shot.get("mode"))
	var view = String(shot.get("view", "front"))
	var dist = float(shot.get("dist", 1.25 if mode == "follow" else 0.6))
	var gx: Transform3D = H.skel.global_transform
	# facing: the torso frame's forward (works for clips placed in the world, where skeleton +Z need not be the facing)
	var f = gx.basis * H.torso_frame().basis.z; f.y = 0; f = f.normalized()
	var l = Vector3.UP.cross(f).normalized()
	if mode == "follow_head":
		var hc = gx * H.gp(H.bidx["Head"]).origin + Vector3.UP * 0.07
		var hd = {"front": f, "q34": (f - l).normalized(), "side": -l, "back": -f, "lside": l}
		var hp = hc + ((hd.get(view, f) as Vector3) + Vector3.UP * 0.12).normalized() * dist
		global_transform = Transform3D(Basis.looking_at(hc - hp, Vector3.UP), hp)
		fov = float(shot.get("fov", 30.0)); near = 0.02; far = 400.0
		return
	if mode == "follow_instrument" and H.instrument != null:
		var I = H.instrument
		var gb: Basis = I.prop.global_transform.basis.orthonormalized()
		var side = I.fretting + "Hand"
		var hcen = gx * H.gp(H.bidx[side]).origin
		hcen = hcen.lerp(I.prop.global_transform * Vector3(I.fret_cam_x(), 0.0, 0.03), 0.6)
		var X = gb.x; var Y = gb.y; var Z = gb.z
		var fd = {"face": Z * 1.0 - X * 0.15 + Y * 0.1, "player": Y * 0.9 + Z * 0.45 - X * 0.25, "top": Y * 1.0 + Z * 0.2,
			"below": -Y * 0.9 + Z * 0.5 - X * 0.15, "side": X * 1.0 + Z * 0.5 + Y * 0.15}
		var hp = hcen + (fd.get(view, fd["face"]) as Vector3).normalized() * dist
		global_transform = Transform3D(Basis.looking_at(hcen - hp, Vector3.UP if view != "top" else X), hp)
		fov = float(shot.get("fov", 30.0)); near = 0.02; far = 400.0
		return
	var c = gx * H.gp(H.bidx[String(shot.get("bone", "Spine"))]).origin
	var dirs = {"front": f * 1.0 - l * 0.35, "right": -l * 1.0 + f * 0.35, "left": l * 1.0 + f * 0.45, "top": f * 0.6 + Vector3.UP * 0.8 - l * 0.2}
	var d: Vector3 = dirs.get(view, dirs["front"])
	var pos = c + d.normalized() * dist + Vector3.UP * 0.12
	global_transform = Transform3D(Basis.looking_at(c - pos + Vector3.UP * 0.02, Vector3.UP), pos)
	fov = float(shot.get("fov", 38.0)); near = 0.05; far = 400.0

# Close-up modes must run AFTER the characters are posed (they follow bones); tracks are independent.
func follows() -> bool:
	return String(shot.get("mode", "track")) != "track"
