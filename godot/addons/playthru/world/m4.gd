class_name PlaythruM4
extends RefCounted
## 4x4 matrices as plain Arrays of 16 doubles in COLUMN-MAJOR order (three.js Matrix4.elements layout), with the same
## formulas and operation order as three.js, so transforms applied to Float32 vertex data round identically.
## Godot's Transform3D is float32: use these for building, convert with to_transform() only at the end.

static func identity() -> Array:
	return [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]

## row-major set (like Matrix4.set)
static func rows(n11, n12, n13, n14, n21, n22, n23, n24, n31, n32, n33, n34, n41, n42, n43, n44) -> Array:
	return [float(n11), float(n21), float(n31), float(n41), float(n12), float(n22), float(n32), float(n42),
		float(n13), float(n23), float(n33), float(n43), float(n14), float(n24), float(n34), float(n44)]

static func translation(x: float, y: float, z: float) -> Array:
	return rows(1, 0, 0, x, 0, 1, 0, y, 0, 0, 1, z, 0, 0, 0, 1)

static func rot_x(t: float) -> Array:
	var c := cos(t); var s := sin(t)
	return rows(1, 0, 0, 0, 0, c, -s, 0, 0, s, c, 0, 0, 0, 0, 1)

static func rot_y(t: float) -> Array:
	var c := cos(t); var s := sin(t)
	return rows(c, 0, s, 0, 0, 1, 0, 0, -s, 0, c, 0, 0, 0, 0, 1)

static func rot_z(t: float) -> Array:
	var c := cos(t); var s := sin(t)
	return rows(c, -s, 0, 0, s, c, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)

static func scaling(x: float, y: float, z: float) -> Array:
	return rows(x, 0, 0, 0, 0, y, 0, 0, 0, 0, z, 0, 0, 0, 0, 1)

## Quaternion.setFromEuler (order XYZ) -> [x, y, z, w]
static func quat_from_euler(x: float, y: float, z: float) -> Array:
	var c1 := cos(x / 2.0); var c2 := cos(y / 2.0); var c3 := cos(z / 2.0)
	var s1 := sin(x / 2.0); var s2 := sin(y / 2.0); var s3 := sin(z / 2.0)
	return [s1 * c2 * c3 + c1 * s2 * s3, c1 * s2 * c3 - s1 * c2 * s3, c1 * c2 * s3 + s1 * s2 * c3, c1 * c2 * c3 - s1 * s2 * s3]

## Matrix4.compose(position, quaternion, scale)
static func compose(px: float, py: float, pz: float, q: Array, sx: float = 1.0, sy: float = 1.0, sz: float = 1.0) -> Array:
	var x: float = q[0]; var y: float = q[1]; var z: float = q[2]; var w: float = q[3]
	var x2 := x + x; var y2 := y + y; var z2 := z + z
	var xx := x * x2; var xy := x * y2; var xz := x * z2
	var yy := y * y2; var yz := y * z2; var zz := z * z2
	var wx := w * x2; var wy := w * y2; var wz := w * z2
	return [(1.0 - (yy + zz)) * sx, (xy + wz) * sx, (xz - wy) * sx, 0.0,
		(xy - wz) * sy, (1.0 - (xx + zz)) * sy, (yz + wx) * sy, 0.0,
		(xz + wy) * sz, (yz - wx) * sz, (1.0 - (xx + yy)) * sz, 0.0,
		px, py, pz, 1.0]

## Object3D local matrix: position, Euler XYZ rotation, scale
static func trs(px: float, py: float, pz: float, rx: float = 0.0, ry: float = 0.0, rz: float = 0.0, sx: float = 1.0, sy: float = 1.0, sz: float = 1.0) -> Array:
	return compose(px, py, pz, quat_from_euler(rx, ry, rz), sx, sy, sz)

## Matrix4.makeRotationFromEuler (order XYZ)
static func rot_euler(x: float, y: float, z: float) -> Array:
	var a := cos(x); var b := sin(x); var c := cos(y); var d := sin(y); var e := cos(z); var f := sin(z)
	var ae := a * e; var af := a * f; var be := b * e; var bf := b * f
	var t := identity()
	t[0] = c * e; t[4] = -c * f; t[8] = d
	t[1] = af + be * d; t[5] = ae - bf * d; t[9] = -b * c
	t[2] = bf - ae * d; t[6] = be + af * d; t[10] = a * c
	return t

## a * b (Matrix4.multiplyMatrices)
static func mul(a: Array, b: Array) -> Array:
	var a11: float = a[0]; var a12: float = a[4]; var a13: float = a[8]; var a14: float = a[12]
	var a21: float = a[1]; var a22: float = a[5]; var a23: float = a[9]; var a24: float = a[13]
	var a31: float = a[2]; var a32: float = a[6]; var a33: float = a[10]; var a34: float = a[14]
	var a41: float = a[3]; var a42: float = a[7]; var a43: float = a[11]; var a44: float = a[15]
	var b11: float = b[0]; var b12: float = b[4]; var b13: float = b[8]; var b14: float = b[12]
	var b21: float = b[1]; var b22: float = b[5]; var b23: float = b[9]; var b24: float = b[13]
	var b31: float = b[2]; var b32: float = b[6]; var b33: float = b[10]; var b34: float = b[14]
	var b41: float = b[3]; var b42: float = b[7]; var b43: float = b[11]; var b44: float = b[15]
	var t := []; t.resize(16)
	t[0] = a11 * b11 + a12 * b21 + a13 * b31 + a14 * b41
	t[4] = a11 * b12 + a12 * b22 + a13 * b32 + a14 * b42
	t[8] = a11 * b13 + a12 * b23 + a13 * b33 + a14 * b43
	t[12] = a11 * b14 + a12 * b24 + a13 * b34 + a14 * b44
	t[1] = a21 * b11 + a22 * b21 + a23 * b31 + a24 * b41
	t[5] = a21 * b12 + a22 * b22 + a23 * b32 + a24 * b42
	t[9] = a21 * b13 + a22 * b23 + a23 * b33 + a24 * b43
	t[13] = a21 * b14 + a22 * b24 + a23 * b34 + a24 * b44
	t[2] = a31 * b11 + a32 * b21 + a33 * b31 + a34 * b41
	t[6] = a31 * b12 + a32 * b22 + a33 * b32 + a34 * b42
	t[10] = a31 * b13 + a32 * b23 + a33 * b33 + a34 * b43
	t[14] = a31 * b14 + a32 * b24 + a33 * b34 + a34 * b44
	t[3] = a41 * b11 + a42 * b21 + a43 * b31 + a44 * b41
	t[7] = a41 * b12 + a42 * b22 + a43 * b32 + a44 * b42
	t[11] = a41 * b13 + a42 * b23 + a43 * b33 + a44 * b43
	t[15] = a41 * b14 + a42 * b24 + a43 * b34 + a44 * b44
	return t

## Matrix3 normal matrix (inverse transpose of the upper 3x3), 9 values column-major
static func normal_matrix(m: Array) -> Array:
	var n11: float = m[0]; var n21: float = m[1]; var n31: float = m[2]
	var n12: float = m[4]; var n22: float = m[5]; var n32: float = m[6]
	var n13: float = m[8]; var n23: float = m[9]; var n33: float = m[10]
	var t11 := n33 * n22 - n32 * n23; var t12 := n32 * n13 - n33 * n12; var t13 := n23 * n12 - n22 * n13
	var det := n11 * t11 + n21 * t12 + n31 * t13
	if det == 0.0: return [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
	var di := 1.0 / det
	var e := []; e.resize(9)
	e[0] = t11 * di; e[1] = (n31 * n23 - n33 * n21) * di; e[2] = (n32 * n21 - n31 * n22) * di
	e[3] = t12 * di; e[4] = (n33 * n11 - n31 * n13) * di; e[5] = (n31 * n12 - n32 * n11) * di
	e[6] = t13 * di; e[7] = (n21 * n13 - n23 * n11) * di; e[8] = (n22 * n11 - n21 * n12) * di
	# transpose
	var tmp: float
	tmp = e[1]; e[1] = e[3]; e[3] = tmp
	tmp = e[2]; e[2] = e[6]; e[6] = tmp
	tmp = e[5]; e[5] = e[7]; e[7] = tmp
	return e

static func is_identity_linear(m: Array) -> bool:
	return m[0] == 1.0 and m[1] == 0.0 and m[2] == 0.0 and m[4] == 0.0 and m[5] == 1.0 and m[6] == 0.0 and m[8] == 0.0 and m[9] == 0.0 and m[10] == 1.0

static func to_transform(m: Array) -> Transform3D:
	return Transform3D(Basis(Vector3(m[0], m[1], m[2]), Vector3(m[4], m[5], m[6]), Vector3(m[8], m[9], m[10])), Vector3(m[12], m[13], m[14]))
