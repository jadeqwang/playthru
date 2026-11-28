class_name PlaythruVoxelMesher
extends RefCounted
## Face-culled voxel mesher with per-vertex voxel AO baked into vertex colours (port of a three.js meshVoxelGrid; same
## vertex order, AO diagonal flip and Int8 normals). Only faces between a filled and an empty voxel are emitted.
##   occ: PackedByteArray nx*ny*nz (index x + nx*(y + ny*z)), col: PackedByteArray *3 sRGB bytes
##   PlaythruVoxelMesher.mesh(nx, ny, nz, occ, col, {s = 1, origin = [x, y, z], ao = 0.32, jitter = 0, hash_origin = [0,0,0]})
## Returns an indexed PlaythruGeo (pos, nrm (±1, nrm_i8), col linear).

static var _lin: PackedFloat64Array

static func srgb_lut() -> PackedFloat64Array:
	if _lin.is_empty():
		_lin.resize(256)
		for i in 256:
			var c := i / 255.0
			# Float32Array storage of the LUT in the original: round to f32
			var v := c / 12.92 if c <= 0.04045 else pow((c + 0.055) / 1.055, 2.4)
			var f := PackedFloat32Array([v]); _lin[i] = f[0]
	return _lin

static func mesh(nx: int, ny: int, nz: int, occ: PackedByteArray, col: PackedByteArray, opts: Dictionary = {}) -> PlaythruGeo:
	var s: float = opts.get("s", 1.0); var o: Array = opts.get("origin", [0.0, 0.0, 0.0]); var ao: float = opts.get("ao", 0.32)
	var jitter: float = opts.get("jitter", 0.0); var ho: Array = opts.get("hash_origin", [0, 0, 0])
	var L := srgb_lut()
	var g := PlaythruGeo.new(); g.indexed = true; g.nrm_i8 = true
	var pos := g.pos; var nrm := g.nrm; var clr := g.col; var idx := g.idx
	var aoK := [1.0 - ao, 1.0 - ao * 0.62, 1.0 - ao * 0.28, 1.0]
	var N := [nx, ny, nz]; var sxy := nx * ny
	var nv := 0
	var o0: float = o[0]; var o1: float = o[1]; var o2: float = o[2]
	for z in nz:
		for y in ny:
			var base_i := nx * (y + ny * z)
			for x in nx:
				var i := x + base_i
				if occ[i] == 0: continue
				var r0: float = L[col[i * 3]]; var g0: float = L[col[i * 3 + 1]]; var b0: float = L[col[i * 3 + 2]]
				if jitter != 0.0:
					var jf := 1.0 + jitter * (2.0 * PlaythruRng.vox_hash(x + ho[0], y + ho[1], z + ho[2]) - 1.0)
					r0 *= jf; g0 *= jf; b0 *= jf
				var p := [x, y, z]
				for a in 3:
					for sg in [-1, 1]:
						var px := x; var py := y; var pz := z
						if a == 0: px += sg
						elif a == 1: py += sg
						else: pz += sg
						if px >= 0 and py >= 0 and pz >= 0 and px < nx and py < ny and pz < nz and occ[px + nx * (py + ny * pz)] != 0: continue
						var u := (a + 1) % 3; var v := (a + 2) % 3
						var base := nv; var lv := [0, 0, 0, 0]
						var pp := [px, py, pz]
						for c in 4:
							var du := 1 if (c == 1 or c == 2) else 0; var dv := 1 if c >= 2 else 0
							var q := pp.duplicate(); q[u] += 1 if du else -1
							var s1 := _at(occ, nx, ny, nz, q)
							q[u] = pp[u]; q[v] += 1 if dv else -1
							var s2 := _at(occ, nx, ny, nz, q)
							q[u] += 1 if du else -1
							var cc := _at(occ, nx, ny, nz, q)
							var l := 0 if (s1 and s2) else 3 - (s1 + s2 + cc)
							lv[c] = l; var k: float = aoK[l]
							var w := [x, y, z]; w[a] += 1 if sg > 0 else 0; w[u] += du; w[v] += dv
							pos.append(o0 + w[0] * s); pos.append(o1 + w[1] * s); pos.append(o2 + w[2] * s)
							var nn := [0.0, 0.0, 0.0]; nn[a] = float(sg)
							nrm.append(nn[0]); nrm.append(nn[1]); nrm.append(nn[2])
							clr.append(r0 * k); clr.append(g0 * k); clr.append(b0 * k)
							nv += 1
						var flip: bool = lv[0] + lv[2] < lv[1] + lv[3]
						var t: Array
						if sg > 0: t = [1, 2, 3, 1, 3, 0] if flip else [0, 1, 2, 0, 2, 3]
						else: t = [1, 3, 2, 1, 0, 3] if flip else [0, 2, 1, 0, 3, 2]
						for k2 in t: idx.append(base + k2)
	g.pos = pos; g.nrm = nrm; g.col = clr; g.idx = idx
	return g

static func _at(occ: PackedByteArray, nx: int, ny: int, nz: int, q: Array) -> int:
	var x: int = q[0]; var y: int = q[1]; var z: int = q[2]
	if x < 0 or y < 0 or z < 0 or x >= nx or y >= ny or z >= nz: return 0
	return 1 if occ[x + nx * (y + ny * z)] != 0 else 0
