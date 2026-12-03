class_name PlaythruHandProp
extends RefCounted
# Hand-held props (a pencil, a stick, a torch ...): each prop rides its hand's GRIP FRAME and the grip fingers close on it.
# Hard-shots rules this layer follows: the hand drives and the object is supported by the grip (it never floats beside the hand or
# passes through the fingers); contact is solved and measured on the SKINNED mesh (finger / palm vertices), not on bone capsules.
#
# Character config: a "layers" entry (playthru-character-v1; put it after any layer that moves the hands):
#   {"type": "hand_prop", "model": "props.glb",                      prop glb (default for every prop; a prop may give its own "model")
#    "soft_m": 0.002,                           allowed soft contact (skin pressed into the prop), metres
#    "props": [{
#       "id": "pencil_R", "node": "pencil_blue", glb node holding the prop mesh
#       "hand": "Right",
#       "axis": [0, 1, 0],                      prop-local unit axis through the fist, pointing to the "cap" end
#       "up":   [1, 0, 0],                      prop-local direction turned to face the palm (a hex flat, a label ...)
#       "grip_at_m": 0.12,                      distance along the axis from the prop origin to the fist centre
#       "radius_m": 0.0054,                     prop radius where the hand closes
#       "windows": [{"t": [t0, t1],             song-time windows the prop is in this hand (outside: hidden); per window grip spec:
#           "cap_side": "thumb"|"pinky",        which side of the fist the "cap" end leaves (ice-pick grip = cap on the thumb side)
#           "tilt_deg": 25,                     axis tilt from the palm's across direction toward the wrist (cap end), degrees
#           "roll_deg": 0,                      extra roll of the prop about its own axis
#           "depth": 0.9}],                     channel position along the palm (0 = wrist, 1 = middle-finger knuckle)
#       "curl_ratio": [1.0, 1.0, 0.8],          relative closing speed per finger joint (proximal .. distal) in the contact solve
#       "thumb": [35, 45]                       thumb (flex, opposition) deg before its own contact solve
#       "thumb_mode": "wrap"|"along",           wrap = over the fist (default); along = drummer grip: thumb along the prop toward its
#       "thumb_gap_m": 0.003                    far end, pad on its side (searched), distal segment within thumb_gap_m of the surface
#    }]}
# Per pose (after the clip, feet, instrument): prop global = skeleton * Hand pose * grip_local; grip fingers = solved local
# rotations (rest-relative, about the palm curl axes). Window switches blend over `blend_s` (grip frame slerp, finger curls lerp).
# QA (qa_frame): finger / palm penetration into the prop, contact count, wrap angle round the axis, wrist flexion / deviation,
# prop speed + whether the far end ("tip") leads the motion.
const _Skin = preload("../core/skinning.gd")
const _Gltf = preload("../core/gltf.gd")
const FINGERS = ["Index", "Middle", "Ring", "Pinky"]

var C                            # PlaythruCharacter
var skel: Skeleton3D
var props: Array = []            # per prop: dict (see _setup_prop)
var soft := 0.002
var report := {}

func setup(character, cfg: Dictionary, base_dir: String = "") -> void:
	C = character; skel = C.skel
	if base_dir == "": base_dir = C.cfg_dir
	soft = float(cfg.get("soft_m", 0.002))
	var models = {}
	for pc in cfg.get("props", []):
		var mp = String(pc.get("model", cfg.get("model", "")))
		if not (mp.is_absolute_path() or mp.begins_with("res://")): mp = base_dir.path_join(mp).simplify_path()
		if not models.has(mp): models[mp] = _Gltf.load_scene(mp)
		_setup_prop(pc, models[mp])
	print("[playthru hand props %s] %s" % [C.id, ", ".join(props.map(func(p): return "%s in %s (%d windows)" % [p["id"], p["hand"], p["windows"].size()]))])

func _bone(n: String) -> int:
	return skel.find_bone(n)

func _v3(a, d := Vector3.ZERO) -> Vector3:
	return Vector3(float(a[0]), float(a[1]), float(a[2])) if a is Array else d

# ---------------------------------------------------------------- setup: palm frame, grip frame, finger contact solve
func _setup_prop(pc: Dictionary, scene: Node3D) -> void:
	var s = String(pc.get("hand", "Right"))
	var src: Node3D = scene.find_child(String(pc["node"]), true, false)
	assert(src != null, "playthru hand prop: no node " + String(pc["node"]))
	var holder = Node3D.new(); holder.name = "hand_prop_" + String(pc.get("id", pc["node"]))
	var mesh_node: Node3D = src.duplicate(); mesh_node.transform = Transform3D.IDENTITY
	holder.add_child(mesh_node)
	C.add_child(holder); holder.top_level = true; holder.visible = false
	var P = {"id": String(pc.get("id", pc["node"])), "hand": s, "node": holder, "cfg": pc,
		"axis": _v3(pc.get("axis"), Vector3.UP).normalized(), "up": _v3(pc.get("up"), Vector3.RIGHT).normalized(),
		"grip_at": float(pc.get("grip_at_m", 0.1)), "r": float(pc.get("radius_m", 0.005)), "windows": [], "last": null}
	var wins = pc.get("windows", [{"t": [-1e9, 1e9]}])
	# rest hand data (hand-bone-local): palm frame + skinned finger / palm samples
	var saved = _save_pose()
	skel.reset_bone_poses()
	var hd = _hand_data(s)
	P["hd"] = hd
	for w in wins:
		var W = {"t": Vector2(float(C._ref(w["t"][0])), float(C._ref(w["t"][1]))), "spec": w}
		var g = _grip_local(P, hd, w)
		W["grip"] = g
		W["curl"] = _solve_curl(P, hd, g, pc)
		P["windows"].append(W)
	_restore_pose(saved)
	P["blend_s"] = float(pc.get("blend_s", 0.12))
	props.append(P)

func _save_pose() -> Array:
	var out = []
	for b in skel.get_bone_count(): out.append([skel.get_bone_pose_position(b), skel.get_bone_pose_rotation(b), skel.get_bone_pose_scale(b)])
	return out

func _restore_pose(p: Array) -> void:
	for b in p.size():
		skel.set_bone_pose_position(b, p[b][0]); skel.set_bone_pose_rotation(b, p[b][1]); skel.set_bone_pose_scale(b, p[b][2])

func _hand_data(s: String) -> Dictionary:
	# palm frame in hand-bone-local coordinates: d = wrist -> middle knuckle, n = palm normal (palm side), t = toward the thumb side
	var ih = _bone(s + "Hand")
	var H: Transform3D = skel.get_bone_global_rest(ih); var Hi = H.affine_inverse()
	var w = Vector3.ZERO
	var i1 = Hi * skel.get_bone_global_rest(_bone(s + "HandIndex1")).origin
	var m1 = Hi * skel.get_bone_global_rest(_bone(s + "HandMiddle1")).origin
	var p1 = Hi * skel.get_bone_global_rest(_bone(s + "HandPinky1")).origin
	var th1 = Hi * skel.get_bone_global_rest(_bone(s + "HandThumb1")).origin
	var d = (m1 - w).normalized(); var t = (i1 - p1); t = (t - d * t.dot(d)).normalized()
	var n = (t.cross(d) if s == "Right" else d.cross(t)).normalized()   # palm side (same convention as the instrument hands)
	if n.dot(th1 - (i1 + p1) * 0.5) < 0.0: print("[playthru hand props] note: %s thumb base lies on the back-of-hand side" % s)
	var L = (m1 - w).length()
	# skinned samples (rest), hand-local
	var bones = [s + "Hand"]
	var fs = {}
	for f in FINGERS + ["Thumb"]:
		var names = []
		for j in [1, 2, 3]:
			if _bone(s + "Hand" + f + str(j)) >= 0: names.append(s + "Hand" + f + str(j))
		fs[f] = names
	var excl = C.cfg.get("surface_exclude", [])
	var palm = _Skin.sample_by_bones(skel, C.model, bones, 1500, 11, excl)
	var fsamp = {}
	for f in fs.keys():
		var per = []
		for j in fs[f].size():
			per.append(_Skin.sample_by_bones(skel, C.model, [fs[f][j]], 400, 13 + j, excl))
		fsamp[f] = per
	# curl axes like the instrument hand (rotation about d x n bends a finger toward +n)
	var kw = d.cross(n).normalized()
	var axes = {}
	for f in fs.keys():
		var ax = []
		for nm in fs[f]:
			var b = _bone(nm); var PB: Basis = skel.get_bone_global_rest(skel.get_bone_parent(b)).basis
			var k = (H.basis * kw)
			if f == "Thumb":
				var t3 = skel.get_bone_global_rest(_bone(s + "HandThumb3")).origin; var t1 = skel.get_bone_global_rest(_bone(s + "HandThumb1")).origin
				k = (t3 - t1).normalized().cross(H.basis * n).normalized()
			ax.append([b, (PB.inverse() * k).normalized(), skel.get_bone_rest(b).basis.get_rotation_quaternion(), (PB.inverse() * (H.basis * d)).normalized()])
		axes[f] = ax
	return {"ih": ih, "d": d, "n": n, "t": t, "L": L, "palm": palm, "fsamp": fsamp, "axes": axes, "fnames": fs}

func _grip_local(P: Dictionary, hd: Dictionary, w: Dictionary) -> Transform3D:
	# grip frame (hand-local). The channel axis direction comes from the window spec (tilt / cap side); its position is FITTED into
	# the hollow of the hand closed to a fist template: the point (along the palm d, off the palm n) where the prop cylinder has at
	# most `soft` of skin pressed into it and the most skin within 5 mm (= the palm and the curled fingers wrap it).
	var d: Vector3 = hd["d"]; var n: Vector3 = hd["n"]; var t: Vector3 = hd["t"]; var L: float = hd["L"]; var r: float = P["r"]
	var tilt = deg_to_rad(float(w.get("tilt_deg", 20.0)))
	var cap_dir = t * cos(tilt) - d * sin(tilt)
	if String(w.get("cap_side", "thumb")) == "pinky": cap_dir = -t * cos(tilt) - d * sin(tilt)
	cap_dir = cap_dir.normalized()
	var fist = P["cfg"].get("fist", [55.0, 75.0, 45.0])
	for f in FINGERS: _set_curl(hd, f, fist)
	var Hi = skel.get_bone_global_rest(hd["ih"]).affine_inverse()
	var pts = PackedVector3Array()
	var palm_pts = PackedVector3Array()
	for p in _Skin.skin(skel, hd["palm"]): pts.append(Hi * p); palm_pts.append(Hi * p)
	for f in FINGERS:
		for sg in hd["fsamp"][f]:
			for p in _Skin.skin(skel, sg): pts.append(Hi * p)
	var sub = PackedVector3Array()
	for i in range(0, pts.size(), max(1, pts.size() / 1500)): sub.append(pts[i])
	var best = null; var bs = -1
	var fit = func(c: Vector3) -> int:
		var cp = _cyl_pen(sub, c, cap_dir, r, 0.9 * L)
		if cp[0] > soft: return -1
		var score = 0
		for q in sub:
			var v = q - c; var sv = v.dot(cap_dir)
			if abs(sv) > 0.9 * L: continue
			if (v - cap_dir * sv).length() - r < 0.005: score += 1
		var ps = _cyl_pen(palm_pts, c, cap_dir, r, 0.9 * L)[1]     # a fist grip lies against the palm, not in the fingertips
		if ps < 5: return -1
		return score + 2 * ps
	for xi in range(8, 22, 1):
		for yi in range(0, 40, 2):
			for zi in [-1, 0, 1]:
				var c = d * (L * xi * 0.05) + n * (0.002 * yi) + t * (0.006 * zi)
				var sc: int = fit.call(c)
				if sc > bs: bs = sc; best = c
	if best != null:      # refine round the coarse best
		var c0: Vector3 = best
		for dx in range(-2, 3):
			for dy in range(-2, 3):
				for dz in range(-2, 3):
					var c = c0 + d * (L * 0.025 * dx) + n * (0.001 * dy) + t * (0.003 * dz)
					var sc: int = fit.call(c)
					if sc > bs: bs = sc; best = c
	if best == null:
		best = d * (0.9 * L) + n * (0.3 * L)
		print("[playthru hand props %s] %s: no free grip position in the fist template, fallback" % [C.id, P["id"]])
	var c: Vector3 = best
	P["fit"] = {"along_d": snappedf(c.dot(d) / L, 0.01), "off_n_mm": snappedf(c.dot(n) * 1000.0, 0.1), "score": bs}
	# prop basis: its axis -> cap_dir, its `up` -> toward the palm (-n) projected, then the extra roll
	var up_t = (-n - cap_dir * (-n).dot(cap_dir)).normalized()
	var B_target = Basis(up_t, cap_dir, up_t.cross(cap_dir).normalized())   # columns: up, axis, third
	var ax: Vector3 = P["axis"]; var up: Vector3 = P["up"]
	up = (up - ax * up.dot(ax)).normalized()
	var B_prop = Basis(up, ax, up.cross(ax).normalized())
	var B = B_target * B_prop.inverse()
	B = Basis(cap_dir, deg_to_rad(float(w.get("roll_deg", 0.0)))) * B
	var origin = c - (B * ax) * P["grip_at"]
	return Transform3D(B, origin)

func _cyl_pen(pts: PackedVector3Array, A: Vector3, u: Vector3, r: float, half: float) -> Array:
	# max penetration of points into a (finite) cylinder; and how many lie within soft contact range
	var worst = -1e9; var near = 0
	for p in pts:
		var v = p - A; var s = v.dot(u)
		if abs(s) > half: continue
		var dist = (v - u * s).length()
		var pen = r - dist
		worst = max(worst, pen)
		if pen > -0.004: near += 1
	return [worst, near]

func _set_curl(hd: Dictionary, f: String, angs: Array, thumb := Vector2.ZERO) -> void:
	var ax: Array = hd["axes"][f]
	for j in ax.size():
		var e: Array = ax[j]
		if f == "Thumb":
			var q = Quaternion(e[1], deg_to_rad(thumb.x * (1.0 if j > 0 else 0.5)))
			if j == 0: q = Quaternion(e[3], deg_to_rad(thumb.y * (1.0 if hd.get("side", "Right") == "Right" else -1.0))) * q
			skel.set_bone_pose_rotation(e[0], q * (e[2] as Quaternion))
		else:
			skel.set_bone_pose_rotation(e[0], Quaternion(e[1], deg_to_rad(float(angs[j]))) * (e[2] as Quaternion))

func _solve_curl(P: Dictionary, hd: Dictionary, grip: Transform3D, pc: Dictionary) -> Dictionary:
	# sequential closing (proximal joint first): each joint turns toward the palm until a finger segment at or beyond it touches the
	# prop with `soft` of skin pressed in; skinned vertices, prop = finite cylinder (radius r, grip length = palm width + margin)
	hd["side"] = P["hand"]
	var H: Transform3D = skel.get_bone_global_rest(hd["ih"])
	var A = H * (grip * (P["axis"] * P["grip_at"]))
	var u = (H.basis * (grip.basis * P["axis"])).normalized()
	var r: float = P["r"]; var half = 0.9 * hd["L"]
	var ratio = pc.get("curl_ratio", [1.0, 1.0, 0.8])
	var out = {}; var rep = {}
	for f in FINGERS:
		var segs: Array = hd["fsamp"][f]
		var fist = pc.get("fist", [55.0, 75.0, 45.0])
		var angs = [max(float(fist[0]) - 30.0, 0.0), max(float(fist[1]) - 30.0, 0.0), max(float(fist[2]) - 30.0, 0.0)]
		_set_curl(hd, f, angs)
		var segpen = func(j0: int) -> float:
			var pm = -1e9
			for k in range(j0, segs.size()): pm = max(pm, _cyl_pen(_Skin.skin(skel, segs[k]), A, u, r, half)[0])
			return pm
		for j in segs.size():
			var step = 2.0 * float(ratio[j])
			var hit = false
			# already pressed in at the start angle: open this joint first until the skin clears to `soft`
			var a0 = angs[j]; var p0: float = segpen.call(j)
			while segpen.call(j) > soft and angs[j] > 0.0:
				angs[j] -= step; _set_curl(hd, f, angs); hit = true
			if hit:
				if segpen.call(j) > p0 - 0.001:      # opening does not clear it (fused / mitten skin): keep the start angle
					angs[j] = a0; _set_curl(hd, f, angs)
				continue
			while angs[j] < min(float(fist[j]) + float(pc.get("close_extra_deg", 30.0)), float(pc.get("max_curl_deg", 100.0))):
				angs[j] += step
				_set_curl(hd, f, angs)
				var pen = -1e9
				for k in range(j, segs.size()):
					pen = max(pen, _cyl_pen(_Skin.skin(skel, segs[k]), A, u, r, half)[0])
				if pen >= soft:
					angs[j] -= step * 0.5; hit = true; break
			_set_curl(hd, f, angs)
		var pen_f = -1e9; var near = 0
		for k in segs.size():
			var cp = _cyl_pen(_Skin.skin(skel, segs[k]), A, u, r, half); pen_f = max(pen_f, cp[0]); near += cp[1]
		out[f] = angs.duplicate(); rep[f] = {"curl": angs.duplicate(), "pen_mm": snappedf(pen_f * 1000.0, 0.1), "contact_pts": near}
	# thumb: wraps over the fist; flex backs off until it no longer presses more than `soft` into the prop
	var th = pc.get("thumb", [35.0, 45.0]); var tv = Vector2(float(th[0]), float(th[1]))
	var tseg: Array = hd["fsamp"]["Thumb"]
	while tv.x > -20.0:
		_set_curl(hd, "Thumb", [], tv)
		var pen = -1e9
		for sg in tseg: pen = max(pen, _cyl_pen(_Skin.skin(skel, sg), A, u, r, half)[0])
		if pen <= soft: break
		tv.x -= 2.0
	if String(pc.get("thumb_mode", "wrap")) == "along":
		# drummer / matched grip: the thumb lies ALONG the prop toward its far end ("tip", -axis), its pad on the prop's side
		# (fulcrum between thumb and index). Grid search over (flex, opposition): no more than `soft` pressed in anywhere, the
		# distal segment within `thumb_gap_m` of the surface, then the best alignment with the tip direction.
		var best_tv = tv; var best_sc = -1e9
		var tipdir = -u
		var t1 = H.origin
		var tb = _bone(P["hand"] + "HandThumb1")
		if tb >= 0: t1 = skel.get_bone_global_rest(tb).origin
		var gmax = float(pc.get("thumb_gap_m", 0.003))
		for fx in range(-20, 95, 5):
			for op in range(-90, 95, 10):
				var cand = Vector2(float(fx), float(op))
				_set_curl(hd, "Thumb", [], cand)
				var pen2 = -1e9
				for sg in tseg: pen2 = max(pen2, _cyl_pen(_Skin.skin(skel, sg), A, u, r, half)[0])
				if pen2 > soft: continue
				var d3 = _Skin.skin(skel, tseg[tseg.size() - 1]); var gap = 1e9; var cen = Vector3.ZERO
				for q in d3:
					var v = q - A; var sv = v.dot(u); cen += q
					if abs(sv) > half * 1.6: continue
					gap = min(gap, (v - u * sv).length() - r)
				if d3.size() == 0: continue
				cen /= float(d3.size())
				var al = (cen - t1).normalized().dot(tipdir)
				var sc = al * 10.0 - max(gap - gmax, 0.0) * 5000.0
				if sc > best_sc: best_sc = sc; best_tv = cand
		tv = best_tv; _set_curl(hd, "Thumb", [], tv); rep["thumb_score"] = snappedf(best_sc, 0.01)
	out["Thumb"] = tv; rep["Thumb"] = {"flex_opp": [tv.x, tv.y], "mode": String(pc.get("thumb_mode", "wrap"))}
	var pp = _cyl_pen(_Skin.skin(skel, hd["palm"]), A, u, r, half)
	rep["palm"] = {"pen_mm": snappedf(pp[0] * 1000.0, 0.1), "contact_pts": pp[1]}; rep["fit"] = P.get("fit", {})
	report[P["id"]] = report.get(P["id"], {}); report[P["id"]]["solve"] = report[P["id"]].get("solve", []) + [rep]
	print("[playthru hand props %s] %s grip solve: %s" % [C.id, P["id"], JSON.stringify(rep)])
	return out

# ---------------------------------------------------------------- per frame
func _window(P: Dictionary, t: float) -> int:
	for i in P["windows"].size():
		var W = P["windows"][i]
		if t >= W["t"].x and t <= W["t"].y: return i
	return -1

func pose(t: float) -> void:
	for P in props:
		var wi = _window(P, t)
		var holder: Node3D = P["node"]
		if wi < 0:
			holder.visible = false; continue
		var W = P["windows"][wi]
		var grip: Transform3D = W["grip"]; var curl: Dictionary = W["curl"]
		# blend in from the previous window over blend_s (grip frame + curls)
		if wi > 0 and t < W["t"].x + P["blend_s"]:
			var W0 = P["windows"][wi - 1]
			if abs(W0["t"].y - W["t"].x) < 1e-3:
				var k = C.smooth01((t - W["t"].x) / P["blend_s"])
				grip = (W0["grip"] as Transform3D).interpolate_with(grip, k)
				var mix = {}
				for f in FINGERS: mix[f] = [lerp(W0["curl"][f][0], curl[f][0], k), lerp(W0["curl"][f][1], curl[f][1], k), lerp(W0["curl"][f][2], curl[f][2], k)]
				mix["Thumb"] = (W0["curl"]["Thumb"] as Vector2).lerp(curl["Thumb"], k)
				curl = mix
		var hd: Dictionary = P["hd"]
		for f in FINGERS: _set_curl(hd, f, curl[f])
		_set_curl(hd, "Thumb", [], curl["Thumb"])
		if P["cfg"].has("lead"): _lead(P, grip, t)
		var Hg: Transform3D = skel.get_bone_global_pose(hd["ih"])
		holder.global_transform = skel.global_transform * Hg * grip
		holder.visible = true

# ---------------------------------------------------------------- QA (call after pose(t); world metres)
func qa_frame(t: float, dt: float) -> Dictionary:
	var out = {}
	for P in props:
		var wi = _window(P, t)
		if wi < 0: continue
		var hd: Dictionary = P["hd"]; var s: String = P["hand"]
		var holder: Node3D = P["node"]; var G: Transform3D = skel.global_transform.affine_inverse() * holder.global_transform
		var u = (G.basis * P["axis"]).normalized(); var A = G * (P["axis"] * P["grip_at"])
		var r: float = P["r"]; var half = 0.9 * hd["L"]
		var pen = -1e9; var near = 0; var angs = []
		var ref = (G.basis * P["up"]).normalized()
		for f in FINGERS + ["Thumb"]:
			for sg in hd["fsamp"][f]:
				var pts = _Skin.skin(skel, sg)
				var cp = _cyl_pen(pts, A, u, r, half); pen = max(pen, cp[0]); near += cp[1]
				for p in pts:
					var v = p - A; var sv = v.dot(u); if abs(sv) > half: continue
					var rad = v - u * sv
					if rad.length() - r < 0.006: angs.append(atan2(ref.cross(rad).dot(u), ref.dot(rad)))
		var pp = _cyl_pen(_Skin.skin(skel, hd["palm"]), A, u, r, half)
		for p in _Skin.skin(skel, hd["palm"]):
			var v = p - A; var sv = v.dot(u); if abs(sv) > half: continue
			var rad = v - u * sv
			if rad.length() - r < 0.006: angs.append(atan2(ref.cross(rad).dot(u), ref.dot(rad)))
		# wrap: largest angular coverage of contact points round the axis (360 - biggest gap)
		var wrap = 0.0
		if angs.size() > 1:
			angs.sort(); var gap = angs[0] + TAU - angs[angs.size() - 1]
			for i in range(1, angs.size()): gap = max(gap, angs[i] - angs[i - 1])
			wrap = rad_to_deg(TAU - gap)
		# wrist: hand direction d vs forearm, split into flexion (toward the palm +) and deviation (toward the thumb +)
		var Hg = skel.get_bone_global_pose(hd["ih"]); var Fg = skel.get_bone_global_pose(_bone(s + "ForeArm"))
		var fa = (Hg.origin - Fg.origin).normalized()
		var dW = (Hg.basis * hd["d"]).normalized(); var nW = (Hg.basis * hd["n"]).normalized(); var tW = (Hg.basis * hd["t"]).normalized()
		var flex = rad_to_deg(atan2(-fa.dot(nW), fa.dot(dW)))
		var dev = rad_to_deg(atan2(-fa.dot(tW), fa.dot(dW)))
		var Gw = skel.global_transform * G
		var tip_w = Gw.origin; var grip_w = Gw * (P["axis"] * P["grip_at"])
		var last = P["last"]; var lead = null; var spd = 0.0
		if last != null and dt > 0.0:
			var v = (grip_w - last) / dt; spd = v.length()
			if spd > 0.5: lead = (tip_w - grip_w).normalized().dot(v.normalized())
		P["last"] = grip_w
		out[P["id"]] = {"pen_mm": snappedf(max(pen, pp[0]) * 1000.0, 0.1), "finger_pen_mm": snappedf(pen * 1000.0, 0.1),
			"palm_pen_mm": snappedf(pp[0] * 1000.0, 0.1), "contact_pts": near + pp[1], "wrap_deg": snappedf(wrap, 1.0),
			"wrist_flex": snappedf(flex, 0.1), "wrist_dev": snappedf(dev, 0.1), "speed": snappedf(spd, 0.01),
			"tip_lead": lead if lead == null else snappedf(lead, 0.01), "lead_roll_deg": snappedf(float(P.get("lead_roll_deg", 0.0)), 0.1), "tip": [tip_w.x, tip_w.y, tip_w.z], "grip": [grip_w.x, grip_w.y, grip_w.z]}
	return out

# ---------------------------------------------------------------- lead: the far end ("tip") leads fast strokes
# prop "lead": {"windows": [[t0, t1], ...], "max_roll_deg": 75, "min_speed": 1.5, "blend_s": 0.06, "forearm_share": 0.5,
#               "down_only": false (true: only downward strokes steer, e.g. slashes; the back-swing keeps the last roll)}
# Inside a window, when the grip moves faster than min_speed, the forearm turns (pronation / supination about its own axis, split
# between the forearm and hand bones; the wrist angle itself is untouched) so the prop's tip points along the stroke. The roll is
# eased (blend_s) and limited to max_roll_deg. Velocity = finite difference of the un-rolled grip point between successive poses.
func _lead(P: Dictionary, grip: Transform3D, t: float) -> void:
	var L: Dictionary = P["cfg"]["lead"]; var hd: Dictionary = P["hd"]; var s: String = P["hand"]
	var w = 0.0
	for win in L.get("windows", []):
		var a = float(C._ref(win[0])); var b = float(C._ref(win[1])); var bl = float(L.get("blend_s", 0.06))
		if t >= a - bl and t <= b + bl: w = max(w, C.smooth01((t - (a - bl)) / bl) * (1.0 - C.smooth01((t - b) / bl)))
	var Hg: Transform3D = skel.get_bone_global_pose(hd["ih"])
	var gp = Hg * (grip * (P["axis"] * P["grip_at"]))
	var tipv = (Hg.basis * (grip.basis * -P["axis"])).normalized()
	var st = P.get("lead_state", {"t": -1e9, "p": gp, "roll": 0.0})
	var dt = t - float(st["t"])
	var target = 0.0
	var ifa = _bone(s + "ForeArm")
	var Fg: Transform3D = skel.get_bone_global_pose(ifa)
	var fa = (Hg.origin - Fg.origin).normalized()
	if dt > 1e-4 and dt < 0.1 and w > 0.0:
		var v = (gp - (st["p"] as Vector3)) / dt
		var vp = v - fa * v.dot(fa); var tp = tipv - fa * tipv.dot(fa)
		var down_ok = (not bool(L.get("down_only", false))) or (skel.global_transform.basis * v).y < -0.5 * float(L.get("min_speed", 1.5))
		if down_ok and vp.length() > float(L.get("min_speed", 1.5)) and tp.length() > 1e-3:
			target = atan2(tp.normalized().cross(vp.normalized()).dot(fa), tp.normalized().dot(vp.normalized()))
			target = clamp(target, -deg_to_rad(float(L.get("max_roll_deg", 75))), deg_to_rad(float(L.get("max_roll_deg", 75))))
		else:
			target = float(st["roll"])      # slow: hold the last roll (eases out with w)
	var k = 1.0 if dt <= 0.0 or dt > 0.1 else clamp(dt / max(float(L.get("ease_s", 0.04)), 1e-3), 0.0, 1.0)
	var roll = lerp(float(st["roll"]), target, k)
	P["lead_state"] = {"t": t, "p": gp, "roll": roll}
	var th = roll * w
	P["lead_roll_deg"] = rad_to_deg(th)
	if abs(th) < 1e-4: return
	var share = float(L.get("forearm_share", 0.5))
	C.set_gbasis(ifa, Basis(fa, th * share) * Fg.basis)
	var Hg2: Transform3D = skel.get_bone_global_pose(hd["ih"])
	C.set_gbasis(hd["ih"], Basis(fa, th * (1.0 - share)) * Hg2.basis)
