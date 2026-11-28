#!/usr/bin/env python3
"""timemap.py: beat-fit a mocap take to a song. Song time -> take time map (playthru-timemap-v1) for motion/retarget.py --song.

The take's foot strikes (onsets of planted runs in its contact flags) are snapped onto the song's beat grid through a monotone cubic
(Fritsch-Carlson) warp, starting at song time `start` (take t=0) and stepping every `grid` beats; strikes that would need a playback
rate outside `rate` are skipped (the warp interpolates across them). Optional flights: each airborne run of the take (>= air_min_frames
with no contact) plays at a constant rate over `air` seconds, landing where the beat warp puts the take's landing; crouch-bottom /
absorb-bottom knots are added before and after (push / absorb s), and the timemap asks retarget.py for the ballistic jump plan.

All song timing comes from project data: the beat grid file and the numbers in a config json or on the command line. Nothing about any
particular song lives in this file.

usage:
  python3 motion/timemap.py --beats BEATS.json --take TAKE.json --start 12.0 --song-range 11.5 18.0 --out TM.json
         [--end 17.6] [--grid 1] [--rate 0.6 1.7] [--hz 120] [--fade 0.3] [--flights [--air 0.40 --push 0.17 --absorb 0.12]]
         [--marks MARKS.json] [--signal NAME=FILE.json ...] [--clip NAME]
  python3 motion/timemap.py --config TM_CFG.json [overrides]       (same keys as the long options, '-' -> '_')

Beat grid (project data, e.g. <project>/song/beats.json), any of:
  {"beats": [0.52, 1.03, ...]}  |  {"beats": [{"t": 0.52}, ...]}  |  {"beat_grid": {"beats": [{"t": ...}]}}
Take: playthru-take-v1 (see motion/README.md): fps, P [F][22][3], contact {L,R: {flag: [F]}}.
Signals: a json list (or {"values": [...]}) of per-take-frame values; written resampled on the output `song` table.
Pure python3 (no numpy).
"""
import argparse, json, math, os, sys


# ------------------------------------------------------------------ beat grid
def load_beats(path):
    d = json.load(open(path))
    b = d.get('beats') if isinstance(d, dict) else d
    if b is None and isinstance(d, dict) and 'beat_grid' in d: b = d['beat_grid']['beats']
    if not b: raise SystemExit(f'{path}: no beats found')
    return [float(x['t'] if isinstance(x, dict) else x) for x in b]


class Grid:
    def __init__(self, beats): self.B = beats
    def beat(self, i):
        B = self.B; n = len(B)
        if i <= 0: return B[0] + i * (B[1] - B[0])
        if i >= n - 1: return B[n - 1] + (i - (n - 1)) * (B[n - 1] - B[n - 2])
        k = math.floor(i); f = i - k; return B[k] + f * (B[k + 1] - B[k])
    def at(self, t):
        B = self.B; n = len(B)
        if t <= B[0]: return (t - B[0]) / (B[1] - B[0])
        if t >= B[n - 1]: return n - 1 + (t - B[n - 1]) / (B[n - 1] - B[n - 2])
        lo, hi = 0, n - 1
        while hi - lo > 1:
            m = (lo + hi) >> 1
            if B[m] <= t: lo = m
            else: hi = m
        return lo + (t - B[lo]) / (B[lo + 1] - B[lo])


def jsround(x): return math.floor(x + 0.5)


# ------------------------------------------------------------------ warp
def monotone(K):
    n = len(K); d = [(K[i + 1][1] - K[i][1]) / (K[i + 1][0] - K[i][0]) for i in range(n - 1)]; m = [0.0] * n
    m[0] = d[0]; m[n - 1] = d[n - 2]
    for i in range(1, n - 1): m[i] = 0 if d[i - 1] * d[i] <= 0 else (d[i - 1] + d[i]) / 2
    for i in range(n - 1):
        if d[i] == 0: m[i] = m[i + 1] = 0; continue
        a = m[i] / d[i]; b = m[i + 1] / d[i]; s = a * a + b * b
        if s > 9: t = 3 / math.sqrt(s); m[i] = t * a * d[i]; m[i + 1] = t * b * d[i]
    def f(x):
        if x <= K[0][0]: return K[0][1] + m[0] * (x - K[0][0])
        if x >= K[n - 1][0]: return K[n - 1][1] + m[n - 1] * (x - K[n - 1][0])
        i = 0
        while x > K[i + 1][0]: i += 1
        h = K[i + 1][0] - K[i][0]; t = (x - K[i][0]) / h; t2 = t * t; t3 = t2 * t
        return (2 * t3 - 3 * t2 + 1) * K[i][1] + (t3 - 2 * t2 + t) * h * m[i] + (-2 * t3 + 3 * t2) * K[i + 1][1] + (t3 - t2) * h * m[i + 1]
    return f


def strikes_from_contacts(flags, fps):
    """onsets of planted runs, both feet, sorted: [{'foot': 'L'|'R', 't': take seconds}]"""
    out = []
    for sd in ('L', 'R'):
        f = flags[sd]
        for i in range(1, len(f)):
            if f[i] and not f[i - 1]: out.append({'foot': sd, 't': i / fps})
    return sorted(out, key=lambda s: s['t'])


def runs(flags):
    out = []; i = 0; n = len(flags)
    while i < n:
        if flags[i]:
            j = i
            while j + 1 < n and flags[j + 1]: j += 1
            out.append((i, j)); i = j
        i += 1
    return out


def beat_warp(strikes, G, tA, tEnd, grid, rate):
    K = [[tA, 0.0]]; tPrev = tA; bPrev = -1e9; used = []
    for s in strikes:
        tn = tPrev + (s['t'] - K[-1][1])
        b = jsround(G.at(tn) / grid) * grid
        if b <= bPrev: b = bPrev + grid
        tb = G.beat(b)
        r = (s['t'] - K[-1][1]) / (tb - K[-1][0]) if tb != K[-1][0] else 1e9
        if r < rate[0] or r > rate[1] or tb <= K[-1][0] + 0.12: continue
        if tb > tEnd + 0.4: break
        K.append([tb, s['t']]); tPrev = tb; bPrev = b; used.append({'foot': s['foot'], 'take': round(s['t'], 4), 'song': round(tb, 4), 'beat': b})
    L = K[-1]; K.append([L[0] + 1, L[1] + 1])
    return {'f': monotone(K), 'K': K, 'used': used}


def flight_warp(W, air, height, fps, o):
    """constant-rate flights over o.air s (landing where the warp puts it), crouch / absorb knots from the pelvis height track"""
    N = len(air)
    def inv(f, u, lo, hi):
        for _ in range(60):
            m = (lo + hi) / 2
            if f(m) < u: lo = m
            else: hi = m
        return (lo + hi) / 2
    for i0, i1 in [r for r in runs(air) if r[1] - r[0] + 1 >= o.air_min_frames]:
        u0 = i0 / fps; u1 = (i1 + 1) / fps; f0 = W['f']; tL = inv(f0, u1, o.start - 5, o.end + 10); T = o.air; t0 = tL - T
        ib = i0 - 1
        for i in range(i0 - 1, max(0, i0 - 1 - jsround(0.35 * fps)) - 1, -1):
            if height[i] < height[ib]: ib = i
        ia = min(N - 1, i1 + 1)
        for i in range(i1 + 1, min(N - 1, i1 + 1 + jsround(0.25 * fps)) + 1):
            if air[i]: break
            if height[i] < height[ia]: ia = i
        ub = ib / fps; ua = ia / fps; tb = t0 - o.push; ta = tL + o.absorb
        K = [k for k in W['K'] if (k[0] < tb - 0.08 or k[0] > ta + 0.08) and (k[1] < ub or k[1] > ua)]
        K += [[tb, ub], [t0, u0], [tL, u1], [ta, ua]]; K.sort(key=lambda k: k[0])
        g = monotone(K)
        W['f'] = (lambda g, t0, tL, u0, u1, T: (lambda t: u0 + (u1 - u0) * (t - t0) / T if t0 <= t <= tL else g(t)))(g, t0, tL, u0, u1, T)
        W['K'] = K
        W.setdefault('flights', []).append({'take': [round(u0, 4), round(u1, 4)], 'song': [round(t0, 4), round(tL, 4)],
                                            'crouch_bottom': {'take': round(ub, 4), 'song': round(tb, 4)},
                                            'absorb_bottom': {'take': round(ua, 4), 'song': round(ta, 4)}, 'rate': round((u1 - u0) / T, 4)})
    return W


def build(o):
    G = Grid(load_beats(o.beats))
    T = json.load(open(o.take)); fps = float(T['fps']); N = len(T['P'])
    flags = {s: [bool(x) for x in T['contact'][s]['flag']] for s in ('L', 'R')}
    s0, s1 = o.song_range; end = o.end if o.end is not None else s1; o.end = end
    W = beat_warp(strikes_from_contacts(flags, fps), G, o.start, end, o.grid, o.rate)
    if o.flights:
        air = [not flags['L'][i] and not flags['R'][i] for i in range(N)]
        W = flight_warp(W, air, [p[0][1] for p in T['P']], fps, o)
    tmax = (N - 1) / fps
    tau = lambda t: max(0.0, min(tmax, W['f'](t)))
    n = int(round((s1 - s0) * o.hz)) + 1
    ts = [round(s0 + i / o.hz, 6) for i in range(n)]
    taus = [round(tau(t), 5) if t >= o.start else 0.0 for t in ts]
    def inv(u):
        lo, hi = o.start - 1, end + 3
        for _ in range(60):
            m = (lo + hi) / 2
            if W['f'](m) < u: lo = m
            else: hi = m
        return (lo + hi) / 2
    cont = {}
    for sd, side in (('L', 'left'), ('R', 'right')):
        iv = []
        for a, b in runs(flags[sd]):
            ua, ub = a / fps, (b + 1) / fps
            ta = o.start if a == 0 else inv(ua); tb = 1e9 if b >= N - 1 else inv(ub)
            if tb <= s0 or ta >= s1: continue
            iv.append([round(max(s0, ta), 4), round(min(s1, tb), 4), round(ua, 4), round(ub, 4)])
        cont[side] = iv
    out = {
        'format': 'playthru-timemap-v1', 'clip': o.clip or os.path.splitext(os.path.basename(o.take))[0],
        'take': os.path.basename(o.take), 'take_fps': fps, 'take_frames': N, 'take_dur': round(tmax, 5),
        'usage': 'take_t = interp(song_t, song, take_t) (linear on this table); before tA take_t = 0 (hold frame 0; blend in from your own '
                 'idle over fade_in)',
        'song_range': [s0, s1], 'rate': o.hz, 'tA': o.start, 'fade_in': [o.start, round(o.start + o.fade, 4)],
        'params': {'grid': o.grid, 'rate_band': list(o.rate), 'end': end},
        'knots': [[round(k[0], 5), round(k[1], 5)] for k in W['K']],
        'knots_note': 'monotone cubic (Fritsch-Carlson) through knots, linear extrapolation; inside flights take_t is linear',
        'beats_used': W['used'], 'song': ts, 'take_t': taus,
        'contacts': cont, 'contacts_note': '[song_start, song_end, take_start, take_end] per planted run',
    }
    if W.get('flights'):
        out['flights'] = W['flights']; out['jump_plan'] = True
        if o.jump: out['jump'] = o.jump
    if o.marks: out['marks'] = json.load(open(o.marks))
    for spec in o.signal or []:
        name, path = spec.split('=', 1); v = json.load(open(path)); v = v['values'] if isinstance(v, dict) else v
        def at(u, v=v):
            f = max(0.0, min(len(v) - 1, u * fps)); i = min(len(v) - 2, int(math.floor(f))); return v[i] + (v[i + 1] - v[i]) * (f - i)
        out.setdefault('signals', {})[name] = [round(at(u), 5) for u in taus]
    return out


def parse(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--config'); ap.add_argument('--beats'); ap.add_argument('--take'); ap.add_argument('--out'); ap.add_argument('--clip')
    ap.add_argument('--start', type=float, help='song time at which take t=0 plays (tA)')
    ap.add_argument('--song-range', dest='song_range', type=float, nargs=2); ap.add_argument('--end', type=float)
    ap.add_argument('--grid', type=float); ap.add_argument('--rate', type=float, nargs=2); ap.add_argument('--hz', type=float)
    ap.add_argument('--fade', type=float); ap.add_argument('--flights', action='store_true', default=None)
    ap.add_argument('--air', type=float); ap.add_argument('--push', type=float); ap.add_argument('--absorb', type=float)
    ap.add_argument('--air-min-frames', dest='air_min_frames', type=int)
    ap.add_argument('--marks'); ap.add_argument('--signal', action='append')
    o = ap.parse_args(argv)
    D = {'grid': 1, 'rate': [0.6, 1.7], 'hz': 120.0, 'fade': 0.3, 'flights': False, 'air': 0.40, 'push': 0.17, 'absorb': 0.12,
         'air_min_frames': 8, 'jump': None, 'end': None, 'clip': None, 'marks': None, 'signal': None}
    if o.config:
        C = json.load(open(o.config)); base = os.path.dirname(os.path.abspath(o.config))
        for k in ('beats', 'take', 'out', 'marks'):
            if C.get(k) and not os.path.isabs(C[k]): C[k] = os.path.join(base, C[k])
        if C.get('signal'): C['signal'] = [s.split('=', 1)[0] + '=' + os.path.join(base, s.split('=', 1)[1]) for s in C['signal']]
        D.update(C)
    for k, v in vars(o).items():
        if v is not None and k != 'config': D[k] = v
    miss = [k for k in ('beats', 'take', 'out', 'start', 'song_range') if D.get(k) is None]
    if miss: ap.error('missing: ' + ', '.join(miss))
    return argparse.Namespace(**D)


if __name__ == '__main__':
    o = parse()
    tm = build(o)
    os.makedirs(os.path.dirname(os.path.abspath(o.out)), exist_ok=True)
    json.dump(tm, open(o.out, 'w'), separators=(',', ':'))
    print(tm['clip'], 'tA', tm['tA'], 'beats', ' '.join('%s%.2f>%.2f' % (u['foot'], u['take'], u['song']) for u in tm['beats_used']),
          '| take_t at end = %.3f' % tm['take_t'][-1], '| flights', tm.get('flights', []))
