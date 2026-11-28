#!/usr/bin/env bash
# point git at the repo's hooks (pre-commit = tools/scan.py all --staged)
cd "$(git rev-parse --show-toplevel)" && git config core.hooksPath tools/hooks && echo "hooks: core.hooksPath=tools/hooks"
