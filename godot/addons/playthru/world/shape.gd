class_name PlaythruShape
extends RefCounted
## 2D shape (outline + holes) with three.js Shape/Path point extraction (moveTo / lineTo / absarc / closePath) and an
## ExtrudeGeometry port for the no-bevel case (straight extrusion along +z, non-indexed, flat normals, same layer and
## side-wall order as three.js). Triangulation uses Godot's ear clipping (holes are bridged into the outline), so the
## triangle LAYOUT of the caps may differ from three.js (earcut) while covering exactly the same area.
##   var s = PlaythruShape.new(); s.move_to(-1, 0); s.line_to(1, 0); s.line_to(0, 2); s.close_path()
##   var g = PlaythruShape.extrude([s], {depth = 4, curveSegments = 12})

var curves := []          # each: {"t": "line", "a": Vector2-like [x,y], "b": [x,y]} or {"t": "arc", cx, cy, r, a0, a1, cw}
var cur := [0.0, 0.0]
var holes := []           # Array of PlaythruShape (paths)

func move_to(x: float, y: float) -> PlaythruShape:
	cur = [x, y]; return self

func line_to(x: float, y: float) -> PlaythruShape:
	curves.append({"t": "line", "a": cur.duplicate(), "b": [x, y]}); cur = [x, y]; return self

static func _arc_point(c: Dictionary, t: float) -> Array:
	var delta: float = c["a1"] - c["a0"]; var same := absf(delta) < 2.220446049250313e-16
	while delta < 0: delta += TAU
	while delta > TAU: delta -= TAU
	if delta < 2.220446049250313e-16: delta = 0.0 if same else TAU
	if c["cw"] and not same: delta = -TAU if delta == TAU else delta - TAU
	var ang: float = c["a0"] + t * delta
	return [c["cx"] + c["r"] * cos(ang), c["cy"] + c["r"] * sin(ang)]

func absarc(cx: float, cy: float, r: float, a0: float, a1: float, cw: bool = false) -> PlaythruShape:
	var c := {"t": "arc", "cx": cx, "cy": cy, "r": r, "a0": a0, "a1": a1, "cw": cw}
	if curves.size() > 0:
		var p0 := _arc_point(c, 0.0)
		if p0[0] != cur[0] or p0[1] != cur[1]: line_to(p0[0], p0[1])
	curves.append(c); cur = _arc_point(c, 1.0); return self

func close_path() -> PlaythruShape:
	if curves.is_empty(): return self
	var s := _curve_point(curves[0], 0.0); var e := _curve_point(curves[-1], 1.0)
	if s[0] != e[0] or s[1] != e[1]: curves.append({"t": "line", "a": e, "b": s})
	return self

static func _curve_point(c: Dictionary, t: float) -> Array:
	if c["t"] == "line":
		if t == 1.0: return c["b"].duplicate()
		return [(c["b"][0] - c["a"][0]) * t + c["a"][0], (c["b"][1] - c["a"][1]) * t + c["a"][1]]
	return _arc_point(c, t)

## CurvePath.getPoints(divisions)
func get_points(divisions: int = 12) -> Array:
	var pts := []; var last = null
	for c in curves:
		var res := 1 if c["t"] == "line" else divisions * 2   # EllipseCurve: divisions * 2
		for d in res + 1:
			var p := _curve_point(c, float(d) / res)
			if last != null and last[0] == p[0] and last[1] == p[1]: continue
			pts.append(p); last = p
	return pts

static func _area(pts: Array) -> float:
	var n := pts.size(); var a := 0.0
	var p := n - 1
	for q in n:
		a += pts[p][0] * pts[q][1] - pts[q][0] * pts[p][1]; p = q
	return a * 0.5

static func _remove_dup_end(pts: Array) -> void:
	if pts.size() > 2 and pts[0][0] == pts[-1][0] and pts[0][1] == pts[-1][1]: pts.pop_back()

## ear-clip the outline with holes bridged in -> faces as index triples into contour + holes (concatenated)
static func _triangulate(contour: Array, hole_list: Array) -> Array:
	var all := contour.duplicate(); var poly := []   # indices into all
	for i in contour.size(): poly.append(i)
	for h in hole_list:
		var base := all.size(); all.append_array(h)
		# bridge from the hole's rightmost vertex to the nearest visible outline vertex (simple: nearest vertex)
		var hi := 0
		for i in h.size():
			if h[i][0] > h[hi][0]: hi = i
		var hp: Array = h[hi]; var best := 0; var bd := INF
		for k in poly.size():
			var p: Array = all[poly[k]]
			if p[0] < hp[0]: continue
			var d: float = (p[0] - hp[0]) * (p[0] - hp[0]) + (p[1] - hp[1]) * (p[1] - hp[1])
			if d < bd: bd = d; best = k
		var ins := [poly[best]]
		for j in h.size() + 1: ins.append(base + (hi + j) % h.size())
		poly = poly.slice(0, best) + ins + poly.slice(best)
	var pv := PackedVector2Array()
	for i in poly: pv.append(Vector2(all[i][0], all[i][1]))
	var tri := Geometry2D.triangulate_polygon(pv)
	var faces := []
	for t in range(0, tri.size(), 3): faces.append([poly[tri[t]], poly[tri[t + 1]], poly[tri[t + 2]]])
	return faces

## ExtrudeGeometry(shapes, {depth, steps = 1, curveSegments = 12}) without bevel
static func extrude(shapes: Array, opts: Dictionary) -> PlaythruGeo:
	var g := PlaythruGeo.new(); g.indexed = false
	var depth: float = opts.get("depth", 1.0); var steps: int = opts.get("steps", 1); var cs: int = opts.get("curveSegments", 12)
	for shape in shapes:
		var verts: Array = shape.get_points(cs)
		var hl := []
		for h in shape.holes: hl.append(h.get_points(cs))
		var reverse := not (_area(verts) < 0)
		if reverse:
			verts.reverse()
			for k in hl.size():
				if _area(hl[k]) < 0: hl[k].reverse()
		_remove_dup_end(verts)
		for h in hl: _remove_dup_end(h)
		var faces := _triangulate(verts, hl)
		var contour := verts; var allv := verts.duplicate()
		for h in hl: allv.append_array(h)
		var vlen := allv.size()
		var P := []   # layered vertex positions
		for s in steps + 1:
			for v in allv: P.append([v[0], v[1], depth / steps * s])
		var f3 := func(a: int, b: int, c: int) -> void:
			for i in [a, b, c]: g.pos.append(P[i][0]); g.pos.append(P[i][1]); g.pos.append(P[i][2])
		for f in faces: f3.call(f[2], f[1], f[0])
		for f in faces: f3.call(f[0] + vlen * steps, f[1] + vlen * steps, f[2] + vlen * steps)
		var lo := 0
		for ring in [contour] + hl:
			var i: int = ring.size()
			while true:
				i -= 1
				if i < 0: break
				var j := i; var k := i - 1
				if k < 0: k = ring.size() - 1
				for s in steps:
					var a := lo + j + vlen * s; var b := lo + k + vlen * s; var c := lo + k + vlen * (s + 1); var d := lo + j + vlen * (s + 1)
					f3.call(a, b, d); f3.call(b, c, d)
			lo += ring.size()
	g.compute_vertex_normals()
	return g
