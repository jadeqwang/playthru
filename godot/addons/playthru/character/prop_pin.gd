extends RefCounted
# PlaythruCharacter layer "prop_pin": while the hand holds something bigger (a pole, a tripod leg, a rail), a small prop already in that
# hand (a pencil, a drumstick, a pen: a hand_prop holder node) is pinned ALONG the held object inside the same grip: it lies parallel to
# the object's axis, between the object and the palm, and the fingers close round the bundle. Hard-shots: the small prop stays
# supported (pressed between palm and object) instead of floating in a fist that no longer exists, or passing through the big object.
# Runs AFTER the hand_prop layer (it overrides that layer's placement and finger curls inside its windows; list it later in "layers").
# Config (character "layers" entry):
#   {"type": "prop_pin", "node": "hand_prop_pencil_R", "hand": "Right",
#    "prop_axis": [0, 1, 0], "grip_at_m": 0.155, "radius_m": 0.0047,       the prop: local axis toward its "cap" end, distance from the
#                                                                          prop origin to where the hand holds it, its radius
#    "object_radius_m": 0.0155,                                            the held object's radius at the hand
#    "windows": [{"t": [t0, t1], "blend_in_s": 0.12, "blend_out_s": 0.12,
#                 "track": {"t0", "rate", "p": [[x, y, z] ...], "ax": [[x, y, z] ...]}}],   world: a point on the object's axis + its
#                                                                          axis direction (toward where the prop's cap should point)
#    "curl": [[j1, j2, j3] x 4], "thumb": [flex, opposition]}             grip round the bundle (via the hand's reach layer's finger axes)
var C
var cfg := {}
var hand := "Right"
var node_name := ""
var holder: Node3D = null
var reach_layer = null
var wins := []

func setup(character, block: Dictionary) -> void:
	C = character; cfg = block
	hand = String(cfg.get("hand", "Right")).trim_suffix("Hand"); node_name = String(cfg["node"])
	for w in cfg.get("windows", []):
		var e: Dictionary = w.duplicate(true)
		e["a"] = float(C._ref(w["t"][0])); e["b"] = float(C._ref(w["t"][1]))
		e["bi"] = float(w.get("blend_in_s", 0.12)); e["bo"] = float(w.get("blend_out_s", 0.12))
		wins.append(e)

func _find() -> void:
	if holder == null:
		var f = C.find_children(node_name, "Node3D", true, false)
		if not f.is_empty(): holder = f[0]
	if reach_layer == null:
		for L in C.layers:
			if L != self and L.has_method("_fingers") and String(L.hand) == hand: reach_layer = L; break

static func _v(a) -> Vector3:
	return Vector3(float(a[0]), float(a[1]), float(a[2]))

func pose(t: float) -> void:
	var w = null; var wt := 0.0
	for e in wins:
		if t >= e["a"] and t < e["b"]:
			w = e; wt = C.smooth01((t - e["a"]) / max(e["bi"], 1e-4)) * (1.0 - C.smooth01((t - (e["b"] - e["bo"])) / max(e["bo"], 1e-4)))
			break
	if w == null or wt <= 0.0: return
	_find()
	if holder == null: return
	var tr: Dictionary = w["track"]; var P: Array = tr["p"]; var AX: Array = tr["ax"]
	var f = clamp((t - float(tr["t0"])) * float(tr["rate"]), 0.0, P.size() - 1.001); var i = int(f); var j = min(i + 1, P.size() - 1)
	var c0: Vector3 = _v(P[i]).lerp(_v(P[j]), f - i); var ax: Vector3 = _v(AX[i]).lerp(_v(AX[j]), f - i).normalized()
	# palm centre (world) from the hand's reach layer frame, else the hand bone
	var ih: int = C.bidx[hand + "Hand"]; var Hg: Transform3D = C.gp(ih)
	var pc: Vector3 = C.skel.global_transform * (reach_layer.palm_centre(Hg.basis, Hg.origin) if reach_layer != null else Hg.origin)
	var cp = c0 + ax * ax.dot(pc - c0)                       # the object's axis point level with the palm
	var o = (pc - cp); o = (o - ax * o.dot(ax))
	o = o.normalized() if o.length() > 1e-5 else ax.cross(Vector3.UP).normalized()
	var rr = float(cfg.get("object_radius_m", 0.0155)) + float(cfg.get("radius_m", 0.0047))
	var grip_pt = cp + o * rr                                # the prop's axis: against the object, on the palm side
	var pa = _v(cfg.get("prop_axis", [0, 1, 0])).normalized()
	var B = Basis(Quaternion(pa, ax))                        # prop axis -> object axis (cap end along `ax`)
	var target = Transform3D(B, grip_pt - B * (pa * float(cfg.get("grip_at_m", 0.12))))
	var cur: Transform3D = holder.global_transform
	holder.global_transform = cur.interpolate_with(target, wt)
	holder.visible = true
	if reach_layer != null and cfg.has("curl"):
		var save = {}
		for fl in reach_layer.hr["fingers"].values():
			for e in fl: save[e[0]] = C.skel.get_bone_pose_rotation(e[0])
		var th = cfg.get("thumb", [30, 30])
		reach_layer._fingers(cfg["curl"], Vector2(float(th[0]), float(th[1])))
		if wt < 1.0:
			for bi in save.keys(): C.skel.set_bone_pose_rotation(bi, (save[bi] as Quaternion).slerp(C.skel.get_bone_pose_rotation(bi), wt))
