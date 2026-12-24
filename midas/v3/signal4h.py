"""The 4-hour Bitcoin signal, live. Pure Python copy of the research features plus the frozen model exported to JSON.

Checked every 30 minutes on closed Binance bars. The model never retrains or changes itself."""
import json
import math
from pathlib import Path

_M = None


def model():
    global _M
    if _M is None: _M = json.loads((Path(__file__).parent / "model4h.json").read_text())
    return _M


def predict(x, m=None):
    """x: feature name -> value or None. Same missing-value rule as the trained model."""
    m = m or model(); v = [x.get(k) for k in m["features"]]; s = 0.0
    for t in m["trees"]:
        n = t
        while isinstance(n, list):
            f, th, left_if_missing, a, b = n; q = v[f]
            n = a if (left_if_missing if q is None or q != q else q <= th) else b
        s += n
    return s


def ema(c, n):
    e = c[0]; o = [e]
    for x in c[1:]: e += (x - e) * 2 / (n + 1); o.append(e)
    return o


def wilder(b):
    rsi, atr = 50.0, None; g = d = t = 0.0
    for i in range(1, len(b)):
        ch = b[i][4] - b[i - 1][4]; u, w = max(ch, 0), max(-ch, 0); pc = b[i - 1][4]; tr = max(b[i][2] - b[i][3], abs(b[i][2] - pc), abs(b[i][3] - pc))
        if i <= 14: g += u / 14; d += w / 14; t += tr / 14
        else: g += (u - g) / 14; d += (w - d) / 14; t += (tr - t) / 14
        if i >= 14: atr = t; rsi = 50.0 if g == d == 0 else 100 - 100 / (1 + g / d) if d else 100.0
    return rsi, atr


def vr(b):
    base = sum(x[5] for x in b[-21:-1]) / 20; return b[-1][5] / base if len(b) > 20 and base > 0 else None


def features(k, now):
    """k: {'1m','5m','15m','1h','4h','1d'} -> closed bars (open ms, o, h, l, c, quote volume), oldest first. Raises if any series is short, broken or old."""
    ms = {"1m": 60_000, "5m": 300_000, "15m": 900_000, "1h": 3_600_000, "4h": 14_400_000, "1d": 86_400_000}; need = {"1m": 1450, "5m": 300, "15m": 300, "1h": 300, "4h": 300, "1d": 105}
    for y, b in k.items():
        if len(b) < need[y]: raise ValueError(f"{y} history is short")
        if b[-1][0] != now // ms[y] * ms[y] - ms[y]: raise ValueError(f"{y} history is not current")
        if any(q[0] - p[0] != ms[y] for p, q in zip(b[-need[y]:], b[-need[y] + 1:])): raise ValueError(f"{y} history has a gap")
    M, F, Q, H, H4, D = (k[y] for y in ("1m", "5m", "15m", "1h", "4h", "1d")); p = M[-1][4]; c = [x[4] for x in M]; lag = lambda n: p / c[-1 - n] - 1
    r1, _ = wilder(M); r5, A = wilder(F); r15, a15 = wilder(Q); r60, a60 = wilder(H); _, a240 = wilder(H4); cl = lambda b: [x[4] for x in b]
    e9, e21 = ema(cl(F), 9)[-1], ema(cl(F), 21)[-1]; h21, h50 = ema(cl(H), 21)[-1], ema(cl(H), 50)[-1]; f21, f50 = ema(cl(H4), 21)[-1], ema(cl(H4), 50)[-1]
    md = [x - y for x, y in zip(ema(cl(Q), 12), ema(cl(Q), 26))]; hist = md[-1] - ema(md, 9)[-1]
    day = [x for x in M if x[0] // 86_400_000 == M[-1][0] // 86_400_000]; bv = sum(x[5] / x[4] for x in day); vw = sum((x[2] + x[3] + x[4]) / 3 * x[5] / x[4] for x in day) / bv if bv else p
    hh, ll = max(x[2] for x in H[-24:]), min(x[3] for x in H[-24:]); lo60 = min(x[3] for x in M[-60:]); z = F[-1]
    lr = [0.0] + [math.log(b[4] / a[4]) for a, b in zip(D, D[1:])]
    def sd(i): w = lr[i - 13:i + 1]; m = sum(w) / 14; return math.sqrt(sum((x - m) ** 2 for x in w) / 14)
    vs = [sd(i) for i in range(len(D) - 90, len(D))]
    # reward and cost terms of the original momentum layout, which the model was trained on
    st = p - 2 * A; l12 = min(x[3] for x in F[-12:])
    if abs(st - l12) < .15 * A: st = l12 - .25 * A
    cost = .0020 + 2 * .00005; rew = 4.5 * A / p * .6 + 8.1 * A / p * .4; risk = 1 - st / p + cost
    v = dict(ret1=lag(1), ret5=lag(5), ret15=lag(15), ret60=lag(60), ret240=lag(240), ret1440=lag(1440), accel=lag(5) - (c[-6] / c[-11] - 1), vr1=vr(M), vr5=vr(F), vr60=vr(H), rsi1=r1, rsi5=r5, rsi15=r15, rsi60=r60, atr5=A / p, atr60=a60 / p, volratio=A / a60,
             d_ema5=(p - e21) / A, d_ema60=(p - h50) / a60, d_vwap=(p - vw) / A, sp5=(e9 - e21) / A, sp60=(h21 - h50) / a60, sp240=(f21 - f50) / a240, hist15=hist / a15, pos24=(p - ll) / (hh - ll) if hh > ll else None, ext60=(p - lo60) / A,
             body=(z[4] - z[3]) / (z[2] - z[3]) if z[2] > z[3] else None, run5=(z[4] - F[-4][4]) / A, hour=M[-1][0] // 3_600_000 % 24, dow=M[-1][0] // 86_400_000 % 7, rr=(rew - cost) / risk, costrisk=cost / risk, tr7=(D[-1][4] / D[-8][4] - 1) / (vs[-1] * 7 ** .5) if vs[-1] else None,
             volpct=(sum(x < vs[-1] for x in vs) + (sum(x == vs[-1] for x in vs) + 1) / 2) / 90)
    return v
