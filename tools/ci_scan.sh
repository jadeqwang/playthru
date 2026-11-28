#!/usr/bin/env bash
# CI entry point: whole-tree scan (secrets + assets + private paths; names if PLAYTHRU_DENYLIST is set as a CI secret file)
set -e; cd "$(dirname "$0")/.."; python3 tools/scan.py all
