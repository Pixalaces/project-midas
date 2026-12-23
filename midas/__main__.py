"""python -m midas run | replay | lab | report | bench | promote | versions"""
import argparse
import json
import os
import sys
import time

from . import replay
from .config import Config
from .db import DB


def series(a):
    out = {}
    for x in a.bars or []:
        k, _, p = x.partition("="); out[k.upper()] = replay.bars_csv(p)
    if getattr(a, "db", None):
        d = DB(a.db)
        for y in (a.symbols or "BTCUSDT").upper().split(","): out[y] = replay.bars_db(d, y)
    out = {k: v for k, v in out.items() if v}
    if not out: sys.exit("No bars. Use --bars BTCUSDT=file.csv or --db data/live.db --symbols BTCUSDT,ETHUSDT")
    return out


def bench(n=200_000):
    """Full pipeline cost per market event on this machine: JSON decode, state, risk, strategy evaluation."""
    import random
    import orjson
    from .engine import Engine, Hist
    from .market import Bar
    r = random.Random(3); syms = [f"C{i}USDT" for i in range(24)]
    e = Engine(Config(), DB(":memory:"), "synthetic"); t0 = 1_700_000_000_000
    for y in syms:
        for tf, k in (("1m", 60_000), ("5m", 300_000), ("15m", 900_000), ("1h", 3_600_000), ("4h", 14_400_000)):
            e.market(y).load(tf, [Bar(t0 - (400 - i) * k, 100, 100.3, 99.7, 100 + r.gauss(0, .1), 10, 1000, 500, 5) for i in range(400)])
    px = {y: 100.0 for y in syms}; msgs = []
    for i in range(n):
        y = r.choice(syms); ts = t0 + i * 2; px[y] *= 1 + r.gauss(0, 2e-5); p = px[y]
        if i % 3: msgs.append((ts, orjson.dumps(dict(stream=y.lower() + "@depth20@100ms", data=dict(lastUpdateId=i, bids=[[f"{p - .01 * (k + 1):.4f}", f"{r.random() * 90:.3f}"] for k in range(20)], asks=[[f"{p + .01 * (k + 1):.4f}", f"{r.random() * 90:.3f}"] for k in range(20)])))))
        else: msgs.append((ts, orjson.dumps(dict(stream=y.lower() + "@aggTrade", data=dict(e="aggTrade", E=ts, s=y, a=i, p=f"{p:.4f}", q=f"{r.random() * 9:.3f}", T=ts, m=r.random() < .5)))))
    from .feed import Feed
    f = Feed(e, None); h = Hist(); clock = [0]; f.now = lambda: clock[0]
    t = time.perf_counter()
    for i, (ts, m) in enumerate(msgs):
        clock[0] = ts
        a = time.perf_counter(); f._msg_deep(orjson.loads(m)); h.add((time.perf_counter() - a) * 1000)
        if i % 500 == 0: e.tick(ts)
        if i % 5000 == 0: e.db.flush()
    el = time.perf_counter() - t
    d = dict(messages=n, per_second=round(n / el), per_message_ms={k: round(v, 4) if isinstance(v, float) else v for k, v in h.json().items()}, decision_ms={k: round(v, 4) if isinstance(v, float) else v for k, v in e.lat["decide"].json().items()}, errors=e.counts["errors"])
    print(json.dumps(d, indent=1)); return d


def main():
    ap = argparse.ArgumentParser(prog="midas", description=__doc__); sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("run"); sp.add_parser("bench"); sp.add_parser("versions")
    p = sp.add_parser("promote"); p.add_argument("id")
    p = sp.add_parser("report"); p.add_argument("--hours", type=float, default=24); p.add_argument("--db")
    for n in ("replay", "lab"):
        p = sp.add_parser(n); p.add_argument("--bars", action="append", metavar="SYMBOL=FILE.csv"); p.add_argument("--db"); p.add_argument("--symbols"); p.add_argument("--spread", type=float, default=1.0); p.add_argument("--depth", type=float, default=400_000)
        p.add_argument("--fee", type=float)
        if n == "replay": p.add_argument("--trades", metavar="SYMBOL=FILE.zip"); p.add_argument("--synthetic", type=int, metavar="BARS"); p.add_argument("--out")
        else: p.add_argument("--strategy", default="B,C,D,G")
    a = ap.parse_args(); cfg = Config.load(**({"taker_fee_bps": a.fee} if getattr(a, "fee", None) is not None else {}))
    live = os.path.join(cfg.data_dir, "live.db")
    if a.cmd == "run":
        from .app import main as run
        sys.exit(run(cfg))
    if a.cmd == "bench": bench(); return
    if a.cmd == "versions":
        for v in DB(live).all("select id,strategy,status,params from versions"): print(v)
        return
    if a.cmd == "promote":
        from .lab import promote
        promote(DB(live), a.id); return
    from .report import build, markdown
    if a.cmd == "report":
        now = time.time() * 1000; print(markdown(build(DB(a.db or live), now - a.hours * 3.6e6, now))); return
    if a.cmd == "lab":
        from .lab import walk_forward
        s = series(a); j = DB(live)
        for sid in a.strategy.upper().split(","): print(json.dumps(walk_forward(cfg, s, sid, j, spread_bps=a.spread, depth_usd=a.depth), indent=1))
        return
    from .engine import Engine
    out = a.out or os.path.join(cfg.data_dir, "replay.db")
    if os.path.exists(out):
        for x in ("", "-wal", "-shm"):
            if os.path.exists(out + x): os.remove(out + x)
    db = DB(out)
    if a.trades:
        k, _, f = a.trades.partition("="); e = Engine(cfg, db, "replay"); e.market(k.upper()).real_book = False
        n = replay.play_trades(e, k.upper(), replay.aggtrades(f), a.depth)
    else:
        s = {"RANDOMUSDT": replay.random_walk(a.synthetic)} if a.synthetic else series(a)
        e = Engine(cfg, db, "synthetic" if a.synthetic else "replay", flow=False); n = replay.play_bars(e, s, a.spread, a.depth)
    r = db.all("select min(ts) a, max(ts) b from equity")[0]
    d = build(db, r["a"], r["b"], {x["id"]: x["name"] for x in e.leaderboard()})
    d["elapsed_h"] = d["wall_h"]; d["events"] = e.counts["events"]; d["markets"] = len(e.markets)
    print(markdown(d))


main()
