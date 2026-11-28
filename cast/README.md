# cast/: image or scan -> rigged glTF character (Blender headless)

Extracted from a first production and generalised. **One character = one JSON config of data**
(`character.schema.json`). The code has no per-character branches.

Requirements: Blender 4.5 (env `PLAYTHRU_BLENDER`, else `blender` on PATH). `verify_glb.py` needs only stdlib.
`contact.py` / `sheet.py` need Pillow. `texfix_voxpaint.py` needs numpy, trimesh and Pillow.

## Pipeline
```
raw glb (image-to-3D / scan, kept OUTSIDE the repo)
  -> prep.py      scale to height, feet z=0, centre, weld UV-seam splits, decimate; front/side renders for landmarks
  -> rig.py       Mixamo skeleton from landmarks, heat weights on a voxel proxy, weight clean-up, cut/fill fused contact,
                  spring chains, props, optional hair variants -> rigged glb
  -> verify_glb.py  required bones, no neutral_bone, height
  -> check_pose.py + contact.py   test-pose contact sheet (arm overhead, bent arm + finger curl, hip/knee flexion)
python3 cast/build.py chars/char_a.json --steps prep,rig,verify,check     # all of the above
```
The output skeleton uses Mixamo names without a prefix: Hips, Spine, Spine1, Spine2, Neck, Head, HeadTop_End, L/R Shoulder Arm ForeArm Hand,
30 finger bones, UpLeg Leg Foot ToeBase Toe_End. It also has optional `Spring_*` chains. The glTF is Y-up and faces +Z.

## Tools
| file | what | CLI |
|---|---|---|
| `charcfg.py` | config loader: defaults (`DEFAULTS`), paths relative to the config, `~`/`$VAR` expansion, `safe_eval` for mask expressions | module |
| `prep.py` | stage 1 (see above) | `blender -b --python prep.py -- char.json` or `-- IN.glb OUT.blend H FACES [--no-weld] [--no-renders]` |
| `rig.py` | stage 2 (see above); writes `<out_blend>_log.json` (joints, counts) | `blender -b --python rig.py -- char.json` |
| `fill_cuts.py` | closes holes left by cut bridge faces / deletes: CDT patch, biharmonic shape, harmonic weights, own patch texture | called by rig.py (`fill_cuts: true`) |
| `hair_variants.py` | alternate hair meshes shown while a headwear item is off. Grafts a headwear-free head, plus optional restyled variants. Node extras `hide_body_verts` hold quantised bind positions (`QK=5000`) that the runtime hides | from rig.py (`hair_variant`), or `blender -b --python hair_variants.py -- char.json [--preview P] [--variants a,b]` |
| `verify_glb.py` | structural check; exit 1 on failure | `python3 verify_glb.py A.glb [B.glb] [--json OUT]` |
| `check_pose.py` | renders the test pose and a dominant-bone colour map | `blender -b --python check_pose.py -- char.glb OUTDIR NAME` |
| `contact.py` | 2-row contact sheet from check_pose shots | `python3 contact.py OUT.png OUTDIR NAME` |
| `inspect_glb.py` | prints objects, bones and images as Blender imports them | `blender -b --python inspect_glb.py -- IN.glb` |
| `render_views.py` | front/side/back/q34 ortho renders | `blender -b --python render_views.py -- IN.glb PREFIX [EEVEE\|CYCLES\|WB]` |
| `sheet.py` | horizontal montage | `python3 sheet.py OUT.png A.png B.png` |
| `texfix_voxpaint.py` | projects paint edits made on a voxelised copy back into the mesh texture (only voxels the edit changed) | `python3 -I texfix_voxpaint.py MESH.glb RAW.npz EDITED.npz OUT.png [--exclude EXPR]` |
| `fal_call.py` | fal.ai endpoint call (e.g. image-to-3D). **Paid; dry run by default**, `--run` to submit. Key from env `FAL_KEY` or `~/.config/fal/env`, never printed. Keeps a JSON ledger with `--cap` | `fal_call.py ENDPOINT NAME PRICE '{json}' --out DIR [--run]` |
| `build.py` | runs the steps for one or more configs | `python3 build.py A.json [B.json] [--steps ...]` |

## Config (`character.schema.json`)
Required keys: `out`, `height`, `lm` (rough landmarks: arm, elbow, wrist, handtip, upleg, knee, ankle on the LEFT side; clav_x/z,
armpit_z, spine heights). Read the landmarks off prep.py's renders; `<prep>_cam.json` gives the pixel-to-metre mapping.
Everything that used to be a per-character code branch is now a config field:
- **Masks as data.** `delete`, `not_arm`, `force_arm`, `regions[].mask` / `.w`: numpy expressions over x, y, z, r, g, b, lum.
  They are evaluated with no builtins (configs are trusted project data).
- **Hair and garment variants.** `springs` (bone chains) + `regions` (weights by mask, `rigid` for hard items). Alternate hair
  goes in `hair_variant` (with `variants` per restyle).
- **Fused-scan fixes.** `cut_bridges`, `fill_cuts`, `armpit_split` (fused armpit crease), `sep_mode`, `arm_r_up`, ...
- **Props.** `props`: rigid segmented cylinders (e.g. a pencil: tip / body / ferrule / cap colours) weighted to one bone.
Examples (SYNTHETIC): `examples/char_a.json` (built by the smoke test) and `examples/char_b_hair_variant.json` (schema example).
Validate a config with `python3 motion/schema_check.py cast/character.schema.json my_char.json`.

## Smoke test (CPU, ~15 s)
```
blender -b --python cast/tests/make_synthetic_char.py -- ~/.cache/playthru/example/char_a/source.glb
PLAYTHRU_BLENDER=... python3 cast/build.py cast/examples/char_a.json --steps prep,rig,verify,check
```
The synthetic character is a skin-modifier stick figure with a generated texture: no scan, no likeness. All outputs go to `~/.cache/playthru/example/`.

## Lessons kept in the code
- Heat weighting fails at metre scale, so it runs on a scaled-up proxy (`heat_scale` 20).
- Vertex-only occupancy is too sparse after decimation, so the arm component uses dense face samples.
- Image-to-3D glbs are split at UV seams. Weld before decimating, or the seams open into see-through cracks.
- Vertices left unweighted get bound by the glTF exporter to an un-animated `neutral_bone`. They spike toward the origin once the
  root moves. rig.py gives every vertex a weight; verify_glb.py fails on `neutral_bone`.

## Left out (and why)
- **The production's own configs.** They describe real people and stay in the private project; see the checkpoint for the proposed files.
- **Rejected procedural hair mode.** The old hair tool's 'proc' curl generator looked like a helmet. One-off cheek-relax code was off in production.
- **Production paths and asset references.** These included ledger paths and voxel-paint grid paths. `texfix_voxpaint.py` takes them as arguments.
- **Guitar / instrument tools** (fret geometry, carriage, strap): these are instrument-holding work, planned for the Godot addon in Phase 2.
- **One-off page patch scripts.** These are replaced by `review/`.
