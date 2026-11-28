#!/usr/bin/env python3
"""credits.py: print the credit lines a project owes for the motion it uses (run at picture lock; credits are generated, not remembered).

usage: python3 motion/credits.py --picks PROJECT/motion_picks.json [--catalog motion/catalog.example.json] [--catalog MORE.json]
                                 [--format text|md|json] [--include-analysis]
Picks (playthru-motion-picks-v1): {"picks": [{"clip": "<catalog id>", "use": "picture"|"analysis", "for": "...", ...}],
                                   "extra_credits": [{"credit": "...", "licence": "...", "what": "..."}]}
  use "picture" (default) = the motion is in the video -> credit required; "analysis" = only used to measure / calibrate (listed only
  with --include-analysis, as an acknowledgement). Unknown clip ids are an error (exit 1): add them to a catalog first.
One line per distinct credit (dataset), clips grouped under it; extra_credits (e.g. generated-motion services) appended.
"""
import argparse, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--picks', required=True); ap.add_argument('--catalog', action='append')
    ap.add_argument('--format', default='text', choices=['text', 'md', 'json']); ap.add_argument('--include-analysis', action='store_true')
    a = ap.parse_args()
    clips, ds = {}, {}
    for cp in a.catalog or [os.path.join(HERE, 'catalog.example.json')]:
        C = json.load(open(cp)); ds.update(C['datasets']); clips.update({c['id']: c for c in C['clips']})
    P = json.load(open(a.picks)); picks = P['picks'] if isinstance(P, dict) else P
    unknown = [p['clip'] if isinstance(p, dict) else p for p in picks if (p['clip'] if isinstance(p, dict) else p) not in clips]
    if unknown: sys.exit('unknown clip ids (not in any catalog): ' + ', '.join(unknown))
    groups = {}
    for p in picks:
        p = {'clip': p} if isinstance(p, str) else p
        use = p.get('use', 'picture')
        if use == 'analysis' and not a.include_analysis: continue
        c = clips[p['clip']]; d = ds.get(c['dataset'], {})
        key = (c['credit'], use)
        g = groups.setdefault(key, {'credit': c['credit'], 'licence': c['licence'], 'dataset': d.get('name', c['dataset']),
                                    'homepage': d.get('homepage'), 'use': use, 'clips': [],
                                    'unverified': (d.get('verification', {}).get('status') != 'verified')})
        if p['clip'] not in g['clips']: g['clips'].append(p['clip'])
    out = sorted(groups.values(), key=lambda g: (g['use'] != 'picture', g['dataset']))
    extra = P.get('extra_credits', []) if isinstance(P, dict) else []
    if a.format == 'json':
        print(json.dumps({'credits': out, 'extra_credits': extra}, indent=1, ensure_ascii=False)); return
    for g in out:
        tag = '' if g['use'] == 'picture' else ' [analysis only: acknowledgement]'
        warn = '  (LICENCE WORDING UNVERIFIED: check before shipping)' if g['unverified'] else ''
        if a.format == 'md': print(f'- {g["credit"]}{tag}{warn}  \n  <small>{g["licence"]}; clips: {", ".join(g["clips"])}</small>')
        else: print(f'{g["credit"]}{tag}{warn}')
    for e in extra:
        print(('- ' if a.format == 'md' else '') + e['credit'])


if __name__ == '__main__':
    main()
