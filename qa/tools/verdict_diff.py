#!/usr/bin/env python3
"""compare the verdicts (every status field) of two QA result JSONs, e.g. a reference run of an older checker vs this one.
usage: verdict_diff.py ref.json new.json [--values]   exit 1 if any common status differs
--values also diffs every numeric leaf (relative 1e-9) of the common sections"""
import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from playthru_qa.runner import status_table


def leaves(x, p=''):
    if isinstance(x, dict):
        for k, v in x.items(): yield from leaves(v, f'{p}.{k}' if p else k)
    elif isinstance(x, list):
        for i, v in enumerate(x): yield from leaves(v, f'{p}[{i}]')
    else: yield p, x


def main():
    a, b = json.load(open(sys.argv[1])), json.load(open(sys.argv[2]))
    sa, sb = status_table(a), status_table(b); common = sorted(set(sa) & set(sb))
    diff = [(k, sa[k], sb[k]) for k in common if sa[k] != sb[k]]
    print(f'verdicts: {len(common)} common, {len(diff)} differ; only in ref {len(set(sa) - set(sb))}, only in new {len(set(sb) - set(sa))}')
    for k, x, y in diff: print(f'  DIFF {k}: {x} -> {y}')
    nd = 0
    if '--values' in sys.argv:
        skip = ('file', 'elapsed_s', 'thresholds', 'thresholds_file', 'project', 'window', 'plugins', 'clip')
        la = {k: v for k, v in leaves({k: v for k, v in a.items() if k not in skip})}; lb = {k: v for k, v in leaves({k: v for k, v in b.items() if k not in skip})}
        for k in sorted(set(la) & set(lb)):
            x, y = la[k], lb[k]
            if k.endswith('.clip') or k.endswith('.glb'): continue
            if isinstance(x, (int, float)) and isinstance(y, (int, float)) and not isinstance(x, bool):
                if abs(x - y) > 1e-9 * max(1, abs(x)): nd += 1; print(f'  VAL {k}: {x} -> {y}') if nd <= 20 else None
            elif x != y: nd += 1; print(f'  VAL {k}: {x!r} -> {y!r}') if nd <= 20 else None
        print(f'values: {len(set(la) & set(lb))} common leaves, {nd} differ')
    return 1 if diff or nd else 0


if __name__ == '__main__':
    sys.exit(main())
