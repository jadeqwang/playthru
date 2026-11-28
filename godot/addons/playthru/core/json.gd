class_name PlaythruJson
extends RefCounted
# JSON helpers shared by the addon: load files, resolve relative paths, read vectors, deep-merge option overrides,
# and look up "key/path" references inside a document.

static func load_file(path: String) -> Variant:
	if not FileAccess.file_exists(path):
		push_error("playthru: missing json " + path)
		return null
	var v = JSON.parse_string(FileAccess.get_file_as_string(path))
	if v == null: push_error("playthru: bad json " + path)
	return v

# A path in a config is relative to the directory of that config file, unless it is absolute or res:// / user://.
static func resolve(base_dir: String, p: String) -> String:
	if p == "" or p.is_absolute_path() or p.begins_with("res://") or p.begins_with("user://"): return p
	return base_dir.path_join(p).simplify_path()

static func globalize(p: String) -> String:
	if p.begins_with("res://") or p.begins_with("user://"): return ProjectSettings.globalize_path(p)
	return p

static func vec3(a, dflt: Vector3 = Vector3.ZERO) -> Vector3:
	if a is Vector3: return a
	if a is Array and a.size() >= 3: return Vector3(float(a[0]), float(a[1]), float(a[2]))
	return dflt

static func vec2(a, dflt: Vector2 = Vector2.ZERO) -> Vector2:
	if a is Vector2: return a
	if a is Array and a.size() >= 2: return Vector2(float(a[0]), float(a[1]))
	return dflt

static func quat_xyzw(a) -> Quaternion:
	return Quaternion(float(a[0]), float(a[1]), float(a[2]), float(a[3])).normalized()

# Deep merge: dictionaries merge key by key, everything else (arrays included) is replaced. Returns a new dictionary.
static func merge(base: Dictionary, over: Dictionary) -> Dictionary:
	var out = base.duplicate(true)
	for k in over.keys():
		if out.has(k) and out[k] is Dictionary and over[k] is Dictionary:
			out[k] = merge(out[k], over[k])
		else:
			out[k] = over[k].duplicate(true) if (over[k] is Dictionary or over[k] is Array) else over[k]
	return out

# Look up "a/b/0/c" in nested dictionaries / arrays. Returns dflt when any step is missing.
static func at(doc, key_path: String, dflt = null):
	var cur = doc
	for part in key_path.split("/", false):
		if cur is Dictionary and cur.has(part): cur = cur[part]
		elif cur is Array and part.is_valid_int() and int(part) < cur.size(): cur = cur[int(part)]
		else: return dflt
	return cur

# Config "options": {flag: {value: overrides}}. For every flag given on the command line (`--flag value`), the matching
# override block is deep-merged into the config (in the order the options are listed in the config).
static func apply_options(cfg: Dictionary, args: Dictionary) -> Dictionary:
	if not cfg.has("options"): return cfg
	var out = cfg
	var applied = []
	for flag in cfg["options"].keys():
		if not args.has(flag): continue
		var val = String(args[flag])
		var table: Dictionary = cfg["options"][flag]
		if table.has(val):
			out = merge(out, table[val]); applied.append("%s=%s" % [flag, val])
	if not applied.is_empty(): out["_options_applied"] = applied
	return out
