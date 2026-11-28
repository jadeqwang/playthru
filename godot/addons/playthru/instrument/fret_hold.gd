class_name PlaythruFretHold
extends RefCounted
# ONE static chord hand, held rigidly on the neck for the whole shot (a game-world simplification that reads fine).
# Config (instrument "fret_hold" block): {"pose": "<pose json>", "apply": true|false}. apply false = QA sample points only
# (dump before/after comparisons), the pose is never touched.
# Pose json (solved offline on the skinned hand mesh, engine-neutral; frame = instrument local, +X headstock, +Y bass, +Z top):
#   side "Left", hand {q [x,y,z,w] Hand bone global rotation relative to the instrument, p [x,y,z] wrist}, elbow_pole [x,y,z],
#   bones {finger bone: local rotation [x,y,z,w]}, sample_pts [{label, bones[], off[[x,y,z]], w[]}] (QA, LBS),
#   optional chord, guitar, targets, thumb_style, cam_x (close-up camera centre along the neck).
# Per pose: wrist = instrument * hand.p (arm IK, elbow pole = instrument * elbow_pole), Hand basis = instrument basis * hand.q
# (forearm takes half the roll), finger bones = stored local rotations. Runs AFTER the hands layer.
var I                           # the PlaythruInstrument
var on := false
var P := {}
var side := "Left"
var hand_q := Quaternion()
var hand_p := Vector3.ZERO
var pole := Vector3.ZERO
var bones := {}                 # bone idx -> Quaternion (local)
var pts := []                   # [[label, [bone idx...], [Vector3 off...], [w...]]...]
var labels := PackedStringArray()

# returns false when there is no pose file (the instrument then drops this object)
func load_cfg(instrument, fcfg: Dictionary, base_dir: String) -> bool:
	var pf = String(fcfg.get("pose", ""))
	if pf == "": return false
	if not (pf.is_absolute_path() or pf.begins_with("res://") or pf.begins_with("user://")): pf = base_dir.path_join(pf).simplify_path()
	if not FileAccess.file_exists(pf):
		print("[playthru fret hold] no pose file " + pf); return false
	setup(instrument, JSON.parse_string(FileAccess.get_file_as_string(pf)), bool(fcfg.get("apply", true)))
	return true

func setup(instrument, pose: Dictionary, apply: bool) -> void:
	I = instrument; P = pose; on = apply; side = String(P.get("side", "Left"))
	hand_q = Quaternion(P["hand"]["q"][0], P["hand"]["q"][1], P["hand"]["q"][2], P["hand"]["q"][3]).normalized()
	var p: Array = P["hand"]["p"]; hand_p = Vector3(p[0], p[1], p[2])
	var e: Array = P["elbow_pole"]; pole = Vector3(e[0], e[1], e[2])
	for bn in P.get("bones", {}).keys():
		var b: int = I.skel.find_bone(bn)
		if b < 0: continue
		var r: Array = P["bones"][bn]; bones[b] = Quaternion(r[0], r[1], r[2], r[3]).normalized()
	for sp in P.get("sample_pts", []):
		var bi = []; var offs = []; var ws = []
		for k in sp["bones"].size():
			bi.append(I.skel.find_bone(sp["bones"][k])); var o: Array = sp["off"][k]; offs.append(Vector3(o[0], o[1], o[2])); ws.append(float(sp["w"][k]))
		pts.append([sp["label"], bi, offs, ws]); labels.append(sp["label"])
	print("[playthru fret hold %s] %s: %s (%d QA points)" % [I.C.id, "ON" if on else "qa-only", P.get("chord", "?"), pts.size()])

func cam_x() -> float:
	return float(P.get("cam_x", 0.4))

func pose(_t: float) -> void:
	if not on: return
	var G: Transform3D = I.skel.global_transform.affine_inverse() * I.prop.global_transform
	G = Transform3D(G.basis.orthonormalized(), G.origin)
	I.arm_ik(side, G * hand_p, G * pole)
	I.set_hand(side, G.basis * Basis(hand_q), 0.5)
	for b in bones.keys(): I.skel.set_bone_pose_rotation(b, bones[b])

func sample_world() -> PackedVector3Array:
	var out = PackedVector3Array(); var gx: Transform3D = I.skel.global_transform; var cache = {}
	for sp in pts:
		var acc = Vector3.ZERO
		for k in sp[1].size():
			var b: int = sp[1][k]
			if b < 0: continue
			if not cache.has(b): cache[b] = I.skel.get_bone_global_pose(b)
			acc += ((cache[b] as Transform3D) * (sp[2][k] as Vector3)) * float(sp[3][k])
		out.append(gx * acc)
	return out

# character "extra.fret" block for the pose dump
func dump_extra() -> Dictionary:
	return {"on": on, "labels": labels, "chord": P.get("chord", ""), "guitar": P.get("guitar", ""), "targets": P.get("targets", {}),
		"thumb_style": P.get("thumb_style", ""), "side": side}
