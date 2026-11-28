#!/usr/bin/env python3
"""fret-hold multi-run table (e.g. before / after a fix), scored against the project's CURRENT cast chord for every run.
usage: fret_report.py --project DIR label=dump.json [label=dump.json ...] [--out prefix] [--from T]"""
import argparse, json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from playthru_qa.config import Config
from playthru_qa.plugins import fret as F

ap = argparse.ArgumentParser(); ap.add_argument('runs', nargs='+'); ap.add_argument('--project', required=True); ap.add_argument('--out')
ap.add_argument('--thresholds'); ap.add_argument('--from', dest='t_from', type=float)
a = ap.parse_args(); F.configure(Config.load(a.project, a.thresholds))
runs = {}
for r in a.runs:
    lab, p = r.split('=', 1); runs[lab] = F.analyse(p, a.t_from)
md = '# fret hold QA\n\nTargets = the cast chord (project qa.fret.cast) for every run, so "before" shows how far the old hand is from that chord.\n\n' + F.table(runs) + '\n'
print(md)
if a.out:
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    open(a.out + '.md', 'w').write(md); json.dump(runs, open(a.out + '.json', 'w'), indent=1)
