class_name PlaythruInstrument
extends Node3D
# A carried string instrument (guitar / bass style) held by a PlaythruCharacter, configured as data (format
# playthru-instrument-v1: prop glb + named empties, body / neck shape, grips, chord library, strap; per-character placement
# merged in from the character config's "instrument" block). Fields: godot/README.md.
#
# Behaviour (lifted from the bake-off guitar layer):
# - The instrument hangs in a TORSO frame (origin Hips, up Hips->Spine2, x = character left, z = forward): body against the belly /
#   right hip, neck raised `up` deg and `fw` deg forward, top tilted `tilt` deg up. Its distance from the body is solved once at
#   setup against CPU-skinned torso vertices sampled over `solve_range` (no penetration); then it follows the torso through a
#   lag spring (`sway`).
# - Hands: analytic two-bone arm IK written into the bone poses after the AnimationTree and before the skeleton modifiers.
#   The target is the PALM contact (not the wrist); the hand rotation comes from a palm frame (fingers d, palm normal n); explicit
#   elbow poles (fretting elbow down / back, strumming elbow above / behind the upper edge); the elbow (never the hand) is pushed
#   until the forearm clears the body / neck; the forearm takes half the hand's roll. Fingers: rest-relative curls (chord
#   library), loose pick grip. Strum: wrist flick + small swing from the character's strum table. Fretting hand slides only on
#   chord changes (every `chord_change_every_beats` beats).
# - Optional static chord hand (PlaythruFretHold), strap ribbon (simple spline), strap on the skinned surface
#   (PlaythruStrapSurface) or a taut strap on body-bound anchors (PlaythruStrapTaut, headless-safe), free-hand windows (the clip's own arm plays), hand overrides (e.g. a legacy prop throw).
# Assumes a right-handed player (fretting Left, strumming Right). Phase 2: TwoBoneIK3D / SkeletonModifier3D with palm targets
# instead of the analytic IK; Jolt soft body or cloth strap; strum driver from the beat map; left-handed players.
const _Json = preload("../core/json.gd")
const _Gltf = preload("../core/gltf.gd")
const _Skin = preload("../core/skinning.gd")
const _Fret = preload("fret_hold.gd")
const _StrapSurface = preload("strap_surface.gd")
const _StrapTaut = preload("strap_taut.gd")
const _LegacyNatural = preload("../legacy/natural_guitar_layer.gd")

const DEFAULT_SHAPE = {"body": {"cx": 0.0, "a": 0.23, "b": 0.17, "z0": -0.025, "z1": 0.03},
	"neck": {"x0": 0.12, "x1": 0.70, "zc": 0.02, "r": 0.022}, "strum_zone": {"x0": -0.10, "x1": 0.10, "y": 0.035},
	"strings_z": 0.04, "nut_x": 0.60}
const DEFAULT_PLACEMENT = {"cx": -0.10, "cy": 0.12, "up": 16.0, "fw": 14.0, "tilt": 10.0, "strum_x": 0.0}
const DEFAULT_CHORDS = [{"dx": 0.0, "curl": [[40, 62, 30], [46, 64, 30], [44, 62, 30], [40, 58, 28]], "thumb": [12, 8]}]
const QA_POINTS = ["grip_neck", "grip_body", "strum", "strap_top", "strap_bottom", "body_bottom", "body_top", "headstock_end"]

var C                            # the PlaythruCharacter
var skel: Skeleton3D
var bidx := {}
var cfg := {}
var cfg_dir := ""
var kind := "guitar"
var prop: Node3D                 # the instrument model (glb or placeholder built from "points")
var gpts := {}                   # empty name -> Node3D
var GS := {}                     # shape
var GP := {}                     # placement in the torso frame
var CHORDS := []
var g_rot := Basis()             # instrument basis in the torso frame
var g_pos := Vector3.ZERO        # instrument origin in the torso frame
var g_lag := Vector3.ZERO
var g_lag_v := Vector3.ZERO
var hand_rest := {}              # side -> palm frame data from the rest pose
var arm_len := {}
var torso_dims := {}             # chest front / back depth, half width (torso frame)
var ik_report := {"clamped": 0, "pushes": 0}
var fret = null                  # PlaythruFretHold
var strap_mode := "ribbon"
var strap_mi: MeshInstance3D = null
var strap_surface = null         # PlaythruStrapSurface
var strap_taut = null            # PlaythruStrapTaut (strap mode "taut")
var hinge := {}                  # side -> elbow hinge axis in the upper-arm bone frame (elbow_hinge "auto"); empty = clip bend plane
var hinge_deg := Vector2(12.0, 30.0)
var push_continuous := false     # config "push_continuous": the forearm-clearance elbow push ends exactly where the forearm clears (no whole-step jumps)
var strap_rows := 0              # last strap ribbon for QA: rows across, world positions, signed gaps
var strap_pos := PackedVector3Array()
var strap_gap := PackedFloat32Array()
var free_hands := []             # [{hand, window [a, b], blend_s}]
var carry := []                  # [{mode "slung", window [a, b], blend_s, x_dir, z_dir, pos [x, y], clearance_m}]: carried, not played
var hand_overrides := []         # objects with: hand (String), weight(t) -> float, target(t, T: Transform3D) -> {palm, pole, d, n, curl}
var layer = null                 # optional object with pose(t) that replaces guitar_and_hands (legacy natural layer)
var fretting := "Left"
var strumming := "Right"

func setup(character, config: Dictionary, base_dir: String, cli_args: Dictionary = {}, inject_model: Node3D = null) -> void:
	C = character; skel = C.skel; bidx = C.bidx; cfg = config; cfg_dir = base_dir
	name = String(cfg.get("id", "instrument"))
	kind = String(cfg.get("kind", "guitar"))
	push_continuous = bool(cfg.get("push_continuous", false))
	fretting = String(cfg.get("fretting_hand", "LeftHand")).trim_suffix("Hand")
	strumming = String(cfg.get("strumming_hand", "RightHand")).trim_suffix("Hand")
	GS = _Json.merge(DEFAULT_SHAPE, cfg.get("shape", {}))
	GP = _Json.merge(DEFAULT_PLACEMENT, cfg.get("placement", {}))
	CHORDS = []
	for c in cfg.get("chords", DEFAULT_CHORDS):
		CHORDS.append({"dx": float(c.get("dx", 0.0)), "curl": c["curl"], "thumb": _Json.vec2(c.get("thumb", [12, 8]))})
	if inject_model != null: prop = inject_model
	elif cfg.has("model"): prop = _Gltf.load_scene(_Json.resolve(cfg_dir, String(cfg["model"])))
	if prop == null: prop = _placeholder()
	prop.name = "prop"
	add_child(prop)
	top_level = true
	for n in prop.find_children("*", "Node3D", true, false): gpts[String(n.name)] = n
	for s in [fretting, strumming]:
		_hand_rest(s)
		arm_len[s] = Vector2(skel.get_bone_rest(bidx[s + "ForeArm"]).origin.length(), skel.get_bone_rest(bidx[s + "Hand"]).origin.length())
	for fh in cfg.get("free_hands", []):
		free_hands.append({"hand": String(fh.get("hand", "Right")).trim_suffix("Hand"), "window": [float(C._ref(fh["window"][0])), float(C._ref(fh["window"][1]))],
			"blend_s": float(fh.get("blend_s", 0.1))})
	for cw in cfg.get("carry", []):
		carry.append({"mode": String(cw.get("mode", "slung")), "window": [float(C._ref(cw["window"][0])), float(C._ref(cw["window"][1]))],
			"blend_s": float(cw.get("blend_s", 0.3)), "x_dir": _Json.vec3(cw.get("x_dir", [0.55, 0.83, 0.0])), "z_dir": _Json.vec3(cw.get("z_dir", [0.0, 0.0, -1.0])),
			"pos": _Json.vec2(cw.get("pos", [-0.06, 0.14])), "clearance_m": float(cw.get("clearance_m", 0.03))})
	_solve_place()
	_solve_hinge()
	if not carry.is_empty(): _solve_carry()
	var sc: Dictionary = cfg.get("strap", {})
	strap_mode = String(sc.get("mode", "ribbon"))
	if strap_mode != "none":
		strap_mi = MeshInstance3D.new(); strap_mi.name = "strap"; strap_mi.top_level = true
		var sm = StandardMaterial3D.new(); sm.albedo_color = Color(String(sc.get("color", "3a2a20"))); sm.roughness = 0.75
		sm.cull_mode = BaseMaterial3D.CULL_DISABLED
		strap_mi.material_override = sm
		add_child(strap_mi)
	# taut strap anchors first: the surface strap adds hidden skinned torso copies under the model that would be sampled twice
	if strap_mode == "taut":
		strap_taut = _StrapTaut.new(); strap_taut.setup(self, sc.get("taut", {}))
	# the skinned-surface strap needs a renderer (skin bake); with qa_gaps it also measures the ribbon's gap to the body
	var renderer = DisplayServer.get_name() != "headless"
	if renderer and (strap_mode == "surface" or bool(sc.get("qa_gaps", false))):
		strap_surface = _StrapSurface.new(); strap_surface.setup(self, sc.get("surface", {}))
		strap_surface.enabled = strap_mode == "surface"
		if strap_mi != null: strap_mi.visible = not strap_surface.enabled
	elif strap_mode == "surface":
		push_warning("playthru instrument %s: strap mode 'surface' needs a renderer; using the ribbon (headless)" % name)
		strap_mode = "ribbon"
	if cfg.has("fret_hold"):
		fret = _Fret.new()
		if not fret.load_cfg(self, cfg["fret_hold"], cfg_dir): fret = null
	if String(cfg.get("legacy_layer", "")) == "natural":
		layer = _LegacyNatural.new(); layer.setup(self, cfg.get("natural", {}))
	print("[playthru instrument %s/%s] placed: torso-frame origin %s, chest dims %s" % [C.id, name, g_pos, torso_dims])

func _placeholder() -> Node3D:
	# stand-in instrument from the config: named empties at "points" + flat body / neck boxes from "shape" (tests, blocking)
	var root = Node3D.new()
	for k in cfg.get("points", {}).keys():
		var m = Marker3D.new(); m.name = k; m.position = _Json.vec3(cfg["points"][k]); root.add_child(m)
	var B: Dictionary = GS["body"]; var N: Dictionary = GS["neck"]
	var mat = StandardMaterial3D.new(); mat.albedo_color = Color(String(cfg.get("placeholder_color", "8a5a3a")))
	var bm = MeshInstance3D.new(); bm.name = "body"; var bx = BoxMesh.new()
	bx.size = Vector3(2.0 * float(B["a"]), 2.0 * float(B["b"]), float(B["z1"]) - float(B["z0"])); bm.mesh = bx
	bm.position = Vector3(float(B["cx"]), 0.0, 0.5 * (float(B["z0"]) + float(B["z1"]))); bm.material_override = mat; root.add_child(bm)
	var nm = MeshInstance3D.new(); nm.name = "neck"; var nx = BoxMesh.new()
	nx.size = Vector3(float(N["x1"]) - float(N["x0"]), 2.0 * float(N["r"]), 2.0 * float(N["r"])); nm.mesh = nx
	nm.position = Vector3(0.5 * (float(N["x0"]) + float(N["x1"])), 0.0, float(N["zc"])); nm.material_override = mat; root.add_child(nm)
	return root

func point(n: String) -> Vector3:
	return gpts[n].global_position if gpts.has(n) else prop.global_position

func neck_x() -> float:
	return gpts["grip_neck"].position.x if gpts.has("grip_neck") else 0.4

# x along the neck (instrument frame) a fretting-hand close-up camera centres on
func fret_cam_x() -> float:
	if fret != null: return fret.cam_x()
	return neck_x()

# ---------------------------------------------------------------- rest-pose hand data
func _hand_rest(s: String) -> void:
	# palm frame (columns d, n, a) in hand-bone-local coordinates + palm centre offset in that frame + finger curl axes
	var g = func(n): return skel.get_bone_global_rest(bidx[s + n])
	var H: Transform3D = g.call("Hand")
	var w = H.origin; var i1 = g.call("HandIndex1").origin; var m1 = g.call("HandMiddle1").origin; var p1 = g.call("HandPinky1").origin
	var d = (m1 - w).normalized(); var a = (i1 - p1)
	var n = (a.cross(d) if s == "Right" else d.cross(a)).normalized()
	a = (n.cross(d) if s == "Left" else d.cross(n)).normalized()
	var F = Basis(d, n, a)
	var Fl = H.basis.inverse() * F
	var c = 0.5 * w + 0.5 * (i1 + m1 + p1) / 3.0
	hand_rest[s] = {"Fl": Fl, "cF": F.transposed() * (c - w), "len": (m1 - w).length()}
	var kw = d.cross(n).normalized()      # rotating a finger about d x n bends it toward the palm side (+n)
	var fingers = {}
	for f in ["Index", "Middle", "Ring", "Pinky", "Thumb"]:
		var axes = []
		for j in [1, 2, 3]:
			var b = bidx.get(s + "Hand" + f + str(j), -1)
			if b < 0: continue
			var PB: Basis = skel.get_bone_global_rest(skel.get_bone_parent(b)).basis
			var k = kw
			if f == "Thumb" and bidx.has(s + "HandThumb3") and bidx.has(s + "HandThumb1"):
				# thumb: flex toward the palm about (thumb dir x n), plus opposition about the palm direction d
				var td = (g.call("HandThumb3").origin - g.call("HandThumb1").origin).normalized()
				k = td.cross(n).normalized()
			axes.append([b, (PB.inverse() * k).normalized(), skel.get_bone_rest(b).basis.get_rotation_quaternion(), (PB.inverse() * d).normalized()])
		fingers[f] = axes
	hand_rest[s]["fingers"] = fingers

# ---------------------------------------------------------------- placement solve
func guitar_basis() -> Basis:
	var up = deg_to_rad(float(GP["up"])); var fw = deg_to_rad(float(GP["fw"])); var tl = deg_to_rad(float(GP["tilt"]))
	var X = Vector3(cos(up) * cos(fw), sin(up), cos(up) * sin(fw)).normalized()
	var Z = Vector3(0.0, sin(tl), cos(tl))
	Z = (Z - X * Z.dot(X)).normalized()
	return Basis(X, Z.cross(X).normalized(), Z)

func solve_range() -> Vector2:
	var r = cfg.get("solve_range", null)
	if r is Array: return Vector2(float(C._ref(r[0])), float(C._ref(r[1])))
	return Vector2(max(C.present_from, C.tA - 0.4), C.active_range.y)

func torso_samples(per_mesh: int = 2500, seed: int = 77) -> Array:
	return _Skin.sample_by_bones(skel, C.model, ["Hips", "Spine", "Spine1", "Spine2"], per_mesh, seed, C.cfg.get("surface_exclude", []))

func _solve_place() -> void:
	g_rot = guitar_basis()
	var B: Dictionary = GS["body"]
	var S = torso_samples()
	var o0 = Vector3(float(GP["cx"]), float(GP["cy"]), 0.0)
	var kz = g_rot.z.z                      # instrument-local z gained per metre the instrument moves forward
	var need = []; var front = []; var back = []; var halfw = []
	var R = solve_range()
	var n_poses = int(cfg.get("solve_poses", 14))
	# (place_solve_times) optional extra song times for the PLAYING placement only (e.g. a short window where the instrument is played,
	# outside solve_range); the carry and elbow-hinge solves keep solve_range
	var times = []
	for k in n_poses: times.append(R.x + (R.y - R.x) * k / max(n_poses - 1, 1))
	for x in cfg.get("place_solve_times", []): times.append(float(C._ref(x)))
	for ti in times.size():
		var tk: float = times[ti]
		C.eval_anim(tk)
		var Ti = C.torso_frame().affine_inverse()
		var s2y = (Ti * C.gp(bidx["Spine2"]).origin).y
		var zs = []
		for p in _Skin.skin(skel, S):
			var q = Ti * p
			if abs(q.y - s2y) < 0.05 and ti < n_poses:   # torso dims (the carry's back plane) from solve_range only
				front.append(q.z); back.append(q.z); halfw.append(abs(q.x))
			var l = g_rot.transposed() * (q - o0)
			var ex = (l.x - float(B["cx"])) / float(B["a"]); var ey = l.y / float(B["b"])
			if ex * ex + ey * ey > 1.0: continue
			zs.append((l.z - (float(B["z0"]) - 0.012)) / kz)
		zs.sort()
		if zs.size() > 3: need.append(zs[zs.size() - 3])
	need.sort()
	var s = need[need.size() - 1] if need.size() else float(cfg.get("default_clearance_m", 0.15))
	g_pos = o0 + Vector3(0, 0, s)
	front.sort(); back.sort(); halfw.sort()
	torso_dims = {"front": front[int(front.size() * 0.97)] if front.size() else 0.12, "back": back[int(back.size() * 0.03)] if back.size() else -0.1,
		"halfw": halfw[int(halfw.size() * 0.97)] if halfw.size() else 0.17}

# elbow_hinge "auto" (instrument config; default "clip" = the clip's own bend plane every frame): the elbow hinge axis of each arm in
# its upper-arm bone frame, the flex-weighted mean of the clip's bend normal over the solve range (frames bent under hinge_deg.x count
# nothing); arm_ik uses it where the clip arm is nearly straight. {"mode": "auto", "blend_deg": [12, 30], "samples": 60,
# "axis": {"Right": [x, y, z]} (optional fixed axis per side instead of the solved one)}
func _solve_hinge() -> void:
	var hc = cfg.get("elbow_hinge", "clip")
	if hc is String: hc = {"mode": hc}
	if String(hc.get("mode", "clip")) != "auto": return
	hinge_deg = _Json.vec2(hc.get("blend_deg", [12, 30]))
	var R = solve_range(); var n = int(hc.get("samples", 60))
	var acc = {fretting: Vector3.ZERO, strumming: Vector3.ZERO}; var wsum = {fretting: 0.0, strumming: 0.0}
	for k in n:
		C.eval_anim(R.x + (R.y - R.x) * k / max(n - 1, 1))
		for s in acc.keys():
			var A = C.gp(bidx[s + "Arm"]); var E = C.gp(bidx[s + "ForeArm"]).origin; var W = C.gp(bidx[s + "Hand"]).origin
			var u1 = E - A.origin; var u2 = W - E; var bn = u1.cross(u2)
			if bn.length() < 1e-6: continue
			var fl = rad_to_deg(u1.angle_to(u2))
			var w = pow(sin(deg_to_rad(fl)), 2) * C.smooth01((fl - hinge_deg.x) / max(hinge_deg.y - hinge_deg.x, 1e-3))
			acc[s] += (A.basis.orthonormalized().transposed() * bn.normalized()) * w; wsum[s] += w
	var fixed: Dictionary = hc.get("axis", {})      # optional per-side axis (upper-arm bone frame), e.g. the rig's hinge measured on a well-bent clip
	for s in acc.keys():
		if fixed.has(s):
			hinge[s] = _Json.vec3(fixed[s]).normalized(); print("[playthru instrument %s/%s] elbow hinge %s: %s (config axis)" % [C.id, name, s, hinge[s]]); continue
		if wsum[s] > 0.5 and (acc[s] as Vector3).length() > 0.25 * wsum[s]: hinge[s] = (acc[s] as Vector3).normalized()
		print("[playthru instrument %s/%s] elbow hinge %s: %s (weight %.2f)" % [C.id, name, s, hinge.get(s, "clip bend plane"), wsum[s]])

# ---------------------------------------------------------------- arm / hand IK (skeleton space)
func arm_ik(s: String, W: Vector3, pole: Vector3) -> Vector3:
	# analytic two-bone IK: upper arm swung + twisted so the bend plane contains the pole, forearm aimed at W; returns the elbow
	var ia: int = bidx[s + "Arm"]; var ifa: int = bidx[s + "ForeArm"]; var ih: int = bidx[s + "Hand"]
	var A = C.gp(ia); var S = A.origin; var E0 = C.gp(ifa).origin; var W0 = C.gp(ih).origin
	var l1: float = arm_len[s].x; var l2: float = arm_len[s].y
	var dv = W - S; var dl = dv.length()
	var dlc = clamp(dl, abs(l1 - l2) + 0.01, (l1 + l2) * 0.995)
	if dlc < dl - 0.002: ik_report["clamped"] += 1
	var u = dv / max(dl, 1e-6); W = S + u * dlc
	var ca = (l1 * l1 + dlc * dlc - l2 * l2) / (2.0 * l1 * dlc)
	var pv = pole - S; pv = pv - u * pv.dot(u)
	if pv.length() < 1e-4: pv = Vector3.DOWN - u * Vector3.DOWN.dot(u)
	pv = pv.normalized()
	var E = S + u * (ca * l1) + pv * sqrt(max(l1 * l1 - (ca * l1) * (ca * l1), 0.0))
	var du = (E0 - S).normalized(); var dn = (E - S).normalized()
	var R1 = Basis(Quaternion(du, dn))
	var Bu = R1 * A.basis
	var bn0 = (E0 - S).cross(W0 - E0); var bn = (E - S).cross(W - E)
	if hinge.has(s):
		# elbow_hinge "auto": a near-straight clip arm has no reliable bend plane (its normal swings freely and the upper arm rolls
		# with it, candy-wrapping the shoulder); below hinge_deg.y of clip elbow flex the bend plane comes from the solved hinge axis
		var hw: Vector3 = A.basis.orthonormalized() * (hinge[s] as Vector3)
		var wc = C.smooth01((rad_to_deg((E0 - S).angle_to(W0 - E0)) - hinge_deg.x) / max(hinge_deg.y - hinge_deg.x, 1e-3))
		var mix = hw.lerp(bn0.normalized() if bn0.length() > 1e-6 else hw, wc)
		bn0 = mix if mix.length() > 1e-3 else hw
	if bn0.length() > 1e-5 and bn.length() > 1e-5:
		var b0 = R1 * bn0; b0 = (b0 - dn * b0.dot(dn)).normalized(); var b1 = (bn - dn * bn.dot(dn)).normalized()
		Bu = Basis(dn, atan2(b0.cross(b1).dot(dn), b0.dot(b1))) * Bu
	C.set_gbasis(ia, Bu)
	var F = C.gp(ifa)
	var fdir = (F.basis * skel.get_bone_pose_position(ih)).normalized()
	C.set_gbasis(ifa, Basis(Quaternion(fdir, (W - E).normalized())) * F.basis)
	return E

func set_hand(s: String, Hb: Basis, twist_share: float) -> void:
	# hand global basis Hb; part of its roll about the forearm axis goes to the forearm (no candy-wrap at the wrist)
	var ifa: int = bidx[s + "ForeArm"]; var ih: int = bidx[s + "Hand"]
	var F = C.gp(ifa)
	var fd = (F.basis * skel.get_bone_pose_position(ih)).normalized()
	var Hc = F.basis * Basis(skel.get_bone_pose_rotation(ih))
	var q = Quaternion((Hb * Hc.inverse()).orthonormalized())
	var tw = wrapf(2.0 * atan2(Vector3(q.x, q.y, q.z).dot(fd), q.w), -PI, PI)
	C.set_gbasis(ifa, Basis(fd, tw * twist_share) * F.basis)
	C.set_gbasis(ih, Hb)

func palm_basis(s: String, d: Vector3, n: Vector3) -> Basis:
	d = d.normalized(); n = (n - d * n.dot(d)).normalized()
	var a = n.cross(d) if s == "Left" else d.cross(n)
	return Basis(d, n, a) * (hand_rest[s]["Fl"] as Basis).inverse()

func wrist_for(s: String, palm_c: Vector3, d: Vector3, n: Vector3) -> Vector3:
	d = d.normalized(); n = (n - d * n.dot(d)).normalized()
	var a = n.cross(d) if s == "Left" else d.cross(n)
	var cF: Vector3 = hand_rest[s]["cF"]
	return palm_c - (d * cF.x + n * cF.y + a * cF.z)

func pose_fingers(s: String, curl: Array, thumb: Vector2) -> void:
	# curl = [index, middle, ring, pinky] each [j1, j2, j3] deg (rest-relative, toward the palm); thumb = (flex, opposition) deg
	var Fd: Dictionary = hand_rest[s]["fingers"]
	var names = ["Index", "Middle", "Ring", "Pinky"]
	for fi in 4:
		var ax: Array = Fd[names[fi]]
		for j in ax.size():
			var e: Array = ax[j]
			skel.set_bone_pose_rotation(e[0], Quaternion(e[1], deg_to_rad(float(curl[fi][j]))) * (e[2] as Quaternion))
	var th: Array = Fd["Thumb"]
	for j in th.size():
		var e: Array = th[j]
		var q = Quaternion(e[1], deg_to_rad(thumb.x * (1.0 if j > 0 else 0.5)))
		if j == 0: q = Quaternion(e[3], deg_to_rad(thumb.y * (1.0 if s == "Right" else -1.0))) * q
		skel.set_bone_pose_rotation(e[0], q * (e[2] as Quaternion))

func reach(s: String, palm_c: Vector3, d: Vector3, n: Vector3, pole: Vector3, G: Transform3D, push: Vector3, max_wrist: float) -> Basis:
	# palm contact fixed; the wrist limiter turns the hand toward the forearm (palm stays on its grip) and the elbow is pushed
	# along `push` until the forearm clears the instrument; returns the hand basis to apply
	for it in 4:
		var W = wrist_for(s, palm_c, d, n)
		var E = Vector3.ZERO
		var d_prev := 0.0
		for k in 6:
			E = arm_ik(s, W, pole)
			if push == Vector3.ZERO: break
			var dep = forearm_depth(E, W, G, 0.035)
			if dep <= 0.0:
				if push_continuous and k > 0:
					# (push_continuous) the last whole push overshot: step back to where the depth crosses 0 (linear between the two
					# samples) so the elbow moves continuously with the pose instead of jumping by whole push steps between frames
					pole -= push * (1.0 - d_prev / max(d_prev - dep, 1e-6)); E = arm_ik(s, W, pole)
				break
			d_prev = dep
			pole += push; ik_report["pushes"] += 1
		var fa = (W - E).normalized()
		var ang = rad_to_deg(fa.angle_to(d.normalized()))
		if ang <= max_wrist: break
		var ax = d.cross(fa).normalized()
		var rot = deg_to_rad(ang - max_wrist + 2.0)
		d = d.rotated(ax, rot); n = n.rotated(ax, rot)
		ik_report["wrist_fix"] = ik_report.get("wrist_fix", 0) + 1
	return palm_basis(s, d, n)

func forearm_depth(E: Vector3, W: Vector3, G: Transform3D, r: float) -> float:
	# deepest point of the forearm capsule (radius r) into the body slab / neck capsule (instrument G in skeleton space)
	var Gi = G.affine_inverse(); var B: Dictionary = GS["body"]; var N: Dictionary = GS["neck"]
	var worst = -1.0
	for k in 11:
		var l = Gi * E.lerp(W, k / 10.0)
		var ex = (l.x - float(B["cx"])) / float(B["a"]); var ey = l.y / float(B["b"]); var e = sqrt(ex * ex + ey * ey)
		var rim = max(e - 1.0, 0.0) * min(float(B["a"]), float(B["b"]))
		var zc = 0.5 * (float(B["z0"]) + float(B["z1"])); var hz = 0.5 * (float(B["z1"]) - float(B["z0"]))
		var dz = abs(l.z - zc) - hz
		var dep = (r - dz) if (rim <= 0.0 and dz <= 0.0) else r - sqrt(rim * rim + max(dz, 0.0) * max(dz, 0.0))
		var xn = clamp(l.x, float(N["x0"]), float(N["x1"]))
		var dn = r + float(N["r"]) - l.distance_to(Vector3(xn, 0.0, float(N["zc"])))
		worst = max(worst, max(dep, dn))
	return worst

# ---------------------------------------------------------------- timing
func chord_at(t: float) -> Dictionary:
	# chord changes every `chord_change_every_beats` beats (the hand slides over `chord_slide_s` ending on the beat), else holds
	var bs = C.beats()
	var every = int(cfg.get("chord_change_every_beats", 2)); var sl = float(cfg.get("chord_slide_s", 0.1))
	var idx = 0; var k = 1.0
	for i in range(0, bs.size(), max(every, 1)):
		var tb: float = bs[i]
		if t >= tb - sl:
			idx = (i / max(every, 1) + 1) % CHORDS.size()
			k = C.smooth01((t - (tb - sl)) / sl)
	var c1: Dictionary = CHORDS[idx]; var c0: Dictionary = CHORDS[(idx + CHORDS.size() - 1) % CHORDS.size()]
	if idx == 0 and k >= 1.0: c0 = c1
	var curl = []
	for f in 4:
		var row = []
		for j in 3: row.append(lerp(float(c0["curl"][f][j]), float(c1["curl"][f][j]), k))
		curl.append(row)
	return {"dx": lerp(float(c0["dx"]), float(c1["dx"]), k), "curl": curl, "thumb": (c0["thumb"] as Vector2).lerp(c1["thumb"], k)}

func strum_vel(t: float) -> float:
	return (C.strum_at(t + 0.01) - C.strum_at(t - 0.01)) / 0.02

func free_weight(s: String, t: float) -> float:
	var w = 0.0
	for fh in free_hands:
		if fh["hand"] != s: continue
		var a: float = fh["window"][0]; var b: float = fh["window"][1]; var bl: float = fh["blend_s"]
		w = max(w, C.smooth01((t - a) / bl) * (1.0 - C.smooth01((t - (b - bl)) / bl)))
	return w

# strongest active override for hand s: [weight, target dict] (weight 0 = none)
func override_for(s: String, t: float, T: Transform3D) -> Array:
	var best = [0.0, {}]
	for o in hand_overrides:
		if String(o.hand) != s: continue
		var w: float = o.weight(t)
		if w > best[0]: best = [w, o.target(t, T)]
	return best

# windows where a hand may leave the instrument (QA skips that hand's grip checks there)
func free_windows() -> Dictionary:
	var out = {}
	for fh in free_hands:
		var k = String(fh["hand"]) + "Hand"
		if not out.has(k): out[k] = []
		out[k].append(fh["window"])
	for o in hand_overrides:
		if o.has_method("window"):
			var k = String(o.hand) + "Hand"
			if not out.has(k): out[k] = []
			out[k].append(o.window())
	return out

# ---------------------------------------------------------------- per frame
var _clip_rot := {}
func _save_clip(s: String) -> void:
	_clip_rot[s] = {}
	for n in ["Arm", "ForeArm", "Hand"]:
		var b: int = bidx[s + n]; _clip_rot[s][b] = skel.get_bone_pose_rotation(b)
	for f in hand_rest[s]["fingers"].values():
		for e in f: _clip_rot[s][e[0]] = skel.get_bone_pose_rotation(e[0])

func _blend_clip(s: String, w: float) -> void:
	if w <= 0.0 or not _clip_rot.has(s): return
	for b in _clip_rot[s].keys(): skel.set_bone_pose_rotation(b, skel.get_bone_pose_rotation(b).slerp(_clip_rot[s][b], w))

func pose(t: float) -> void:
	var cw = carry_weight(t)
	var wf = max(free_weight(fretting, t), cw); var ws = max(free_weight(strumming, t), cw)
	if wf > 0.0: _save_clip(fretting)
	if ws > 0.0: _save_clip(strumming)
	if cw < 1.0:
		if layer != null: layer.pose(t)
		else: guitar_and_hands(t)
		if fret != null: fret.pose(t)
	if cw > 0.0: _carry_place(t, cw)
	_blend_clip(fretting, wf); _blend_clip(strumming, ws)
	C_last_t = t

# ---------------------------------------------------------------- carry (not played): e.g. slung on the back, hands free (the clip's)
# Window weight eases in / out over blend_s; while easing, the instrument moves from where the playing pose put it to the carry pose and
# both hands blend back to the clip. Slung frame (torso frame: x left, y up, z forward): instrument +X (headstock) along x_dir, its top
# (+Z) along z_dir (default facing away from the back), body centre at pos [x, y], its back face clearance_m behind the torso's back.
func carry_weight(t: float) -> float:
	var w = 0.0
	for cw in carry:
		var a: float = cw["window"][0]; var b: float = cw["window"][1]; var bl: float = max(cw["blend_s"], 1e-4)
		w = max(w, C.smooth01((t - a) / bl) * (1.0 - C.smooth01((t - (b - bl)) / bl)))
	return w

func _carry_local(cw: Dictionary) -> Transform3D:
	var X: Vector3 = (cw["x_dir"] as Vector3).normalized(); var Z: Vector3 = cw["z_dir"]; Z = (Z - X * Z.dot(X)).normalized()
	var p: Vector2 = cw["pos"]
	return Transform3D(Basis(X, Z.cross(X).normalized(), Z), Vector3(p.x, p.y, float(torso_dims.get("back", -0.1)))) \
		* Transform3D(Basis(), Vector3(-float(GS["body"]["cx"]), 0, 0))

# push each carry pose away from the body (along the instrument's own top normal) until the skinned torso points inside the body
# outline are clearance_m behind its back face, over the solve poses (like _solve_place for the playing pose)
func _solve_carry() -> void:
	var B: Dictionary = GS["body"]
	var S = torso_samples()
	var R = solve_range(); var n_poses = int(cfg.get("solve_poses", 14))
	for cw in carry:
		var L0 = _carry_local(cw); var Li = L0.affine_inverse(); var need = -1e9
		for k in n_poses:
			C.eval_anim(R.x + (R.y - R.x) * k / max(n_poses - 1, 1))
			var Ti = C.torso_frame().affine_inverse()
			for pt in _Skin.skin(skel, S):
				var l = Li * (Ti * pt)
				var ex = (l.x - float(B["cx"])) / float(B["a"]); var ey = l.y / float(B["b"])
				if ex * ex + ey * ey > 1.0: continue
				need = max(need, l.z - float(B["z0"]) + float(cw["clearance_m"]))
		cw["local"] = L0 * Transform3D(Basis(), Vector3(0, 0, need if need > -1e8 else 0.0))
		print("[playthru instrument %s/%s] carry %s: pushed %.3f m off the body" % [C.id, name, cw["mode"], need])

func carry_transform(T: Transform3D) -> Transform3D:
	var cw: Dictionary = carry[0]
	for c in carry:
		if C.cur_t >= float(c["window"][0]) - float(c["blend_s"]): cw = c
	return skel.global_transform * (T * (cw["local"] as Transform3D))

func _carry_place(t: float, w: float) -> void:
	var T = C.torso_frame()
	var want = carry_transform(T)
	if w >= 1.0 or prop.global_transform == Transform3D(): prop.global_transform = want
	else: prop.global_transform = prop.global_transform.interpolate_with(want, w)
	if strap_mi != null: strap_mi.visible = w < 0.5

var C_last_t := -1.0
func place(t: float, T: Transform3D) -> Transform3D:
	# instrument transform in skeleton space this frame: torso frame * placement, through the sway spring
	var gx = skel.global_transform
	var want = gx * (T * Transform3D(g_rot, g_pos))
	var sw: Dictionary = cfg.get("sway", {})
	var dt = 1.0 / 30.0 if C_last_t < 0 else clamp(t - C_last_t, 0.0, 0.1)
	if C_last_t < 0: g_lag = want.origin
	var w0 = TAU * float(sw.get("hz", 3.0))
	g_lag_v += (-(w0 * w0) * (g_lag - want.origin) - 2.0 * w0 * g_lag_v) * dt
	g_lag += g_lag_v * dt
	var lagc = (g_lag - want.origin).limit_length(float(sw.get("max_m", 0.02)))
	lagc -= want.basis.z.normalized() * min(lagc.dot(want.basis.z.normalized()), 0.0)   # never sway back into the belly
	prop.global_transform = Transform3D(want.basis, want.origin + lagc)
	return gx.affine_inverse() * prop.global_transform

func guitar_and_hands(t: float) -> void:
	var gx = skel.global_transform
	var T = C.torso_frame()
	var G = place(t, T)
	var Xg = G.basis.x.normalized(); var Yg = G.basis.y.normalized(); var Zg = G.basis.z.normalized()
	var up = T.basis.y; var fwd = T.basis.z; var left = T.basis.x
	var N: Dictionary = GS["neck"]; var B: Dictionary = GS["body"]
	# ---- fretting hand: palm under the neck, thumb behind it, fingers round the front onto the board
	var ch = chord_at(t)
	var nk = G * Vector3(neck_x() + float(ch["dx"]), 0.0, float(N["zc"]))
	var dL = (Yg * 0.55 + Zg * 0.80 - Xg * 0.10).normalized()
	var nL = (Yg * 0.80 - Zg * 0.60)
	var palmL = nk - (nL - dL * nL.dot(dL)).normalized() * (float(N["r"]) + 0.018) - dL * 0.012
	var SL = C.gp(bidx[fretting + "Arm"]).origin
	var poleL = SL - up * 0.45 - fwd * 0.08 + left * 0.12
	set_hand(fretting, reach(fretting, palmL, dL, nL, poleL, G, -Zg * 0.06 - Yg * 0.04, 55.0), 0.5)
	pose_fingers(fretting, ch["curl"], ch["thumb"])
	# ---- strumming hand: forearm over the upper edge of the body, hand hanging over the strings, pick to the strings
	var sv = C.strum_at(t); var vel = strum_vel(t)
	var pick = G * Vector3(float(GP["strum_x"]), sv * float(cfg.get("strum_amplitude_m", 0.03)), float(GS["strings_z"]) + 0.006)
	var flick = deg_to_rad(clamp(-vel * 0.05, -1.0, 1.0) * 14.0)     # fingers trail the stroke
	var dR = (Xg * 0.30 - Yg * 0.88 - Zg * 0.30).normalized()
	var nR = -Zg
	var aR = dR.cross((nR - dR * nR.dot(dR)).normalized())
	dR = dR.rotated(aR, flick); nR = nR.rotated(aR, flick)
	var dev = deg_to_rad(sv * 8.0)
	dR = dR.rotated(Zg, dev); nR = nR.rotated(Zg, dev)
	var nRo = (nR - dR * nR.dot(dR)).normalized()
	var palmR = pick - nRo * 0.045 - dR * 0.035
	var poleR = G * Vector3(-0.10, float(B["b"]) + 0.06, float(B["z0"]) - 0.04)
	var curlR = cfg.get("pick_curl", [[52, 64, 36], [58, 70, 44], [62, 74, 46], [66, 76, 46]]).duplicate(true)
	var thR = _Json.vec2(cfg.get("pick_thumb", [26, 30]))
	var ov = override_for(strumming, t, T)
	var hw: float = ov[0]
	if hw > 0.0:
		# override (e.g. a throw): palm target / hand frame / elbow pole blended from the strum pose by the override weight
		var th: Dictionary = ov[1]
		palmR = palmR.lerp(th["palm"], hw); poleR = poleR.lerp(th["pole"], hw)
		var qd = Quaternion(Basis(dR, nRo, dR.cross(nRo))).slerp(Quaternion(Basis(th["d"], th["n"], (th["d"] as Vector3).cross(th["n"]))), hw)
		var Bq = Basis(qd); dR = Bq.x; nR = Bq.y
		for f in 4:
			for j in 3: curlR[f][j] = lerp(float(curlR[f][j]), float(th["curl"]), hw)
	set_hand(strumming, reach(strumming, palmR, dR, nR, poleR, G, Yg * 0.03 + Zg * 0.02, 55.0), 0.5)
	pose_fingers(strumming, curlR, thR)
	strap(gx, T)

# ---------------------------------------------------------------- strap ribbon: strap_top -> over the left shoulder -> back -> end pin
func strap(gx: Transform3D, T: Transform3D) -> void:
	if strap_mi == null or not gpts.has("strap_top") or not gpts.has("strap_bottom"): return
	if strap_surface != null and strap_surface.enabled:
		strap_surface.build(C.cur_t, T); return
	if strap_taut != null:
		strap_taut.build(gx, T); return
	var up = T.basis.y
	var fr: float = torso_dims["front"]; var bk: float = torso_dims["back"]; var hw: float = torso_dims["halfw"]
	var ls = C.gp(bidx["LeftShoulder"]).origin.lerp(C.gp(bidx["LeftArm"]).origin, 0.55) if bidx.has("LeftShoulder") else C.gp(bidx["LeftArm"]).origin
	var s1 = C.gp(bidx.get("Spine1", bidx["Spine"])).origin; var sp = C.gp(bidx["Spine"]).origin
	var Ti = T.affine_inverse()
	var lsT = Ti * ls
	var c = 0.02
	var pts = [gx.affine_inverse() * point("strap_top"),
		T * Vector3(lsT.x - 0.01, lsT.y - 0.10, fr + c),
		T * Vector3(lsT.x, lsT.y + 0.02, fr * 0.6 + c),
		ls + up * 0.07,
		T * Vector3(lsT.x - 0.01, lsT.y + 0.02, bk * 0.7 - c),
		T * Vector3(0.02, (Ti * s1).y + 0.02, bk - c),
		T * Vector3(-hw * 0.7, (Ti * sp).y - 0.02, bk * 0.8 - c),
		T * Vector3(-hw - c, (Ti * sp).y - 0.08, 0.0),
		gx.affine_inverse() * point("strap_bottom")]
	# Catmull-Rom resample + ribbon (flat against the body: side vector = tangent x outward)
	var halfw = 0.5 * float(cfg.get("strap", {}).get("width_m", 0.05))
	var P = []
	for i in pts.size() - 1:
		var p0: Vector3 = pts[max(i - 1, 0)]; var p1: Vector3 = pts[i]; var p2: Vector3 = pts[i + 1]; var p3: Vector3 = pts[min(i + 2, pts.size() - 1)]
		for k in 6:
			var u = k / 6.0
			P.append(0.5 * ((2.0 * p1) + (-p0 + p2) * u + (2.0 * p0 - 5.0 * p1 + 4.0 * p2 - p3) * u * u + (-p0 + 3.0 * p1 - 3.0 * p2 + p3) * u * u * u))
	P.append(pts[pts.size() - 1])
	var im = ImmediateMesh.new()
	im.surface_begin(Mesh.PRIMITIVE_TRIANGLE_STRIP)
	var axis0 = T.origin
	var QP = PackedVector3Array()
	for i in P.size():
		var p: Vector3 = P[i]
		var tg = ((P[min(i + 1, P.size() - 1)] as Vector3) - (P[max(i - 1, 0)] as Vector3)).normalized()
		var outv = p - (axis0 + up * up.dot(p - axis0)); outv = (outv - tg * outv.dot(tg)).normalized()
		var side = tg.cross(outv).normalized() * halfw
		im.surface_set_normal(gx.basis * outv); im.surface_add_vertex(gx * (p - side))
		im.surface_set_normal(gx.basis * outv); im.surface_add_vertex(gx * (p + side))
		QP.append(gx * (p - side)); QP.append(gx * (p + side))
	im.surface_end()
	strap_rows = 2; strap_pos = QP
	strap_gap = strap_surface.gaps(C.cur_t, QP) if strap_surface != null else PackedFloat32Array()
	strap_mi.mesh = im
	strap_mi.global_transform = Transform3D()

# ---------------------------------------------------------------- QA description (PlaythruPoseDumper.add_prop options)
func dump_options() -> Dictionary:
	var pts = {}
	for n in cfg.get("qa_points", QA_POINTS):
		if gpts.has(n): pts[n] = gpts[n]
	var caps = []
	for c in cfg.get("capsules", [{"name": "neck", "a": "body_top", "b": "headstock_end", "radius": 0.03},
			{"name": "body_core", "a": "body_bottom", "b": "body_top", "radius": 0.06}]):
		if pts.has(c["a"]) and pts.has(c["b"]): caps.append(c)
	var st = {"capsules": caps, "grips": cfg.get("grips", {"LeftHand": ["grip_neck"], "RightHand": ["strum", "grip_body"]}),
		"grip_radius_m": float(cfg.get("grip_radius_m", 0.12)), "guitar_shape": GS, "fretting_hand": fretting + "Hand",
		"strumming_hand": strumming + "Hand", "free_windows": free_windows()}
	return {"kind": kind, "owner": C.id, "points": pts, "frame_points": true, "static": st, "frame_node": prop,
		"surface_root": prop, "visible_node": C,
		"strap": func(): return {"rows": strap_rows, "pos": strap_pos, "gap": strap_gap} if strap_rows > 0 else {}}
