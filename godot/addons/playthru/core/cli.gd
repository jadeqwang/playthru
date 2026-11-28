class_name PlaythruCli
extends RefCounted
# Command-line arguments for headless / Movie Maker runs. Godot passes everything after `--` as user args:
#   godot --path P [--headless] [--write-movie f.png --fixed-fps 30] -- --run run.json --cam show --from 81 --to 86 --dump x.json
# `--key value` -> {"key": "value"}; a bare `--flag` (next token missing or another --key) -> {"flag": "1"}.

static func parse(argv: PackedStringArray = PackedStringArray()) -> Dictionary:
	var a = argv if not argv.is_empty() else OS.get_cmdline_user_args()
	var out = {}
	var i = 0
	while i < a.size():
		var s: String = a[i]
		if s.begins_with("--"):
			var k = s.substr(2)
			if k.contains("="):
				var kv = k.split("=", true, 1); out[kv[0]] = kv[1]
			elif i + 1 < a.size() and not String(a[i + 1]).begins_with("--"):
				out[k] = a[i + 1]; i += 1
			else:
				out[k] = "1"
		i += 1
	return out

static func num(args: Dictionary, k: String, dflt: float) -> float:
	return float(args[k]) if args.has(k) else dflt

static func floats(args: Dictionary, k: String) -> Array:
	var out = []
	if args.has(k):
		for x in String(args[k]).split(",", false): out.append(float(x))
	return out
