# playthru behaviour helpers

Scene behaviour as pure functions of song time: the code that moves, shows, hides and re-colours world objects per frame.
Modules write a renderer-neutral `PlaythruSceneState`, so the same code drives the Godot scene, a headless dump, and a
frame-by-frame parity diff against another engine's recording (useful when porting a scene from a JS / three.js engine).

| file | class | purpose |
|---|---|---|
| `behaviour.gd` | `PlaythruBehaviour` | Module base: `setup(ctx)`, `update(t, state)` (pure in t), `covers()` (object keys it drives). |
| `scene_state.gd` | `PlaythruSceneState` | Per-frame state: `objs[key] = {v, m (16 col-major), mat {uniform: value}, map, inst}`, `glob`, `cam`; `to_dict()` for dumps. |
| `cue.gd` | `PlaythruCue` | Song-time helpers: `smooth`, `snap` (cue -> output frame), `on` / `since`, `pulse`, Catmull-Rom `path_at` (+ double `path_at_d`), variable-tempo `Beats` grid. |
| `burst.gd` | `PlaythruBurst` | Closed-form particle bursts (seeded, ballistic, shrink + tumble) -> instance matrices / colours. |
| `beam.gd` | `PlaythruBeam` | Beam / connector strips: polyline drawn to a fraction, one stretched cylinder per segment; `block` (beam stopped by upright capsules = characters), `sag_segments` (hanging cable / rope), `billboard` (sprite-style camera-facing quad matrix). |
| `three_cam.gd` | `PlaythruThreeCam` | three.js camera `lookAt` / `rotateZ` / aim on double Arrays (camera rigs ported from three.js); `spring_follow`: an order-free damped-spring chase camera (re-integrated from the shot start each frame). |
| `shatter.gd` | `PlaythruShatter` | 2D UI shatter: a plate texture cut into a tile grid over bands, tiles fly off on closed-form ballistic arcs (hash delay, spin, shrink, fade, crack flash). |
| `shatter_layer.gd` + `shatter_plate.gdshader` | `PlaythruShatterLayer` | SubViewport that draws a `PlaythruShatter` (one MultiMesh of tile quads) -> premultiplied overlay texture to composite after the post chain. |
| `reticle_layer.gd` + `reticle.gdshader` | `PlaythruReticleLayer` | First-person aim reticle (dark rim + dot + an outer ring that snaps onto a target and pops), drawn analytically into a transparent SubViewport -> premultiplied overlay texture to composite after the post chain; `project(p, cam, aspect)` = NDC of a world point for a three.js-style camera (snap-to-target without a Camera3D). |

Typical runner loop (per rendered sub-frame, after characters are posed at t):

```gdscript
S.clear(t)
for m in modules: m.update(t, S)
# apply: for key in S.objs: node.visible = S.objs[key].v; node.transform = to_transform(S.objs[key].m); ...
# camera: S.cam {p, q, fov, near, far}; globals: S.glob
```

Rules: no wall clock and no accumulated state in `update()` (any frame renders alone, renders are deterministic); a module
writes only what it drives, and the runner falls back to its other source for the rest.
