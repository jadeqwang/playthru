"""run all QA plugins on one pose file -> result dict; markdown report; side-by-side compare"""
import json, os, time
from . import posefmt as PF
from . import plugins as PL
from .plugins import core


def run(path, cfg, t0=None, t1=None):
    T0 = time.time(); mods = PL.load(cfg); d = PF.load(path)
    chars, props = core.prepare(d, t0, t1)
    R = {'file': os.path.abspath(path), 'format': d['format'], 'source': d.get('source'), 'config': d.get('config'), 'ground_y': d.get('ground_y'),
         'characters': {}, 'thresholds': core.TH, 'thresholds_file': cfg.thresholds_path, 'project': cfg.project_path,
         'window': [t0, t1], 'plugins': [m.KEY for m in mods], 'gate_ignore': cfg.T.get('gate_ignore', [])}
    ctx = {'cfg': cfg, 'window': (t0, t1), 'path': path}
    for C in chars:
        r = {}
        for m in mods:
            if hasattr(m, 'per_character'):
                try: r.update(m.per_character(C, chars, props, d, ctx))
                except Exception as e:
                    if m is core: raise
                    r[f'{m.KEY}_error'] = repr(e)
        R['characters'][C.id] = r
    for m in mods:
        if hasattr(m, 'scene'):
            try: R.update(m.scene(chars, props, d, ctx))
            except Exception as e:
                if m is core: raise
                R[getattr(m, 'RESULT_KEY', m.KEY) + '_error'] = repr(e)
    R['elapsed_s'] = round(time.time() - T0, 2)
    return R


def md(R, cfg):
    L = []
    for m in PL.load(cfg):
        if hasattr(m, 'md'):
            try: L += m.md(R, cfg) if m is core else m.md(R)
            except Exception as e: L.append(f'{m.KEY} section error {e!r}')
    return '\n'.join(L) + '\n'


def compare(paths, cfg):
    Rs = [json.load(open(p)) for p in paths]; labs = [r.get('config') or os.path.basename(r['file']) for r in Rs]
    L = ['# QA side-by-side: ' + ' vs '.join(labs), '']
    for m in PL.load(cfg):
        if hasattr(m, 'compare_rows'): L += m.compare_rows(Rs, labs)
    return '\n'.join(L) + '\n'


def status_table(R):
    """flat {item: status} used by verdict comparisons (tests, CI gates)"""
    out = {}
    for cid, r in R['characters'].items():
        for k, v in r.items():
            if isinstance(v, dict) and 'status' in v: out[f'{cid}.{k}'] = v['status']
    for k in ('b_characters', 'b_props'):
        for kk, v in (R.get(k) or {}).items():
            out[f'{k}.{kk}'] = v.get('status')
    for k in ('g_guitar', 'h_mesh', 'i_gait', 'j_fret'):
        for kk, v in (R.get(k) or {}).items():
            if isinstance(v, dict): out[f'{k}.{kk}'] = v.get('status')
            for kkk, vv in (v.items() if isinstance(v, dict) else []):
                if isinstance(vv, dict) and 'status' in vv: out[f'{k}.{kk}.{kkk}'] = vv['status']
    return out
