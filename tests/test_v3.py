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
    if e.risk: e.shared.offer(st, p, m, dict(news=(None, ''), sentiment=(None, '')), T0, True)
    return [c for c, _ in v]


# ---- the 9:05am defect
def test_0905_defect_exists_in_original_and_is_fixed_in_v3():
    e = desk(0); assert [fire(e, y) for y in e.markets] == [[], [], []] and e.broker.n_pending(e.pf["F"]) == 3        # reproduces the bug
    e = desk(1); r = [fire(e, y) for y in list(e.markets)]; assert r == [[], [], []] and e.broker.n_pending(e.pf["F"]) == 3      # the original account is an unchanged control
    assert e.broker.n_pending(e.pf["S"]) == 2 and e.shared.refused["CORRELATED"] == 1 and len(e.risk.exposure()) == 2


def test_two_strategies_same_coin_same_second_take_one_shared_position():
    e = desk(1, ("NEARUSDT",), [Consensus(), Momentum()]); assert fire(e, "NEARUSDT", "F") == [] and fire(e, "NEARUSDT", "B") == []
    e.on_book("NEARUSDT", T0 + 300, *lv(100), T0 + 300); assert len(e.pf["S"].pos) == 1 and e.pf["F"].pos and e.pf["B"].pos and e.shared.refused['ALREADY_IN'] == 1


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
        e = desk(v, ("HYPEUSDT",)); e.news.http, e.news.src = object(), {"feed": dict(up=False, last=None)}; assert fire(e, "HYPEUSDT") == []
        if v: assert e.shared.refused == {"NEWS_BLIND": 1} and not e.pf["S"].entries


def test_v3_leaves_every_original_account_and_the_control_identical():
    out = []
    for v in (0, 1):
        e = Engine(Config(v3=v), DB(":memory:"), "synthetic", benchmarks=False, flow=False); replay.play_bars(e, series()); e.db.flush()
        out.append(e.db.all("select portfolio,symbol,entry,qty,net from trades where portfolio!='S' order by entry_ts,portfolio,symbol"))
        if v: assert e.shared.taken and "Z" not in e.shared.taken
    assert len(out[0]) > 40 and out[0] == out[1]


def test_cancelled_order_releases_its_room():
    e = desk(1); e.pf["F"].halt = "daily"; assert fire(e, "HYPEUSDT"); assert e.risk.exposure() and len(e.shared.maker.live["HYPEUSDT"]) == 1; e.flatten(e.pf["S"], "daily loss limit", T0); e.shared.minute(T0); assert not e.risk.exposure()


# ---- slow trend rule
def trend(closes=None, v=1): 
    from midas.v3.trend import DAY, TrendAccount
    a = TrendAccount(Config()); d0 = T0 // DAY * DAY; return a, [(d0 - (210 - i) * DAY, c) for i, c in enumerate(closes or [50 + i * .1 for i in range(210)])], DAY


def test_trend_trades_the_registered_weight_and_reconciles():
    a, b, DAY = trend(); m = desk(0, ("BTCUSDT",)).markets; assert a.load(b, T0) and a.target == .25; a.scan(T0, m); a.scan(T0, m); assert len(a.log) in (1, 2) and a.qty * 100 == pytest.approx(2500, rel=.01)
    assert not a.load(b[:-1], T0) and not a.load(b[:100] + b[101:], T0); n = len(a.log); a.scan(T0 + 1, m); assert len(a.log) == n
    c = [x[:] for x in map(list, b)]; c[-1][1] = 1.0; assert a.load(c, T0) and a.target == 0; a.scan(T0, m); assert a.qty == 0 and a.cash == pytest.approx(10_000 + a.realised) and a.eq < 10_000
    from midas.v3.trend import TrendAccount; z = TrendAccount(Config()); z.restore(json.loads(json.dumps(a.dump()))); assert z.dump() == a.dump()


def test_trend_never_trades_on_old_data_and_obeys_loss_limits():
    a, b, DAY = trend(); m = desk(0, ("BTCUSDT",)).markets; a.scan(T0, m); assert not a.log                     # no daily data yet
    a.load(b, T0); a.scan(T0 + 10_000, m); assert not a.log                                                       # stale book
    a.scan(T0, m); assert a.qty; a.peak = a.eq / .89; a.scan(T0, m); assert a.halt == "drawdown" and a.qty == 0; a.scan(T0, m); assert a.qty == 0


# ---- resting order study
def test_maker_study_needs_the_queue_to_clear():
    from midas.v3.maker import MakerStudy
    e = desk(0, ("BTCUSDT",)); m = e.markets["BTCUSDT"]; s = MakerStudy(e.db); s.add("a", m, 100, T0); o = s.live["BTCUSDT"][0]; px, q = o["px"], o["queue"]
    s.on_trade("BTCUSDT", px, q * .9, False, T0 + 1); s.on_trade("BTCUSDT", px, q * 9, True, T0 + 2); assert o["filled"] == 0        # touched, and buyers do not fill a resting buy
    s.on_trade("BTCUSDT", px, q * .1 + o["qty"] / 2, False, T0 + 3); assert o["filled"] == pytest.approx(o["qty"] / 2); s.on_trade("BTCUSDT", px * .999, .01, False, T0 + 4); assert o["filled"] == o["qty"]
    s.add("b", m, 100, T0); s.on_trade("BTCUSDT", px * .9, 1e9, False, T0 + 61_000); assert not s.live["BTCUSDT"][1]["filled"]     # expired
    s.tick(e.markets, T0 + 3_600_000); e.db.flush(); assert s.summary(e.db)["fill_rate"] == .5


def test_agent_comparison_removes_only_the_named_agent():
    from midas.v3.variants import without_agents
    v = dict(scout=(.6, ""), news=(-.9, ""), sentiment=(.5, ""), charts=(.8, "")); e = desk(0, ("BTCUSDT",)); m = e.markets["BTCUSDT"]; r = {s.pid: s.signal(m, dict(votes=lambda _: v)) for s in [Consensus(), *without_agents()]}
    assert r["F"] is None and r["XS"] is None and r["XN"][-1]["votes"].keys() == {"scout", "sentiment", "charts"} and r["XB"][-1]["consensus"] == pytest.approx(.7)


def test_backup_is_verified_and_never_overwritten(tmp_path):
    from midas.v3.backup import before_v3
    f = str(tmp_path / "live.db"); d = DB(f); d.put("equity", run="x", ts=1, portfolio="A", equity=1, cash=1, dd=0); d.close(); a = before_v3(f); assert a["ok"] and a["path"]
    d = DB(f); d.put("equity", run="x", ts=2, portfolio="A", equity=1, cash=1, dd=0); d.close(); b = before_v3(f); assert b["sha256"] == a["sha256"]
    open(tmp_path / "bad.db", "w").write("not a database" * 100); assert not before_v3(str(tmp_path / "bad.db"))["ok"]


# ---- 4-hour signal and paper futures
def fut(size=1.0, daily=.05, dd=.25):
    from midas.v3.futures import FuturesAccount
    return FuturesAccount(Config(), "MQ", "x", size, daily, dd)


def test_futures_account_adds_up_and_never_uses_leverage():
    H = 3_600_000; a = fut(); t = 1000 * H + 600_000; a.limits(0, t); assert a.open([(100, 50), (101, 1e6)], t) and a.qty * a.entry <= 10_000 and 100 < a.entry < 101
    a.pay([(1000 * H, .5), (1001 * H + 40, .0001)], 100); f = a.funding; assert f == pytest.approx(a.qty * .01) and a.pay([(1001 * H + 40, .0001)], 100) is None and a.funding == f     # before entry: free. Same hour: once
    r = a.shut([(110, 1e6)], t + 4 * H, "4 hours up"); assert r["net"] == pytest.approx(a.cash - 10_000) and a.cash == pytest.approx(10_000 + a.gross - a.fees - a.funding) and not a.qty
    b = fut(); b.restore(json.loads(json.dumps(a.dump()))); assert b.dump() == a.dump()
    with pytest.raises(AssertionError): fut(1.01)


def test_futures_limits_and_thin_book():
    a = fut(); a.limits(0, 0); a.open([(100, 1e6)], 0); assert a.shut([(99, 1)], 1, "x") is None and a.qty       # not enough buyers: nothing is invented
    a.limits(94, 1); assert a.halt == "daily"; a.limits(94, 86_400_000); assert a.halt is None; a.limits(74, 86_400_001); assert a.halt == "drawdown"; a.limits(100, 2 * 86_400_000); assert a.halt == "drawdown"


def bars_for_signal(now, seed=4):
    ms = {"1m": 60_000, "5m": 300_000, "15m": 900_000, "1h": 3_600_000, "4h": 14_400_000, "1d": 86_400_000}; g = random.Random(seed); o = {}
    for k, w in ms.items():
        p = 100.0; b = []; n = {"1m": 1500, "1d": 200}.get(k, 400); e = now // w * w
        for i in range(n): q = p * (1 + g.gauss(0, .002)); b.append((e - (n - i) * w, p, max(p, q) * 1.0005, min(p, q) * .9995, q, 1000 + g.random() * 500)); p = q
        o[k] = b
    return o


def test_signal_refuses_gaps_and_old_data():
    from midas.v3.signal4h import features, model, predict
    now = 1_700_001_000_000 // 1_800_000 * 1_800_000; k = bars_for_signal(now); f = features(k, now); assert set(f) == set(model()["features"]) and abs(predict(f)) < .05
    for bad in (dict(k, **{"5m": k["5m"][:-1]}), dict(k, **{"1h": k["1h"][:-9] + k["1h"][-8:]}), dict(k, **{"1d": k["1d"][-50:]})):
        with pytest.raises(ValueError): features(bad, now)


def test_futures_desk_trades_once_holds_four_hours_and_stops():
    import asyncio
    from midas.v3 import futures as X
    e = Engine(Config(v3=1, latency_ms=0), DB(":memory:"), "synthetic", [Consensus()]); H = 3_600_000; now = 500_000 * H + 10_000; box = dict(px=100.0, dead=False, asked=0)
    async def get(path, **q): raise AssertionError
    d = X.Desk(e, None, get)
    async def info(**b):
        if box["dead"]: raise OSError("down")
        if b["type"] == "l2Book": return dict(time=box["now"], levels=[[dict(px=str(box["px"]), sz="1e6")], [dict(px=str(box["px"] * 1.0001), sz="1e6")]])
        return [dict(time=h * H, fundingRate="0.0001") for h in range(b["startTime"] // H, box["now"] // H + 1)]
    async def signal(t): box["asked"] += 1; return box.get("sig", .01), 100.0, []
    d.info, d.signal = info, signal
    def go(t): box["now"] = t; asyncio.run(d.step(t))
    go(now); a, b = d.accounts; assert a.qty * a.entry == pytest.approx(2500, rel=.01) and b.qty * b.entry == pytest.approx(10_000, rel=.01); go(now + 20_000); assert box["asked"] == 1
    go(now + H); assert b.funding == pytest.approx(b.qty * .01); box["sig"] = -1; box["dead"] = True
    with pytest.raises(OSError): go(now + 4 * H)
    assert b.qty; box["dead"] = False; box["px"] = 102.0; go(now + 4 * H + 20_000); assert not a.qty and not b.qty and b.wins == 1 and b.funding == pytest.approx(sum([.01, .0102 * 3]) * b.log[0]["qty"], rel=.02)
    e.db.flush(); assert len(e.db.all("select * from trades where portfolio in ('MP','MQ')")) == 2 and e.totals()["trades"] == 0
    box["sig"] = 1; go(now + 5 * H); assert b.qty; e.stopped = "test"; go(now + 5 * H + 20_000); assert not b.qty; e.stopped = None; b.halt = "drawdown"; e.resume("MQ", now); assert b.halt is None


def test_live_signal_matches_research():
    np = pytest.importorskip("numpy"); pytest.importorskip("numba"); from midas.v3 import research as V; from midas.v3.signal4h import features
    b = replay.random_walk(200_000, 6); v = [np.array([getattr(x, k) for x in b], float) for k in "ohlcv"]; t = np.array([x.t // 1000 for x in b]); z = V.build(t, *v, rate=1 / 6); z = z[(z.sid == "Z") & (z.t % 1800 == 0) & (z.t > t[-1] - 20 * 86400)]; assert len(z) > 20
    A = {y: V.tf(t, *v, m) for y, m in (("1m", 1), ("5m", 5), ("15m", 15), ("1h", 60), ("4h", 240), ("1d", 1440))}
    for r in z.iloc[::9].to_dict("records"):
        k = {y: [(int(q["t"][i]) * 1000, *(float(q[c][i]) for c in "ohlcv")) for i in range(max(0, e - 1600), e)] for y, q in A.items() for e in [np.searchsorted(q["close_t"], r["t"], "right")]}; f = features(k, int(r["t"]) * 1000)
        for c in V.FEAT: assert r[c] != r[c] or f[c] == pytest.approx(r[c], rel=1e-4, abs=1e-5), c


def test_paused_strategy_keeps_trading_alone_but_not_in_the_shared_account():
    e = desk(1, ("NEARUSDT",), [Consensus(), Momentum()]); e.cfg.v3_paused = "F"; assert fire(e, "NEARUSDT", "F") == [] and e.broker.n_pending(e.pf["F"]) == 1 and e.broker.n_pending(e.pf["S"]) == 0
    assert e.shared.refused == {"STRATEGY_PAUSED": 1} and not e.risk.exposure(); fire(e, "NEARUSDT", "B"); assert e.broker.n_pending(e.pf["S"]) == 1
