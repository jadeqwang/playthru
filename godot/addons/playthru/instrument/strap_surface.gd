class_name PlaythruStrapSurface
extends RefCounted
# Instrument strap that lies ON the skinned body surface (continuous envelope, edge conform, push-out on body contact, taut free
# spans), with Godot built-ins doing the heavy parts:
#   surface   torso sub-meshes (faces whose 3 vertices are dominated by SURF_BONES: no arms) sharing the body's Skin; skinned per pose
#             by MeshInstance3D.bake_mesh_from_current_skeleton_pose() (C++), plus area-uniform triangle samples (VOX 6 mm, LCG)
#             for the signed distance (1/d-weighted plane distance to the 4 nearest samples, hash grid CELL)
#   casts     "outermost surface point along a ray" = TriangleMesh.intersect_segment from outside in (C++ BVH) over the skinned torso
#             faces; a ray bundle (centre + rings of RAYS rays) with a rolled-ball envelope max(s - e^2 / 2Rb) keeps it continuous
#   path      shoulder arc in the sagittal plane, back helix to a fixed exit azimuth, straight free spans to the strap buttons,
#             smoothing + push-out only on the body-contact part, edge vertices conform EDGE_MAX at most
# NEEDS A RENDERER: under --headless the dummy RenderingServer registers no skins and the bake fails (run dumps windowed).
# Parameters (instrument config strap.surface {...}) override the vars below by name; exclude = mesh name prefixes to skip.
# QA: gaps(points) gives the signed gap (+ outside) of any points (the simple ribbon too) -> dump props.<id>.strap.
# Phase 2: compare against a Jolt soft-body / cloth strap (Principle 1) and drop this if it holds up.
var I                            # the PlaythruInstrument (I.C = its character)
var EXCLUDE = []
var SURF_BONES = ["Hips", "Spine", "Spine1", "Spine2", "Neck", "LeftShoulder", "RightShoulder"]
var SH_LERP = 0.4
var PHI_B = 165.0
var EXIT_DPSI = 0.35
var EDGE_MAX = 0.03
var NEAR = 0.03
var OFF = 0.004
var HALFW = 0.0225
var NS = 64
var ITER = 24
var CELL = 0.025
var VOX = 0.006
var COLOR = Color("9a7a52")
var RINGS = [1, 2]               # ray bundle: centre + RAYS rays on rings of radius r * ring (rolled-ball envelope over their hits)
var RAYS = 8
var RAD_MIN = 0.2               # push-out / edge conform only off skin facing outward from the torso axis
var EDGE_BAND = 0.06              # push-out weight ramp width (fraction of strap length) at the ends of the body-contact part
var subs = []                   # [MeshInstance3D (hidden torso copy sharing the skin)]
var K = Transform3D()           # skeleton space <- torso mesh local space (all subs share it; checked at setup)
var Kw = Transform3D()          # world <- torso mesh local (this pose)
var s_idx = PackedInt32Array()  # sample -> 3 vertex indices (into the concatenated baked vertex arrays)
var s_w = PackedFloat32Array()  # sample -> 3 barycentric weights
var SP = PackedVector3Array()   # sample positions / normals (mesh-local, this pose)
var SN = PackedVector3Array()
var grid = {}
var tri = TriangleMesh.new()
var surf_key = -1e9             # pose key the surface was built for
var mi: MeshInstance3D = null   # the ribbon
var stats = {"builds": 0, "ms": 0.0, "brute": 0}
var enabled = true              # false: surface only (QA gaps of the old strap)

func setup(instrument, opts: Dictionary = {}) -> void:
	I = instrument
	for k in opts.keys(): set(k, opts[k])
	var rnd_seed = [4242]
	var first = true
	var nvert = 0
	for src in I.C.model.find_children("*", "MeshInstance3D", true, false):
		if src.skin == null or _excluded(String(src.name)): continue
		var skin: Skin = src.skin
		var bind_bone = []
		for b in skin.get_bind_count():
			var bi = skin.get_bind_bone(b)
			if bi < 0: bi = I.skel.find_bone(skin.get_bind_name(b))
			bind_bone.append(I.skel.get_bone_name(bi) if bi >= 0 else "")
		var sub = ArrayMesh.new()
		for sidx in src.mesh.get_surface_count():
			var arr: Array = src.mesh.surface_get_arrays(sidx)
			var V: PackedVector3Array = arr[Mesh.ARRAY_VERTEX]; var N: PackedVector3Array = arr[Mesh.ARRAY_NORMAL]
			var BI = arr[Mesh.ARRAY_BONES]; var BW = arr[Mesh.ARRAY_WEIGHTS]; var IDX: PackedInt32Array = arr[Mesh.ARRAY_INDEX]
			if N.is_empty() or IDX.is_empty(): continue
			var nb: int = BI.size() / V.size()
			var inset = PackedByteArray(); inset.resize(V.size())
			for v in V.size():
				var best = 0; var bw = -1.0
				for k in nb:
					if BW[v * nb + k] > bw: bw = BW[v * nb + k]; best = BI[v * nb + k]
				inset[v] = 1 if bind_bone[best] in SURF_BONES else 0
			var loc = PackedInt32Array(); loc.resize(V.size()); loc.fill(-1)
			var vi = PackedInt32Array(); var idx2 = PackedInt32Array()
			var smp = PackedInt32Array(); var sw = PackedFloat32Array(); var seen = {}
			for f in range(0, IDX.size() - 2, 3):
				var v0 = IDX[f]; var v1 = IDX[f + 1]; var v2 = IDX[f + 2]
				if not (inset[v0] and inset[v1] and inset[v2]): continue
				var ll = []
				for v in [v0, v1, v2]:
					if loc[v] < 0: loc[v] = vi.size(); vi.append(v)
					ll.append(loc[v])
				idx2.append(ll[0]); idx2.append(ll[1]); idx2.append(ll[2])
				for j in 3:
					var p: Vector3 = V[[v0, v1, v2][j]]
					var key = Vector3i(roundi(p.x / VOX), roundi(p.y / VOX), roundi(p.z / VOX))
					if not seen.has(key):
						seen[key] = true; smp.append(nvert + ll[j]); smp.append(nvert + ll[j]); smp.append(nvert + ll[j]); sw.append(1.0); sw.append(0.0); sw.append(0.0)
				var a: Vector3 = V[v0]; var e1: Vector3 = V[v1] - a; var e2: Vector3 = V[v2] - a
				var ns = 0.5 * e1.cross(e2).length() / (VOX * VOX)
				var nsi = int(floor(ns)) + (1 if _rnd(rnd_seed) < ns - floor(ns) else 0)
				for k in nsi:
					var u = _rnd(rnd_seed); var w = _rnd(rnd_seed)
					if u + w > 1.0: u = 1.0 - u; w = 1.0 - w
					smp.append(nvert + ll[0]); smp.append(nvert + ll[1]); smp.append(nvert + ll[2]); sw.append(1.0 - u - w); sw.append(u); sw.append(w)
			if vi.is_empty(): continue
			var a2 = []; a2.resize(Mesh.ARRAY_MAX)
			var V2 = PackedVector3Array(); var N2 = PackedVector3Array(); var B2 = PackedInt32Array(); var W2 = PackedFloat32Array()
			for v in vi:
				V2.append(V[v]); N2.append(N[v])
				for k in nb: B2.append(BI[v * nb + k]); W2.append(BW[v * nb + k])
			a2[Mesh.ARRAY_VERTEX] = V2; a2[Mesh.ARRAY_NORMAL] = N2; a2[Mesh.ARRAY_BONES] = B2; a2[Mesh.ARRAY_WEIGHTS] = W2; a2[Mesh.ARRAY_INDEX] = idx2
			sub.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, a2, [], {}, Mesh.ARRAY_FLAG_USE_8_BONE_WEIGHTS if nb == 8 else 0)
			s_idx.append_array(smp); s_w.append_array(sw); nvert += vi.size()
		if sub.get_surface_count() == 0: continue
		# hidden from every camera by render layers (an invisible MeshInstance3D does not register its skin for baking)
		var m = MeshInstance3D.new(); m.name = String(src.name) + "_strapsurf"; m.mesh = sub; m.skin = src.skin; m.layers = 0
		m.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF; m.skeleton = src.skeleton; m.transform = src.transform
		src.get_parent().add_child(m)
		var Km = I.skel.global_transform.affine_inverse() * m.global_transform
		if first: K = Km; first = false
		elif not Km.is_equal_approx(K): push_warning("playthru strap surface: torso meshes in different frames (%s): using the first" % m.name)
		subs.append(m)
	mi = MeshInstance3D.new(); mi.name = "strap_surface"; mi.top_level = true
	var sm = StandardMaterial3D.new(); sm.albedo_color = COLOR; sm.roughness = 0.8; sm.cull_mode = BaseMaterial3D.CULL_DISABLED
	mi.material_override = sm
	I.add_child(mi)
	print("[playthru strap surface %s] surface: %d samples on %d skinned torso vertices (%d sub-meshes)" % [I.C.id, s_w.size() / 3, nvert, subs.size()])

static func _rnd(st: Array) -> float:
	# the reference LCG (seed * 1664525 + 1013904223 mod 2^32) / 2^32
	st[0] = (int(st[0]) * 1664525 + 1013904223) & 0xFFFFFFFF
	return float(st[0]) / 4294967296.0

# ---------------------------------------------------------------- surface (once per pose)
func surface(key: float) -> void:
	if key == surf_key: return
	surf_key = key
	var t0 = Time.get_ticks_usec()
	var allV = PackedVector3Array(); var allN = PackedVector3Array(); var faces = PackedVector3Array()
	for m in subs:
		var bm: ArrayMesh = m.bake_mesh_from_current_skeleton_pose()
		if bm == null:
			push_error("playthru strap surface: bake failed (headless? the dummy renderer has no skins): strap surface empty"); continue
		for sidx in bm.get_surface_count():
			var arr: Array = bm.surface_get_arrays(sidx)
			allV.append_array(arr[Mesh.ARRAY_VERTEX]); allN.append_array(arr[Mesh.ARRAY_NORMAL])
		faces.append_array(bm.get_faces())
	tri.create_from_faces(faces)
	var n = s_w.size() / 3
	SP.resize(n); SN.resize(n)
	grid = {}
	for s in n:
		var i0 = s_idx[s * 3]; var w0 = s_w[s * 3]
		var p: Vector3; var q: Vector3
		if w0 >= 1.0:
			p = allV[i0]; q = allN[i0]
		else:
			var i1 = s_idx[s * 3 + 1]; var i2 = s_idx[s * 3 + 2]; var w1 = s_w[s * 3 + 1]; var w2 = s_w[s * 3 + 2]
			p = allV[i0] * w0 + allV[i1] * w1 + allV[i2] * w2; q = allN[i0] * w0 + allN[i1] * w1 + allN[i2] * w2
		SP[s] = p; SN[s] = q.normalized()
		var ck = Vector3i(floori(p.x / CELL), floori(p.y / CELL), floori(p.z / CELL))
		if grid.has(ck): grid[ck].append(s)
		else: grid[ck] = [s]
	Kw = I.skel.global_transform * K
	stats["builds"] += 1; stats["ms"] += (Time.get_ticks_usec() - t0) / 1000.0

# signed distance of p (mesh-local) to the skinned surface (+ outside), local normal, distance to the nearest sample
# (reference sdf; searched 3x3x3 cells then 5x5x5; beyond that dist is reported as >= 2.5 cells, d = dist: only used far from the skin)
func sdf(p: Vector3) -> Array:
	var bd = [1e9, 1e9, 1e9, 1e9]; var bi = [-1, -1, -1, -1]
	var c = Vector3i(floori(p.x / CELL), floori(p.y / CELL), floori(p.z / CELL))
	for rad in [1, 2]:
		for a in range(-rad, rad + 1):
			for b in range(-rad, rad + 1):
				for e in range(-rad, rad + 1):
					if rad == 2 and abs(a) < 2 and abs(b) < 2 and abs(e) < 2: continue
					var L = grid.get(c + Vector3i(a, b, e))
					if L == null: continue
					for i in L:
						var d2 = p.distance_squared_to(SP[i])
						if d2 < bd[3]:
							var k = 3
							while k > 0 and bd[k - 1] > d2:
								bd[k] = bd[k - 1]; bi[k] = bi[k - 1]; k -= 1
							bd[k] = d2; bi[k] = i
		if bi[3] >= 0 and bd[0] <= CELL * CELL: break
	if bi[0] < 0:
		stats["brute"] += 1
		return [2.5 * CELL, Vector3.UP, 2.5 * CELL]
	var ws = 0.0; var d = 0.0; var nn = Vector3.ZERO
	for k in 4:
		if bi[k] < 0: continue
		var w = 1.0 / (sqrt(bd[k]) + 1e-3); ws += w
		d += w * (p - SP[bi[k]]).dot(SN[bi[k]]); nn += w * SN[bi[k]]
	return [d / ws, nn.normalized(), sqrt(bd[0])]

# outermost skinned-torso point along p + s*dir, s in [smin, smax] (rolled-ball envelope over a 5-ray bundle), returned ON the ray + OFF
func cast_outer(p: Vector3, dir: Vector3, r: float = 0.012, smin: float = -0.6, smax: float = 0.6) -> Vector3:
	var u = dir.cross(Vector3.UP if abs(dir.y) < 0.9 else Vector3.RIGHT).normalized(); var v = dir.cross(u)
	var Rb = 1.5 * r; var bs = -1e9
	var offs = [Vector3.ZERO]
	for ring in RINGS:
		for k in RAYS:
			var a = TAU * (k + 0.5 * (ring - 1)) / RAYS
			offs.append((u * cos(a) + v * sin(a)) * r * float(ring))
	for e in offs:
		var hit = tri.intersect_segment(p + e + dir * smax, p + e + dir * smin)
		if hit.is_empty(): continue
		var s = ((hit["position"] as Vector3) - p).dot(dir)
		var val = s - (e as Vector3).length_squared() / (2.0 * Rb)
		if val > bs: bs = val
	if bs < -1e8: return cast_outer(p, dir, r * 2.0, smin, smax) if r < 0.05 else p
	return p + dir * (bs + OFF)

static func _resample(pts: Array, n: int) -> Array:
	var L = [0.0]
	for i in range(1, pts.size()): L.append(L[i - 1] + (pts[i] as Vector3).distance_to(pts[i - 1]))
	var out = []
	for k in n:
		var s = L[L.size() - 1] * k / (n - 1); var i = 1
		while i < L.size() - 1 and L[i] < s: i += 1
		var u = (s - L[i - 1]) / max(L[i] - L[i - 1], 1e-9)
		out.append((pts[i - 1] as Vector3).lerp(pts[i], clamp(u, 0.0, 1.0)))
	return out

# ---------------------------------------------------------------- the strap (T = character torso frame in skeleton space)
func build(t: float, T_skel: Transform3D) -> void:
	if not I.gpts.has("strap_top") or not I.gpts.has("strap_bottom"): return
	surface(t)
	var Ki = K.affine_inverse()
	var T = Ki * T_skel; var Ti = T.affine_inverse()
	var X = T.basis.x.normalized(); var Y = T.basis.y.normalized(); var Zf = T.basis.z.normalized()
	ax_o = T.origin; ax_y = Y
	var gxi = Kw.affine_inverse()
	var A: Vector3 = gxi * I.point("strap_top"); var Bp: Vector3 = gxi * I.point("strap_bottom")
	var J = func(n): return Ki * I.C.gp(I.bidx[n]).origin
	var shT: Vector3 = Ti * (J.call("LeftShoulder") as Vector3).lerp(J.call("LeftArm"), SH_LERP)
	var s1T: Vector3 = Ti * J.call("Spine1"); var spT: Vector3 = Ti * J.call("Spine")
	gate_y = s1T.y
	var xs = shT.x; var BpT = Ti * Bp
	var fz = (Ti * cast_outer(T * Vector3(0, s1T.y, 0), Zf)).z; var bz = (Ti * cast_outer(T * Vector3(0, s1T.y, 0), -Zf)).z; var zc = (fz + bz) / 2.0
	# (b) shoulder arc, centre 12 cm under the shoulder line
	var C = T * Vector3(xs, shT.y - 0.12, zc); var arc = []
	for k in 37:
		var ph = deg_to_rad(-40.0 + (PHI_B + 40.0) * k / 36.0)
		var d = (Y * sin(ph) + Zf * cos(ph)).normalized()
		arc.append({"ph": ph, "d": d, "s": cast_outer(C, d, 0.012, 0.0, 0.22)})
	var i0 = 0
	while i0 < arc.size() and arc[i0]["ph"] < PI / 2: i0 += 1
	var gs = func(a, tgt): return ((tgt as Vector3) - (a["s"] as Vector3)).dot(a["d"])
	while i0 > 0 and gs.call(arc[i0], A) < 0.0: i0 -= 1
	var front = null
	if i0 + 1 < arc.size() and gs.call(arc[i0], A) >= 0.0 and gs.call(arc[i0 + 1], A) < 0.0:
		var g0: float = gs.call(arc[i0], A); var g1: float = gs.call(arc[i0 + 1], A)
		front = (arc[i0]["s"] as Vector3).lerp(arc[i0 + 1]["s"], g0 / (g0 - g1))
	# (c) back helix from the arc's back end round the right flank, fixed exit azimuth before the end pin, then straight to the pin
	var last: Vector3 = Ti * arc[arc.size() - 1]["s"]; var y0 = last.y; var yE = max(BpT.y + 0.04, spT.y - 0.10)
	var psi0 = atan2(last.x, -(last.z - zc)); var psi1 = -PI * 0.75
	var psiB = atan2(BpT.x, -(BpT.z - zc)); var psiE = min(psi0, max(psi1, psiB + EXIT_DPSI))
	var hel = []
	for k in range(1, 41):
		var ps = psi0 + (psiE - psi0) * k / 40.0; var u = (ps - psi0) / (psi1 - psi0); var y = y0 + (yE - y0) * min(1.0, u * 1.25)
		var d = (X * sin(ps) - Zf * cos(ps)).normalized()
		hel.append(cast_outer(T * Vector3(0, y, zc), d, 0.012, 0.0, 0.30))
	var pts = [A]
	if front != null:
		pts.append(front)
		for i in range(i0 + 1, arc.size()): pts.append(arc[i]["s"])
	else:
		for i in range(i0, arc.size()): pts.append(arc[i]["s"])
	pts.append_array(hel); pts.append(Bp)
	var R = _resample(pts, NS)
	# only the body-contact part (front tangent point .. back exit point, +-2 cm) is pushed out; the free spans stay straight (taut)
	var cum = [0.0]
	for i in range(1, pts.size()): cum.append(cum[i - 1] + (pts[i] as Vector3).distance_to(pts[i - 1]))
	var tot: float = cum[cum.size() - 1]
	var f0 = (cum[1] - 0.02) / tot; var f1 = (cum[cum.size() - 2] + 0.02) / tot
	# push-out weight ramps over EDGE_BAND of the strap length at both ends of the contact part instead of an on/off switch:
	# a sample crossing f1 from frame to frame jumped 1-2 cm (seen on a loose shirt flank, strap jitter p95 15 m/s2)
	var on = []
	for i in NS:
		var f = float(i) / (NS - 1)
		on.append(_smooth01((f - f0) / EDGE_BAND + 0.5) * _smooth01((f1 - f) / EDGE_BAND + 0.5))
	var shTop: Vector3 = arc[18]["s"]; var ish = 1
	for i in range(1, NS - 1):
		if (R[i] as Vector3).distance_squared_to(shTop) < (R[ish] as Vector3).distance_squared_to(shTop): ish = i
	var pc = X.dot(shTop)
	for it in ITER:
		for i in range(1, NS - 1): R[i] = (R[i] as Vector3).lerp(((R[i - 1] as Vector3) + (R[i + 1] as Vector3)) * 0.5, 0.35)
		R[ish] = (R[ish] as Vector3) + X * (pc - X.dot(R[ish]))
		_push(R, on)
	R = _resample(R, NS)
	for it in 4: _push(R, on)
	# normals: surface normal near the skin, radial from the spine axis in free air; smoothed along the strap
	var ax0 = T.origin; var Nn = []
	for i in NS:
		var q = sdf(R[i]); var rad: Vector3 = (R[i] as Vector3) - ax0; rad = (rad - Y * rad.dot(Y)).normalized()
		var w = clamp((float(q[2]) - 0.02) / 0.04, 0.0, 1.0)
		Nn.append((q[1] as Vector3).lerp(rad, w).normalized())
	for pass_ in 3:
		for i in range(1, NS - 1): Nn[i] = ((Nn[i - 1] as Vector3) + (Nn[i] as Vector3) * 2.0 + (Nn[i + 1] as Vector3)).normalized()
	var rows = []; var nr = []
	for i in NS:
		var tg = ((R[min(i + 1, NS - 1)] as Vector3) - (R[max(i - 1, 0)] as Vector3)).normalized()
		var n: Vector3 = Nn[i]; n = (n - tg * n.dot(tg)).normalized()
		var sd = tg.cross(n).normalized() * HALFW
		rows.append([(R[i] as Vector3) - sd, R[i], (R[i] as Vector3) + sd]); nr.append(n)
	# edges conform across the width (moved out along the local normal, blurred along the strap, max EDGE_MAX); centre row stays
	var disp = []
	for i in NS: disp.append([Vector3.ZERO, Vector3.ZERO, Vector3.ZERO])
	for i in range(1, NS - 1):
		if on[i] <= 0.0: continue
		for j in [0, 2]:
			var q = sdf(rows[i][j])
			if float(q[0]) < 0.5 * OFF and float(q[2]) < NEAR and _radial_ok(rows[i][j], q[1]): disp[i][j] = (q[1] as Vector3) * (min(EDGE_MAX, 0.5 * OFF - float(q[0])) * on[i])
	for i in range(1, NS - 1):
		for j in [0, 2]:
			var acc = Vector3.ZERO; var c = 0
			for k in range(-2, 3):
				var i2 = i + k
				if i2 < 1 or i2 > NS - 2: continue
				acc += disp[i2][j]; c += 1
			acc /= c
			if acc.length_squared() < (disp[i][j] as Vector3).length_squared(): acc = disp[i][j]
			rows[i][j] = (rows[i][j] as Vector3) + acc
	# ribbon mesh (world) + QA rows
	var im = ImmediateMesh.new(); im.surface_begin(Mesh.PRIMITIVE_TRIANGLES)
	var nb = Kw.basis.inverse().transposed()
	for i in NS - 1:
		for j in 2:
			for vv in [[i, j], [i, j + 1], [i + 1, j], [i, j + 1], [i + 1, j + 1], [i + 1, j]]:
				im.surface_set_normal((nb * (nr[vv[0]] as Vector3)).normalized())
				im.surface_add_vertex(Kw * (rows[vv[0]][vv[1]] as Vector3))
	im.surface_end()
	mi.mesh = im; mi.global_transform = Transform3D()
	var P = PackedVector3Array(); var G = PackedFloat32Array()
	for i in NS:
		for j in 3:
			var p: Vector3 = rows[i][j]; P.append(Kw * p)
			var q = sdf(p); G.append(float(q[0]) if float(q[2]) < NEAR else float(q[2]))
	I.strap_rows = 3; I.strap_pos = P; I.strap_gap = G

func _push(R: Array, on: Array) -> void:
	# only surfaces that face away from the torso axis push (dot(normal, radial) > RAD_MIN): the underside of an untucked
	# shirt hem (normals facing down) pulled the strap 2 cm down between frames at the right-back flank
	for i in range(1, NS - 1):
		if on[i] <= 0.0: continue
		var q = sdf(R[i])
		if float(q[0]) < OFF and float(q[2]) < NEAR and _radial_ok(R[i], q[1]):
			R[i] = (R[i] as Vector3) + (q[1] as Vector3) * ((OFF - float(q[0])) * on[i])

var ax_o = Vector3.ZERO; var ax_y = Vector3.UP; var gate_y = 0.0
func _radial_ok(p: Vector3, n: Vector3) -> bool:
	# gated only low on the torso (below Spine1: hem / flank); over the shoulder the skin faces up, not away from the axis
	var r = p - ax_o
	if r.dot(ax_y) > gate_y: return true
	r = (r - ax_y * r.dot(ax_y)).normalized()
	return n.dot(r) > RAD_MIN

static func _smooth01(x: float) -> float:
	x = clamp(x, 0.0, 1.0); return x * x * (3.0 - 2.0 * x)

# QA for any strap (old ribbon): world points -> signed gaps (reference strap QA semantics)
func gaps(t: float, world_pts: PackedVector3Array) -> PackedFloat32Array:
	surface(t)
	var gi = Kw.affine_inverse(); var G = PackedFloat32Array()
	for p in world_pts:
		var q = sdf(gi * p); G.append(float(q[0]) if float(q[2]) < NEAR else float(q[2]))
	return G

func _excluded(n: String) -> bool:
	for p in EXCLUDE + I.C.cfg.get("surface_exclude", []):
		if n.begins_with(String(p)): return true
	return false
