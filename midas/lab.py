"""Strategy laboratory: walk-forward selection, then ONE look at an untouched holdout.

A version that passes becomes a 'candidate'. Only a human can promote it, and then it trades beside the original, never instead of it."""
import hashlib
import itertools
import json
import random
import time

from . import replay
from .db import DB
from .engine import Engine
from .strategies import ALL

GRID = dict(B=dict(ret_atr=(1.0, 1.5, 2.0), stop=(1.5, 2.5), target=(3.0, 4.5, 7.0)), C=dict(look=(24, 48, 96), stop=(1.0, 2.0), target=(3.0, 5.0)),
            D=dict(k=(1.8, 2.2, 2.6), rsi=(25.0, 30.0, 35.0), stop=(1.5, 2.5)), G=dict(stop=(2.0, 3.0), trail=(2.5, 4.0), target=(6.0, 10.0)))


def grid(sid): 
    g = GRID[sid]
    return [dict(zip(g, v)) for v in itertools.product(*g.values())]


def run(cfg, series, strategies, **kw):
    db = DB(":memory:")
    e = Engine(cfg, db, "replay", strategies, benchmarks=False, flow=False)
    replay.play_bars(e, series, **kw)
    return db.all("select portfolio,entry_ts,exit_ts,net,r from trades")


def ci(x, seed=7, n=4000):
    """Bootstrap 95% interval of the mean, resampling runs of 5 neighbouring trades to respect clustering."""
    if len(x) < 5: return None
    r = random.Random(seed); m = []
    for _ in range(n):
        s = []
        while len(s) < len(x):
            i = r.randrange(len(x)); s += x[i:i + 5]
        m.append(sum(s[:len(x)]) / len(x))
    m.sort()
    return m[int(.025 * n)], m[int(.975 * n)]


def walk_forward(cfg, series, sid, journal, folds=4, holdout=0.25, min_trades=8, **kw):
    ts = sorted({b.t for l in series.values() for b in l})
    cut = ts[int(len(ts) * (1 - holdout))]
    ds = hashlib.sha256(json.dumps([[k, len(l), l[0].t, l[-1].t, l[-1].c] for k, l in sorted(series.items())]).encode()).hexdigest()[:16]
    dev = {k: [b for b in l if b.t < cut] for k, l in series.items()}
    ps = grid(sid)
    tr = run(cfg, dev, [ALL[sid](f"{sid}#{i}", **p) for i, p in enumerate(ps)], **kw)      # holdout bars are not passed in at all
    by = {i: [t for t in tr if t["portfolio"] == f"{sid}#{i}"] for i in range(len(ps))}
    edge = [ts[0] + (cut - ts[0]) * k / (folds + 1) for k in range(folds + 2)]
    oos, picks = [], []
    for k in range(1, folds + 1):
        sc = [(sum(t["r"] for t in x) / len(x), i) for i, l in by.items() if len(x := [t for t in l if t["exit_ts"] < edge[k]]) >= min_trades]
        if not sc: picks.append(None); continue
        s, i = max(sc)
        x = [t for t in by[i] if edge[k] <= t["entry_ts"] < edge[k + 1]]
        picks.append(dict(params=ps[i], train_r=round(s, 3), test_r=round(sum(t["r"] for t in x) / len(x), 3) if x else None, test_trades=len(x)))
        oos += x
    allr = [(sum(t["r"] for t in l) / len(l), i) for i, l in by.items() if len(l) >= min_trades]
    res = dict(strategy=sid, dataset=ds, variants_tried=len(ps), folds=picks, oos_trades=len(oos), oos_avg_r=sum(t["r"] for t in oos) / len(oos) if oos else None, oos_net=sum(t["net"] for t in oos))
    if not allr:
        return {**res, "status": "rejected", "why": f"no variant made {min_trades} trades"}
    best = ps[max(allr)[1]]; res["best"] = best; res["best_dev_avg_r"] = max(allr)[0]
    if not oos or res["oos_avg_r"] <= 0:
        res.update(status="rejected", why="lost money out of sample in walk-forward; the holdout was left unopened")
    elif journal.all("select 1 from holdouts where dataset=? and strategy=?", (ds, sid)):
        res.update(status="rejected", why="this holdout was already used for this strategy; a second look would be cheating")
    else:
        journal.put("holdouts", dataset=ds, strategy=sid, ts=time.time() * 1000); journal.flush()
        warm = cut - 5 * 86_400_000         # history only for indicators; trades before the cut are discarded
        h = [t for t in run(cfg, {k: [b for b in l if b.t >= warm] for k, l in series.items()}, [ALL[sid](sid, **best)], **kw) if t["entry_ts"] >= cut]
        c = ci([t["r"] for t in h])
        res.update(holdout_trades=len(h), holdout_avg_r=sum(t["r"] for t in h) / len(h) if h else None, holdout_ci=c)
        ok = c is not None and c[0] > 0 and len(h) >= 30
        res.update(status="candidate" if ok else "rejected", why="passed" if ok else "holdout did not show a reliable profit (needs 30+ trades and a 95% interval above zero)")
    vid = f"{sid}-{hashlib.sha256(json.dumps([sid, best, ds]).encode()).hexdigest()[:6]}"
    journal.put("versions", True, id=vid, ts=time.time() * 1000, strategy=sid, params=best, status=res["status"], evidence=res); journal.flush()
    return {**res, "id": vid}


def promoted(db):
    return [ALL[v["strategy"]](v["id"], **json.loads(v["params"])) for v in db.all("select * from versions where status='challenger'")]


def promote(db, vid):
    v = db.all("select * from versions where id=?", (vid,))
    if not v: raise SystemExit("No such version.")
    if v[0]["status"] != "candidate": raise SystemExit(f"{vid} is '{v[0]['status']}'. Only a version that passed validation can be promoted.")
    db.run("update versions set status='challenger' where id=?", (vid,)); db.flush()
    print(f"{vid} will trade as a separate challenger portfolio after the next restart. The original keeps running.")
