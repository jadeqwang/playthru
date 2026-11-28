#!/usr/bin/env python3
"""playthru QA: automatic "uncanny motion" checks on a bakeoff-pose-v1 file (any engine). See qa/README.md.
usage: run.py <pose.json> [--project DIR|FILE] [--thresholds FILE] [--from T0 --to T1] [--out prefix]   -> prefix.md + prefix.json
       run.py --compare a.json b.json ... [--project ...] --out prefix                                 -> side-by-side prefix.md
       run.py --gate prefix.json   exit 1 if any FAIL (for render scripts: 'no review before QA passes or failures are listed')
"""
import argparse, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from playthru_qa.config import Config
from playthru_qa import runner


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('pose', nargs='*'); ap.add_argument('--out'); ap.add_argument('--project'); ap.add_argument('--thresholds')
    ap.add_argument('--from', dest='t0', type=float); ap.add_argument('--to', dest='t1', type=float)
    ap.add_argument('--compare', nargs='+'); ap.add_argument('--gate')
    a = ap.parse_args(); cfg = Config.load(a.project, a.thresholds)
    if a.gate:
        R = json.load(open(a.gate)); ign = tuple(s + '.' for s in R.get('gate_ignore', cfg.T.get('gate_ignore', [])))
        bad = {k: v for k, v in runner.status_table(R).items() if v == 'FAIL' and not k.startswith(ign)}
        for k in sorted(bad): print('FAIL', k)
        return 1 if bad else 0
    if a.compare:
        out = a.out or 'qa_compare'; open(out + '.md', 'w').write(runner.compare(a.compare, cfg)); print('wrote', out + '.md'); return 0
    for p in a.pose:
        R = runner.run(p, cfg, a.t0, a.t1)
        out = a.out or os.path.join('out', 'qa', os.path.basename(p).split('.')[0])
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        json.dump(R, open(out + '.json', 'w'), indent=1, default=lambda o: o.tolist() if hasattr(o, 'tolist') else str(o))
        open(out + '.md', 'w').write(runner.md(R, cfg)); print('wrote', out + '.md', f"({R['elapsed_s']} s)")
    return 0


if __name__ == '__main__':
    sys.exit(main())
