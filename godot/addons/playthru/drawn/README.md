# playthru drawn: a pencil-on-paper look whose completion is driven by events

A reusable "drawn" material set for Godot 4.7 (Forward+): **paper grain, graphite contour lines, hatching in the shadows,
coloured-pencil colour**, plus a **completion field** (two channels, five looks: BLANK -> SKETCH -> FIXTURE -> FUNCTION -> LIVE) by what characters do (a footstep, a strum, a puzzle solved). Written for a music video whose
second half is "the unwritten part of a notebook, finished by the band's actions"; nothing in it is specific to that project.

## Files
| file | what |
|--|--|
| `shaders/drawn.gdshaderinc` | the core: `drawn_completion(p)`, `drawn_fg(p, base, out tint)`, `drawn_albedo(col, p, n, fg, fp)`, `drawn_light(ndl, att, p, n, fg, fp)`, `drawn_pop(f)`, paper grain, triplanar hatching with level of detail, coloured-pencil cover. All in world metres, anchored to surfaces (no swimming) |
| `shaders/drawn_surface.gdshader` | complete material for any mesh (library model, procedural prop): `albedo`, `albedo_tex`, vertex colour; instance uniforms `drawn_base`, `drawn_hinge` (pop-up); `emission` lights at FUNCTION |
| `shaders/drawn_outline.gdshader` | full-screen camera quad: graphite contours from depth (silhouettes) + normals (creases), hand wobble, pressure, distance fade, softer on a mask (e.g. the cast). Blends ink; does not read the screen texture, so it composes over any post quad |
| `shaders/drawn_sky.gdshader` | equirect HDRI sky (e.g. Poly Haven `_puresky`, CC0) drawn in coloured pencil: saturated sky gets pigment strokes anchored to the sky (no swimming on pans), white clouds stay paper, grey undersides get a light hatch; radiance from the plain HDRI; `u_yaw`, `u_complete` |
| `completion.gd` | `PlaythruDrawnCompletion`: registers the globals, holds the events, uploads them each frame; `value_at(p, t)` is the CPU copy (Vector2 f, g) |
| `footsteps.gd` | `PlaythruDrawnFootsteps`: dance COLOURS the world. On-beat foot plants (from characters' contact windows + clip hips path, worked out up front, so stills / render parts agree) become `g` fronts; optional one print per dancer per beat while planted (`beat_prints`), per-character start (`char_from`) |
| `props_cypress.gd` | `PlaythruCypress.mesh(height, seed)`: a smooth stylised cypress (lumpy flame lathe + trunk) to replace voxel trees; procedural, no credit |

## Two completion channels and five looks
Every point has **f** (fixture: graphite structure) and **g** (function: colour and life), each 0..1:

| look | f | g | what the shaders do |
|--|--|--|--|
| BLANK | 0 | 0 | paper; with a pop-up hinge the piece lies flat on the page; faint guide lines (`u_blank_k`) |
| SKETCH | 0.5 | 0 | standing, paper-white, flat tone, loose construction strokes re-drawn at 8 fps (`u_sketch_fps`, `u_sketch_jit`) |
| FIXTURE | 1 | 0 | one steady clean line, graphite hatching where the light falls off (1-3 layers by darkness) |
| FUNCTION | 1 | 0.5 | coloured-pencil strokes of the material's own colour, paper showing through; emission gated on (lamps work) |
| LIVE | 1 | 1 | near-full pigment and fuller light response, hatching softened |

f = 0 with g > 0 (colour without structure) also renders: floating colour skins.
The outline pass reads f per pixel from the roughness buffer (`drawn_rough_code(f)` = 0.03 + 0.18 f; other materials keep
roughness >= 0.235 and get the clean line).

## Events (fronts)
`C.add({t0, pos, radius, speed, target, chan: "f"|"g"|"erase", tint: Color, spring: bool})`: a front leaves `pos` at `t0` at
`speed` m/s out to `radius`; where it has passed, the channel becomes max(itself, target) (erase: f = min(f, target)). The
front's edge is broken by noise over `drawn_band` m, and for `drawn_tint_life` s a band just behind it glows in `tint` (the
hero's colour), so the viewer sees the change leave a body. `spring` gives pop-ups a ~6% overshoot settling in ~6 frames.
A state that must hold from the start ("SKETCH within 20 m") is an event with t0 far in the past. Up to 256 live events.
Per node (instance uniforms on drawn materials): `drawn_base` (f, g floor: single-object events like draw / ship),
`drawn_cap` (f, g ceiling: hold a piece BLANK until its event), `drawn_hinge` (world y of the pop-up plane; < -1e5 = off).

## Use
```gdscript
const Completion = preload("res://addons/playthru/drawn/completion.gd")
var C := Completion.new()
func _ready():
    C.register()                           # BEFORE any drawn shader compiles (adds g_drawn_ev / _n / _t / _base_f / _base_g)
    C.add({"t0": 12.5, "pos": $Amp.global_position, "radius": 14.0, "speed": 17.0, "target": 1.0, "chan": "f", "tint": Color(0.15, 0.75, 1)})
    var m := ShaderMaterial.new(); m.shader = load("res://addons/playthru/drawn/shaders/drawn_surface.gdshader")
    m.set_shader_parameter("albedo", Vector3(0.05, 0.13, 0.05))
    m.set_shader_parameter("drawn_paper_tex", load("res://paper_grain.png"))   # grey grain (e.g. ambientCG Paper001 displacement, CC0)
    $Tree.material_override = m
func _process(_dt):
    C.update(look_time)                    # the render clock
```
Outline: a `QuadMesh` (size 1) child of the camera with `drawn_outline.gdshader` (`u_time` = clock), `extra_cull_margin`
large, `render_priority` above any other full-screen quad. Sky: `Sky.sky_material` = `drawn_sky.gdshader`, `u_hdri` = equirect.

To draw an EXISTING shader without forking it: include `drawn.gdshaderinc`; in fragment() compute
`fg = drawn_fg(p, base, tint)`, `ALBEDO = drawn_albedo(col, p, n, fg, fp)`, `ROUGHNESS = drawn_rough_code(fg.x)`, write the
varyings, and add `void light(){ DIFFUSE_LIGHT += LIGHT_COLOR / PI * drawn_light(dot(NORMAL, LIGHT), ATTENUATION, p, n, fg, fp); }`.
One way to apply it to an existing world: text-patch the world shader include at fixed anchors at runtime, from a small project-side script.

## Notes
- Godot features used (probed on 4.7.2 Forward+): fragment -> light varyings, instance uniforms, a runtime-registered global
  `sampler2D`, `hint_normal_roughness_texture` in a blended quad.
- Defining `light()` replaces Godot's diffuse and specular for that material (paper is matte; no specular is written).
- Hatching level of detail keeps strokes at least `drawn_hatch_px` apart on screen; coarser levels cross-fade in.
- Licences: everything here is original code (MIT, as the addon). Suggested CC0 inputs: Poly Haven HDRIs, ambientCG Paper001.
