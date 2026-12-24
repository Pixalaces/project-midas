"""Two registered tests. 1: the 4-hour signal at futures-level costs, no leverage. 2: a Passivbot-STYLE averaging-down grid (not its code), no leverage, with and without a hard loss limit."""
import sys, json, warnings; warnings.filterwarnings("ignore"); sys.path.insert(0, "/home/claude/midas")
import numpy as np, pandas as pd, numba as nb
from lightgbm import LGBMRegressor
from midas.v3 import ml as M; from midas.v3.registry import Registry
G = Registry("/home/claude/v3data/learning.db"); T = lambda s: pd.Timestamp(s, tz="UTC").timestamp(); D = "/home/claude/data/"
COSTS = {"spot 20bp": 20, "futures all taker (9 fee + 2 slip + 1 funding)": 12, "futures blended (5.7 + 2 + 1)": 8.7, "blended x1.5": 13.05}
p1 = dict(signal="same LightGBM 4h model, same threshold, seeds 0-2, no overlap, test years 2019-2025H1", costs_bp=COSTS, funding="ASSUMED 1bp per 4h, no history available", judge="net CI by 4-week blocks above zero at both futures costs, and in 2022-2025 alone; account 1x and 25%")
p2 = dict(rule="flat and price below 4h EMA: buy 5% of equity; add 1x position size each 2.5% below average entry, up to 100%; sell all at average +1%; limit fills need price 1bp THROUGH the level", stop="none, or exit at market when the position loses 5% of equity, then wait 24h", fees_bp=dict(futures=[1.5, 4.5], spot=[10, 10]), data="BTC 2018-01..2025-06, six coins to 2019-12", judge="net return, max drawdown, worst trade vs holding at the same average exposure")
G.experiment("PREREGISTRATION 4h signal at futures costs", p1, {"status": "registered before the run"}, 0); G.experiment("PREREGISTRATION averaging-down grid", p2, {"status": "registered before the run"}, 0)
def st(r): e = np.cumprod(1 + r); return dict(total=round((e[-1] - 1) * 100, 1), cagr=round((e[-1] ** (365 / len(r)) - 1) * 100, 1), sharpe=round(r.mean() / r.std() * 365 ** .5, 2) if r.std() else 0, dd=round((1 - e / np.maximum.accumulate(np.r_[1, e])[1:]).max() * 100, 1))
x = pd.read_parquet(D + "grid.parquet"); X = x[M.FEAT].astype(float); yr = pd.to_datetime(x.t, unit="s").dt.year.to_numpy(); f = x.f240.to_numpy(); ok = ~np.isnan(f); out1 = {}
for seed in (0, 1, 2):
    take = []
    for k in range(2019, 2026):
        a = (x.t + 240 * 60 + 3600 < T(f"{k}-01-01")).to_numpy() & ok; b = np.flatnonzero((yr == k) & ok); lim = np.nanpercentile(np.abs(f[a]), 99)
        m = LGBMRegressor(n_estimators=200, num_leaves=15, learning_rate=.03, min_child_samples=500, subsample=.7, subsample_freq=1, colsample_bytree=.6, n_jobs=2, random_state=seed, verbose=-1).fit(X[a], np.clip(f[a], -lim, lim)); th = np.quantile(m.predict(X[a]), .9); free = 0
        for i, q in zip(b, m.predict(X.iloc[b])):
            if q > th and x.t[i] >= free: take.append(i); free = x.t[i] + 240 * 60 + 60
    g = f[take]; t = x.t.to_numpy()[take]; y = yr[take]
    for nm, c in COSTS.items():
        for per, w in (("all", y > 0), ("2022 on", y >= 2022)):
            z = g[w] - c / 1e4; A = pd.DataFrame(dict(v=z, w=t[w] // (4 * 604800))).groupby("w").v.agg(["sum", "size"]).to_numpy(); r = np.random.default_rng(0); bs = [(lambda q: q[:, 0].sum() / q[:, 1].sum())(A[r.integers(0, len(A), len(A))]) for _ in range(3000)]
            days = range(int(T("2019-01-01" if per == "all" else "2022-01-01") // 86400), int(T("2025-07-01") // 86400)); dy = lambda s: st(pd.Series(z * s).groupby(t[w] // 86400).sum().reindex(days, fill_value=0).to_numpy())
            out1[f"seed{seed} | {nm} | {per}"] = v = dict(n=len(z), net_bp=round(z.mean() * 1e4, 1), ci=[round(q * 1e4, 1) for q in np.percentile(bs, [2.5, 97.5])], full=dy(1), quarter=dy(.25)); print(seed, nm, per, v, flush=True)
    if seed == 0: print("gross by year", {int(k): round(g[y == k].mean() * 1e4, 1) for k in np.unique(y)}); out1["gross by year"] = {int(k): round(g[y == k].mean() * 1e4, 1) for k in np.unique(y)}; print("worst single trade", g.min(), "hold", )
G.experiment("RESULT 4h signal at futures costs", p1, out1, 4)
@nb.njit
def grid(t, o, h, l, c, ema, fm, ft, stop):
    n = len(t); cash = 1.0; q = 0.0; avg = 0.0; cool = 0.0; eq = np.empty(n); expo = 0.0; w = 0; lo = 0; worst = 0.0; ns = 0; adds = 0
    for i in range(1, n):
        if q == 0:
            if t[i] >= cool and c[i - 1] < ema[i - 1]:
                p = c[i - 1]
                if l[i] < p * .9999: v = min(.05 * cash, cash / (1 + fm)); q = v / p; avg = p; cash -= v * (1 + fm)
        else:
            e0 = cash + q * avg; hit = False
            if stop > 0:                    # checked first and at the bar's low: pessimistic
                sp = avg - stop * e0 / q
                if sp > 0 and l[i] <= sp: px = min(sp, o[i]) * .9995; pnl = q * (px * (1 - ft) - avg * (1 + fm)); cash += q * px * (1 - ft); worst = min(worst, pnl / e0); lo += 1; ns += 1; q = 0.0; cool = t[i] + 86400; hit = True
            if not hit:
                a = avg * .975; added = False
                while l[i] < a * .9999 and cash > .001:
                    v = min(q * a, cash / (1 + fm)); nq = v / a; avg = (avg * q + v) / (q + nq); q += nq; cash -= v * (1 + fm); adds += 1; added = True; a = avg * .975
                tp = avg * 1.01
                if not added and h[i] > tp * 1.0001: cash += q * tp * (1 - fm); q = 0.0; w += 1
        eq[i] = cash + q * c[i]; expo += q * c[i] / eq[i]
        if q == 0 and cash < .02: eq[i:] = cash; break
    eq[0] = 1.0; return eq, expo / n, w, lo, worst, adds
out2 = {}
for a in ("BTC", "ETH", "XRP", "LTC", "EOS", "IOT", "NEO"):
    d = pd.read_parquet(D + a + ".parquet"); d = d[(d.timestamp >= T("2018-01-01")) & (d.timestamp < T("2025-07-01"))]; v = [d[k].to_numpy(float) for k in ("timestamp", "open", "high", "low", "close")]; ema = d.close.ewm(span=240, adjust=False).mean().to_numpy(); dk = v[0] // 86400
    hd = d.groupby(d.timestamp // 86400).close.last().pct_change().fillna(0).to_numpy()
    for fn, (fm, ft) in dict(futures=(1.5e-4, 4.5e-4), spot=(1e-3, 1e-3)).items():
        for sn, s in (("no stop", 0.), ("stop 5%", .05)):
            eq, ex, w, lo, worst, ad = grid(*v, ema, fm, ft, s); r = pd.Series(eq).groupby(dk).last(); r = np.r_[r.iloc[0] - 1, r.pct_change().to_numpy()[1:]]; mdd = (1 - eq / np.maximum.accumulate(eq)).max()
            out2[f"{a} {fn} {sn}"] = z = st(r) | dict(dd=round(mdd * 100, 1), wins=w, stops=lo, win_rate=round(w / max(1, w + lo) * 100, 1), worst_pct=round(worst * 100, 1), adds=ad, avg_exposure=round(ex, 2), same_exposure_hold=st(hd * ex), years={int(y): round((np.prod(1 + r[pd.to_datetime(np.unique(dk) * 86400, unit="s").year == y]) - 1) * 100) for y in range(2018, 2026) if (pd.to_datetime(np.unique(dk) * 86400, unit="s").year == y).any()}); print(a, fn, sn, z, flush=True)
    out2[a + " hold"] = st(hd); print(a, "HOLD", out2[a + " hold"], flush=True)
G.experiment("RESULT averaging-down grid", p2, out2, 28); print(G.verify(), G.trials())
