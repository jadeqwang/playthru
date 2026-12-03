# godot/ : the playthru Godot 4 addon

Godot 4.7 addon for video-game-style music videos: runtime-loaded rigged glTF characters playing song-timed clips, carried
instruments (guitar strap / grips / chords as data), shot cameras, a song-time clock, a deterministic shot runner for
Movie Maker, and a **bakeoff-pose-v1** pose dumper that feeds `qa/`. Everything per project is data (JSON); no toolkit edits
for a new video (Principle 2).

```
godot/
  addons/playthru/
    plugin.cfg, plugin.gd       minimal EditorPlugin (the nodes work without enabling it: global class_name scripts)
    core/                       PlaythruJson, PlaythruCli, PlaythruGltf, PlaythruSkinning, PlaythruMusicClock
    character/                  PlaythruCharacter
    instrument/                 PlaythruInstrument, PlaythruFretHold, PlaythruStrapSurface
    camera/                     PlaythruShotCamera
    dump/                       PlaythruPoseDumper
    runner/                     PlaythruRunner + runner.tscn (main scene for a project)
    legacy/                     lifted code kept for parity, to be replaced in Phase 2 (list below)
    examples/                   synthetic example configs (neutral ids, generic real-world guitar dimensions)
    look/                       look presets (environment, materials, post): documented in look/README.md (separate owner)
  tools/                        render.sh, dump_qa.sh, stills.sh (+ _common.sh)
  tests/addon_smoke/            headless smoke test (synthetic skeleton + mesh built in code)
```

Conventions (repo-wide): metres, +Y up, right-handed, times in **song seconds**; Mixamo joint names without prefix, optional
`Spring_*` chains; character faces +Z in its own file. Paths inside a config are relative to that config file (absolute,
`res://`, `user://` also work). Paths on the runner command line are relative to the working directory.

## Quick start
1. In your Godot project: `addons/playthru` = a copy or symlink of this addon; main scene
   `res://addons/playthru/runner/runner.tscn` (see `examples/project.godot.example`: Jolt, 120 physics ticks).
2. Write the data: a run config, one config per character, instrument configs, a shot list, presets (examples/ has one of each).
3. Run:
```
godot --path P -- --run run.json --cam wide                              # interactive preview
godot --path P --write-movie out/f.png --fixed-fps 30 -- --run run.json --cam wide --from 10 --to 15
godot --headless --path P --fixed-fps 120 -- --run run.json --fps 120 --dump out/pose.json --surf_every 4
godot/tools/render.sh --path P --out out/v1 --run P/run.json --cams "wide close" --from 10 --to 15 --audio <song file> --dump
godot/tools/dump_qa.sh --path P --out out/v1/qa --run P/run.json --from 10 --to 14.9 --project <playthru project dir>
godot/tools/stills.sh --path P --out out/stills --run P/run.json --times 11,12.5 --cams "wide fret"
```
Godot binary: `$PLAYTHRU_GODOT`, else `godot` on PATH. QA python (numpy + scipy): `$PLAYTHRU_PYTHON`, else `python3`.

## Nodes (all `class_name`, global without enabling the plugin)
| node | what it covers | built-ins used / homebrew |
|---|---|---|
| `PlaythruCharacter` (Node3D) | runtime glTF load; AnimationTree (MANUAL, TimeSeek) with optional in-place walk loop -> cross-fade -> song clip; root placement (rigid yaw + translation fit to a hips path, or fixed); eased formation offset; ballistic flights (CharacterBody3D under 9.81 drives the hips height, hand-back over 0.12 s); TwoBoneIK3D feet (ground clamp, planted lock in contact windows, pole from the animated knee); SpringBoneSimulator3D on every `Spring_*` chain; instrument + extra layers; bone / torso-frame helpers | AnimationTree, TwoBoneIK3D, SpringBoneSimulator3D, CharacterBody3D (Jolt) / root fit + flight hand-over are small custom maths |
| `PlaythruInstrument` (Node3D) | instrument on the torso (placement solved once against CPU-skinned torso vertices, lag spring); analytic palm-target arm IK with elbow poles + forearm clearance push + wrist limiter; finger curls from a chord library, chord change every N beats; strum flick from the character's strum table; strap ribbon; free-hand windows (the clip's own arm plays, blended); hand overrides; QA description for the dumper | homebrew (Phase 2: TwoBoneIK3D palm targets) |
| `PlaythruFretHold` | one static chord hand held rigidly on the neck (pose solved offline, json) + QA sample points | uses the instrument's IK |
| `PlaythruStrapSurface` | strap lying on the skinned body surface (skin bake + TriangleMesh casts + SDF push-out); also the signed gap of any strap for QA. **Needs a renderer** (no skins under `--headless`; the instrument falls back to the ribbon) | MeshInstance3D.bake_mesh_from_current_skeleton_pose, TriangleMesh / homebrew path (Phase 2: Jolt soft body) |
| `PlaythruShotCamera` (Camera3D) | shot list cameras: keyed `track` (inline or from any json file), `follow` (bone close-up), `follow_head`, `follow_instrument` (fretting-hand close-up); CLI shorthands | - |
| `PlaythruMusicClock` (Node) | song time `t = from - preroll + frame / fps`, one step per `_process` (deterministic, Movie Maker safe); beat grid (period + offset) or explicit beat list; `beat_at`, `beat_time` | - |
| `PlaythruPoseDumper` (RefCounted) | bakeoff-pose-v1 writer, generic: `add_character(id, skeleton, opts)`, `add_prop(id, node, opts)`, `add_camera(id, cam)`, `sample(t)`, `finish(path)`. Joint world positions, CPU-skinned surface samples (seeded fixed subset, >= 150 per hand, sRGB albedo), hand joints, extra series (e.g. fret points), prop points + frame points + static fields + strap rows, cameras. Records post-IK from `skeleton_updated` | Skeleton3D signal |
| `PlaythruRunner` (Node3D) | builds clock + set scene + characters + camera + dumper from a run config and the CLI; frame loop, `--shots` stills, dump + quit; `make_dumper(characters)` usable on its own | - |
| `PlaythruCli`, `PlaythruJson`, `PlaythruGltf`, `PlaythruSkinning` | user-arg parsing (`--k v`, `--k=v`, bare `--flag`); json load / resolve / deep merge / `options`; runtime glTF scene / first animation / node extras; CPU LBS sample points | GLTFDocument |

Inside the addon, scripts reference each other with relative `preload`s, so they work before the global class cache exists;
user code can use the class names (run `godot --headless --path P --import` once on a fresh checkout to register them).

## Command line (runner)
`--run FILE` (default `res://run.json`), `--cam NAME` (shot name or `close:<id>[:view[:dist]]`, `head:...`, `fret:...`),
`--from T --to T --fps N --preroll S` (override `clock`), `--dump FILE [--surf_every N] [--dump_sync signal|direct] [--config LABEL]`,
`--shots t1,t2 --shot_dir DIR` (stills, quits after the last), and any **option flag** `--<flag> <value>`: every config
(run, character, instrument) may carry `"options": {flag: {value: {overrides}}}`; a matching flag deep-merges that block into
the config (dictionaries merge, everything else is replaced). This is how project variants (a different walk clip, a held
chord, a surface strap) are switched without code. Presets name flag sets.

## Config formats
### run (`playthru-run-v1`)
`clock` {from, to, fps, preroll, beats: {period_s, offset_s} | {times: [...]} | [...]}, `characters` [config paths],
`shots` (shot list path), `default_shot`, `set_scene` (optional PackedScene: the project's world / look), `ground_y`, `cuts` [t],
`dump` {config, surf_every}, `options`.

### character (`playthru-character-v1`)
| field | meaning (default) |
|---|---|
| `id` | character id in dumps / shots (neutral ids in examples: `char_a`) |
| `model` | rigged glb (mesh + skin) |
| `height_m` | standing crown height written to the dump (0 = let QA estimate) |
| `timemap` | optional json: `tA`, `contacts` {left/right: [[t0, t1, ...]]}, `strum` {z[], t0, rate}, `beats_used` [{song}], `marks`, ... |
| `clips` | `song` (song-time clip glb), `song_t0` (song time of its frame 0), `take` (optional take-time clip for the pre-start in-place loop), `loop_window` [a, b] take seconds, `fade_s` (0.3); or `segments` [{`id`, `song`, `song_t0`, `from`, `blend_s`}]: several clips joined in time, segment i takes over from `from` with a `blend_s` smoothstep cross-fade (one stretch's motion source can be swapped without rebaking the others; `segment_at(t)`) |
| `start_t` | song time the clip takes over (`"timemap:tA"` if the timemap has it, else `song_t0`) |
| `present_from` | hidden before this time (always visible) |
| `active_range` | [from, to] song seconds used for solves / fits (default present_from .. clip end) |
| `placement` | `{"mode": "fit_path", "path": [[t, x, z]...] or "path_file" + "path_key", "fit_from", "fit_to"}` / `{"mode": "fixed", "position": [x, z], "yaw_deg"}` / `none` |
| `offset` | `{"vector": [x, y, z], "ease": [t_full_until, t_zero_at]}` formation offset, eased out |
| `feet_ik` | `{"enabled": true, "lock_height_m": 0.03, "blend": false}`; `blend: true` = no-step foot lock: engage eases the height (`engage_s` 0.08), release eases the lock offset out (`release_speed_mps` 1.2 within `release_s` [0.12, 0.35] and the time to the next contact), lock at the clip's planted ankle height (median contact-window low; released `lift_m` 0.01 above it), soft leg reach (`soft_reach` [0.95, 0.995] of leg length), knee pole biased to the pelvis forward (`pole_bias_m` 0.03), planted lock follows a clip that carries the foot away (`drift_m` [0.06, 0.12]: offset passes to 6 cm, soft-capped at 12), released foot clears the ground by up to `release_lift_m` (0) over the release blend; `ref_range` [t0, t1] limits the song range the rest / planted ankle references are measured over (default the clip range; end "end_before:<segment id>" = the clip end of the segment before it); `ref_ranges` [[t0, t1] | {"from", "rest", "planted"}, ...] = one reference set per range (each measured like `ref_range`; later entries count only their own contact windows; or given values), the feet use the set of the last range starting at or before t (appended segments move neither earlier feet nor theirs); `print_refs` logs the measured values |
| `contacts` | inline contact windows (else from the timemap) |
| `springs` | `{"enabled", "prefix": "Spring_", "stiffness": 1.2, "drag": 0.4, "gravity": 0.3, "radius": 0.02, "end_length": 0.08, "overrides": [{"contains": "Hem", "stiffness": 2.0}], "colliders": [{"bone": "Spine2", "radius": 0.1, "height": 0.3, "offset": [0, 0.07, 0], "rotation_deg": [0, 0, 0]}], "collide_chains": ["HairBack"]}`; colliders = SpringBoneCollisionCapsule3D on bones that the chains named in `collide_chains` (default all) cannot enter (long hair vs the back) |
| `layers` entry `{"type": "hand_prop", ...}` | hand-held props (addons/playthru/prop/hand_prop.gd): a glb node per prop rides its hand's grip frame; grip position fitted into the hollow of a fist template and fingers closed to contact on the skinned mesh; per-window grip spec (`cap_side`, `tilt_deg`, `roll_deg`, `depth`); optional `lead` windows turn the forearm so the far end leads fast strokes; `qa_frame()` reports penetration, contact, wrap, wrist angles, tip lead. Full field list in the file header. Put it after layers that move the hands |
| `flights` | `[{"takeoff": t, "landing": t}]` ballistic flights (planned hang time -> takeoff velocity; landing from physics) ; `flight_lane` [x, y, z] where the physics body lives |
| `hidden_meshes`, `surface_exclude` | mesh name prefixes hidden at load / skipped by surface sampling |
| `hidden` | [[t0, t1], ...] song-time windows the character is not shown (still posed) |
| `offsets` | [{`vector` [x, y, z] world m, `window` [t0, t1], `blend_s`}]: placement nudges eased in / out (e.g. clearance between retargeted bodies bigger than the source's) |
| timemap `ground_track` | {`t0`, `rate`, `L`, `R`}: ground (sole level, world m) under each foot per sample, added to `ground_y` in the feet IK (decks, slopes, steps); written by the motion pipeline (skel2take ground -> take ground_track) |
| `layers` | [{`type`: `reach` \| `worn_prop` \| `hand_prop`, ...}] run after the instrument, in order (fields at the top of character/reach.gd, character/worn_prop.gd, prop/hand_prop.gd); a layer with `pre_pose(t)` also runs before the instrument (reach `lean_deg`) |
| `anchors` | {name: {`bone`, `offset`} \| {`palm`: "Right"} \| {`instrument_point`} \| {`layer`: "worn_prop"}}: Node3D children `anchors/<name>` set at the end of every `pose_at` (`anchor(name)`); defaults `hand_r` / `hand_l` (palm frame: x fingers, y out of the palm), `head`, `strum` |
| `instrument` | `{"config": "<instrument json>", ...overrides}` merged over the instrument config (per-character placement etc.) |
| `legacy_prop_throw` | see legacy below |
| `hips_bone` | ("Hips") |
| `options` | flag -> value -> overrides |

Any numeric field may be written `"timemap:<key/path>"` to read it from the timemap (e.g. `"timemap:marks/takeoff"`).

### instrument (`playthru-instrument-v1`)
Frame: +X toward the headstock, +Y bass side, +Z top (strings); origin body centre; metres.
`id`, `kind` ("guitar"), `model` (glb with named empties; optional: else a placeholder from `points` + `shape`), `points`
{name: [x, y, z]} (placeholder empties; QA names `grip_neck, grip_body, strum, strap_top, strap_bottom, body_bottom, body_top,
headstock_end`), `shape` {body {cx, a, b, z0, z1} (ellipse half axes, slab), neck {x0, x1, zc, r}, strum_zone {x0, x1, y},
strings_z, nut_x}, `placement` {cx, cy (torso frame, m; right = negative x), up, fw, tilt (deg), strum_x}, `grips`,
`grip_radius_m`, `capsules`, `qa_points`, `fretting_hand`/`strumming_hand` ("LeftHand"/"RightHand"; right-handed players only
for now), `chords` [{dx (m along the neck from grip_neck), curl [[I], [M], [R], [P]] x 3 joints deg, thumb [flex, opposition]}],
`chord_change_every_beats` (2), `chord_slide_s` (0.1), `strum_amplitude_m` (0.03), `pick_curl`, `pick_thumb`, `sway` {hz 3,
max_m 0.02}, `solve_range` [t0, t1], `solve_poses` (14), `place_solve_times` [t...] (extra times for the playing placement only), `default_clearance_m`, `strap` {mode ribbon|surface|none, width_m,
color, qa_gaps, surface {PlaythruStrapSurface vars}}, `free_hands` [{hand, window [a, b], blend_s}], `fret_hold` {pose, apply},
`carry` [{mode "slung", window [a, b], blend_s, x_dir, z_dir (torso frame: x left, y up, z fwd), pos [x, y], clearance_m}] (carried, not played: hands = the clip, instrument pushed clear of the skinned torso), `legacy_layer` ("natural" -> legacy layer) + `natural` {...}, `options`.

### fret-hold pose
Solved offline on the skinned hand (instrument frame): `side`, `hand` {q [x, y, z, w], p [x, y, z]}, `elbow_pole`, `bones`
{finger bone: local quat}, `sample_pts` [{label, bones, off, w}], optional `chord`, `guitar`, `targets`, `thumb_style`, `cam_x`.

### shots (`playthru-shots-v1`)
`camera_fps`, `shots` {name: shot}; shot modes `track` {t, pos, quat_xyzw, fov_y_deg, near, far} or {file, key, fps_key},
`follow` {target, bone, view front|right|left|top, dist, fov}, `follow_head` {target, view front|q34|side|back|lside, dist, fov},
`follow_instrument` {target, view face|player|top|below|side, dist, fov}. Camera convention as bakeoff-pose-v1 (looks down -Z).

### presets (project data, `<godot project>/presets.json` or `--presets FILE`)
`{"default": name, "presets": {name: {"args": "<runner flags>", "needs_renderer": bool, "note": ""}}}`; `needs_renderer` makes
the tools run the dump windowed.

## Tools
`tools/render.sh` (Movie Maker per shot, preroll frames dropped, ffmpeg mux with `--audio` from song time `--from`, optional
`--dump`), `tools/dump_qa.sh` (120 Hz dump + `python3 qa/run.py <pose> --project <dir> [--from --to] --out <prefix>`),
`tools/stills.sh` (`--times` stills per shot). No song or project path is built in; everything comes from the arguments.
render / stills need a display and GPU; dump_qa runs headless unless the preset `needs_renderer`.

## Smoke test
```
PLAYTHRU_GODOT=<godot 4.7 binary> godot/tests/addon_smoke/run.sh [<dump path>]
```
`tests/addon_smoke/addons/playthru` is a **symlink** to `../../../addons/playthru` (git keeps it; on Windows enable symlinks
or copy the folder). The script imports once (registers class names), runs `--headless --fixed-fps 30 --quit-after 30`, and
fails on any `SCRIPT ERROR` / `Parse Error` / `ERROR:`, a missing `SMOKE OK`, or an invalid pose file. The test loads every
addon `.gd` outside `look/`, checks the class names, builds two procedural humanoids (Mixamo skeleton with fingers and Spring
chains, box skin, sine walk clips: `synthetic_humanoid.gd`) with placeholder instruments, a fret hold, both legacy layers,
a flight, a fitted path, options overrides, a keyed camera, then dumps 0-0.5 s in post-IK (signal) mode and validates the
bakeoff-pose-v1 file with Python. No assets.

## Not lifted (on purpose)
- The bake-off scene's set builder (a project's world geometry) and its environment / sun: project content; the world goes in
  the project's own scene (`set_scene`), the look in `look/`.
- The pixel post pass (`--look pixel`): out of scope (the 2D pixel parts stay rendered elsewhere). TODO: a future pluggable look.
- The one-off review page scripts (review/ covers pages).

## Legacy (godot/addons/playthru/legacy/) and what Phase 2 must do with it
| file | from | why legacy | Phase 2 |
|---|---|---|---|
| `natural_guitar_layer.gd` | the "natural" guitar layer (a port of an older engine module) | hand-written relaxed-arm cost search, tilt search, strap spring + thigh bump precomputed at 120 Hz, 8-slot strum pattern with jitter, fretting timeline with value noise. Former per-character constants and the beat grid are now the instrument `natural` block (`params`, `pattern`, `beat_period_s`, `beat_offset_s`, `sim_range`, `strap_spring`); parses and runs on the synthetic rig, behaviour parity only verified in the original project | replace with the generic instrument component on SkeletonModifier3D / TwoBoneIK3D palm targets + a strum driver from the beat map (MusicTimeline) + Jolt for strap / thigh contact; keep the measured parameters as instrument data; then delete |
| `prop_throw.gd` | a character's head-prop throw | hand path keyed in the shoulder frame (times now relative offsets in `legacy_prop_throw`), scripted quadratic flight to a tagged world point, runtime face split of the skinned prop into a rigid copy + hair swap via glTF extras | Jolt RigidBody3D prop with a physical throw and a catch, hand IK hand-off via TwoBoneIK3D targets, prop / hair variants as separate glTF nodes (cast/ pipeline) |
`legacy_prop_throw` fields: `bone` (Spring_Cap1), `hand` (Right), `window` [a, b], `release`, `tag`, `catch` (song s or
`timemap:` refs), `grab_offset_s`, `path_offsets_s` [6 offsets from window start], `reach_until_offset_s` (0.18),
`follow_after_offset_s` (0.27), `target` [x, y, z] world, `arc_height_m` (1.2), `return_arc_m` (0.8), `spins_out` (4),
`spins_back` (5), `hair_prefix`, `hair_node`, `dome_color`.

## Phase 2 list (replace homebrew with built-ins; see the plan's "Godot addon" phase)
1. Arm / hand IK in `PlaythruInstrument` (analytic) -> TwoBoneIK3D / SkeletonModifier3D chain with palm targets, elbow poles and a
   clearance modifier; wrist limits via BoneConstraint3D; left-handed players.
2. `natural_guitar_layer.gd` -> generic instrument component (see legacy table); strum driver from the beat map.
3. Straps: compare `PlaythruStrapSurface` and the ribbon against Jolt soft body / cloth; also jacket hems, loose pants.
4. `prop_throw.gd` -> Jolt rigid-body props + IK hand-off.
5. Root placement: root motion along a Path3D without skating (stride / time scaling) instead of the rigid fit.
6. Flights: CharacterBody3D flight + manual hips hand-over -> AnimationTree state machine with a physics-driven root.
7. `PlaythruMusicClock` -> MusicTimeline: song audio + beat / bar map driving AnimationPlayer tracks, cues, camera cuts.
8. `PlaythruShotCamera` -> dolly / orbit / handheld-noise rigs keyed from the shot list.
9. Render: sub-frame motion blur for Movie Maker, 540p review / 1080p master presets.
10. Dumper: optional npz sidecar for long dumps; read back GPU-skinned vertices instead of CPU LBS when available.
11. Runtime face splitting / hide lists (prop throw) -> mesh variants authored in cast/.
