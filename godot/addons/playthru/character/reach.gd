extends RefCounted
# PlaythruCharacter layer "reach": one hand reaches a point (hand on an object: a hand resting on the instrument body, a plug pushed
# into a socket, a hand on a hat brim), on top of whatever posed the arm before it (the clip, the instrument). Config
# (character "layers" entry):
#   {"type": "reach", "hand": "Right", "windows": [{
#      "window": [t0, t1], "blend_s": 0.15,            # weight eases in from t0 and out to t1 (smoothstep); blend_in_s / blend_out_s
#                                                       # override each side (0 = cut: hand a window over to the next one, which is
#                                                       # applied on top: windows apply in start order, each on the result of the last)
#      "target": {"space": "world" | "instrument" | "bone" | "track" | "skin",
#                 "point": [x, y, z],                   # palm centre (world m / instrument-local / bone-local / skin: model rest space)
#                 "bone": "Head",                       # space bone
#                 "weights": {"LeftUpLeg": 0.8, "Hips": 0.2},   # space skin: the point (and d / n) ride the skinned surface like a
#                                                       # vertex with these skin weights (linear blend of the bones' skin transforms):
#                                                       # a hand in a trouser pocket, on a thigh, on a hip, following the body
#                 "track": {"t0", "rate", "p": [[x, y, z], ...]}, "offset": [x, y, z]   # space track: a world path (e.g. a dumped hand)
#                          optional "d" / "n": [[x, y, z], ...] per sample (world): the hand frame follows a moving object (track_frame)
#                 "d": [x, y, z], "n": [x, y, z]},      # optional hand frame in the same space: d = fingers, n = palm normal (out of
#                                                       # the palm); without them the hand keeps the incoming (clip) orientation
#      "press": {"t": th, "dir": [x, y, z], "depth_m": 0.03, "dur_s": 0.12},   # optional: the palm comes in along dir and reaches the
#                                                       # point at th (a plug pushed home), world / target-space direction
#      "pole": [x, y, z], "pole_space": "torso" | "instrument",   # elbow pole (torso frame: x left, y up, z forward, from the shoulder)
#      "curl": 20 | [[j1, j2, j3] x 4], "thumb": [flex, opposition],   # optional finger pose (rest-relative degrees)
#      "max_wrist_deg": 60,
#      "lean_deg": 20}]}                                 # optional: when the point is out of the arm's reach, the upper body (Spine,
#                                                       # Spine1, Spine2) leans toward it first, up to lean_deg (pre_pose: before the
#                                                       # instrument, so a carried instrument leans with the body)
# Hard-shots rules this follows: the hand drives (the object does not move to the hand), the palm sits ON the contact point (palm
# centre = between the wrist and the knuckles, so `point` is the skin contact pushed out by ~2 cm), the wrist stays in range (the
# hand turns toward the forearm when it would bend past max_wrist_deg; the elbow comes from the pole).
var C
var skel: Skeleton3D
var hand := "Right"
var wins := []
var hr := {}            # palm frame data from the rest pose: Fl (palm frame in hand-bone space), cF (palm centre in the palm frame), fingers
var arm_len := Vector2.ZERO
var last := {}          # last applied: {w, palm, wrist_deg} (QA / anchors)

func setup(character, block: Dictionary) -> void:
	C = character; skel = C.skel
	hand = String(block.get("hand", "Right")).trim_suffix("Hand")
	for w in block.get("windows", []):
		var e: Dictionary = w.duplicate(true)
		e["a"] = float(C._ref(w["window"][0])); e["b"] = float(C._ref(w["window"][1])); e["bl"] = float(w.get("blend_s", 0.15))
		e["bi"] = float(w.get("blend_in_s", e["bl"])); e["bo"] = float(w.get("blend_out_s", e["bl"]))
		wins.append(e)
	wins.sort_custom(func(x, y): return x["a"] < y["a"])
	_hand_rest()
	arm_len = Vector2(skel.get_bone_rest(C.bidx[hand + "ForeArm"]).origin.length(), skel.get_bone_rest(C.bidx[hand + "Hand"]).origin.length())

func window() -> Array:
	var a = 1e9; var b = -1e9
	for w in wins: a = min(a, w["a"]); b = max(b, w["b"])
	return [a, b]

func _weight(w: Dictionary, t: float) -> float:
	if t < float(w["a"]) or t >= float(w["b"]): return 0.0
	return C.smooth01((t - float(w["a"])) / max(float(w["bi"]), 1e-4)) * (1.0 - C.smooth01((t - (float(w["b"]) - float(w["bo"]))) / max(float(w["bo"]), 1e-4)))

func active(t: float) -> Array:
	var best = [0.0, null]
	for w in wins:
		var k = _weight(w, t)
		if k > best[0]: best = [k, w]
	return best

func _hand_rest() -> void:
	var b = C.bidx
	var g = func(n): return skel.get_bone_global_rest(b[hand + n])
	var H: Transform3D = g.call("Hand")
	var wr = H.origin; var i1 = g.call("HandIndex1").origin; var m1 = g.call("HandMiddle1").origin; var p1 = g.call("HandPinky1").origin
	var d = (m1 - wr).normalized(); var a = (i1 - p1)
	var n = (a.cross(d) if hand == "Right" else d.cross(a)).normalized()
	a = (n.cross(d) if hand == "Left" else d.cross(n)).normalized()
	var F = Basis(d, n, a)
	hr = {"Fl": H.basis.inverse() * F, "cF": F.transposed() * (0.5 * wr + 0.5 * (i1 + m1 + p1) / 3.0 - wr)}
	var kw = d.cross(n).normalized(); var fingers = {}
	for f in ["Index", "Middle", "Ring", "Pinky", "Thumb"]:
		var axes = []
		for j in [1, 2, 3]:
			var bi = b.get(hand + "Hand" + f + str(j), -1)
			if bi < 0: continue
			var PB: Basis = skel.get_bone_global_rest(skel.get_bone_parent(bi)).basis
			var k = kw
			if f == "Thumb" and b.has(hand + "HandThumb3") and b.has(hand + "HandThumb1"):
				k = (g.call("HandThumb3").origin - g.call("HandThumb1").origin).normalized().cross(n).normalized()
			axes.append([bi, (PB.inverse() * k).normalized(), skel.get_bone_rest(bi).basis.get_rotation_quaternion(), (PB.inverse() * d).normalized()])
		fingers[f] = axes
	hr["fingers"] = fingers

# palm frame (d, n, a) of hand basis Hb (skeleton space)
func palm_frame(Hb: Basis) -> Basis:
	return Hb * (hr["Fl"] as Basis)

func palm_centre(Hb: Basis, wrist: Vector3) -> Vector3:
	return wrist + palm_frame(Hb) * (hr["cF"] as Vector3)

# ---- target in skeleton space: [palm, d, n] (d / n null = keep the clip hand's frame)
func _target(w: Dictionary, t: float) -> Array:
	var tg: Dictionary = w.get("target", {})
	var sp = String(tg.get("space", "world"))
	var gi = skel.global_transform.affine_inverse()
	var X = Transform3D()     # target space -> skeleton space
	var p = _vec(tg.get("point", [0, 0, 0]))
	match sp:
		"world": X = gi
		"instrument":
			if C.instrument == null: return []
			X = gi * C.instrument.prop.global_transform
		"bone": X = C.gp(C.bidx[String(tg["bone"])])
		"skin":
			var ws: Dictionary = tg.get("weights", {})
			var o = Vector3.ZERO; var bx = Vector3.ZERO; var by = Vector3.ZERO; var bz = Vector3.ZERO; var tot = 0.0
			for bn in ws.keys():
				if not C.bidx.has(bn): continue
				var bi: int = C.bidx[bn]; var k = float(ws[bn])
				var K: Transform3D = C.gp(bi) * skel.get_bone_global_rest(bi).affine_inverse()
				o += K.origin * k; bx += K.basis.x * k; by += K.basis.y * k; bz += K.basis.z * k; tot += k
			if tot <= 0.0: return []
			X = Transform3D(Basis(bx / tot, by / tot, bz / tot), o / tot)
		"track":
			var tr: Dictionary = tg["track"]; var P: Array = tr["p"]
			var f = clamp((t - float(tr["t0"])) * float(tr["rate"]), 0.0, P.size() - 1.001); var i = int(f)
			p = _vec(P[i]).lerp(_vec(P[min(i + 1, P.size() - 1)]), f - i) + _vec(tg.get("offset", [0, 0, 0]))
			X = gi
			if tr.has("d") and tr.has("n"):   # (track_frame) per-sample hand frame (world): a hand on a moving object (a carried tripod's leg)
				var Dd: Array = tr["d"]; var Nn: Array = tr["n"]; var j2 = min(i + 1, P.size() - 1)
				return _press(w, t, gi, sp, X * p, (gi.basis * _vec(Dd[i]).lerp(_vec(Dd[j2]), f - i)).normalized(), (gi.basis * _vec(Nn[i]).lerp(_vec(Nn[j2]), f - i)).normalized())
	var palm = X * p
	var d = null; var n = null
	if tg.has("d") and tg.has("n"): d = (X.basis * _vec(tg["d"])).normalized(); n = (X.basis * _vec(tg["n"])).normalized()
	return _press(w, t, gi, sp, palm, d, n, X)

func _press(w: Dictionary, t: float, gi: Transform3D, sp: String, palm: Vector3, d, n, X := Transform3D()) -> Array:
	if w.has("press"):
		var pr: Dictionary = w["press"]
		var dir = (X.basis * _vec(pr.get("dir", [0, 0, 1]))).normalized() if sp != "track" else (gi.basis * _vec(pr.get("dir", [0, 0, 1]))).normalized()
		var th = float(C._ref(pr["t"])); var dur = float(pr.get("dur_s", 0.12))
		palm -= dir * float(pr.get("depth_m", 0.03)) * (1.0 - C.smooth01((t - (th - dur)) / dur))
	return [palm, d, n]

static func _vec(a) -> Vector3:
	return Vector3(float(a[0]), float(a[1]), float(a[2]))

# before the instrument: lean the upper body toward out-of-reach points
func pre_pose(t: float) -> void:
	for w in wins:
		if not w.has("lean_deg"): continue
		var wt = _weight(w, t)
		if wt <= 0.0: continue
		var T = _target(w, t)
		if T.is_empty(): continue
		var b = C.bidx
		var S: Vector3 = C.gp(b[hand + "Arm"]).origin
		var piv: Vector3 = C.gp(b["Spine"]).origin
		var reach_m = 0.97 * (arm_len.x + arm_len.y) + (hr["cF"] as Vector3).length()
		var need = S.distance_to(T[0]) - reach_m
		if need <= 0.0: continue
		var to = T[0] - piv; var arm = S - piv
		var ax = arm.cross(to)
		if ax.length() < 1e-5: continue
		ax = ax.normalized()
		var ang = min(need / max(arm.length(), 0.1) * 1.15, deg_to_rad(float(w["lean_deg"]))) * wt
		for bn in ["Spine", "Spine1", "Spine2"]:
			if not b.has(bn): continue
			C.set_gbasis(b[bn], Basis(ax, ang / 3.0) * C.gp(b[bn]).basis)

func pose(t: float) -> void:
	last = {"w": 0.0}
	for w in wins:
		var wt = _weight(w, t)
		if wt > 0.0: _apply(w, wt, t)

func _apply(w: Dictionary, wt: float, t: float) -> void:
	var b = C.bidx
	var ia: int = b[hand + "Arm"]; var ifa: int = b[hand + "ForeArm"]; var ih: int = b[hand + "Hand"]
	var save = {}
	for bi in [ia, ifa, ih]: save[bi] = skel.get_bone_pose_rotation(bi)
	for f in hr["fingers"].values():
		for e in f: save[e[0]] = skel.get_bone_pose_rotation(e[0])
	var T = _target(w, t)
	if T.is_empty(): return
	var palm: Vector3 = T[0]
	var Hb0: Basis = C.gp(ih).basis
	var d: Vector3; var n: Vector3
	if T[1] != null: d = T[1]; n = T[2]
	else:
		var F0 = palm_frame(Hb0); d = F0.x; n = F0.y
	# pole
	var Tf = C.torso_frame(); var S = C.gp(ia).origin
	var pl = _vec(w.get("pole", [-0.3, -0.35, -0.12] if hand == "Right" else [0.3, -0.35, -0.12]))
	var pole = S + Tf.basis * pl
	if String(w.get("pole_space", "torso")) == "instrument" and C.instrument != null:
		pole = skel.global_transform.affine_inverse() * C.instrument.prop.global_transform * pl
	var max_wrist = float(w.get("max_wrist_deg", 60.0)); var wrist_deg = 0.0
	for it in 4:
		var Wp = palm - _basis(d, n) * (hr["cF"] as Vector3)
		var E = _arm_ik(ia, ifa, ih, Wp, pole)
		var fa = (Wp - E).normalized()
		wrist_deg = rad_to_deg(fa.angle_to(d))
		if wrist_deg <= max_wrist: break
		var ax = d.cross(fa).normalized()
		var rot = deg_to_rad(wrist_deg - max_wrist + 2.0)
		d = d.rotated(ax, rot); n = n.rotated(ax, rot)
	_set_hand(ifa, ih, _basis(d, n) * (hr["Fl"] as Basis).inverse(), 0.5)
	if w.has("curl"): _fingers(w["curl"], _Json_vec2(w.get("thumb", [20, 10])))
	if wt < 1.0:
		for bi in save.keys(): skel.set_bone_pose_rotation(bi, (save[bi] as Quaternion).slerp(skel.get_bone_pose_rotation(bi), wt))
	last = {"w": wt, "palm": skel.global_transform * palm, "wrist_deg": wrist_deg}

# dump QA series "reach_<Hand>": [target palm centre, achieved palm centre (world), (weight, wrist deg, 0)] per dumped frame
# (inactive: target = achieved, weight 0)
func dump_series() -> Dictionary:
	return {"reach_" + hand: _series_row}

func _series_row() -> PackedVector3Array:
	var ih: int = C.bidx[hand + "Hand"]; var H: Transform3D = C.gp(ih)
	var got: Vector3 = skel.global_transform * palm_centre(H.basis, H.origin)
	var w = float(last.get("w", 0.0))
	return PackedVector3Array([last["palm"] if w > 0.0 else got, got, Vector3(w, float(last.get("wrist_deg", 0.0)), 0.0)])

static func _Json_vec2(a) -> Vector2:
	return Vector2(float(a[0]), float(a[1]))

func _basis(d: Vector3, n: Vector3) -> Basis:
	d = d.normalized(); n = (n - d * n.dot(d)).normalized()
	var a = n.cross(d) if hand == "Left" else d.cross(n)
	return Basis(d, n, a)

# analytic two-bone IK (the instrument's): upper arm swung + twisted so the bend plane holds the pole, forearm aimed at W
func _arm_ik(ia: int, ifa: int, ih: int, W: Vector3, pole: Vector3) -> Vector3:
	var A = C.gp(ia); var S = A.origin; var E0 = C.gp(ifa).origin; var W0 = C.gp(ih).origin
	var l1 = arm_len.x; var l2 = arm_len.y
	var dv = W - S; var dl = dv.length()
	var dlc = clamp(dl, abs(l1 - l2) + 0.01, (l1 + l2) * 0.995)
	var u = dv / max(dl, 1e-6); W = S + u * dlc
	var ca = (l1 * l1 + dlc * dlc - l2 * l2) / (2.0 * l1 * dlc)
	var pv = pole - S; pv = pv - u * pv.dot(u)
	if pv.length() < 1e-4: pv = Vector3.DOWN - u * Vector3.DOWN.dot(u)
	pv = pv.normalized()
	var E = S + u * (ca * l1) + pv * sqrt(max(l1 * l1 - (ca * l1) * (ca * l1), 0.0))
	var du = (E0 - S).normalized(); var dn = (E - S).normalized()
	var R1 = Basis(Quaternion(du, dn))
	var Bu = R1 * A.basis
	var bn0 = (E0 - S).cross(W0 - E0); var bn = (E - S).cross(W - E)
	if bn0.length() > 1e-5 and bn.length() > 1e-5:
		var b0 = R1 * bn0; b0 = (b0 - dn * b0.dot(dn)).normalized(); var b1 = (bn - dn * bn.dot(dn)).normalized()
		Bu = Basis(dn, atan2(b0.cross(b1).dot(dn), b0.dot(b1))) * Bu
	C.set_gbasis(ia, Bu)
	var F = C.gp(ifa)
	var fdir = (F.basis * skel.get_bone_pose_position(ih)).normalized()
	C.set_gbasis(ifa, Basis(Quaternion(fdir, (W - E).normalized())) * F.basis)
	return E

func _set_hand(ifa: int, ih: int, Hb: Basis, twist_share: float) -> void:
	var F = C.gp(ifa)
	var fd = (F.basis * skel.get_bone_pose_position(ih)).normalized()
	var Hc = F.basis * Basis(skel.get_bone_pose_rotation(ih))
	var q = Quaternion((Hb * Hc.inverse()).orthonormalized())
	var tw = wrapf(2.0 * atan2(Vector3(q.x, q.y, q.z).dot(fd), q.w), -PI, PI)
	C.set_gbasis(ifa, Basis(fd, tw * twist_share) * F.basis)
	C.set_gbasis(ih, Hb)

func _fingers(curl, thumb: Vector2) -> void:
	var Fd: Dictionary = hr["fingers"]
	var names = ["Index", "Middle", "Ring", "Pinky"]
	for fi in 4:
		var ax: Array = Fd[names[fi]]
		for j in ax.size():
			var e: Array = ax[j]
			var deg = float(curl) if not (curl is Array) else float(curl[fi][j])
			skel.set_bone_pose_rotation(e[0], Quaternion(e[1], deg_to_rad(deg)) * (e[2] as Quaternion))
	var th: Array = Fd["Thumb"]
	for j in th.size():
		var e: Array = th[j]
		var q = Quaternion(e[1], deg_to_rad(thumb.x * (1.0 if j > 0 else 0.5)))
		if j == 0: q = Quaternion(e[3], deg_to_rad(thumb.y * (1.0 if hand == "Right" else -1.0))) * q
		skel.set_bone_pose_rotation(e[0], q * (e[2] as Quaternion))
