"""EXPLORATORY, run after the final test. How fragile is R1, and were the live results unusual? Nothing here can promote a candidate."""
import sys, json, glob; sys.argv = ["x", "all"]; src = open("docs/v3/run_candidates.py").read(); a, b = src.split("mlp, ic = ml(); "); exec(a)
fwd = O.shift(-1) / O - 1; fwd = fwd.where(fwd.notna(), C / O - 1).fillna(0); exec("def run" + b.split("def run")[1].split("A, B =")[0]); exec("def st" + b.split("def st")[1].split("def boot")[0]); exec("def boot" + b.split("def boot")[1].split("\ng = np.random")[0])
U0, sg0 = U.copy(), sg.copy(); per = {"dev": (D0, CUT - pd.Timedelta("1D")), "final": (CUT, C.index[-1])}; R = {}
def show(nm, w, c=.0015):
    q = run(w, c)[0]; r = {k: st(q[(q.index >= x) & (q.index <= y)]) for k, (x, y) in per.items()}; R[nm] = r; print(nm, {k: (v["total"], v["sharpe"], v["worst_fall"]) for k, v in r.items()})
base = volsize(score); one = btc > btc.rolling(100).mean()
show("R1 as registered", base.mul(G, axis=0)); show("one day late", base.mul(G, axis=0).shift(1).fillna(0)); show("triple cost", base.mul(G, axis=0), .0045); show("BTC gate only", base.mul(one, axis=0)); show("breadth gate only", base.mul(breadth > .5, axis=0)); show("equal size, same gate", eq(score).mul(G, axis=0)); show("gate only, no trend score", volsize(U.astype(float)).mul(G, axis=0))
for n in (50, 75, 150, 200): show(f"gate average {n}", base.mul((btc > btc.rolling(n).mean()) & (breadth > .5), axis=0))
for n in (10, 20, 50): U = (vol30.rank(axis=1, ascending=False) <= n) & (vol30 > 1e6); score = sum((C > ma(m)).astype(float) for m in (20, 50, 100)) / 3 * U; br = ((C > ma(50)) & U).sum(axis=1) / U.sum(axis=1).clip(lower=1); show(f"top {n} coins", volsize(score).mul(one & (br > .5), axis=0))
U = U0 & C.columns.isin(["BTCUSDT", "ETHUSDT"]); score = sum((C > ma(m)).astype(float) for m in (20, 50, 100)) / 3 * U; show("only BTC and ETH, same gate (no dead-coin bias)", volsize(score).mul(G, axis=0))
U = U0; score = sum((C > ma(n)).astype(float) for n in (20, 50, 100)) / 3 * U; w = base.mul(G, axis=0); q = run(w, .0015)[0]; q = q[q.index >= D0]; p, ci = boot(q); print("whole period", st(q), p, ci); R["whole period"] = st(q) | dict(p=p, ci=ci)
f = q[q.index >= CUT]; act = f[f != 0]; R["final_days_invested"] = [int((w.shift(1)[w.index >= CUT].sum(axis=1) > 0).sum()), len(f)]; mo = f.groupby(f.index.strftime("%Y-%m")).apply(lambda x: round(((1 + x).prod() - 1) * 100, 1)); print(R["final_days_invested"], mo.to_dict()); R["final_months"] = mo.to_dict(); print("last target", {k: round(v, 3) for k, v in w.iloc[-1].items() if v}, "gate", bool(G.iloc[-1]), round(breadth.iloc[-1], 2), round(btc.iloc[-1] / btc.rolling(100).mean().iloc[-1] - 1, 3))
# years needed to prove a given quality
R["years_to_prove"] = {s: round((1.96 / s) ** 2, 1) for s in (.27, .5, 1., 1.54)}; print(R["years_to_prove"])
# live luck: three-day windows of history, same number of trades
from midas.v3.research import account, COOL; COOL["F"] = 1800; o = pd.concat([pd.read_parquet(x) for x in sorted(glob.glob("/home/claude/data/opp/*.parquet"))]); o = account(o[o.passed & o.sid.isin(list("BCFZ"))].reset_index(drop=True)); o["r"] = (o.g0 - .002) / o.risk; rng = np.random.default_rng(0)
for s, n, live in (("Z", 88, -.16), ("C", 66, -.31), ("B", 66, -.38), ("F", 105, -.31)):
    x = o[o.sid == s]; m = np.array([rng.choice(v, n, replace=False).mean() for _, v in x.groupby(x.t // 259200).r.apply(np.array).items() if len(v) >= n * .8 and len(v) >= n]); R["live " + s] = dict(windows=len(m), typical=round(float(m.mean()), 2), middle95=[round(float(v), 2) for v in np.percentile(m, [2.5, 97.5])], live=live, share_worse=round(float((m <= live).mean()), 2), share_positive=round(float((m > 0).mean()), 3)); print(s, R["live " + s])
json.dump(R, open("docs/v3/results_checks.json", "w"), indent=1, default=str)
