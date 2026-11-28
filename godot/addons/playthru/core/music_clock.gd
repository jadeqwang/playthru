class_name PlaythruMusicClock
extends Node
# Song time. Everything in a playthru scene is a function of song time t (seconds on the music's own clock), so renders are
# deterministic: t = from - preroll + frame / fps, advanced once per _process (Movie Maker calls _process once per written
# frame with a fixed delta; never use the wall clock). Optional beat grid: either a list of beat times or period + offset.
# Phase 2 (MusicTimeline): song audio + beat/bar map driving AnimationPlayer tracks, cues and cuts.
signal ticked(t: float, frame: int)
signal finished()

@export var from_s := 0.0
@export var to_s := 5.0
@export var fps := 30.0
@export var preroll_s := 0.0
@export var auto_advance := true       # false: the owner calls step() itself
@export var beat_period_s := 0.0        # 0 = no regular grid
@export var beat_offset_s := 0.0        # song time of beat 0
var beats: Array = []                   # explicit beat times (song s), used when non-empty
var frame := 0
var t := 0.0
var done := false

func configure(cfg: Dictionary) -> void:
	from_s = float(cfg.get("from", from_s)); to_s = float(cfg.get("to", to_s)); fps = float(cfg.get("fps", fps))
	preroll_s = float(cfg.get("preroll", preroll_s))
	var b = cfg.get("beats", {})
	if b is Array: beats = b
	elif b is Dictionary:
		beat_period_s = float(b.get("period_s", beat_period_s)); beat_offset_s = float(b.get("offset_s", beat_offset_s))
		if b.has("times"): beats = b["times"]
	t = start_time()

func start_time() -> float:
	return from_s - preroll_s

func time_at(f: int) -> float:
	return start_time() + f / fps

func reset() -> void:
	frame = 0; done = false; t = start_time()

# advance one frame: emits ticked(t) for the current frame, then moves on; emits finished() once t reaches to_s
func step() -> float:
	if done: return t
	t = time_at(frame)
	ticked.emit(t, frame)
	frame += 1
	if t >= to_s - 1e-6:
		done = true; finished.emit()
	return t

func _process(_dt: float) -> void:
	if auto_advance: step()

# fractional beat index at song time t (grid or explicit list, linear between listed beats)
func beat_at(tt: float) -> float:
	if not beats.is_empty():
		if beats.size() == 1: return 0.0
		var i = 0
		while i < beats.size() - 2 and float(beats[i + 1]) <= tt: i += 1
		return i + (tt - float(beats[i])) / max(float(beats[i + 1]) - float(beats[i]), 1e-6)
	if beat_period_s > 0.0: return (tt - beat_offset_s) / beat_period_s
	return 0.0

func beat_time(k: float) -> float:
	if not beats.is_empty():
		var i = clampi(int(floor(k)), 0, beats.size() - 1)
		if i + 1 < beats.size(): return lerp(float(beats[i]), float(beats[i + 1]), k - i)
		return float(beats[i])
	return beat_offset_s + k * beat_period_s
