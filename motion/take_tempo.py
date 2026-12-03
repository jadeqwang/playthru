#!/usr/bin/env python3
"""take_tempo.py: lock a dance take onto a song's beat grid (time-scale + phase + small per-accent snaps) and write it in song time.

Why: a dance capture has its own tempo (or none: many captures are danced without music). Played at its own speed over a song it
drifts off the beat after a bar, which reads as "not dancing". Here the take's ACCENTS (moments where the body arrives and stops:
minima of the summed body-relative speed of the chosen joints, i.e. hits / poses / foot plants) are found, then one constant rate and
start phase are searched so as many accents as possible land on the beats (or on every n-th beat), within a rate band around 1.
Optionally (--snap) each accent left within `dev` seconds of a beat is then pinned onto it by a monotone piecewise-linear time warp whose
local rate stays inside the band, so the hits land exactly while the motion between them keeps its own timing.

usage: take_tempo.py --take SRC.json --out OUT.json --src-from S0 [--src-to S1] --song-from T0 --song-to T1 --beats t t t ...
                     [--rate-range 0.8 1.25] [--per-beat 1] [--joints L_Wrist,R_Wrist,L_Ankle,R_Ankle] [--snap 0.08] [--fps 60]
                     [--report R.json]
  --per-beat k: song beats per accent the search aims for (1 = an accent on every beat, 2 = every other beat, 0.5 = on the 8ths).
  --src-from: the search keeps the source start within one accent period after S0 (the phase); the source must cover the song span.
Output: the same take format (P, Q, contact flags, ...) resampled at --fps with t0 = T0 (song time), + "tempo": {rate, src_from,
  accents (song t), on_beat_ms (per accent distance to the nearest target beat, ms)}.
"""
import json, argparse, numpy as np


def accents(P, names, fps, joints, a, b):
    R = P - P[:, :1]; v = np.zeros(len(P))
    for j in joints:
        x = R[:, names.index(j)]; v += np.linalg.norm(np.gradient(x, axis=0), axis=1) * fps
    w = np.hanning(max(3, int(0.1 * fps)) | 1); v = np.convolve(v, w / w.sum(), 'same')
    t = np.arange(len(P)) / fps; m = (t >= a) & (t <= b); thr = np.percentile(v[m], 50)
    out = []
    for i in range(1, len(v) - 1):
        if m[i] and v[i] < v[i - 1] and v[i] <= v[i + 1] and v[i] < thr:
            if out and (i - out[-1]) / fps < 0.18:
                if v[i] < v[out[-1]]: out[-1] = i
            else: out.append(i)
    # accent strength = how much faster the body moved just before arriving (a hit, not a drift)
    st = [float(np.max(v[max(0, i - int(0.25 * fps)):i + 1]) - v[i]) for i in out]
    return np.array(out) / fps, np.array(st), v


def nlerp(q0, q1, u):
    d = np.sum(q0 * q1, -1, keepdims=True); q1 = np.where(d < 0, -q1, q1); q = q0 * (1 - u) + q1 * u
    return q / np.linalg.norm(q, axis=-1, keepdims=True)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--take', required=True); ap.add_argument('--out', required=True)
    ap.add_argument('--src-from', type=float, required=True); ap.add_argument('--src-to', type=float)
    ap.add_argument('--song-from', type=float, required=True); ap.add_argument('--song-to', type=float, required=True)
    ap.add_argument('--beats', type=float, nargs='+', required=True); ap.add_argument('--rate-range', type=float, nargs=2, default=[0.8, 1.25])
    ap.add_argument('--per-beat', type=float, default=1.0); ap.add_argument('--joints', default='L_Wrist,R_Wrist,L_Ankle,R_Ankle')
    ap.add_argument('--snap', type=float, default=0.0); ap.add_argument('--fps', type=float, default=60.0); ap.add_argument('--report')
    a = ap.parse_args()
    T = json.load(open(a.take)); fps = T['fps']; P = np.array(T['P'], float); Q = np.array(T['Q'], float); n = len(P)
    dur = (n - 1) / fps; s1 = min(a.src_to if a.src_to is not None else dur, dur); span = a.song_to - a.song_from
    hits, strength, _ = accents(P, T['names'], fps, a.joints.split(','), a.src_from, s1)
    bt = np.array(sorted(a.beats)); bp = float(np.median(np.diff(bt)))
    if a.per_beat >= 1: tg = bt[::int(round(a.per_beat))] if a.per_beat > 1 else bt
    else: k = int(round(1 / a.per_beat)); tg = np.sort(np.concatenate([bt[:-1] + (bt[1:] - bt[:-1]) * i / k for i in range(k)] + [bt[-1:]]))
    tg = tg[(tg >= a.song_from - 0.5) & (tg <= a.song_to + 0.5)]
    sig = 0.25 * bp * min(a.per_beat, 1.0)
    best = None
    for r in np.linspace(a.rate_range[0], a.rate_range[1], 181):
        need = span * r
        for o in np.arange(a.src_from, min(a.src_from + 2.0 * bp * max(a.per_beat, 1) * r, s1 - need) + 1e-9, 1.0 / fps):
            if o + need > s1 + 1e-6: break
            m = (hits >= o) & (hits <= o + need)
            if m.sum() < 2: continue
            ts = a.song_from + (hits[m] - o) / r; d = np.min(np.abs(ts[:, None] - tg[None, :]), 1)
            sc = float(np.sum(strength[m] * np.exp(-(d / sig) ** 2)) / max(np.sum(strength[m]), 1e-6)) - 0.15 * abs(np.log(r))
            if best is None or sc > best[0]: best = (sc, r, o)
    if best is None: raise SystemExit('take_tempo: the source span is too short for the song span at the allowed rates')
    sc, r, o = best
    # song time -> source time: constant rate, then optional snaps (pins) of accents onto beats
    pins = [(a.song_from, o)]
    m = (hits >= o) & (hits <= o + span * r); ts = a.song_from + (hits[m] - o) / r; hs = hits[m]
    if a.snap > 0:
        for tsong, hsrc in zip(ts, hs):
            j = int(np.argmin(np.abs(tg - tsong))); d = tg[j] - tsong
            if abs(d) <= a.snap and a.song_from + 0.05 < tg[j] < a.song_to - 0.05 and tg[j] > pins[-1][0] + 0.05:
                pins.append((float(tg[j]), float(hsrc)))
    pins.append((a.song_to, o + span * r))
    # enforce the rate band between pins (drop a pin that would need a local rate outside it)
    keep = [pins[0]]
    for p in pins[1:]:
        lr = (p[1] - keep[-1][1]) / max(p[0] - keep[-1][0], 1e-6)
        if a.rate_range[0] * 0.95 <= lr <= a.rate_range[1] * 1.05 or p is pins[-1]: keep.append(p)
    pins = keep; pt = np.array([p[0] for p in pins]); ps = np.array([p[1] for p in pins])
    tt = a.song_from + np.arange(int(round(span * a.fps)) + 1) / a.fps; src = np.clip(np.interp(tt, pt, ps), 0, dur)
    f = src * fps; i0 = np.clip(np.floor(f).astype(int), 0, n - 1); i1 = np.clip(i0 + 1, 0, n - 1); u = (f - i0)[:, None, None]
    P2 = P[i0] * (1 - u) + P[i1] * u; Q2 = nlerp(Q[i0], Q[i1], u)
    near = np.clip(np.round(f).astype(int), 0, n - 1)
    out = dict(T); out['fps'] = a.fps; out['t0'] = a.song_from; out['P'] = P2.round(5).tolist(); out['Q'] = Q2.round(6).tolist()
    if 'contact' in T:
        out['contact'] = {s: {k2: (np.array(v)[near].tolist() if isinstance(v, list) and len(v) == n else v) for k2, v in T['contact'][s].items()} for s in T['contact']}
    if isinstance(T.get('visible'), list) and len(T['visible']) == n: out['visible'] = np.array(T['visible'])[near].tolist()
    out.pop('ground_track', None)
    acc = a.song_from + 0.0 + np.interp(hs, ps, pt) - a.song_from if len(hs) else np.array([])
    on = [round(float(np.min(np.abs(tg - x))) * 1000) for x in acc]
    out['tempo'] = {'rate': round(float(r), 4), 'src_from': round(float(o), 4), 'score': round(sc, 3), 'pins': [[round(x, 4), round(y, 4)] for x, y in pins],
                    'accents_song_t': [round(float(x), 3) for x in acc], 'on_beat_ms': on}
    json.dump(out, open(a.out, 'w'))
    rep = {'rate': out['tempo']['rate'], 'src_from': out['tempo']['src_from'], 'score': out['tempo']['score'], 'accents': len(on),
           'on_beat_ms_median': float(np.median(on)) if on else None, 'pins': len(pins) - 2}
    if a.report: json.dump(out['tempo'] | rep, open(a.report, 'w'), indent=1)
    print('TAKE_TEMPO', json.dumps(rep))


if __name__ == '__main__':
    main()
