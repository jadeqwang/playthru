# shared by render.sh / dump_qa.sh / stills.sh (sourced). Parses the common flags into variables; anything after `--` is passed
# to the runner verbatim (EXTRA). Godot binary: $PLAYTHRU_GODOT, else `godot` on PATH.
G="${PLAYTHRU_GODOT:-godot}"
PLAYTHRU_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
GPATH=""; OUT=""; RUN=""; CAMS="main"; FROM=""; TO=""; FPS=""; PREROLL="0.2"; PRESET=""; PRESETS=""; AUDIO=""
RES=""; TIMES=""; PROJECT=""; DO_DUMP=0; DUMP_FPS=120; SURF_EVERY=4; EXTRA=()
die() { echo "error: $*" >&2; exit 2; }
parse_common() {
  while [ $# -gt 0 ]; do
    case "$1" in
      --path) GPATH="$2"; shift 2;;
      --out) OUT="$2"; shift 2;;
      --run) RUN="$2"; shift 2;;
      --cams|--cam) CAMS="$2"; shift 2;;
      --from) FROM="$2"; shift 2;;
      --to) TO="$2"; shift 2;;
      --fps) FPS="$2"; shift 2;;
      --preroll) PREROLL="$2"; shift 2;;
      --preset) PRESET="$2"; shift 2;;
      --presets) PRESETS="$2"; shift 2;;
      --audio) AUDIO="$2"; shift 2;;
      --resolution) RES="$2"; shift 2;;
      --times) TIMES="$2"; shift 2;;
      --project) PROJECT="$2"; shift 2;;
      --dump) DO_DUMP=1; shift;;
      --dump-fps) DUMP_FPS="$2"; shift 2;;
      --surf-every) SURF_EVERY="$2"; shift 2;;
      --) shift; EXTRA=("$@"); break;;
      -h|--help) usage; exit 0;;
      *) die "unknown argument $1 (see --help)";;
    esac
  done
  [ -n "$GPATH" ] || die "--path <godot project dir> is required"
  [ -n "$OUT" ] || die "--out is required"
  GPATH="$(cd "$GPATH" && pwd)"
  [ -n "$PRESETS" ] || PRESETS="$GPATH/presets.json"
  # preset -> runner args + whether the run needs a renderer (e.g. a skin-baked strap); presets are project data
  PRESET_ARGS=""; NEEDS_RENDERER=0
  if [ -f "$PRESETS" ]; then
    read -r NEEDS_RENDERER PRESET_ARGS < <(python3 - "$PRESETS" "$PRESET" <<'PY'
import json, sys
d = json.load(open(sys.argv[1])); name = sys.argv[2] or d.get("default", "")
if not name: print(0); sys.exit()
p = d.get("presets", {}).get(name)
if p is None: sys.exit("no preset %r in %s (have %s)" % (name, sys.argv[1], list(d.get("presets", {}))))
print(1 if p.get("needs_renderer") else 0, p.get("args", ""))
PY
) || die "preset lookup failed"
    [ -n "$PRESET_ARGS$PRESET" ] && echo "preset ${PRESET:-default}: $PRESET_ARGS (needs_renderer=$NEEDS_RENDERER)"
  elif [ -n "$PRESET" ]; then die "--preset $PRESET but no presets file $PRESETS"; fi
  RUNNER_ARGS=()
  [ -n "$RUN" ] && RUNNER_ARGS+=(--run "$(cd "$(dirname "$RUN")" && pwd)/$(basename "$RUN")")
  [ -n "$FROM" ] && RUNNER_ARGS+=(--from "$FROM")
  [ -n "$TO" ] && RUNNER_ARGS+=(--to "$TO")
  RUNNER_ARGS+=(--preroll "$PREROLL")
  # shellcheck disable=SC2206
  RUNNER_ARGS+=($PRESET_ARGS "${EXTRA[@]}")
  mkdir -p "$OUT"
  OUT="$(cd "$OUT" && pwd)"
}
