#!/usr/bin/env bash
# Movie Maker render of one or more shots (windowed: needs $DISPLAY and a GPU), optional audio mux, optional QA pose dump.
usage() { cat <<'U'
usage: render.sh --path <godot project> --out <dir> [--run <run.json>] [--cams "main close:char_a"] [--from T --to T]
                 [--fps 30] [--preroll 0.2] [--preset NAME] [--presets FILE (default <path>/presets.json)]
                 [--audio <song file> (muxed from song time --from)] [--resolution 1920x1080] [--dump] [-- <runner args>]
-> <out>/<cam>.mp4 (frames in <out>/fr_<cam>/, the preroll frames dropped), <out>/render_<cam>.log;
   --dump: <out>/pose.json at --dump-fps (120) via a headless run (windowed if the preset needs_renderer).
--from / --to are required here (they set the frame count and the audio offset).
U
}
set -e
source "$(dirname "$0")/_common.sh"
parse_common "$@"
[ -n "$FROM" ] && [ -n "$TO" ] || die "--from and --to are required"
FPS="${FPS:-30}"
DROP=$(python3 -c "print(round($PREROLL * $FPS))"); NFR=$(python3 -c "print(round(($TO - $FROM) * $FPS))")
for CAM in $CAMS; do
  TAG=$(echo "$CAM" | tr ':' '_')
  rm -rf "$OUT/fr_$TAG"; mkdir -p "$OUT/fr_$TAG"
  "$G" --path "$GPATH" ${RES:+--resolution "$RES"} --write-movie "$OUT/fr_$TAG/f.png" --fixed-fps "$FPS" -- \
    --cam "$CAM" --fps "$FPS" "${RUNNER_ARGS[@]}" > "$OUT/render_$TAG.log" 2>&1
  if [ -n "$AUDIO" ]; then
    ffmpeg -loglevel error -y -start_number "$DROP" -framerate "$FPS" -i "$OUT/fr_$TAG/f%08d.png" -ss "$FROM" -t "$(python3 -c "print($TO - $FROM)")" \
      -i "$AUDIO" -map 0:v -map 1:a -frames:v "$NFR" -c:v libx264 -crf 18 -pix_fmt yuv420p -c:a aac -shortest "$OUT/$TAG.mp4"
  else
    ffmpeg -loglevel error -y -start_number "$DROP" -framerate "$FPS" -i "$OUT/fr_$TAG/f%08d.png" -frames:v "$NFR" \
      -c:v libx264 -crf 18 -pix_fmt yuv420p "$OUT/$TAG.mp4"
  fi
  echo "$CAM -> $OUT/$TAG.mp4"
done
if [ "$DO_DUMP" = 1 ]; then
  HL=--headless; [ "$NEEDS_RENDERER" = 1 ] && HL=""
  "$G" $HL --path "$GPATH" --fixed-fps "$DUMP_FPS" -- --fps "$DUMP_FPS" --cam "${CAMS%% *}" --dump "$OUT/pose.json" \
    --surf_every "$SURF_EVERY" "${RUNNER_ARGS[@]}" > "$OUT/dump.log" 2>&1
  grep -A3 "SCRIPT ERROR\|Parse Error" "$OUT/dump.log" | head -20 || true
  echo "dump -> $OUT/pose.json"
fi
