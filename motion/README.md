# motion/: mocap library, downloaders, retarget, beat-fit

Extracted from a first production and generalised. Song timing always comes from **project data**: a beat grid file and numbers in
config or on the command line. Third-party motion data is **never committed**. The repo ships a catalog (source, licence, credit) and
downloaders that fill a cache outside the repo.

Requirements: python3 (timemap, credits, download, schema_check, zipget: stdlib only). numpy for make_take, converters and the
synthetic take. Blender 4.5 for retarget/standin (env `PLAYTHRU_BLENDER`, else `blender` on PATH). retarget.py also runs under plain
python3 + numpy without `--render`.

## Library: catalog -> download -> credits
| file | what |
|---|---|
| `catalog.schema.json` | `playthru-mocap-catalog-v1`. **datasets**: name, homepage, authors, doi, licence (SPDX or short id), licence_url / licence_text, commercial_use, redistribution, credit, acknowledgement, verification {status verified/unverified/partial, date, how}, fps, skeleton, units, download {kind zip-range/files/manual, url, archive_md5, url_template, delay_s}. **clips**: id `<dataset>.<clip>`, dataset, file (path inside the dataset), extra_files, source_url, licence, credit, tags, pace_spm, speed_mps, fps, frames, skeleton, sha256, measured_by, verification, notes |
| `catalog.example.json` | the datasets and clips the first production used: 100STYLE (12 `_FW` style walks + metadata CSVs) and CMU subjects 07/08/35 walks. sha256 of every file, pace / speed where they were measured |
| `download.py` | `--dataset X / --clips ids / --tags t / --clips-from picks.json`, `--dest DIR` (default `$PLAYTHRU_MOCAP` or `~/.cache/playthru/mocap`; refuses a dest inside a git work tree). Each file is verified (zip CRC32 + catalog sha256). `--dry-run`, `--list`. Writes LICENCES.txt next to the data |
| `zipget.py` | fetches single members of a remote zip with HTTP range requests: a 1.5 GB dataset zip costs only the clips you need |
| `credits.py` | `--picks PROJECT/motion_picks.json`: one credit line per dataset the picture uses; `--include-analysis` adds acknowledgements; `--format text\|md\|json`. Unknown clip ids are an error. Run at picture lock |
| `schema_check.py` | stdlib JSON-Schema validator (subset; uses `jsonschema` if installed). `python3 motion/schema_check.py SCHEMA DOC...` |

Project motion picks (`playthru-motion-picks-v1`, example `examples/motion_picks.example.json`):
`{"picks": [{"clip": "100style.monk_fw", "use": "picture"|"analysis", "for": "..."}], "extra_credits": [{"credit": "..."}]}`.

### Licences in the example catalog
- **100STYLE** (Mason, Starke, Komura; DOI 10.1145/3522618): CC BY 4.0, verified from the Zenodo record metadata on 2026-11-28.
  Credit line: `100STYLE dataset – Ian Mason (CC BY 4.0)`. Zip md5 `3cf627852fd8192024c04a8d0ef49583`.
- **CMU Graphics Lab Motion Capture Database**: the home page says it is free for all uses. You may include the data in commercially
  sold products but may not resell it directly, even converted. The home page text was verified on 2026-11-27. CMU asks for this
  acknowledgement: "The data used in this project was obtained from mocap.cs.cmu.edu. The database was created with funding from
  NSF EIA-0196217." The credit line in the catalog is our short form of it. The site asks not to be crawled, so download.py fetches
  only catalogued files, with a delay between requests.
- Candidates seen in research, **not catalogued and not verified here**: Quaternius Universal Animation Library (reported CC0),
  Mixamo (account; terms unverified), Rokoko / ActorCore free libraries (accounts). Not usable for public work (non-commercial):
  Bandai Namco (CC BY-NC 4.0), LaFAN1 (CC BY-NC-ND 4.0), AMASS / HumanML3D.

## Retarget and beat-fit
| file | what | CLI |
|---|---|---|
| `retarget.py` | take -> animation on ANY Mixamo-named character glb, independent of rest pose. Per-bone swing / frame alignment, shared torso frame, leg-length scaling, two-bone leg IK with hips drop (never stretch), contact locks + flat feet, optional ballistic jump plan. Writes the animation into a copy of the character glb (same node paths) + `.report.json` (stretch, knee-back, contact slide, elbow error) | `blender -b --python retarget.py -- --char C.glb --take T.json --out O.glb [--timemap TM --song] [--jump] [--align travel\|none] [--reach 0.995] [--place world [--world_ground Y]] [--render DIR --frames ...]` |
| `skel2take.py` | evaluated skeleton tracks of ANY rig (per-frame joint world matrices, e.g. another engine's final pose with every procedural layer baked in; `playthru-skel-v1`) + a joint map (`playthru-skelmap-v1`: SMPL joint <- joint / lerp / slerp / joint-local point) -> take. Contacts from sole points (height + speed), optional despike (`--max-deg-s`: local Gaussian smoothing where a joint turns faster than a body can, e.g. keyed pose snaps; `--max-acc`: root steps, the whole skeleton shifted onto a smoothed root path), `--contact-ankle` (toe pivots are not flat contacts), optional per-foot `ground` in the skel file -> per-foot contacts + take `ground_track` (retarget `--place world` then scales heights about the local ground) | `python3 skel2take.py --skel S.json --char ID --map MAP.json --out T.json [--max-deg-s 1000]` |
| `timemap.py` | beat-fit: take foot strikes snapped onto the beat grid (monotone cubic, rate band, every `grid` beats). Optional constant-rate flights with crouch / absorb knots (sets `jump_plan`). Optional marks / signals passthrough | `python3 timemap.py --beats B.json --take T.json --start S --song-range A B --out TM.json [--flights] [--config cfg.json]` |
| `make_take.py` | real walk BVH -> take already in song time. Heel strikes on every N-th beat (PCHIP), optional path bending onto a target hips track, stride scaling with footprints, spread / offsets, upper-body pitch correction toward a neutral walk, counter-rotation | see `--help` |
| `loco_compose.py` | a character's locomotion SET (`playthru-loco-set-v1`: idle / walk / run states, each a BVH source) + a beat SEQUENCE (`playthru-loco-seq-v1`: [state, beats, {heading_deg}]) -> one take in song time + timemap. Per gait state ONE seamless stride is auto-picked (loop error, straightness, optional speed preference), looped with root motion, strikes warped onto the beat grid (`step_beats`); idle = stillest source window; phase-synced, root-continuous crossfades on boundary beats | `python3 loco_compose.py --set S.json --seq Q.json --out-take T.json --out-tm TM.json` |
| `take_layer.py` | layer some joints of one take (e.g. a keyed upper-body action dumped from another engine) over a base take by song time, rotations carried relative to a reference joint (Spine1), eased windows, optional peak `--weight`; `--fk` rebuilds the layered joints' positions from the BASE rest (retarget is Q-driven, so P then matches what the character shows; needed before take_clear) | `python3 take_layer.py --base B.json --over O.json --out T.json --window A B [--joints upper\|arms\|J,..] [--ref Spine3] [--weight 0.5] [--fk]` |
| `mm_search.py` | offline MOTION MATCHING over a small BVH database (e.g. one 100STYLE style: FW / FR / ID / TR1). A script of segments on song time, each a pelvis-speed profile (+ still / turn / forward constraints, rate band near 1 so gravity reads right); scored windows, pose-continuity term vs the previous segment, pose-matched junction + short blend, optional orientation warping (`steer_deg`); per-segment `only_src` (a style per state, e.g. a hands-in-pockets walk + a plain run) and `rates`. For real arrivals (decelerate over 2-3 steps), alive idles and starts instead of crossfading a looped stride into a still idle. `--cuts Frame_Cuts.csv` keeps 100STYLE's capture-setup frames out (the actor walks with T-pose arms there) | `python3 mm_search.py --db A.bvh B.bvh .. --script S.json --out-take T.json --out-tm TM.json [--cuts Frame_Cuts.csv] [--report R.json]` |
| `take_beatlock.py` | lock chosen heel strikes of a locomotion take onto musical beats (e.g. ONE strike per bar) with a monotone, smooth time warp; the steps in between keep their natural cadence; play rate stays inside 1 -/+ `--dev` (apparent gravity = rate^2 g); `--pin` keeps junction / cut times fixed | `python3 take_beatlock.py --take T.json --out O.json --beats B1 B2 .. [--pin T ..] [--dev 0.12] [--from A --to B]` |
| `take_fit.py` | place a take (e.g. motion-matched mocap in its own frame) into a scene's world on blocking MARKS without a treadmill: scale to the character (leg ratio), rigid least-squares fit, `--warp` = orientation + stride warping between marks spread over TRAVEL (nothing turns or stretches while standing), leftover residual spread over travel; per-foot ground from a reference take (`--ground-ref`, e.g. the scene's engine dump) written as the take's ground track for `retarget.py --place world` | `python3 take_fit.py --take T.json --out O.json --scale S --mark T X Z [W] .. [--warp] [--ground-ref REF.json] [--hipmid]` |
| `take_tempo.py` | lock a DANCE take onto a song's beat grid: accents = arrivals (minima of the summed body-relative speed of the chosen joints), one constant rate (inside a band around 1) + start phase searched so the accents land on the beats (or every n-th beat / the 8ths), then accents within `--snap` s pinned onto their beat by a monotone piecewise-linear warp inside the rate band; writes the take in song time with the tempo report (rate, pins, per-accent distance to the beat) | `python3 take_tempo.py --take SRC.json --out O.json --src-from S0 --song-from T0 --song-to T1 --beats t .. [--per-beat 1] [--rate-range 0.8 1.25] [--snap 0.06]` |
| `take_gaze.py` | look-at layer baked into a take: Spine3 / Neck / Head shares turn the face to world targets over windows, limits, follow lag; `--pitch-offset` for characters whose retarget calibration adds head pitch | `python3 take_gaze.py --take T.json --out O.json --look FROM TO X Y Z [..] [--pitch-offset DEG]` |
| `take_clear.py` | arm self-collision clearance: swings each upper arm (children carried) so elbow / forearm / wrist stay `--radius` from the torso axis, smoothed in time | `python3 take_clear.py --take T.json --out O.json [--radius 0.2]` |
| `bake.py` | data-driven bake of a project's clips (`motion_bakes.json`) | `python3 bake.py PROJECT/motion_bakes.json [--render]` |
| `standin.py` | synthetic 1.6 m Mixamo stand-in (boxes, arbitrary bone rolls) for tests | `blender -b --python standin.py -- --out X.glb [--tpose]` |
| `bvh2npz.py` / `amc2npz.py` / `take2npz.py` / `dump2npz.py` | world joint positions with Mixamo names -> npz (`names`, `pos` [F][J][3] m, `fps`), for gait QA (`qa/`) against real mocap | `bvh2npz.py IN.bvh OUT.npz [--profile 100style]`, `amc2npz.py S.asf C.amc OUT.npz`, `take2npz.py T.json OUT.npz`, `dump2npz.py POSE.json OUTPREFIX` |
| `hymo2take.py` | HY-Motion text-to-motion output -> take (rot6d decode checked against keypoints3d). Needs `--rest` (the SMPL-H rest joints, measured once; not shipped) | `python3 -I hymo2take.py motion.json take.json --rest rest22.json` |

### Data formats
- **Take** (`playthru-take-v1`): `fps`, `names` (SMPL-22: Pelvis, L/R_Hip, Spine1, L/R_Knee, Spine2, L/R_Ankle, Spine3, L/R_Foot,
  Neck, L/R_Collar, Head, L/R_Shoulder, L/R_Elbow, L/R_Wrist), `parents`, `rest` [22][3] (T-pose joint positions, pelvis-relative),
  `P` [F][22][3] world positions (m, +Y up, right-handed), `Q` [F][22][4] GLOBAL rotations xyzw (identity = SMPL T-pose),
  `contact` {L, R: {flag: [F] 0/1}} (planted = heel down), `source` {kind, file, licence, ...}.
  Producers: make_take.py (BVH), hymo2take.py, any GVHMR / SMPL pipeline.
- **Beat grid** (project data): `{"beats": [t, ...]}`, or `{"beats": [{"t": ...}]}`, or `{"beat_grid": {"beats": [...]}}`, in song seconds.
- **Timemap** (`playthru-timemap-v1`): `song_range`, `rate`, `song` [n] and `take_t` [n] (linear table), `tA` (song time of take
  t=0; take frame 0 is held before it), `fade_in`, `knots`, `beats_used`, `contacts` {left, right: [[song_a, song_b, take_a, take_b]]},
  optional `flights`, `jump_plan`, `jump` (overrides of `retarget.JUMP_DEFAULTS`), `marks` (free project data, e.g. prop-throw times),
  `signals` (per-frame take signals resampled to song time).
  Godot/engine use: `take_t = interp(song_t, song, take_t)`; the `_song.glb` clip already has t=0 at `song_range[0]`.

## Smoke test (CPU, a few seconds)
`PY=<python with numpy> PLAYTHRU_BLENDER=... motion/tests/smoke.sh`. It runs on a synthetic stand-in, a procedural walk and a 120
bpm grid. It covers timemap, retarget (take time and song time), bake.py, a flight + jump plan, catalog validation and credits.
Outputs go to `~/.cache/playthru/smoke/motion`.

## Left out (and why)
- **QA tools** (gait.py, footslide.py, qa_feet.py, make_plots.py): they move into `qa/`.
- **Song-specific beat-fit numbers.** These were start times, landing bars and prop-throw times; they are now project config
  (`timemap.py --config`, `marks`). The old timemap reproduced one engine's internal walk-mix from its logs and asset files. Only
  the generic algorithm (beat warp + flight warp) is kept.
- **Engine strum-signal extraction.** It read an engine-specific strum file; it is generalised as `--signal NAME=FILE`.
- **Production shell scripts.** The bake script with hard-coded cast ids and the v4 build and sync scripts are replaced by `bake.py`
  with project data.
- **`carriage_layer.py` and instrument tools.** Instrument holding is Phase 2 (Godot addon), as data per instrument.
- **The HY-Motion rest skeleton.** It was measured from a model's own export, so it is not ours to ship (`--rest` argument).
