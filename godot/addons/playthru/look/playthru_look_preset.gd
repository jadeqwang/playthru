@tool
class_name PlaythruLookPreset
extends Resource
## Data for a PlaythruLook post stack: every number lives here, none in code.
## Load from JSON with load_json(path) (keys = the property names below), or save as a .tres.
## Vectors in JSON are arrays ([x, y] / [x, y, z] / [x, y, z, w]); shader parameter dictionaries are passed to the shaders by
## uniform name (see README.md "Preset fields").

@export var preset_name: String = ""
@export var description: String = ""
## Output size in px. (0, 0) = the window size at startup.
@export var resolution: Vector2i = Vector2i(960, 540)
## 3D MSAA sample count of the HDR viewport: 0, 2, 4 or 8.
@export var msaa_3d: int = 4
## Preset units per Godot unit (metre). All distance parameters (AO radius, fog, DOF focus, triplanar scale) are in preset units.
@export var unit_scale: float = 1.0

## Sub-frame accumulation motion blur: N sub-frames per output frame spread over `shutter` of the frame interval (1 = off).
@export var mblur_samples: int = 1
@export var shutter: float = 0.5
## Output frame rate of the look clock (song seconds advance 1/fps per output frame).
@export var fps: float = 30.0
## The AO noise pattern repeats after this many Godot frames (sub-frames see different noise and average it out).
@export var noise_period: int = 64

## In-3D post pass (DOF, GTAO, atmosphere, god rays). Empty shader = built-in shaders/post3d.gdshader.
@export var post3d_shader: String = ""
@export var post3d: Dictionary = {}
## Bloom: {enabled, threshold, smooth_width, strength, radius, kernel_radii: [5 ints]}.
@export var bloom: Dictionary = {"enabled": false}
## Screen passes after accumulation, innermost first. Each: {name, shader, hdr, params}. shader "final" = built-in final pass;
## other values are res:// paths (or paths relative to this addon) of canvas_item shaders reading u_src (+ u_mask, u_res, u_time).
@export var passes: Array = [{"name": "final", "shader": "final", "hdr": false, "params": {}}]
## Sky shader uniforms (sky_*, hemi_*, env_*), also pushed into post3d and any material given to PlaythruLook.apply_sky().
@export var sky: Dictionary = {}
## Environment built when the content has no WorldEnvironment: {sky: "playthru"|"none", background_color, ambient_energy,
## radiance_size}. Tonemapping, glow and SSAO are always forced off (the post stack does them).
@export var environment: Dictionary = {"sky": "playthru"}
## Colour-script mask pass: {enabled, layer (1-20), group, occluders}.
@export var mask: Dictionary = {"enabled": false}
## Optional light calibration applied to the content's sun / fill DirectionalLight3D when PlaythruLook.apply_lights is on:
## {sun: {color_linear, intensity_ref, shadow: {...}}, fill: {...}}. Godot energy = intensity_ref / PI (see README).
@export var lights: Dictionary = {}
## Renderer settings applied at runtime: {directional_shadow_size, soft_shadow_filter_quality}.
@export var render: Dictionary = {}


## Fill this preset from a JSON file (keys = property names; "name" = preset_name; keys starting with "_" are comments).
## Usage: var p := PlaythruLookPreset.new(); p.load_json(path)   (or PlaythruLook.load_preset(path))
func load_json(path: String) -> Error:
	var txt := FileAccess.get_file_as_string(path)
	if txt == "":
		push_error("PlaythruLookPreset: cannot read %s" % path)
		return ERR_FILE_CANT_READ
	var d = JSON.parse_string(txt)
	if not (d is Dictionary):
		push_error("PlaythruLookPreset: %s is not a JSON object" % path)
		return ERR_PARSE_ERROR
	from_dict(d)
	return OK


func from_dict(d: Dictionary) -> void:
	for k in d.keys():
		if str(k).begins_with("_"):
			continue   # "_doc", "_provenance": comments
		var key := "preset_name" if k == "name" else str(k)
		if not (key in self):
			push_warning("PlaythruLookPreset: unknown key '%s' ignored" % key)
			continue
		var v = d[k]
		match key:
			"resolution":
				v = Vector2i(int(v[0]), int(v[1]))
			"msaa_3d", "mblur_samples", "noise_period":
				v = int(v)
			"unit_scale", "shutter", "fps":
				v = float(v)
		set(key, v)


func to_dict() -> Dictionary:
	return {"name": preset_name, "description": description, "resolution": [resolution.x, resolution.y], "msaa_3d": msaa_3d,
		"unit_scale": unit_scale, "mblur_samples": mblur_samples, "shutter": shutter, "fps": fps, "noise_period": noise_period,
		"post3d_shader": post3d_shader, "post3d": post3d, "bloom": bloom, "passes": passes, "sky": sky,
		"environment": environment, "mask": mask, "lights": lights, "render": render}


## JSON value -> Godot shader parameter value (arrays become vectors).
static func to_variant(v):
	if v is Array:
		var all_num := true
		for x in v:
			if not (x is float or x is int):
				all_num = false
		if all_num:
			match v.size():
				2: return Vector2(v[0], v[1])
				3: return Vector3(v[0], v[1], v[2])
				4: return Vector4(v[0], v[1], v[2], v[3])
	return v
