"""Load a character config (cast/character.schema.json): defaults merged, paths resolved relative to the config file's folder.

Pure python (runs inside Blender's python and plain python3). Used by prep.py, rig.py, hair_variants.py, build.py.

    from charcfg import load
    cfg = load('chars/char_a.json')      # cfg['out'], cfg['prep_blend'], ... are absolute paths now
"""
import json, os

# generic algorithm defaults (one place; a character config overrides any of them)
DEFAULTS = {
    'prep': {'faces': 120000, 'weld': True, 'weld_dist': 2e-5, 'renders': True},
    # landmark refinement
    'r_arm': 0.07, 'r_wrist': 0.05, 'r_knee': 0.09, 'r_ankle': 0.08, 'r_torso': 0.12, 'ankle_frac': 0.3,
    'hand_perp': 0.055, 'finger_curl': 0.25,
    # heat weights
    'voxel': 0.006, 'heat_scale': 20.0, 'proxy_faces': 80000,
    # weight clean-up
    'side_band': 0.02, 'arm_bias': 1.0, 'cut_d': 0.13, 'arm_r_max': 0.09, 'comp_vox': 0.004, 'samp_n': 12, 'hand_r': 0.05,
    'arm_r_in': 0.03, 'arm_r_up': 0.042, 'torso_nx': 0.2, 'torsoish_dz': 0.02, 'sep_mode': 'plane', 'torso_x': 0.18,
    'arm_med': 0.035, 'smooth': 3, 'cut_bridges': True, 'fill_cuts': False,
    'export': {'jpeg': False, 'jpeg_quality': 92},
    'debug_npz': False,
}
PATH_KEYS = ('source', 'texture', 'prep_blend', 'out_blend', 'out', 'work_dir')


def _merge(d, over):
    out = dict(d)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def resolve(base, p):
    if p is None: return None
    p = os.path.expanduser(os.path.expandvars(p))
    return p if os.path.isabs(p) else os.path.normpath(os.path.join(base, p))


def load(path):
    raw = json.load(open(path))
    base = os.path.dirname(os.path.abspath(path))
    cfg = _merge(DEFAULTS, raw)
    cfg['_config'] = os.path.abspath(path); cfg['_base'] = base
    for k in PATH_KEYS:
        if cfg.get(k): cfg[k] = resolve(base, cfg[k])
    cid = cfg.get('id') or os.path.splitext(os.path.basename(path))[0]
    cfg['id'] = cid
    wd = cfg.get('work_dir') or resolve(base, os.path.join('_work', cid))
    cfg['work_dir'] = wd
    cfg.setdefault('prep_blend', os.path.join(wd, 'prep.blend'))
    cfg.setdefault('out_blend', os.path.join(wd, 'rig.blend'))
    if not cfg.get('out'): raise SystemExit(f'{path}: "out" (output glb) is required')
    return cfg


def safe_eval(expr, env):
    """evaluate a config mask / weight expression on numpy arrays. Only `np` and the given arrays are visible (no builtins).
    Configs are trusted project data; this only keeps typos and stray names from reaching python builtins."""
    import numpy as np
    return eval(expr, {'__builtins__': {}, 'np': np}, dict(env))
