class_name PlaythruThreeCam
extends RefCounted
## three.js-compatible camera orientation math on double-precision float Arrays (Godot's Vector3 / Quaternion are float32 in
## standard builds), so a camera rig ported from a three.js engine gives the same quaternion to ~1e-12. Quaternions are
## [x, y, z, w] (three.js order); cameras look down -Z with +Y up in both engines, so the result goes straight into
## Basis(Quaternion(q[0], q[1], q[2], q[3])).
##   PlaythruThreeCam.look_at(eye, target, up)   = Object3D.lookAt for a camera (Matrix4.lookAt + Quaternion.setFromRotationMatrix)
##   PlaythruThreeCam.rotate_z(q, rad)           = Object3D.rotateZ (local axis)
##   PlaythruThreeCam.aim(eye, target, fov, roll_deg = 0, near_k = 0.02, near_min = 0.5, far = 120000)
##       -> {p, q, fov, near, far}: a typical "aim the camera at a target" helper (near = max(near_min, |eye - target| * near_k))

static func _sub(a: Array, b: Array) -> Array: return [float(a[0]) - float(b[0]), float(a[1]) - float(b[1]), float(a[2]) - float(b[2])]
static func _cross(a: Array, b: Array) -> Array:
	return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]
static func _len(a: Array) -> float: return sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2])
## three.js Vector3.normalize = divideScalar(length || 1) = multiplyScalar(1 / length)
static func _norm(a: Array) -> Array:
	var l := _len(a); var k := 1.0 / (l if l != 0.0 else 1.0)
	return [a[0] * k, a[1] * k, a[2] * k]

## rotation (columns x, y, z) of Matrix4.lookAt(eye, target, up): z = normalize(eye - target), x = normalize(up x z), y = z x x
static func look_at_basis(eye: Array, target: Array, up: Array = [0.0, 1.0, 0.0]) -> Array:
	var z := _sub(eye, target)
	if z[0] * z[0] + z[1] * z[1] + z[2] * z[2] == 0.0: z[2] = 1.0
	z = _norm(z)
	var x := _cross(up, z)
	if x[0] * x[0] + x[1] * x[1] + x[2] * x[2] == 0.0:
		if absf(float(up[2])) == 1.0: z[0] += 0.0001
		else: z[2] += 0.0001
		z = _norm(z); x = _cross(up, z)
	x = _norm(x)
	return [x, _cross(z, x), z]

## Quaternion.setFromRotationMatrix for a pure rotation given by its columns [x, y, z]
static func quat_from_basis(cols: Array) -> Array:
	var X: Array = cols[0]; var Y: Array = cols[1]; var Z: Array = cols[2]
	var m11: float = X[0]; var m21: float = X[1]; var m31: float = X[2]
	var m12: float = Y[0]; var m22: float = Y[1]; var m32: float = Y[2]
	var m13: float = Z[0]; var m23: float = Z[1]; var m33: float = Z[2]
	var tr := m11 + m22 + m33; var s: float
	if tr > 0.0:
		s = 0.5 / sqrt(tr + 1.0)
		return [(m32 - m23) * s, (m13 - m31) * s, (m21 - m12) * s, 0.25 / s]
	elif m11 > m22 and m11 > m33:
		s = 2.0 * sqrt(1.0 + m11 - m22 - m33)
		return [0.25 * s, (m12 + m21) / s, (m13 + m31) / s, (m32 - m23) / s]
	elif m22 > m33:
		s = 2.0 * sqrt(1.0 + m22 - m11 - m33)
		return [(m12 + m21) / s, 0.25 * s, (m23 + m32) / s, (m13 - m31) / s]
	s = 2.0 * sqrt(1.0 + m33 - m11 - m22)
	return [(m13 + m31) / s, (m23 + m32) / s, 0.25 * s, (m21 - m12) / s]

## camera / light orientation looking from eye at target (Object3D.lookAt for cameras and lights)
static func look_at(eye: Array, target: Array, up: Array = [0.0, 1.0, 0.0]) -> Array:
	return quat_from_basis(look_at_basis(eye, target, up))

## Quaternion.multiply (a * b), three.js formula
static func quat_mul(a: Array, b: Array) -> Array:
	var qax: float = a[0]; var qay: float = a[1]; var qaz: float = a[2]; var qaw: float = a[3]
	var qbx: float = b[0]; var qby: float = b[1]; var qbz: float = b[2]; var qbw: float = b[3]
	return [qax * qbw + qaw * qbx + qay * qbz - qaz * qby, qay * qbw + qaw * qby + qaz * qbx - qax * qbz,
		qaz * qbw + qaw * qbz + qax * qby - qay * qbx, qaw * qbw - qax * qbx - qay * qby - qaz * qbz]

static func quat_axis_angle(axis: Array, rad: float) -> Array:
	var s := sin(rad / 2.0)
	return [axis[0] * s, axis[1] * s, axis[2] * s, cos(rad / 2.0)]

## Object3D.rotateZ(rad): rotate about the object's own Z axis
static func rotate_z(q: Array, rad: float) -> Array: return quat_mul(q, quat_axis_angle([0.0, 0.0, 1.0], rad))

static func aim(eye: Array, target: Array, fov: float, roll_deg: float = 0.0, near_k: float = 0.02, near_min: float = 0.5, far: float = 120000.0) -> Dictionary:
	var q := look_at(eye, target)
	if roll_deg != 0.0: q = rotate_z(q, roll_deg * PI / 180.0)
	return {"p": [float(eye[0]), float(eye[1]), float(eye[2])], "q": q, "fov": fov, "near": maxf(near_min, _len(_sub(eye, target)) * near_k), "far": far}

## A damped-spring camera chase that stays a PURE function of t (frames order-free, no state between frames): the rig
## fn(t) -> {pos: [x,y,z], tgt: [x,y,z], fov?, ...} is integrated (semi-implicit Euler, stiffness w, damping zeta) from
## max(t0, t - look) to t in steps of ~dt, starting at rest on the rig. Returns the rig's last dict with pos / tgt replaced
## by the sprung ones (fov defaults to 50). t0 = the shot start (the spring never looks before it).
static func spring_follow(fn: Callable, t: float, t0: float, w: float = 6.0, zeta: float = 0.72, look_s: float = 1.2, dt: float = 1.0 / 120.0) -> Dictionary:
	var ts := maxf(t0, t - look_s); var s0: Dictionary = fn.call(ts)
	var p: Array = (s0["pos"] as Array).duplicate(); var q: Array = (s0["tgt"] as Array).duplicate(); var vp := [0.0, 0.0, 0.0]; var vq := [0.0, 0.0, 0.0]
	var n := maxi(0, int(round((t - ts) / dt))); var h := (t - ts) / n if n > 0 else 0.0; var last := s0
	for i in range(1, n + 1):
		var d: Dictionary = fn.call(ts + i * h); last = d
		for pair in [[p, vp, d["pos"]], [q, vq, d["tgt"]]]:
			var x: Array = pair[0]; var v: Array = pair[1]; var g: Array = pair[2]
			for c in 3:
				var acc: float = w * w * (float(g[c]) - x[c]) - 2.0 * zeta * w * v[c]
				v[c] += acc * h
			for c in 3: x[c] += v[c] * h
	var out := last.duplicate(); out["pos"] = p; out["tgt"] = q; out["fov"] = last.get("fov", 50.0)
	return out
