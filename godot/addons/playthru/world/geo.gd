class_name PlaythruGeo
extends RefCounted
## Triangle geometry with three.js BufferGeometry semantics (Float32 storage, CCW front faces, same vertex order as the
## three.js primitive generators), so procedural worlds written against three.js port to Godot with identical vertices.
## Positions/normals/uvs/colours live in PackedFloat32Arrays (every store rounds to float32 exactly like a Float32Array);
## all intermediate maths is in GDScript doubles. Convert with to_arrays()/to_mesh() (flips winding to Godot's CW).
##   var g = PlaythruGeo.box(2, 1, 1); g.translate(0, 0.5, 0); var m = g.to_mesh()

var pos := PackedFloat32Array()   # xyz per vertex
var nrm := PackedFloat32Array()   # xyz per vertex (empty = none)
var uv := PackedFloat32Array()    # uv per vertex (empty = none)
var col := PackedFloat32Array()   # rgb per vertex (empty = none), linear
var idx := PackedInt32Array()     # empty = non-indexed
var indexed := false
var nrm_i8 := false               # normals stored as normalized Int8 (voxel mesher): applyMatrix re-quantises them

func count() -> int:
	return pos.size() / 3

func clone() -> PlaythruGeo:
	var g := PlaythruGeo.new()
	g.pos = pos.duplicate(); g.nrm = nrm.duplicate(); g.uv = uv.duplicate(); g.col = col.duplicate(); g.idx = idx.duplicate()
	g.indexed = indexed; g.nrm_i8 = nrm_i8
	return g

# ------------------------------------------------------------------ transforms (BufferGeometry.applyMatrix4 etc.)
func apply_matrix4(m: Array) -> PlaythruGeo:
	var n := count()
	var e0: float = m[0]; var e1: float = m[1]; var e2: float = m[2]; var e3: float = m[3]
	var e4: float = m[4]; var e5: float = m[5]; var e6: float = m[6]; var e7: float = m[7]
	var e8: float = m[8]; var e9: float = m[9]; var e10: float = m[10]; var e11: float = m[11]
	var e12: float = m[12]; var e13: float = m[13]; var e14: float = m[14]; var e15: float = m[15]
	var persp := not (e3 == 0.0 and e7 == 0.0 and e11 == 0.0 and e15 == 1.0)
	for i in n:
		var x: float = pos[i * 3]; var y: float = pos[i * 3 + 1]; var z: float = pos[i * 3 + 2]
		var w := 1.0
		if persp: w = 1.0 / (e3 * x + e7 * y + e11 * z + e15)
		pos[i * 3] = (e0 * x + e4 * y + e8 * z + e12) * w
		pos[i * 3 + 1] = (e1 * x + e5 * y + e9 * z + e13) * w
		pos[i * 3 + 2] = (e2 * x + e6 * y + e10 * z + e14) * w
	if not nrm.is_empty():
		var nm := PlaythruM4.normal_matrix(m)
		var ident := nm == [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]
		for i in n:
			var x: float = nrm[i * 3]; var y: float = nrm[i * 3 + 1]; var z: float = nrm[i * 3 + 2]
			var nx: float = nm[0] * x + nm[3] * y + nm[6] * z
			var ny: float = nm[1] * x + nm[4] * y + nm[7] * z
			var nz: float = nm[2] * x + nm[5] * y + nm[8] * z
			var l := sqrt(nx * nx + ny * ny + nz * nz)
			if l != 0.0:
				var k := 1.0 / l; nx *= k; ny *= k; nz *= k
			if nrm_i8:
				nx = _i8n(nx); ny = _i8n(ny); nz = _i8n(nz)
			elif ident and l == 0.0:
				pass
			nrm[i * 3] = nx; nrm[i * 3 + 1] = ny; nrm[i * 3 + 2] = nz
	return self

static func _i8n(v: float) -> float:
	# normalized Int8 store + read: round(v * 127) / 127, clamped at -1
	var q := roundf(clampf(v, -1.0, 1.0) * 127.0)
	return maxf(q / 127.0, -1.0)

func translate(x: float, y: float, z: float) -> PlaythruGeo:
	return apply_matrix4(PlaythruM4.translation(x, y, z))

func rotate_x(a: float) -> PlaythruGeo:
	return apply_matrix4(PlaythruM4.rot_x(a))

func rotate_y(a: float) -> PlaythruGeo:
	return apply_matrix4(PlaythruM4.rot_y(a))

func rotate_z(a: float) -> PlaythruGeo:
	return apply_matrix4(PlaythruM4.rot_z(a))

func scale(x: float, y: float, z: float) -> PlaythruGeo:
	return apply_matrix4(PlaythruM4.scaling(x, y, z))

func normalize_normals() -> void:
	for i in count():
		var x: float = nrm[i * 3]; var y: float = nrm[i * 3 + 1]; var z: float = nrm[i * 3 + 2]
		var l := sqrt(x * x + y * y + z * z)
		if l == 0.0: l = 1.0
		var k := 1.0 / l
		nrm[i * 3] = x * k; nrm[i * 3 + 1] = y * k; nrm[i * 3 + 2] = z * k

func compute_vertex_normals() -> void:
	var n := count()
	nrm = PackedFloat32Array(); nrm.resize(n * 3); nrm_i8 = false
	if indexed:
		for t in range(0, idx.size(), 3):
			var a := idx[t]; var b := idx[t + 1]; var c := idx[t + 2]
			var cbx: float = pos[c * 3] - pos[b * 3]; var cby: float = pos[c * 3 + 1] - pos[b * 3 + 1]; var cbz: float = pos[c * 3 + 2] - pos[b * 3 + 2]
			var abx: float = pos[a * 3] - pos[b * 3]; var aby: float = pos[a * 3 + 1] - pos[b * 3 + 1]; var abz: float = pos[a * 3 + 2] - pos[b * 3 + 2]
			var x := cby * abz - cbz * aby; var y := cbz * abx - cbx * abz; var z := cbx * aby - cby * abx
			for v in [a, b, c]:
				nrm[v * 3] = nrm[v * 3] + x; nrm[v * 3 + 1] = nrm[v * 3 + 1] + y; nrm[v * 3 + 2] = nrm[v * 3 + 2] + z
	else:
		for t in range(0, n, 3):
			var cbx: float = pos[(t + 2) * 3] - pos[(t + 1) * 3]; var cby: float = pos[(t + 2) * 3 + 1] - pos[(t + 1) * 3 + 1]; var cbz: float = pos[(t + 2) * 3 + 2] - pos[(t + 1) * 3 + 2]
			var abx: float = pos[t * 3] - pos[(t + 1) * 3]; var aby: float = pos[t * 3 + 1] - pos[(t + 1) * 3 + 1]; var abz: float = pos[t * 3 + 2] - pos[(t + 1) * 3 + 2]
			var x := cby * abz - cbz * aby; var y := cbz * abx - cbx * abz; var z := cbx * aby - cby * abx
			for v in [t, t + 1, t + 2]:
				nrm[v * 3] = x; nrm[v * 3 + 1] = y; nrm[v * 3 + 2] = z
	normalize_normals()

func to_non_indexed() -> PlaythruGeo:
	if not indexed: return self
	var g := PlaythruGeo.new(); var m := idx.size()
	g.pos.resize(m * 3)
	if not nrm.is_empty(): g.nrm.resize(m * 3)
	if not uv.is_empty(): g.uv.resize(m * 2)
	if not col.is_empty(): g.col.resize(m * 3)
	for k in m:
		var i := idx[k]
		g.pos[k * 3] = pos[i * 3]; g.pos[k * 3 + 1] = pos[i * 3 + 1]; g.pos[k * 3 + 2] = pos[i * 3 + 2]
		if not nrm.is_empty(): g.nrm[k * 3] = nrm[i * 3]; g.nrm[k * 3 + 1] = nrm[i * 3 + 1]; g.nrm[k * 3 + 2] = nrm[i * 3 + 2]
		if not uv.is_empty(): g.uv[k * 2] = uv[i * 2]; g.uv[k * 2 + 1] = uv[i * 2 + 1]
		if not col.is_empty(): g.col[k * 3] = col[i * 3]; g.col[k * 3 + 1] = col[i * 3 + 1]; g.col[k * 3 + 2] = col[i * 3 + 2]
	g.nrm_i8 = nrm_i8
	return g

## Prep for rendering: non-indexed, no uv, normals present
func prep() -> PlaythruGeo:
	var o := to_non_indexed() if indexed else self
	o.uv = PackedFloat32Array()
	if o.nrm.is_empty(): o.compute_vertex_normals()
	return o

## BufferGeometryUtils.mergeGeometries (all indexed or none; attribute sets must match)
static func merge(list: Array) -> PlaythruGeo:
	var g := PlaythruGeo.new()
	if list.is_empty(): return g
	g.indexed = list[0].indexed
	var has_n: bool = not list[0].nrm.is_empty(); var has_uv: bool = not list[0].uv.is_empty(); var has_c: bool = not list[0].col.is_empty()
	var off := 0
	for p in list:
		if g.indexed:
			for i in p.idx: g.idx.append(i + off)
		g.pos.append_array(p.pos)
		if has_n: g.nrm.append_array(p.nrm)
		if has_uv: g.uv.append_array(p.uv)
		if has_c: g.col.append_array(p.col)
		off += p.count()
	g.nrm_i8 = list[0].nrm_i8
	return g

func aabb() -> AABB:
	if pos.is_empty(): return AABB()
	var lo := Vector3(INF, INF, INF); var hi := -lo
	for i in count():
		var v := Vector3(pos[i * 3], pos[i * 3 + 1], pos[i * 3 + 2]); lo = lo.min(v); hi = hi.max(v)
	return AABB(lo, hi - lo)

func tri_count() -> int:
	return (idx.size() if indexed else count()) / 3

## Godot surface arrays (front faces flipped CCW -> CW). colour gets alpha 1.
func to_arrays() -> Array:
	var a := []; a.resize(Mesh.ARRAY_MAX)
	var n := count()
	a[Mesh.ARRAY_VERTEX] = _v3arr(pos)
	if not nrm.is_empty(): a[Mesh.ARRAY_NORMAL] = _v3arr(nrm)
	if not uv.is_empty():
		var u := PackedVector2Array(); u.resize(n)
		for i in n: u[i] = Vector2(uv[i * 2], uv[i * 2 + 1])
		a[Mesh.ARRAY_TEX_UV] = u
	if not col.is_empty():
		var c := PackedColorArray(); c.resize(n)
		for i in n: c[i] = Color(col[i * 3], col[i * 3 + 1], col[i * 3 + 2], 1.0)
		a[Mesh.ARRAY_COLOR] = c
	var ii := PackedInt32Array()
	if indexed:
		ii.resize(idx.size())
		for t in range(0, idx.size(), 3): ii[t] = idx[t]; ii[t + 1] = idx[t + 2]; ii[t + 2] = idx[t + 1]
	else:
		ii.resize(n)
		for t in range(0, n, 3): ii[t] = t; ii[t + 1] = t + 2; ii[t + 2] = t + 1
	a[Mesh.ARRAY_INDEX] = ii
	return a

static func _v3arr(f: PackedFloat32Array) -> PackedVector3Array:
	var n := f.size() / 3; var o := PackedVector3Array(); o.resize(n)
	for i in n: o[i] = Vector3(f[i * 3], f[i * 3 + 1], f[i * 3 + 2])
	return o

func to_mesh(mesh: ArrayMesh = null) -> ArrayMesh:
	var m := mesh if mesh != null else ArrayMesh.new()
	m.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, to_arrays())
	return m

# ------------------------------------------------------------------ primitives (three.js r170 generators, same vertex order)
static func box(width: float = 1.0, height: float = 1.0, depth: float = 1.0, ws: int = 1, hs: int = 1, ds: int = 1) -> PlaythruGeo:
	var g := PlaythruGeo.new(); g.indexed = true
	var st := {"nv": 0}
	_box_plane(g, st, 2, 1, 0, -1, -1, depth, height, width, ds, hs)
	_box_plane(g, st, 2, 1, 0, 1, -1, depth, height, -width, ds, hs)
	_box_plane(g, st, 0, 2, 1, 1, 1, width, depth, height, ws, ds)
	_box_plane(g, st, 0, 2, 1, 1, -1, width, depth, -height, ws, ds)
	_box_plane(g, st, 0, 1, 2, 1, -1, width, height, depth, ws, hs)
	_box_plane(g, st, 0, 1, 2, -1, -1, width, height, -depth, ws, hs)
	return g

static func _box_plane(g: PlaythruGeo, st: Dictionary, u: int, v: int, w: int, udir: float, vdir: float, width: float, height: float, depth: float, gx: int, gy: int) -> void:
	var sw := width / gx; var sh := height / gy; var wh := width / 2.0; var hh := height / 2.0; var dh := depth / 2.0
	var gx1 := gx + 1; var gy1 := gy + 1; var nv0: int = st["nv"]; var cnt := 0
	for iy in gy1:
		var y := iy * sh - hh
		for ix in gx1:
			var x := ix * sw - wh
			var p := [0.0, 0.0, 0.0]; p[u] = x * udir; p[v] = y * vdir; p[w] = dh
			g.pos.append(p[0]); g.pos.append(p[1]); g.pos.append(p[2])
			var n := [0.0, 0.0, 0.0]; n[w] = 1.0 if depth > 0 else -1.0
			g.nrm.append(n[0]); g.nrm.append(n[1]); g.nrm.append(n[2])
			g.uv.append(float(ix) / gx); g.uv.append(1.0 - float(iy) / gy)
			cnt += 1
	for iy in gy:
		for ix in gx:
			var a := nv0 + ix + gx1 * iy; var b := nv0 + ix + gx1 * (iy + 1); var c := nv0 + (ix + 1) + gx1 * (iy + 1); var d := nv0 + (ix + 1) + gx1 * iy
			g.idx.append_array([a, b, d, b, c, d])
	st["nv"] = nv0 + cnt

static func plane(width: float = 1.0, height: float = 1.0, ws: int = 1, hs: int = 1) -> PlaythruGeo:
	var g := PlaythruGeo.new(); g.indexed = true
	var wh := width / 2.0; var hh := height / 2.0; var gx1 := ws + 1; var gy1 := hs + 1
	var sw := width / ws; var sh := height / hs
	g.pos.resize(gx1 * gy1 * 3); g.nrm.resize(gx1 * gy1 * 3); g.uv.resize(gx1 * gy1 * 2)
	var k := 0
	for iy in gy1:
		var y := iy * sh - hh
		for ix in gx1:
			var x := ix * sw - wh
			g.pos[k * 3] = x; g.pos[k * 3 + 1] = -y; g.pos[k * 3 + 2] = 0.0
			g.nrm[k * 3 + 2] = 1.0
			g.uv[k * 2] = float(ix) / ws; g.uv[k * 2 + 1] = 1.0 - float(iy) / hs
			k += 1
	g.idx.resize(ws * hs * 6); k = 0
	for iy in hs:
		for ix in ws:
			var a := ix + gx1 * iy; var b := ix + gx1 * (iy + 1); var c := (ix + 1) + gx1 * (iy + 1); var d := (ix + 1) + gx1 * iy
			g.idx[k] = a; g.idx[k + 1] = b; g.idx[k + 2] = d; g.idx[k + 3] = b; g.idx[k + 4] = c; g.idx[k + 5] = d; k += 6
	return g

static func cylinder(rt: float = 1.0, rb: float = 1.0, height: float = 1.0, rs: int = 32, hs: int = 1, open_ended: bool = false, t0: float = 0.0, tl: float = TAU) -> PlaythruGeo:
	var g := PlaythruGeo.new(); g.indexed = true
	var index := 0; var rows_ := []; var hh := height / 2.0
	var slope := (rb - rt) / height
	for y in hs + 1:
		var row := PackedInt32Array(); var v := float(y) / hs; var radius := v * (rb - rt) + rt
		for x in rs + 1:
			var u := float(x) / rs; var th := u * tl + t0; var s := sin(th); var c := cos(th)
			g.pos.append(radius * s); g.pos.append(-v * height + hh); g.pos.append(radius * c)
			var l := sqrt(s * s + slope * slope + c * c); var k := 1.0 / l if l != 0.0 else 1.0
			g.nrm.append(s * k); g.nrm.append(slope * k); g.nrm.append(c * k)
			g.uv.append(u); g.uv.append(1.0 - v)
			row.append(index); index += 1
		rows_.append(row)
	for x in rs:
		for y in hs:
			var a: int = rows_[y][x]; var b: int = rows_[y + 1][x]; var c: int = rows_[y + 1][x + 1]; var d: int = rows_[y][x + 1]
			if rt > 0 or y != 0: g.idx.append_array([a, b, d])
			if rb > 0 or y != hs - 1: g.idx.append_array([b, c, d])
	if not open_ended:
		for top in [true, false]:
			var radius := rt if top else rb
			if radius <= 0: continue
			var sg := 1.0 if top else -1.0
			var cs := index
			for x in range(1, rs + 1):
				g.pos.append_array([0.0, hh * sg, 0.0]); g.nrm.append_array([0.0, sg, 0.0]); g.uv.append_array([0.5, 0.5]); index += 1
			var ce := index
			for x in rs + 1:
				var u := float(x) / rs; var th := u * tl + t0; var c := cos(th); var s := sin(th)
				g.pos.append_array([radius * s, hh * sg, radius * c]); g.nrm.append_array([0.0, sg, 0.0])
				g.uv.append_array([c * 0.5 + 0.5, s * 0.5 * sg + 0.5]); index += 1
			for x in rs:
				var c := cs + x; var i := ce + x
				if top: g.idx.append_array([i, i + 1, c])
				else: g.idx.append_array([i + 1, i, c])
	return g

static func cone(radius: float = 1.0, height: float = 1.0, rs: int = 32, hs: int = 1, open_ended: bool = false) -> PlaythruGeo:
	return cylinder(0.0, radius, height, rs, hs, open_ended)

static func sphere(radius: float = 1.0, ws: int = 32, hs: int = 16, p0: float = 0.0, pl: float = TAU, t0: float = 0.0, tl: float = PI) -> PlaythruGeo:
	var g := PlaythruGeo.new(); g.indexed = true
	ws = maxi(3, ws); hs = maxi(2, hs)
	var tend := minf(t0 + tl, PI); var index := 0; var grid := []
	for iy in hs + 1:
		var row := PackedInt32Array(); var v := float(iy) / hs; var uoff := 0.0
		if iy == 0 and t0 == 0.0: uoff = 0.5 / ws
		elif iy == hs and tend == PI: uoff = -0.5 / ws
		for ix in ws + 1:
			var u := float(ix) / ws
			var x := -radius * cos(p0 + u * pl) * sin(t0 + v * tl)
			var y := radius * cos(t0 + v * tl)
			var z := radius * sin(p0 + u * pl) * sin(t0 + v * tl)
			g.pos.append_array([x, y, z])
			var l := sqrt(x * x + y * y + z * z); var k := 1.0 / (l if l != 0.0 else 1.0)
			g.nrm.append_array([x * k, y * k, z * k])
			g.uv.append_array([u + uoff, 1.0 - v])
			row.append(index); index += 1
		grid.append(row)
	for iy in hs:
		for ix in ws:
			var a: int = grid[iy][ix + 1]; var b: int = grid[iy][ix]; var c: int = grid[iy + 1][ix]; var d: int = grid[iy + 1][ix + 1]
			if iy != 0 or t0 > 0: g.idx.append_array([a, b, d])
			if iy != hs - 1 or tend < PI: g.idx.append_array([b, c, d])
	return g

## PolyhedronGeometry (non-indexed; detail 0 -> flat normals, else normalized positions). uv omitted (callers delete it).
static func polyhedron(verts: Array, ind: Array, radius: float, detail: int) -> PlaythruGeo:
	var g := PlaythruGeo.new(); g.indexed = false
	var vb := []
	for i in range(0, ind.size(), 3):
		var a := [float(verts[ind[i] * 3]), float(verts[ind[i] * 3 + 1]), float(verts[ind[i] * 3 + 2])]
		var b := [float(verts[ind[i + 1] * 3]), float(verts[ind[i + 1] * 3 + 1]), float(verts[ind[i + 1] * 3 + 2])]
		var c := [float(verts[ind[i + 2] * 3]), float(verts[ind[i + 2] * 3 + 1]), float(verts[ind[i + 2] * 3 + 2])]
		var cols := detail + 1; var v := []
		for ii in cols + 1:
			var aj := _lerp3(a, c, float(ii) / cols); var bj := _lerp3(b, c, float(ii) / cols); var rws := cols - ii
			var row := []
			for j in rws + 1:
				if j == 0 and ii == cols: row.append(aj)
				else: row.append(_lerp3(aj, bj, float(j) / rws))
			v.append(row)
		for ii in cols:
			for j in 2 * (cols - ii) - 1:
				var k := j / 2
				if j % 2 == 0: vb.append_array([v[ii][k + 1], v[ii + 1][k], v[ii][k]])
				else: vb.append_array([v[ii][k + 1], v[ii + 1][k + 1], v[ii + 1][k]])
	g.pos.resize(vb.size() * 3)
	for i in vb.size():
		var p: Array = vb[i]; var x: float = p[0]; var y: float = p[1]; var z: float = p[2]
		var l := sqrt(x * x + y * y + z * z); var k := 1.0 / (l if l != 0.0 else 1.0)
		x = x * k * radius; y = y * k * radius; z = z * k * radius
		g.pos[i * 3] = x; g.pos[i * 3 + 1] = y; g.pos[i * 3 + 2] = z
	if detail == 0: g.compute_vertex_normals()
	else:
		g.nrm = g.pos.duplicate(); g.normalize_normals()
	return g

static func _lerp3(a: Array, b: Array, t: float) -> Array:
	return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t]

static func icosahedron(radius: float = 1.0, detail: int = 0) -> PlaythruGeo:
	var t := (1.0 + sqrt(5.0)) / 2.0
	var v := [-1, t, 0, 1, t, 0, -1, -t, 0, 1, -t, 0, 0, -1, t, 0, 1, t, 0, -1, -t, 0, 1, -t, t, 0, -1, t, 0, 1, -t, 0, -1, -t, 0, 1]
	var i := [0, 11, 5, 0, 5, 1, 0, 1, 7, 0, 7, 10, 0, 10, 11, 1, 5, 9, 5, 11, 4, 11, 10, 2, 10, 7, 6, 7, 1, 8,
		3, 9, 4, 3, 4, 2, 3, 2, 6, 3, 6, 8, 3, 8, 9, 4, 9, 5, 2, 4, 11, 6, 2, 10, 8, 6, 7, 9, 8, 1]
	return polyhedron(v, i, radius, detail)

static func octahedron(radius: float = 1.0, detail: int = 0) -> PlaythruGeo:
	var v := [1, 0, 0, -1, 0, 0, 0, 1, 0, 0, -1, 0, 0, 0, 1, 0, 0, -1]
	var i := [0, 2, 4, 0, 4, 3, 0, 3, 5, 0, 5, 2, 1, 2, 5, 1, 5, 3, 1, 3, 4, 1, 4, 2]
	return polyhedron(v, i, radius, detail)

## CircleGeometry (indexed fan, centre first)
static func circle(radius: float = 1.0, segments: int = 32, t0: float = 0.0, tl: float = TAU) -> PlaythruGeo:
	var g := PlaythruGeo.new(); g.indexed = true
	segments = maxi(3, segments)
	g.pos.append_array([0.0, 0.0, 0.0]); g.nrm.append_array([0.0, 0.0, 1.0]); g.uv.append_array([0.5, 0.5])
	for s in segments + 1:
		var seg := t0 + float(s) / segments * tl
		var x := radius * cos(seg); var y := radius * sin(seg)
		g.pos.append_array([x, y, 0.0]); g.nrm.append_array([0.0, 0.0, 1.0])
		g.uv.append_array([(x / radius + 1.0) / 2.0, (y / radius + 1.0) / 2.0])
	for i in range(1, segments + 1): g.idx.append_array([i, i + 1, 0])
	return g

## LatheGeometry(points [[x, y], ...], segments) with three.js normal generation
static func lathe(points: Array, segments: int = 12, phi0: float = 0.0, phil: float = TAU) -> PlaythruGeo:
	var g := PlaythruGeo.new(); g.indexed = true
	phil = clampf(phil, 0.0, TAU)
	var inv := 1.0 / segments
	var init_n := []
	var np := points.size()
	var prev := [0.0, 0.0, 0.0]; var cur := [0.0, 0.0, 0.0]
	for j in np:
		if j == 0:
			var dx: float = points[j + 1][0] - points[j][0]; var dy: float = points[j + 1][1] - points[j][1]
			prev = [dy * 1.0, -dx, dy * 0.0]
			init_n.append(_norm3(prev))
		elif j == np - 1:
			init_n.append(prev)
		else:
			var dx: float = points[j + 1][0] - points[j][0]; var dy: float = points[j + 1][1] - points[j][1]
			cur = [dy * 1.0, -dx, dy * 0.0]
			init_n.append(_norm3([cur[0] + prev[0], cur[1] + prev[1], cur[2] + prev[2]]))
			prev = cur
	for i in segments + 1:
		var phi := phi0 + i * inv * phil; var s := sin(phi); var c := cos(phi)
		for j in np:
			var px: float = points[j][0]; var py: float = points[j][1]
			g.pos.append_array([px * s, py, px * c])
			g.uv.append_array([float(i) / segments, float(j) / (np - 1)])
			var n: Array = init_n[j]
			g.nrm.append_array([n[0] * s, n[1], n[0] * c])
	for i in segments:
		for j in np - 1:
			var base := j + i * np
			var a := base; var b := base + np; var c := base + np + 1; var d := base + 1
			g.idx.append_array([a, b, d, c, d, b])
	return g

static func _norm3(v: Array) -> Array:
	var l := sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]); var k := 1.0 / (l if l != 0.0 else 1.0)
	return [v[0] * k, v[1] * k, v[2] * k]

## TorusGeometry
static func torus(radius: float = 1.0, tube: float = 0.4, rad_seg: int = 12, tub_seg: int = 48, arc: float = TAU) -> PlaythruGeo:
	var g := PlaythruGeo.new(); g.indexed = true
	for j in rad_seg + 1:
		for i in tub_seg + 1:
			var u := float(i) / tub_seg * arc; var v := float(j) / rad_seg * TAU
			var x := (radius + tube * cos(v)) * cos(u); var y := (radius + tube * cos(v)) * sin(u); var z := tube * sin(v)
			g.pos.append_array([x, y, z])
			var cx := radius * cos(u); var cy := radius * sin(u)
			g.nrm.append_array(_norm3([x - cx, y - cy, z - 0.0]))
			g.uv.append_array([float(i) / tub_seg, float(j) / rad_seg])
	for j in range(1, rad_seg + 1):
		for i in range(1, tub_seg + 1):
			var a := (tub_seg + 1) * j + i - 1; var b := (tub_seg + 1) * (j - 1) + i - 1; var c := (tub_seg + 1) * (j - 1) + i; var d := (tub_seg + 1) * j + i
			g.idx.append_array([a, b, d, b, c, d])
	return g
