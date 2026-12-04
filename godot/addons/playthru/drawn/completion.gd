class_name PlaythruDrawnCompletion
extends RefCounted
## Completion field for the DRAWN look: two channels per point, f (fixture: graphite structure) and g (function: colour and
## life). Each EVENT is a front that leaves `pos` at `t0`, travels at `speed` m/s out to `radius`, and sets its channel to
## `target` where it has passed (value = max(base, fronts); "erase" lowers f only). Shaders that include
## shaders/drawn.gdshaderinc read the events from the global texture g_drawn_ev every frame.
##
##   var C = PlaythruDrawnCompletion.new()
##   C.register()                      # once, BEFORE any drawn shader compiles (adds the global shader uniforms)
##   C.base_f = 0.0; C.base_g = 0.0    # everywhere, before any event
##   C.add({"t0": 89.95, "pos": amp_pos, "radius": 14.0, "speed": 17.0, "target": 1.0, "chan": "f", "tint": Color(0.2, 0.8, 1.0)})
##   C.update(t)                       # every rendered (sub-)frame
## Optional keys: "spring": true (pop-up ease with overshoot), "tag". Channels: "f", "g", "erase". Up to MAX live events
## (the latest that have started); a state that must persist (e.g. "the room is SKETCH") is just an event with t0 far back.

const MAX := 128
var base_f := 0.0
var base_g := 0.0
var events: Array = []
var _img: Image
var _tex: ImageTexture
var _registered := false

func register() -> void:
	var RS = RenderingServer
	_img = Image.create(MAX, 3, false, Image.FORMAT_RGBAF)
	_tex = ImageTexture.create_from_image(_img)
	var have = RS.global_shader_parameter_get_list()
	if not have.has(&"g_drawn_ev"): RS.global_shader_parameter_add("g_drawn_ev", RS.GLOBAL_VAR_TYPE_SAMPLER2D, _tex)
	else: RS.global_shader_parameter_set("g_drawn_ev", _tex)
	for g in ["g_drawn_n", "g_drawn_t", "g_drawn_base_f", "g_drawn_base_g"]:
		if not have.has(StringName(g)): RS.global_shader_parameter_add(g, RS.GLOBAL_VAR_TYPE_FLOAT, 0.0)
	_registered = true

func add(e: Dictionary) -> void:
	var d := {"t0": float(e["t0"]), "pos": e["pos"], "radius": float(e.get("radius", 5.0)), "speed": float(e.get("speed", 10.0)),
		"target": float(e.get("target", 1.0)), "chan": str(e.get("chan", "f")), "tint": e.get("tint", Color(0, 0, 0)),
		"spring": bool(e.get("spring", false)), "tag": str(e.get("tag", ""))}
	events.append(d)
	events.sort_custom(func(a, b): return a["t0"] < b["t0"])

func clear() -> void:
	events.clear()

static func _chan(c: String) -> float:
	return {"f": 0.0, "g": 1.0, "erase": 2.0}.get(c, 0.0)

## CPU copy of the shader's field without the edge noise (for logic / QA / per-node values): Vector2(f, g)
func value_at(p: Vector3, t: float, base := Vector2.ZERO) -> Vector2:
	var f := maxf(base_f, base.x); var g := maxf(base_g, base.y); var cap := 1e3
	for e in events:
		var d: float = p.distance_to(e["pos"])
		if d > e["radius"]: continue
		var tau: float = t - e["t0"] - d / maxf(e["speed"], 1e-3)
		if tau < 0.0: continue
		var k: float
		var x: float = tau / 0.1 if e["spring"] else clampf(tau / 0.12, 0.0, 1.0)
		if e["spring"]: k = 1.0 - exp(-5.0 * x) * cos(5.5 * x)
		else: k = x * x * (3.0 - 2.0 * x)
		k *= 1.0 - smoothstep(e["radius"] * 0.85, e["radius"], d)
		match e["chan"]:
			"f": f = maxf(f, e["target"] * k)
			"g": g = maxf(g, e["target"] * k)
			_: cap = minf(cap, lerpf(1e3, e["target"], k))
	return Vector2(minf(f, cap), g)

func update(t: float) -> void:
	if not _registered: register()
	var live := []
	for e in events:
		if e["t0"] <= t: live.append(e)
	if live.size() > MAX: live = live.slice(live.size() - MAX)
	for i in MAX:
		if i < live.size():
			var e = live[i]; var c: Color = e["tint"]
			_img.set_pixel(i, 0, Color(e["pos"].x, e["pos"].y, e["pos"].z, e["radius"]))
			_img.set_pixel(i, 1, Color(e["t0"], e["speed"], e["target"], _chan(e["chan"])))
			_img.set_pixel(i, 2, Color(c.r, c.g, c.b, 1.0 if e["spring"] else 0.0))
		else:
			for r in 3: _img.set_pixel(i, r, Color(0, 0, 0, 0))
	_tex.update(_img)
	var RS = RenderingServer
	RS.global_shader_parameter_set("g_drawn_n", float(live.size()))
	RS.global_shader_parameter_set("g_drawn_t", t)
	RS.global_shader_parameter_set("g_drawn_base_f", base_f)
	RS.global_shader_parameter_set("g_drawn_base_g", base_g)
