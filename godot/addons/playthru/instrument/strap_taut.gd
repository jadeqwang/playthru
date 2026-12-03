class_name PlaythruStrapTaut
extends RefCounted
# Instrument strap under tension (instrument strap mode "taut"): no springs, no per-frame surface casts, works headless.
#   anchors   at setup, rays from inside the torso (a sagittal arc over the fretting-side shoulder, then a helix round the back to the
#             strumming-side flank) are bound to skeleton bones (shoulder arc: clavicle at the top blending to Spine2 at the ends; helix:
#             the spine bones by height); each anchor sits CLEAR above the outermost skinned torso point within RAY_R of its ray over
#             all the instrument's solve poses and then rides its bones rigidly; with FIT (default) each frame it is re-fitted CLEAR
#             above the current skinned torso along its ray (rolled-ball envelope over the skin samples near the ray: the IK'd arm and
#             the shoulders deform the back beyond the clip poses), so the strap hugs the body without entering it
#   path      per frame: strap_top -> straight free span (slight sag) -> tangent point on the arc (where the button leaves the arc's
#             tangent planes) -> arc -> helix -> exit point (first helix anchor whose tangent plane the end pin is outside of) -> straight
#             free span (slight sag) -> strap_bottom; resampled to NS rows, oriented by the anchors' outward normals
# Parameters (instrument config strap.taut {...}) override the vars below by name. QA: strap rows 2 -> dump props.<id>.strap (gaps
# only with strap.qa_gaps and a renderer, through PlaythruStrapSurface). Assumes a right-handed player (strap over the left shoulder).
const _Skin = preload("../core/skinning.gd")
var I                            # the PlaythruInstrument (I.C = its character)
var SKIN_BONES = ["Hips", "Spine", "Spine1", "Spine2", "LeftShoulder"]   # not Neck: a collar weighted to it lifts the shoulder arc
var SH_LERP = 0.4                # shoulder crossing between the clavicle joint (0) and the shoulder joint (1)
var ARC_DROP = 0.12              # arc centre under the shoulder line
var PH0 = -35.0                  # arc start / end (deg; 0 = forward, 90 = up, 180 = backward)
var PH1 = 165.0
var N_ARC = 21
var N_HEL = 18
var EXIT_DPSI = 0.35             # helix ends this far (rad) before the end pin's azimuth round the torso
var EXIT_Y = 0.04                # helix ends this far above the end pin (or 10 cm under Spine, whichever is higher)
var CLEAR = 0.005                # strap centre line above the skin
var RAY_R = 0.03                 # skin points within this distance of a ray count for its extent (strap half width + margin)
var RAY_MAX = 0.32
var SAG = 0.012                  # free-span sag: fraction of the span length, at most SAG_MAX
var SAG_MAX = 0.012
var HALFW = 0.025
var NS = 56
var PER_MESH = 5000
var FIT = true                   # per frame: anchors re-fitted to the CURRENT skinned torso along their rays (IK'd arms and breathing
                                 # shoulders deform the back beyond the clip's solve poses); false: the static max-over-poses extents
var RB = 0.08                    # per-frame fit: rolled-ball envelope s - lateral^2 / (2 RB) over skin points near the ray (continuous)
var anchors = []                 # [{b: [bone ids], w: [weights], p: [bone-local points], o: [bone-local ray origins], d: [bone-local
                                 #   outward dirs], c: [indices into sub], e0: static extent}]
var sub = []                     # skin samples near any ray (skinned per frame when FIT)
var _dbg_prev = null
var i_top = 0                    # first arc anchor at or past straight up

func setup(instrument, opts: Dictionary = {}) -> void:
	I = instrument
	for k in opts.keys(): set(k, opts[k])
	HALFW = 0.5 * float(I.cfg.get("strap", {}).get("width_m", 2.0 * HALFW))
	var C = I.C; var bx: Dictionary = I.bidx
	var t0 = Time.get_ticks_msec()
	var S = _Skin.sample_by_bones(I.skel, C.model, SKIN_BONES, PER_MESH, 91, C.cfg.get("surface_exclude", []))
	var R = I.solve_range()
	C.eval_anim(R.x)
	var T = C.torso_frame(); var Ti = T.affine_inverse()
	var J = func(n): return Ti * C.gp(bx[n]).origin
	var sh: Vector3 = (J.call("LeftShoulder") as Vector3).lerp(J.call("LeftArm"), SH_LERP) if bx.has("LeftShoulder") else J.call("LeftArm")
	var ys = [[bx["Spine2"], (J.call("Spine2") as Vector3).y], [bx.get("Spine1", bx["Spine2"]), (J.call(("Spine1" if bx.has("Spine1") else "Spine2")) as Vector3).y],
		[bx["Spine"], (J.call("Spine") as Vector3).y], [bx["Hips"], 0.0]]
	var spY: float = (J.call("Spine") as Vector3).y      # (before _extents: it moves the pose)
	var zc = 0.5 * (float(I.torso_dims.get("front", 0.12)) + float(I.torso_dims.get("back", -0.1)))
	var Bp: Vector3 = Transform3D(I.g_rot, I.g_pos) * _prop_local("strap_bottom")
	# (1) shoulder arc in the sagittal plane through the shoulder crossing
	var Cs = Vector3(sh.x, sh.y - ARC_DROP, zc)
	var rays = []
	for k in N_ARC:
		var ph = deg_to_rad(PH0 + (PH1 - PH0) * k / (N_ARC - 1))
		var wsh = pow(max(sin(ph), 0.0), 2) if bx.has("LeftShoulder") else 0.0
		var bw = [[bx["Spine2"], 1.0 - wsh]]
		if wsh > 0.0: bw.append([bx["LeftShoulder"], wsh])
		rays.append({"o": Cs, "d": Vector3(0, sin(ph), cos(ph)), "bw": bw})
		if i_top == 0 and ph >= PI / 2: i_top = k
	var cand = {}
	var ext = _extents(rays, S, T, R, cand, 0)
	# (2) back helix from the arc's back end round to the strumming-side flank, descending to the end pin's height
	var last: Vector3 = Cs + (rays[N_ARC - 1]["d"] as Vector3) * (ext[N_ARC - 1] + CLEAR)
	var y0 = last.y; var yE = max(Bp.y + EXIT_Y, spY - 0.10)
	var psi0 = atan2(last.x, -(last.z - zc)); var psi1 = -PI * 0.75
	var psiB = atan2(Bp.x, -(Bp.z - zc)); var psiE = min(psi0, max(psi1, psiB + EXIT_DPSI))
	var hrays = []
	for k in range(1, N_HEL + 1):
		var ps = psi0 + (psiE - psi0) * k / N_HEL; var u = (ps - psi0) / (psi1 - psi0) if abs(psi1 - psi0) > 1e-4 else 1.0
		var y = y0 + (yE - y0) * min(1.0, u * 1.25)
		hrays.append({"o": Vector3(0, y, zc), "d": Vector3(sin(ps), 0, -cos(ps)), "bw": _height_bones(ys, y)})
	var hext = _extents(hrays, S, T, R, cand, N_ARC)
	rays.append_array(hrays); ext.append_array(hext)
	# bind: anchor point + outward direction in each of its bones' frames (reference pose = first solve pose)
	C.eval_anim(R.x)
	for i in rays.size():
		var r: Dictionary = rays[i]
		var pT: Vector3 = (r["o"] as Vector3) + (r["d"] as Vector3) * (ext[i] + CLEAR)
		var a = {"b": [], "w": [], "p": [], "o": [], "d": [], "c": PackedInt32Array(), "e0": ext[i]}
		for bw in r["bw"]:
			var Bi = C.gp(bw[0]).affine_inverse()
			a["b"].append(bw[0]); a["w"].append(bw[1]); a["p"].append(Bi * (T * pT)); a["o"].append(Bi * (T * (r["o"] as Vector3)))
			a["d"].append((Bi.basis * (T.basis * (r["d"] as Vector3))).normalized())
		anchors.append(a)
	# samples near any ray (over the solve poses, 2 RAY_R): the per-frame fit skins only these
	var smap = {}
	for i in rays.size():
		var ci = PackedInt32Array()
		for si in cand.get(i, {}).keys():
			if not smap.has(si): smap[si] = sub.size(); sub.append(S[si])
			ci.append(smap[si])
		anchors[i]["c"] = ci
	if OS.get_environment("PLAYTHRU_STRAP_DEBUG") != "": print("[playthru strap taut] extents ", ext)
	var es = ext.duplicate(); es.sort()
	print("[playthru strap taut %s] %d anchors (arc %d, helix %d), skin extents %.3f..%.3f m, %d skin points (%d near the rays), fit %s, %d ms" % [C.id,
		anchors.size(), N_ARC, N_HEL, es[0], es[es.size() - 1], S.size(), sub.size(), FIT, Time.get_ticks_msec() - t0])

func _prop_local(n: String) -> Vector3:
	# a named empty's position in the instrument frame (the prop root), independent of the scene tree
	var nd: Node3D = I.gpts[n]; var L = Transform3D()
	while nd != null and nd != I.prop:
		L = nd.transform * L; nd = nd.get_parent() as Node3D
	return L.origin

func _height_bones(ys: Array, y: float) -> Array:
	# spine bones by height: linear between the two bracketing joints (ys top to bottom)
	if y >= ys[0][1]: return [[ys[0][0], 1.0]]
	for k in range(1, ys.size()):
		if y >= ys[k][1]:
			var u = (y - ys[k][1]) / max(ys[k - 1][1] - ys[k][1], 1e-4)
			return [[ys[k - 1][0], u], [ys[k][0], 1.0 - u]]
	return [[ys[ys.size() - 1][0], 1.0]]

func _extents(rays: Array, S: Array, T0: Transform3D, R: Vector2, cand: Dictionary, i0: int) -> Array:
	# per ray: outermost skin point along it (max over the solve poses, the ray riding its bones), within RAY_R of the ray
	var C = I.C
	C.eval_anim(R.x)
	var loc = []
	for r in rays:
		var l = []
		for bw in r["bw"]:
			var Bi = C.gp(bw[0]).affine_inverse()
			l.append([bw[0], bw[1], Bi * (T0 * (r["o"] as Vector3)), Bi.basis * (T0.basis * (r["d"] as Vector3))])
		loc.append(l)
	var ext = []; ext.resize(rays.size()); ext.fill(-1e9)
	var n_poses = int(I.cfg.get("solve_poses", 14))
	var r2 = RAY_R * RAY_R
	for k in n_poses:
		C.eval_anim(R.x + (R.y - R.x) * k / max(n_poses - 1, 1))
		var P = _Skin.skin(I.skel, S)
		for i in rays.size():
			var o = Vector3.ZERO; var d = Vector3.ZERO
			for e in loc[i]:
				var G = C.gp(e[0]); o += (G * (e[2] as Vector3)) * float(e[1]); d += (G.basis * (e[3] as Vector3)) * float(e[1])
			d = d.normalized()
			var best: float = ext[i]; var cs: Dictionary = cand.get(i0 + i, {})
			for si in P.size():
				var v = P[si] - o; var s = v.dot(d)
				if s > RAY_MAX or s < -0.05: continue
				var l2 = (v - d * s).length_squared()
				if l2 < 4.0 * r2: cs[si] = true
				if s > best and l2 < r2: best = s
			cand[i0 + i] = cs
			ext[i] = best
	# rays that met no skin (sparse samples): nearest neighbours' extents
	for i in ext.size():
		if ext[i] > -1e8: continue
		var acc = 0.0; var c = 0
		for k in range(1, ext.size()):
			for j in [i - k, i + k]:
				if j >= 0 and j < ext.size() and ext[j] > -1e8: acc += ext[j]; c += 1
			if c > 0: break
		ext[i] = acc / c if c > 0 else 0.1
	return ext

func _anchor(a: Dictionary, SP: PackedVector3Array) -> Array:
	var C = I.C; var p = Vector3.ZERO; var o = Vector3.ZERO; var d = Vector3.ZERO
	for j in a["b"].size():
		var G = C.gp(a["b"][j]); var w: float = a["w"][j]
		p += (G * (a["p"][j] as Vector3)) * w; o += (G * (a["o"][j] as Vector3)) * w; d += (G.basis * (a["d"][j] as Vector3)) * w
	d = d.normalized()
	if SP.is_empty(): return [p, d]
	var best = -1e9; var lim = 2.25 * RAY_R * RAY_R
	for k in (a["c"] as PackedInt32Array):
		var v = SP[k] - o; var s = v.dot(d)
		if s > RAY_MAX or s < -0.05: continue
		var l2 = (v - d * s).length_squared()
		if l2 < lim: best = max(best, s - l2 / (2.0 * RB))
	if best < -1e8: return [p, d]
	return [o + d * (best + CLEAR), d]

func _span(P: Array, Nn: Array, a: Vector3, b: Vector3, na: Vector3, nb: Vector3, up: Vector3, n: int, skip_first: bool) -> void:
	# straight free span a -> b with a slight parabolic sag
	var L = a.distance_to(b); var sg = min(SAG * L, SAG_MAX)
	for k in range(1 if skip_first else 0, n + 1):
		var u = float(k) / n
		P.append(a.lerp(b, u) - up * (sg * 4.0 * u * (1.0 - u))); Nn.append(na.lerp(nb, u).normalized())

# ---------------------------------------------------------------- per frame (gx = skeleton global transform, T = torso frame)
func build(gx: Transform3D, T: Transform3D) -> void:
	if not I.gpts.has("strap_top") or not I.gpts.has("strap_bottom"): return
	var up = T.basis.y.normalized()
	var gi = gx.affine_inverse()
	var A: Vector3 = gi * I.point("strap_top"); var Bp: Vector3 = gi * I.point("strap_bottom")
	var AP = []; var AN = []
	var SP = _Skin.skin(I.skel, sub) if FIT else PackedVector3Array()
	for a in anchors:
		var q = _anchor(a, SP); AP.append(q[0]); AN.append(q[1])
	# debug (PLAYTHRU_STRAP_DEBUG=1 with strap.qa_gaps and a renderer): anchor gaps to the baked skin twice a second; =lag shifts the
	# anchors by the hips' last-frame motion first (the bake returns the previously rendered skin: one frame late while walking)
	if I.strap_surface != null and OS.get_environment("PLAYTHRU_STRAP_DEBUG") != "" and int(I.C.cur_t * 30.0) % 15 == 0:
		var W = PackedVector3Array()
		var hp = gx * I.C.gp(I.bidx["Hips"]).origin; var sh = Vector3.ZERO
		if OS.get_environment("PLAYTHRU_STRAP_DEBUG") == "lag" and _dbg_prev != null: sh = (_dbg_prev as Vector3) - hp
		for q in AP: W.append(gx * (q as Vector3) + sh)
		var ga = I.strap_surface.gaps(I.C.cur_t, W); var o = []
		for v in ga: o.append(snappedf(v * 100.0, 0.1))
		print("[strap taut dbg] t %.2f anchor gaps cm " % I.C.cur_t, o)
	_dbg_prev = gx * I.C.gp(I.bidx["Hips"]).origin
	var gs = func(i, x): return ((x as Vector3) - (AP[i] as Vector3)).dot(AN[i])
	# front tangent point: from the shoulder top toward the front until the button is outside the anchor's tangent plane
	var i0 = i_top
	while i0 > 0 and gs.call(i0, A) < 0.0: i0 -= 1
	var start = i0; var front = null; var nfront = AN[i0]
	if gs.call(i0, A) >= 0.0 and i0 + 1 < N_ARC:
		var g0: float = gs.call(i0, A); var g1: float = gs.call(i0 + 1, A)
		if g1 < 0.0:
			var u = g0 / (g0 - g1); front = (AP[i0] as Vector3).lerp(AP[i0 + 1], u); nfront = (AN[i0] as Vector3).lerp(AN[i0 + 1], u).normalized()
		start = i0 + 1
	# exit point on the helix: the first anchor whose tangent plane the end pin is outside of
	var iE = AP.size(); var exitp = null; var nexit = AN[AP.size() - 1]
	for j in range(N_ARC, AP.size()):
		var gj: float = gs.call(j, Bp)
		if gj >= 0.0:
			iE = j
			if j > N_ARC:
				var gp0: float = gs.call(j - 1, Bp); var u = gp0 / (gp0 - gj)
				exitp = (AP[j - 1] as Vector3).lerp(AP[j], u); nexit = (AN[j - 1] as Vector3).lerp(AN[j], u).normalized()
			else:
				exitp = AP[j]; nexit = AN[j]
			break
	var P = []; var Nn = []
	var c0: Vector3 = front if front != null else AP[start]
	_span(P, Nn, A, c0, nfront, nfront, up, 10, false)
	for i in range(start, iE): P.append(AP[i]); Nn.append(AN[i])
	var c1: Vector3 = exitp if exitp != null else AP[AP.size() - 1]
	if exitp != null: P.append(c1); Nn.append(nexit)
	_span(P, Nn, c1, Bp, nexit, nexit, up, 8, true)
	# resample to NS rows by arc length
	var cum = [0.0]
	for i in range(1, P.size()): cum.append(cum[i - 1] + (P[i] as Vector3).distance_to(P[i - 1]))
	var tot: float = cum[cum.size() - 1]
	var RP = []; var RN = []; var j = 1
	for k in NS:
		var s = tot * k / (NS - 1)
		while j < P.size() - 1 and cum[j] < s: j += 1
		var u = clamp((s - cum[j - 1]) / max(cum[j] - cum[j - 1], 1e-9), 0.0, 1.0)
		RP.append((P[j - 1] as Vector3).lerp(P[j], u)); RN.append((Nn[j - 1] as Vector3).lerp(Nn[j], u))
	for i in NS: RN[i] = (RN[i] as Vector3).normalized()
	for pass_ in 2:
		var sm = RN.duplicate()
		for i in range(1, NS - 1): sm[i] = ((RN[i - 1] as Vector3) + (RN[i] as Vector3) * 2.0 + (RN[i + 1] as Vector3)).normalized()
		RN = sm
	var im = ImmediateMesh.new(); im.surface_begin(Mesh.PRIMITIVE_TRIANGLE_STRIP)
	var QP = PackedVector3Array()
	for i in NS:
		var p: Vector3 = RP[i]
		var tg = ((RP[min(i + 1, NS - 1)] as Vector3) - (RP[max(i - 1, 0)] as Vector3)).normalized()
		var n: Vector3 = RN[i]; n = (n - tg * n.dot(tg)).normalized()
		var side = tg.cross(n).normalized() * HALFW
		im.surface_set_normal(gx.basis * n); im.surface_add_vertex(gx * (p - side))
		im.surface_set_normal(gx.basis * n); im.surface_add_vertex(gx * (p + side))
		QP.append(gx * (p - side)); QP.append(gx * (p + side))
	im.surface_end()
	I.strap_rows = 2; I.strap_pos = QP
	I.strap_gap = I.strap_surface.gaps(I.C.cur_t, QP) if I.strap_surface != null else PackedFloat32Array()
	I.strap_mi.mesh = im
	I.strap_mi.global_transform = Transform3D()
