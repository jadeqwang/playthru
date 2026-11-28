class_name PlaythruColor3
extends RefCounted
## three.js (r152+, colour management on) Color semantics on plain [r, g, b] Arrays of doubles in the LINEAR working space:
## hex/CSS input is sRGB -> linear; setRGB/setHSL/setScalar are working space (no conversion). Same formulas as three.js.

static func srgb_to_linear(c: float) -> float:
	return c * 0.0773993808 if c < 0.04045 else pow(c * 0.9478672986 + 0.0521327014, 2.4)

static func linear_to_srgb(c: float) -> float:
	return c * 12.92 if c < 0.0031308 else 1.055 * pow(c, 0.41666) - 0.055

## '#rrggbb' or 0xRRGGBB -> linear [r, g, b]
static func hex(h) -> Array:
	var n: int
	if h is String: n = (h as String).trim_prefix("#").hex_to_int()
	else: n = int(h)
	return [srgb_to_linear(float((n >> 16) & 255) / 255.0), srgb_to_linear(float((n >> 8) & 255) / 255.0), srgb_to_linear(float(n & 255) / 255.0)]

static func _hue2rgb(p: float, q: float, t: float) -> float:
	if t < 0.0: t += 1.0
	if t > 1.0: t -= 1.0
	if t < 1.0 / 6.0: return p + (q - p) * 6.0 * t
	if t < 1.0 / 2.0: return q
	if t < 2.0 / 3.0: return p + (q - p) * 6.0 * (2.0 / 3.0 - t)
	return p

static func _emod(n: float, m: float) -> float:
	return fmod(fmod(n, m) + m, m)

static func hsl(h: float, s: float, l: float) -> Array:
	h = _emod(h, 1.0); s = clampf(s, 0.0, 1.0); l = clampf(l, 0.0, 1.0)
	if s == 0.0: return [l, l, l]
	var p := l * (1.0 + s) if l <= 0.5 else l + s - (l * s)
	var q := 2.0 * l - p
	return [_hue2rgb(q, p, h + 1.0 / 3.0), _hue2rgb(q, p, h), _hue2rgb(q, p, h - 1.0 / 3.0)]

## -> [h, s, l]
static func get_hsl(c: Array) -> Array:
	var r: float = c[0]; var g: float = c[1]; var b: float = c[2]
	var mx := maxf(r, maxf(g, b)); var mn := minf(r, minf(g, b))
	var hue := 0.0; var sat := 0.0; var light := (mn + mx) / 2.0
	if mn == mx: return [0.0, 0.0, light]
	var d := mx - mn
	sat = d / (mx + mn) if light <= 0.5 else d / (2.0 - mx - mn)
	if mx == r: hue = (g - b) / d + (6.0 if g < b else 0.0)
	elif mx == g: hue = (b - r) / d + 2.0
	else: hue = (r - g) / d + 4.0
	hue /= 6.0
	return [hue, sat, light]

static func offset_hsl(c: Array, h: float, s: float, l: float) -> Array:
	var q := get_hsl(c)
	return hsl(q[0] + h, q[1] + s, q[2] + l)

static func lerp(a: Array, b: Array, t: float) -> Array:
	return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t]

static func mul(a: Array, k: float) -> Array:
	return [a[0] * k, a[1] * k, a[2] * k]
