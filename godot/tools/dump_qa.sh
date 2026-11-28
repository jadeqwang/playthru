#!/usr/bin/env bash
# Pose dump (bakeoff-pose-v1, 120 Hz, headless unless the preset needs a renderer) + motion QA (qa/run.py of this repo;
# Python with numpy + scipy: $PLAYTHRU_PYTHON, else python3).
usage() { cat <<'U'
usage: dump_qa.sh --path <godot project> --out <prefix> [--run <run.json>] [--cam NAME] [--from T --to T] [--preroll 0.2]
                  [--preset NAME] [--presets FILE] [--project <playthru project dir> (for QA)] [--dump-fps 120]
                  [--surf-every 4] [-- <runner args>]
-> <prefix>.pose.json, <prefix>.dump.log, QA report <prefix>.{md,json} from `python3 qa/run.py`.
U
}
set -e
source "$(dirname "$0")/_common.sh"
parse_common "$@"
# --out is a prefix here: parse_common made it a directory; use <dir>/../<name> as the prefix
PREFIX="$OUT"; rmdir "$OUT" 2>/dev/null || true; mkdir -p "$(dirname "$PREFIX")"
HL=--headless; [ "$NEEDS_RENDERER" = 1 ] && HL=""
"$G" $HL --path "$GPATH" --fixed-fps "$DUMP_FPS" -- --fps "$DUMP_FPS" --cam "${CAMS%% *}" --dump "$PREFIX.pose.json" \
  --surf_every "$SURF_EVERY" "${RUNNER_ARGS[@]}" > "$PREFIX.dump.log" 2>&1 || true
if grep -q "SCRIPT ERROR\|Parse Error" "$PREFIX.dump.log"; then grep -A3 "SCRIPT ERROR\|Parse Error" "$PREFIX.dump.log" | head -20; fi
[ -f "$PREFIX.pose.json" ] || die "no pose file written (see $PREFIX.dump.log)"
QA=("${PLAYTHRU_PYTHON:-python3}" "$PLAYTHRU_ROOT/qa/run.py" "$PREFIX.pose.json")
[ -n "$PROJECT" ] && QA+=(--project "$PROJECT")
[ -n "$FROM" ] && QA+=(--from "$FROM")
[ -n "$TO" ] && QA+=(--to "$TO")
QA+=(--out "$PREFIX")
"${QA[@]}"
