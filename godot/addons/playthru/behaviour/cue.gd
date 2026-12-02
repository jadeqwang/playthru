class_name PlaythruCue
extends RefCounted
## Song-time helpers for scene behaviour: everything a scene does is a pure function of song time t (seconds), so a render is
## deterministic and any frame can be evaluated on its own. Same formulas as the usual JS show-timing helpers (smoothstep easing,
## frame snapping of cue times, Catmull-Rom key paths, a variable-tempo beat grid), so behaviour authored in a JS engine ports
## with the same numbers.
##   PlaythruCue.smooth(a, b, t)          smoothstep of t over [a, b]
##   PlaythruCue.snap(e, fps)             cue time e snapped to the nearest output frame
##   PlaythruCue.on(t, e) / since(t, e)   has the (snapped) cue fired / time since it
##   PlaythruCue.path_at(t, keys)         Catmull-Rom through [[t, Vector3], ...] (clamped at both ends)
##   var g := PlaythruCue.Beats.new(beat_times); g.beat_at(t)   fractional beat index on a variable-tempo grid

static var fps := 30.0

static func clamp01(x: float) -> float: return maxf(0.0, minf(1.0, x))
static func lerpf_(a: float, b: float, u: float) -> float: return a + (b - a) * u
static func smooth(a: float, b: float, x: float) -> float:
	var u := clamp01((x - a) / (b - a)); return u * u * (3.0 - 2.0 * u)
## the frame index nearest to e (JS Math.round: halves round up)
static func frame_of(e: float, f: float = -1.0) -> int: return int(floor(e * (fps if f <= 0.0 else f) + 0.5))
static func snap(e: float, f: float = -1.0) -> float:
	var ff := fps if f <= 0.0 else f; return frame_of(e, ff) / ff
static func on(t: float, e: float) -> bool: return t >= snap(e) - 1e-6
static func since(t: float, e: float) -> float: return t - snap(e)
## index of the last cue in `times` that has fired at t, -1 if none
static func last_idx(t: float, times: Array) -> int:
	var k := -1
	for i in times.size(): if on(t, float(times[i])): k = i
	return k
## true only on the output frame nearest to one of `times`
static func exact_frame(t: float, times: Array) -> bool:
	var f := frame_of(t)
	for e in times: if frame_of(float(e)) == f: return true
	return false
## 1 on each cue frame, decaying exponentially with time constant d
static func pulse(t: float, times: Array, d: float = 0.12) -> float:
	var v := 0.0
	for e in times:
		var s := since(t, float(e))
		if s >= -1e-6: v = maxf(v, exp(-maxf(0.0, s) / d))
	return v

## Catmull-Rom through keyframes [[t, Vector3], ...], clamped outside the keys (uniform parameter per segment)
static func path_at(t: float, keys: Array) -> Vector3:
	if t <= float(keys[0][0]): return keys[0][1]
	if t >= float(keys[-1][0]): return keys[-1][1]
	var i := 0
	while t > float(keys[i + 1][0]): i += 1
	var u := (t - float(keys[i][0])) / (float(keys[i + 1][0]) - float(keys[i][0]))
	var p0: Vector3 = keys[maxi(0, i - 1)][1]; var p1: Vector3 = keys[i][1]; var p2: Vector3 = keys[i + 1][1]; var p3: Vector3 = keys[mini(keys.size() - 1, i + 2)][1]
	var u2 := u * u; var u3 := u2 * u
	return p0 * (-0.5 * u3 + u2 - 0.5 * u) + p1 * (1.5 * u3 - 2.5 * u2 + 1.0) + p2 * (-1.5 * u3 + 2.0 * u2 + 0.5 * u) + p3 * (0.5 * u3 - 0.5 * u2)

## Same as path_at but on PackedFloat64-style double components (Vector3 is float32 in standard Godot builds: use this when the
## result must match a JS (double) implementation to < 1e-6). keys: [[t, [x, y, z]], ...]; returns [x, y, z].
static func path_at_d(t: float, keys: Array) -> Array:
	if t <= float(keys[0][0]): return keys[0][1].duplicate()
	if t >= float(keys[-1][0]): return keys[-1][1].duplicate()
	var i := 0
	while t > float(keys[i + 1][0]): i += 1
	var u := (t - float(keys[i][0])) / (float(keys[i + 1][0]) - float(keys[i][0]))
	var p0: Array = keys[maxi(0, i - 1)][1]; var p1: Array = keys[i][1]; var p2: Array = keys[i + 1][1]; var p3: Array = keys[mini(keys.size() - 1, i + 2)][1]
	var u2 := u * u; var u3 := u2 * u
	var w := [-0.5 * u3 + u2 - 0.5 * u, 1.5 * u3 - 2.5 * u2 + 1.0, -1.5 * u3 + 2.0 * u2 + 0.5 * u, 0.5 * u3 - 0.5 * u2]
	var o := [0.0, 0.0, 0.0]
	for c in 3: o[c] = ((((0.0 + float(p0[c]) * w[0]) + float(p1[c]) * w[1]) + float(p2[c]) * w[2]) + float(p3[c]) * w[3])
	return o

## Variable-tempo beat grid (beat times in song seconds): beat(i) <-> beat_at(t), linear between grid beats, extrapolated outside.
class Beats:
	var B: PackedFloat64Array
	func _init(times: Array) -> void: B = PackedFloat64Array(times)
	## from a timing document {beat_grid: {beats: [{t}, ...]}} (or a plain list of times)
	static func from_doc(doc) -> Beats:
		var ts := []
		if doc is Array: ts = doc
		else: for b in doc["beat_grid"]["beats"]: ts.append(float(b["t"]) if b is Dictionary else float(b))
		return Beats.new(ts)
	func beat(i: float) -> float:
		var n := B.size()
		if i <= 0.0: return B[0] + i * (B[1] - B[0])
		if i >= n - 1: return B[n - 1] + (i - (n - 1)) * (B[n - 1] - B[n - 2])
		var k := int(floor(i)); var f := i - k
		return B[k] + f * (B[k + 1] - B[k])
	func beat_at(t: float) -> float:
		var n := B.size()
		if t <= B[0]: return (t - B[0]) / (B[1] - B[0])
		if t >= B[n - 1]: return n - 1 + (t - B[n - 1]) / (B[n - 1] - B[n - 2])
		var lo := 0; var hi := n - 1
		while hi - lo > 1:
			var m := (lo + hi) >> 1
			if B[m] <= t: lo = m
			else: hi = m
		return lo + (t - B[lo]) / (B[lo + 1] - B[lo])
