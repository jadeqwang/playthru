#!/usr/bin/env python3
"""playthru review: local A/B review pages (file://) from a JSON spec, with switchable variants, a version label and cache-busting.

One page = one directory holding review.json (the spec), index.html (generated), lib/abswitch.js and media/ (version-suffixed
copies or hard links of the clips, so an old browser cache never shows a stale clip). Never hand-edit index.html: change the
spec with the commands below and rebuild. Replaces ad-hoc per-round page_patch scripts.

  review.py new <page_dir> --title "T" [--note "html"] [--blind] [--group ID[:Label]] [VARIANT ...]
  review.py add-version <page_dir> --group ID[:Label] VARIANT [VARIANT ...] [--default] [--qa report.md] [--qa-json r.json]
                         [--note "what changed"] [--version V]       # bumps the page version, re-links media, rebuilds
  review.py add-section <page_dir> --title "T" (--md file.md | --html file.html | --img a.png ...) [--version V]
  review.py build <page_dir>                                          # regenerate from review.json
  review.py check <page_dir> [--browser]                              # media present; --browser: headless Chrome via puppeteer-core
VARIANT = id=path/to/clip.mp4[:Label]    (paths relative to the current directory or absolute)
Versions: default YYYY-MM-DD + letter (a, b, ...), bumped on every add-*; shown fixed top-right and in the stage corner label.
Keys on the page: V / 1-9 switch variants of the current group, G next group, space play/pause, R restart (all keep the playhead).
"""
import argparse, datetime, hashlib, html, json, os, re, shutil, string, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
SPEC = 'review.json'
FORMAT = 'playthru-review-v1'


# ------------------------------------------------------------------ spec
def load(page):
    return json.load(open(os.path.join(page, SPEC)))


def save(page, S):
    json.dump(S, open(os.path.join(page, SPEC), 'w'), indent=1, ensure_ascii=False)


def next_version(old=None, today=None):
    today = today or datetime.date.today().isoformat()
    if old and old.startswith(today):
        suf = old[len(today):]
        if suf and all(c in string.ascii_lowercase for c in suf):
            n = 0
            for c in suf: n = n * 26 + (ord(c) - 96)
            n += 1; s = ''
            while n: n, r = divmod(n - 1, 26); s = chr(97 + r) + s
            return today + s
    return today + 'a'


def parse_variant(s):
    m = re.match(r'^([A-Za-z0-9_\-]+)=(.+?)(?::([^:/\\]+))?$', s)
    if not m: sys.exit(f'bad VARIANT {s!r}: use id=path.mp4[:Label]')
    return {'id': m.group(1), 'src': os.path.abspath(os.path.expanduser(m.group(2))), 'label': m.group(3) or m.group(1)}


def group_of(S, gspec):
    gid, _, glab = gspec.partition(':')
    for g in S['groups']:
        if g['id'] == gid:
            if glab: g['title'] = glab
            return g
    g = {'id': gid, 'title': glab or gid, 'variants': []}; S['groups'].append(g); return g


# ------------------------------------------------------------------ media
def link_media(page, S):
    """media/<group>_<variant>_<version><ext>: hard link (same filesystem) else copy; drop media no longer referenced"""
    md = os.path.join(page, 'media'); os.makedirs(md, exist_ok=True); keep = set()
    for g in S['groups']:
        for v in g['variants']:
            ext = os.path.splitext(v['src'])[1].lower() or '.mp4'
            vid = hashlib.sha1(f"{S['version']}/{g['id']}/{v['id']}".encode()).hexdigest()[:6] if S.get('blind') else v['id']   # blind: neutral names
            name = f"{g['id']}_{vid}_{S['version']}{ext}"; dst = os.path.join(md, name); keep.add(name)
            if not os.path.exists(dst):
                if not os.path.exists(v['src']):
                    # source gone (scratch cleaned up): carry the page's existing copy forward instead of losing it
                    old = sorted(f for f in os.listdir(md) if f.startswith(f"{g['id']}_{vid}_") and f.endswith(ext))
                    if not old: print(f"MISSING {v['src']}", file=sys.stderr); continue
                    print(f"source missing, keeping page copy media/{old[-1]} for {v['src']}", file=sys.stderr)
                    os.link(os.path.join(md, old[-1]), dst)
                else:
                    try: os.link(v['src'], dst)
                    except OSError: shutil.copyfile(v['src'], dst)
            v['file'] = 'media/' + name
    for s in S.get('sections', []):
        for i, im in enumerate(s.get('imgs', [])):
            ext = os.path.splitext(im['src'])[1].lower(); name = f"sec_{s['id']}_{i}_{S['version']}{ext}"; dst = os.path.join(md, name); keep.add(name)
            if not os.path.exists(dst) and os.path.exists(im['src']):
                try: os.link(im['src'], dst)
                except OSError: shutil.copyfile(im['src'], dst)
            im['file'] = 'media/' + name
    for f in os.listdir(md):
        if f not in keep and not S.get('keep_old_media'): os.remove(os.path.join(md, f))


# ------------------------------------------------------------------ html helpers
def md2html(md):
    """markdown -> html: tables (PASS / WARN / FAIL coloured), headings, bullet lists, paragraphs; enough for QA reports"""
    out = []; tbl = []; lst = []

    def col(c):
        c = html.escape(c.strip().replace('**', ''))
        for w, cl in (('FAIL', 'f'), ('WARN', 'w'), ('PASS', 'p')): c = c.replace(w, f'<b class="{cl}">{w}</b>')
        return re.sub(r'`([^`]+)`', r'<code>\1</code>', c)

    def flush():
        nonlocal tbl, lst
        if tbl:
            rows = [r for r in tbl if not re.match(r'^\|[\s\-:|]+\|?$', r)]
            o = ['<div class="tw"><table>']
            for i, r in enumerate(rows):
                tag = 'th' if i == 0 else 'td'; o.append('<tr>' + ''.join(f'<{tag}>{col(c)}</{tag}>' for c in r.strip().strip('|').split('|')) + '</tr>')
            out.append('\n'.join(o + ['</table></div>'])); tbl = []
        if lst: out.append('<ul>' + ''.join(f'<li>{col(x)}</li>' for x in lst) + '</ul>'); lst = []

    for line in md.splitlines():
        if line.startswith('|'): tbl.append(line); continue
        if re.match(r'^\s*- ', line): lst.append(re.sub(r'^\s*- ', '', line)); continue
        flush()
        m = re.match(r'^(#{1,4})\s+(.*)', line)
        if m: out.append(f'<h{len(m.group(1)) + 2}>{col(m.group(2))}</h{len(m.group(1)) + 2}>')
        elif line.strip(): out.append(f'<p>{col(line)}</p>')
    flush()
    return '\n'.join(out)


def qa_badge(path):
    """count FAIL / WARN statuses anywhere in a QA result json (playthru qa/run.py output)"""
    try: R = json.load(open(path))
    except Exception: return None
    ign = tuple(R.get('gate_ignore', []))
    cnt = {'FAIL': 0, 'WARN': 0}; fails = []

    def walk(x, p):
        if isinstance(x, dict):
            st = x.get('status')
            if st in cnt and not p.startswith(ign) and not any(isinstance(v, dict) and v.get('status') in cnt for v in x.values()):
                cnt[st] += 1
                if st == 'FAIL': fails.append(p)
            for k, v in x.items(): walk(v, f'{p}.{k}' if p else k)
    for k in ('characters', 'b_characters', 'b_props', 'g_guitar', 'h_mesh', 'i_gait', 'j_fret'):
        walk(R.get(k) or {}, k)
    return {'fail': cnt['FAIL'], 'warn': cnt['WARN'], 'fails': fails[:40]}


CSS = '''body{background:#141414;color:#ddd;font:15px/1.45 system-ui,sans-serif;margin:16px auto;max-width:1240px;padding:0 12px}
h1{font-size:20px}h2{font-size:17px;margin-top:26px;border-top:1px solid #333;padding-top:12px}h3,h4,h5,h6{font-size:15px}
.stage{width:100%;max-width:1200px;aspect-ratio:16/9;background:#000}video{width:100%;height:100%;object-fit:contain;background:#000}
button{font:14px system-ui;margin:3px 4px 3px 0;padding:5px 11px;background:#2a2a2a;color:#eee;border:1px solid #555;border-radius:3px;cursor:pointer}
button[aria-pressed=true]{background:#f2c230;color:#111}.ver{position:fixed;right:10px;top:8px;z-index:99;background:#f2c230;color:#111;padding:2px 8px;font-weight:600;border-radius:2px}
.row{margin:6px 0}.note{color:#aaa;font-size:13px}.badge{font-size:12px;padding:1px 6px;border-radius:2px;margin-left:4px}.bf{background:#c0392b;color:#fff}.bw{background:#d68910;color:#111}.bp{background:#1e8449;color:#fff}
.tw{overflow-x:auto}table{border-collapse:collapse;font-size:13px;margin:6px 0}td,th{border:1px solid #444;padding:3px 7px;vertical-align:top}b.f{color:#ff6b5b}b.w{color:#f5b041}b.p{color:#58d68d;font-weight:400}
details{margin:6px 0}summary{cursor:pointer;color:#f2c230}img.sheet{max-width:100%}code{color:#cfc}'''


def build(page):
    S = load(page); link_media(page, S); save(page, S)
    os.makedirs(os.path.join(page, 'lib'), exist_ok=True); shutil.copyfile(os.path.join(HERE, 'lib', 'abswitch.js'), os.path.join(page, 'lib', 'abswitch.js'))
    V = S['version']; e = html.escape
    groups = [g for g in S['groups'] if g['variants']]
    gbtn = ''.join(f'<button class="g" data-g="{e(g["id"])}">{e(g["title"])}</button>' for g in groups) if len(groups) > 1 else ''
    info = {}
    for g in groups:
        for v in g['variants']:
            b = qa_badge(v['qa_json']) if v.get('qa_json') else None
            info[f"{g['id']}/{v['id']}"] = {'label': v['label'], 'file': v.get('file'), 'note': v.get('note', ''), 'qa': b}
    sec = []
    qa_md = [(g, v) for g in groups for v in g['variants'] if v.get('qa_md') and os.path.exists(v['qa_md'])]
    if qa_md:
        sec.append('<h2>QA per variant</h2>' + ''.join(
            f'<details><summary>{e(g["title"])} / {e(v["label"])}' + (lambda b: f' <span class="badge {"bf" if b["fail"] else "bw" if b["warn"] else "bp"}">{b["fail"]} FAIL, {b["warn"]} WARN</span>' if b else '')(info[f"{g['id']}/{v['id']}"]['qa']) +
            f'</summary>{md2html(open(v["qa_md"]).read())}</details>' for g, v in qa_md))
    for s in S.get('sections', []):
        body = ''
        if s.get('md') and os.path.exists(s['md']): body = md2html(open(s['md']).read())
        elif s.get('html') and os.path.exists(s['html']): body = open(s['html']).read()
        body += ''.join(f'<img class="sheet" src="{e(im["file"])}?v={e(V)}" alt="{e(im.get("alt", ""))}">' for im in s.get('imgs', []) if im.get('file'))
        sec.append(f'<h2>{e(s["title"])}</h2>{body}')
    hist = ''.join(f'<li><b>{e(h["version"])}</b> {e(h["what"])}</li>' for h in reversed(S.get('history', [])))
    doc = f'''<!doctype html><html><head><meta charset="utf-8"><title>{e(S["title"])} {e(V)}</title><style>{CSS}</style></head><body>
<div class="ver" id="ver">{e(V)}</div>
<h1>{e(S["title"])}</h1>{('<p class="note">' + S["note"] + '</p>') if S.get("note") else ''}
<p class="note">Keys: <b>V</b> / <b>1-9</b> switch version (keeps the playhead), <b>G</b> next group, <b>space</b> play/pause, <b>R</b> restart.{' Blind: labels are shuffled per page load; press reveal after you decide.' if S.get('blind') else ''}</p>
<div class="row">{gbtn}</div><div class="row" id="vb"></div><div class="row note" id="vnote"></div>
<div class="stage" id="stage"></div>
{''.join(sec)}
<h2>Versions of this page</h2><ul class="note">{hist}</ul>
<script src="lib/abswitch.js?v={e(V)}"></script>
<script>
const V={json.dumps(V)}, BLIND={json.dumps(bool(S.get('blind')))};
const G={json.dumps([{'id': g['id'], 'title': g['title'], 'def': next((v['id'] for v in g['variants'] if v.get('default')), g['variants'][0]['id']), 'vs': [v['id'] for v in g['variants']]} for g in groups])};
const INFO={json.dumps(info)};
const ab=ABSwitch.create({{stage:document.getElementById('stage'),version:V}}); const el={{}};
for(const g of G){{ let vs=g.vs.slice(); if(BLIND){{ for(let i=vs.length-1;i>0;i--){{const j=Math.floor(Math.random()*(i+1));[vs[i],vs[j]]=[vs[j],vs[i]];}} g.vs=vs; }}
  vs.forEach((vid,k)=>{{ const v=document.createElement('video'); v.controls=true; v.loop=true; v.muted=false; v.setAttribute('src',INFO[g.id+'/'+vid].file);
    el[g.id+'/'+vid]=v; ab.add(v, BLIND? (g.title+' '+String.fromCharCode(88+k>90?65+k:88+k)) : (g.title+' / '+INFO[g.id+'/'+vid].label)); }}); }}
let gi=G.length-1, vi=Math.max(0,G[gi].vs.indexOf(G[gi].def));  // open on the newest group
const lab=(g,vid,k)=> BLIND? String.fromCharCode(88+k>90?65+k:88+k) : INFO[g.id+'/'+vid].label;
function draw(){{ const g=G[gi]; const vb=document.getElementById('vb'); vb.innerHTML='';
  g.vs.forEach((vid,k)=>{{ const b=document.createElement('button'); b.setAttribute('aria-pressed',k===vi); const q=INFO[g.id+'/'+vid].qa;
    b.innerHTML=(k+1)+' '+lab(g,vid,k)+(q&&!BLIND?` <span class="badge ${{q.fail?'bf':q.warn?'bw':'bp'}}">${{q.fail}}F ${{q.warn}}W</span>`:''); b.onclick=()=>{{vi=k;go();}}; vb.appendChild(b); }});
  if(BLIND){{ const r=document.createElement('button'); r.textContent='reveal'; r.onclick=()=>{{document.getElementById('vnote').textContent=g.vs.map((v,k)=>lab(g,v,k)+' = '+INFO[g.id+'/'+v].label).join(', ');}}; vb.appendChild(r); }}
  document.querySelectorAll('button.g').forEach(b=>b.setAttribute('aria-pressed',b.dataset.g===g.id));
  if(!BLIND) document.getElementById('vnote').textContent=INFO[g.id+'/'+g.vs[vi]].note||''; }}
function go(o){{ draw(); return ab.show(el[G[gi].id+'/'+G[gi].vs[vi]],o); }}
document.querySelectorAll('button.g').forEach(b=>b.onclick=()=>{{gi=G.findIndex(g=>g.id===b.dataset.g); vi=Math.max(0,G[gi].vs.indexOf(G[gi].def)); go();}});
ab.start(el[G[gi].id+'/'+G[gi].vs[vi]]); draw();
ab.bindKeys(()=>{{vi=(vi+1)%G[gi].vs.length; go();}});
document.addEventListener('keydown',ev=>{{ if(ev.repeat||ev.ctrlKey||ev.metaKey||ev.altKey||/INPUT|TEXTAREA|SELECT/.test(ev.target.tagName))return;
  if(/^[1-9]$/.test(ev.key)&&+ev.key<=G[gi].vs.length){{vi=+ev.key-1;go();}}
  else if(ev.key==='g'||ev.key==='G'){{gi=(gi+1)%G.length; vi=Math.max(0,G[gi].vs.indexOf(G[gi].def)); go();}}
  else if(ev.key==='r'||ev.key==='R'){{ab.jump(0);}} }});
</script></body></html>
'''
    open(os.path.join(page, 'index.html'), 'w').write(doc)
    print('page', os.path.abspath(os.path.join(page, 'index.html')), 'version', V)


def check(page, browser=False):
    S = load(page); bad = 0
    for g in S['groups']:
        for v in g['variants']:
            f = os.path.join(page, v.get('file') or '')
            if not v.get('file') or not os.path.exists(f): print('missing media', g['id'], v['id'], v.get('file')); bad += 1
    if not os.path.exists(os.path.join(page, 'index.html')): print('no index.html'); bad += 1
    print(f"static check: {sum(len(g['variants']) for g in S['groups'])} variants, {bad} problems")
    if browser:
        r = subprocess.run(['node', os.path.join(HERE, 'lib', 'pagecheck.mjs'), os.path.abspath(os.path.join(page, 'index.html'))])
        bad += r.returncode != 0
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); sp = ap.add_subparsers(dest='cmd', required=True)
    n = sp.add_parser('new'); n.add_argument('page'); n.add_argument('--title', required=True); n.add_argument('--note'); n.add_argument('--blind', action='store_true')
    n.add_argument('--group', default='main:clips'); n.add_argument('variants', nargs='*'); n.add_argument('--version')
    a = sp.add_parser('add-version'); a.add_argument('page'); a.add_argument('--group', required=True); a.add_argument('variants', nargs='+')
    a.add_argument('--default', action='store_true'); a.add_argument('--qa'); a.add_argument('--qa-json'); a.add_argument('--note'); a.add_argument('--version')
    s = sp.add_parser('add-section'); s.add_argument('page'); s.add_argument('--title', required=True); s.add_argument('--md'); s.add_argument('--html')
    s.add_argument('--img', nargs='*', default=[]); s.add_argument('--version')
    b = sp.add_parser('build'); b.add_argument('page')
    c = sp.add_parser('check'); c.add_argument('page'); c.add_argument('--browser', action='store_true')
    x = ap.parse_args()
    if x.cmd == 'new':
        os.makedirs(x.page, exist_ok=True)
        if os.path.exists(os.path.join(x.page, SPEC)): sys.exit(f'{x.page} already has {SPEC}: use add-version')
        S = {'format': FORMAT, 'title': x.title, 'note': x.note or '', 'blind': x.blind, 'version': x.version or next_version(), 'groups': [], 'sections': [], 'history': []}
        g = group_of(S, x.group); g['variants'] += [parse_variant(v) for v in x.variants]
        if g['variants']: g['variants'][0]['default'] = True
        S['history'].append({'version': S['version'], 'what': 'page created: ' + ', '.join(v['label'] for v in g['variants'])})
        save(x.page, S); build(x.page); return 0
    if x.cmd == 'add-version':
        S = load(x.page); g = group_of(S, x.group); new = [parse_variant(v) for v in x.variants]
        for v in new:
            if x.qa: v['qa_md'] = os.path.abspath(x.qa)
            if x.qa_json: v['qa_json'] = os.path.abspath(x.qa_json)
            if x.note: v['note'] = x.note
            g['variants'] = [w for w in g['variants'] if w['id'] != v['id']] + [v]
        if x.default or not any(w.get('default') for w in g['variants']):
            for w in g['variants']: w['default'] = (w['id'] == new[-1]['id'])
        S['version'] = x.version or next_version(S['version'])
        S['history'].append({'version': S['version'], 'what': f"{g['title']}: + " + ', '.join(v['label'] for v in new) + (f" ({x.note})" if x.note else '') + (' [default]' if x.default else '')})
        save(x.page, S); build(x.page); return 0
    if x.cmd == 'add-section':
        S = load(x.page); sid = re.sub(r'[^a-z0-9]+', '_', x.title.lower()).strip('_') or f"s{len(S['sections'])}"
        sec = {'id': sid, 'title': x.title, 'md': os.path.abspath(x.md) if x.md else None, 'html': os.path.abspath(x.html) if x.html else None,
               'imgs': [{'src': os.path.abspath(i)} for i in x.img]}
        S['sections'] = [q for q in S['sections'] if q['id'] != sid] + [sec]
        S['version'] = x.version or next_version(S['version']); S['history'].append({'version': S['version'], 'what': f'section: {x.title}'})
        save(x.page, S); build(x.page); return 0
    if x.cmd == 'build': build(x.page); return 0
    if x.cmd == 'check': return check(x.page, x.browser)


if __name__ == '__main__':
    sys.exit(main())
