extends RefCounted
# Procedural test content (no assets): a 1.6 m Mixamo-named skeleton (fingers, Spring_* hair chain, a Spring_Cap1 head prop)
# skinned to one box per bone (rigid weights, vertex colours), plus walk clips built from sine curves.
# Character faces +Z, its left is +X, rest rotations identity.

const BONES = [
	# name, parent, offset from parent (m)
	["Hips", "", Vector3(0, 0.92, 0)],
	["Spine", "Hips", Vector3(0, 0.08, 0)], ["Spine1", "Spine", Vector3(0, 0.10, 0)], ["Spine2", "Spine1", Vector3(0, 0.10, 0)],
	["Neck", "Spine2", Vector3(0, 0.15, 0)], ["Head", "Neck", Vector3(0, 0.08, 0)], ["HeadTop_End", "Head", Vector3(0, 0.19, 0)],
	["Spring_HairBack1", "Head", Vector3(0, 0.08, -0.09)], ["Spring_HairBack2", "Spring_HairBack1", Vector3(0, -0.07, -0.02)],
	["Spring_Cap1", "Head", Vector3(0, 0.16, 0.0)],
	["LeftUpLeg", "Hips", Vector3(0.09, -0.05, 0)], ["LeftLeg", "LeftUpLeg", Vector3(0, -0.40, 0.01)], ["LeftFoot", "LeftLeg", Vector3(0, -0.38, -0.01)],
	["LeftToeBase", "LeftFoot", Vector3(0, -0.06, 0.12)], ["LeftToe_End", "LeftToeBase", Vector3(0, 0, 0.06)],
]

static func _arm(side: String, sx: float) -> Array:
	var s = side
	var out = [[s + "Shoulder", "Spine2", Vector3(0.05 * sx, 0.12, 0)], [s + "Arm", s + "Shoulder", Vector3(0.11 * sx, 0, 0)],
		[s + "ForeArm", s + "Arm", Vector3(0.25 * sx, -0.08, 0)], [s + "Hand", s + "ForeArm", Vector3(0.23 * sx, -0.07, 0)]]
	var fingers = {"Thumb": Vector3(0.025 * sx, -0.01, 0.03), "Index": Vector3(0.085 * sx, -0.01, 0.025), "Middle": Vector3(0.09 * sx, -0.01, 0.005),
		"Ring": Vector3(0.085 * sx, -0.01, -0.015), "Pinky": Vector3(0.075 * sx, -0.01, -0.033)}
	for f in fingers.keys():
		var par = s + "Hand"
		for j in [1, 2, 3]:
			var off: Vector3 = fingers[f] if j == 1 else Vector3(0.028 * sx, 0, 0.004 if f == "Thumb" else 0.0)
			out.append([s + "Hand" + f + str(j), par, off]); par = s + "Hand" + f + str(j)
	return out

static func bone_list() -> Array:
	var L = BONES.duplicate()
	for b in BONES:
		if String(b[0]).begins_with("Left"):
			L.append([String(b[0]).replace("Left", "Right"), String(b[1]).replace("Left", "Right"), Vector3(-b[2].x, b[2].y, b[2].z)])
	L += _arm("Left", 1.0) + _arm("Right", -1.0)
	return L

# model root -> Armature -> Skeleton3D -> MeshInstance3D "body" (skinned)
static func build() -> Node3D:
	var root = Node3D.new(); root.name = "model"
	var arm = Node3D.new(); arm.name = "Armature"; root.add_child(arm)
	var sk = Skeleton3D.new(); sk.name = "Skeleton3D"; arm.add_child(sk)
	var L = bone_list()
	for b in L:
		var i = sk.add_bone(b[0])
		if b[1] != "": sk.set_bone_parent(i, sk.find_bone(b[1]))
		sk.set_bone_rest(i, Transform3D(Basis(), b[2]))
	sk.reset_bone_poses()
	var skin = Skin.new()
	for i in sk.get_bone_count(): skin.add_named_bind(sk.get_bone_name(i), sk.get_bone_global_rest(i).affine_inverse())
	var V = PackedVector3Array(); var N = PackedVector3Array(); var CO = PackedColorArray(); var BI = PackedInt32Array(); var BW = PackedFloat32Array()
	var IDX = PackedInt32Array()
	for i in sk.get_bone_count():
		var nm = sk.get_bone_name(i)
		var a: Vector3 = sk.get_bone_global_rest(i).origin
		var kids = sk.get_bone_children(i)
		if kids.is_empty(): continue
		var b: Vector3 = sk.get_bone_global_rest(kids[0]).origin
		if nm == "Head": b = sk.get_bone_global_rest(sk.find_bone("HeadTop_End")).origin
		var r = 0.012 if nm.contains("Hand") and nm != "LeftHand" and nm != "RightHand" else (0.09 if nm.begins_with("Spine") or nm == "Hips" else 0.05)
		if nm == "Head": r = 0.09
		if nm.ends_with("Hand"): r = 0.035
		var col = Color(0.85, 0.66, 0.52) if nm.contains("Hand") or nm == "Head" or nm == "Neck" else Color(0.2, 0.35, 0.7)
		_box(V, N, CO, BI, BW, IDX, a, b, r, i, col)
	var arr = []; arr.resize(Mesh.ARRAY_MAX)
	arr[Mesh.ARRAY_VERTEX] = V; arr[Mesh.ARRAY_NORMAL] = N; arr[Mesh.ARRAY_COLOR] = CO; arr[Mesh.ARRAY_BONES] = BI; arr[Mesh.ARRAY_WEIGHTS] = BW
	arr[Mesh.ARRAY_INDEX] = IDX
	var m = ArrayMesh.new(); m.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arr)
	var mat = StandardMaterial3D.new(); mat.vertex_color_use_as_albedo = true; m.surface_set_material(0, mat)
	var mi = MeshInstance3D.new(); mi.name = "body"; mi.mesh = m; mi.skin = skin
	sk.add_child(mi); mi.skeleton = NodePath("..")
	return root

static func _box(V, N, CO, BI, BW, IDX, a: Vector3, b: Vector3, r: float, bone: int, col: Color) -> void:
	var ax = b - a
	if ax.length() < 1e-4: ax = Vector3.UP * 0.02
	var u = ax.normalized()
	var p = (Vector3.FORWARD if abs(u.dot(Vector3.FORWARD)) < 0.9 else Vector3.RIGHT).cross(u).normalized()
	var q = u.cross(p).normalized()
	var corners = []
	for e in [a, a + ax]:
		for s in [[-1, -1], [1, -1], [1, 1], [-1, 1]]: corners.append(e + p * r * s[0] + q * r * s[1])
	var faces = [[0, 1, 2, 3], [7, 6, 5, 4], [0, 4, 5, 1], [1, 5, 6, 2], [2, 6, 7, 3], [3, 7, 4, 0]]
	var c0 = (a + b) * 0.5
	for f in faces:
		var base = V.size()
		for k in f:
			V.append(corners[k]); N.append((corners[k] - c0).normalized()); CO.append(col)
			BI.append_array([bone, 0, 0, 0]); BW.append_array([1.0, 0.0, 0.0, 0.0])
		IDX.append_array([base, base + 1, base + 2, base, base + 2, base + 3])

# walk clip on "Armature/Skeleton3D:<bone>" tracks: hips travel `speed` m/s along +Z with a small bob, legs swing, arms hang
static func walk(length: float, speed: float, fps: float = 30.0) -> Animation:
	var a = Animation.new(); a.length = length
	var sp = "Armature/Skeleton3D:"
	var th = a.add_track(Animation.TYPE_POSITION_3D); a.track_set_path(th, sp + "Hips")
	var legs = {}
	for s in ["Left", "Right"]:
		for b in ["UpLeg", "Leg", "Arm", "ForeArm"]:
			var tr = a.add_track(Animation.TYPE_ROTATION_3D); a.track_set_path(tr, sp + s + b); legs[s + b] = tr
	var n = int(length * fps) + 1
	for k in n:
		var t = k / fps
		var ph = TAU * 1.8 * t
		a.position_track_insert_key(th, t, Vector3(0, 0.92 + 0.015 * cos(2.0 * ph), speed * t))
		for s in ["Left", "Right"]:
			var sg = 1.0 if s == "Left" else -1.0
			a.rotation_track_insert_key(legs[s + "UpLeg"], t, Quaternion(Vector3.RIGHT, -0.35 * sg * sin(ph)))
			a.rotation_track_insert_key(legs[s + "Leg"], t, Quaternion(Vector3.RIGHT, 0.25 + 0.25 * max(0.0, sg * sin(ph + 1.2))))
			a.rotation_track_insert_key(legs[s + "Arm"], t, Quaternion(Vector3.FORWARD, sg * 0.9) * Quaternion(Vector3.RIGHT, 0.2 * sg * sin(ph)))
			a.rotation_track_insert_key(legs[s + "ForeArm"], t, Quaternion(Vector3.UP, 0.3 * sg))
	return a
