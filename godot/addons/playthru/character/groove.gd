extends RefCounted
# PlaythruCharacter layer "groove": a subtle on-beat performer's groove over planted motion (a band on a stage, a JRPG battle idle):
# the pelvis dips on every beat and the head nods with it, a little later. Applied BEFORE the feet IK (pre_feet), so planted feet stay
# locked and the knees take the dip; before the instrument and the other layers, so a held guitar / a reach in a bone frame rides along.
# Config (character "layers" entry):
#   {"type": "groove", "id": "st_groove",
#    "windows": [{"window": [t0, t1], "blend_s": 0.3}],   # weight eases in from t0 and out to t1 (smoothstep; blend_in_s / blend_out_s)
#    "dip_m": 0.02,          # pelvis drop at the bottom of the dip (m, world down)
#    "nod_deg": 4.0,         # head + neck pitch forward at the bottom of the nod (split neck 40 % / head 60 %)
#    "chest_deg": 1.0,       # Spine2 pitch with the dip (the chest gives a little)
#    "sway_deg": 0.0,        # optional pelvis roll on the bar (alternates every beat)
#    "lag_beats": 0.08,      # the nod trails the dip by this much of a beat
#    "phase_beats": 0.0,     # shifts the whole groove (per performer: not everyone dips on the exact same frame)
#    "every_beats": 1,       # 1 = every beat, 2 = every other beat (half-time)
#    "sharpness": 2.0}       # shape of the dip: 1 = sine, higher = a quicker drop onto the beat and a slower rise
#    "beats": [t, ...]       # optional beat times (song s); default the character's beats() (timemap beats_used, else the clock)
# Beats: Dip bottom = on the beat (+ phase).
var C
var skel: Skeleton3D
var wins := []
var p := {}
var bt := PackedFloat64Array()
var last := {}          # {w, dip, nod} (QA)

func setup(character, block: Dictionary) -> void:
	C = character; skel = C.skel
	for w in block.get("windows", []):
		var e: Dictionary = w.duplicate(true)
		e["a"] = float(C._ref(w["window"][0])); e["b"] = float(C._ref(w["window"][1])); var bl = float(w.get("blend_s", 0.3))
		e["bi"] = float(w.get("blend_in_s", bl)); e["bo"] = float(w.get("blend_out_s", bl))
		wins.append(e)
	for k in ["dip_m", "nod_deg", "chest_deg", "sway_deg", "lag_beats", "phase_beats", "every_beats", "sharpness"]:
		p[k] = float(block.get(k, {"dip_m": 0.02, "nod_deg": 4.0, "chest_deg": 1.0, "sway_deg": 0.0, "lag_beats": 0.08,
			"phase_beats": 0.0, "every_beats": 1.0, "sharpness": 2.0}[k]))
	for b in (block["beats"] if block.has("beats") else C.beats()): bt.append(float(b))

func weight(t: float) -> float:
	var w := 0.0
	for e in wins:
		if t < e["a"] or t >= e["b"]: continue
		w = max(w, C.smooth01((t - e["a"]) / max(e["bi"], 1e-4)) * (1.0 - C.smooth01((t - (e["b"] - e["bo"])) / max(e["bo"], 1e-4))))
	return w

# fractional beat index at t (linear between beats; extrapolated at the ends)
func beat_f(t: float) -> float:
	var n = bt.size()
	if n < 2: return t * 2.0
	if t <= bt[0]: return (t - bt[0]) / (bt[1] - bt[0])
	if t >= bt[n - 1]: return (n - 1) + (t - bt[n - 1]) / (bt[n - 1] - bt[n - 2])
	var lo = 0; var hi = n - 1
	while hi - lo > 1:
		var m = (lo + hi) >> 1
		if bt[m] <= t: lo = m
		else: hi = m
	return lo + (t - bt[lo]) / (bt[hi] - bt[lo])

# 1 at the beat, 0 half way between: a dip that drops onto the beat (sharpness) and rises slower
func _dip(b: float) -> float:
	var ph = fposmod(b / p["every_beats"] - p["phase_beats"], 1.0)
	var c = 0.5 + 0.5 * cos(TAU * ph)
	return pow(c, p["sharpness"])

func _pitch(bone: String, deg: float) -> void:
	if deg == 0.0 or not C.bidx.has(bone): return
	var bi: int = C.bidx[bone]
	var G: Transform3D = C.gp(bi)
	# character-space pitch: about the character's left axis (torso frame x), forward = nod down
	var x: Vector3 = C.torso_frame().basis.x
	C.set_gbasis(bi, Basis(x, deg_to_rad(deg)) * G.basis)

func pre_feet(t: float) -> void:
	var w = weight(t)
	last = {"w": w, "dip": 0.0, "nod": 0.0}
	if w <= 0.0: return
	var b = beat_f(t)
	var d = _dip(b) * w; var n = _dip(b - p["lag_beats"] * p["every_beats"]) * w
	var hi: int = C.bidx.get(C.hips_bone, -1)
	if hi >= 0:
		# the hips bone's pose position is in the skeleton's parent space: convert a world drop into it
		var down_skel: Vector3 = (skel.global_transform.basis.inverse() * Vector3(0, -1, 0))
		var par = skel.get_bone_parent(hi)
		var to_local: Basis = (C.gp(par).basis.inverse() if par >= 0 else Basis())
		var dl: Vector3 = to_local * down_skel
		var sc: float = skel.global_transform.basis.get_scale().y
		skel.set_bone_pose_position(hi, skel.get_bone_pose_position(hi) + dl * (p["dip_m"] * d / max(sc, 1e-6)))
		if p["sway_deg"] != 0.0:
			var side = 1.0 if int(floor(b - p["phase_beats"] + 0.5)) % 2 == 0 else -1.0
			var z: Vector3 = C.torso_frame().basis.z
			C.set_gbasis(hi, Basis(z, deg_to_rad(p["sway_deg"] * side * d)) * C.gp(hi).basis)
	_pitch("Spine2", p["chest_deg"] * d)
	_pitch("Neck", p["nod_deg"] * 0.4 * n)
	_pitch("Head", p["nod_deg"] * 0.6 * n)
	last = {"w": w, "dip": d, "nod": n}

func pose(_t: float) -> void:
	pass
