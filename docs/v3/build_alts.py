"""Study A and C dataset: MIDAS's own rules on 15 coins, one-minute Binance bars. Adds the consensus rule without news and sentiment (F) and the 4-hour model's half-hour grid (K)."""
import sys; sys.path.insert(0, "/home/claude/project-midas")
import numpy as np, pandas as pd
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
src = Path("/home/claude/project-midas/midas/v3/research.py").read_text()
new = '''
        V = lambda m, n: X[m][n][at[m]]
        ch = sum(np.where(V(m, "e9") > V(m, "e21"), 1, -1) + np.where(V(m, "c") > V(m, "e50"), 1, -1) + np.where(V(m, "hist") > 0, 1, -1) for m in (1, 5, 15, 60)) / 12
        r3 = np.r_[np.full(3, np.nan), c[3:] / c[:-3] - 1]; vv = M["vr"][i1]; sc = np.clip(r3 * c / M["atr"][i1] / 3 * np.minimum(1.5, vv / 2), -1, 1)
        k = np.flatnonzero(ok & (ch >= .5) & (sc >= .3) & ((ch + sc) / 2 >= .5))
        sig["F"] = (k, c[k] - 2 * A[k], c[k] + 4 * A[k], .5, c[k] + 8 * A[k], 21600, 2.5 * A[k], np.full(len(k), -1.0))
        k = np.flatnonzero(ok & (now % 1800 == 0)); sig["K"] = (k, c[k] - 2 * A[k], c[k] + 4.5 * A[k], .6, c[k] + 8.1 * A[k], 10800, 2.5 * A[k], np.zeros(len(k)))
    rows = []
'''
assert src.count("\n    rows = []\n") == 1; src = src.replace("\n    rows = []\n", new)
old = "lo60 = np.array([l[max(0, x - 59):x + 1].min() for x in k])"; assert old in src; src = src.replace(old, "lo60 = LO[k]").replace("    last = lambda m:", "    LO = Series(l).rolling(60, min_periods=1).min().to_numpy()\n    last = lambda m:")
src = src.replace('(sid in "BC")', '(sid in "BCF")').replace("cache=True", "")
R = {}; exec(compile(src, "research_alts", "exec"), R)
OUT = "/home/claude/data/opp/"; Path(OUT).mkdir(exist_ok=True)
def go(s):
    d = pd.read_parquet(f"/home/claude/data/m1/{s}.parquet"); d = d[d.timestamp >= pd.Timestamp("2020-09-01", tz="UTC").timestamp()]
    x = R["build"](*(d[c].to_numpy(float) for c in ("timestamp", "open", "high", "low", "close", "volume")), half=.00015, slip=.0001, rate=1 / 60, seed=sum(map(ord, s)))
    x["asset"] = s; x = x[x.t >= pd.Timestamp("2021-01-01", tz="UTC").timestamp()]; x.to_parquet(OUT + s + ".parquet"); return s, dict(x.groupby("sid").size()), dict(x[x.passed].groupby("sid").size())
if __name__ == "__main__":
    with ProcessPoolExecutor(2) as p:
        for r in p.map(go, "ETH SOL XRP DOGE NEAR UNI LINK AVAX ADA SUI LTC BNB ENA WLD AAVE".split()): print(*r, flush=True)
