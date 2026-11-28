class_name PlaythruRng
extends RefCounted
## Seeded RNG + value noise that reproduce common JavaScript procedural-world helpers bit for bit
## (mulberry32, integer-hash value noise, fbm), so a world authored in JS/three.js rebuilds identically in Godot.
## JS int semantics are emulated with 64-bit ints: i32() = ToInt32, u32() = ToUint32, imul() = Math.imul.
##   var r = PlaythruRng.new(77); r.next()  -> float in [0, 1)
##   PlaythruRng.vnoise(x, y, s) / PlaythruRng.fbm(x, y, oct, s)

const TWO32 := 4294967296.0

var _a: int = 0

func _init(seed: int = 1) -> void:
	_a = seed & 0xFFFFFFFF

static func i32(x: int) -> int:
	return ((x & 0xFFFFFFFF) ^ 0x80000000) - 0x80000000

static func u32(x: int) -> int:
	return x & 0xFFFFFFFF

static func imul(a: int, b: int) -> int:
	return i32(i32(a) * i32(b))

## JS ToInt32 of a double (truncate toward zero, then modulo 2^32)
static func to_i32(v: float) -> int:
	if is_nan(v) or is_inf(v): return 0
	var t := int(v) if absf(v) < 9.0e18 else int(fmod(v, TWO32))
	return i32(t)

## mulberry32: one step -> [0, 1)
func next() -> float:
	_a = (_a + 0x6D2B79F5) & 0xFFFFFFFF
	var t: int = _a
	t = imul(t ^ (t >> 15), t | 1)
	t = i32(t) ^ i32(i32(t) + imul(i32(t) ^ (u32(t) >> 7), i32(t) | 61))
	return float(u32(t ^ (u32(t) >> 14))) / TWO32

## integer hash of a lattice point (x, y) with seed s (s may be fractional: JS computes the sum in doubles)
static func hash2(x: float, y: float, s: float = 0.0) -> float:
	var h := to_i32(x * 374761393.0 + y * 668265263.0 + s * 2147483647.0)
	h = imul(h ^ (u32(h) >> 13), 1274126177)
	return float(u32(h ^ (u32(h) >> 16))) / TWO32

static func vnoise(x: float, y: float, s: float = 0.0) -> float:
	var xi := floorf(x); var yi := floorf(y); var xf := x - xi; var yf := y - yi
	var u := xf * xf * (3.0 - 2.0 * xf); var v := yf * yf * (3.0 - 2.0 * yf)
	var a := hash2(xi, yi, s); var b := hash2(xi + 1.0, yi, s); var c := hash2(xi, yi + 1.0, s); var d := hash2(xi + 1.0, yi + 1.0, s)
	return a + (b - a) * u + (c - a) * v + (a - b - c + d) * u * v

static func fbm(x: float, y: float, oct: int = 4, s: float = 0.0) -> float:
	var a := 0.5; var f := 1.0; var sum := 0.0
	for i in oct:
		sum += a * vnoise(x * f, y * f, s + i * 17)
		a *= 0.5; f *= 2.03
	return sum

## stable hash of an integer voxel index -> [0, 1)
static func vox_hash(x: int, y: int, z: int) -> float:
	var h := to_i32(float(x) * 374761393.0 + float(y) * 668265263.0 + float(z) * 1274126177.0)
	h = imul(h ^ (u32(h) >> 13), 1103515245); h = h ^ (u32(h) >> 16)
	return float(u32(h)) / TWO32
