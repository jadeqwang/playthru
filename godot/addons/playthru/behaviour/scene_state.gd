class_name PlaythruSceneState
extends RefCounted
## The per-frame state a scene's behaviours produce at song time t, in a renderer-neutral form, so the same state can be
## applied to Godot nodes, dumped to JSON and diffed against another engine's recording (an "oracle" export) frame by frame.
##   objs[key] = {v: bool, m: Array[16] (column-major 4x4, world space, three.js / glTF convention), mat: {uniform: value},
##                map: texture key, inst: {n, m: PackedFloat32Array(16 n), c: PackedFloat32Array(3 n), ...}}
##   glob      = free-form global values (look / colour-script uniforms, lights, ...)
##   cam       = {p: [x, y, z], q: [x, y, z, w], fov, near, far} (world units of the scene), or empty
## Behaviours only write what they drive; a consumer falls back to its other source for anything missing.
## Typical use (per sub-frame):  S.clear(); for b in behaviours: b.update(t, S); then apply S.objs / S.glob / S.cam.

var t := 0.0
var objs := {}
var glob := {}
var cam := {}

func clear(time: float = 0.0) -> void:
	t = time; objs.clear(); glob.clear(); cam.clear()

func o(key: String) -> Dictionary:
	if not objs.has(key): objs[key] = {}
	return objs[key]

func set_visible(key: String, v: bool) -> void: o(key)["v"] = v
func set_matrix(key: String, m: Array) -> void: o(key)["m"] = m
func set_mat(key: String, vals: Dictionary) -> void:
	var d: Dictionary = o(key).get("mat", {})
	d.merge(vals, true); o(key)["mat"] = d
func set_map(key: String, tex_key: String) -> void: o(key)["map"] = tex_key
func set_inst(key: String, inst: Dictionary) -> void: o(key)["inst"] = inst
func is_visible(key: String, dflt: bool = true) -> bool: return bool(objs.get(key, {}).get("v", dflt))

## JSON-able snapshot (matrices as plain float lists, rounded like an export would be)
func to_dict(digits: int = 6) -> Dictionary:
	var r := {}
	for k in objs:
		var d := {}
		for f in objs[k]:
			var v = objs[k][f]
			if f == "inst":   # instance arrays rounded to 3 decimals (like a typical export), emitter index / tags if given
				var di := {"n": v.get("n", 0)}
				for a in ["m", "c"]: if v.get(a) != null: di[a] = _round(v[a], 3)
				for a in ["e", "tags"]: if v.has(a): di[a] = Array(v[a])
				d[f] = di
			elif v is Array or v is PackedFloat32Array or v is PackedFloat64Array: d[f] = _round(v, digits)
			else: d[f] = v
		r[k] = d
	return {"t": t, "objs": r, "glob": glob.duplicate(true), "cam": cam.duplicate(true)}   # copies: clear() empties these dicts in place

static func _round(a, digits: int) -> Array:
	var p := pow(10.0, digits); var out := []
	for x in a: out.append(round(float(x) * p) / p if (x is float or x is int) else x)
	return out
