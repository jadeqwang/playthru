extends RefCounted
# PlaythruCharacter layer "hide_bones": first-person body hiding. Inside song-time windows every skinned vertex weighted to one of the
# listed bones collapses onto that bone (its skin bind pose is scaled to ~0), so e.g. the head and the torso vanish while the arms and
# hands (other bones) stay drawn and posed: a first-person camera at the eyes sees its own hands and what they hold, not the inside of
# its own head. Vertices shared with kept bones pull in by their weight (a shoulder seam shrinks: off-screen behind a first-person
# camera). Whole meshes (e.g. hair) can be hidden too. The layer only swaps skin binds, so the skeleton, the anchors and every other
# layer are untouched (the hands still reach, hold props, cast nothing odd).
# Character config "layers" entry:
#   {"type": "hide_bones", "windows": [[t0, t1], ...],
#    "bones": ["Head", "Neck", "Spine2"],          exact bone names
#    "prefixes": ["Spring_Hair"],                  bone-name prefixes (spring chains under the head ...)
#    "meshes": ["hair"]}                           MeshInstance3D name prefixes hidden in the windows
var C
var windows: Array = []
var entries: Array = []      # [Skin (own copy), [[bind index, original bind pose], ...]]
var meshes: Array = []
var on := false

func setup(character, block: Dictionary) -> void:
	C = character
	for w in block.get("windows", []): windows.append(Vector2(float(C._ref(w[0])), float(C._ref(w[1]))))
	var names := {}
	for b in block.get("bones", []): names[String(b)] = true
	var pref: Array = block.get("prefixes", [])
	var mpref: Array = block.get("meshes", [])
	var n_b := 0
	for mi in C.model.find_children("*", "MeshInstance3D", true, false):
		for p in mpref:
			if String(mi.name).begins_with(String(p)): meshes.append(mi)
		if mi.skin == null: continue
		var sk: Skin = mi.skin.duplicate(); mi.skin = sk   # own copy: other instances of the model keep their binds
		var lst := []
		for i in sk.get_bind_count():
			var bn := String(sk.get_bind_name(i))
			if bn == "":
				var bb := sk.get_bind_bone(i)
				bn = String(C.skel.get_bone_name(bb)) if bb >= 0 else ""
			var hit = names.has(bn)
			for p in pref:
				if bn.begins_with(String(p)): hit = true
			if hit: lst.append([i, sk.get_bind_pose(i)])
		if not lst.is_empty(): entries.append([sk, lst]); n_b += lst.size()
	print("[playthru hide_bones %s] %d binds, %d meshes, %d windows" % [C.id, n_b, meshes.size(), windows.size()])

func active(t: float) -> bool:
	for w in windows:
		if t >= w.x and t < w.y: return true
	return false

func pose(t: float) -> void:
	var want := active(t)
	if want == on: return
	on = want
	var S := Transform3D(Basis().scaled(Vector3.ONE * 1e-4), Vector3.ZERO)
	for e in entries:
		for b in e[1]: (e[0] as Skin).set_bind_pose(int(b[0]), S * (b[1] as Transform3D) if on else (b[1] as Transform3D))
	for mi in meshes: mi.visible = not on
