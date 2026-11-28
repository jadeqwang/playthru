#!/usr/bin/env python3
"""copy the new-project skeleton (data only) to DEST and set its name.
usage: python3 templates/new_project.py DEST --name my_video
Then: put the song audio + beat grid in song/, cast configs in cast/, build characters with cast/build.py, pick motion
(motion/catalog.example.json -> motion/picks.json), shots in shots/, render via godot/tools, QA via qa/run.py --project DEST."""
import argparse, json, os, shutil, sys
HERE = os.path.dirname(os.path.abspath(__file__))
ap = argparse.ArgumentParser(); ap.add_argument('dest'); ap.add_argument('--name', required=True); a = ap.parse_args()
if os.path.exists(a.dest) and os.listdir(a.dest): sys.exit(f'{a.dest} exists and is not empty')
shutil.copytree(os.path.join(HERE, 'project'), a.dest, dirs_exist_ok=True)
p = os.path.join(a.dest, 'playthru.project.json'); P = json.load(open(p)); P['name'] = a.name
json.dump(P, open(p, 'w'), indent=1, ensure_ascii=False); print('new project', os.path.abspath(a.dest))
