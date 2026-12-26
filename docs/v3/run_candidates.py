"""Study B of PLAN_2026-12-26. `dev` saves development results; `final` opens the final test once and refuses to run twice."""
import sys, json, glob, os; sys.path.insert(0, "/home/claude/project-midas")
import numpy as np, pandas as pd
from midas.agents import tokenised
MODE = sys.argv[1]; OUT = "docs/v3/results_candidates_%s.json" % MODE
if MODE == "final": assert os.path.exists("docs/v3/results_candidates_dev.json") and not os.path.exists(OUT), "final test opens once, after development"
CUT = pd.Timestamp("2025-07-01", tz="UTC"); D0 = pd.Timestamp("2020-01-01", tz="UTC"); P = {}
for f in glob.glob("/home/claude/data/bn/1d/*.parquet"):
    s = f.split("/")[-1][:-8]
    if tokenised(s) or s[-5:] == "BUSDT" and pd.read_parquet(f, columns=["open_time"]).open_time.min() > pd.Timestamp("2026-01-01", tz="UTC") and s not in ("ARBUSDT",) or s in ("USDSUSDT",): continue
    d = pd.read_parquet(f); d = d[d.open_time < CUT] if MODE == "dev" else d; P[s] = d.set_index("open_time").astype(float)
O, C, HI, V = (pd.DataFrame({s: d[k] for s, d in P.items()}).sort_index() for k in ("open", "close", "high", "quote_volume"))
N = C.notna().cumsum(); vol30 = V.rolling(30, min_periods=30).median().where(N >= 120); U = (vol30.rank(axis=1, ascending=False) <= 30) & (vol30 > 1e6); ret = C.pct_change(fill_method=None); sg = ret.rolling(30, min_periods=30).std()
btc = C["BTCUSDT"]; ma = lambda n: C.rolling(n, min_periods=n).mean(); breadth = ((C > ma(50)) & U).sum(axis=1) / U.sum(axis=1).clip(lower=1); G = (btc > btc.rolling(100).mean()) & (breadth > .5)
score = sum((C > ma(n)).astype(float) for n in (20, 50, 100)) / 3 * U
def volsize(sc, tgt=.20):
    w = (sc / sg).where(U, 0).fillna(0); w = w.div((1 / sg).where(U, 0).sum(axis=1), axis=0)              # share of the inverse-vol universe that is in trend
    X = ret.fillna(0).to_numpy(); W = w.to_numpy(); out = np.zeros(len(W))
    for i in range(60, len(W)): p = X[i - 59:i + 1] @ W[i]; s = p.std() * 365**.5; out[i] = min(tgt / s, 1 / max(W[i].sum(), 1e-9)) if s > 0 else 0
    return w.mul(out, axis=0)
wk = pd.Series(C.index.dayofweek == 6, C.index)        # decide on Sunday's close, trade Monday's open
def weekly(w): return w.where(wk, axis=0).ffill().fillna(0) * 1.0
def top(sig, k=5, gate=True, asc=False):
    q = sig.where(U).rank(axis=1, ascending=asc) <= k; w = (q / sg).fillna(0); w = w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0)
    return weekly(w.mul(G, axis=0) if gate else w)
def donchian():
    up, dn = C >= C.rolling(20).max(), C <= C.rolling(10).min(); st = pd.DataFrame(np.nan, C.index, C.columns); st[up] = 1; st[dn] = 0; return st.ffill().fillna(0) * U
def ml():
    from lightgbm import LGBMRegressor
    F = {f"r{n}": C.pct_change(n, fill_method=None) for n in (1, 3, 7, 14, 28, 60, 90)} | {"vol": sg, "volr": ret.rolling(7).std() / sg, "vr": V.rolling(7).mean() / V.rolling(60).mean(), "hi": C / HI.rolling(60).max(), "size": vol30, "ma50": C / ma(50)}
    X = pd.concat({k: v.where(U).rank(axis=1, pct=True).stack() for k, v in F.items()}, axis=1); y = (O.shift(-8) / O.shift(-1) - 1).where(U).rank(axis=1, pct=True).stack().rename("y"); X = X.join(y); t = X.index.get_level_values(0); p = []
    for yr in range(2021, 2027):
        a, b = pd.Timestamp(f"{yr}-01-01", tz="UTC"), pd.Timestamp(f"{yr + 1}-01-01", tz="UTC"); tr = X[(t < a - pd.Timedelta("15D"))].dropna(subset=["y"]); te = X[(t >= a) & (t < b)]
        if not len(te): continue
        m = LGBMRegressor(n_estimators=200, num_leaves=15, learning_rate=.03, min_child_samples=300, subsample=.7, subsample_freq=1, colsample_bytree=.6, n_jobs=2, random_state=0, verbose=-1).fit(tr.drop(columns="y"), tr.y); p.append(pd.Series(m.predict(te.drop(columns="y")), te.index))
    p = pd.concat(p); q = X.y.reindex(p.index); ic = pd.concat([p, q], axis=1).dropna().groupby(level=0).corr(method="spearman").iloc[0::2, 1]; ic = ic[(ic.index.get_level_values(0) >= (CUT if MODE == "final" else D0))]; print("ML mean daily rank correlation", round(ic.mean(), 4)); return p.unstack().reindex(index=C.index, columns=C.columns), round(float(ic.mean()), 4)
eq = lambda sc: sc.div(U.sum(axis=1).clip(lower=1), axis=0)
mlp, ic = ml(); T2 = volsize(score); mom = C.pct_change(28, fill_method=None)
W = {"T1 trend, equal size": eq(score), "T2 trend, volatility sized": T2, "R1 T2 plus regime gate": T2.mul(G, axis=0), "D1 daily breakout": volsize(donchian()), "M1 relative strength": top(mom), "L1 machine learning ranking": top(mlp), "S1 long best, short worst": .5 * top(mom, gate=False) - .5 * top(mom, gate=False, asc=True)}
fwd = O.shift(-1) / O - 1; last = C / O - 1; fwd = fwd.where(fwd.notna(), last).fillna(0)              # held open to open; a coin's last day is open to close
def run(w, c):
    h = w.shift(1).fillna(0); g = (h * fwd).sum(axis=1); drift = (h.shift(1) * (1 + fwd.shift(1))).div(1 + (h.shift(1) * fwd.shift(1)).sum(axis=1), axis=0).fillna(0); tn = (h - drift).abs().sum(axis=1); return g - tn * c, g, tn
A, B = (CUT, C.index[-1]) if MODE == "final" else (D0, CUT)
def cutp(x, a=A): return x[(x.index >= a) & (x.index <= B)]
def st(r): e = (1 + r).cumprod(); pk = np.maximum(e.cummax(), 1); return dict(total=round((e.iloc[-1] - 1) * 100, 1), cagr=round((e.iloc[-1] ** (365 / len(r)) - 1) * 100, 1), sharpe=round(r.mean() / r.std() * 365**.5, 2) if r.std() else 0, worst_fall=round((1 - e / pk).max() * 100, 1))
def boot(r, n=5000, b=30):
    x = r.to_numpy(); L = len(x); g = np.random.default_rng(1); i = (g.integers(0, L, (n, L // b + 1, 1)) + np.arange(b)).reshape(n, -1)[:, :L] % L; m = x[i].mean(1); return round(float((m <= 0).mean()), 4), [round(float(v) * 365 * 100, 1) for v in np.percentile(m, [2.5, 97.5])]
g = np.random.default_rng(2); res = {}
def placebo(k, w):
    a = pd.Timestamp("2021-01-01", tz="UTC") if k[0] == "L" and MODE == "dev" else A; real = cutp(run(w, .0015)[0], a).mean(); z = []
    if k[0] in "TRD":            # same exposure, shifted in time, by at least 30 days, inside the test window
        q = cutp(w, a); f = cutp(fwd, a); h = q.to_numpy(); ff = f.to_numpy(); tn = np.abs(np.diff(h, axis=0, prepend=0)).sum(1)
        for _ in range(500):
            s = int(g.integers(30, len(h) - 30)); x = np.roll(h, s, 0) * cutp(C.notna(), a).to_numpy(); z.append((x * np.roll(ff, -1, 0)).sum(1)[:-1].mean() - tn.mean() * .0015)
    else:
        for _ in range(500):
            sig = pd.DataFrame(g.random(C.shape), C.index, C.columns); x = top(sig) if k[0] != "S" else .5 * top(sig, gate=False) - .5 * top(sig, gate=False, asc=True); z.append(cutp(run(x, .0015)[0], a).mean())
    return round(float((np.array(z) < real).mean()) * 100, 1)
for k, w in W.items():
    a = pd.Timestamp("2021-01-01", tz="UTC") if k[0] == "L" and MODE == "dev" else A; r = {}
    for c, nm in ((.0015, "base"), (.0030, "double")): r[nm] = st(cutp(run(w, c)[0], a))
    q, gr, tn = (cutp(x, a) for x in run(w, .0015)); p, c95 = boot(q); r |= dict(before_costs=st(gr)["total"], p=p, mean_year_ci=c95, turnover_x_year=round(tn.mean() * 365, 1), invested=round(cutp(w.abs().sum(axis=1), a).mean(), 2), beats_placebo=placebo(k, w), years={int(y): st(v)["total"] for y, v in q.groupby(q.index.year)}); res[k] = r; print(k, json.dumps(r), flush=True)
bm = {"Holding Bitcoin": pd.DataFrame({"BTCUSDT": pd.Series(1., C.index)}).reindex(columns=C.columns).fillna(0), "Equal share of the 30 coins, monthly": eq(U.astype(float)).where(pd.Series(C.index.day == 1, C.index), axis=0).ffill().fillna(0)}
for k, w in bm.items(): res[k] = dict(base=st(cutp(run(w, .0015)[0]))); print(k, res[k])
res["info"] = dict(ml_rank_corr=ic, coins=len(P), universe=round(float(cutp(U.sum(axis=1)).mean()), 1), period=[str(A)[:10], str(B)[:10]], gate_on=round(float(cutp(G).mean()), 2)); print(res["info"]); json.dump(res, open(OUT, "w"), indent=1)
