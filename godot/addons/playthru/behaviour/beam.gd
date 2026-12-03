class_name PlaythruBeam
extends RefCounted
## Beam / connector strips: a polyline drawn up to a fraction p of its total length, one open unit cylinder (height 1 along +Y,
## centred) per segment, stretched from point to point. Same maths as the usual three.js beam pattern (segment mid-point,
## Quaternion.setFromUnitVectors(+Y, dir), scale (r, length, r)), so instance matrices match a JS original exactly.
##   for s in PlaythruBeam.segments([a, b, c], 0.6): if s.v: S.set_matrix(key, PlaythruBeam.matrix(s, radius))
## points: [x, y, z] Arrays (doubles) or Vector3. Segments shorter than `min_len` (or past the drawn length) come back with v = false.

static func _a(p) -> Array: return [p.x, p.y, p.z] if p is Vector3 else [float(p[0]), float(p[1]), float(p[2])]

static func segments(pts: Array, p: float = 1.0, min_len: float = 0.01) -> Array:
	var P := []
	for q in pts: P.append(_a(q))
	var lens := []; var total := 0.0
	for i in range(1, P.size()):
		var l := _dist(P[i], P[i - 1]); lens.append(l); total += l
	var remain := total * clampf(p, 0.0, 1.0); var out := []
	for i in range(1, P.size()):
		var l: float = minf(lens[i - 1], remain); remain -= l
		if l <= min_len: out.append({"v": false, "i": i - 1}); continue
		var a: Array = P[i - 1]; var d := [P[i][0] - a[0], P[i][1] - a[1], P[i][2] - a[2]]
		var dl := sqrt(d[0] * d[0] + d[1] * d[1] + d[2] * d[2])
		if dl > 0.0: d = [d[0] / dl, d[1] / dl, d[2] / dl]
		var b := [a[0] + d[0] * l, a[1] + d[1] * l, a[2] + d[2] * l]
		out.append({"v": true, "i": i - 1, "a": a, "b": b, "l": l, "mid": [(a[0] + b[0]) * 0.5, (a[1] + b[1]) * 0.5, (a[2] + b[2]) * 0.5], "q": quat_from_y(d)})
	return out

static func _dist(a: Array, b: Array) -> float:
	var dx: float = a[0] - b[0]; var dy: float = a[1] - b[1]; var dz: float = a[2] - b[2]
	return sqrt(dx * dx + dy * dy + dz * dz)

## Quaternion.setFromUnitVectors((0, 1, 0), d) -> [x, y, z, w]
static func quat_from_y(d: Array) -> Array:
	var r: float = d[1] + 1.0; var q: Array
	if r < 2.220446049250313e-16: q = [0.0, 0.0, 1.0, 0.0]   # d = -Y: three.js picks (0, -from.z, from.y, 0) = (0, 0, 1, 0)
	else: q = [d[2], 0.0, -d[0], r]   # from x d with from = (0, 1, 0), w = from.d + 1
	var n := sqrt(q[0] * q[0] + q[1] * q[1] + q[2] * q[2] + q[3] * q[3])
	return [q[0] / n, q[1] / n, q[2] / n, q[3] / n]

## world matrix (column-major) of a segment's cylinder of radius r: compose(mid, q, (r, l, r)), optionally under a parent matrix
static func matrix(seg: Dictionary, r: float) -> Array:
	var q: Array = seg["q"]; var x: float = q[0]; var y: float = q[1]; var z: float = q[2]; var w: float = q[3]
	var x2 := x + x; var y2 := y + y; var z2 := z + z
	var xx := x * x2; var xy := x * y2; var xz := x * z2; var yy := y * y2; var yz := y * z2; var zz := z * z2
	var wx := w * x2; var wy := w * y2; var wz := w * z2; var l: float = seg["l"]; var p: Array = seg["mid"]
	return [(1.0 - (yy + zz)) * r, (xy + wz) * r, (xz - wy) * r, 0.0,
		(xy - wz) * l, (1.0 - (xx + zz)) * l, (yz + wx) * l, 0.0,
		(xz + wy) * r, (yz - wx) * r, (1.0 - (xx + yy)) * r, 0.0, p[0], p[1], p[2], 1.0]

## The first point along a polyline that enters an upright capsule (|xz - c.xz| < r and c.y + y_lo < y < c.y + y_hi), sampled every
## ~1 unit: a beam blocked by a character. blockers: [{x, y, z}]. Returns {pts (cut at the last free sample), hit (or null), seg (index of
## the blocked segment, pts.size() if free)}.
static func block(pts: Array, blockers: Array, r: float, y_lo: float, y_hi: float) -> Dictionary:
	var P := []
	for q in pts: P.append(_a(q))
	for i in range(1, P.size()):
		var a: Array = P[i - 1]; var b: Array = P[i]; var n := maxi(1, int(ceil(_dist(a, b))))
		for k in range(1, n + 1):
			var u := float(k) / n; var p := [a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u, a[2] + (b[2] - a[2]) * u]
			for h in blockers:
				if Vector2(p[0] - float(h["x"]), p[2] - float(h["z"])).length() < r and p[1] > float(h["y"]) + y_lo and p[1] < float(h["y"]) + y_hi:
					var w := float(maxi(0, k - 1)) / n; var hit := [a[0] + (b[0] - a[0]) * w, a[1] + (b[1] - a[1]) * w, a[2] + (b[2] - a[2]) * w]
					var out := P.slice(0, i); out.append(hit)
					return {"pts": out, "hit": hit, "seg": i - 1}
	return {"pts": P, "hit": null, "seg": P.size()}

## A cable / rope hanging between a and b as n straight segments along a parabola (sag = drop at the middle):
## p(u) = lerp(a, b, u) - (0, 4 sag u (1 - u), 0). Same segment dicts as segments() (use matrix(seg, radius); `overlap` lengthens
## each piece so the joints close).
static func sag_segments(a, b, sag: float, n: int, overlap: float = 0.0) -> Array:
	var A := _a(a); var B := _a(b); var out := []
	var P := func(u: float) -> Array: return [A[0] + (B[0] - A[0]) * u, A[1] + (B[1] - A[1]) * u - sag * 4.0 * u * (1.0 - u), A[2] + (B[2] - A[2]) * u]
	for k in n:
		var p0: Array = P.call(float(k) / n); var p1: Array = P.call(float(k + 1) / n)
		var d := [p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]]; var l := sqrt(d[0] * d[0] + d[1] * d[1] + d[2] * d[2])
		if l > 0.0: d = [d[0] / l, d[1] / l, d[2] / l]
		out.append({"v": true, "i": k, "a": p0, "b": p1, "l": l + overlap, "mid": [(p0[0] + p1[0]) * 0.5, (p0[1] + p1[1]) * 0.5, (p0[2] + p1[2]) * 0.5], "q": quat_from_y(d)})
	return out

## A camera-facing quad of size s at p (a three.js Sprite: unit quad in the camera's view plane): column-major matrix for a 1x1 plane
## mesh. cam_q = the camera's world quaternion [x, y, z, w].
static func billboard(p, cam_q: Array, s: float) -> Array:
	var P := _a(p); var x: float = cam_q[0]; var y: float = cam_q[1]; var z: float = cam_q[2]; var w: float = cam_q[3]
	var x2 := x + x; var y2 := y + y; var z2 := z + z
	var xx := x * x2; var xy := x * y2; var xz := x * z2; var yy := y * y2; var yz := y * z2; var zz := z * z2
	var wx := w * x2; var wy := w * y2; var wz := w * z2
	return [(1.0 - (yy + zz)) * s, (xy + wz) * s, (xz - wy) * s, 0.0, (xy - wz) * s, (1.0 - (xx + zz)) * s, (yz + wx) * s, 0.0,
		(xz + wy) * s, (yz - wx) * s, (1.0 - (xx + yy)) * s, 0.0, P[0], P[1], P[2], 1.0]
