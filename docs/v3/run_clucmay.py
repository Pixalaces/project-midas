"""ClucMay72018 (freqtrade-strategies, G. Wohlgemuth), its published rules unchanged, on our history. Registered before the run."""
import sys, numpy as np, pandas as pd, numba as nb; sys.path.insert(0, "/home/claude/midas")
from midas.v3.registry import Registry
T = lambda s: int(pd.Timestamp(s, tz="UTC").timestamp()); G = Registry("/home/claude/v3data/learning.db"); COINS = ("BTC", "ETH", "XRP", "LTC", "EOS", "IOT", "NEO")
plan = dict(rules="5m close < EMA50 and < 0.985 x lower Bollinger(typical,20,2) and volume < 20 x mean30; sell at 1% net, at close > middle band, or stop -5%", fill="next minute open after the 5m close; stop assumed before target inside a minute", costs="0.10% fee a side; extra slippage each market fill 0.02% / 0.10% / 0.25%", data="BTC 2018-01..2025-06; six coins 2018-2019", judge="net per trade range by week above zero, beats 1,000 random-time twins, positive in most years, at 0.10% slippage")
G.experiment("PREREGISTRATION ClucMay72018", plan, {"status": "registered before the run"}, 0)
@nb.njit
def sim(sig, midx, t, o, h, l, fee, sp):
    """sig: minute index at which a signal is known; midx: minute at which the middle-band exit is known (1/0)."""
    out = []; free = -1
    for i in sig:
        if i <= free or i + 1 >= len(o) or t[i + 1] - t[i] > 300: continue
        en = o[i + 1] * (1 + sp); st = en * .95; tp = en * (1 + .01 + 2 * fee); j = i + 1
        while True:
            if l[j] <= st: x = min(st, o[j]) * (1 - sp); w = 1; break
            if h[j] * .9999 >= tp: x = max(tp, o[j]) if j > i + 1 else tp; w = 2; break
            if j + 1 >= len(o): x = o[j]; w = 4; break
            if j > i + 1 and midx[j]: x = o[j + 1] * (1 - sp); w = 3; j += 1; break
            j += 1
        out.append((i, j, x / en - 1 - 2 * fee, w)); free = j
    return out
def load(k):
    d = pd.read_parquet(f"/home/claude/data/{k}.parquet"); d = d[(d.timestamp >= T("2017-12-20")) & (d.timestamp < T("2025-07-01"))]; d = d[d.volume > 0].reset_index(drop=True); q = d.timestamp.to_numpy() // 300
    b = d.groupby(q).agg(h=("high", "max"), l=("low", "min"), c=("close", "last"), v=("volume", "sum")); b["i"] = np.flatnonzero(np.r_[q[1:] != q[:-1], True]); ty = (b.h + b.l + b.c) / 3; m = ty.rolling(20).mean(); s = ty.rolling(20).std()
    e = b.c.ewm(span=50, adjust=False).mean(); g = (b.c < e) & (b.c < .985 * (m - 2 * s)) & (b.v < b.v.rolling(30).mean().shift(1) * 20) & (b.index * 300 >= T("2018-01-01")); mx = np.zeros(len(d), bool); mx[b.i[b.c > m]] = True
    return d, b.i[g].to_numpy(), mx
A = {k: load(k) for k in COINS}; res = {}; rng = np.random.default_rng(0)
def run(k, sig, sp, fee=.001): d, _, mx = A[k]; r = sim(sig, mx, *(d[c].to_numpy(float) for c in ("timestamp", "open", "high", "low")), fee, sp); return pd.DataFrame(r, columns=["i", "j", "net", "why"]).assign(t=lambda x: d.timestamp.to_numpy()[x.i.astype(int)], x=lambda x: d.timestamp.to_numpy()[x.j.astype(int)], coin=k)
def ci(z): g = z.groupby(z.t // 604800).net.agg(["sum", "size"]).to_numpy(); i = rng.integers(0, len(g), (2000, len(g))); return [round(float(v) * 1e4, 1) for v in np.percentile(g[i, 0].sum(1) / g[i, 1].sum(1), [2.5, 97.5])]
def pot(z, slots):          # $1,000, equal slots, first come first served
    eq = 1000.; op = []; pk = 1000.; dd = 0.; n = 0; H = []
    for r in z.sort_values("t").itertuples():
        for q in sorted([q for q in op if q[0] <= r.t]): eq += q[1]; op.remove(q); pk = max(pk, eq); dd = max(dd, 1 - eq / pk); H.append((q[0], eq))
        if len(op) < slots and r.coin not in [q[2] for q in op]: op.append((r.x, eq / slots * r.net, r.coin)); n += 1
    for q in sorted(op): eq += q[1]; pk = max(pk, eq); dd = max(dd, 1 - eq / pk); H.append((q[0], eq))
    return dict(end=round(eq), worst_fall=round(dd * 100, 1), trades=n), H
for sp in (.0002, .001, .0025):
    al = {k: run(k, A[k][1], sp) for k in COINS}
    for nm, ks in (("BTC 2018-Jun25", ["BTC"]), ("six coins 2018-19", COINS[1:]), ("all seven 2018-19", COINS)):
        z = pd.concat([al[k] for k in ks]); z = z[z.t < T("2020-01-01")] if "19" in nm else z; w = z.net > 0; y = pd.to_datetime(z.t, unit="s").dt.year; P, H = pot(z, 1 if len(ks) == 1 else 5)
        r = dict(n=len(z), win=round(float(w.mean()), 3), avg_win=round(z.net[w].mean() * 100, 2), avg_loss=round(z.net[~w].mean() * 100, 2), net_bp=round(z.net.mean() * 1e4, 1), ci=ci(z), how={int(a): int(b) for a, b in z.why.value_counts().items()}, pot=P, years={int(a): (int(len(b)), round(b.net.mean() * 1e4, 1)) for a, b in z.groupby(y)}, days=int((z.t // 86400).nunique()), best_day_share=round(z.groupby(z.t // 86400).net.sum().max() / z.net.sum(), 2) if z.net.sum() > 0 else None, worst_day_pct=round(z.groupby(z.t // 86400).net.sum().min() * 100, 1), median_minutes=float(((z.x - z.t) / 60).median()))
        res[f"{nm} slip {sp}"] = r; print(nm, "slip", sp, r, flush=True)
        if sp == .001 and "all" in nm: h = pd.Series({pd.Timestamp(a, unit="s"): v for a, v in H}); print("equity by quarter", h.resample("QE").last().ffill().round().to_dict())
        if sp == .001 and nm.startswith("BTC"): h = pd.Series({pd.Timestamp(a, unit="s"): v for a, v in H}); print("equity by year", h.resample("YE").last().ffill().round().to_dict())
def twins(ks, end, n=1000):
    o = []
    for _ in range(n):
        s = c = 0
        for k in ks:
            d, g, _ = A[k]; t = d.timestamp.to_numpy(); hi = np.searchsorted(t, end); lo = np.searchsorted(t, T("2018-01-01")); m = (t[g] < end).sum(); q = run(k, np.sort(rng.integers(lo, hi, m)), .001); s += q.net.sum(); c += len(q)
        o.append(s / c * 1e4)
    return np.array(o)
for nm, ks, e in (("BTC 2018-Jun25", ["BTC"], T("2025-07-01")), ("six coins 2018-19", COINS[1:], T("2020-01-01"))):
    w = twins(ks, e, 200); r = res[f"{nm} slip 0.001"]["net_bp"]; res[nm + " twins"] = v = dict(middle=round(float(np.median(w)), 1), top5=round(float(np.quantile(w, .95)), 1), beats=round(float((w < r).mean()) * 100)); print(nm, "random-time twins", v, "strategy", r)
G.experiment("RESULT ClucMay72018", plan, res, 9); print(G.verify())
