"""Suspending a strategy's own account: no new trades, history kept, everything else identical."""
from midas import replay
from midas.config import Config
from midas.db import DB
from midas.engine import Engine
from test_v3 import desk, fire, series, T0  # noqa: F401


def run(tmp_path, name, paused):
    f = str(tmp_path / name); e = Engine(Config(v3=1, v3_paused="B,C,F", paused=paused), DB(f), "synthetic", benchmarks=False, flow=False)
    replay.play_bars(e, series()); e.tick(e.now); e.db.flush(); return e


def trades(e, *ids): return [tuple(r.values()) for r in e.db.all("select portfolio,symbol,entry_ts,exit_ts,qty,entry,exit,net from trades where portfolio in (%s) order by entry_ts,portfolio" % ",".join("?" * len(ids)), ids)]


def test_paused_accounts_stop_and_every_other_account_is_identical(tmp_path):
    a, b = run(tmp_path, "a.db", ""), run(tmp_path, "b.db", "B,C,F")
    assert trades(a, "B", "C") and not trades(b, "B", "C", "F") and not any(b.pf[k].pos for k in "BCF")
    for k in ("Z", "D", "G", "S"): assert trades(a, k) == trades(b, k) and a.pf[k].eq == b.pf[k].eq        # the control and the rest are untouched
    assert len(trades(a, "Z")) > 5 and b.counts["errors"] == 0
    r = b.db.all("select count(*) n, count(shadow_r) s from proposals where vetoes like '%STRATEGY_PAUSED%'")[0]; assert r["n"] and r["s"]      # suspended ideas are still followed
    assert b.db.get("paused")[-1][1] == "B,C,F" and b.pf["B"].stats()["paused"] and not b.pf["Z"].stats()["paused"]


def test_open_trades_and_history_survive_the_suspension(tmp_path):
    f = str(tmp_path / "c.db"); e = Engine(Config(v3=1), DB(f), "synthetic", benchmarks=False, flow=False); replay.play_bars(e, series())
    e.pf["B"].wins += 1; e.pf["B"].net = -12.5; e.dirty.add("B"); e.tick(e.now); n = len(trades(e, "B")); held = {k: p.qty for k, p in e.pf["B"].pos.items()}; e.db.close()
    e = Engine(Config(v3=1, paused="B,C,F"), DB(f), "synthetic", benchmarks=False, flow=False)
    assert e.pf["B"].net == -12.5 and len(trades(e, "B")) == n and {k: p.qty for k, p in e.pf["B"].pos.items()} == held and e.pf["B"].paused
    e.tick(e.now + 1); e.db.flush(); e.db.close(); e = Engine(Config(v3=1), DB(f), "synthetic", benchmarks=False, flow=False); assert not e.pf["B"].paused      # lifting it takes effect at once
