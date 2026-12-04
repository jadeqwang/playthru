# qa/: automatic "uncanny motion" checks (engine-neutral)

Goal: nobody has to spot motion glitches by eye. Any engine (a three.js engine, Godot via `PlaythruPoseDumper`, ...) writes its
evaluated poses in **bakeoff-pose-v1** and `run.py` turns them into a PASS / WARN / FAIL report (markdown + JSON).

```
python3 qa/run.py <file.pose.json> [--project DIR] [--from T0 --to T1] [--out out/name]   # -> name.md + name.json
python3 qa/run.py --compare out/a.json out/b.json --out out/compare                       # side-by-side table
python3 qa/run.py --gate out/name.json      # exit 1 on any FAIL (sections in thresholds.json gate_ignore excluded)
python3 qa/tests/test_smoke.py              # self-test on synthetic data (no assets)
```
Needs Python >= 3.10, numpy, scipy. Checks of one 5 s, 3-character, 120 Hz dump with surface samples take ~10 s.

## Configuration: one calibrated thresholds file + project data
- `qa/thresholds.json`: EVERY threshold of every plugin, with what it was calibrated on (`_calibration`) and known calibration
  problems (`debt`). Pairs are `[WARN, FAIL]`.
- The project's `playthru.project.json`, section `qa` (see `playthru_qa/config.py` docstring and `templates/project/`):
  `thresholds` (overrides, same nesting), `plugins` (extra plugin files), `disable`, `mesh` (glb / anim clip path templates with
  `{id}`), `guitar.arm_checks_from_s`, `fret` (fretboard / chord / cast data files), `gait` (which characters walk ordinarily).
  Paths are relative to the project dir. No project values live in toolkit code.

## Plugins (`playthru_qa/plugins/`, API in `plugins/__init__.py`)
| key | result | what |
|---|---|---|
| core | per character a-f, `b_characters`, `b_props` | integrity, geometry / stray skin, self / pair / prop penetration, feet, pops, gravity, joint angles |
| guitar | `g_guitar` | fretting / strumming hand on the instrument, arm penetration, straight arm, torso contact, finger curl, strap rows (gap, penetration, flutter), arm ergonomics + mechanical-motion rows (`arm_posture.py`) |
| mesh | `h_mesh` | open holes / flipped / non-manifold edges on the character glb, strands after CPU skinning of a baked clip |
| gait | `i_gait` | walk vs real walks: cadence vs speed, knee at heel strike, swing knee, heel-first foot pitch, pelvis bob size + phase, double support, step CVs, crab angle, counter-rotation; INFO heel/toe-phase-aware foot drift. Advisory (in `gate_ignore`) |
| fret | `j_fret` | held chord: fingertips on strings, neck penetration, palm gap, thumb, wrist, rigidity |
A project adds its own check by listing a .py file in `qa.plugins` (same API). Every glitch a reviewer spots should become a
check (or a threshold) here once, calibrated on real reference.

Foot orientation on mocap TAKES (before anything is rendered): `tools/foot_orient.py TAKE.take.json[:t0:t1] ... [--char C.glb] [--profile planted|dance]` measures, on the source take and on the same take retargeted onto a character (motion/retarget.py, no Blender): foot SPLAY vs the pelvis heading, the outward SWING of a low foot within 1 s ("feet turn out like a butterfly stretch"), FLUTTER = repeated kinks of the foot frame within 0.34 s ("feet flutter like tissue paper"), and the foot vs bent-knee TWIST. Exit 1 on any FAIL; thresholds `foot_orient` in thresholds.json (library `playthru_qa/footorient.py`, self-test `tests/test_footorient.py`). Use it to reject takes before fitting them into a scene.

Tools (`qa/tools/`): `verdict_diff.py` (verdicts / values of two result JSONs), `arm_report.py` (arm posture table for players),
`fret_report.py` (before / after table), `feet_calib.py` + `footslide.py` (feet logic on real mocap clips, for calibration),
`python -m playthru_qa.gaitlib` (gait metrics on .npz clips).

## Known calibration debt (also in thresholds.json "debt")
- **Feet slide counts the heel-toe roll.** Core (c) integrates min(heel, toe) horizontal speed per contact; real walks score
  median 4.6-5.0 cm, worst 5.5-6.6 cm per contact (= WARN / FAIL) with the current 2 / 5 cm thresholds. Needed: a heel-phase /
  toe-phase aware pivot (as `tools/footslide.py` and the gait plugin's `phase_drift_cm` measure), then recalibrate on real walks.
- Gait knee at heel strike: retargeted real walks reach 18-21 deg vs real 2-16 (retarget flattens the foot at heel-down).
- Gait counter-rotation band is unverified for players carrying an instrument.

---------------------------------------------------------------------------------------------------------------------------------
## Format: bakeoff-pose-v1

One JSON file (optionally `.json.gz`). **Any array may be written inline** (nested lists, `null` = missing/NaN) **or** as
`{"$npz": "<key>"}`, a reference into a sidecar `.npz` named by the top-level field `"npz"` (path relative to the JSON).
A Godot dumper can simply write everything inline.

Conventions: metres, **+Y up**, right-handed (glTF / three.js / Godot), one shared world frame for everything in the file,
times in **song seconds** (the same clock as the music; 82.0 = 82 s into the song).

### top level
| field | type | meaning |
|---|---|---|
| `format` | `"bakeoff-pose-v1"` | required |
| `source` | string | engine / exporter description |
| `config` | string | label shown in reports (e.g. `godot_v1`) |
| `units`, `up`, `handedness`, `time` | `"m"`, `"+Y"`, `"right"`, `"song seconds"` | informative |
| `ground_y` | float | height of the (flat) ground the characters walk on; optional (else estimated from the lowest joints) |
| `cuts` | [float] | optional: times of camera / scene cuts where characters may teleport (also auto-detected: whole body > 0.5 m in one sample) |
| `characters` | {id: Character} | one entry per cast member (ids are the project's) |
| `props` | {id: Prop} | optional, e.g. `guitar_char_a` |
| `cameras` | {id: Camera} | optional (`show`, `trio`) |
| `npz` | string | optional sidecar file name |

### Character
| field | type | meaning |
|---|---|---|
| `joints` | [J] names | **Mixamo names without prefix** (list below) + optional `Spring_*` |
| `parents` | [J] name or null | parent joint of each joint (Hips: null) |
| `t` | [T] | sample times, strictly increasing, constant rate. **Use 120 Hz** (60 Hz minimum; at 30 Hz fast limbs/strums look like pops) |
| `pos` | [T][J][3] | joint WORLD positions (the joint/bone head). Whole row null = character absent at that sample |
| `height_m` | float | standing crown height (optional; else p90 of HeadTop_End over the clip) |
| `radii` | {bone: m} | optional capsule radius per bone (else estimated from surface points, else defaults = fraction of height) |
| `ground_y` | float | optional per-character override |
| `surface` | Surface | optional but **strongly recommended** (geometry checks need it) |
| `extra` | object | free |

**Joints.** Required: `Hips, Spine, Spine2, Neck, Head, {Left,Right}{Arm, ForeArm, Hand, UpLeg, Leg, Foot, ToeBase}`.
Recommended: `Spine1, HeadTop_End, {Left,Right}{Shoulder, HandMiddle1, Toe_End}` (missing ones are reported, checks fall back).
Optional extras: Mixamo finger bones, `Spring_*` chains (ignored by most checks).

**Bones / capsules.** Bone `X` = segment from joint X to its primary child (bone named by its head, as in glTF/Godot):
Hips->Spine, Spine->Spine1->Spine2->Neck->Head->HeadTop_End, Shoulder->Arm->ForeArm->Hand->HandMiddle1,
UpLeg->Leg->Foot->ToeBase->Toe_End. (No HandMiddle1: the hand capsule is 8 cm along the forearm direction.)

### Surface (per character; also used for props)
| field | type | meaning |
|---|---|---|
| `labels` | [P] | owning bone of each point (= bone with the largest skin weight; rigid parts: their bone). Props: any string |
| `colors` | [P][3] uint8 | **sRGB** display colour of the surface at the point (albedo; lighting/AO ok) |
| `t` | [S] | sample times (may be lower rate than the joints, 30 fps is fine) |
| `pos` | [S][P][3] | WORLD positions; null = point hidden/absent at that sample (e.g. mesh variant swapped out) |
| `groups` | [P] | optional mesh/part name per point |

Sampling: ~2-5k points per character, roughly uniform over the visible surface, >= 100 per hand. A Godot dumper should sample the **skinned** mesh (e.g. `MeshDataTool` / `ArrayMesh` vertices, skinned on the CPU with the
skeleton's global bone poses, or read back the deformed mesh), pick a fixed random vertex subset once, and keep the same subset
every frame.

### Prop
| field | type | meaning |
|---|---|---|
| `kind` | string | `guitar` |
| `owner` | character id or null | who carries it |
| `t` | [T] | sample times (same as the owner's joints recommended) |
| `visible` | [T] bool | optional |
| `points` | `{names: [K], pos: [T][K][3]}` | named world points. Guitar: `grip_neck, grip_body, strum, strap_top, strap_bottom` (the shared-spec empties) + `body_bottom, body_top, headstock_end` |
| `capsules` | [{name, a, b, radius}] | segments between named points (guitar: `neck` body_top->headstock_end, `body_core`) |
| `grips` | {hand joint: [point names]} | where that hand may touch/penetrate the prop: `{"LeftHand": ["grip_neck"], "RightHand": ["strum", "grip_body"]}` |
| `grip_radius_m` | float | default 0.12: hand within this distance of an allowed grip point = allowed contact |
| `surface` | Surface | surface samples of the prop (labels free) |

### Camera
`t [C]`, `pos [C][3]` (camera centre), `quat [C][4]` (x, y, z, w world rotation; the camera looks down its local **-Z** with +Y up,
like three.js / glTF / Godot Camera3D), `fov_y_deg [C]` (vertical), `aspect` (scalar or [C]), `near`, `far`.

---------------------------------------------------------------------------------------------------------------------------------
## Core checks (plugin `core`; thresholds `thresholds.json` "core" + detector parameters "params"; values are WARN / FAIL)

Capsule radii for penetration tests: `0.7 x radius`, radius capped at 1.25 x the anatomical default (loose clothing is not body).
Every check reports counts, worst value and its time; the markdown has a summary table + details, the JSON everything.

**(a) integrity + geometry**
- missing required joints -> FAIL; NaN in a required joint while the character is present -> FAIL.
- bone length change (max-min)/median over the clip: 3% / 8%.
- detached geometry: surface points whose median distance to their own (or an adjacent) bone axis exceeds radius + 0.10 m: 5 / 20 points.
- skin stretch: per-point variation of that distance over time: 0.04 / 0.08 m (rigid parts: 0; broken skin weights: large).
- **stray limbs** (baked hands/forearms): skin-coloured clusters (HSV skin band AND within 0.07 chroma of the character's own hand
  skin; cluster link 5 cm, >= 6 points) on torso bones (Hips, Spine*, Shoulder) and on carried props. Explained if: at the neckline
  (< 6 cm outside the Neck capsule), flush with the surrounding surface (protrusion p75 < 3 cm: bare midriff, V-neck), covered by a real
  arm in >= 80% of frames, or (props) > 25% of the prop / > 25 cm long (skin-toned wood trim). Unexplained cluster extent: 0.04 / 0.07 m.
  Limitation: a prop painted in exactly the owner's skin colour cannot be checked by colour.

**(b) interpenetration**
- self: forearm/hand vs own torso capsules, leg vs leg (thighs at the pelvis excluded): 0.03 / 0.06 m.
- character vs character: all bone capsules (60 Hz common grid) and surface points inside the other's core capsules
  (3rd deepest point per frame, so single stray points do not count): 0.02 / 0.05 m. Also reports min hips distance.
- props: hand/forearm through the prop away from its grips 0.015 / 0.03 m; prop through its owner's torso/thighs 0.04 / 0.08 m
  (a strapped guitar rests on the body); prop through another character 0.02 / 0.05 m.

**(c) feet** - sole height = lowest foot/toe surface point (else joints vs their planted height); contact = sole < 2.5 cm and pivot
speed < 0.5 m/s for >= 0.1 s (2 samples trimmed at each end); pivot speed = min(heel=Foot, toe=ToeBase) horizontal speed.
- slide per contact (integral of pivot speed): 2 / 5 cm; median planted speed over all contacts: 5 / 10 cm/s.
- hover (stationary foot, >= 0.15 s, sole above ground): 0.02 / 0.04 m; sink below ground: 0.02 / 0.04 m.

**(d) pops** - per joint and sample: the step into the sample must differ from BOTH neighbouring steps (a position discontinuity;
an impact/landing only changes velocity and is not a pop): `min(|d_k - d_k-1|, |d_k - d_k+1|)`.
- Hips: 2 / 4 cm + 30 m/s^2 x dt^2; other joints: 4 / 8 cm + 150 m/s^2 x dt^2. Events within 2 samples are merged.
- pelvis acceleration on the 30 fps grid: 50 / 100 m/s^2. Also reported: max pelvis step per sample / per 30 fps frame.

**(e) gravity** - airborne = both soles > 4 cm for >= 0.1 s; fit a parabola to the COM height (segment-mass model, de Leva weights)
over the tight window (both soles > 7 cm, >= 0.12 s): |g - 9.81| / 9.81: 15% / 35%. Pelvis g and apex rise also reported.

**(f) joint angles** (positions only, so rest-pose independent)
- elbow flexion (0 = straight): 150 / 165 deg. Elbow bent backward: the forearm's bend direction vs the anatomical neutral
  (torso forward carried by the minimal rotation from "arm hanging" to the actual upper-arm direction), only when flexed > 15 deg and
  the arm is not overhead: 135 / 160 deg (humeral rotation covers up to ~110).
- knee flexion: 155 / 170 deg; knee bent backward (shank swings forward of the thigh, vs the pelvis forward carried by the thigh,
  > 120 deg off): angle 5 / 12 deg.
- wrist (forearm vs Hand->HandMiddle1): 80 / 100 deg. Neck (Spine2->Neck vs Neck->HeadTop_End): 60 / 80 deg.
- spine bend (Hips->Spine vs Spine->Neck): 50 / 75 deg; spine twist (hip line vs shoulder line about the chest axis): 60 / 80 deg.

---------------------------------------------------------------------------------------------------------------------------------
## Guitar props (plugin `guitar`)
Per guitar prop additionally: points `g_origin, g_xtip, g_ytip, g_ztip` (guitar-local frame +X neck, +Y bass side, +Z top; tips 0.1 m
from the origin), `guitar_shape` {body {cx, a, b, z0, z1}, neck {x0, x1, zc, r}, strum_zone {x0, x1, y}, strings_z}, `fretting_hand`,
`strumming_hand`, optional `free_windows` {hand: [[t0, t1]]} (hand allowed off the guitar), optional `strap` {t, rows, pos[F][V][3],
gap[F][V]}. The owner character carries `extra.hand` {names, pos[T][K][3]} with Mixamo finger joints. Missing pieces -> SKIP.

## What a dumper must include
1. Every character: Mixamo joint world positions at **120 Hz** over the shot (song time; stop at a cut or list it in `cuts`),
   `parents`, `height_m`; include `HandMiddle1`, `HeadTop_End`, `Toe_End`, `Shoulder`.
2. Surface samples per character (skinned!) with bone labels + sRGB colours at >= 30 fps (else stray-skin, detached-geometry and
   surface penetration checks are skipped).
3. Props (instruments) with their named points, `capsules`, `grips`, surface samples.
4. One shared world frame (the project's scene frame, +Y up, flat ground at `ground_y`).
5. Optional: `cameras`, `cuts`.
Godot: `godot/addons/playthru` (`PlaythruPoseDumper`). Lesson learned: dump AFTER IK / modifiers (post-IK pose), not the animation input.

## Provenance
Extracted from a first production's bake-off QA (2026-11-26..28). Parity: on that production's Godot and engine dumps this
package reproduces the original checker's results exactly (all verdicts and all numeric values; see CHECKPOINT notes).
