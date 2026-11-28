#!/usr/bin/env python3
"""fal_call.py: call a fal.ai endpoint (e.g. image-to-3D for a character mesh, image edit for an A-pose reference).

*** PAID CALL. *** Default is a DRY RUN: prints the request and the listed price, spends nothing. Add --run to submit.

usage:
  fal_call.py ENDPOINT NAME PRICE_USD '{"json": "args", "image_url": "@path/to/local.png"}' --out DIR [--run]
              [--ledger FILE] [--cap USD]
  "@path" argument values are uploaded first (only with --run). Results: DIR/NAME/{request.json,result.json,<files>}.
  Downloaded files are untrusted third-party data: keep them outside the repo, open them with python -I / sandboxed tools.

Key: env FAL_KEY, else a line FAL_KEY=... in ~/.config/fal/env (read at runtime, never printed, never written anywhere).
Ledger: every submitted call is appended to a JSON ledger (default ~/.cache/playthru/fal_ledger.json) with its listed price; --cap
refuses a call that would take the ledger total above the cap. Needs `pip install fal-client` for --run.
"""
import argparse, json, os, sys, time, urllib.request
from pathlib import Path


def load_key():
    if os.environ.get('FAL_KEY'): return True
    p = Path.home() / '.config' / 'fal' / 'env'
    if p.exists():
        for line in p.read_text().splitlines():
            line = line.strip()
            if line.startswith('export '): line = line[7:]
            if line.startswith('FAL_KEY='):
                os.environ['FAL_KEY'] = line.split('=', 1)[1].strip().strip('"').strip("'")
                return True
    return False


def ledger_update(path, fn):
    path.parent.mkdir(parents=True, exist_ok=True)
    L = json.loads(path.read_text()) if path.exists() else {'runs': [], 'total_usd': 0.0}
    fn(L); L['total_usd'] = round(sum(r.get('price_usd', 0.0) for r in L['runs']), 4)
    tmp = path.with_suffix('.tmp'); tmp.write_text(json.dumps(L, indent=1)); tmp.replace(path)
    return L


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('endpoint'); ap.add_argument('name'); ap.add_argument('price', type=float); ap.add_argument('args')
    ap.add_argument('--out', required=True, help='output root (outside the repo)')
    ap.add_argument('--run', action='store_true', help='actually submit (PAID); default is a dry run')
    ap.add_argument('--ledger', default=str(Path.home() / '.cache' / 'playthru' / 'fal_ledger.json'))
    ap.add_argument('--cap', type=float, default=None, help='refuse if the ledger total would exceed this (USD)')
    a = ap.parse_args()
    args = json.loads(a.args); rdir = Path(a.out).expanduser() / a.name; ledger = Path(a.ledger).expanduser()
    if not a.run:
        print(f'DRY RUN (no call, $0): {a.endpoint} listed ${a.price:.3f} -> {rdir}')
        print(json.dumps(args, indent=1)); print('add --run to submit (paid).'); return
    if (rdir / 'result.json').exists(): sys.exit(f'{rdir} already has a result (pick a new NAME)')
    if a.cap is not None:
        tot = json.loads(ledger.read_text()).get('total_usd', 0.0) if ledger.exists() else 0.0
        if tot + a.price > a.cap: sys.exit(f'cap: ledger total ${tot:.3f} + ${a.price:.3f} > cap ${a.cap:.3f}')
    if not load_key(): sys.exit('no FAL_KEY in the environment or ~/.config/fal/env')
    import fal_client
    rdir.mkdir(parents=True, exist_ok=True)
    def upl(v):
        if isinstance(v, str) and v.startswith('@'): return fal_client.upload_file(os.path.expanduser(v[1:]))
        if isinstance(v, list): return [upl(x) for x in v]
        return v
    args = {k: upl(v) for k, v in args.items()}
    (rdir / 'request.json').write_text(json.dumps({'endpoint': a.endpoint, 'arguments': args, 'listed_price_usd': a.price}, indent=1))
    entry = {'name': a.name, 'endpoint': a.endpoint, 'price_usd': a.price, 'status': 'submitted', 'at': time.strftime('%Y-%m-%d %H:%M:%S')}
    ledger_update(ledger, lambda L: L['runs'].append(entry))
    def mark(**kw):
        def f(L):
            for r in reversed(L['runs']):
                if r.get('name') == a.name and r.get('status') == 'submitted': r.update(**kw); break
        return ledger_update(ledger, f)
    t0 = time.time()
    try:
        h = fal_client.submit(a.endpoint, arguments=args)
        print('submitted', a.endpoint, h.request_id, flush=True)
        for _ in h.iter_events(with_logs=False, interval=4.0): pass
        res = h.get()
    except Exception as e:
        mark(status=f'error {str(e)[:200]}', price_usd=0.0); raise
    dt = time.time() - t0
    (rdir / 'result.json').write_text(json.dumps(res, indent=1))
    files = []
    def walk(o, path=''):
        if isinstance(o, dict):
            if isinstance(o.get('url'), str) and o['url'].startswith('http'): files.append((path, o))
            for k, v in o.items(): walk(v, f'{path}.{k}' if path else k)
        elif isinstance(o, list):
            for i, v in enumerate(o): walk(v, f'{path}[{i}]')
    walk(res); seen = set()
    for path, f in files:
        if f['url'] in seen: continue
        seen.add(f['url'])
        ext = os.path.splitext(f.get('file_name') or f['url'].split('?')[0])[1] or '.bin'
        fn = rdir / (path.replace('.', '_').replace('[', '_').replace(']', '') + ext)
        with urllib.request.urlopen(urllib.request.Request(f['url'], headers={'User-Agent': 'generic-client'})) as r, open(fn, 'wb') as w:
            w.write(r.read())
        print('saved', fn, fn.stat().st_size)
    L = mark(status='done', seconds=round(dt, 1))
    print(f'done {a.name} {dt:.0f}s ${a.price} ledger total ${L["total_usd"]}')


if __name__ == '__main__':
    main()
