class_name PlaythruPoseDumper
extends RefCounted
# bakeoff-pose-v1 writer (spec: qa/ in this repo), generic over any set of characters, props and cameras:
#   characters: Mixamo joint WORLD positions every sample (finger bones except HandMiddle1 left out of `joints`; all hand joints in
#               extra.hand), skinned surface samples (CPU skinning of a fixed seeded vertex subset, >= `hand_min` per hand) every
#               `surf_every` samples, sRGB albedo colours (texture or vertex colour x material colour), optional extra series.
#   props:      named world points (+ frame points g_origin / g_xtip / g_ytip / g_ztip = origin + 0.1 m along local X / Y / Z),
#               static fields (capsules, grips, shape...), rigid surface samples, optional strap rows.
#   cameras:    t, pos, quat (x, y, z, w), fov_y_deg, aspect, near, far.
# Everything is written inline (no npz sidecar).
#
# Post-IK recording: SkeletonModifier3D results (TwoBoneIK3D, springs) exist only while the skeleton updates (the pose is restored
# afterwards), so each skeleton is recorded from its `skeleton_updated` signal after sample(t) armed it. direct = true records
# immediately (the pre-modifier pose; for skeletons without modifiers or for tests).
#
# usage: d = PlaythruPoseDumper.new(); d.add_character("char_a", skel, {...}); d.add_prop("guitar_char_a", node, {...});
#        d.add_camera("show", cam); per frame d.sample(t); at the end d.finish(path) (one extra frame after the last sample
#        so the signal-recorded skeletons deliver it, or call finish() right away with direct = true).
const _Skin = preload("../core/skinning.gd")
const HAND_PTS = ["Hand", "HandThumb1", "HandThumb2", "HandThumb3", "HandIndex1", "HandIndex2", "HandIndex3", "HandMiddle1", "HandMiddle2",
	"HandMiddle3", "HandRing1", "HandRing2", "HandRing3", "HandPinky1", "HandPinky2", "HandPinky3"]
const FRAME_PTS = ["g_origin", "g_xtip", "g_ytip", "g_ztip"]

var source := "playthru Godot addon (AnimationTree + TwoBoneIK3D + SpringBoneSimulator3D)"
var config := "godot"
var ground_y := 0.0
var cuts := []
var surf_every := 3
var surf_total := 3500           # surface points per character (split by owning bone, proportional)
var hand_min := 150
var prop_points := 600           # rigid surface points per prop mesh surface
var direct := false
var n := 0
var C := {}                      # id -> character record
var PR := {}                     # id -> prop record
var CAM := {}                    # id -> camera record
var order := []
var pending := {}                # character id -> [t, do_surf]
var info := {}                   # free top-level extras

# opts: height_m, mesh_root (Node, default skeleton's parent), surface_exclude [mesh name prefixes], visible_node (Node3D),
#       surface (bool, default true), seed, extra {name: static dict}, series {name: Callable -> PackedVector3Array (world)}
func add_character(id: String, skel: Skeleton3D, opts: Dictionary = {}) -> void:
	var names = []; var idx = []; var par = []
	for i in skel.get_bone_count():
		var bn = skel.get_bone_name(i)
		if bn.contains("Thumb") or bn.contains("Index") or bn.contains("Ring") or bn.contains("Pinky"): continue
		if bn.contains("HandMiddle") and not bn.ends_with("Middle1"): continue
		names.append(bn); idx.append(i)
	for i in idx:
		var p = skel.get_bone_parent(i)
		par.append(skel.get_bone_name(p) if p >= 0 else null)
	var hn = []; var hi = []
	for s in ["Left", "Right"]:
		for k in HAND_PTS:
			if skel.find_bone(s + k) >= 0: hn.append(s + k); hi.append(skel.find_bone(s + k))
	var surf = {"pts": [], "labels": [], "colors": [], "t": [], "pos": []}
	if bool(opts.get("surface", true)):
		surf = _surf_setup(skel, opts.get("mesh_root", skel.get_parent()), opts.get("surface_exclude", []), int(opts.get("seed", 1234)))
	var series = {}
	for k in opts.get("series", {}).keys(): series[k] = []
	C[id] = {"skel": skel, "opts": opts, "joints": names, "idx": idx, "parents": par, "t": [], "pos": [], "surf": surf,
		"hand_names": hn, "hand_idx": hi, "hand_pos": [], "series": series}
	order.append(id)
	if not direct: skel.skeleton_updated.connect(_on_updated.bind(id))

# opts: kind, owner (character id), points {name: Node3D}, frame_points (bool), frame_node (Node3D for frame points),
#       static {field: value} copied into the prop entry, surface_root (Node, rigid meshes), visible_node,
#       strap (Callable -> {rows, pos: PackedVector3Array, gap: PackedFloat32Array} or {})
func add_prop(id: String, node: Node3D, opts: Dictionary = {}) -> void:
	var names = opts.get("points", {}).keys()
	if bool(opts.get("frame_points", false)): names = names + FRAME_PTS
	PR[id] = {"node": node, "opts": opts, "names": names, "t": [], "pos": [],
		"surf": _prop_surf_setup(opts.get("surface_root", node), int(opts.get("seed", 99)))}

func add_camera(id: String, cam: Camera3D) -> void:
	CAM[id] = {"cam": cam, "t": [], "pos": [], "quat": [], "fov": [], "aspect": []}

# ---------------------------------------------------------------- sampling setup
func _label_bone(sk: Skeleton3D, b: int) -> String:
	# fingers -> hand, Spring_* -> first non-spring ancestor, HeadTop_End -> Head
	var nm = sk.get_bone_name(b)
	while nm.begins_with("Spring_") and sk.get_bone_parent(b) >= 0:
		b = sk.get_bone_parent(b); nm = sk.get_bone_name(b)
	for s in ["Left", "Right"]:
		if nm.begins_with(s + "Hand") and nm != s + "Hand": return s + "Hand"
	if nm.ends_with("HeadTop_End"): return "Head"
	return nm

static func _albedo_image(mi: MeshInstance3D, surf: int) -> Image:
	var m = mi.get_active_material(surf)
	if m is BaseMaterial3D and m.albedo_texture:
		var img: Image = m.albedo_texture.get_image()
		if img:
			if img.is_compressed(): img.decompress()
			return img
	return null

static func _albedo_color(mi: MeshInstance3D, surf: int) -> Color:
	var m = mi.get_active_material(surf)
	return m.albedo_color if m is BaseMaterial3D else Color.WHITE

static func _color(img: Image, base: Color, UV, COL, v: int) -> Array:
	var c = base
	if img and UV: c = base * img.get_pixelv(Vector2i(clamp(int(UV[v].x * img.get_width()), 0, img.get_width() - 1), clamp(int(UV[v].y * img.get_height()), 0, img.get_height() - 1)))
	elif COL: c = base * COL[v]
	return [int(c.r8), int(c.g8), int(c.b8)]

func _surf_setup(sk: Skeleton3D, root: Node, exclude: Array, seed: int) -> Dictionary:
	var pts = []; var labels = []; var colors = []
	var rng = RandomNumberGenerator.new(); rng.seed = seed
	for mi in _Skin.skinned_meshes(root, exclude):
		var binds = _Skin.binds(sk, mi)
		for s in mi.mesh.get_surface_count():
			var arr: Array = mi.mesh.surface_get_arrays(s)
			var V: PackedVector3Array = arr[Mesh.ARRAY_VERTEX]
			var BI = arr[Mesh.ARRAY_BONES]; var BW = arr[Mesh.ARRAY_WEIGHTS]
			if V.is_empty() or BI == null or BI.size() == 0: continue
			var UV = arr[Mesh.ARRAY_TEX_UV]; var COL = arr[Mesh.ARRAY_COLOR]
			var nb: int = BI.size() / V.size()
			var img = _albedo_image(mi, s); var base = _albedo_color(mi, s)
			var by = {}
			for v in V.size():
				var bi: int = binds[_Skin.dominant(BI, BW, v, nb)][0]
				var lab = _label_bone(sk, bi) if bi >= 0 else "?"
				if not by.has(lab): by[lab] = []
				by[lab].append(v)
			for lab in by.keys():
				var L: Array = by[lab]
				var want = int(ceil(float(surf_total) * L.size() / V.size()))
				if lab.ends_with("Hand"): want = max(want, hand_min)
				want = min(want, L.size())
				for j in want:
					var v: int = L[rng.randi_range(0, L.size() - 1)]
					var bs = []; var ws = []
					for k in nb: bs.append(BI[v * nb + k]); ws.append(BW[v * nb + k])
					pts.append([binds, V[v], bs, ws]); labels.append(lab)
					colors.append(_color(img, base, UV, COL, v))
	return {"pts": pts, "labels": labels, "colors": colors, "t": [], "pos": []}

func _prop_surf_setup(g: Node, seed: int) -> Dictionary:
	var pts = []; var labels = []; var colors = []
	var rng = RandomNumberGenerator.new(); rng.seed = seed
	if g != null:
		for mi in g.find_children("*", "MeshInstance3D", true, false):
			if mi.mesh == null: continue
			for s in mi.mesh.get_surface_count():
				var arr: Array = mi.mesh.surface_get_arrays(s)
				var V: PackedVector3Array = arr[Mesh.ARRAY_VERTEX]; var UV = arr[Mesh.ARRAY_TEX_UV]; var COL = arr[Mesh.ARRAY_COLOR]
				if V.is_empty(): continue
				var img = _albedo_image(mi, s); var base = _albedo_color(mi, s)
				for j in min(prop_points, V.size()):
					var v = rng.randi_range(0, V.size() - 1)
					pts.append([mi, V[v]]); labels.append(String(mi.name)); colors.append(_color(img, base, UV, COL, v))
	return {"pts": pts, "labels": labels, "colors": colors, "t": [], "pos": []}

# ---------------------------------------------------------------- recording
static func _r(v: Vector3) -> Array:
	return [snappedf(v.x, 0.0001), snappedf(v.y, 0.0001), snappedf(v.z, 0.0001)]

func _on_updated(id: String) -> void:
	if not pending.has(id): return
	var a: Array = pending[id]; pending.erase(id)
	_record_all(id, a[0], a[1])

func _flush(id: String) -> void:
	if not pending.has(id): return
	var a: Array = pending[id]; pending.erase(id)
	_record_all(id, a[0], a[1])

func _record_all(id: String, t: float, do_surf: bool) -> void:
	_record_character(id, t, do_surf)
	for pid in PR.keys():
		if String(PR[pid]["opts"].get("owner", "")) == id: _record_prop(pid, t, do_surf)

func sample(t: float) -> void:
	var do_surf = (n % max(1, surf_every)) == 0
	for id in order:
		if direct: _record_all(id, t, do_surf)
		else:
			_flush(id)     # skeleton did not update since the last sample: record what it has now
			pending[id] = [t, do_surf]
	for pid in PR.keys():
		var ow = String(PR[pid]["opts"].get("owner", ""))
		if ow == "" or not C.has(ow): _record_prop(pid, t, do_surf)
	for cid in CAM.keys(): _record_camera(cid, t)
	n += 1

static func _vis(node) -> bool:
	return node == null or (node as Node3D).is_visible_in_tree()

func _record_character(id: String, t: float, do_surf: bool) -> void:
	var c: Dictionary = C[id]
	var sk: Skeleton3D = c["skel"]
	var vis = _vis(c["opts"].get("visible_node", sk))
	var gx = sk.global_transform
	c["t"].append(snappedf(t, 0.00001))
	var row = []
	for i in c["idx"]: row.append(_r(gx * sk.get_bone_global_pose(i).origin) if vis else [null, null, null])
	c["pos"].append(row)
	var hrow = []
	for i in c["hand_idx"]: hrow.append(_r(gx * sk.get_bone_global_pose(i).origin) if vis else [null, null, null])
	c["hand_pos"].append(hrow)
	for k in c["series"].keys():
		var srow = []
		if vis:
			for q in (c["opts"]["series"][k] as Callable).call(): srow.append(_r(q))
		c["series"][k].append(srow)
	if not do_surf: return
	var S: Dictionary = c["surf"]
	if S["pts"].is_empty(): return
	S["t"].append(snappedf(t, 0.00001))
	var row2 = []
	if not vis:
		for p in S["pts"]: row2.append([null, null, null])
	else:
		var cache = {}
		for p in S["pts"]:
			var binds: Array = p[0]; var v: Vector3 = p[1]
			var acc = Vector3.ZERO
			for k in p[2].size():
				var w: float = p[3][k]
				if w <= 0.0: continue
				var bb: int = p[2][k]
				if not cache.has(bb): cache[bb] = gx * sk.get_bone_global_pose(binds[bb][0]) * binds[bb][1]
				acc += (cache[bb] * v) * w
			row2.append(_r(acc))
	S["pos"].append(row2)

func _record_prop(pid: String, t: float, do_surf: bool) -> void:
	var pr: Dictionary = PR[pid]; var o: Dictionary = pr["opts"]
	var vis = _vis(o.get("visible_node", pr["node"]))
	pr["t"].append(snappedf(t, 0.00001))
	if not pr.has("visible"): pr["visible"] = []
	pr["visible"].append(vis)
	var GT: Transform3D = (o.get("frame_node", pr["node"]) as Node3D).global_transform
	var P: Dictionary = o.get("points", {})
	var row = []
	for nm in pr["names"]:
		match nm:
			"g_origin": row.append(_r(GT.origin))
			"g_xtip": row.append(_r(GT * Vector3(0.1, 0, 0)))
			"g_ytip": row.append(_r(GT * Vector3(0, 0.1, 0)))
			"g_ztip": row.append(_r(GT * Vector3(0, 0, 0.1)))
			_: row.append(_r((P[nm] as Node3D).global_position))
	pr["pos"].append(row)
	if not do_surf: return
	var S: Dictionary = pr["surf"]
	if not S["pts"].is_empty():
		S["t"].append(snappedf(t, 0.00001))
		var row2 = []
		for p in S["pts"]: row2.append(_r((p[0] as Node3D).global_transform * (p[1] as Vector3)))
		S["pos"].append(row2)
	if vis and o.has("strap"):
		var sd: Dictionary = (o["strap"] as Callable).call()
		if not sd.is_empty() and int(sd.get("rows", 0)) > 0:
			if not pr.has("strap"): pr["strap"] = {"t": [], "rows": int(sd["rows"]), "pos": [], "gap": []}
			var st: Dictionary = pr["strap"]
			st["t"].append(snappedf(t, 0.00001))
			var sp = []; var sg = []
			for q in sd["pos"]: sp.append(_r(q))
			for g in sd.get("gap", []): sg.append(snappedf(g, 0.0001))
			st["pos"].append(sp); st["gap"].append(sg)

func _record_camera(cid: String, t: float) -> void:
	var c: Dictionary = CAM[cid]; var cam: Camera3D = c["cam"]
	var X = cam.global_transform
	c["t"].append(snappedf(t, 0.00001)); c["pos"].append(_r(X.origin))
	var q = X.basis.orthonormalized().get_rotation_quaternion()
	c["quat"].append([snappedf(q.x, 0.00001), snappedf(q.y, 0.00001), snappedf(q.z, 0.00001), snappedf(q.w, 0.00001)])
	c["fov"].append(snappedf(cam.fov, 0.001))
	var vp = cam.get_viewport()
	var sz = vp.get_visible_rect().size if vp != null else Vector2(16, 9)
	c["aspect"].append(snappedf(sz.x / max(sz.y, 1.0), 0.0001))

# ---------------------------------------------------------------- output
func document() -> Dictionary:
	for id in order: _flush(id)
	var doc = {"format": "bakeoff-pose-v1", "source": source, "config": config, "units": "m", "up": "+Y", "handedness": "right",
		"time": "song seconds", "ground_y": ground_y, "characters": {}, "props": {}, "cameras": {}}
	if not cuts.is_empty(): doc["cuts"] = cuts
	for k in info.keys(): doc[k] = info[k]
	for id in order:
		var c: Dictionary = C[id]; var S: Dictionary = c["surf"]; var o: Dictionary = c["opts"]
		var ch = {"joints": c["joints"], "parents": c["parents"], "t": c["t"], "pos": c["pos"]}
		if float(o.get("height_m", 0.0)) > 0.0: ch["height_m"] = float(o["height_m"])
		if S["pts"].size() > 0: ch["surface"] = {"labels": S["labels"], "colors": S["colors"], "t": S["t"], "pos": S["pos"]}
		var ex = {"hand": {"names": c["hand_names"], "pos": c["hand_pos"]}}
		for k in o.get("extra", {}).keys(): ex[k] = o["extra"][k].duplicate(true)
		for k in c["series"].keys():
			if not ex.has(k): ex[k] = {}
			ex[k]["pos"] = c["series"][k]
		ch["extra"] = ex
		doc["characters"][id] = ch
	for pid in PR.keys():
		var pr: Dictionary = PR[pid]; var o: Dictionary = pr["opts"]; var S: Dictionary = pr["surf"]
		var e = {"kind": String(o.get("kind", "prop")), "owner": o.get("owner", null), "t": pr["t"], "visible": pr.get("visible", []),
			"points": {"names": pr["names"], "pos": pr["pos"]}}
		for k in o.get("static", {}).keys(): e[k] = o["static"][k]
		if S["pts"].size() > 0: e["surface"] = {"labels": S["labels"], "colors": S["colors"], "t": S["t"], "pos": S["pos"]}
		if pr.has("strap"): e["strap"] = pr["strap"]
		doc["props"][pid] = e
	for cid in CAM.keys():
		var c: Dictionary = CAM[cid]; var cam: Camera3D = c["cam"]
		doc["cameras"][cid] = {"t": c["t"], "pos": c["pos"], "quat": c["quat"], "fov_y_deg": c["fov"], "aspect": c["aspect"],
			"near": cam.near, "far": cam.far}
	return doc

func finish(out_path: String) -> bool:
	var p = ProjectSettings.globalize_path(out_path) if out_path.begins_with("res://") or out_path.begins_with("user://") else out_path
	DirAccess.make_dir_recursive_absolute(p.get_base_dir())
	var f = FileAccess.open(p, FileAccess.WRITE)
	if f == null:
		push_error("playthru dumper: cannot write " + p); return false
	f.store_string(JSON.stringify(document()))
	f.close()
	print("[playthru dump] wrote %s, %d samples" % [p, n])
	return true
