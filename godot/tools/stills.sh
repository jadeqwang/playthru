#!/usr/bin/env bash
# Review stills at given song times (windowed: needs $DISPLAY and a GPU).
usage() { cat <<'U'
usage: stills.sh --path <godot project> --out <dir> --times t1,t2,... [--cams "main close:char_a"] [--run <run.json>]
                 [--from T --to T] [--preroll 0.2] [--resolution 1280x720] [--preset NAME] [--presets FILE] [-- <runner args>]
-> <out>/<cam>_<t>.png, <out>/<cam>.log. --from defaults to the earliest time - 0.5 s (springs / shadows warm up).
U
}
set -e
source "$(dirname "$0")/_common.sh"
parse_common "$@"
[ -n "$TIMES" ] || die "--times is required"
if [ -z "$FROM" ]; then RUNNER_ARGS+=(--from "$(python3 -c "print(min(float(x) for x in '$TIMES'.split(',')) - 0.5)")"); fi
for CAM in $CAMS; do
  TAG=$(echo "$CAM" | tr ':' '_')
  "$G" --path "$GPATH" --resolution "${RES:-1280x720}" --fixed-fps "${FPS:-30}" -- --cam "$CAM" --fps "${FPS:-30}" \
    --shots "$TIMES" --shot_dir "$OUT" "${RUNNER_ARGS[@]}" > "$OUT/$TAG.log" 2>&1
  echo "$CAM -> $OUT/${TAG}_*.png"
done
