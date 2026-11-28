#!/usr/bin/env python3
"""download.py: fetch catalogued mocap clips into a cache OUTSIDE the repo (never commit motion data).

usage:
  python3 motion/download.py --dataset 100style [--clips 100style.monk_fw,100style.neutral_fw] [--dest DIR] [--catalog FILE]
  python3 motion/download.py --dataset cmu --tags walk --dest DIR
  python3 motion/download.py --clips-from PROJECT_MOTION_PICKS.json            (only the clips a project picked)
  options: --dry-run (list what would be fetched), --force (re-fetch), --list (print the catalog's clips for the dataset)

Default dest: $PLAYTHRU_MOCAP or ~/.cache/playthru/mocap; files land in DEST/<dataset>/<file path from the catalog>. A dest inside a git
work tree is refused unless --allow-repo-dest. Every file is checked: zip members by CRC32, plus sha256 when the catalog has one.
Kinds: zip-range (HTTP range requests into the dataset zip: only the members needed), files (one URL per file, polite delay),
manual (prints the dataset's instructions; accounts / click-through licences are never automated).
A LICENCES.txt with the dataset's licence + credit is written next to the data.
"""
import argparse, hashlib, json, os, subprocess, sys, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import zipget  # noqa: E402

UA = {'User-Agent': 'playthru-downloader/1'}


def sha256(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''): h.update(b)
    return h.hexdigest()


def in_git_tree(p):
    d = os.path.abspath(p)
    while not os.path.isdir(d): d = os.path.dirname(d)
    r = subprocess.run(['git', '-C', d, 'rev-parse', '--is-inside-work-tree'], capture_output=True, text=True)
    return r.returncode == 0 and r.stdout.strip() == 'true'


def picks_ids(path):
    d = json.load(open(path)); P = d.get('picks', d) if isinstance(d, dict) else d
    return [p if isinstance(p, str) else p['clip'] for p in P]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--dataset'); ap.add_argument('--clips'); ap.add_argument('--clips-from'); ap.add_argument('--tags')
    ap.add_argument('--dest', default=os.environ.get('PLAYTHRU_MOCAP') or os.path.join(os.path.expanduser('~'), '.cache', 'playthru', 'mocap'))
    ap.add_argument('--catalog', default=os.path.join(HERE, 'catalog.example.json'))
    ap.add_argument('--dry-run', action='store_true'); ap.add_argument('--force', action='store_true'); ap.add_argument('--list', action='store_true')
    ap.add_argument('--allow-repo-dest', action='store_true')
    a = ap.parse_args()
    cat = json.load(open(a.catalog)); clips = cat['clips']
    if a.clips_from: want = set(picks_ids(a.clips_from)); clips = [c for c in clips if c['id'] in want]
    if a.clips: want = set(a.clips.split(',')); clips = [c for c in clips if c['id'] in want]
    if a.dataset: clips = [c for c in clips if c['dataset'] == a.dataset]
    if a.tags: tg = set(a.tags.split(',')); clips = [c for c in clips if tg & set(c['tags'])]
    if not clips: sys.exit('no catalogued clips match')
    if a.list:
        for c in clips: print(c['id'], c['file'], ','.join(c['tags']), c.get('pace_spm'), c['licence'])
        return
    dest = os.path.abspath(os.path.expanduser(a.dest))
    if not a.allow_repo_dest and in_git_tree(dest): sys.exit(f'refusing: {dest} is inside a git work tree (mocap data must not be committed)')
    by_ds = {}
    for c in clips: by_ds.setdefault(c['dataset'], []).append(c)
    bad = 0
    for ds, cs in by_ds.items():
        D = cat['datasets'][ds]; dl = D['download']; root = os.path.join(dest, ds)
        print(f'== {ds}: {D["name"]} | licence {D["licence"]} | credit: {D["credit"]}')
        if dl['kind'] == 'manual':
            print('   manual download:', dl.get('instructions', D['homepage'])); continue
        jobs = []   # (remote name, local path, sha256 or None)
        for c in cs:
            jobs.append((c['file'], os.path.join(root, c['file']), c.get('sha256')))
            for x in c.get('extra_files', []): jobs.append((x, os.path.join(root, x), c.get('extra_sha256', {}).get(x)))
        seen = set(); jobs = [j for j in jobs if not (j[0] in seen or seen.add(j[0]))]
        todo = [j for j in jobs if a.force or not os.path.exists(j[1])]
        print(f'   {len(jobs)} files, {len(todo)} to fetch -> {root}')
        if a.dry_run:
            for j in todo: print('   would fetch', j[0])
            continue
        os.makedirs(root, exist_ok=True)
        with open(os.path.join(root, 'LICENCES.txt'), 'w') as f:
            f.write(f'{D["name"]}\nhomepage: {D["homepage"]}\nlicence: {D["licence"]} {D.get("licence_url", "")}\n')
            if D.get('licence_text'): f.write(f'terms: {D["licence_text"]}\n')
            f.write(f'credit: {D["credit"]}\n')
        ents = zipget.entries(dl['url']) if dl['kind'] == 'zip-range' and todo else None
        for name, path, h in todo:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            if dl['kind'] == 'zip-range':
                if name not in ents: print('   MISSING in archive', name); bad += 1; continue
                n = zipget.get(dl['url'], ents, name, path)
            else:
                url = dl['url_template'].format(file=name)
                with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r: data = r.read()
                tmp = path + '.part'; open(tmp, 'wb').write(data); os.replace(tmp, path); n = len(data)
                time.sleep(dl.get('delay_s', 1.0))
            print('   got', name, n, 'bytes')
        for name, path, h in jobs:
            if not os.path.exists(path): continue
            if h and sha256(path) != h: print('   SHA256 MISMATCH', name); bad += 1
            elif h: print('   sha256 ok', name)
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
