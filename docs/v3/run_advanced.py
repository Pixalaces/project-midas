"""Transformer and reinforcement-learning tests. One fixed configuration each, registered before the run. Development period only."""
import sys, json, time
sys.path.insert(0, "/home/claude/midas")
import numpy as np, pandas as pd, torch
from midas.v3.registry import Registry
torch.set_num_threads(2); torch.manual_seed(0)
T = lambda s: pd.Timestamp(s, tz="UTC").timestamp(); G = Registry("/home/claude/v3data/learning.db"); YEARS = range(2019, 2026); C = .0012
plan_t = dict(model="Transformer encoder, 2 layers, width 32, 4 heads, 48 hourly bars", target="4h return", epochs=3, lr=1e-3, folds="expanding, test years 2019-2025H1", judge="top 10% of non-overlapping 4h predictions, gross bps against 20 bps fees, and rank correlation")
plan_r = dict(model="Fitted Q-iteration, network 64-32, 24 rounds, discount 0.97", action="hold BTC or cash, hourly", cost_per_side_bps=12, folds="same", judge="net return and Sharpe against holding BTC and cash; trades; block bootstrap range")
if "--register" in sys.argv:
    G.experiment("PREREGISTRATION transformer 4h", plan_t, {"status": "registered before the run"}, 0); G.experiment("PREREGISTRATION reinforcement learning", plan_r, {"status": "registered before the run"}, 0)
d = pd.read_parquet("/home/claude/data/BTC.parquet"); d = d[(d.timestamp < T("2025-07-01")) & (d.timestamp >= T("2017-06-01"))]
h = d.assign(k=d.timestamp // 3600).groupby("k").agg(o=("open", "first"), h=("high", "max"), l=("low", "min"), c=("close", "last"), v=("volume", "sum"))
r = np.log(h.c).diff().fillna(0).to_numpy(); rv = np.log(h.h / h.l).to_numpy(); lv = np.log(h.v + 1); lv = (lv - lv.rolling(168, min_periods=1).mean()).to_numpy()
c = h.c.to_numpy(); ts = (h.index.to_numpy() + 1) * 3600; n = len(r); L = 48; S = np.stack([r * 100, rv * 100, lv], 1).astype("f4")
fw = np.full(n, np.nan); fw[:-4] = c[4:] / c[:-4] - 1
class Tr(torch.nn.Module):
    def __init__(s):
        super().__init__(); s.i = torch.nn.Linear(3, 32); s.p = torch.nn.Parameter(torch.randn(1, L, 32) * .02)
        s.e = torch.nn.TransformerEncoder(torch.nn.TransformerEncoderLayer(32, 4, 64, dropout=.1, batch_first=True), 2, enable_nested_tensor=False); s.o = torch.nn.Linear(32, 1)
    def forward(s, x): return s.o(s.e(s.i(x) + s.p)[:, -1])[:, 0]
get = lambda i: torch.from_numpy(S[i[:, None] + np.arange(-L + 1, 1)]); pr = np.full(n, np.nan); t0 = time.time()
for y in YEARS:
    a = np.flatnonzero((ts + 4 * 3600 < T(f"{y}-01-01")) & (np.arange(n) >= L) & ~np.isnan(fw)); b = np.flatnonzero((ts >= T(f"{y}-01-01")) & (ts < T(f"{y+1}-01-01")) & ~np.isnan(fw))
    m = Tr(); op = torch.optim.AdamW(m.parameters(), 1e-3, weight_decay=1e-2); t = np.clip(fw[a] * 100, -5, 5).astype("f4"); g = np.random.default_rng(0)
    for _ in range(3):
        q = g.permutation(len(a))
        for i in range(0, len(q), 512): j = q[i:i + 512]; loss = torch.nn.functional.huber_loss(m(get(a[j])), torch.from_numpy(t[j])); op.zero_grad(); loss.backward(); op.step()
    m.eval()
    with torch.no_grad(): pr[b] = np.concatenate([m(get(b[i:i + 4096])).numpy() for i in range(0, len(b), 4096)])
    print(y, round(time.time() - t0), flush=True)
k = np.flatnonzero(~np.isnan(pr)); ic = pd.Series(pr[k]).corr(pd.Series(fw[k]), method="spearman"); z = k[ts[k] % 14400 == 0]; q = z[pr[z] >= np.quantile(pr[z], .9)]; x = fw[q] * 1e4
w = ts[q] // 604800; u = np.unique(w); by = [x[w == v] for v in u]; g = np.random.default_rng(0); bs = [np.concatenate([by[i] for i in g.integers(0, len(u), len(u))]).mean() for _ in range(2000)]
rt = dict(rank_ic=round(ic, 3), n=len(q), gross_bps=round(x.mean(), 1), ci=[round(v, 1) for v in np.percentile(bs, [2.5, 97.5])], net_bps=round(x.mean() - 20, 1), all_bps=round(np.nanmean(fw[z]) * 1e4, 1)); print("TRANSFORMER", rt, flush=True); G.experiment("RESULT transformer 4h", plan_t, rt, 1)
# offline RL: the market is unaffected by our action, so both actions' rewards are known at every step
p = pd.Series(c); F = np.stack([(p / p.shift(j) - 1).to_numpy() / (pd.Series(r).rolling(168).std().to_numpy() * j ** .5) for j in (1, 4, 12, 24, 72, 168, 336, 720)] + [(p / p.rolling(j).mean() - 1).to_numpy() * 10 for j in (168, 720, 2400)] + [pd.Series(r).rolling(24).std().to_numpy() / pd.Series(r).rolling(720).std().to_numpy(), lv], 1).astype("f4")
nx = np.zeros(n); nx[:-1] = c[1:] / c[:-1] - 1; ok = ~np.isnan(F).any(1); F = np.clip(F, -5, 5); act = np.zeros(n); pos = 0
for y in YEARS:
    a = np.flatnonzero(ok & (ts < T(f"{y}-01-01") - 7200)); a = a[ok[a + 1]]; X, X1 = torch.from_numpy(F[a]), torch.from_numpy(F[a + 1]); R = torch.from_numpy((nx[a] * 100).astype("f4"))
    net = torch.nn.Sequential(torch.nn.Linear(F.shape[1], 64), torch.nn.ReLU(), torch.nn.Linear(64, 32), torch.nn.ReLU(), torch.nn.Linear(32, 2)); op = torch.optim.AdamW(net.parameters(), 1e-3, weight_decay=1e-2); g = np.random.default_rng(0); cc = C * 100
    for it in range(24):        # net gives V-before-cost of being in cash or BTC over the next hour; switching cost enters the max
        with torch.no_grad(): q1 = net(X1); v = torch.stack([torch.maximum(q1[:, 0], q1[:, 1] - cc), torch.maximum(q1[:, 1], q1[:, 0] - cc)], 1); tg = torch.stack([.97 * v[:, 0], R + .97 * v[:, 1]], 1) if it else torch.stack([R * 0, R], 1)
        o = g.permutation(len(a))
        for i in range(0, len(o), 1024): j = o[i:i + 1024]; loss = torch.nn.functional.huber_loss(net(X[j]), tg[j]); op.zero_grad(); loss.backward(); op.step()
    b = np.flatnonzero((ts >= T(f"{y}-01-01")) & (ts < T(f"{y+1}-01-01")))
    with torch.no_grad(): Q = net(torch.from_numpy(np.nan_to_num(F[b]))).numpy()
    for i, e in zip(b, Q): pos = int(e[1] - (0 if pos else cc) > e[0] - (cc if pos else 0)); act[i] = pos
b = np.flatnonzero(ts >= T("2019-01-01")); dp = np.abs(np.diff(np.r_[0, act[b]])); ret = act[b] * nx[b] - dp * C
def st(x): e = np.cumprod(1 + x); return dict(total_pct=round((e[-1] - 1) * 100, 1), sharpe=round(x.mean() / x.std() * 8760 ** .5, 2) if x.std() else 0, maxdd_pct=round((1 - e / np.maximum.accumulate(e)).max() * 100, 1))
g = np.random.default_rng(0); B = 720; bs = []
for _ in range(2000): i = (g.integers(0, len(ret), (len(ret) // B + 1, 1)) + np.arange(B)).ravel()[:len(ret)] % len(ret); s = ret[i]; bs.append(s.mean() / s.std() * 8760 ** .5 if s.std() else 0)
pl = [st(np.roll(act[b], s) * nx[b])["total_pct"] for s in g.integers(720, len(b) - 720, 300)]; gross = st(act[b] * nx[b])["total_pct"]
rr = dict(net=st(ret), hold=st(nx[b]), switches=int(dp.sum()), time_in_market=round(act[b].mean(), 2), sharpe_ci=[round(v, 2) for v in np.percentile(bs, [2.5, 97.5])], gross_total_pct=gross, beats_time_shifted_pct=round(np.mean(np.array(pl) < gross) * 100)); print("RL", rr); G.experiment("RESULT reinforcement learning", plan_r, rr, 1); print(G.verify(), G.trials())
