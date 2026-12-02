class_name PlaythruBurst
extends RefCounted
## Closed-form particle bursts: every particle's position, spin, size and colour is a pure function of (t, emitter), so any
## (sub-)frame can be evaluated alone and two runs give identical frames. Same formulas, random-number order and caps as the
## common three.js "InstancedMesh burst" pattern (mulberry32 per emitter seed, ballistic arc, cubic shrink, XYZ Euler tumble),
## so a burst authored in JS ports with the same instance matrices.
##   var B := PlaythruBurst.new(260, PlaythruColor3.hex("#e8dcc6"))
##   var r := B.run(t, [{t0, x, y, z, n, speed, up, g, dur, seed, colors?, size?, cone?, sx?, sz?, floor?, tag?}, ...])
##   r = {n, m: PackedFloat32Array(16 n) column-major instance matrices (three.js instanceMatrix layout), c: PackedFloat32Array(3 n)
##        linear RGB per instance, e: PackedInt32Array(n) emitter index of each instance}
## Emitter defaults: n 16, speed 60, up 40, g 160, dur 0.9, seed 1, cone 0.6, size 1, sx = sz = 1, floor -1e9.
## colors: '#rrggbb' strings (sRGB, converted to linear like three.js Color) or linear [r, g, b]; cycled per particle.

const Rng = preload("res://addons/playthru/world/rng.gd")
const C3 = preload("res://addons/playthru/world/color3.gd")

var cap := 64
var base := [1.0, 1.0, 1.0]
var _cc := {}

func _init(capacity: int = 64, base_color: Array = [1.0, 1.0, 1.0]) -> void:
	cap = capacity; base = base_color

func _col(c) -> Array:
	if c is Array: return c
	if not _cc.has(c): _cc[c] = C3.hex(c)
	return _cc[c]

func run(t: float, events: Array) -> Dictionary:
	var m := PackedFloat32Array(); var col := PackedFloat32Array(); var em := PackedInt32Array()
	var k := 0
	for ei in events.size():
		var e: Dictionary = events[ei]
		var dur: float = float(e.get("dur", 0.9))
		var s: float = t - float(e["t0"])
		if s < 0.0 or s > dur: continue
		var rnd := Rng.new(int(e.get("seed", 1)))
		var n: int = int(e.get("n", 16)); var cone: float = float(e.get("cone", 0.6)); var speed: float = float(e.get("speed", 60.0))
		var up: float = float(e.get("up", 40.0)); var g: float = float(e.get("g", 160.0)); var size: float = float(e.get("size", 1.0))
		var sx: float = float(e.get("sx", 1.0)); var sz: float = float(e.get("sz", 1.0)); var flo: float = float(e.get("floor", -1e9))
		var cols = e.get("colors", null)
		var i := 0
		while i < n and k < cap:
			var a := rnd.next() * PI * 2.0; var el := cone * rnd.next(); var sp := speed * (0.4 + 0.6 * rnd.next())
			var vx := cos(a) * cos(el) * sp * sx; var vz := sin(a) * cos(el) * sp * sz; var vy := up * (0.5 + rnd.next()) + sin(el) * sp
			var life := dur * (0.6 + 0.4 * rnd.next())
			if s > life:
				rnd.next(); rnd.next(); i += 1; continue   # (the JS original draws 2 here, 3 on the live path: kept for parity)
			var sc := size * (1.0 - pow(s / life, 3.0)) * (0.5 + rnd.next())
			var rx := s * 7.0 * rnd.next(); var ry := s * 9.0 * rnd.next()
			_compose(m, e["x"] + vx * s, maxf(flo, e["y"] + vy * s - 0.5 * g * s * s), e["z"] + vz * s, rx, ry, sc)
			var c: Array = _col(cols[i % cols.size()]) if cols != null and cols.size() > 0 else base
			col.append(c[0]); col.append(c[1]); col.append(c[2]); em.append(ei)
			k += 1; i += 1
	return {"n": k, "m": m, "c": col, "e": em}

## Matrix4.compose(p, Quaternion.setFromEuler(Euler(rx, ry, 0, 'XYZ')), (sc, sc, sc)) appended column-major
static func _compose(m: PackedFloat32Array, px: float, py: float, pz: float, rx: float, ry: float, sc: float) -> void:
	var c1 := cos(rx / 2.0); var c2 := cos(ry / 2.0); var s1 := sin(rx / 2.0); var s2 := sin(ry / 2.0)
	var x := s1 * c2; var y := c1 * s2; var z := s1 * s2; var w := c1 * c2   # (rz = 0: c3 = 1, s3 = 0)
	var x2 := x + x; var y2 := y + y; var z2 := z + z
	var xx := x * x2; var xy := x * y2; var xz := x * z2; var yy := y * y2; var yz := y * z2; var zz := z * z2
	var wx := w * x2; var wy := w * y2; var wz := w * z2
	m.append_array([(1.0 - (yy + zz)) * sc, (xy + wz) * sc, (xz - wy) * sc, 0.0,
		(xy - wz) * sc, (1.0 - (xx + zz)) * sc, (yz + wx) * sc, 0.0,
		(xz + wy) * sc, (yz - wx) * sc, (1.0 - (xx + yy)) * sc, 0.0, px, py, pz, 1.0])
