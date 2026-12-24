import json, random, sqlite3, threading
import pytest
from fake_exchange import Fake  # noqa: F401
from midas import replay
from midas.agents import tokenised
from midas.config import Config
from midas.db import DB
from midas.engine import Engine
from midas.market import Bar
from midas.strategies import Consensus, Momentum
from midas.v3.forensic import audit
from midas.v3.registry import Registry
from midas.v3.risk import Limits, RiskManager
from test_core import T0, lv, prop

R = lambda **k: RiskManager(corr=lambda a, b: 0.0, **k)
ask = lambda r, i, y="A", n=2000, st="F", eq=10_000, now=1000, ts=1000, **k: r.reserve(i, st, y, n, eq, now, ts, **k)


def desk(v3, syms=("HYPEUSDT", "DOGEUSDT", "BNBUSDT"), strats=None, **k):
    e = Engine(Config(v3=v3, latency_ms=250), DB(":memory:"), "synthetic", strats or [Consensus()], benchmarks=False, **k); g = random.Random(1); path = [100.0]
    for _ in range(400): path.append(path[-1] * (1 + g.gauss(3e-4, 1e-3)))
    path = [x * 100 / path[-1] for x in path]
    for y in syms:          # identical price paths: perfectly correlated coins, as on 24 December
        m = e.market(y)
        for tf, ms in (("1m", 60_000), ("5m", 300_000), ("15m", 900_000), ("1h", 3_600_000), ("4h", 14_400_000)): m.load(tf, [Bar(T0 - (400 - i) * ms, path[i], path[i] * 1.001, path[i] * .999, path[i + 1], 10, 1000, 500, 3) for i in range(400)])
        e.on_trade(y, T0, 100, 1, True, T0); e.on_book(y, T0, *lv(100), T0)
    return e


def fire(e, y, pid="F", i=0):
    m = e.markets[y]; st = next(s for s in e.strats if s.pid == pid); pf = e.pf[pid]; p = prop(m, stop=.99, tgt=1.05, strategy=pid, id=f"{pid}{y}{i}"); n = e.skeptic.size(pf, p)
    t, v = e.skeptic.review(p, pf, st, m, n, T0, e.news, e.sentiment)
    if not v:
        e.broker.buy(pf, p, n, t, T0)
        if e.risk: e.shared.offer(st, p, m, {}, T0)
    return [c for c, _ in v]


# ---- the 9:05am defect
def test_0905_defect_exists_in_original_and_is_fixed_in_v3():
    e = desk(0); assert [fire(e, y) for y in e.markets] == [[], [], []] and e.broker.n_pending(e.pf["F"]) == 3        # reproduces the bug
    e = desk(1); r = [fire(e, y) for y in list(e.markets)]; assert r[:2] == [[], []] and "CORRELATED" in r[2] and e.broker.n_pending(e.pf["F"]) == 2


def test_two_strategies_same_coin_same_second_take_one_shared_position():
    e = desk(1, ("NEARUSDT",), [Consensus(), Momentum()]); assert fire(e, "NEARUSDT", "F") == [] and fire(e, "NEARUSDT", "B") == []
    e.on_book("NEARUSDT", T0 + 300, *lv(100), T0 + 300); assert len(e.pf["S"].pos) == 1 and e.pf["F"].pos and e.pf["B"].pos and sum(e.shared.refused.values()) >= 1


# ---- the ten requested failure scenarios
def test_01_hundred_simultaneous_requests_never_exceed_limits(tmp_path):
    r = R(path=str(tmp_path / "r.db")); ok = []; b = threading.Barrier(100)
    def go(i): b.wait(); a, _ = ask(r, f"o{i}", f"C{i % 40}", 900 + i, st="ABCDEFGH"[i % 8]); a and ok.append(i)
    t = [threading.Thread(target=go, args=(i,)) for i in range(100)]; [x.start() for x in t]; [x.join() for x in t]
    x = r.exposure().values(); assert len(ok) == len(x) == 4 and sum(v for *_, v in x) <= 10_000 and len({y for _, y, _ in x}) == 4


def test_02_duplicate_events_and_orders():
    r = R(); assert ask(r, "a")[0] and ask(r, "a") == (True, ["DUPLICATE_ORDER"]) and r.report(10_000)["gross"] == 2000
    assert r.event("e1", "a", "fill", 1500) == "ok" and r.event("e1", "a", "fill", 1500) == "duplicate"; r.event("e2", "a", "done"); assert r.report(10_000)["gross"] == 1500


def test_03_out_of_order_events():
    r = R(); ask(r, "a"); r.event("done", "a", "done"); assert not r.exposure(); r.event("late", "a", "fill", 1200); assert r.report(10_000)["gross"] == 1200       # a late fill is real and is counted
    r = R(); ask(r, "b"); r.event("f2", "b", "fill", 1800); r.event("f1", "b", "fill", 600); r.event("d", "b", "done"); assert r.report(10_000)["gross"] == 1800


def test_04_partial_fill_then_cancel_releases_only_the_rest():
    r = R(); ask(r, "a", n=2500); r.event("1", "a", "fill", 700); assert r.report(10_000)["gross"] == 2500; r.event("2", "a", "cancel"); assert r.report(10_000)["gross"] == 700
    r.event("3", "a", "sell", 300); assert r.report(10_000)["gross"] == 400; r.event("4", "a", "close"); assert not r.exposure()


def test_05_restart_with_order_outstanding(tmp_path):
    f = str(tmp_path / "r.db"); r = R(path=f); ask(r, "a", "A"); ask(r, "b", "B"); r.event("1", "a", "fill", 900); del r
    r = R(path=f); assert r.report(10_000)["gross"] == 4000; assert set(r.recover()) == {"a", "b"} and r.report(10_000)["gross"] == 900 and not r.recover()


@pytest.mark.parametrize("k,code", [(dict(ts=float("nan")), "MISSING_DATA"), (dict(n=float("nan")), "BAD_NUMBERS"), (dict(ts=1000, now=9000), "STALE_BOOK"), (dict(ts=90_000), "BAD_TIMESTAMP"), (dict(n=2600), "ASSET_LIMIT"), (dict(day_pnl=-301), "DAILY_LOSS"), (dict(peak=11_200), "DRAWDOWN")])
def test_06_07_09_missing_stale_or_wrong_data_is_refused(k, code): assert code in ask(R(), "x", **k)[1]


def test_08_delayed_response_keeps_the_room_reserved():
    r = R(limits=Limits(positions=9)); [ask(r, i, i, 2500, st=i) for i in "ABC"]; assert "GROSS_LIMIT" not in ask(r, "D", "D", 2400, st="D")[1]
    assert ask(r, "E", "E", 200, st="E", now=9_999_000, ts=9_999_000) == (False, ["GROSS_LIMIT"])        # no answer from the exchange for hours: still reserved


def test_10_insufficient_liquidity_fills_partly_and_releases_the_rest():
    e = desk(1, ("DOGEUSDT",)); fire(e, "DOGEUSDT"); b, a = lv(100, 4); e.on_book("DOGEUSDT", T0 + 300, b, a[:2], T0 + 300); p = e.pf["S"].pos["DOGEUSDT"]
    assert p.qty == pytest.approx(4) and e.risk.report(10_000)["gross"] == pytest.approx(p.qty * p.entry)


def test_unknown_correlation_counts_as_correlated_and_limits_are_frozen():
    r = RiskManager(); assert ask(r, "a", "A")[0] and ask(r, "b", "B")[0] and "CORRELATED" in ask(r, "c", "C", 1000)[1]
    with pytest.raises(Exception): r.limits.gross = 5


# ---- whole-system checks
def series(): return {y: replay.random_walk(9000, s, vol=.0009) for y, s in (("BTCUSDT", 1), ("ETHUSDT", 2), ("SOLUSDT", 3))}


def test_v3_off_is_identical_to_the_original_and_ledger_reconciles(tmp_path):
    out = []
    for v in (0, 1):
        f = str(tmp_path / f"{v}.db"); e = Engine(Config(v3=v), DB(f), "synthetic", benchmarks=False, flow=False); replay.play_bars(e, series()); e.tick(e.now); e.db.flush(); a, bad = audit(f); assert not bad, a; out.append(e)
        assert e.counts["errors"] == 0 and a["approved"] > 20
    assert "S" not in out[0].pf and out[0].risk is None
    e = out[1]; s = e.pf["S"]; assert s.n_r > 5 and abs(sum(v for *_, v in e.risk.exposure().values()) - s.exposure()) < 1 and e.shared.liquidation()[0] <= s.eq + 1e-6
    d = json.loads(e.db.all("select data from proposals order by ts desc limit 1")[0]["data"])["snapshot"]; assert {"ret_1m", "ret_5m", "ret_15m", "ret_60m", "regime", "exposure"} <= set(d)


def test_forensic_audit_catches_tampering(tmp_path):
    f = str(tmp_path / "a.db"); e = Engine(Config(), DB(f), "synthetic", benchmarks=False, flow=False); replay.play_bars(e, series()); e.db.close(); c = sqlite3.connect(f); c.execute("update trades set net=net+5 where id=(select id from trades limit 1)"); c.commit(); c.close()
    assert "each trade's net equals its own fills (fees counted once)" in audit(f)[1]


def test_tokenised_shares_are_told_apart(): assert tokenised("NVDABUSDT") and tokenised("SPCXBUSDT") and not any(tokenised(x) for x in ("ARBUSDT", "SHIBUSDT", "BNBUSDT", "BTCUSDT"))


def test_registry_is_append_only_deduplicated_and_gated(tmp_path):
    f = str(tmp_path / "l.db"); g = Registry(f); [g.experiment(f"e{i}", {}, {"r": i}) for i in range(3)]; assert g.verify() and g.trials() == 3
    with pytest.raises(sqlite3.Error): g.con.execute("delete from experiments where n=2")
    g.con.execute("drop trigger no_update"); g.con.execute("update experiments set result='great' where n=2"); assert not g.verify()
    o = dict(source="live", asset="BTC", strategy="B", ts=1.0, kind="executed"); assert g.add([o, o]) == 1
    with pytest.raises(PermissionError): g.promote("m", {"positive_net_ci": True})


def test_research_features_do_not_see_the_future():
    np = pytest.importorskip("numpy"); pytest.importorskip("numba"); from midas.v3 import research as V
    b = replay.random_walk(160_000, 5); a = [np.array([getattr(x, k) for x in b], float) for k in "ohlcv"]; t = np.array([x.t // 1000 for x in b]); d = V.build(t, *a); c = 150_000; z = [x.copy() for x in a]
    for x in z[:4]: x[c:] *= 1.7
    w = V.build(t, *z); lim = t[c]; cols = ["t", "sid", "passed", *V.FEAT]; q = lambda x: x[x.t < lim][cols].reset_index(drop=True); assert len(q(d)) > 80; __import__("pandas").testing.assert_frame_equal(q(d), q(w))


def test_dead_news_feeds_block_v3_but_not_the_original():
    for v in (0, 1):
        e = desk(v, ("HYPEUSDT",)); e.news.http, e.news.src = object(), {"feed": dict(up=False, last=None)}; assert ("NEWS_BLIND" in fire(e, "HYPEUSDT")) == bool(v)
        next(iter(e.news.src.values()))["last"] = T0 - 60_000; assert "NEWS_BLIND" not in fire(e, "HYPEUSDT", i=1)
