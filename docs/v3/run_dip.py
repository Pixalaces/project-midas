"""D4 and H2 of the addendum in PLAN_2026-12-26."""
import sys, json, glob, os; sys.path.insert(0, "/home/claude/project-midas"); sys.path.insert(0, "docs/v3")
import numpy as np, pandas as pd, build_alts as BA
from midas.v3 import signal4h as S
T = lambda s: pd.Timestamp(s, tz="UTC").timestamp(); rng = np.random.default_rng(0); bp = lambda v: round(float(v) * 1e4, 1); NEW = "BCH ARB OP FIL INJ APT TAO PEPE STRK DOT TRX XLM".split(); out = {}
def build(s, a, half=.00015): d = pd.read_parquet(f"/home/claude/data/m1/{s}.parquet"); d = d[d.timestamp >= T(a)]; x = BA.R["build"](*(d[c].to_numpy(float) for c in ("timestamp", "open", "high", "low", "close", "volume")), half=half, slip=.0001, rate=1 / 60, seed=sum(map(ord, s))); x["asset"] = s; return x
def hold(x):        # one position per coin, 240 minutes
    k = []
    for _, q in x.sort_values("t").groupby("asset"):
        fr = 0
        for i, t in zip(q.index, q.t):
            if t >= fr: k.append(i); fr = t + 14460
    return x.loc[k].sort_values("t")
def boot(x, w, y=None, v=None, n=5000):
    f = lambda x, w: pd.DataFrame(dict(x=x, w=w)).groupby("w").x.agg(["sum", "size"]); a = f(x, w); a = a.join(f(y, v), how="outer", rsuffix="z").fillna(0) if y is not None else a; g = a.to_numpy(); s = g[rng.integers(0, len(g), (n, len(g)))].sum(1); m = s[:, 0] / s[:, 1] - (s[:, 2] / s[:, 3] if y is not None else 0); return [bp(q) for q in np.percentile(m, [2.5, 97.5])], round(float((m <= 0).mean()), 4)
def pot(x, fee, slots=4, size=.25, cash=10_000.):
    eq = cash; op = []; pk = eq; dd = 0; n = 0
    for t, r in zip(x.t, x.f240):
        for q in [q for q in op if q[0] <= t]: eq += q[1]; op.remove(q); pk = max(pk, eq); dd = max(dd, 1 - eq / pk)
        if len(op) < slots: op.append((t + 14460, eq * size * (r - fee))); n += 1
    for q in op: eq += q[1]; pk = max(pk, eq); dd = max(dd, 1 - eq / pk)
    return dict(end=round(eq), worst_fall=round(dd * 100, 1), trades=n)
def judge(o, nm):
    o = o[o.passed & o.f240.notna() & (o.t >= T("2021-01-01"))]; x, z = hold(o[o.sid == "D"]), hold(o[o.sid == "Z"]); w, v = x.t // 604800, z.t // 604800; r = dict(trades=len(x), weeks=int(w.nunique()), win_after_fees=round(float((x.f240 > .002).mean()), 3), gross=bp(x.f240.mean()), net=bp(x.f240.mean() - .002)); r["net_ci"], r["p"] = boot(x.f240 - .002, w); r["net_futures9"] = bp(x.f240.mean() - .0009)
    r["random"] = bp(z.f240.mean()); r["vs_random"] = bp(x.f240.mean() - z.f240.mean()); r["vs_random_ci"], r["p_random"] = boot(x.f240, w, z.f240, v)
    c = T("2025-07-01"); r["before_after"] = [[len(q), bp(q.f240.mean() - .002)] for q in (x[x.t < c], x[x.t >= c])]; r["years"] = {int(k): [len(q), bp(q.f240.mean() - .002)] for k, q in x.groupby(pd.to_datetime(x.t, unit="s").dt.year)}; r["coins"] = {k: [len(q), bp(q.f240.mean() - .002)] for k, q in x.groupby("asset")}
    r["worst_trades_pct"] = [round(float(q) * 100, 1) for q in x.f240.nsmallest(3)]; g = x.groupby(x.t // 86400).f240.agg(lambda q: (q - .002).sum()); r["best_10_days_share"] = round(float(g.nlargest(10).sum() / g.sum()), 2) if g.sum() > 0 else None; r["account_spot"] = pot(x, .002); r["account_futures"] = pot(x, .0009); out[nm] = r; print(nm, json.dumps(r), "\n", flush=True); return x
if __name__ == "__main__":
    judge(pd.concat([build(s, "2020-09-01") for s in NEW], ignore_index=True), "D4 new coins")
    judge(pd.concat([pd.read_parquet(f) for f in sorted(glob.glob("/home/claude/data/opp/*.parquet"))], ignore_index=True), "D4 first 15 coins (where it was found, not evidence)")
    b = build("BTC", "2025-01-01", .00005); k = b[(b.sid == "K") & (b.t >= T("2025-07-01")) & b.f240.notna()].copy(); md = S.model(); k["p"] = [S.predict(dict(zip(md["features"], q)), md) for q in k[md["features"]].astype(float).to_numpy()]; x = hold(k[k.p > md["threshold"]]); w = x.t // 604800; c, p = boot(x.f240, w); al = k[k.t % 14400 == 0]
    r = dict(trades=len(x), weeks=int(w.nunique()), gross=bp(x.f240.mean()), gross_ci=c, p_gross=p, all_periods=bp(al.f240.mean()), net_futures9=bp(x.f240.mean() - .0009), rank_corr=round(float(al.p.corr(al.f240, method="spearman")), 4), years={int(y): [len(q), bp(q.f240.mean())] for y, q in x.groupby(pd.to_datetime(x.t, unit="s").dt.year)}, win=round(float((x.f240 > .0009).mean()), 3)); out["H2 Bitcoin"] = r; print("H2", json.dumps(r)); json.dump(out, open("docs/v3/results_dip.json", "w"), indent=1)
