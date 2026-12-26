"""Study C of PLAN_2026-12-26: F1 machine learning filter, H1 the frozen 4-hour model on coins and dates it never saw."""
import sys, json, glob; sys.path.insert(0, "/home/claude/project-midas")
import numpy as np, pandas as pd
from midas.v3 import ml as M, signal4h as S; from midas.v3.research import account, COOL; COOL["F"] = 1800
o = pd.concat([pd.read_parquet(f) for f in sorted(glob.glob("/home/claude/data/opp/*.parquet"))]).reset_index(drop=True); T = lambda s: pd.Timestamp(s, tz="UTC").timestamp(); rng = np.random.default_rng(0); R = {}
from lightgbm import LGBMClassifier
LGB = lambda: LGBMClassifier(n_estimators=250, num_leaves=15, learning_rate=.03, subsample=.7, subsample_freq=1, colsample_bytree=.6, min_child_samples=150, n_jobs=2, random_state=0, verbose=-1)        # same settings as ml.py
def bs(x, w, n=4000): g = pd.DataFrame(dict(x=x, w=w)).dropna().groupby("w").x.agg(["sum", "size"]).to_numpy(); i = rng.integers(0, len(g), (n, len(g))); m = g[i, 0].sum(1) / g[i, 1].sum(1); return [round(float(v) * 1e4, 1) for v in np.percentile(m, [2.5, 97.5])], round(float((m <= 0).mean()), 4)
bp = lambda v: round(float(v) * 1e4, 1)
# H1
k = o[(o.sid == "K") & (o.t >= T("2025-07-01")) & o.f240.notna()].copy(); md = S.model(); Q = k[md["features"]].astype(float).to_numpy()
def tree(n, X):
    if not isinstance(n, list): return np.full(len(X), float(n))
    f, th, lm, a, b = n; q = X[:, f]; go = np.where(np.isnan(q), lm, q <= th).astype(bool); r = np.empty(len(X)); r[go] = tree(a, X[go]); r[~go] = tree(b, X[~go]); return r
k["p"] = sum(tree(t, Q) for t in md["trees"]); chk = [abs(S.predict(dict(zip(md["features"], Q[i]))) - k.p.iloc[i]) for i in range(0, len(k), len(k) // 200)]; assert max(chk) < 1e-9
sg = k[k.p > md["threshold"]].sort_values("t"); keep = []
for a, x in sg.groupby("asset"):
    fr = 0
    for i, t in zip(x.index, x.t): 
        if t >= fr: keep.append(i); fr = t + 14460
x = sg.loc[keep]; w = x.t // 604800; al = k[k.t % 14400 == 0]; c, p = bs(x.f240, w)
R["H1"] = dict(trades=len(x), weeks=int(w.nunique()), gross=bp(x.f240.mean()), gross_ci=c, p_gross=p, all_periods=bp(al.f240.mean()), net_spot20=bp(x.f240.mean() - .0020), net_futures9=bp(x.f240.mean() - .0009), p_net_futures=bs(x.f240 - .0009, w)[1], rank_corr=round(float(al.p.corr(al.f240, method="spearman")), 4), by_coin={a: [len(q), bp(q.f240.mean())] for a, q in x.groupby("asset")}, coins_positive=int((x.groupby("asset").f240.mean() > .0009).sum()))
print("H1", json.dumps(R["H1"]), flush=True)
# F1
d = o[o.passed & o.sid.isin(list("BCDGF")) & o.g0.notna()].copy(); f = d[d.sid == "F"]; d = pd.concat([d[d.sid != "F"], f[f.t % 300 == 0]]).sort_values("t").reset_index(drop=True)       # consensus fires every minute; one look per five minutes
X = d[M.FEAT].astype(float); 
for s in "BCDGF": X["is_" + s] = (d.sid == s).astype(float)
y = (d.g0 > M.COST).astype(int).to_numpy(); g = d.g0.to_numpy(); ev = np.full(len(d), np.nan); pr = ev.copy(); from sklearn.metrics import roc_auc_score
for yr in range(2022, 2027):
    a, b = T(f"{yr}-01-01"), T(f"{yr + 1}-01-01"); tr = np.flatnonzero(d.x0.to_numpy() < a - M.EMBARGO); te = np.flatnonzero((d.t >= a) & (d.t < b)); m = LGB(); m.fit(X.iloc[tr], y[tr]); pr[te] = m.predict_proba(X.iloc[te])[:, 1]
    for s in "BCDGF": i = tr[d.sid.to_numpy()[tr] == s]; j = te[d.sid.to_numpy()[te] == s]; W, L = g[i][y[i] == 1].mean(), -g[i][y[i] == 0].mean(); ev[j] = pr[j] * W - (1 - pr[j]) * L - M.COST
d["ev"] = ev; d["y"] = y; d["pr"] = pr
for nm, a, b in (("dev", T("2022-01-01"), T("2025-07-01")), ("final", T("2025-07-01"), T("2027-01-01"))):
    q = d[(d.t >= a) & (d.t < b)]; z = account(q[q.ev > 0]); r = dict(auc=round(float(roc_auc_score(q.y, q.pr)), 3), all_net=bp(account(q).g0.mean() - .002), taken=len(z))
    if len(z): c, p = bs(z.g0 - .002, z.t // 604800); r |= dict(net=bp(z.g0.mean() - .002), ci=c, p=p, net_double_cost=bp(z.g0.mean() - .004), mix=z.sid.value_counts().to_dict())
    R["F1 " + nm] = r; print("F1", nm, json.dumps(r), flush=True)
json.dump(R, open("docs/v3/results_intraday.json", "w"), indent=1)
