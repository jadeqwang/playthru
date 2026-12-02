class_name PlaythruShatter
extends RefCounted
## 2D UI shatter: a flat "plate" (a HUD / bar layer rendered into a texture, in a W x H design space with y UP, like an
## orthographic three.js UI camera) is cut into a tile grid over one or more bands; on impact every tile flies away from its
## band's centre on a closed-form ballistic arc (delay by distance + hash jitter, outward speed, lift, gravity, spin, shrink),
## with a short crack flash on the tile edges and a global fade. Pure function of s = t - impact; no accumulated state.
## Same formulas and hash as the common three.js "instanced tiles sampling the UI render target" pattern, so a JS shatter
## ports with the same instance matrices.
##   var S := PlaythruShatter.new(320, 180, PlaythruShatter.grid(320, 180, [[0, 36, 160, -6], [153, 180, 160, 184]], 10, 9))
##   var st := S.state(t - impact)   # {visible, opacity, crack, edge: Vector2, xf: Array of [x, y, rz, sx, sy] per tile}
## Params (defaults = the reference JS): delay0 0.015, delay_d 0.0009, delay_r 0.03, sp0 60, sp_r 120, sp_y 0.25,
## up0 50, up_r 140, jit 30, g 620, spin 14, shrink 0.7, min_scale 0.2, fade_a 0.6, fade_b 1.4, life 1.6, crack 0.1.

const DEF := {"delay0": 0.015, "delay_d": 0.0009, "delay_r": 0.03, "sp0": 60.0, "sp_r": 120.0, "sp_y": 0.25, "up0": 50.0, "up_r": 140.0,
	"jit": 30.0, "g": 620.0, "spin": 14.0, "shrink": 0.7, "min_scale": 0.2, "fade_a": 0.6, "fade_b": 1.4, "life": 1.6, "crack": 0.1}

var W := 320.0
var H := 180.0
var tiles: Array = []      # [{x, y, w, h, cx, cy}] design units, y up, (x, y) = bottom-left corner
var P := {}
var tw := 10.0
var th := 9.0

func _init(w: float, h: float, tile_list: Array, tile_w: float = 10.0, tile_h: float = 9.0, params: Dictionary = {}) -> void:
	W = w; H = h; tiles = tile_list; tw = tile_w; th = tile_h
	P = DEF.duplicate(); P.merge(params, true)

## tiles of tw x th over each band [y0, y1, cx, cy] (rows from y0 up, columns from x 0; edge tiles clipped to the band / width),
## each flying away from its band centre (cx, cy)
static func grid(w: float, h: float, bands: Array, tile_w: float, tile_h: float) -> Array:
	var out := []
	for b in bands:
		var y0 := float(b[0]); var y1 := float(b[1])
		var y := y0
		while y < y1:
			var x := 0.0
			while x < w:
				out.append({"x": x, "y": y, "w": minf(tile_w, w - x), "h": minf(tile_h, y1 - y), "cx": float(b[2]), "cy": float(b[3])})
				x += tile_w
			y += tile_h
	return out

## the classic GLSL-style sin hash (JS: x = sin(i*127.1 + k*311.7)*43758.5453; x - floor(x)), doubles
static func tile_hash(i: int, k: int) -> float:
	var x := sin(i * 127.1 + k * 311.7) * 43758.5453
	return x - floor(x)

static func _smooth(a: float, b: float, x: float) -> float:
	var u := clampf((x - a) / (b - a), 0.0, 1.0); return u * u * (3.0 - 2.0 * u)

## per-tile UV rect in the plate texture (GL convention: v = 0 at the bottom row): Color(u, v, du, dv)
func uv_rect(i: int) -> Color:
	var tl: Dictionary = tiles[i]
	return Color(tl["x"] / W, tl["y"] / H, tl["w"] / W, tl["h"] / H)

func state(s: float) -> Dictionary:
	var xf := []
	for i in tiles.size():
		var tl: Dictionary = tiles[i]
		var x: float = tl["x"] + tl["w"] / 2.0; var y: float = tl["y"] + tl["h"] / 2.0; var rz := 0.0; var sc := 1.0
		var dx: float = x - tl["cx"]; var dy: float = y - tl["cy"]
		var d := sqrt(dx * dx + dy * dy)
		if d == 0.0: d = 1.0
		var delay: float = P["delay0"] + P["delay_d"] * d + P["delay_r"] * tile_hash(i, 1)
		var u := s - delay
		if u > 0.0:
			var sp: float = P["sp0"] + P["sp_r"] * tile_hash(i, 2); var up: float = P["up0"] + P["up_r"] * tile_hash(i, 3)
			x += (dx / d) * sp * u + (tile_hash(i, 4) - 0.5) * P["jit"] * u
			y += (dy / d) * sp * P["sp_y"] * u + up * u - 0.5 * P["g"] * u * u
			rz = (tile_hash(i, 5) - 0.5) * P["spin"] * u; sc = maxf(P["min_scale"], 1.0 - P["shrink"] * u)
		xf.append([x, y, rz, tl["w"] * sc, tl["h"] * sc])
	var cr: float = P["crack"]
	return {"visible": s < P["life"], "opacity": 1.0 - _smooth(P["fade_a"], P["fade_b"], s), "crack": (1.0 - s / cr) if (s >= 0.0 and s < cr) else 0.0,
		"edge": Vector2(1.0 / tw, 1.0 / th), "xf": xf}
