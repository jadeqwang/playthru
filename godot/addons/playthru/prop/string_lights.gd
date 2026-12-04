class_name PlaythruStringLights
extends Node3D
## A string of fairy lights draped along polylines: sagging wire (catenary-ish parabola between posts) + one bulb every
## `spacing` m, as two MultiMeshes (cheap for thousands of bulbs) + a few real OmniLight3D for spill.
## Song-time driven and deterministic (no TIME in the shader): call update(t, sync, pulse) every frame.
##   sync  0..1  fraction of the string that has "locked in": bulbs whose random threshold < sync stop flickering and pulse
##   pulse 0..1  the synced level this frame (e.g. a beat envelope that peaks on 2 and 4)
## Unsynced bulbs flicker at random (flaky contacts), a new random state `flicker_hz` times a second.
##
##   var L = PlaythruStringLights.new(); add_child(L)
##   L.build([[p0, p1, p2...], [q0, q1...]], {"spacing": 0.9, "sag": 0.35, "post_every": 3.2, "bulb_r": 0.11})
##   L.update(t, sync, pulse)
## Options: spacing, sag (m at mid-span), post_every (m between hang points; the polyline points are posts too), bulb_r (m),
## bulb_mesh (Mesh: your own bulb, +Y up, socket at the origin), color (Color warm), energy (emission at full), wire_r (m),
## wire_color, spill (number of OmniLight3D spread along the strings), spill_energy, spill_range, flicker_hz, seed.

var opt := {}
var bulbs: MultiMeshInstance3D
var wire: MultiMeshInstance3D
var bulb_mat: ShaderMaterial
var spills: Array = []
var count := 0

const BULB_SHADER := """
shader_type spatial;
render_mode cull_back;
uniform vec3 u_col : source_color = vec3(1.0, 0.72, 0.38);
uniform float u_energy = 6.0;
uniform float u_t = 0.0;
uniform float u_sync = 0.0;
uniform float u_pulse = 1.0;
uniform float u_hz = 9.0;
uniform float u_off = 0.04;
varying vec4 v_c;
float h11(float x){ return fract(sin(x * 127.1 + 311.7) * 43758.5453); }
void vertex(){ v_c = INSTANCE_CUSTOM; }
void fragment(){
  float k = floor(u_t * u_hz * (0.7 + 0.6 * v_c.x));
  float r = h11(k + v_c.x * 1000.0);
  float flick = r < 0.42 ? u_off : (r < 0.6 ? 0.35 : 1.0);           // flaky: off, dim or on
  float synced = step(v_c.y, u_sync);
  float lvl = mix(flick, mix(0.35, 1.0, u_pulse), synced);
  ALBEDO = mix(vec3(0.75, 0.72, 0.65), u_col, 0.5) * 0.35;
  ROUGHNESS = 0.08; SPECULAR = 0.9; METALLIC = 0.0;
  RIM = 0.4; RIM_TINT = 0.3;
  EMISSION = u_col * u_energy * lvl;
}
"""

func build(lines: Array, o: Dictionary = {}) -> void:
	opt = {"spacing": 0.9, "sag": 0.35, "post_every": 3.2, "bulb_r": 0.11, "color": Color(1.0, 0.72, 0.38), "energy": 6.0,
		"wire_r": 0.012, "wire_color": Color(0.05, 0.12, 0.06), "spill": 8, "spill_energy": 1.2, "spill_range": 9.0, "flicker_hz": 9.0, "seed": 7}
	opt.merge(o, true)
	var rng := RandomNumberGenerator.new(); rng.seed = int(opt["seed"])
	var pts: Array = []      # bulb transforms
	var segs: Array = []     # wire segments [a, b]
	for line in lines:
		var path := _sagged(line)
		for i in path.size() - 1: segs.append([path[i], path[i + 1]])
		var acc := 0.0; var next := float(opt["spacing"]) * 0.5
		for i in path.size() - 1:
			var a: Vector3 = path[i]; var b: Vector3 = path[i + 1]; var L := a.distance_to(b)
			while acc + L >= next:
				var u := (next - acc) / maxf(L, 1e-6); var p := a.lerp(b, u)
				var tilt := Basis(Vector3(rng.randf_range(-1, 1), 0, rng.randf_range(-1, 1)).normalized(), rng.randf_range(0.0, 0.5))
				pts.append(Transform3D(tilt.scaled(Vector3.ONE * float(opt["bulb_r"]) / 0.11), p))
				next += float(opt["spacing"])
			acc += L
	count = pts.size()
	# bulbs
	var bm: Mesh = opt.get("bulb_mesh", null)
	if bm == null: bm = _bulb_mesh()
	var mm := MultiMesh.new(); mm.transform_format = MultiMesh.TRANSFORM_3D; mm.use_custom_data = true; mm.mesh = bm
	mm.instance_count = count
	for i in count:
		mm.set_instance_transform(i, pts[i])
		mm.set_instance_custom_data(i, Color(rng.randf(), rng.randf(), 0, 0))
	bulbs = MultiMeshInstance3D.new(); bulbs.name = "bulbs"; bulbs.multimesh = mm
	bulb_mat = ShaderMaterial.new(); var sh := Shader.new(); sh.code = BULB_SHADER; bulb_mat.shader = sh
	bulb_mat.set_shader_parameter("u_col", opt["color"]); bulb_mat.set_shader_parameter("u_energy", float(opt["energy"]))
	bulb_mat.set_shader_parameter("u_hz", float(opt["flicker_hz"]))
	bulbs.material_override = bulb_mat; bulbs.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	add_child(bulbs)
	# wire
	var cyl := CylinderMesh.new(); cyl.top_radius = float(opt["wire_r"]); cyl.bottom_radius = float(opt["wire_r"]); cyl.height = 1.0
	cyl.radial_segments = 5; cyl.rings = 1
	var wm := StandardMaterial3D.new(); wm.albedo_color = opt["wire_color"]; wm.roughness = 0.5; cyl.material = wm
	var mw := MultiMesh.new(); mw.transform_format = MultiMesh.TRANSFORM_3D; mw.mesh = cyl; mw.instance_count = segs.size()
	for i in segs.size():
		var a: Vector3 = segs[i][0]; var b: Vector3 = segs[i][1]; var d := b - a
		var y := d.normalized(); var x := y.cross(Vector3.UP if absf(y.y) < 0.99 else Vector3.RIGHT).normalized(); var z := x.cross(y)
		mw.set_instance_transform(i, Transform3D(Basis(x, y * d.length(), z), (a + b) * 0.5))
	wire = MultiMeshInstance3D.new(); wire.name = "wire"; wire.multimesh = mw; wire.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	add_child(wire)
	# spill lights
	var ns := int(opt["spill"])
	for k in ns:
		if count == 0: break
		var p: Vector3 = pts[int((k + 0.5) / ns * count)].origin
		var L := OmniLight3D.new(); L.light_color = opt["color"]; L.omni_range = float(opt["spill_range"]); L.light_energy = 0.0
		L.shadow_enabled = false; L.position = p + Vector3(0, -0.1, 0); add_child(L); spills.append(L)

## polyline -> sagging path: posts at every polyline point and every post_every m between; parabolic sag between posts
func _sagged(line: Array) -> Array:
	var posts: Array = []
	for i in line.size() - 1:
		var a: Vector3 = line[i]; var b: Vector3 = line[i + 1]
		var n := maxi(1, int(ceil(a.distance_to(b) / float(opt["post_every"]))))
		for k in n: posts.append(a.lerp(b, float(k) / n))
	posts.append(line[line.size() - 1])
	var out: Array = []
	for i in posts.size() - 1:
		var a: Vector3 = posts[i]; var b: Vector3 = posts[i + 1]
		var sag := float(opt["sag"]) * clampf(a.distance_to(b) / float(opt["post_every"]), 0.3, 1.5)
		for k in 8:
			var u := k / 8.0; var p := a.lerp(b, u); p.y -= 4.0 * sag * u * (1.0 - u); out.append(p)
	out.append(posts[posts.size() - 1])
	return out

func _bulb_mesh() -> Mesh:
	# a fairy-light bulb hanging from its socket: socket at the origin, glass below (radius 0.11 at scale 1)
	var st := SurfaceTool.new(); st.begin(Mesh.PRIMITIVE_TRIANGLES)
	var sph := SphereMesh.new(); sph.radius = 0.11; sph.height = 0.30; sph.radial_segments = 12; sph.rings = 8
	st.append_from(sph, 0, Transform3D(Basis(), Vector3(0, -0.2, 0)))
	var soc := CylinderMesh.new(); soc.top_radius = 0.045; soc.bottom_radius = 0.06; soc.height = 0.09; soc.radial_segments = 10; soc.rings = 1
	st.append_from(soc, 0, Transform3D(Basis(), Vector3(0, -0.045, 0)))
	return st.commit()

func update(t: float, sync: float, pulse: float) -> void:
	if bulb_mat == null: return
	bulb_mat.set_shader_parameter("u_t", t); bulb_mat.set_shader_parameter("u_sync", sync); bulb_mat.set_shader_parameter("u_pulse", pulse)
	var avg := lerpf(0.5, lerpf(0.35, 1.0, pulse), sync)
	for L in spills: L.light_energy = float(opt["spill_energy"]) * avg
