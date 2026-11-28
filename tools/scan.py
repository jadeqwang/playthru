#!/usr/bin/env python3
"""playthru public-repo guard: secrets, project assets, private paths and (optionally) project names.

usage:
  python3 tools/scan.py [all|secrets|assets|paths|names] [--staged] [--deny FILE] [paths...]
    all      = secrets + assets + paths (+ names when a deny list is available)
    --staged = only files staged for commit (pre-commit hook mode)
    --deny   = file with one Python regex per line (add (?i) yourself for case-insensitive) of names that must not appear
               (default: $PLAYTHRU_DENYLIST, else ~/.config/playthru/name_denylist.txt; skipped if absent).
               The deny list lives OUTSIDE the repo on purpose: it names the private projects.
exit code 1 on any finding. stdlib only (runs in CI without installs).

Findings print as  <kind>  <file>:<line>  <rule>  (matched text is masked, never printed in full).
"""
import argparse, os, re, subprocess, sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))

SECRET_RULES = [
    ('private-key', r'-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY'),
    ('aws-access-key', r'\b(?:AKIA|ASIA)[0-9A-Z]{16}\b'),
    ('github-token', r'\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36,}\b|\bgithub_pat_[A-Za-z0-9_]{60,}\b'),
    ('openai-like-key', r'\bsk-(?:proj-|ant-)?[A-Za-z0-9_\-]{20,}\b'),
    ('google-api-key', r'\bAIza[0-9A-Za-z_\-]{35}\b'),
    ('slack-token', r'\bxox[abprs]-[A-Za-z0-9\-]{10,}\b'),
    ('fal-key', r'\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}:[0-9a-f]{32}\b'),
    ('bearer-token', r'(?i)\bbearer\s+[A-Za-z0-9_\-\.=]{24,}'),
    ('assigned-secret', r'(?i)\b(?:api[_-]?key|secret|token|password|passwd|auth)\b["\']?\s*[:=]\s*["\'][A-Za-z0-9_\-\.\/+=]{16,}["\']'),
    ('cloudflare-token-assign', r'(?i)\b(?:CF|CLOUDFLARE)_[A-Z_]*(?:TOKEN|KEY)\s*[:=]\s*["\']?[A-Za-z0-9_\-]{30,}'),
]
SECRET_FILES = re.compile(r'(^|/)(\.env(\..*)?|credentials\.json|.*\.pem|.*\.p12|.*\.key|id_rsa.*|settings\.local\.json|\.netrc)$')

# project assets must not be in the public repo: meshes, renders, audio, video, scenes, archives
ASSET_EXT = {'.glb', '.gltf', '.fbx', '.obj', '.blend', '.blend1', '.vrm', '.bvh', '.npz', '.npy', '.amc', '.asf',
             '.mp3', '.wav', '.flac', '.ogg', '.m4a', '.aac',
             '.mp4', '.mov', '.webm', '.mkv', '.avi', '.gif',
             '.png', '.jpg', '.jpeg', '.webp', '.exr', '.hdr', '.tga', '.psd', '.kra',
             '.zip', '.7z', '.tar', '.gz', '.tgz', '.xz', '.bin'}
# synthetic / CC0 test content may live here (each file must be listed in docs/ATTRIBUTION.md or be generated)
ASSET_ALLOW = re.compile(r'^(qa/tests/fixtures/|review/tests/fixtures/|godot/addons/playthru/.*/icons?/|docs/img/)')
MAX_BYTES = 2_000_000

PATH_RULES = [('home-path', r'/home/[a-z_][a-z0-9_\-]*/'), ('mac-home-path', r'/Users/[A-Za-z][A-Za-z0-9_\-]*/'),
              ('win-home-path', r'[A-Za-z]:\\\\?Users\\\\?[A-Za-z]')]

SKIP_DIRS = {'.git', '__pycache__', '.godot', 'node_modules', '.venv', 'out', '_raw', '_work'}
SELF = os.path.relpath(os.path.abspath(__file__), ROOT)


def files(staged, given):
    if given:
        out = []
        for g in given:
            if os.path.isdir(g):
                for d, ds, fs in os.walk(g):
                    ds[:] = [x for x in ds if x not in SKIP_DIRS]
                    out += [os.path.relpath(os.path.join(d, f), ROOT) for f in fs]
            else: out.append(os.path.relpath(os.path.abspath(g), ROOT))
        return out
    if staged:
        r = subprocess.run(['git', 'diff', '--cached', '--name-only', '--diff-filter=ACMR'], cwd=ROOT, capture_output=True, text=True)
        return [l for l in r.stdout.splitlines() if l]
    out = []
    for d, ds, fs in os.walk(ROOT):
        ds[:] = [x for x in ds if x not in SKIP_DIRS]
        out += [os.path.relpath(os.path.join(d, f), ROOT) for f in fs]
    # untracked-but-ignored files are not published; skip what git ignores
    r = subprocess.run(['git', 'check-ignore', '--stdin'], cwd=ROOT, input='\n'.join(out), capture_output=True, text=True)
    ign = set(r.stdout.splitlines())
    return sorted(f for f in out if f not in ign)


def read_text(rel):
    p = os.path.join(ROOT, rel)
    try:
        b = open(p, 'rb').read()
    except OSError:
        return None
    if b'\0' in b[:4096]: return None
    return b.decode('utf-8', 'replace')


def mask(s):
    s = s.strip()
    return (s[:4] + '…' + f'[{len(s)} chars]') if len(s) > 6 else '…'


def scan_text(fs, rules, kind, skip_self=True):
    bad = []
    comp = [(n, re.compile(r)) for n, r in rules]
    for f in fs:
        if skip_self and f == SELF: continue
        t = read_text(f)
        if t is None: continue
        for i, line in enumerate(t.splitlines(), 1):
            for n, rx in comp:
                m = rx.search(line)
                if m: bad.append((kind, f, i, n, mask(m.group(0))))
    return bad


def scan_secrets(fs):
    bad = [('secret', f, 0, 'secret-like filename', '') for f in fs if SECRET_FILES.search(f)]
    return bad + scan_text(fs, SECRET_RULES, 'secret')


def scan_assets(fs):
    bad = []
    for f in fs:
        ext = os.path.splitext(f)[1].lower()
        if ext in ASSET_EXT and not ASSET_ALLOW.match(f): bad.append(('asset', f, 0, f'media/asset file {ext} outside the fixture allowlist', ''))
        try:
            sz = os.path.getsize(os.path.join(ROOT, f))
        except OSError:
            continue
        if sz > MAX_BYTES: bad.append(('asset', f, 0, f'file > {MAX_BYTES // 1_000_000} MB ({sz} bytes)', ''))
    return bad


def deny_rules(path):
    path = path or os.environ.get('PLAYTHRU_DENYLIST') or os.path.expanduser('~/.config/playthru/name_denylist.txt')
    if not os.path.exists(path): return None, path
    rules = []
    for l in open(path, encoding='utf-8'):
        l = l.strip()
        if l and not l.startswith('#'): rules.append((f'denied name #{len(rules) + 1}', l))
    return rules, path


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('what', nargs='?', default='all', choices=['all', 'secrets', 'assets', 'paths', 'names'])
    ap.add_argument('--staged', action='store_true'); ap.add_argument('--deny'); ap.add_argument('paths', nargs='*')
    a = ap.parse_args(); fs = files(a.staged, a.paths); bad = []
    if a.what in ('all', 'secrets'): bad += scan_secrets(fs)
    if a.what in ('all', 'assets'): bad += scan_assets(fs)
    if a.what in ('all', 'paths'): bad += scan_text(fs, PATH_RULES, 'path')
    if a.what in ('all', 'names'):
        rules, p = deny_rules(a.deny)
        if rules:
            # the copyright holder's name in LICENSE is intentional: exempt only the "Copyright (c) ..." line there
            lic = (read_text('LICENSE') or '').splitlines() if 'LICENSE' in fs else []
            bad += [b for b in scan_text(fs, rules, 'name')
                    if not (b[1] == 'LICENSE' and 0 < b[2] <= len(lic) and lic[b[2] - 1].startswith('Copyright (c)'))]
        elif a.what == 'names': print(f'no deny list at {p}: names scan skipped', file=sys.stderr)
    for k, f, i, n, m in bad: print(f'{k:7s} {f}:{i}  {n}  {m}')
    print(f'scan {a.what}: {len(fs)} files, {len(bad)} findings', file=sys.stderr)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
