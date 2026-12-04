class_name PlaythruDrawnFootsteps
extends RefCounted
## Dance COLOURS the world: every foot that lands ON A BEAT leaves a coloured-pencil footprint in the completion field
## (a "g" front from the foot that spreads for one beat). Walking off the beat, or outside the dance window, does nothing.
## Stateless and deterministic: the prints are worked out once, up front, from each character's contact windows
## (PlaythruCharacter contacts) and its clip's hips path (song_hips, no posing), so stills, render parts and full runs agree.
##
##   var F = PlaythruDrawnFootsteps.new()
##   F.setup(completion, characters, {"from": 92.5, "to": 94.2, "beats": [...song s...], "tol": 0.09, "radius": 1.2,
##           "beat_s": 0.411, "target": 0.5, "tints": {"char_a": Color(...), "char_b": "rainbow"}})
##   (then just C.update(t) as usual: the prints are ordinary events)
## Options: "target" g value of a print (0.5 = FUNCTION); "radius" m; spread time = one beat ("beat_s"); "tints" per character
## id (Color, or "rainbow" = cycles hue per print); "ground_y" (m, else the character's ground + ground track); "beat_prints": true = a dancer
## bouncing in place also prints: on every beat in the window it leaves one smaller print ("radius_beat") if a foot is
## planted; "char_from": {id: t} = a character only prints from t (e.g. a dancer that only locks onto the beat later).
## A print sits under the hips (x, z) at the plant time: the print radius (~1 m) dwarfs the foot offset.

const SIDES := ["Left", "Right"]
var C = null
var cfg := {}
var beats := PackedFloat64Array()
var prints: Array = []       # [{t, id, side, pos, beat, kind}] for QA / the page
var _n := 0

func setup(completion, characters: Array, config: Dictionary) -> void:
	C = completion; cfg = config
	beats = PackedFloat64Array()
	for b in cfg.get("beats", []): beats.append(float(b))
	for S in characters:
		if S == null or not is_instance_valid(S) or S.skel == null: continue
		_char(S)
	prints.sort_custom(func(a, b): return a["t"] < b["t"])

func _near_beat(t: float) -> float:
	var best := 1e9; var bt := -1.0
	for b in beats:
		var d := absf(b - t)
		if d < best: best = d; bt = b
	return bt if best <= float(cfg.get("tol", 0.09)) else -1.0

func _tint(id: String) -> Color:
	var T = cfg.get("tints", {}).get(id, Color(0, 0, 0))
	if T is String and T == "rainbow": return Color.from_hsv(fmod(_n * 0.13, 1.0), 0.85, 1.0)
	if T is Array: return Color(T[0], T[1], T[2])
	return T if T is Color else Color(0, 0, 0)

static func _shown(S, t: float) -> bool:
	if t < float(S.present_from): return false
	for hw in S.cfg.get("hidden", []):
		if t >= float(hw[0]) and t <= float(hw[1]): return false
	return true

func _pos(S, t: float) -> Vector3:
	var h: Vector3 = S.skel.global_transform * S.song_hips(t)
	var gy: float = float(cfg["ground_y"]) if cfg.has("ground_y") else S.gnd("Left", t)
	return Vector3(h.x, gy + float(cfg.get("ground_snap", 0.0)), h.z)

func _emit(S, t: float, side: String, bt: float, r: float, kind: String) -> void:
	var p := _pos(S, t)
	C.add({"t0": t, "pos": p, "radius": r, "speed": r / maxf(float(cfg.get("beat_s", 0.411)), 1e-3), "target": float(cfg.get("target", 0.5)),
		"chan": "g", "tint": _tint(str(S.id)), "tag": "%s:%s" % [kind, S.id]})
	prints.append({"t": snappedf(t, 0.001), "id": str(S.id), "side": side, "pos": [snappedf(p.x, 0.01), snappedf(p.y, 0.01), snappedf(p.z, 0.01)],
		"beat": bt, "kind": kind})
	_n += 1

func _char(S) -> void:
	var t0 := maxf(float(cfg.get("from", -1e9)), float(cfg.get("char_from", {}).get(str(S.id), -1e9)))
	var t1 := float(cfg.get("to", 1e9))
	var Cn = S.cfg.get("contacts", S.tm.get("contacts", {}))
	var starts := []   # plant times
	for side in SIDES:
		for c in Cn.get("left" if side == "Left" else "right", []):
			var ts := float(c[0])
			if ts < t0 or ts > t1 or not _shown(S, ts): continue
			var bt := _near_beat(ts)
			if bt < 0.0: continue
			starts.append(ts); _emit(S, ts, side, bt, float(cfg.get("radius", 1.2)), "step")
	if bool(cfg.get("beat_prints", false)):
		for b in beats:
			if b < t0 or b > t1 or not _shown(S, b): continue
			var fresh := false
			for ts in starts:
				if absf(ts - b) < 0.12: fresh = true   # a step on this beat already printed
			if fresh: continue
			if S.in_contact("Left", b) or S.in_contact("Right", b): _emit(S, b, "", b, float(cfg.get("radius_beat", 0.8)), "beat")
