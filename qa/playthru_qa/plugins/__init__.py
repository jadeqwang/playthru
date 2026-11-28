"""QA plugin registry.

A plugin is a module with:
  KEY          short name ('core', 'guitar', ...; used by qa.disable in the project file)
  RESULT_KEY   optional top-level result key for scene() output (errors go to RESULT_KEY + '_error')
  configure(cfg)                                   optional: read thresholds / project settings (playthru_qa.config.Config)
  per_character(C, chars, props, doc, ctx) -> dict optional: merged into R['characters'][C.id]
  scene(chars, props, doc, ctx) -> dict            optional: merged into R (top level)
  md(R, cfg) -> [lines]                            optional: report section (core writes the summary first)
  compare_rows(Rs, labels) -> [lines]              optional: rows for `run.py --compare`
Order = BUILTIN order, then the project's qa.plugins (file paths). ctx is a dict shared by all plugins of one run
(e.g. core puts ctx['soles'][id] for later plugins).
"""
import importlib, importlib.util, os

BUILTIN = ['core', 'guitar', 'mesh', 'gait', 'fret']


def load(cfg):
    mods = []
    off = set(cfg.qa.get('disable', []) or [])
    for name in BUILTIN:
        m = importlib.import_module(f'{__name__}.{name}')
        if getattr(m, 'KEY', name) not in off: mods.append(m)
    for p in cfg.qa.get('plugins', []) or []:
        fp = cfg.path(p); spec = importlib.util.spec_from_file_location(f'playthru_qa_ext_{os.path.basename(fp)[:-3]}', fp)
        m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
        if getattr(m, 'KEY', None) not in off: mods.append(m)
    for m in mods:
        if hasattr(m, 'configure'): m.configure(cfg)
    return mods
