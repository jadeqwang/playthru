"""synthetic bakeoff-pose-v1 fixture: one procedural stick-figure character walking in place-forward at 120 Hz (no assets).
make(path, pop_at=None): writes the file; pop_at = song time where the left hand jumps 15 cm for one sample (a planted glitch)."""
import json
import numpy as np

J = ['Hips', 'Spine', 'Spine1', 'Spine2', 'Neck', 'Head', 'HeadTop_End'] + [f'{s}{n}' for s in ('Left', 'Right') for n in
     ('Shoulder', 'Arm', 'ForeArm', 'Hand', 'HandMiddle1', 'UpLeg', 'Leg', 'Foot', 'ToeBase', 'Toe_End')]
PAR = {'Hips': None, 'Spine': 'Hips', 'Spine1': 'Spine', 'Spine2': 'Spine1', 'Neck': 'Spine2', 'Head': 'Neck', 'HeadTop_End': 'Head'}
for s in ('Left', 'Right'):
    PAR.update({f'{s}Shoulder': 'Spine2', f'{s}Arm': f'{s}Shoulder', f'{s}ForeArm': f'{s}Arm', f'{s}Hand': f'{s}ForeArm', f'{s}HandMiddle1': f'{s}Hand',
                f'{s}UpLeg': 'Hips', f'{s}Leg': f'{s}UpLeg', f'{s}Foot': f'{s}Leg', f'{s}ToeBase': f'{s}Foot', f'{s}Toe_End': f'{s}ToeBase'})


def pose(t):
    v = 0.8; x = v * t; ph = 2 * np.pi * t * 0.9
    P = {'Hips': [0, 0.95 + 0.01 * np.cos(2 * ph), x]}
    for n, dy in (('Spine', 0.1), ('Spine1', 0.2), ('Spine2', 0.32), ('Neck', 0.5), ('Head', 0.56), ('HeadTop_End', 0.75)):
        P[n] = [0, P['Hips'][1] + dy, x]
    for k, s in enumerate(('Left', 'Right')):
        sx = 0.18 if s == 'Left' else -0.18; sw = np.sin(ph + np.pi * k); y0 = P['Hips'][1]
        P[f'{s}Shoulder'] = [sx * 0.4, y0 + 0.45, x]; P[f'{s}Arm'] = [sx, y0 + 0.45, x]
        P[f'{s}ForeArm'] = [sx, y0 + 0.17, x - 0.08 * sw]; P[f'{s}Hand'] = [sx, y0 - 0.08, x - 0.1 * sw + 0.08]
        P[f'{s}HandMiddle1'] = [sx, y0 - 0.16, x - 0.1 * sw + 0.1]
        hx = 0.09 if s == 'Left' else -0.09; P[f'{s}UpLeg'] = [hx, y0 - 0.05, x]
        lift = max(0.0, np.sin(ph + np.pi * k)) * 0.08
        fz = x + 0.25 * np.sin(ph + np.pi * k + np.pi / 2)
        P[f'{s}Foot'] = [hx, 0.08 + lift, fz]; P[f'{s}Leg'] = [hx, 0.5 + lift * 0.5, (fz + x) / 2 + 0.03]
        P[f'{s}ToeBase'] = [hx, 0.02 + lift, fz + 0.14]; P[f'{s}Toe_End'] = [hx, 0.02 + lift, fz + 0.2]
    return [P[n] for n in J]


def make(path, t0=10.0, t1=14.0, pop_at=None):
    t = np.round(np.arange(t0, t1, 1 / 120), 6); pos = np.array([pose(x - t0) for x in t])
    if pop_at is not None:
        i = int(np.argmin(np.abs(t - pop_at))); pos[i, J.index('LeftHand'), 1] += 0.15
    doc = {'format': 'bakeoff-pose-v1', 'source': 'playthru qa/tests/synth.py', 'config': 'synthetic', 'ground_y': 0.0,
           'characters': {'char_a': {'joints': J, 'parents': [PAR[n] for n in J], 't': t.tolist(), 'pos': pos.round(5).tolist(), 'height_m': 1.7}}}
    json.dump(doc, open(path, 'w'))
    return path
