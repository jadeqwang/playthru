#!/usr/bin/env bash
# motion smoke test (CPU, < 1 min): synthetic stand-in + synthetic take + synthetic beat grid -> timemap -> retarget (take + song time).
# Writes to ${PLAYTHRU_SCRATCH:-~/.cache/playthru/smoke/motion}, never the repo. Needs numpy for PY (default python3) and Blender.
set -euo pipefail
M="$(cd "$(dirname "$0")/.." && pwd)"; S=${PLAYTHRU_SCRATCH:-$HOME/.cache/playthru/smoke/motion}; mkdir -p "$S"
PY=${PY:-python3}; B=${PLAYTHRU_BLENDER:-blender}
"$B" -b --factory-startup --python "$M/standin.py" -- --out "$S/standin.glb" 2>&1 | grep -E "^STANDIN|Error|Traceback" || true
$PY "$M/tests/make_synthetic_take.py" "$S/take.json" "$S/beats.json"
python3 "$M/timemap.py" --beats "$S/beats.json" --take "$S/take.json" --start 1.0 --song-range 0.75 4.5 --grid 1 --out "$S/tm.json"
"$B" -b --factory-startup --python "$M/retarget.py" -- --char "$S/standin.glb" --take "$S/take.json" --out "$S/walk.glb" 2>&1 | grep -E "^RETARGET|Error|Traceback"
"$B" -b --factory-startup --python "$M/retarget.py" -- --char "$S/standin.glb" --take "$S/take.json" --timemap "$S/tm.json" --song \
   --out "$S/walk_song.glb" 2>&1 | grep -E "^RETARGET|Error|Traceback"
python3 - "$S/walk.glb" "$S/walk_song.glb" <<'PY'
import json, struct, sys
for fn in sys.argv[1:]:
    b = open(fn, 'rb').read(); n = struct.unpack('<I', b[12:16])[0]; J = json.loads(b[20:20 + n])
    an = J.get('animations', []); assert an and an[0]['channels'], fn
    print('OK', fn.split('/')[-1], 'anim', an[0]['name'], 'channels', len(an[0]['channels']), 'frames', J['accessors'][an[0]['samplers'][0]['input']]['count'])
PY
# data-driven bake driver on the same synthetic inputs
cat > "$S/motion_bakes.json" <<JSON
{"out_dir": "anim", "fps": 60, "bakes": [{"clip": "standin_walk", "char": "standin.glb", "take": "take.json", "timemap": "tm.json", "align": "travel"}]}
JSON
python3 "$M/bake.py" "$S/motion_bakes.json"
ls "$S/anim"
# catalog + credits
python3 "$M/schema_check.py" "$M/catalog.schema.json" "$M/catalog.example.json"
python3 "$M/credits.py" --picks "$M/examples/motion_picks.example.json" --include-analysis
# flights: make frames 50-60 airborne, beat-fit with --flights, bake with the ballistic jump plan (timemap sets jump_plan)
$PY - "$S" <<'PY'
import json, sys; S = sys.argv[1]; T = json.load(open(S + '/take.json'))
for s in 'LR':
    for i in range(50, 61): T['contact'][s]['flag'][i] = 0
json.dump(T, open(S + '/take_hop.json', 'w'))
PY
python3 "$M/timemap.py" --beats "$S/beats.json" --take "$S/take_hop.json" --start 1.0 --song-range 0.75 4.5 --flights --out "$S/tm_hop.json"
"$B" -b --factory-startup --python "$M/retarget.py" -- --char "$S/standin.glb" --take "$S/take_hop.json" --timemap "$S/tm_hop.json" --song \
   --out "$S/hop_song.glb" 2>&1 | grep -E "^RETARGET|Error|Traceback"
python3 -c "import json,sys; r=json.load(open(sys.argv[1])); f=r['jump_plan']['flights']; assert f and f[0]['main']; print('jump plan OK', f[0]['s0'], f[0]['s1'])" "$S/hop_song.report.json"
