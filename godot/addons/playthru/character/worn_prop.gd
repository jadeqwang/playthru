extends RefCounted
# PlaythruCharacter layer "worn_prop": a prop worn on the body and skinned into it (a cap owned by one bone) that comes off: taken in
# a hand, hidden while an effect owns it (e.g. a canopy), lifted off the head (a hat tip). Config (character "layers" entry):
#   {"type": "worn_prop", "bone": "Spring_Cap1", "parent_bone": "Head",
#    "hair_prefix": "hair_", "hair_node": "hair_x",     # optional mesh variant shown while the prop is off (its glTF extras
#                                                        # hide_body_verts = quantised x5000 body vertices hidden with the prop)
#    "off": [[t0, t1], ...],                              # the prop is off the head (body without it, hair variant shown)
#    "held": [{"window": [t0, t1], "hand": "Right", "offset": [x, y, z], "rot_deg": [x, y, z]}],   # inside "off": in that hand
#                                                        # (hand-bone frame; the hand must be posed to hold it: reach / clip)
#    "external": [[t0, t1], ...],                         # inside "off": an effect places it (prop_node(); hidden otherwise)
#    "lift": [{"t": t0, "dur_s": 0.34, "height_m": 0.07, "tilt_deg": -17, "axis": [0, 0, 1]}]}   # on the head, raised and tilted
#                                                        # (sine envelope) in the parent bone frame
# The prop is a rigid copy of the skinned faces >= 50 % owned by `bone` (moving the bone would stretch the blended border vertices);
# the body swaps to a copy without them while the prop is off / lifted. Anchor "prop" = where the prop is (on the head or not).
const _Gltf = preload("../core/gltf.gd")

var C
var cfg := {}
var bone := -1
var parent_bone := -1
var off := []
var held := []
var external := []
var lifts := []
var split := {}
var state := "on"
var prop_xf := Transform3D()     # world transform of the prop this frame

func setup(character, block: Dictionary) -> void:
	C = character; cfg = block
	bone = C.bidx.get(String(cfg.get("bone", "Spring_Cap1")), -1)
	parent_bone = C.bidx.get(String(cfg.get("parent_bone", "Head")), -1)
	for w in cfg.get("off", []): off.append(Vector2(float(C._ref(w[0])), float(C._ref(w[1]))))
	for w in cfg.get("external", []): external.append(Vector2(float(C._ref(w[0])), float(C._ref(w[1]))))
	for h in cfg.get("held", []):
		held.append({"w": Vector2(float(C._ref(h["window"][0])), float(C._ref(h["window"][1]))), "hand": String(h.get("hand", "Right")).trim_suffix("Hand"),
			"off": _v(h.get("offset", [0, 0.05, 0.04])), "rot": _v(h.get("rot_deg", [0, 0, 0]))})
	for l in cfg.get("lift", []):
		lifts.append({"t": float(C._ref(l["t"])), "dur": float(l.get("dur_s", 0.34)), "h": float(l.get("height_m", 0.07)),
			"tilt": deg_to_rad(float(l.get("tilt_deg", -17.0))), "axis": _v(l.get("axis", [0, 0, 1])).normalized()})
	if bone >= 0: _split()

static func _v(a) -> Vector3:
	return Vector3(float(a[0]), float(a[1]), float(a[2]))

static func _in(ws: Array, t: float) -> bool:
	for w in ws:
		if t >= w.x and t < w.y: return true
	return false

func prop_node() -> MeshInstance3D:
	return split.get("prop", null)

func _split() -> void:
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
					pass
				else:
					keep.append(IDX[f]); keep.append(IDX[f + 1]); keep.append(IDX[f + 2])
			var a2 = arr.duplicate(); a2[Mesh.ARRAY_INDEX] = keep
			noprop.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, a2)
			noprop.surface_set_material(noprop.get_surface_count() - 1, mi.get_active_material(sidx))
			if capi.size() == 0: continue
			var a3 = []; a3.resize(Mesh.ARRAY_MAX)
			var V3 = PackedVector3Array(); var N3 = PackedVector3Array(); var NN: PackedVector3Array = arr[Mesh.ARRAY_NORMAL]
			for v in V.size():
				V3.append(bindpose * V[v]); N3.append((bindpose.basis * NN[v]).normalized() if NN.size() else Vector3.UP)
			a3[Mesh.ARRAY_VERTEX] = V3; a3[Mesh.ARRAY_NORMAL] = N3; a3[Mesh.ARRAY_TEX_UV] = arr[Mesh.ARRAY_TEX_UV]; a3[Mesh.ARRAY_INDEX] = capi
			if arr[Mesh.ARRAY_COLOR]: a3[Mesh.ARRAY_COLOR] = arr[Mesh.ARRAY_COLOR]
			propm.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, a3)
			propm.surface_set_material(propm.get_surface_count() - 1, mi.get_active_material(sidx))
		if propm.get_surface_count() == 0: continue
		var pmi = MeshInstance3D.new(); pmi.name = "worn_prop_" + String(cfg.get("bone", "prop")); pmi.mesh = propm; pmi.top_level = true; pmi.visible = false
		C.add_child(pmi)
		split = {"mi": mi, "orig": mi.mesh, "noprop": noprop, "prop": pmi, "hair": hair_mi}
		print("[playthru worn_prop %s] %s split: %d faces, hair %s (hide %d)" % [C.id, cfg.get("bone", ""), propm.get_faces().size() / 3, hair_mi != null, hide_keys.size()])
		return

func pose(t: float) -> void:
	if split.is_empty(): return
	var skel: Skeleton3D = C.skel; var gx = skel.global_transform
	var rest_p: Transform3D = C.gp(parent_bone) * skel.get_bone_rest(bone) if parent_bone >= 0 else C.gp(bone)   # on the head now
	var lift_k = 0.0; var L = {}
	for l in lifts:
		var k = sin(PI * clamp((t - float(l["t"])) / float(l["dur"]), 0.0, 1.0))
		if k > lift_k: lift_k = k; L = l
	var is_off = _in(off, t)
	var s = "on"
	if is_off: s = "off"
	elif lift_k > 1e-4: s = "lift"
	var mi: MeshInstance3D = split["mi"]; var pm: MeshInstance3D = split["prop"]
	mi.mesh = split["orig"] if s == "on" else split["noprop"]
	if split["hair"] != null: split["hair"].visible = s == "off"
	prop_xf = gx * rest_p
	if s == "on":
		pm.visible = false
	elif s == "lift":
		var P: Transform3D = C.gp(parent_bone) if parent_bone >= 0 else rest_p
		var up = P.basis.y.normalized()
		var R = Basis((P.basis * (L["axis"] as Vector3)).normalized(), float(L["tilt"]) * lift_k)
		prop_xf = gx * Transform3D(R * rest_p.basis, rest_p.origin + up * float(L["h"]) * lift_k)
		pm.visible = true; pm.global_transform = prop_xf
	else:
		pm.visible = false
		for h in held:
			if t >= h["w"].x and t < h["w"].y:
				var H = C.gp(C.bidx[h["hand"] + "Hand"])
				var r: Vector3 = h["rot"]
				var B = H.basis.orthonormalized() * Basis.from_euler(Vector3(deg_to_rad(r.x), deg_to_rad(r.y), deg_to_rad(r.z)))
				prop_xf = gx * Transform3D(B * skel.get_bone_rest(bone).basis, H * (h["off"] as Vector3))
				pm.visible = true; pm.global_transform = prop_xf
		if _in(external, t): pm.visible = false   # the effect owns it (it may show prop_node() itself)
	state = s
