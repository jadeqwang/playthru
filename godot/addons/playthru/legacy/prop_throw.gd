extends RefCounted
# LEGACY (Phase 1 lift, not maintained): scripted throw of a head-worn prop (e.g. a cap) by the strumming hand, then its return.
# Enabled by a character config block "legacy_prop_throw" (fields in godot/README.md). Registered by PlaythruCharacter as
#   - a hand override on the instrument (the hand leaves the instrument inside `window`, reaches up to the prop, winds up,
#     throws, comes back to the strum; IK weight blend), and
#   - a character layer (pose(t)): the prop flies on a quadratic arc to `target` (a world point it tags), loops there and
#     comes back to the head, spinning.
# The flying prop is a rigid copy of the skinned faces owned by `bone` (moving the bone would stretch the blended border
# vertices); the body mesh swaps to a copy without them; an optional hair mesh (glTF node `hair_node`, extras
# `hide_body_verts` = quantised positions x5000 of body vertices to hide with it) or a dark dome covers the open crown.
# Why legacy: a hand-keyed path in the shoulder frame + scripted flight. Phase 2: Jolt RigidBody3D prop (physical throw and
# catch), hand IK hand-off via TwoBoneIK3D targets, mesh variants as separate glTF nodes instead of runtime face splitting.
const _Gltf = preload("../core/gltf.gd")

var C                           # the PlaythruCharacter
var cfg := {}
var hand := "Right"
var bone := -1
var win := Vector2.ZERO
var grab := 0.0
var rel := 0.0
var tag := 0.0
var catch_t := 0.0
var offs := [0.0, 0.14, 0.22, 0.30, 0.40, 0.64]   # hand path key times, relative to the window start
var tag_point := Vector3.ZERO
var split := {}
var active := false

func setup(character, block: Dictionary) -> void:
	C = character; cfg = block
	hand = String(cfg.get("hand", "Right"))
	bone = C.bidx.get(String(cfg.get("bone", "Spring_Cap1")), -1)
	var w = C._ref(cfg["window"])
	win = Vector2(float(w[0]), float(w[1]))
	rel = float(C._ref(cfg["release"])); tag = float(C._ref(cfg["tag"])); catch_t = float(C._ref(cfg["catch"]))
	offs = cfg.get("path_offsets_s", offs)
	grab = win.x + float(cfg.get("grab_offset_s", offs[1]))
	var tg = cfg.get("target", [0, 1, 0]); tag_point = Vector3(float(tg[0]), float(tg[1]), float(tg[2]))
	if bone >= 0: _split()

func window() -> Array:
	return [win.x, win.y]

func weight(t: float) -> float:
	return C.smooth01((t - win.x) / 0.1) * (1.0 - C.smooth01((t - (win.y - 0.12)) / 0.12))

func target(t: float, T: Transform3D) -> Dictionary:
	var up = T.basis.y; var fwd = T.basis.z; var right = -T.basis.x
	var S = C.gp(C.bidx[hand + "Arm"]).origin
	var head = C.gp(C.bidx["Head"]).origin
	var o = offs
	var keys = [[win.x + o[0], S + fwd * 0.30 - up * 0.30], [win.x + o[1], head + up * 0.10 + fwd * 0.05 + right * 0.06],
		[win.x + o[2], S + up * 0.24 + right * 0.12 - fwd * 0.06], [win.x + o[3], S + up * 0.12 + fwd * 0.42 + right * 0.10],
		[win.x + o[4], S - up * 0.02 + fwd * 0.38 - right * 0.02], [win.x + o[5], S + fwd * 0.30 - up * 0.30]]
	var W: Vector3 = keys[0][1]
	for i in keys.size() - 1:
		if t >= float(keys[i][0]) and t <= float(keys[i + 1][0]):
			W = (keys[i][1] as Vector3).lerp(keys[i + 1][1], C.smooth01((t - float(keys[i][0])) / (float(keys[i + 1][0]) - float(keys[i][0]))))
	if t > float(keys[keys.size() - 1][0]): W = keys[keys.size() - 1][1]
	var d = fwd * 0.7 + up * 0.7
	var n = -fwd
	if t < win.x + float(cfg.get("reach_until_offset_s", 0.18)):      # reaching up to the prop's brim
		d = up; n = fwd * 0.3 - up * 0.2 - right * 0.9
	elif t > win.x + float(cfg.get("follow_after_offset_s", 0.27)):
		d = fwd + up * 0.2; n = -up
	var pole = S + right * 0.35 - up * 0.25 - fwd * 0.05
	d = d.normalized(); n = (n - d * n.dot(d)).normalized()
	return {"palm": W, "pole": pole, "d": d, "n": n, "curl": 35.0 if t < rel else 12.0}

func _split() -> void:
	# faces whose 3 verts are >= 50% `bone` -> rigid prop mesh in the bone's rest frame; body copy without them
	var skel: Skeleton3D = C.skel
	var hair_prefix = String(cfg.get("hair_prefix", ""))
	var hair_name = String(cfg.get("hair_node", ""))
	var hair_mi: MeshInstance3D = null
	if hair_prefix != "":
		for mi in C.model.find_children("*", "MeshInstance3D", true, false):
			if String(mi.name).begins_with(hair_prefix):
				mi.visible = false
				if String(mi.name) == hair_name: hair_mi = mi
	var hide_keys = {}
	if hair_mi != null and C.cfg.has("model"):
		var hk: Array = _Gltf.node_extras(C._path(C.cfg["model"]), hair_name).get("hide_body_verts", [])
		for i in range(0, hk.size(), 3): hide_keys["%d,%d,%d" % [int(hk[i]), int(hk[i + 1]), int(hk[i + 2])]] = true
	for mi in C.model.find_children("*", "MeshInstance3D", true, false):
		if mi.skin == null or (hair_prefix != "" and String(mi.name).begins_with(hair_prefix)): continue
		var skin: Skin = mi.skin
		var pbind = -1; var bindpose = Transform3D()
		for b in skin.get_bind_count():
			var bi = skin.get_bind_bone(b)
			if bi < 0: bi = skel.find_bone(skin.get_bind_name(b))
			if bi == bone: pbind = b; bindpose = skin.get_bind_pose(b)
		if pbind < 0: continue
		var noprop = ArrayMesh.new(); var propm = ArrayMesh.new()
		var lo = Vector3(1e9, 1e9, 1e9); var hi = -lo
		for sidx in mi.mesh.get_surface_count():
			var arr: Array = mi.mesh.surface_get_arrays(sidx)
			var V: PackedVector3Array = arr[Mesh.ARRAY_VERTEX]
			var BI = arr[Mesh.ARRAY_BONES]; var BW = arr[Mesh.ARRAY_WEIGHTS]; var IDX: PackedInt32Array = arr[Mesh.ARRAY_INDEX]
			var nb: int = BI.size() / V.size()
			var cw = PackedFloat32Array(); cw.resize(V.size())
			var hid = PackedByteArray(); hid.resize(V.size())
			for v in V.size():
				var w = 0.0
				for k in nb:
					if BI[v * nb + k] == pbind: w += BW[v * nb + k]
				cw[v] = w
				if not hide_keys.is_empty():
					var p3: Vector3 = V[v]
					hid[v] = 1 if hide_keys.has("%d,%d,%d" % [roundi(float(p3.x) * 5000.0), roundi(float(p3.y) * 5000.0), roundi(float(p3.z) * 5000.0)]) else 0
			var keep = PackedInt32Array(); var capi = PackedInt32Array()
			for f in range(0, IDX.size(), 3):
				if cw[IDX[f]] >= 0.5 and cw[IDX[f + 1]] >= 0.5 and cw[IDX[f + 2]] >= 0.5:
					capi.append(IDX[f]); capi.append(IDX[f + 1]); capi.append(IDX[f + 2])
				elif hair_mi != null and (cw[IDX[f]] >= 0.5 or cw[IDX[f + 1]] >= 0.5 or cw[IDX[f + 2]] >= 0.5 \
						or hid[IDX[f]] + hid[IDX[f + 1]] + hid[IDX[f + 2]] > 0):
					pass    # prop edge / listed by the hair mesh: hidden with the prop
				else:
					keep.append(IDX[f]); keep.append(IDX[f + 1]); keep.append(IDX[f + 2])
			var a2 = arr.duplicate(); a2[Mesh.ARRAY_INDEX] = keep
			noprop.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, a2)
			noprop.surface_set_material(noprop.get_surface_count() - 1, mi.get_active_material(sidx))
			if capi.size() == 0: continue
			var a3 = []; a3.resize(Mesh.ARRAY_MAX)
			var V3 = PackedVector3Array(); var N3 = PackedVector3Array(); var NN: PackedVector3Array = arr[Mesh.ARRAY_NORMAL]
			for v in V.size():
				var q = bindpose * V[v]; V3.append(q); N3.append((bindpose.basis * NN[v]).normalized() if NN.size() else Vector3.UP)
				if cw[v] >= 0.5: lo = lo.min(q); hi = hi.max(q)
			a3[Mesh.ARRAY_VERTEX] = V3; a3[Mesh.ARRAY_NORMAL] = N3; a3[Mesh.ARRAY_TEX_UV] = arr[Mesh.ARRAY_TEX_UV]; a3[Mesh.ARRAY_INDEX] = capi
			if arr[Mesh.ARRAY_COLOR]: a3[Mesh.ARRAY_COLOR] = arr[Mesh.ARRAY_COLOR]
			propm.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, a3)
			propm.surface_set_material(propm.get_surface_count() - 1, mi.get_active_material(sidx))
		if propm.get_surface_count() == 0: continue
		var pmi = MeshInstance3D.new(); pmi.name = "prop_flying"; pmi.mesh = propm; pmi.top_level = true; pmi.visible = false; C.add_child(pmi)
		var dome = MeshInstance3D.new(); dome.name = "crown_dome"; var sp = SphereMesh.new(); sp.radius = 0.5; sp.height = 1.0
		dome.mesh = sp; var hm = StandardMaterial3D.new(); hm.albedo_color = Color(String(cfg.get("dome_color", "1d1713"))); hm.roughness = 0.9
		dome.material_override = hm; dome.top_level = true; dome.visible = false; C.add_child(dome)
		var ext = hi - lo; var cen = (lo + hi) * 0.5
		var pRest: Transform3D = skel.get_bone_global_rest(bone)
		var headRest: Transform3D = skel.get_bone_global_rest(C.bidx["Head"])
		var dome_p = Transform3D(Basis.from_scale(Vector3(ext.x * 0.80, ext.y * 1.3, ext.z * 0.62)), Vector3(cen.x, lo.y + ext.y * 0.15, cen.z - ext.z * 0.12))
		split = {"mi": mi, "orig": mi.mesh, "noprop": noprop, "prop": pmi, "dome": dome, "dome_xf": headRest.affine_inverse() * pRest * dome_p, "hair": hair_mi}
		return

func pose(t: float) -> void:
	if bone < 0: return
	var T: Transform3D = C.torso_frame()
	var on_head = t < grab or t >= catch_t + 0.12
	if on_head:
		if active and not split.is_empty():
			split["mi"].mesh = split["orig"]; split["prop"].visible = false; split["dome"].visible = false
			if split["hair"] != null: split["hair"].visible = false
		active = false
		return
	var head = C.gp(C.bidx["Head"])
	var rest_p: Transform3D = head * C.skel.get_bone_rest(bone)     # where the prop sits on the head now
	var hd = C.gp(C.bidx[hand + "Hand"])
	var held: Transform3D = Transform3D(rest_p.basis, hd.origin + (hd.basis * Vector3(0, 0.06, 0)) + T.basis.y * 0.04)
	var sw = C.skel.global_transform.affine_inverse() * tag_point
	var arc = float(cfg.get("arc_height_m", 1.2)); var arc_back = float(cfg.get("return_arc_m", 0.8))
	var P: Vector3; var spin = 0.0
	if t < rel:
		P = rest_p.origin.lerp(held.origin, C.smooth01((t - grab) / 0.06))
	elif t < tag:
		var u = (t - rel) / (tag - rel)
		var a: Vector3 = held.origin
		var mid = a.lerp(sw, 0.5) + T.basis.y * arc
		P = a * (1 - u) * (1 - u) + mid * 2 * u * (1 - u) + sw * u * u; spin = u * float(cfg.get("spins_out", 4.0)) * TAU
	elif t < catch_t:
		var u = (t - tag) / (catch_t - tag)
		var lp = clamp(u / 0.3, 0.0, 1.0) * TAU
		var swl = sw + Vector3(cos(lp) * 0.3 - 0.3, 0.15 * sin(lp), sin(lp) * 0.3)
		var v = clamp((u - 0.3) / 0.7, 0.0, 1.0)
		var mid = swl.lerp(rest_p.origin, 0.5) + T.basis.y * arc_back
		P = swl * (1 - v) * (1 - v) + mid * 2 * v * (1 - v) + rest_p.origin * v * v
		spin = (float(cfg.get("spins_out", 4.0)) + u * float(cfg.get("spins_back", 5.0))) * TAU
	else:
		P = rest_p.origin
	if split.is_empty(): return
	var gxx = C.skel.global_transform
	split["mi"].mesh = split["noprop"]
	split["prop"].visible = true
	split["prop"].global_transform = gxx * Transform3D(Basis(T.basis.y, spin) * rest_p.basis, P)
	if split["hair"] != null: split["hair"].visible = true
	else:
		split["dome"].visible = true
		split["dome"].global_transform = gxx * head * split["dome_xf"]
	active = true
