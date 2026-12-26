"""Study A of PLAN_2026-12-26: why momentum (B), breakout (C) and consensus without news and sentiment (F) failed."""
import sys, json, glob; sys.path.insert(0, "/home/claude/project-midas")
import numpy as np, pandas as pd
from midas.v3.research import account, COOL; COOL["F"] = 1800
FEE = .0020; H = (5, 15, 30, 60, 240); rng = np.random.default_rng(0)
o = pd.concat([pd.read_parquet(f) for f in sorted(glob.glob("/home/claude/data/opp/*.parquet"))]); o = o[o.passed & (o.sid != "K")].reset_index(drop=True)
b = pd.read_parquet("/home/claude/data/bn/1d/BTCUSDT.parquet"); c = b.close.astype(float); lr = np.log(c).diff(); known = b.open_time.astype("int64") // 10**6 // 86400 + 1
reg = pd.DataFrame(dict(tr=(c / c.shift(7) - 1) / (lr.rolling(14).std() * 7**.5), vp=lr.rolling(14).std().rolling(365).rank(pct=True), ma=c / c.rolling(100).mean() - 1)).set_index(known)
if known.max() < 1000: raise SystemExit("time unit")
o["wk"] = o.t // 604800; o = o.join(reg, on=o.t // 86400)
A = {m: account(o, mode=m, cost=FEE).copy() for m in range(5)}
def ci(x, w, n=2000):
    g = pd.DataFrame(dict(x=x, w=w)).dropna().groupby("w").x.agg(["sum", "size"]).to_numpy(); i = rng.integers(0, len(g), (n, len(g))); return g[i, 0].sum(1) / g[i, 1].sum(1)
def diff(x, w, y, v, n=2000):       # same resampled weeks for both sides
    a = pd.DataFrame(dict(x=x, w=w)).dropna().groupby("w").x.agg(["sum", "size"]); z = pd.DataFrame(dict(x=y, w=v)).dropna().groupby("w").x.agg(["sum", "size"]); j = a.join(z, how="outer", rsuffix="z").fillna(0).to_numpy(); i = rng.integers(0, len(j), (n, len(j))); s = j[i].sum(1); return s[:, 0] / s[:, 1] - s[:, 2] / s[:, 3]
bp = lambda v: round(float(v) * 1e4, 1); rg = lambda v: [bp(q) for q in np.percentile(v, [2.5, 97.5])]
a = A[0]; Z = a[a.sid == "Z"]; R = {}
for s in "BCFDGZ":
    x = a[a.sid == s]; n = x.g0 - FEE; d = diff(x.g0, x.wk, Z.g0, Z.wk) if s != "Z" else None
    r = dict(trades=len(x), weeks=int(x.wk.nunique()), win=round(float((n > 0).mean()), 3), gross=bp(x.g0.mean()), gross_ci=rg(ci(x.g0, x.wk)), net=bp(n.mean()), net_ci=rg(ci(n, x.wk)), avgR=round(float((n / x.risk).mean()), 3), costR=round(float(x.costrisk.mean()), 3),
             vs_random=None if d is None else [bp(x.g0.mean() - Z.g0.mean()), *rg(d)],
             forward={h: [bp(x[f"f{h}"].mean()), bp(x[f"f{h}"].mean() - Z[f"f{h}"].mean()), *(rg(diff(x[f"f{h}"], x.wk, Z[f"f{h}"], Z.wk)) if s != "Z" else [])] for h in H},
             exits={m: bp(A[m][A[m].sid == s][f"g{m}"].mean() - FEE) for m in range(5)}, never_quarter_R=round(float((x.mfe < .25).mean()), 3), losers_reached_1R=round(float((x.mfe[n <= 0] >= 1).mean()), 3),
             reasons={int(k): [round(float(v), 3), bp(x.g0[x.why == k].mean())] for k, v in x.why.value_counts(normalize=True).items()},
             btc7=[[k, len(q), bp(q.g0.mean() - FEE), rg(ci(q.g0 - FEE, q.wk))] for k, q in (("falling", x[x.tr < -.5]), ("flat", x[x.tr.abs() <= .5]), ("rising", x[x.tr > .5]))],
             vol=[[k, len(q), bp(q.g0.mean() - FEE)] for k, q in (("calm", x[x.vp < 1 / 3]), ("normal", x[(x.vp >= 1 / 3) & (x.vp <= 2 / 3)]), ("wild", x[x.vp > 2 / 3]))],
             years={int(k): bp(q.g0.mean() - FEE) for k, q in x.groupby(pd.to_datetime(x.t, unit="s").dt.year)})
    # risk: how bunched are the bets? share of trades opened while others of the same strategy were open, and how alike the results are
    t0 = np.sort(x.t.to_numpy()); t1 = np.sort(x.x0.to_numpy()); e = x.sort_values("t"); op = np.searchsorted(t0, e.t, "left") - np.searchsorted(t1, e.t, "right"); r["others_open"] = {k: [round(float(m.mean()), 3), bp((e.g0[m] - FEE).mean())] for k, m in (("0", op == 0), ("1-2", (op >= 1) & (op <= 2)), ("3+", op >= 3))}
    h = x.assign(n=n / x.risk, k=x.t // 3600).groupby("k").n; ok = h.transform("size") > 1; r["same_hour_outcome_corr"] = round(float(np.corrcoef(*(lambda g: (g.n.to_numpy(), ((g.groupby("k").n.transform("sum") - g.n) / (g.groupby("k").n.transform("size") - 1)).to_numpy()))(x.assign(n=n / x.risk, k=x.t // 3600)[ok]))[0, 1]), 2)
    R[s] = r; print(s, json.dumps(r), "\n", flush=True)
json.dump(R, open("docs/v3/results_failure.json", "w"), indent=1)
