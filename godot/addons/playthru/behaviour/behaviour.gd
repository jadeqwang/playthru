class_name PlaythruBehaviour
extends RefCounted
## Base class of a scene behaviour: the code that moves, shows, hides and re-colours world objects as a function of song time.
## A project subclasses it once per scene (or per concern: props, fx, look, camera) and registers it with its runner;
## the runner calls setup() once and update(t, state) for every rendered (sub-)frame, in registration order.
## Contract:
##   * update() is a PURE function of t (and of setup-time data): no wall clock, no accumulated state, so any frame can be
##     rendered alone and two runs give identical frames.
##   * it writes only into the PlaythruSceneState it is given (keys = the world builder's object ids), never into nodes, so the
##     same code drives the Godot scene, a headless dump, and a parity diff against another engine.
##   * covers() lists the object keys it drives (for coverage reports and fallbacks).
## ctx (setup) is a free-form Dictionary from the runner, e.g. {objs: {id: build record}, beats: PlaythruCue.Beats,
## heroes: provider of character positions, units_per_m: float}.

var ctx := {}

func setup(c: Dictionary) -> void: ctx = c
func update(_t: float, _S) -> void: pass
func covers() -> Array: return []
## optional: a short name for logs / coverage tables
func name() -> String: return get_script().resource_path.get_file().get_basename()
