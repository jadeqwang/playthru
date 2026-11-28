class_name PlaythruSpriteVoxel
extends RefCounted
## Sprite voxeliser: turns a 2D pixel-art frame into a "pillow" extruded voxel figure (port of a three.js Actor.voxel
## frameMesh + its helpers: distToEdge8, Scale2x (EPX), dark-outline removal; same results bit for bit, meshed by
## PlaythruVoxelMesher with baked voxel AO).
##
## Pixel sources (a "frame" dict {W, H, mask, px (RGBA8), dist (Float32 distance to the silhouette), ax, ay}):
##   load_strip(files, {frames, frame_w, anchor})  load a strip (one horizontal image, or one image per frame) with hard alpha
##                                                  (>= 128 opaque); anchor defaults to the bottom-centre texel
##   strip_frame(rec, f)                            one frame of a loaded strip at texel resolution (hi-res art, density 2)
##   upscaled_frame(rec, f, deoutline)              a low-res frame upscaled for density 2: dark outline recoloured from the
##                                                  interior (darkened 0.72), Scale2x, anchor 2*[ax, ay] + [0, 1]
##   frame_from_rgba(px, W, H, ax, ay)              any RGBA buffer
## Mesh:
##   frame_mesh(F, B, {scale = 1, den = 2, depth = {baseDepth = 2, depthPerPixel = 2, maxDepth = 16}, ao = 0.32}) -> PlaythruGeo
##     every opaque pixel becomes a column of voxels, front half (+z) and back half (-z), each halfN deep from the distance to
##     the silhouette (soft-clamped at maxDepth). B (optional) = a back-view frame for the -z half, mirrored about the centre
##     of the anchor pixel. Voxel size scale / den; origin at the anchor (x right, y up), centred on z = 0.

const DEF_DEPTH := {"baseDepth": 2.0, "depthPerPixel": 2.0, "maxDepth": 16.0}

# ------------------------------------------------------------------ loading
static func _img(path: String) -> Image:
	var im := Image.load_from_file(path)
	if im == null: push_error("PlaythruSpriteVoxel: cannot load " + path); return null
	im.convert(Image.FORMAT_RGBA8); return im

## files: Array of absolute paths (one strip image when opts.frames / opts.frame_w given or a single file, else one per frame).
## Returns {data (RGBA8, hard alpha), iw (row width), w, h, n, ax, ay, bb: [[x0, y0, x1, y1] per frame]}.
static func load_strip(files: Array, opts: Dictionary = {}) -> Dictionary:
	var imgs := []
	for f in files: imgs.append(_img(f))
	var one: bool = imgs.size() == 1 and (opts.has("frames") or opts.has("frame_w") or opts.get("strip", false))
	var w: int; var h: int = imgs[0].get_height(); var N: int
	if one:
		var fw: int = int(opts.get("frame_w", 0)); if fw <= 0: fw = h
		N = maxi(1, int(opts.get("frames", 0)) if int(opts.get("frames", 0)) > 0 else int(round(imgs[0].get_width() / float(fw))))
		w = int(round(imgs[0].get_width() / float(N)))
		if w * N != imgs[0].get_width(): push_error("strip width %d is not %d equal frames" % [imgs[0].get_width(), N])
	else:
		N = imgs.size(); w = imgs[0].get_width()
	var iw := w * N
	var d := PackedByteArray(); d.resize(iw * h * 4); d.fill(0)
	if one: d = imgs[0].get_data()
	else:
		for k in N:
			var src: PackedByteArray = imgs[k].get_data()
			for y in h:
				for x in w:
					var i := (y * w + x) * 4; var o := (y * iw + k * w + x) * 4
					d[o] = src[i]; d[o + 1] = src[i + 1]; d[o + 2] = src[i + 2]; d[o + 3] = src[i + 3]
	var bottom := -1
	for y in h:
		for x in iw:
			var i := (y * iw + x) * 4 + 3
			if d[i] >= 128:
				d[i] = 255; if y > bottom: bottom = y
			else: d[i] = 0
	var a = opts.get("anchor", null)
	var ax: int = int(a[0]) if a is Array else int(floorf(w / 2.0))
	var ay: int = int(a[1]) if a is Array else (h - 1 if bottom < 0 else bottom)
	var bb := []
	for f in N:
		var x0 := w; var y0 := h; var x1 := -1; var y1 := -1
		for y in h:
			for x in w:
				if d[(y * iw + f * w + x) * 4 + 3]:
					x0 = mini(x0, x); x1 = maxi(x1, x); y0 = mini(y0, y); y1 = maxi(y1, y)
		bb.append([x0, y0, x1, y1])
	return {"data": d, "iw": iw, "w": w, "h": h, "n": N, "ax": ax, "ay": ay, "bb": bb}

static func _crop(rec: Dictionary, f: int) -> PackedByteArray:
	var W: int = rec.w; var H: int = rec.h; var iw: int = rec.iw; var data: PackedByteArray = rec.data
	var n: int = rec.n; f = ((f % n) + n) % n
	var px := PackedByteArray(); px.resize(W * H * 4)
	for y in H:
		for x in W:
			var i := (y * iw + f * W + x) * 4; var o := (y * W + x) * 4
			px[o] = data[i]; px[o + 1] = data[i + 1]; px[o + 2] = data[i + 2]; px[o + 3] = data[i + 3]
	return px

static func frame_from_rgba(px: PackedByteArray, W: int, H: int, ax: int, ay: int) -> Dictionary:
	var mask := PackedByteArray(); mask.resize(W * H)
	for i in W * H: mask[i] = 1 if px[i * 4 + 3] >= 128 else 0
	return {"W": W, "H": H, "mask": mask, "px": px, "dist": dist_to_edge8(mask, W, H), "ax": ax, "ay": ay}

static func strip_frame(rec: Dictionary, f: int) -> Dictionary:
	return frame_from_rgba(_crop(rec, f), rec.w, rec.h, rec.ax, rec.ay)

static func upscaled_frame(rec: Dictionary, f: int, deoutline: bool = true) -> Dictionary:
	var px := _crop(rec, f)
	if deoutline: de_outline(px, rec.w, rec.h)
	var up := scale2x(px, rec.w, rec.h)
	return frame_from_rgba(up.data, up.w, up.h, 2 * int(rec.ax), 2 * int(rec.ay) + 1)

# ------------------------------------------------------------------ pixel helpers
static func _lum(p: PackedByteArray, i: int) -> float:
	return (0.299 * p[i * 4] + 0.587 * p[i * 4 + 1] + 0.114 * p[i * 4 + 2]) / 255.0

## dark silhouette outline pixels (lum <= 0.16 on the edge) take the brightest interior colour within 2 px, x 0.72 (in place)
static func de_outline(px: PackedByteArray, W: int, H: int) -> void:
	var src := px.duplicate()
	var op := func(x: int, y: int) -> bool: return x >= 0 and y >= 0 and x < W and y < H and px[(y * W + x) * 4 + 3] >= 128
	for y in H:
		for x in W:
			var i := y * W + x
			if not op.call(x, y) or _lum(px, i) > 0.16: continue
			if op.call(x + 1, y) and op.call(x - 1, y) and op.call(x, y + 1) and op.call(x, y - 1): continue
			var best := -1; var bl := 0.22
			for r in range(1, 3):
				if best >= 0: break
				for dy in range(-r, r + 1):
					for dx in range(-r, r + 1):
						if not op.call(x + dx, y + dy): continue
						var j := (y + dy) * W + x + dx; var l := _lum(src, j)
						if l > bl: bl = l; best = j
			if best < 0: continue
			for c in 3: px[i * 4 + c] = int(floorf(src[best * 4 + c] * 0.72 + 0.5))

## Scale2x / EPX on RGBA8 (alpha < 128 = empty) -> {w, h, data}
static func scale2x(data: PackedByteArray, w: int, h: int) -> Dictionary:
	var px := PackedInt64Array(); px.resize(w * h)
	for i in w * h: px[i] = 0 if data[i * 4 + 3] < 128 else ((data[i * 4] << 16) | (data[i * 4 + 1] << 8) | data[i * 4 + 2] | 0x1000000)
	var P := func(x: int, y: int) -> int: return px[clampi(y, 0, h - 1) * w + clampi(x, 0, w - 1)]
	var W2 := w * 2; var out := PackedByteArray(); out.resize(W2 * h * 2 * 4); out.fill(0)
	var put := func(x: int, y: int, c: int) -> void:
		if c == 0: return
		var i := (y * W2 + x) * 4; out[i] = (c >> 16) & 255; out[i + 1] = (c >> 8) & 255; out[i + 2] = c & 255; out[i + 3] = 255
	for y in h:
		for x in w:
			var E: int = P.call(x, y); var A: int = P.call(x, y - 1); var B: int = P.call(x + 1, y); var C: int = P.call(x - 1, y); var Dd: int = P.call(x, y + 1)
			var e0 := E; var e1 := E; var e2 := E; var e3 := E
			if A != Dd and C != B:
				e0 = A if C == A else E; e1 = B if A == B else E; e2 = C if C == Dd else E; e3 = B if Dd == B else E
			put.call(2 * x, 2 * y, e0); put.call(2 * x + 1, 2 * y, e1); put.call(2 * x, 2 * y + 1, e2); put.call(2 * x + 1, 2 * y + 1, e3)
	return {"w": W2, "h": h * 2, "data": out}

## 8-neighbour chamfer distance to the silhouette (1, sqrt 2), Float32 storage like the original
static func dist_to_edge8(mask: PackedByteArray, w: int, h: int) -> PackedFloat32Array:
	var D := PackedFloat32Array(); D.resize(w * h); var S := 1.4142135623730951
	for i in w * h: D[i] = 1e6 if mask[i] else 0.0
	var g := func(x: int, y: int) -> float: return 0.0 if (x < 0 or y < 0 or x >= w or y >= h) else D[y * w + x]
	for y in h:
		for x in w:
			var i := y * w + x
			if D[i] == 0.0: continue
			D[i] = minf(minf(minf(D[i], g.call(x - 1, y) + 1.0), minf(g.call(x, y - 1) + 1.0, g.call(x - 1, y - 1) + S)), g.call(x + 1, y - 1) + S)
	for y in range(h - 1, -1, -1):
		for x in range(w - 1, -1, -1):
			var i := y * w + x
			if D[i] == 0.0: continue
			D[i] = minf(minf(minf(D[i], g.call(x + 1, y) + 1.0), minf(g.call(x, y + 1) + 1.0, g.call(x + 1, y + 1) + S)), g.call(x - 1, y + 1) + S)
	return D

# ------------------------------------------------------------------ mesh
## total thickness in sprite pixels from the distance to the silhouette (sprite pixels), soft-clamped at maxDepth
static func pillow(dpx: float, D: Dictionary) -> float:
	var lin: float = float(D.baseDepth) + float(D.depthPerPixel) * (dpx - 1.0); var m: float = float(D.maxDepth)
	return maxf(1.0, lin if lin < m - 2.0 else m - 2.0 * exp(-(lin - m + 2.0) / 2.0))

static func half_n(d_hi: float, den: int, D: Dictionary) -> int:
	return maxi(1, int(ceilf(pillow((d_hi + den - 1) / den, D) * den / 2.0)))

static func frame_mesh(F: Dictionary, B = null, opts: Dictionary = {}) -> PlaythruGeo:
	var den: int = int(opts.get("den", 2)); var scale: float = float(opts.get("scale", 1.0))
	var D := DEF_DEPTH.duplicate(); D.merge(opts.get("depth", {}), true)
	# cell key (rx, ry relative to the anchor) -> [front [halfN, i] or null, back [halfN, i] or null]
	var cells := {}
	var Fm: PackedByteArray = F.mask; var Fd: PackedFloat32Array = F.dist; var FW: int = F.W
	for y in int(F.H):
		for x in FW:
			var i := y * FW + x
			if not Fm[i]: continue
			var k := Vector2i(x - int(F.ax), int(F.ay) - y)
			if not cells.has(k): cells[k] = [null, null]
			cells[k][0] = [half_n(Fd[i], den, D), i]
	if B != null:
		var Bm: PackedByteArray = B.mask; var Bd: PackedFloat32Array = B.dist; var BW: int = B.W
		for y in int(B.H):
			for x in BW:
				var i := y * BW + x
				if not Bm[i]: continue
				var k := Vector2i(den - 1 - (x - int(B.ax)), int(B.ay) - y)
				if not cells.has(k): cells[k] = [null, null]
				cells[k][1] = [half_n(Bd[i], den, D), i]
	var x0 := 1000000000; var x1 := -1000000000; var y0 := 1000000000; var y1 := -1000000000; var zmax := 1
	for k in cells:
		var o: Array = cells[k]; var fr = o[0] if o[0] != null else o[1]; var bk = o[1] if o[1] != null else o[0]
		x0 = mini(x0, k.x); x1 = maxi(x1, k.x); y0 = mini(y0, k.y); y1 = maxi(y1, k.y); zmax = maxi(zmax, maxi(fr[0], bk[0]))
	var nx := x1 - x0 + 1; var ny := y1 - y0 + 1; var nz := 2 * zmax
	var occ := PackedByteArray(); occ.resize(nx * ny * nz); occ.fill(0)
	var col := PackedByteArray(); col.resize(nx * ny * nz * 3); col.fill(0)
	var Fp: PackedByteArray = F.px; var Bp: PackedByteArray = B.px if B != null else PackedByteArray()
	for k in cells:
		var o: Array = cells[k]
		var fr: Array = o[0] if o[0] != null else o[1]; var fp := Fp if o[0] != null else Bp
		var bk: Array = o[1] if o[1] != null else o[0]; var bp := Bp if o[1] != null else Fp
		var gx: int = k.x - x0; var gy: int = k.y - y0
		for z in int(fr[0]):
			var j: int = gx + nx * (gy + ny * (zmax + z)); var i4: int = int(fr[1]) * 4
			occ[j] = 1; col[j * 3] = fp[i4]; col[j * 3 + 1] = fp[i4 + 1]; col[j * 3 + 2] = fp[i4 + 2]
		for z in int(bk[0]):
			var j: int = gx + nx * (gy + ny * (zmax - 1 - z)); var i4: int = int(bk[1]) * 4
			occ[j] = 1; col[j * 3] = bp[i4]; col[j * 3 + 1] = bp[i4 + 1]; col[j * 3 + 2] = bp[i4 + 2]
	var s := scale / den
	return PlaythruVoxelMesher.mesh(nx, ny, nz, occ, col, {"s": s, "origin": [x0 * s, y0 * s, -zmax * s], "ao": float(opts.get("ao", 0.32))})
