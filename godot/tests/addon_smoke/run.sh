#!/usr/bin/env bash
# Headless addon smoke test. usage: godot/tests/addon_smoke/run.sh [dump.pose.json]
# Needs Godot 4.7 ($PLAYTHRU_GODOT, else `godot` on PATH). Exit 0 = no SCRIPT ERROR / Parse Error, "SMOKE OK", valid pose file.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
G="${PLAYTHRU_GODOT:-godot}"
DUMP="${1:-${TMPDIR:-/tmp}/playthru_smoke/smoke.pose.json}"
mkdir -p "$(dirname "$DUMP")"
LOG="$(dirname "$DUMP")/smoke.log"
# one import pass registers the addon's class_name globals (.godot/global_script_class_cache.cfg)
"$G" --headless --path "$HERE" --import > "$LOG.import" 2>&1
"$G" --headless --path "$HERE" --fixed-fps 30 --quit-after 30 -- --dump "$DUMP" > "$LOG" 2>&1
cat "$LOG"
fail=0
if grep -q "SCRIPT ERROR\|Parse Error\|ERROR:" "$LOG"; then echo "FAIL: errors in the log"; fail=1; fi
grep -q "^SMOKE OK" "$LOG" || { echo "FAIL: no SMOKE OK"; fail=1; }
python3 - "$DUMP" <<'PY' || fail=1
import json, sys
d = json.load(open(sys.argv[1]))
assert d["format"] == "bakeoff-pose-v1", d.get("format")
for cid, c in d["characters"].items():
    T, J = len(c["t"]), len(c["joints"])
    assert T > 5 and len(c["pos"]) == T and all(len(r) == J for r in c["pos"]), cid
    assert len(c["surface"]["pos"][0]) == len(c["surface"]["labels"]) > 100, cid
for pid, p in d["props"].items():
    assert len(p["points"]["pos"]) == len(p["t"]) > 5, pid
print("pose file OK:", sys.argv[1], {k: len(v["t"]) for k, v in d["characters"].items()}, "props", list(d["props"]), "cameras", list(d["cameras"]))
PY
exit $fail
