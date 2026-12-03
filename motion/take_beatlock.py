#!/usr/bin/env python3
"""take_beatlock.py: lock chosen heel strikes of a locomotion take onto musical beats with a gentle time warp.

Why: a natural gait has its own cadence (walks 90-120 steps/min, runs 130-170). Forcing every step onto the beat grid means playing
the capture at 0.7-1.6x, which changes apparent gravity (rate^2 g) and reads floaty or comic. Locking ONE strike per bar (or per
2 beats) and letting the steps in between keep their natural timing makes the feet feel musical while the gait stays real.

The warp is monotone and smooth (monotone cubic through the knots); between knots the play rate stays inside [1-dev, 1+dev]. Knots:
  - pins (identity: song time t stays t), always kept: segment junctions, cut points, contact events that other layers depend on;
  - locks: for every beat in --beats, the nearest strike (contact start of either foot while the pelvis moves) within --reach
    seconds is moved onto it. Locks that would push a rate outside the band are dropped (largest violation first).
The take is resampled on its own song-time frame grid (t0 + i / fps): P linear, Q normalised lerp, contacts from the nearest frame.

usage: take_beatlock.py --take T.json --out O.json --beats B1 B2 ... [--pin T ...] [--dev 0.12] [--reach 0.3] [--moving 0.35]
                        [--from A --to B] [--report R.json]
  --from/--to: only strikes inside this song-time range are locked (the rest of the take keeps its timing).
"""
import json, argparse, numpy as np


def pchip(x, y, xi):
    """monotone cubic (Fritsch-Carlson) through increasing x, y"""
    x = np.asarray(x, float); y = np.asarray(y, float); h = np.diff(x); d = np.diff(y) / h; n = len(x); m = np.zeros(n)
    if n == 2: return np.interp(xi, x, y)
    for k in range(1, n - 1):
        if d[k - 1] * d[k] <= 0: m[k] = 0.0
        else:
            w1 = 2 * h[k] + h[k - 1]; w2 = h[k] + 2 * h[k - 1]; m[k] = (w1 + w2) / (w1 / d[k - 1] + w2 / d[k])
    m[0] = d[0]; m[-1] = d[-1]
    xi = np.asarray(xi, float); k = np.clip(np.searchsorted(x, xi) - 1, 0, n - 2); t = (xi - x[k]) / h[k]
    h00 = 2 * t ** 3 - 3 * t ** 2 + 1; h10 = t ** 3 - 2 * t ** 2 + t; h01 = -2 * t ** 3 + 3 * t ** 2; h11 = t ** 3 - t ** 2
    out = h00 * y[k] + h10 * h[k] * m[k] + h01 * y[k + 1] + h11 * h[k] * m[k + 1]
    return np.where(xi < x[0], y[0] + (xi - x[0]), np.where(xi > x[-1], y[-1] + (xi - x[-1]), out))


def strikes(T, moving):
    fps = T['fps']; P = np.array(T['P']); t = T['t0'] + np.arange(len(P)) / fps
    hm = P[:, 0, [0, 2]]; k = max(1, int(0.1 * fps)); v = np.zeros(len(P))
    v[k:-k] = np.linalg.norm(hm[2 * k:] - hm[:-2 * k], axis=1) / (2 * k / fps); v[:k] = v[k]; v[-k:] = v[-k - 1]
    out = []
    for s in ('L', 'R'):
        f = np.array(T['contact'][s]['flag'], bool)
        for i in np.where(f[1:] & ~f[:-1])[0] + 1:
            if v[i] > moving: out.append((float(t[i]), s))
    return sorted(out), t


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--take', required=True); ap.add_argument('--out', required=True)
    ap.add_argument('--beats', type=float, nargs='+', required=True); ap.add_argument('--pin', type=float, nargs='*', default=[])
    ap.add_argument('--dev', type=float, default=0.12); ap.add_argument('--reach', type=float, default=0.3)
    ap.add_argument('--moving', type=float, default=0.35, help='pelvis speed (m/s) above which a contact start counts as a strike')
    ap.add_argument('--from', dest='a', type=float, default=-1e9); ap.add_argument('--to', dest='b', type=float, default=1e9)
    ap.add_argument('--report'); a = ap.parse_args()
    T = json.load(open(a.take)); fps = T['fps']; n = len(T['P']); st, t = strikes(T, a.moving); t0, t1 = float(t[0]), float(t[-1])
    pins = sorted(set([t0, t1] + [p for p in a.pin if t0 <= p <= t1]))
    locks = []
    for b in a.beats:
        if not (max(t0, a.a) <= b <= min(t1, a.b)) or any(abs(b - p) < 0.12 for p in pins): continue
        c = [s for s in st if abs(s[0] - b) <= a.reach and a.a <= s[0] <= a.b]
        if c: s = min(c, key=lambda s: abs(s[0] - b)); locks.append({'beat': b, 'strike': s[0], 'foot': s[1]})
    while True:
        kn = sorted([(p, p) for p in pins] + [(L['beat'], L['strike']) for L in locks])   # (dst song t, src take t)
        dst = np.array([k[0] for k in kn]); src = np.array([k[1] for k in kn])
        if len(locks) == 0: break
        rate = np.diff(src) / np.maximum(np.diff(dst), 1e-6); bad = np.maximum(rate - (1 + a.dev), (1 - a.dev) - rate)
        if bad.max() <= 0 and np.all(np.diff(src) > 0): break
        i = int(np.argmax(bad)); cand = [L for L in locks if abs(L['beat'] - dst[i]) < 1e-9 or abs(L['beat'] - dst[i + 1]) < 1e-9]
        drop = max(cand, key=lambda L: abs(L['strike'] - L['beat'])); locks.remove(drop)
    tau = pchip(dst, src, t)   # song time -> source take time
    rr = np.gradient(tau) / np.gradient(t)
    P = np.array(T['P']); Q = np.array(T['Q']); f = np.clip((tau - t0) * fps, 0, n - 1); i = np.minimum(n - 2, np.floor(f).astype(int)); u = f - i
    Pn = P[i] * (1 - u)[:, None, None] + P[i + 1] * u[:, None, None]
    qa = Q[i]; qb = Q[i + 1].copy(); qb[np.sum(qa * qb, -1) < 0] *= -1; Qn = qa * (1 - u)[:, None, None] + qb * u[:, None, None]
    Qn /= np.linalg.norm(Qn, axis=-1, keepdims=True); ii = np.clip(np.round(f).astype(int), 0, n - 1)
    T['P'] = Pn.round(5).tolist(); T['Q'] = Qn.round(6).tolist()
    T['contact'] = {s: {'flag': [int(x) for x in np.array(T['contact'][s]['flag'])[ii]]} for s in ('R', 'L')}
    if T.get('ground_track'): T['ground_track'] = {s: np.array(T['ground_track'][s])[ii].tolist() for s in ('L', 'R')}
    rep = {'locks': [{**L, 'shift_s': round(L['beat'] - L['strike'], 3)} for L in locks], 'pins': pins, 'rate_min': round(float(rr.min()), 3),
           'rate_max': round(float(rr.max()), 3), 'strikes_before': [round(s[0], 3) for s in st]}
    st2, _ = strikes(T, a.moving); rep['strikes_after'] = [round(s[0], 3) for s in st2]
    T.setdefault('source', {})['beatlock'] = {'locks': rep['locks'], 'pins': pins, 'dev': a.dev}
    json.dump(T, open(a.out, 'w'))
    if a.report: json.dump(rep, open(a.report, 'w'), indent=1)
    print(f"beatlock: {len(locks)} locks ({', '.join(f'{L['strike']:.3f}->{L['beat']:.3f}' for L in locks)}), rate {rr.min():.2f}-{rr.max():.2f}")


if __name__ == '__main__':
    main()
