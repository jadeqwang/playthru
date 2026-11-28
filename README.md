# playthru

Reusable tooling for **video-game-style music videos**: rigged glTF characters, a mocap library with
licences, a Godot 4 addon (characters, look, render), engine-neutral motion QA, and local A/B review pages.

A new video is a **project folder of data** (song, beat map, cast configs, shot list, motion picks) on top of
this toolkit. Project-specific tweaks go in that data, never in toolkit code.

Status: Phase 1 (extraction from a first production). See `CHECKPOINT.md`.

## Layout
```
cast/        image/scan -> rigged glTF character pipeline (Blender headless); per-character config as data
motion/      mocap catalog (clip, source, licence, credit, tags, pace) + downloaders + retarget / beat-fit tools
godot/       Godot 4 addon: godot/addons/playthru/ (look presets, character kit, dumper, render helpers)
qa/          pose-dump format (bakeoff-pose-v1) + checks + one calibrated thresholds file + report / compare
review/      local A/B review page generator (switchable variants, version label, cache-bust, "add version")
templates/   new-project skeleton (data only)
docs/        how-to per module, licence / credit ledger (docs/ATTRIBUTION.md)
tools/       repo guards: secret / asset / private-path / name scan, git hooks
```

## Principles
1. **Use, don't write.** Prefer Godot built-ins (Jolt, SkeletonModifier3D, TwoBoneIK3D, SpringBoneSimulator3D,
   AnimationTree, Movie Maker) and maintained libraries; custom code only for music timing, instrument playing, the look.
2. **Data, not code, per project.**
3. **Every glitch a reviewer spots becomes a QA check once**, with thresholds calibrated on real reference.
4. **Engine-neutral where cheap**: assets glTF, motion glTF/BVH, QA reads `bakeoff-pose-v1` from any engine.
5. **Checkpoint everything**; review pages are local files.

## Conventions
- Python >= 3.10; `qa/` and `review/` need only numpy + scipy (review: stdlib only). Blender 4.5 for `cast/`, `motion/` retarget.
  Godot 4.7 for `godot/`.
- No absolute paths in code. External programs via env: `PLAYTHRU_GODOT`, `PLAYTHRU_BLENDER` (else `godot` / `blender` on PATH).
- Project paths come from the project's `playthru.project.json` (see `templates/project/`), passed as `--project DIR`.
- Units metres, +Y up, right-handed, times in song seconds (same clock as the music).
- Skeleton: Mixamo joint names without prefix (+ optional `Spring_*` chains).

## Public-repo rules (enforced by `tools/scan.py`, run by the pre-commit hook and CI)
- No project assets: no meshes / textures / photos of real people, no song audio, no renders, no generated art.
  Test content is synthetic or CC0 (`*/tests/fixtures/`, listed in docs/ATTRIBUTION.md).
- No secrets (keys stay in ~/.config). No private absolute paths.
- Third-party data: downloader + catalog entry with licence and credit line, not the data.
- No production / cast names in toolkit code: they belong in the project's data.

```
tools/install_hooks.sh            # once per clone: pre-commit scan
python3 tools/scan.py all         # whole tree (names too, if ~/.config/playthru/name_denylist.txt exists)
```

## Quick start (per module)
See each module's README: `qa/README.md`, `review/README.md`, `godot/README.md`, `cast/README.md`, `motion/README.md`,
`templates/README.md`.
