# playthru look: `PlaythruLook` post stack + presets

A reusable "look" for Godot 4.7 (Forward+) music-video scenes: one node wraps any 3D content and renders it through a
ported post stack whose numbers all live in a preset file. Ships the matched **`voxel_v1`** look (warm sunset voxel world)
and a minimal **`clean_v1`** example to show that a look is just data.

Provenance: extracted from a first production, where the stack was matched in Godot against a three.js reference render
(blind A/B; world-only dE2000 ~2.3-2.6, SSIM ~0.88-0.92 at 960x540; the noise floor between two reference renders was ~1.0-1.3).
The world and cast of that production are not part of this addon.

## What the node does
```
PASS_n { ... PASS_0 "final" { MASK ; ACCUM { accum ; BLOOMCOMP { BV4 { BH4 { ... BH0 { BHP { SV3D { your content }}}}}}}}}
```
1. **SV3D**: HDR SubViewport (MSAA from the preset) with your content, Godot lighting and shadows. A full-screen quad parented
   to your camera runs `shaders/post3d.gdshader` on the opaque HDR buffer + depth: depth of field (32-tap gather) -> GTAO
   (three.js GTAOShader port, normals from depth) -> height fog / aerial perspective with sun in-scatter -> god rays.
2. **Bloom**: port of three.js UnrealBloomPass: luminosity high-pass, 5 half-res mips of separable gaussian blur (kernel 3..11),
   composite `strength * sum(mix(f, 1.2 - f, radius) * mip)`.
3. **ACCUM**: sub-frame accumulation motion blur. Each Godot frame is one sub-frame; ACCUM adds `(hdr + bloom) / N` and is
   cleared at sub-frame 0. N = `mblur_samples`, sub-frames spread over `shutter` of the frame interval.
4. **Screen passes** (configurable list, default one pass `final`, `shaders/final.gdshader`): ACES (fitted) or flat tone map,
   sRGB, saturation / contrast, split-tone grade, **colour script** (desaturate + tint the world, keep masked things and bright /
   saturated highlights), lift, vignette, grain, optional premultiplied overlay plate.
5. **MASK**: a second camera (same World3D) that only sees mask duplicates: geometry in group `playthru_cs_exempt` (or under a
   node in it) draws white (keeps its colour, e.g. the cast); everything else draws black (occluder). Built only if `mask.enabled`.

Viewports are nested so every consumer is an ancestor of what it reads: Godot draws child viewports first, so there is no
one-frame lag. Screen passes and the mask draw only on the last sub-frame, so `get_output_texture()` always holds a
complete frame. The Environment is forced to linear tonemap, glow off, SSAO off (the stack does these).

The look clock: `t = start_time + (frame + sub * shutter / N) / fps`. Before each Godot frame the node emits
`sub_frame(t, frame, sub)` and calls `set_look_time(t)` on every node in group `playthru_timed`: drive your animation from
that time, not from `delta`. `frame_completed(frame, texture)` fires once a frame is fully accumulated. For offline renders run
Godot at `--fixed-fps fps*N` (e.g. `--fixed-fps 240` for 30 fps x 8) and grab every N-th frame (or read the texture on
`frame_completed`); the render helpers in `godot/` own file output.

## Use
```gdscript
# scene: a Node with playthru_look.gd; your camera, lights and meshes as its children (moved into the 3D viewport at _ready)
var look: PlaythruLook = $Look              # preset_path "" = presets/voxel_v1.json; or set look.preset (a PlaythruLookPreset)
look.mark_exempt($Look/Cast)                 # cast keeps its own colour under the colour script
look.apply_sky($Look/Sea.material_override)  # sea / custom shaders that include sky_common get sun dir, colours, time
look.sub_frame.connect(func(t, f, s): $Anim.seek(t, true))
look.set_param("post3d", "dof_focus", 180.0) # animate any preset value per shot
look.set_param("final", "cs_sat", 0.5)
```
Exports: `preset_path`, `preset`, `content` (PackedScene instanced inside instead of moving children), `camera_path`,
`sun_path`, `fill_path` (paths from the look node; defaults: first Camera3D; sun = first DirectionalLight3D in group
`playthru_sun`, else the first casting shadows), `apply_lights`, `show_output`, `start_time`, `auto_advance` (off: call `step()`).
API: `load_preset(path)` (static), `get_output_texture()`, `get_3d_viewport()`, `get_content_root()`, `set_param(target, key, value)`
(target `post3d` / `bloom` / `bloom_hp` / `accum` / `sky` / a pass name), `apply_sky(mat)`, `refresh_mask(root)`,
`mark_exempt(node, exempt)`, `set_overlay(tex)`, `sub_time(frame, sub)`, `step()`.

Types are global through `class_name` (`PlaythruLook`, `PlaythruLookPreset`) once Godot has scanned the project (editor or
`--import`). Inside the addon everything is `preload`ed relative to the script, so it also works without that cache and from
any install folder (shaders are found next to the script; shader `#include`s are relative).

### Materials (optional, generic)
- `shaders/voxel_world.gdshader` (lit), `voxel_world_unlit.gdshader`, `voxel_world_unlit_cutout.gdshader`, `voxel_cast.gdshader` (+ self-lit fill and warm rim for
  characters), all from `voxel_world.gdshaderinc`: MeshStandard-style colour x map (uv transform, linear or nearest), vertex
  colour, MultiMesh instance colour (`INSTANCE_CUSTOM.rgb`), triplanar detail texture (alpha -> bump + roughness variation).
  Set `unit_scale` on the material to the preset's for reference-unit triplanar scales. Reference cast values: `u_rough` 0.75,
  `cast_fill` 0.42, `cast_rim` 0.55, `cast_rim_color` (1, 0.72, 0.42).
- `shaders/post3d_diorama.gdshader`: a drop-in `post3d_shader` (same uniform names as post3d) for a "diorama" look: tilt-shift DOF
  (64 taps; `dof_tilt` / `dof_tilt_y` screen band, `dof_protect_l` keeps HDR emissives sharp) and a grade + volume stage
  (`grade_on`): `warm` re-tint of low-saturation surfaces, a two-colour grade (`pair_a` / `pair_b` linear, `pair_amt`, accents above
  `pair_protect_sat` and emissives above `pair_protect_l` kept; bind the look's mask texture to `pair_mask`, b = leave as painted),
  `split` key / fill tone, a 40-step height fog (`fog_*`, ambient from the sky + forward-scattered sun; optional shaft shadow
  texture + matrix) and anamorphic `streak`s. All new values default to off. Not covered by the smoke test yet.
- `shaders/sea.gdshader`: procedural open sea (waves + ripples, fresnel to the sky, sun glint). Call `look.apply_sky(mat)`.
- `shaders/sky.gdshader`: the procedural sunset sky used by the built Environment (sky_common.gdshaderinc: gradient
  horizon / mid / zenith split toward the sun side, sun glow + disc, fbm clouds); radiance pass = sky x `env_intensity` + a
  two-tone hemisphere term. No global shader uniforms anywhere: nothing to add to `project.godot`.

## Preset fields (`presets/*.json`, or a `.tres` of `PlaythruLookPreset`)
| field | meaning |
|---|---|
| `name`, `description` | id + one line |
| `resolution` [w, h] | output size; [0, 0] = window size |
| `msaa_3d` | 0 / 2 / 4 / 8 |
| `unit_scale` | preset units per Godot unit (metre); every distance below is in preset units |
| `mblur_samples`, `shutter`, `fps` | motion blur sub-frames, shutter fraction, output fps of the look clock |
| `noise_period` | AO noise seed cycles over this many Godot frames |
| `post3d_shader` | "" = built-in `post3d`; else res:// path (must keep the uniform names it is given) |
| `post3d` | `dof` (CoC gain, 0 = off), `dof_focus`, `dof_max_px`; `ao` (0 = off), `ao_radius`, `ao_distance_exp`, `ao_thickness`, `ao_scale`, `ao_falloff`; `atmos` (0 = off), `atmos_dist_offset`, `atmos_density`, `atmos_height_falloff`, `atmos_base_y`; `rays` (0 = off), `rays_tint`, `rays_decay` |
| `bloom` | `enabled`, `threshold`, `smooth_width`, `strength`, `radius`, `kernel_radii` [5] |
| `passes` | list, innermost first: `{name, shader ("final" or a res:// canvas_item shader reading u_src, u_mask, u_res, u_time), hdr, params}` |
| `sky` | `sky_*` colours / clouds / sun disc, `env_intensity`, `env_ground`, `env_sun_lobe`, `hemi_sky`, `hemi_ground`, `hemi_intensity` |
| `environment` | used only if the content has no WorldEnvironment: `sky` ("playthru" / "none"), `background_color`, `ambient_energy`, `radiance_size` |
| `mask` | `enabled`, `layer` (1-20, the mask duplicates' render layer, removed from your camera's cull mask), `group`, `occluders` |
| `lights` | `sun` / `fill`: `color_linear` [rgb], `intensity_ref`, `shadow` {`enabled`, `splits` 1/2/4, `blur`, `bias`, `normal_bias`, `blend_splits`, `max_distance` (preset units, 0 = keep)} |
| `render` | `directional_shadow_size`, `soft_shadow_filter_quality` (0-5), applied through RenderingServer at startup |

`final` pass params: `tone`, `exposure` (0.6 = neutral), `flat_gain`, `saturation`, `contrast`, `grade`, `grade_high`,
`grade_low`, `cs_on`, `cs_sat`, `cs_tint_amt`, `cs_tint`, `cs_keep_amt`, `cs_prot_l`, `cs_prot_sat`, `lift`, `lift_color`,
`vignette`, `grain`, `overlay_on` (+ texture `u_overlay` via `set_overlay`).

### How voxel_v1 maps to the reference
| preset | reference (three.js) | note |
|---|---|---|
| `unit_scale` 44.375 | reference world units per metre | lets every distance below stay the reference number |
| `post3d.ao` 0.8 | GTAOPass blendIntensity 1 | x 0.8 to match its Poisson denoise (2 rotations x 18 samples + 8 sub-frames here) |
| `ao_radius` 7, `ao_distance_exp` 1.6, `ao_thickness` 4, `ao_scale` 1.25 | GTAO radius / distanceExponent / thickness / scale | |
| `atmos` 0.5, `atmos_dist_offset` 650, density 0.00035, height fall 0.004, base -200 | the reference's height-fog pass | in-scatter = sky colour toward the horizon + sun lobes |
| `rays` 0.35 | screen-space god rays, 72 steps, decay 0.975 | |
| `dof` 0.15, `dof_focus` | DOF pass (CoC from view depth) | focus is per shot: animate it |
| `bloom` 0.35 / th 1.2 / r 0.6 | UnrealBloomPass strength / threshold / radius | Godot glow could not match; ported |
| `mblur_samples` 8, `shutter` 0.33 | reference renderer's 8 sub-frames x 0.33 shutter | |
| `final`: tone 1, exposure 0.6, sat 1.12, contrast 1.13, grade 1, vignette 0.38, grain 0.016 | reference final pass (ACES fitted) | grain seeded with GL-style frag coords + frame time |
| `cs_*`: sat 0.3, tint (1.094, 0.990, 0.825) x 0.75, protect L 2 / sat 0.8 | reference colour script | the mask = cast exempt |
| `sky.env_intensity` 0.55, `hemi_*` 0.3 | environment map intensity, HemisphereLight | Godot ignores ambient energy for the sky part: applied in the sky's radiance pass |
| `lights.sun` I 3.6, `fill` I 0.95 | DirectionalLight intensities | Godot energy = I / PI, colour = linear_to_srgb(reference colour) |
| `render` 8192 / quality 3, sun 4 splits, blur 1, bias 0.03, normal bias 1 | PCFSoft 4096 shadow | |

## Smoke test
`godot/tests/look_smoke/` (synthetic boxes, a capsule "cast" in the exempt group, a sea plane, sun, camera; the addon is reached
through the symlink `addons -> ../../addons`). From the repo root, with `GODOT` = your Godot 4.7 binary:
```
$GODOT --headless --path godot/tests/look_smoke --quit-after 10                         # parse + build (dummy renderer)
$GODOT --headless --path godot/tests/look_smoke --quit-after 10 -- --preset res://addons/playthru/look/presets/clean_v1.json
DISPLAY=:1 $GODOT --path godot/tests/look_smoke --resolution 320x180 --quit-after 30 -- --frames 1 --resolution 320x180 \
  [--save /tmp/x.png] [--param post3d.ao=0]                                              # GPU: compiles every shader
```
Expect `[smoke] OK` and no `ERROR` / `SCRIPT ERROR` / `Parse Error` / shader errors in the log.

## Known limits / residuals
- GTAO shows dark speckles on small curved surfaces in a single static frame (seen on the smoke-test capsule; gone with
  `post3d.ao=0`). It averages down with motion-blur sub-frames; the original match also listed "AO noise" as a residual. Phase 2.
- Mask duplicates use a static unshaded shader: meshes whose own shader moves vertices (wind, shatter) mask at the rest pose;
  CSG and particles are not masked. Run `refresh_mask()` after adding content at runtime.
- Transparency: the post quad (render_priority -128) draws first among transparents, so blended content (glows, fades) composites
  over it, unpost-processed. Alpha-tested content must use `voxel_world_unlit_cutout.gdshader` (opaque pass + alpha scissor);
  as a blended material the post quad would paint it out (found in the turn-join test, 2026-11).
- `voxel_world_unlit.gdshader` was not GPU-compiled by the smoke test (no unlit mesh in it).
- TODO: 2D / pixel looks are a future pluggable look (a preset + its own passes); nothing 2D is built here.

## Left out on purpose (project-specific; Phase 2 rebuilds the world natively in Godot)
The original look test also replayed the reference engine's exported world. Not ported, because it is tied to that export or
to one production's scenes (the exporter stays only as a reference oracle):
- world loader from the engine export (binary mesh arrays, MultiMesh buffers, texture index), per-object track replay
  (visibility / matrix / material timelines), texture-swap timelines, burst particle replay, light track replay,
  sun shadow "box" trick (shadow max distance = camera-to-target + 700 reference units, per frame);
- the act-specific paint / plaster world shader (paint reveal spheres, capsule, height wipe, accent desaturation, flat shading
  globals), drawn-strip saturation per causeway chunk, glyph-grow instances, the column cull (up to 64 cylinders discarding
  fragments), the shattering void wall shader, flying props, the 2D HUD overlay plates (generic `set_overlay` kept);
- the bake-off cast scripts and cast physics clock parent, per-frame debug modes (nopost / noao / sun0 / fill0 / amb0: use
  `set_param` to zero things), fill light placement rig (from camera + 200 units up).
