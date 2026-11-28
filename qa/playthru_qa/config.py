"""QA configuration: the one calibrated thresholds file (qa/thresholds.json) + per-project settings.

Project settings come from the project's playthru.project.json, section "qa" (all optional):
  "qa": {
    "thresholds": {<same nesting as thresholds.json: values to override>},
    "plugins":    ["relative/or/absolute/path/my_check.py", ...],      # extra plugins (see plugins/__init__.py)
    "disable":    ["gait", ...],                                        # plugin keys to skip
    "mesh":   {"glb": "assets/characters/{id}.glb", "anim_glob": "assets/anim/{id}_*_song.glb"},
    "guitar": {"arm_checks_from_s": 12.0},                             # arm ergonomics only after this song time (null = all)
    "fret":   {"guitars": "data/fret/guitars.json", "chords": "data/fret/chords.json", "cast": "data/fret/cast.json", "from_s": null},
    "gait":   {"characters": ["char_a"], "windows": {"char_a": [[t0, t1]]}}   # which characters / windows are ordinary walking
  }
Paths in the project file are relative to the project directory.
"""
import copy, json, os

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_THRESHOLDS = os.path.abspath(os.path.join(HERE, '..', 'thresholds.json'))


def _merge(a, b):
    for k, v in b.items():
        if isinstance(v, dict) and isinstance(a.get(k), dict): _merge(a[k], v)
        else: a[k] = v
    return a


class Config:
    def __init__(self, thresholds=None, project=None, project_dir=None):
        self.thresholds_path = thresholds or DEFAULT_THRESHOLDS
        self.T = json.load(open(self.thresholds_path))
        self.project_path = project
        self.project_dir = project_dir or (os.path.dirname(os.path.abspath(project)) if project else os.getcwd())
        self.P = json.load(open(project)) if project else {}
        self.qa = copy.deepcopy(self.P.get('qa', {}))
        if self.qa.get('thresholds'): _merge(self.T, self.qa['thresholds'])

    @classmethod
    def load(cls, project=None, thresholds=None):
        """project: a playthru.project.json file or a directory containing one"""
        if project and os.path.isdir(project): project = os.path.join(project, 'playthru.project.json')
        return cls(thresholds, project)

    def th(self, section):
        """threshold section with [warn, fail] lists turned into tuples (as the checks expect)"""
        return {k: (tuple(v) if isinstance(v, list) and len(v) == 2 and all(isinstance(x, (int, float)) for x in v) else v)
                for k, v in self.T.get(section, {}).items() if not k.startswith('_')}

    def section(self, name):
        return self.qa.get(name, {}) or {}

    def path(self, p):
        if p is None: return None
        p = os.path.expanduser(p)
        return p if os.path.isabs(p) else os.path.join(self.project_dir, p)

    def summary(self):
        return {'thresholds_file': self.thresholds_path, 'project': self.project_path,
                'overrides': self.qa.get('thresholds') or {}}
