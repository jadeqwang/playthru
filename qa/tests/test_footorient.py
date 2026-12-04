"""synthetic self-test of playthru_qa.footorient: a still squat passes, a rattling foot fails flutter, a planted foot turning out fails swing,
a smooth fast turn does not count as flutter."""
import os, sys, numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from playthru_qa import footorient as fo


def legs(F, yawL, yawR, pitchL=None):
    t = np.arange(F)
    J = {'L_Hip': np.tile([0.1, 0.9, 0], (F, 1)), 'R_Hip': np.tile([-0.1, 0.9, 0], (F, 1)),
         'L_Knee': np.tile([0.12, 0.5, 0.08], (F, 1)), 'R_Knee': np.tile([-0.12, 0.5, 0.08], (F, 1)),
         'L_Ankle': np.tile([0.1, 0.08, 0], (F, 1)), 'R_Ankle': np.tile([-0.1, 0.08, 0], (F, 1))}
    pl = np.zeros(F) if pitchL is None else pitchL
    J['L_Toe'] = J['L_Ankle'] + 0.14 * np.stack([np.sin(yawL) * np.cos(pl), -np.sin(pl), np.cos(yawL) * np.cos(pl)], 1)
    J['R_Toe'] = J['R_Ankle'] + 0.14 * np.stack([-np.sin(yawR), np.zeros(F), np.cos(yawR)], 1)
    return J


def run():
    F = 90; z = np.zeros(F)
    ok = fo.check(legs(F, z + 0.2, z + 0.2), 30.0)
    assert ok['verdict'] == 'PASS', ok
    rattle = np.radians(10) * (np.arange(F) % 2 * 2 - 1) * (np.abs(np.arange(F) - 45) < 10)
    bad = fo.check(legs(F, z + 0.2 + rattle, z + 0.2), 30.0)
    assert bad['feet']['L']['verdict']['flutter'] == 'FAIL', bad['feet']['L']
    turn = np.radians(np.clip((np.arange(F) - 30) * 6.0, 0, 75))
    sw = fo.check(legs(F, z + turn, z), 30.0)
    assert sw['feet']['L']['verdict']['swing'] == 'FAIL' and sw['feet']['L']['flutter_deg'] < 3, sw['feet']['L']
    print('footorient OK')


if __name__ == '__main__':
    run()
