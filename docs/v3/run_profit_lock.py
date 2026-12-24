"""Profit lock: once a trade has been A x its risk in profit, sell when it gives back a share G of its best gain. Registered before the run."""
import sys, numpy as np, pandas as pd; sys.path.insert(0, "/home/claude/midas")
from midas.v3.registry import Registry
LOCK = [(.5, .3), (.5, .5), (1., .3), (1., .5), (1.5, .3), (1.5, .5), (2., .3), (2., .5)]; T = lambda s: int(pd.Timestamp(s, tz="UTC").timestamp()); G = Registry("/home/claude/v3data/learning.db")
plan = dict(rule="all original exits stay; extra stop at entry + (1-G) x best gain once best gain >= A x risk", arms_R_and_giveback=LOCK, data="BTC 2018-01..2025-06, six coins 2018-2019", costs_bp=[20, 8.7], judge="paired change per trade against the original exit, 95% range by week; net above zero")
G.experiment("PREREGISTRATION profit lock", plan, {"status": "registered before the run"}, 0)
src = open("/home/claude/midas/midas/v3/research.py").read()
def sub(a, b):
    global src; assert src.count(a) == 1, a; src = src.replace(a, b)
sub("FEAT = (", f"ARM = np.array({[a for a, _ in LOCK]}); GIV = np.array({[g for _, g in LOCK]})\nFEAT = (")
sub("(mode in (0, 3, 4)) and tr > 0", "(mode in (0, 3, 4) or mode >= 10) and tr > 0"); sub("mode in (0, 2, 3) and T[j]", "(mode in (0, 2, 3) or mode >= 10) and T[j]")
sub("            if mode == 2 and hi", "            if mode >= 10 and hi >= en + ARM[mode - 10] * r: st = max(st, hi - GIV[mode - 10] * (hi - en))\n            if mode == 2 and hi")
sub("for mode in range(5)", f"for mode in [0] + list(range(10, {10 + len(LOCK)}))"); src = src.replace("cache=True", "cache=False")
m = type(sys)("lockres"); exec(compile(src, "lockres", "exec"), m.__dict__); out = []
for k in ("BTC", "ETH", "XRP", "LTC", "EOS", "IOT", "NEO"):
    d = pd.read_parquet(f"/home/claude/data/{k}.parquet"); d = d[(d.timestamp >= T("2017-09-01")) & (d.timestamp < T("2025-07-01"))]; d = d[d.volume > 0] if k == "BTC" else d
    x = m.build(*(d[c].to_numpy(float) for c in ("timestamp", "open", "high", "low", "close", "volume")), half=.00005 if k == "BTC" else .0003, rate=1 / 60); x["asset"] = k; out.append(x)
x = pd.concat(out, ignore_index=True); x = x[(x.t >= T("2018-01-01")) & x.passed].reset_index(drop=True); res = {}
def ci(v, w): g = pd.DataFrame(dict(v=v, w=w)).groupby("w").v.agg(["sum", "size"]).to_numpy(); i = np.random.default_rng(1).integers(0, len(g), (1000, len(g))); return [round(float(q) * 1e4, 1) for q in np.percentile(g[i, 0].sum(1) / g[i, 1].sum(1), [2.5, 97.5])]
for nm, s in (("BTC", x[x.asset == "BTC"]), ("6 coins", x[x.asset != "BTC"])):
    a = m.account(s); w = (a.t // 604800).to_numpy(); print(nm, "trades", {q: int((a.sid == q).sum()) for q in "BCDG"})
    big = a[a.sid.isin(list("BCG"))]; print(" losers after fees:", len(L := big[big.g0 <= .002]), "had been 1R up:", round((L.mfe >= 1).mean(), 2), "never 0.5R up:", round((L.mfe < .5).mean(), 2))
    for sid in ("B", "C", "G", "BCG"):
        z = a[a.sid.isin(list(sid))]; zw = (z.t // 604800).to_numpy()
        for i, l in enumerate([None] + LOCK):
            c = "g0" if l is None else f"g{9 + i}"; g = z[c].to_numpy(); o = z.g0.to_numpy(); r = dict(gross=round(g.mean() * 1e4, 1), net20=round(g.mean() * 1e4 - 20, 1), win=round(float((g > .002).mean()), 3), avg_win=round(g[g > .002].mean() * 1e4 - 20, 1), avg_loss=round(g[g <= .002].mean() * 1e4 - 20, 1), change=round((g - o).mean() * 1e4, 1), change_ci=ci(g - o, zw))
            if l: r.update(helped=int((g > o + 1e-4).sum()), hurt=int((g < o - 1e-4).sum()))
            res[f"{nm} {sid} {l or 'original'}"] = r
            if sid in ("BCG", "G"): print(" ", sid, l or "original", r)
G.experiment("RESULT profit lock", plan, res, 64); print(G.verify())
