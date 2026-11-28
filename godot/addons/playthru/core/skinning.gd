class_name PlaythruSkinning
extends RefCounted
# CPU linear-blend skinning of a fixed vertex subset (QA surface samples, clearance solves). Positions come out in
# SKELETON space (multiply by skeleton.global_transform for world): p = sum_k w_k * bone_global_pose(b_k) * bind_k * v.
# A sample point is [v_local: Vector3, binds: Array[[bone_idx, bind_pose]], weights: Array[float]].

# [bone index, bind pose] per skin bind of a skinned MeshInstance3D
static func binds(skel: Skeleton3D, mi: MeshInstance3D) -> Array:
	var out = []
	var skin: Skin = mi.skin
	for b in skin.get_bind_count():
		var bi = skin.get_bind_bone(b)
		if bi < 0: bi = skel.find_bone(skin.get_bind_name(b))
		out.append([bi, skin.get_bind_pose(b)])
	return out

static func skinned_meshes(root: Node, exclude_prefixes: Array = []) -> Array:
	var out = []
	for mi in root.find_children("*", "MeshInstance3D", true, false):
		if mi.skin == null or mi.mesh == null: continue
		var skip = false
		for pre in exclude_prefixes:
			if String(mi.name).begins_with(String(pre)): skip = true
		if not skip: out.append(mi)
	return out

# index (into binds) of the bind with the largest weight at vertex v
static func dominant(BI, BW, v: int, nb: int) -> int:
	var best = 0; var bw = -1.0
	for k in nb:
		if BW[v * nb + k] > bw: bw = BW[v * nb + k]; best = BI[v * nb + k]
	return best

static func point(V: Vector3, B: Array, BI, BW, v: int, nb: int) -> Array:
	var bs = []; var ws = []
	for k in nb:
		if BW[v * nb + k] > 0.0: bs.append(B[BI[v * nb + k]]); ws.append(BW[v * nb + k])
	return [V, bs, ws]

# Random fixed subset (seeded) of vertices whose dominant bone is in `bone_names`, at most `per_mesh` per mesh surface.
static func sample_by_bones(skel: Skeleton3D, root: Node, bone_names: Array, per_mesh: int, seed: int, exclude_prefixes: Array = []) -> Array:
	var out = []
	var rng = RandomNumberGenerator.new(); rng.seed = seed
	for mi in skinned_meshes(root, exclude_prefixes):
		var B = binds(skel, mi)
		for sidx in mi.mesh.get_surface_count():
			var arr: Array = mi.mesh.surface_get_arrays(sidx)
			var V: PackedVector3Array = arr[Mesh.ARRAY_VERTEX]
			var BI = arr[Mesh.ARRAY_BONES]; var BW = arr[Mesh.ARRAY_WEIGHTS]
			if V.is_empty() or BI == null or BI.size() == 0: continue
			var nb: int = BI.size() / V.size()
			var cand = []
			for v in V.size():
				var bi: int = B[dominant(BI, BW, v, nb)][0]
				if bi >= 0 and skel.get_bone_name(bi) in bone_names: cand.append(v)
			if cand.is_empty(): continue
			for j in min(per_mesh, cand.size()):
				var v: int = cand[rng.randi_range(0, cand.size() - 1)]
				out.append(point(V[v], B, BI, BW, v, nb))
	return out

# skeleton-space positions of the sample points in the current pose
static func skin(skel: Skeleton3D, pts: Array) -> PackedVector3Array:
	var P = PackedVector3Array(); var cache = {}
	for p in pts:
		var acc = Vector3.ZERO
		for k in p[1].size():
			var bd: Array = p[1][k]
			if not cache.has(bd[0]): cache[bd[0]] = skel.get_bone_global_pose(bd[0])
			acc += ((cache[bd[0]] as Transform3D) * (bd[1] as Transform3D) * (p[0] as Vector3)) * float(p[2][k])
		P.append(acc)
	return P
