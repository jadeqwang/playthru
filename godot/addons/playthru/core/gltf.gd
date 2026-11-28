class_name PlaythruGltf
extends RefCounted
# Runtime glTF loading (no import step, so project assets can live outside the Godot project).

static func load_scene(path: String) -> Node3D:
	var doc = GLTFDocument.new(); var st = GLTFState.new()
	var err = doc.append_from_file(_g(path), st)
	if err != OK:
		push_error("playthru: glTF load failed (%d): %s" % [err, path]); return null
	return doc.generate_scene(st)

# The first animation of a glb (e.g. a mocap clip baked on the character's skeleton), duplicated so the scene can be freed.
static func first_animation(path: String) -> Animation:
	var sc = load_scene(path)
	if sc == null: return null
	var aps = sc.find_children("*", "AnimationPlayer", true, false)
	var a: Animation = null
	if not aps.is_empty():
		var ap: AnimationPlayer = aps[0]
		var names = ap.get_animation_list()
		if not names.is_empty(): a = ap.get_animation(names[0]).duplicate(true)
	sc.free()
	return a

# glTF node "extras" straight from a .glb's JSON chunk (independent of how the importer maps metadata).
static func node_extras(path: String, node_name: String) -> Dictionary:
	var f = FileAccess.open(_g(path), FileAccess.READ)
	if f == null: return {}
	f.seek(12); var n = f.get_32(); f.seek(20)
	var J = JSON.parse_string(f.get_buffer(n).get_string_from_utf8())
	if J == null: return {}
	for nd in J.get("nodes", []):
		if nd.get("name", "") == node_name: return nd.get("extras", {})
	return {}

static func _g(p: String) -> String:
	return ProjectSettings.globalize_path(p) if p.begins_with("res://") or p.begins_with("user://") else p
