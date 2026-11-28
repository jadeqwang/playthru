extends RefCounted
# LEGACY (Phase 1 lift, not maintained): "natural" guitar layer, a port of an older engine's natural-guitar module.
# Replaces PlaythruInstrument.guitar_and_hands when the instrument config has "legacy_layer": "natural" (+ a "natural" block).
# What it does: relaxed upper-arm search (grid over flex / abduction, cost function) that rests the strumming forearm on the
# body's upper edge, tilt search for the upper-body gap, strap spring + thigh bump precomputed on a 120 Hz grid over SIM,
# 8-slot strum pattern with accents / ghosts / jitter on the beat grid, fretting timeline with finger lift and value noise.
# Why legacy: hand-written cost search, springs and noise (Principle 1: Phase 2 replaces these with SkeletonModifier3D /
# TwoBoneIK3D palm targets, Jolt for the strap / thigh contact, a strum driver from the beat map). It is data-driven
# (the former per-character constants are the "natural" block, see godot/README.md) and parses, but has only run in its
# original project, not in the addon smoke test (it needs a real skinned character).
# All maths in SKELETON space. I = PlaythruInstrument, C = PlaythruCharacter.
var I                            # the instrument
var C                            # its character
const DEG = PI / 180.0
var BT := 0.5                    # beat period (s): natural.beat_period_s, else the music clock's grid
var B0 := 0.0                    # song time of beat 0: natural.beat_offset_s
var SIM := Vector2(0.0, 5.0)     # strap spring precompute window (song s): natural.sim_range, else the clip range
var EXCLUDE := []
const DEFAULT_PATTERN = [["a", "g", "1", "1", "g", "1", "1", "1"], ["a", "g", "1", "1", "g", "1", "1", "1"], ["a", "g", "1", "1", "g", "1", "1", "1"], ["a", "1", "1", "g", "1", "1", "a", "1"]]
const DEFAULT_P = {"flex": 14.0, "abd": 33.0, "elbowA": 95.0, "gap": 0.05, "wflex": -6.0, "amp": 0.09, "wshare": 1.0, "hingeMix": 0.5, "clav": 4.0, "up": 24.0, "fw": 28.0, "tiltMax": 18.0, "seed": 3}
var PATTERN = DEFAULT_PATTERN
var strap_spring := {"w0_hz": 2.2, "z": 0.32, "wr_hz": 1.6, "zr": 0.4, "wb_hz": 2.8, "zb": 0.45}

func _configure(n: Dictionary) -> void:
	P = DEFAULT_P.duplicate()
	for k in n.get("params", {}).keys(): P[k] = n["params"][k]
	PATTERN = n.get("pattern", DEFAULT_PATTERN)
	if n.has("beat_period_s"):
		BT = float(n["beat_period_s"]); B0 = float(n.get("beat_offset_s", 0.0))
	elif C.clock != null and C.clock.beat_period_s > 0.0:
		BT = C.clock.beat_period_s; B0 = C.clock.beat_offset_s
	var sr = n.get("sim_range", [C.song_t0, C.song_t0 + C.song.length])
	SIM = Vector2(float(C._ref(sr[0])), float(C._ref(sr[1])))
	EXCLUDE = C.cfg.get("surface_exclude", [])
	for k in n.get("strap_spring", {}).keys(): strap_spring[k] = float(n["strap_spring"][k])

func _excluded(nm: String) -> bool:
	for p in EXCLUDE:
		if nm.begins_with(String(p)): return true
	return false

var P = {}
var pts_torso = []
var pts_thigh = []
var E3 = Vector3.ZERO            # relaxed elbow (torso frame)
var strum3 = {}
var s2h = Transform3D()          # skeleton -> character node
var strap3 = {}
var log_line = ""

# ---------------------------------------------------------------- small helpers
static func smooth01(x: float) -> float:
	x = clamp(x, 0.0, 1.0); return x * x * (3.0 - 2.0 * x)
static func hsh(i: float) -> float:
	var s = sin(i * 127.1 + 311.7) * 43758.5453; return s - floor(s)
static func vnoise(t: float, f: float, seed: float) -> float:
	var x = t * f + seed * 17.3; var i = floor(x); var u = x - i; var k = u * u * (3.0 - 2.0 * u)
	return (hsh(i + seed * 101.0) * (1.0 - k) + hsh(i + 1.0 + seed * 101.0) * k) * 2.0 - 1.0
func beat_at(t: float) -> float:
	return (t - B0) / BT
func _wp(n: String) -> Vector3:
	return C.gp(C.bidx[n]).origin

# ---------------------------------------------------------------- setup
func setup(instrument, ncfg: Dictionary) -> void:
	I = instrument; C = I.C; _configure(ncfg)
	s2h = C.global_transform.affine_inverse() * C.skel.global_transform
	var B: Dictionary = I.GS["body"]
	var t0: float = max(C.present_from, C.tA - 0.4)
	var poses = []
	for k in 12: poses.append(t0 + (C.active_range.y - t0) * k / 11.0)
	_sample_pts()
	# arm_posture measuring frame (y = Hips->Neck, x = shoulders) in the torso frame
	var ax = [Vector3.ZERO, Vector3.ZERO, Vector3.ZERO]; var Ss = []
	for tt in poses:
		C.eval_anim(tt)
		var Ti: Transform3D = C.torso_frame().affine_inverse()
		Ss.append(Ti * _wp("RightArm"))
		var yN = (Ti.basis * (_wp("Neck") - _wp("Hips"))).normalized()
		var xS = Ti.basis * (_wp("LeftArm") - _wp("RightArm"))
		xS = (xS - yN * xS.dot(yN)).normalized()
		ax[0] += xS; ax[1] += yN; ax[2] += xS.cross(yN)
	var Rap = Basis(ax[0].normalized(), ax[1].normalized(), ax[2].normalized())
	var S = Vector3.ZERO
	for v in Ss: S += v
	S /= float(Ss.size())
	var l1: float = I.arm_len["Right"].x
	var v2pos: Vector3 = I.g_pos
	I.GP = I.GP.duplicate()
	var o0 = Vector3(float(I.GP["cx"]), float(I.GP["cy"]), 0.0)
	I.GP["up"] = P["up"]; I.GP["fw"] = P["fw"]; I.g_rot = I.guitar_basis()
	var tilt0: float = I.GP["tilt"]; var tilt_log = []
	var tl = tilt0
	while tl <= P["tiltMax"]:
		I.GP["tilt"] = tl; I.g_rot = I.guitar_basis()
		var sz0 = _static_z(o0, poses)
		var upg = _upper_gap(o0, sz0, poses)
		tilt_log.append("%d:%.1f" % [int(tl), upg * 100.0])
		if upg <= 0.015: break
		tl += 2.0
	var gRT: Basis = I.g_rot.transposed()
	var sz = _static_z(o0, poses)
	var pick = {}
	for pass_i in 2:
		pick = {}
		var fl = -10.0
		while fl <= 45.0:
			var ab = 0.0
			while ab <= 55.0:
				var u = (Rap * Vector3(-tan(ab * DEG), -1.0, tan(fl * DEG)).normalized()).normalized()
				var E = S + u * l1
				var dy = 0.0; var El = Vector3.ZERO
				for it in 4:
					El = gRT * (E - Vector3(o0.x, o0.y + dy, sz))
					var d = El.y - (_edge_y(B, El.x) + float(P["gap"]))
					dy += d / I.g_rot.y.y
				El = gRT * (E - Vector3(o0.x, o0.y + dy, sz))
				var zlo: float = B["z0"]; var zhi: float = float(B["z1"]) + 0.03
				var zv = (zlo - El.z) if El.z < zlo else ((El.z - zhi) if El.z > zhi else 0.0)
				var xv = max(0.0, max((float(B["cx"]) - float(B["a"]) * 0.85) - El.x, El.x - (float(B["cx"]) + float(B["a"]) * 0.25)))
				var st = _best_strum(El)
				var elev = acos(min(1.0, -(E - S).normalized().y)) / DEG
				var Wt = Transform3D(I.g_rot, Vector3(o0.x, o0.y + dy, sz)) * (st["W"] as Vector3)
				var elA = (-(E - S)).angle_to(Wt - E) / DEG
				var dep = max(0.0, I.forearm_depth(El, st["W"], Transform3D(), 0.03))
				var cost = pow(dep * 200.0, 2) + pow((fl - P["flex"]) / 12.0, 2) + pow((ab - P["abd"]) / 12.0, 2) + pow((elA - P["elbowA"]) / 12.0, 2) \
					+ pow(zv * 100.0, 2) + pow(xv * 100.0, 2) + pow(float(st["e"]) * 100.0, 2) + pow(max(0.0, abs(dy) - 0.10) * 100.0, 2)
				if pick.is_empty() or cost < pick["cost"]:
					pick = {"fl": fl, "ab": ab, "elev": elev, "elA": elA, "dy": dy, "E": E, "El": El, "st": st, "cost": cost, "zv": zv, "xv": xv, "dep": dep}
				ab += 2.5
			fl += 2.5
		o0 = Vector3(o0.x, o0.y + pick["dy"], 0.0); I.GP["cy"] = o0.y; sz = _static_z(o0, poses)
	I.g_pos = Vector3(o0.x, o0.y, sz); E3 = pick["E"]
	strum3 = _best_strum(gRT * (E3 - I.g_pos))
	log_line = "[playthru legacy natural %s] natural guitar: relaxed upper arm flex %.1f abd %.1f (elev %.1f, elbow %.0f), elbow on the edge (forearm depth %.1f cm, slab miss %.1f cm, x miss %.1f cm), guitar %.3f,%.3f,%.3f -> %.3f,%.3f,%.3f (torso-only clearance, tilt %d: %s), strum point x %.3f y %.3f (forearm miss %.1f cm)" % [
		C.id, pick["fl"], pick["ab"], pick["elev"], pick["elA"], pick["dep"] * 100.0, pick["zv"] * 100.0, pick["xv"] * 100.0,
		v2pos.x, v2pos.y, v2pos.z, I.g_pos.x, I.g_pos.y, I.g_pos.z, int(I.GP["tilt"]), " ".join(tilt_log), strum3["x"], strum3["y"], float(strum3["e"]) * 100.0]
	print(log_line)
	_sim_strap()

func _sample_pts() -> void:
	# vertex samples by dominant bone (torso: static belly clearance; thighs: dynamic bump), LCG seed 91, per mesh
	var seed = 91
	var TL = ["Hips", "Spine", "Spine1", "Spine2"]; var UL = ["LeftUpLeg", "RightUpLeg"]
	for mi in C.model.find_children("*", "MeshInstance3D", true, false):
		if mi.skin == null or _excluded(String(mi.name)): continue
		var skin: Skin = mi.skin; var skel: Skeleton3D = C.skel
		var binds = []
		for b in skin.get_bind_count():
			var bi = skin.get_bind_bone(b)
			if bi < 0: bi = skel.find_bone(skin.get_bind_name(b))
			binds.append([bi, skin.get_bind_pose(b)])
		var ct = []; var cu = []
		for sidx in mi.mesh.get_surface_count():
			var arr: Array = mi.mesh.surface_get_arrays(sidx)
			var V: PackedVector3Array = arr[Mesh.ARRAY_VERTEX]
			var BI = arr[Mesh.ARRAY_BONES]; var BW = arr[Mesh.ARRAY_WEIGHTS]
			var nb: int = BI.size() / V.size()
			for v in V.size():
				var best = 0; var bw = -1.0
				for k in nb:
					if BW[v * nb + k] > bw: bw = BW[v * nb + k]; best = BI[v * nb + k]
				var bs = []; var ws = []
				var nm = skel.get_bone_name(binds[best][0])
				if not (nm in TL or nm in UL): continue
				for k in nb:
					if BW[v * nb + k] > 0.0: bs.append(binds[BI[v * nb + k]]); ws.append(BW[v * nb + k])
				(ct if nm in TL else cu).append([V[v], bs, ws])
		for j in min(2500, ct.size()):
			seed = (seed * 1664525 + 1013904223) & 0xFFFFFFFF
			pts_torso.append(ct[int(floor(seed / 4294967296.0 * ct.size()))])
		for j in min(1500, cu.size()):
			seed = (seed * 1664525 + 1013904223) & 0xFFFFFFFF
			pts_thigh.append(cu[int(floor(seed / 4294967296.0 * cu.size()))])
	print("[playthru legacy natural %s] natural guitar: %d torso / %d thigh samples" % [C.id, pts_torso.size(), pts_thigh.size()])

func _need_z(pts: Array, o0: Vector3) -> float:
	var B: Dictionary = I.GS["body"]; var kz: float = I.g_rot.z.z; var gRT: Basis = I.g_rot.transposed()
	var Ti: Transform3D = C.torso_frame().affine_inverse(); var zs = []
	for p in C.skin_points(pts):
		var l = gRT * (Ti * p - o0)
		var ex = (l.x - float(B["cx"])) / float(B["a"]); var ey = l.y / float(B["b"])
		if ex * ex + ey * ey > 1.0: continue
		zs.append((l.z - (float(B["z0"]) - 0.010)) / kz)
	zs.sort()
	return zs[zs.size() - 3] if zs.size() > 3 else -1.0

func _static_z(o0: Vector3, poses: Array) -> float:
	var z = -1.0
	for tt in poses:
		C.eval_anim(tt); z = max(z, _need_z(pts_torso, o0))
	return z

func _upper_gap(o0: Vector3, sz: float, poses: Array) -> float:
	var B: Dictionary = I.GS["body"]; var gRT: Basis = I.g_rot.transposed(); var g = []
	for tt in poses:
		C.eval_anim(tt)
		var Ti: Transform3D = C.torso_frame().affine_inverse(); var best = 1.0
		for p in C.skin_points(pts_torso):
			var l = gRT * (Ti * p - Vector3(o0.x, o0.y, sz))
			if l.y < 0.02 or pow((l.x - float(B["cx"])) / float(B["a"]), 2) + pow(l.y / float(B["b"]), 2) > 1.0: continue
			best = min(best, float(B["z0"]) - l.z)
		g.append(best)
	g.sort()
	return g[int(g.size() / 2)]

static func _edge_y(B: Dictionary, x: float) -> float:
	var xe = clamp(x, float(B["cx"]) - float(B["a"]) * 0.97, float(B["cx"]) + float(B["a"]) * 0.97)
	return float(B["b"]) * sqrt(1.0 - pow((xe - float(B["cx"])) / float(B["a"]), 2))

func _best_strum(El: Vector3) -> Dictionary:
	var Z: Dictionary = I.GS["strum_zone"]; var l2: float = I.arm_len["Right"].y; var best = {}
	var mid = (float(Z["x0"]) + float(Z["x1"])) / 2.0
	var x = float(Z["x0"]) - 0.04
	while x <= float(Z["x1"]) + 0.0001:
		var y = -0.05
		while y <= 0.06:
			var W: Vector3 = _hand_offsets(Vector3(x, y, float(I.GS["strings_z"])), El)["wrist"]
			var e = abs(W.distance_to(El) - l2); var err = e + 0.15 * abs(y) + 0.05 * abs(x - mid)
			if best.is_empty() or err < best["err"]: best = {"x": x, "y": y, "err": err, "e": e, "d": W.distance_to(El), "W": W}
			y += 0.005
		x += 0.005
	return best

func _hand_offsets(pick: Vector3, El: Vector3) -> Dictionary:
	# hand frame (guitar frame) for a pick at `pick`, forearm from elbow El: fingers follow the forearm bent wflex toward the strings
	var wf = float(P["wflex"]) * DEG; var fa = (pick - El).normalized()
	var k = fa.cross(Vector3(0, 0, -1)); var d = fa.rotated(k.normalized(), wf) if k.length() > 1e-4 else fa
	var n = Vector3(0, 0, -1); n = (n - d * n.dot(d)).normalized()
	var palm = pick - n * 0.045 - d * 0.035
	var c: Vector3 = I.hand_rest["Right"]["cF"]; var a = d.cross(n)
	return {"d": d, "n": n, "palm": palm, "wrist": palm - d * c.x - n * c.y - a * c.z}

# ---------------------------------------------------------------- strap spring (120 Hz grid, character parent frame)
func _frame_h(t: float) -> Transform3D:
	return Transform3D(C.transform.basis, C.model.transform.basis * (C.loop_v * min(t - C.tA, 0.0))) * s2h

func _sim_strap() -> void:
	var R = 120.0; var T0: float = SIM.x; var T1: float = SIM.y; var n = int(round((T1 - T0) * R)) + 1; var dt = 1.0 / R
	var w0 = TAU * strap_spring["w0_hz"]; var z: float = strap_spring["z"]; var wr = TAU * strap_spring["wr_hz"]; var zr: float = strap_spring["zr"]; var wb = TAU * strap_spring["wb_hz"]; var zb: float = strap_spring["zb"]
	var nb = int(ceil(n / 4.0)) + 1; var bump_need = PackedFloat64Array(); bump_need.resize(nb)
	var o0 = Vector3(I.g_pos.x, I.g_pos.y, 0.0)
	for j in nb:
		C.eval_anim(min(T1, T0 + j * 4 * dt)); bump_need[j] = max(0.0, _need_z(pts_thigh, o0) - I.g_pos.z)
	var lag = Vector3.ZERO; var v = Vector3.ZERO; var ang = 0.0; var av = 0.0; var pv = null; var b = 0.0; var bv = 0.0
	var out = PackedFloat64Array(); out.resize(n * 5); var prevX = null
	for i in n:
		var t = T0 + i * dt
		C.eval_anim(t)
		var W: Transform3D = _frame_h(t) * (C.torso_frame() * Transform3D(I.g_rot, I.g_pos))
		var want = W.origin
		if i == 0: lag = want
		var acc = (lag - want) * (-w0 * w0) - v * (2.0 * z * w0); v += acc * dt; lag += v * dt
		var X = W.basis.x.normalized()
		var vel = (want - prevX).dot(X) / dt if prevX != null else 0.0
		var la = 0.0 if pv == null else (vel - pv) / dt
		pv = vel; prevX = want
		var aacc = -wr * wr * ang - 2.0 * zr * wr * av - la * 0.35; av += aacc * dt; ang += av * dt
		var fj = i / 4.0; var j0 = min(int(floor(fj)), nb - 2)
		var need = min(0.035, bump_need[j0] + (bump_need[j0 + 1] - bump_need[j0]) * (fj - j0))
		bv += (-wb * wb * b - 2.0 * zb * wb * bv) * dt; b += bv * dt
		if b < need: bv = max(bv, (need - b) / dt * 0.5); b = need
		var lc = (lag - want).limit_length(0.028)
		out[i * 5] = lc.x; out[i * 5 + 1] = lc.y; out[i * 5 + 2] = lc.z; out[i * 5 + 3] = clamp(ang, -4.0 * DEG, 4.0 * DEG); out[i * 5 + 4] = b
	strap3 = {"out": out, "T0": T0, "R": R, "n": n, "Bi": (C.transform.basis * s2h.basis).inverse()}
	var mx = 0.0
	for j in nb: mx = max(mx, bump_need[j])
	print("[playthru legacy natural %s] natural guitar: thigh bump need max %.1f cm" % [C.id, mx * 100.0])

func _strap_at(t: float) -> Dictionary:
	var S = strap3; var o: PackedFloat64Array = S["out"]
	var f = clamp((t - S["T0"]) * S["R"], 0.0, S["n"] - 1.001); var i = int(floor(f)); var w = f - i
	var g = func(k): return o[i * 5 + k] * (1.0 - w) + o[(i + 1) * 5 + k] * w
	return {"lag": (S["Bi"] as Basis) * Vector3(g.call(0), g.call(1), g.call(2)), "ang": g.call(3), "bump": g.call(4)}

# ---------------------------------------------------------------- strum pattern
func _slot_info(s: int) -> Dictionary:
	var bar = int(floor(s / 8.0)); var k = posmod(s, 8); var pat: Array = PATTERN[posmod(bar, PATTERN.size())]; var c: String = pat[k]
	var seed = float(P["seed"]); var j = hsh(s * 3.1 + seed)
	var down = k % 2 == 0
	var amp = (1.15 if c == "a" else (0.72 if c == "g" else (0.95 if down else 0.7))) * (0.9 + 0.2 * j)
	return {"down": down, "ghost": c == "g", "accent": c == "a", "amp": amp, "jit": (hsh(s * 7.7 + seed) - 0.5) * 0.018}

func _ext(m: int) -> float:
	var A: float = P["amp"]; var In = _slot_info(m)
	return -A * 0.95 * In["amp"] if In["down"] else A * (0.85 if In["ghost"] else 0.75) * In["amp"]

func strum_path(t: float) -> Dictionary:
	var p = beat_at(t) * 2.0
	var s0 = int(floor(p + 0.5))
	var I = _slot_info(s0)
	var ya = _ext(s0 - 1); var yb = _ext(s0)
	var u = clamp(p - (s0 - 0.5) - I["jit"] * 2.0 / BT, 0.0, 1.0)
	var sh = (0.5 - 0.5 * cos(PI * pow(u, 1.15))) if I["down"] else (0.5 - 0.5 * cos(PI * u))
	var y = ya + (yb - ya) * sh
	var lift = (0.016 * sin(PI * u) + 0.004) if I["ghost"] else 0.0
	if not I["down"] and not I["ghost"]: lift += 0.009 * smooth01((u - 0.45) / 0.4)
	return {"y": y, "lift": lift, "down": I["down"], "accent": I["accent"], "ghost": I["ghost"], "s": s0, "u": u}

# ---------------------------------------------------------------- fretting timeline
func _chord_idx(b: int) -> int:
	var nc: int = I.CHORDS.size()
	var bar = int(floor(b / 4.0)); var half = posmod(bar, 4) == 3 and (b - bar * 4) >= 2
	return posmod(bar + (1 if half else 0), nc)

func _fret_state(t: float) -> Dictionary:
	var seed = float(P["seed"])
	var cur = int(floor(beat_at(t))); var prev = null
	for k in range(cur - 6, cur + 7):
		if k > 0 and _chord_idx(k) != _chord_idx(k - 1):
			if B0 + BT * k <= t + 0.2: prev = k
	var kNew: int = prev if prev != null else cur
	var Tc = B0 + BT * kNew
	var c1: Dictionary = I.CHORDS[_chord_idx(kNew)]; var c0: Dictionary = I.CHORDS[_chord_idx(kNew - 1)]
	var lead = 0.17 + 0.03 * hsh(kNew + seed)
	var mv = smooth01((t - (Tc - lead + 0.03)) / (lead - 0.06))
	var dx = lerp(float(c0["dx"]), float(c1["dx"]), mv)
	var lift = 0.009 * sin(PI * mv) * (1.0 if abs(float(c1["dx"]) - float(c0["dx"])) > 0.01 else 0.4)
	var curl = []
	for f in 4:
		var off = Tc - lead + 0.012 * f; var on = Tc - 0.055 + 0.016 * f
		var up = smooth01((t - off) / 0.05) * (1.0 - smooth01((t - on) / 0.05)); var sw = smooth01((t - (off + on) / 2.0) / 0.04)
		var row = []
		for j in 3:
			var v0 = float(c0["curl"][f][j])
			row.append((v0 + (float(c1["curl"][f][j]) - v0) * sw) * (1.0 - 0.45 * up) + 3.0 * vnoise(t, 1.3, seed + 5 + f))
		curl.append(row)
	var thumb: Vector2 = (c0["thumb"] as Vector2).lerp(c1["thumb"], mv)
	var drift = 0.003 * vnoise(t, 0.7, seed) + 0.0015 * vnoise(t, 2.1, seed + 1)
	var roll = 2.5 * DEG * vnoise(t, 0.5, seed + 2)
	return {"dx": dx + drift, "lift": lift, "curl": curl, "thumb": thumb, "roll": roll}

# ---------------------------------------------------------------- per pose (replaces PlaythruInstrument.guitar_and_hands)
func pose(t: float) -> void:
	var skel: Skeleton3D = C.skel
	var T0: Transform3D = C.torso_frame()
	var sp = strum_path(t); var spLead = strum_path(t + 0.04)
	# 5. clavicle relaxed down, answering the strokes; tiny spine twist on accents
	var cl: int = C.bidx.get("RightShoulder", -1)
	if cl >= 0:
		var a = (float(P["clav"]) + 0.5 * (strum_path(t - 0.05)["y"] / float(P["amp"]))) * DEG
		C.set_gbasis(cl, Basis(T0.basis.z.normalized(), a) * C.gp(cl).basis)
	var s2: int = C.bidx.get("Spine2", -1)
	if s2 >= 0 and sp["accent"]:
		var a2 = 1.2 * DEG * sin(PI * sp["u"])
		C.set_gbasis(s2, Basis(T0.basis.y.normalized(), -a2) * C.gp(s2).basis)
	var T: Transform3D = C.torso_frame()
	# 4. guitar on the strap spring (+ roll about a point up the neck, + thigh bump about the upper edge)
	var st = _strap_at(t); var want = T * Transform3D(I.g_rot, I.g_pos)
	var wz = want.basis.z.normalized(); var lc: Vector3 = st["lag"]; lc -= wz * min(lc.dot(wz), 0.0)
	var piv = want * Vector3(0.25, 0.12, 0.0)
	var Rz = Basis(wz, st["ang"])
	var M = Transform3D(Rz, piv - Rz * piv) * want
	M.origin += lc
	var B: Dictionary = I.GS["body"]
	if st["bump"] > 0.0:
		var pv = M * Vector3(0.0, B["b"], B["z0"]); var ax = M.basis.x.normalized()
		var ang = min(st["bump"] * 0.7 / (1.6 * float(B["b"])), 8.0 * DEG)
		var Rb = Basis(ax, -ang)
		M = Transform3D(Rb, pv - Rb * pv) * M
		M.origin += T.basis.z.normalized() * (st["bump"] * 0.3)
	var gx = skel.global_transform
	I.prop.global_transform = gx * M
	var G = M
	var Xg = G.basis.x.normalized(); var Yg = G.basis.y.normalized(); var Zg = G.basis.z.normalized()
	var up = T.basis.y; var fwd = T.basis.z; var left = T.basis.x; var N: Dictionary = I.GS["neck"]
	# 3. fretting hand
	var fs = _fret_state(t)
	var gnx: float = I.gpts["grip_neck"].position.x if I.gpts.has("grip_neck") else 0.4
	var nk = G * Vector3(gnx + fs["dx"], 0.0, float(N["zc"]) + fs["lift"])
	var dL = (Yg * 0.55 + Zg * 0.80 - Xg * 0.10).normalized()
	var nL = Yg * 0.80 - Zg * 0.60
	dL = dL.rotated(Xg, fs["roll"]); nL = nL.rotated(Xg, fs["roll"])
	var palmL = nk - (nL - dL * nL.dot(dL)).normalized() * (float(N["r"]) + 0.018) - dL * 0.012
	var SL = _wp("LeftArm")
	var poleL = SL - up * 0.45 - fwd * 0.08 + left * 0.12
	I.set_hand("Left", _reach_l(palmL, dL, nL, poleL, G), 0.5)
	I.pose_fingers("Left", fs["curl"], fs["thumb"])
	# 1+2. strumming hand: IK once to the neutral stroke point (elbow E0), swing the forearm about E0 (upper arm still), whip the hand
	var S3 = strum3; var Eg = Transform3D(I.g_rot, I.g_pos).affine_inverse() * E3
	var drift = 0.006 * vnoise(t, 0.4, float(P["seed"]) + 9); var sz = float(I.GS["strings_z"]) + 0.004
	var ho0 = _hand_offsets(Vector3(S3["x"] + drift, S3["y"], sz), Eg)
	var leadG = Vector3(S3["x"] + drift, S3["y"] + float(P["wshare"]) * spLead["y"], sz + spLead["lift"])
	var hoL = _hand_offsets(leadG, Eg)
	var W0: Vector3 = G * (ho0["wrist"] as Vector3); var poleR: Vector3 = G * Eg
	var pushR = Yg * 0.02 + Zg * 0.02; var E0 = Vector3.ZERO
	for kp in 8:
		E0 = I.arm_ik("Right", W0, poleR)
		if I.forearm_depth(E0, W0, G, 0.03) <= 0.0: break
		poleR += pushR; I.ik_report["pushes"] += 1
	var WL: Vector3 = G * (hoL["wrist"] as Vector3); var v0 = W0 - E0; var vL = WL - E0
	var hm: float = P["hingeMix"]
	var fx = (_wp("RightArm") - E0).cross(v0).normalized()
	if fx.dot(Zg) < 0.0: fx = -fx
	var HX = (Zg * (1.0 - hm) + fx * hm).normalized()
	var p0 = v0 - HX * v0.dot(HX); var pL = vL - HX * vL.dot(HX)
	var th = atan2(p0.cross(pL).dot(HX), p0.dot(pL)) * (1.0 + 0.6 * hm)
	var Wt = E0 + v0.rotated(HX, th) + Zg * (vL.dot(Zg) - v0.dot(Zg))
	var dR = (G.basis * (hoL["d"] as Vector3)).normalized(); var nR = (G.basis * (hoL["n"] as Vector3)).normalized()
	var pickW = G * Vector3(S3["x"] + drift, S3["y"] + sp["y"], sz + sp["lift"])
	var off = pickW - Wt; var pEst = Wt + (G * leadG - WL)
	var r = off.length(); var kx = off.cross(Yg).normalized()
	var alpha = clamp((pickW - pEst).dot(Yg) / max(r, 0.05), -0.8, 0.8)
	dR = dR.rotated(kx, alpha); nR = nR.rotated(kx, alpha)
	var curlR = [[46, 60, 32], [56, 68, 40], [62, 72, 44], [66, 74, 44]]; var thR = Vector2(26, 30)
	var ov = I.override_for("Right", t, T)
	var hw: float = ov[0]
	if hw > 0.0:
		var tg: Dictionary = ov[1]
		var Wh: Vector3 = I.wrist_for("Right", tg["palm"], tg["d"], tg["n"])
		Wt = Wt.lerp(Wh, hw); poleR = E0.lerp(tg["pole"], hw)
		var qd = _q_of_basis(dR, nR).slerp(_q_of_basis(tg["d"], tg["n"]), hw)
		dR = qd * Vector3(1, 0, 0); nR = qd * Vector3(0, 1, 0)
		for f in 4:
			for j in 3: curlR[f][j] = lerp(float(curlR[f][j]), float(tg["curl"]), hw)
	else:
		poleR = E0
	I.arm_ik("Right", Wt, poleR)
	I.set_hand("Right", I.palm_basis("Right", dR, nR), 0.5)
	for f in 4: curlR[f][0] = float(curlR[f][0]) + (3.0 if sp["down"] else -2.0)
	I.pose_fingers("Right", curlR, thR)
	I.strap(gx, T)

static func _q_of_basis(d: Vector3, n: Vector3) -> Quaternion:
	var dn = d.normalized(); var nn = (n - d * n.dot(d)).normalized()
	return Quaternion(Basis(dn, nn, dn.cross(nn)).orthonormalized())

func _reach_l(pc: Vector3, d: Vector3, n: Vector3, pole: Vector3, G: Transform3D) -> Basis:
	# fretting reach: elbow pushed until the forearm clears the guitar, wrist limiter 30 deg (v2: 55)
	var push = -G.basis.z.normalized() * 0.06 - G.basis.y.normalized() * 0.04
	for it in 4:
		var W: Vector3 = I.wrist_for("Left", pc, d, n); var E = Vector3.ZERO
		for k in 6:
			E = I.arm_ik("Left", W, pole)
			if I.forearm_depth(E, W, G, 0.035) <= 0.0: break
			pole += push; I.ik_report["pushes"] += 1
		var fa = (W - E).normalized(); var ang = fa.angle_to(d.normalized()) / DEG
		if ang <= 30.0: break
		var ax = d.cross(fa).normalized(); var rot = (ang - 30.0 + 2.0) * DEG
		d = d.rotated(ax, rot); n = n.rotated(ax, rot)
	return I.palm_basis("Left", d, n)
