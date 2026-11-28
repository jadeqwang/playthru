# templates/: new-project skeleton (data only)

`python3 templates/new_project.py ~/videos/my_video --name my_video` copies `templates/project/`:
```
playthru.project.json   song, paths, cast list, shots, motion, look, godot, qa, review, credits  (the index of the project)
song/beats.json         beat grid (bpm + first beat, or explicit beat times; sections)   + song audio (stays in the project)
cast/char_a.json        character build config (schema: cast/character.schema.json; built with cast/build.py)
motion/picks.json       which catalogued mocap clips are used where (credits.py at picture lock)
shots/shots.json        shot list in song seconds (camera, cast, look, which characters walk = gait-checked)
look/look.json          look preset per shot (voxel_v1 default); 2D / pixel looks: future pluggable look (TODO, not in Phase 1)
godot/run.json, char_a.json, guitar_solid_body.json, shots.json, presets.json   Godot runner configs (godot/README.md)
qa/                     project-specific QA plugins (listed in playthru.project.json qa.plugins)
```
Rule: a new video must not need any toolkit edit. If it does, that is a generalisation bug in playthru: fix the toolkit,
not the project copy. Assets (meshes, audio, renders) live in the project (assets/, out/), never in playthru.
Status: the skeleton is schematic in Phase 1 (configs are the modules' synthetic examples); Phase 6 (second-project dry run)
proves it end to end.
