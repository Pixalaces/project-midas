"""Fast offline copy of strategies B, C, D, G (and a random control) for multi-year research.

Signals use only bars that have CLOSED. Entry is the NEXT minute's open. Inside a bar the low is assumed to come first.
A raised stop applies from the next bar. Bars have no order book: spread and slippage are assumptions passed in."""
import numpy as np
from numba import njit

FEAT = ("ret1 ret5 ret15 ret60 ret240 ret1440 accel vr1 vr5 vr60 rsi1 rsi5 rsi15 rsi60 atr5 atr60 volratio d_ema5 d_ema60 d_vwap sp5 sp60 sp240 "
        "hist15 pos24 ext60 body run5 hour dow rr costrisk tr7 volpct").split()


@njit(cache=True)
def ema(x, n):
    o = np.empty_like(x); e = x[0]; o[0] = e
    for i in range(1, len(x)): e += (x[i] - e) * 2 / (n + 1); o[i] = e
    return o


@njit(cache=True)
def wilder(h, l, c):
    n = len(c); rsi = np.full(n, 50.0); atr = np.full(n, np.nan); g = d = t = 0.0
    for i in range(1, n):
        ch = c[i] - c[i - 1]; u, w = max(ch, 0), max(-ch, 0); tr = max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1]))
        if i <= 14:
            g += u / 14; d += w / 14; t += tr / 14
            if i < 14: continue
        else: g += (u - g) / 14; d += (w - d) / 14; t += (tr - t) / 14
        atr[i] = t; rsi[i] = 50.0 if g == d == 0 else 100 - 100 / (1 + g / d) if d else 100.0
    return rsi, atr


def tf(t, o, h, l, c, v, m):
    """Aggregate to m-minute bars. close_t is when the bar becomes known."""
    k = t // (m * 60); s = np.flatnonzero(np.r_[True, k[1:] != k[:-1]]); e = np.r_[s[1:], len(k)] - 1
    x = dict(t=k[s] * m * 60, close_t=(k[s] + 1) * m * 60, o=o[s], h=np.maximum.reduceat(h, s), l=np.minimum.reduceat(l, s), c=c[e], v=np.add.reduceat(v * c, s))
    x["rsi"], x["atr"] = wilder(x["h"], x["l"], x["c"])
    for n in (9, 21, 50): x[f"e{n}"] = ema(x["c"], n)
    md = ema(x["c"], 12) - ema(x["c"], 26); x["hist"] = md - ema(md, 9)
    cs = np.r_[0, np.cumsum(x["v"])]; i = np.arange(len(x["c"])); b = np.where(i >= 20, (cs[i] - cs[np.maximum(i - 20, 0)]) / 20, np.nan)
    with np.errstate(all="ignore"): x["vr"] = np.where(b > 0, x["v"] / b, np.nan)
    return x


def roll(x, n, f):
    """f over the n values ending at i, nan before that."""
    from numpy.lib.stride_tricks import sliding_window_view as w
    o = np.full(len(x), np.nan); o[n - 1:] = f(w(x, n), axis=1); return o


@njit(cache=True)
def simulate(idx, stop, t1, f1, t2, hold, trail, inval, O, H, L, C, T, c5, e9, e21, half, slip, cost, mode):
    """Follow each signal separately. mode 0 original, 1 stop/target/time only, 2 break-even stop at 1R, 3 sell half at 1R, 4 trail only, no targets.
    Returns gross return, exit index, mfe R, mae R, reason (1 stop, 2 trail, 3 target, 4 thesis, 5 time), entry."""
    n = len(idx); out = np.full((n, 6), np.nan); N = len(C)
    for q in range(n):
        i = idx[q] + 1
        if i >= N - 1 or T[i] - T[i - 1] > 300: continue          # no fill into a data gap
        en = O[i] * (1 + half); st = stop[q]
        if st >= en or st <= 0: continue
        r = en - st; s0 = st; left = 1.0; g = 0.0; hi = en; lo = en; tr = trail[q]; a1 = t1[q]; done1 = f1[q] >= 1.0; why = 0; j = i; end = T[i] + hold[q]; half_done = False
        while True:
            b = L[j] * (1 - half)
            if b <= st:
                px = min(st, O[j] * (1 - half)) * (1 - slip); g += left * (px / en - 1); lo = min(lo, px); why = 1 if st <= s0 else 2; break
            lo = min(lo, b); u = H[j] * (1 - half)
            if mode == 3 and not half_done and u >= en + r:
                w = min(0.5, left); g += w * ((en + r) / en - 1); left -= w; half_done = True
                if left <= 1e-9: why = 3; break
            if mode != 4:
                if not done1 and u >= a1:
                    w = min(f1[q], left); g += w * (a1 / en - 1); left -= w; done1 = True
                    if left <= 1e-9: why = 3; break
                if done1 and u >= t2[q]: g += left * (t2[q] / en - 1); why = 3; break
            hi = max(hi, u)
            if (mode in (0, 3, 4)) and tr > 0 and hi >= en + r: st = max(st, hi - tr, en * (1 + cost * 1.1) if hi >= en + 1.5 * r + en * cost * 1.1 else 0)
            if mode == 2 and hi >= en + r + en * cost: st = max(st, en * (1 + cost))
            if j + 1 >= N: why = 5; g += left * (C[j] * (1 - half) / en - 1); break
            x = 0
            if mode in (0, 2, 3) and T[j] % 300 == 240 and inval[q] != 0:
                if inval[q] < 0:
                    if e9[j] < e21[j] and c5[j] < e21[j]: x = 4
                elif c5[j] < inval[q]: x = 4
            if T[j + 1] >= end: x = 5
            if x: g += left * (O[j + 1] * (1 - half) * (1 - slip) / en - 1); why = x; j += 1; break
            j += 1
        out[q, 0] = g; out[q, 1] = j; out[q, 2] = (hi - en) / r; out[q, 3] = (lo - en) / r; out[q, 4] = why; out[q, 5] = en
    return out


def build(t, o, h, l, c, v, fee_rt=0.0020, half=0.00005, slip=0.0001, seed=7, rate=1 / 100):
    """All raw signals with decision-time features and outcomes under five exit rules plus fixed horizons."""
    t = t.astype(np.int64); X = {m: tf(t, o, h, l, c, v, m) for m in (1, 5, 15, 60, 240, 1440)}
    now = t + 60; at = {m: np.searchsorted(X[m]["close_t"], now, "right") - 1 for m in X}      # last bar closed by the end of minute i
    warm = np.flatnonzero((at[240] >= 60) & (at[1440] >= 95))[0]
    F = X[5]; c5, e9, e21 = (F[k][np.maximum(at[5], 0)] for k in ("c", "e9", "e21"))
    day = t // 86400; s = np.r_[True, day[1:] != day[:-1]]; ty = (h + l + c) / 3; g = np.maximum.accumulate(np.where(s, np.arange(len(t)), 0))
    a, b = np.cumsum(ty * v), np.cumsum(v); vw = (a - np.where(g > 0, a[g - 1], 0)); vb = b - np.where(g > 0, b[g - 1], 0); vwap = np.where(vb > 0, vw / np.where(vb > 0, vb, 1), c)
    F["sh"] = np.r_[np.nan, roll(F["h"], 48, np.max)[:-1]]; F["l12"] = roll(F["l"], 12, np.min); F["mid"] = roll(F["c"], 20, np.mean); F["sd"] = roll(F["c"], 20, np.std)
    H1 = X[60]; H1["hh"], H1["ll"] = roll(H1["h"], 24, np.max), roll(H1["l"], 24, np.min)
    dd = X[1440]; lr = np.r_[0, np.diff(np.log(dd["c"]))]; dd["vol"] = roll(lr, 14, np.std); dd["tr7"] = np.r_[np.full(7, np.nan), dd["c"][7:] / dd["c"][:-7] - 1] / (dd["vol"] * 7 ** .5)
    from pandas import Series
    dd["vp"] = Series(dd["vol"]).rolling(90, min_periods=60).rank(pct=True).to_numpy()
    last = lambda m: np.r_[False, at[m][1:] != at[m][:-1]] & (now - X[m]["close_t"][np.maximum(at[m], 0)] < 120)
    ok = np.arange(len(t)) >= warm
    g5 = lambda k: F[k][at[5]]; A = g5("atr"); sig = {}
    r5 = np.r_[np.full(5, np.nan), c[5:] / c[:-5] - 1]; M = X[1]; i1 = at[1]
    with np.errstate(all="ignore"):
        k = np.flatnonzero(ok & (r5 * c >= 1.5 * A) & (M["vr"][i1] >= 2) & (M["rsi"][i1] > 55) & (M["rsi"][i1] < 80) & (M["e9"][i1] > M["e21"][i1]) & (e9 > e21) & (c >= vwap))
        sig["B"] = (k, c[k] - 2 * A[k], c[k] + 4.5 * A[k], .6, c[k] + 8.1 * A[k], 10800, 2.5 * A[k], np.full(len(k), -1.0))
        pc = F["c"][np.maximum(at[5] - 1, 0)]; sh = g5("sh")
        k = np.flatnonzero(ok & last(5) & (g5("c") > sh) & (sh >= pc) & (g5("vr") >= 2))
        sig["C"] = (k, np.minimum(sh, c)[k] - 1.5 * A[k], c[k] + 4 * A[k], .5, c[k] + 8 * A[k], 21600, 3 * A[k], (sh - A)[k])
        j = at[60]
        k = np.flatnonzero(ok & last(5) & (c < g5("mid") - 2.2 * g5("sd")) & (g5("rsi") <= 28) & (H1["c"][j] >= H1["e50"][j] - 2 * H1["atr"][j]))
        sig["D"] = (k, c[k] - 2 * A[k], g5("mid")[k], 1.0, g5("mid")[k], 10800, np.zeros(len(k)), np.zeros(len(k)))
        q = X[15]; z = at[15]; z1 = np.maximum(z - 1, 0); up = lambda m: (X[m]["e21"] > X[m]["e50"])[at[m]] & (X[m]["c"] > X[m]["e50"])[at[m]]
        k = np.flatnonzero(ok & last(15) & up(60) & up(240) & (q["c"][z] > q["e21"][z]) & (q["c"][z1] <= q["e21"][z] * 1.0005) & (q["hist"][z] > q["hist"][z1])); a15 = q["atr"][z][k]
        sig["G"] = (k, c[k] - 2.5 * a15, c[k] + 8 * a15, 1.0, c[k] + 8 * a15, 259200, 3 * a15, np.zeros(len(k)))
        rr = np.random.default_rng(seed).random(len(t)); k = np.flatnonzero(ok & last(5) & (rr < rate))
        sig["Z"] = (k, c[k] - 2 * A[k], c[k] + 4.5 * A[k], .6, c[k] + 8.1 * A[k], 10800, 2.5 * A[k], np.zeros(len(k)))
    rows = []
    import pandas as pd
    for sid, (k, st, t1, f1, t2, hold, tr, inv) in sig.items():
        if not len(k): continue
        l12 = g5("l12")[k]; st = np.where(np.abs(st - l12) < .15 * A[k], l12 - .25 * A[k], st)
        p = c[k]; i5, i15, i60, i240, id_ = (at[m][k] for m in (5, 15, 60, 240, 1440)); lag = lambda n: c[k] / c[np.maximum(k - n, 0)] - 1
        rew = (t1 / p - 1) * f1 + (t2 / p - 1) * (1 - f1); cost = fee_rt + 2 * half; risk = 1 - st / p + cost
        lo60 = np.array([l[max(0, x - 59):x + 1].min() for x in k]); a5 = A[k]
        d = dict(ret1=lag(1), ret5=lag(5), ret15=lag(15), ret60=lag(60), ret240=lag(240), ret1440=lag(1440), accel=lag(5) - (c[np.maximum(k - 5, 0)] / c[np.maximum(k - 10, 0)] - 1),
                 vr1=M["vr"][i1[k]], vr5=F["vr"][i5], vr60=H1["vr"][i60], rsi1=M["rsi"][i1[k]], rsi5=F["rsi"][i5], rsi15=q["rsi"][i15], rsi60=H1["rsi"][i60], atr5=a5 / p, atr60=H1["atr"][i60] / p, volratio=a5 / H1["atr"][i60],
                 d_ema5=(p - F["e21"][i5]) / a5, d_ema60=(p - H1["e50"][i60]) / H1["atr"][i60], d_vwap=(p - vwap[k]) / a5, sp5=(F["e9"] - F["e21"])[i5] / a5, sp60=(H1["e21"] - H1["e50"])[i60] / H1["atr"][i60],
                 sp240=(X[240]["e21"] - X[240]["e50"])[i240] / X[240]["atr"][i240], hist15=q["hist"][i15] / q["atr"][i15], pos24=(p - H1["ll"][i60]) / (H1["hh"] - H1["ll"])[i60], ext60=(p - lo60) / a5,
                 body=((F["c"] - F["l"]) / np.where(F["h"] > F["l"], F["h"] - F["l"], np.nan))[i5], run5=(F["c"][i5] - F["c"][np.maximum(i5 - 3, 0)]) / a5, hour=(t[k] // 3600) % 24, dow=(t[k] // 86400) % 7,
                 rr=(rew - cost) / risk, costrisk=cost / risk, tr7=dd["tr7"][id_], volpct=dd["vp"][id_])
        d = pd.DataFrame(d); d.insert(0, "t", now[k]); d.insert(1, "sid", sid); d["risk"] = risk
        dn = (H1["e21"] < H1["e50"])[i60] & (p < H1["e50"][i60])
        d["passed"] = (rew - cost >= .0015) & (d.rr >= 1.3) & (d.atr5 <= .03) & ~((sid in "BC") & dn) & ~((sid == "C") & (d.body < .6))
        for mode in range(5):
            r = simulate(k.astype(np.int64), st, t1, np.full(len(k), f1), t2, np.full(len(k), hold), tr, inv, o, h, l, c, t, c5, e9, e21, half, slip, cost, mode)
            d[f"g{mode}"] = r[:, 0]; d[f"x{mode}"] = np.where(np.isnan(r[:, 1]), np.nan, t[np.nan_to_num(r[:, 1]).astype(int)] + 60)
            if mode == 0: d["mfe"], d["mae"], d["why"] = r[:, 2], r[:, 3], r[:, 4]
        for n in (1, 5, 15, 30, 60, 240, 1440):
            y = np.searchsorted(t, t[k] + 60 * (n + 1)); f = np.full(len(k), np.nan); w = (y < len(t)) & (k + 1 < len(t)); w[w] &= (t[y[w]] - t[k[w]] <= 60 * (n + 1) + 300)
            f[w] = c[y[w] - 1] * (1 - half) / (o[k[w] + 1] * (1 + half)) - 1; d[f"f{n}"] = f
        rows.append(d)
    return pd.concat(rows).replace([np.inf, -np.inf], np.nan).sort_values(["t", "sid"]).reset_index(drop=True)


COOL = dict(B=600, C=1800, D=1800, G=3600, Z=1800)


def account(d, mode=0, cool=None, after_loss=0, cost=0.0020):
    """Apply one position per strategy and asset, plus cooldowns, to raw signals in time order. Returns the trades actually taken."""
    keep = []
    for (sid, a), x in d.groupby(["sid", "asset"], sort=False) if "asset" in d else d.assign(asset="X").groupby(["sid", "asset"], sort=False):
        free = 0.0; cl = COOL[sid] if cool is None else cool
        for i, t0, x1, g in zip(x.index, x.t.to_numpy(), x[f"x{mode}"].to_numpy(), x[f"g{mode}"].to_numpy()):
            if t0 < free or np.isnan(g): continue
            keep.append(i); free = max(x1, t0 + cl)
            if after_loss and g - cost <= 0: free = max(free, x1 + after_loss)
    return d.loc[sorted(keep)]
