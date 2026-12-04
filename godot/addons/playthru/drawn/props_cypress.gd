class_name PlaythruCypress
extends RefCounted
## A smooth, stylised Italian cypress for illustrated worlds (no voxels): a lumpy flame-shaped lathe on a short trunk.
## Procedural (no download, no credit). Origin at the ground, +Y up, metres.
##   var mesh := PlaythruCypress.mesh(3.4, 7)      # height (m), seed
## Surface 0 = foliage, surface 1 = trunk; give them materials (e.g. shaders/drawn_surface.gdshader, green / brown).

static func mesh(height: float, seed: int = 1, rings: int = 56, segs: int = 28) -> ArrayMesh:
	var nz := FastNoiseLite.new(); nz.seed = seed; nz.frequency = 1.0; nz.fractal_octaves = 3
	var R := height * 0.125
	var y0 := height * 0.07
	var st := SurfaceTool.new(); st.begin(Mesh.PRIMITIVE_TRIANGLES)
	var verts := []
	for i in rings + 1:
		var u := float(i) / rings
		var r := R * pow(sin(PI * pow(u, 0.72)), 0.85) * (1.0 - 0.12 * u)
		if i == rings: r = 0.0
		var y := y0 + (height - y0) * u
		var row := []
		for j in segs + 1:
			var a := TAU * float(j % segs) / segs
			var d := Vector3(cos(a), 0.0, sin(a))
			var p := d * r + Vector3(0, y, 0)
			var lump := nz.get_noise_3d(p.x * 3.2 / R * 0.35, p.y * 1.6 / R * 0.35, p.z * 3.2 / R * 0.35)   # leaf clusters
			p += d * r * 0.22 * lump
			p.x += sin(u * 5.0 + seed) * R * 0.06 * u                                                    # slight lean / sway
			row.append(p)
		verts.append(row)
	for i in rings:
		for j in segs:
			var a: Vector3 = verts[i][j]; var b: Vector3 = verts[i][j + 1]; var c: Vector3 = verts[i + 1][j]; var d: Vector3 = verts[i + 1][j + 1]
			for v in [a, c, b, b, c, d]:
				st.set_uv(Vector2(float(j) / segs, v.y / height)); st.add_vertex(v)
	# base cap
	var cb := Vector3(0, y0, 0)
	for j in segs:
		for v in [cb, verts[0][j], verts[0][j + 1]]: st.set_uv(Vector2(0.5, 0)); st.add_vertex(v)
	st.generate_normals()
	var am: ArrayMesh = st.commit()
	# trunk
	var tr := SurfaceTool.new(); tr.begin(Mesh.PRIMITIVE_TRIANGLES)
	var rt := height * 0.028; var ht := y0 + height * 0.05
	for j in 12:
		var a0 := TAU * j / 12.0; var a1 := TAU * (j + 1) / 12.0
		var p0 := Vector3(cos(a0) * rt, 0, sin(a0) * rt); var p1 := Vector3(cos(a1) * rt, 0, sin(a1) * rt)
		var q0 := Vector3(cos(a0) * rt * 0.8, ht, sin(a0) * rt * 0.8); var q1 := Vector3(cos(a1) * rt * 0.8, ht, sin(a1) * rt * 0.8)
		for v in [p0, q0, p1, p1, q0, q1]: tr.set_uv(Vector2(j / 12.0, v.y)); tr.add_vertex(v)
	tr.generate_normals()
	tr.commit(am)
	return am
