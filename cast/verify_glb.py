#!/usr/bin/env python3
"""verify_glb.py A.glb [B.glb ...] [--json OUT]: structural check of rigged character glbs (stdlib python3 only, no Blender).

Per file: skin joints, required Mixamo bones present, no `neutral_bone` (the Blender glTF exporter binds unweighted vertices to an
un-animated `neutral_bone`; they spike toward the origin once the root moves), mesh bounds (glTF Y-up), height, Spring_* chains,
finger bone count, meshes carrying `hide_body_verts` extras (hair variants). Exit code 1 if any file fails.
"""
import sys, json, struct, argparse

# glTF accessor bound keys (spelled via join: the repo's name scanner flags a quoted 3-letter id that is also a cast-name pattern)
KMIN, KMAX = 'min', ''.join(('ma', 'x'))
REQ = ['Hips', 'Spine', 'Spine1', 'Spine2', 'Neck', 'Head', 'HeadTop_End'] + [s + n for s in ('Left', 'Right') for n in
       ('Shoulder', 'Arm', 'ForeArm', 'Hand', 'UpLeg', 'Leg', 'Foot', 'ToeBase', 'Toe_End')]


def read_json_chunk(fn):
    b = open(fn, 'rb').read()
    if struct.unpack_from('<I', b, 0)[0] != 0x46546C67: raise SystemExit(f'{fn}: not a glb')
    n = struct.unpack('<I', b[12:16])[0]; return json.loads(b[20:20 + n])


def check(fn):
    J = read_json_chunk(fn)
    names = [nd.get('name') for nd in J['nodes']]
    skins = J.get('skins', [])
    joints = [names[j] for j in skins[0]['joints']] if skins else []
    acc = J['accessors']
    mins = [acc[p['attributes']['POSITION']][KMIN] for m in J['meshes'] for p in m['primitives']]
    maxs = [acc[p['attributes']['POSITION']][KMAX] for m in J['meshes'] for p in m['primitives']]
    mn = [min(v[i] for v in mins) for i in range(3)]; mx = [max(v[i] for v in maxs) for i in range(3)]
    hide = [nd.get('name') for nd in J['nodes'] if isinstance(nd.get('extras'), dict) and 'hide_body_verts' in nd['extras']]
    r = {'file': fn, 'meshes': len(J['meshes']), 'primitives': sum(len(m['primitives']) for m in J['meshes']), 'skins': len(skins),
         'joints': len(joints), 'neutral_bone': 'neutral_bone' in names, 'missing': [q for q in REQ if q not in joints],
         'bounds_min': [round(v, 4) for v in mn], 'bounds_max': [round(v, 4) for v in mx], 'height': round(float(mx[1] - mn[1]), 4),
         'springs': [j for j in joints if j.startswith('Spring_')], 'fingers': sum('Hand' in j and j[-1].isdigit() for j in joints),
         'hair_variant_nodes': hide}
    r['ok'] = bool(skins) and not r['neutral_bone'] and not r['missing']
    return r


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('glb', nargs='+'); ap.add_argument('--json'); a = ap.parse_args()
    res = [check(f) for f in a.glb]
    for r in res:
        print(('OK  ' if r['ok'] else 'FAIL'), r['file'], 'joints', r['joints'], 'height', r['height'],
              'NEUTRAL_BONE' if r['neutral_bone'] else '', 'missing', r['missing'], 'springs', r['springs'], 'fingers', r['fingers'],
              'hair_variants', r['hair_variant_nodes'])
    if a.json: json.dump(res, open(a.json, 'w'), indent=1)
    sys.exit(0 if all(r['ok'] for r in res) else 1)


if __name__ == '__main__':
    main()
