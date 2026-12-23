import math, pathlib, random, re, time
import pytest
from midas import replay
from midas.agents import Chief, Skeptic
from midas.benchmark import HOUR, Benchmark, K, net, signal
from midas.broker import Position
from midas.config import Config
from midas.db import DB
from midas.engine import Engine
from midas.market import Bar, Market, Series, correlation
from midas.strategies import ALL, Momentum, Placebo, Proposal

T0 = 1_700_006_400_000


def eng(strats=None, cfg=None, db=None, **k):
    return Engine(cfg or Config(), db or DB(":memory:"), "synthetic", strats, benchmarks=False, **k)


def lv(p, q=1000.0, n=20, step=1e-4, sp=1e-4): return [(p * (1 - sp / 2 - i * step), q) for i in range(n)], [(p * (1 + sp / 2 + i * step), q) for i in range(n)]


def setup(p=100.0, q=1000.0, **k):
    e = eng([Momentum()], **k); m = e.market("BTCUSDT"); r = random.Random(1)
    for tf, ms in (("1m", 60_000), ("5m", 300_000), ("15m", 900_000), ("1h", 3_600_000), ("4h", 14_400_000)):
        m.load(tf, [Bar(T0 - (400 - i) * ms, p, p * 1.002, p * .998, p * (1 + r.gauss(0, 1e-4)), 10, 1000, 500, 3) for i in range(400)])
    b, a = lv(p, q); e.on_trade("BTCUSDT", T0, p, 1, True, T0); e.on_book("BTCUSDT", T0, b, a, T0)
    return e, m


def prop(m, stop=.99, tgt=1.03, **k):
    a = m.ask; cost = 20 + m.spread_bps
    d = dict(id="p1", ts=T0, strategy="B", name="x", symbol=m.sym, entry=a, stop=a * stop, targets=[(a * tgt, 1.0)], hold_ms=3.6e6, trail=None, trail_after=None, invalid=None, evidence={}, votes={},
             gross_bps=(tgt - 1) * 1e4, cost_bps=cost, net_bps=(tgt - 1) * 1e4 - cost, risk_bps=(1 - stop) * 1e4 + cost)
    return Proposal(**{**d, **k})


def ask(e, m, p, now=T0):
    pf = e.pf["B"]; n = e.skeptic.size(pf, p)
    t, v = e.skeptic.review(p, pf, e.strats[0], m, n, now, e.news, e.sentiment)
    return pf, n, t, [c for c, _ in v]


# ---------------------------------------------------------------- indicators and look-ahead
def test_indicators_match_textbook_definitions():
    r = random.Random(4); s = Series("1m"); c = []; p = 100.0; tr = []; g = []; l = []
    for i in range(200):
        o = p; p *= 1 + r.gauss(0, .002); b = Bar(i * 60_000, o, max(o, p) * 1.001, min(o, p) * .999, p, 1, p); 
        if c: tr.append(max(b.h - b.l, abs(b.h - c[-1]), abs(b.l - c[-1]))); g.append(max(p - c[-1], 0)); l.append(max(c[-1] - p, 0))
        c.append(p); s.close_bar(b)
    w = lambda x: __import__("functools").reduce(lambda a, v: (a * 13 + v) / 14, x[14:], sum(x[:14]) / 14)
    assert s.atr == pytest.approx(w(tr)); assert s.rsi == pytest.approx(100 - 100 / (1 + w(g) / w(l)))
    e = c[0]
    for x in c[1:]: e = x * 2 / 22 + e * 20 / 22
    assert s.ema[21] == pytest.approx(e)
    lo, mid, hi = s.bbands(); m = sum(c[-20:]) / 20
    assert mid == pytest.approx(m) and hi - mid == pytest.approx(2 * math.sqrt(sum((x - m) ** 2 for x in c[-20:]) / 20))


def test_bars_aggregate_exactly():
    m = Market("X"); r = random.Random(2); t = T0; raw = []
    while t < T0 + 1_800_000: raw.append((t, 100 + r.gauss(0, 1), r.random(), r.random() < .5)); t += r.randrange(50, 9000)
    for x in raw: m.on_trade(*x)
    m.roll(T0 + 1_800_000)
    for tf, ms in (("1m", 60_000), ("5m", 300_000), ("15m", 900_000)):
        for b in m.tf[tf].bars:
            x = [y for y in raw if b.t <= y[0] < b.t + ms]
            assert (b.o, b.c, b.h, b.l, b.n) == (x[0][1], x[-1][1], max(y[1] for y in x), min(y[1] for y in x), len(x)) and b.v == pytest.approx(sum(y[2] for y in x))
        assert len(m.tf[tf].bars) == 1_800_000 // ms


def test_no_look_ahead_future_prices_cannot_change_past_decisions():
    a = replay.random_walk(6000, 3); cut = 4500; r = random.Random(9)
    b = a[:cut] + [Bar(x.t, *(v * r.uniform(.5, 2) for _ in [0] for v in [x.o] * 1), x.h * 2, x.l * .4, x.c, x.v, x.qv) for x in a[cut:]]
    out = []
    for s in (a, b):
        e = eng(flow=False); replay.play_bars(e, {"BTCUSDT": s}); e.db.flush()
        out.append(e.db.all("select ts,strategy,decision,json_extract(data,'$.entry') p from proposals where ts<? order by ts,strategy", (a[cut].t,)))
    assert len(out[0]) > 5 and out[0] == out[1]


# ---------------------------------------------------------------- the Skeptic cannot be bypassed
def test_broker_refuses_entry_without_ticket_or_with_altered_order():
    e, m = setup(); p = prop(m); pf, n, t, v = ask(e, m, p); assert t and not v
    for bad in (None, "forged"):
        with pytest.raises(PermissionError): e.broker.buy(pf, p, n, bad, T0)
    with pytest.raises(PermissionError): e.broker.buy(pf, p, n * 2, t, T0)       # bigger than approved, and the ticket is burnt
    with pytest.raises(PermissionError): e.broker.buy(pf, p, n, t, T0)
    _, n, t, _ = ask(e, m, p); e.broker.buy(pf, p, n, t, T0)
    with pytest.raises(PermissionError): e.broker.buy(pf, p, n, t, T0)           # single use


def test_chief_never_buys_over_a_veto():
    c = Chief(None); good = {k: (1.0, "") for k in ("scout", "news", "sentiment", "charts")}
    for code in ("EMERGENCY_STOP", "COSTS_EAT_PROFIT", "STALE_BOOK", "ALREADY_IN", "CORRELATED", "ANYTHING"): assert c.decide(None, good, [(code, "")])[0] != "BUY"
    assert c.decide(None, good, [])[0] == "BUY"
    assert c.decide(None, {**good, "news": (-1, ""), "sentiment": (None, "")}, [])[0] == "SKIP"


@pytest.mark.parametrize("change,code", [
    (lambda e, m, p: setattr(m, "book_ts", T0 - 5000), "STALE_BOOK"), (lambda e, m, p: setattr(m, "trade_ts", T0 - 60_000), "STALE_TRADES"), (lambda e, m, p: setattr(m, "live_ready", False), "DATA_GAP"),
    (lambda e, m, p: m.on_book(T0, *lv(100, sp=.002)), "WIDE_SPREAD"), (lambda e, m, p: m.on_book(T0, *lv(100, q=.1)), "THIN_BOOK"), (lambda e, m, p: setattr(e, "stopped", "x"), "EMERGENCY_STOP"),
    (lambda e, m, p: setattr(e.pf["B"], "halt", "daily"), "PORTFOLIO_HALT"), (lambda e, m, p: setattr(m.tf["5m"], "atr", 5), "EXCESS_VOLATILITY"), (lambda e, m, p: setattr(m, "depth_ema", m.depth_usd * 10), "LIQUIDITY_TRAP"),
    (lambda e, m, p: p.__dict__.update(prop(m, .998, 1.002).__dict__), "COSTS_EAT_PROFIT"), (lambda e, m, p: p.__dict__.update(prop(m, .98, 1.015).__dict__), "POOR_RISK_REWARD"),
    (lambda e, m, p: e.pf["B"].entries.extend([T0 - 1] * 6), "OVERTRADING"), (lambda e, m, p: setattr(m, "imb_ema", -.9), "BOOK_AGAINST"), (lambda e, m, p: setattr(e.pf["B"], "cash", 0), "NO_CAPITAL")])
def test_each_veto_fires(change, code):
    e, m = setup(); p = prop(m); change(e, m, p); _, _, t, v = ask(e, m, p); assert t is None and code in v


def test_correlated_exposure_veto():
    e, m = setup(); pf = e.pf["B"]
    for y in ("AUSDT", "BUSDT"):
        e.markets[y] = m; pf.pos[y] = Position(qty=1, entry=1, symbol=y)
    assert correlation(m.returns(), m.returns()) == pytest.approx(1); assert "CORRELATED" in ask(e, m, prop(m))[3]


# ---------------------------------------------------------------- execution realism
def test_order_waits_for_latency_walks_book_pays_fee():
    e, m = setup(q=30); p = prop(m, stop=.97, tgt=1.08); pf, n, t, v = ask(e, m, p); assert not v; e.broker.buy(pf, p, n, t, T0)
    b, a = lv(100, 30); e.on_book("BTCUSDT", T0 + 100, b, a, T0 + 100); assert not pf.pos                  # still in flight
    e.on_book("BTCUSDT", T0 + 260, b, a, T0 + 260); pos = pf.pos["BTCUSDT"]
    assert pos.entry > a[0][0] or pos.qty <= 15; assert pos.fees == pytest.approx(pos.qty * pos.entry * .001); assert pf.cash == pytest.approx(10_000 - pos.qty * pos.entry - pos.fees)


def test_entry_partial_fill_and_price_runaway():
    e, m = setup(); p = prop(m); pf, n, t, _ = ask(e, m, p); e.broker.buy(pf, p, n, t, T0)
    b, a = lv(100, 2); a = a[:3]; e.on_book("BTCUSDT", T0 + 300, b, a, T0 + 300)
    assert pf.pos["BTCUSDT"].qty == pytest.approx(3) and e.db.q                                             # half of 3 levels of 2
    e, m = setup(); p = prop(m); pf, n, t, _ = ask(e, m, p); e.broker.buy(pf, p, n, t, T0)
    e.on_book("BTCUSDT", T0 + 300, *lv(101), T0 + 300); assert not pf.pos and pf.cash == 10_000 and e.broker.missed == 1


def test_gap_through_stop_fills_at_the_worse_price():
    e, m = setup(); p = prop(m); pf, n, t, _ = ask(e, m, p); e.broker.buy(pf, p, n, t, T0); e.on_book("BTCUSDT", T0 + 300, *lv(100), T0 + 300)
    e.on_book("BTCUSDT", T0 + 1000, *lv(95), T0 + 1000); e.on_book("BTCUSDT", T0 + 1300, *lv(94), T0 + 1300); e.db.flush()
    x = e.db.all("select * from trades")[0]; assert x["exit"] < 94.01 and x["reason"] == "stop" and x["r"] < -2


def test_size_never_risks_more_than_half_a_percent_or_uses_leverage():
    e, m = setup()
    for s in (.5, .9, .97, .99, .995, .999):
        p = prop(m, stop=s); n = e.skeptic.size(e.pf["B"], p); assert n * p.risk_bps / 1e4 <= 50.0001 and n <= 2500.0001
    with pytest.raises(AssertionError): Config.load(max_positions=5)


def test_stop_only_ever_tightens():
    p = Position(stop=100.0); assert not p.raise_stop(99) and p.stop == 100; assert p.raise_stop(101) and p.stop == 101
    src = "".join(f.read_text() for f in pathlib.Path("midas").glob("*.py")) if pathlib.Path("midas").exists() else ""
    assert len(re.findall(r"\.stop = ", src)) == 1


# ---------------------------------------------------------------- limits and recovery
def opened(**k):
    e, m = setup(**k); p = prop(m); pf, n, t, _ = ask(e, m, p); e.broker.buy(pf, p, n, t, T0); e.on_book("BTCUSDT", T0 + 300, *lv(100), T0 + 300); e.tick(T0 + 1000); return e, m, pf


@pytest.mark.parametrize("start,halt", [(None, "daily"), (11_200, "drawdown")])
def test_loss_limits_close_positions_and_block(start, halt):
    e, m, pf = opened(); pf.pos["BTCUSDT"].stop = 1.0
    if start: pf.peak = start; pf.day_start = pf.eq
    pf.cash -= 320 if halt == "daily" else 0
    e.tick(T0 + 2000); assert pf.halt == halt; e.on_book("BTCUSDT", T0 + 2500, *lv(100), T0 + 2500); assert not pf.pos
    e.tick(T0 + 86_400_000); assert pf.halt == (None if halt == "daily" else "drawdown")


def test_emergency_stop_flattens_blocks_and_survives_restart(tmp_path):
    f = str(tmp_path / "a.db"); e, m, pf = opened(db=DB(f)); e.emergency_stop("test", T0 + 2000); e.on_book("BTCUSDT", T0 + 2400, *lv(100), T0 + 2400); assert not pf.pos; e.tick(T0 + 3000); e.db.close()
    e2, m2 = setup(db=DB(f)); assert e2.stopped == "test" and "EMERGENCY_STOP" in ask(e2, m2, prop(m2))[3]; e2.resume(); assert ask(e2, m2, prop(m2))[2]


def test_open_position_survives_a_crash(tmp_path):
    f = str(tmp_path / "a.db"); e, m, pf = opened(db=DB(f)); e.db.flush(); q = pf.pos["BTCUSDT"].qty        # no clean shutdown
    e2, _ = setup(db=DB(f)); p2 = e2.pf["B"]; assert p2.pos["BTCUSDT"].qty == q and p2.cash == pf.cash
    e2.on_book("BTCUSDT", T0 + 5000, *lv(98), T0 + 5000); e2.on_book("BTCUSDT", T0 + 5400, *lv(98), T0 + 5400); assert not p2.pos


# ---------------------------------------------------------------- does the whole thing tell the truth?
def test_money_is_conserved_and_random_prices_make_no_profit():
    e = eng(flow=False); replay.play_bars(e, {"BTCUSDT": replay.random_walk(20_000, 11), "ETHUSDT": replay.random_walk(20_000, 12)}); n = 0
    for pf in e.pf.values():
        x = e.db.all("select sum(net) n, sum(fees) f, count(*) c from trades where portfolio=?", (pf.id,))[0]; n += x["c"]
        held = sum(p.gross - p.fees + p.qty * (e.markets[p.symbol].bid - p.entry) for p in pf.pos.values())
        assert pf.eq - pf.start == pytest.approx((x["n"] or 0) + held, abs=1e-6)
    assert n > 60 and sum(p.eq - p.start for p in e.pf.values()) < 0 and e.counts["errors"] == 0


def test_a_planted_pattern_is_found():
    """Positive control: if trends really persisted, the desk must profit, otherwise the engine itself is broken."""
    r = random.Random(5); out = []; p = 100.0; d = 0.0
    for i in range(20_000):
        if i % 240 == 0: d = r.choice((0, 0, .0005, -.0005))
        o = p; p *= 1 + r.gauss(d, .0004); v = 1000 * (4 if i % 240 < 30 and d else 1) * r.lognormvariate(0, .3)
        out.append(Bar(T0 + i * 60_000, o, max(o, p) * 1.0002, min(o, p) * .9998, p, v, v * p))
    e = eng([ALL["C"](), Placebo()], flow=False); replay.play_bars(e, {"BTCUSDT": out}); c, z = e.pf["C"], e.pf["Z"]
    assert c.n_r >= 10 and c.net > 0 and c.sum_r / c.n_r > z.sum_r / max(1, z.n_r)


def test_package_contains_no_way_to_place_a_real_order():
    src = "".join(f.read_text() for f in (pathlib.Path(__file__).parent.parent / "midas").glob("*.py"))
    for bad in ("/api/v3/order", "/fapi/v1/order", "X-MBX-APIKEY", "signature=", "ccxt", "withdraw", "listenKey"): assert bad not in src


# ---------------------------------------------------------------- frozen MIDAS rules: yesterday's three regression tests
def hb(c, t=T0): return [Bar(t + i * HOUR, x, x, x, x, 1.0) for i, x in enumerate(c)]


def test_midas_threshold_is_exact():
    assert not signal("A", hb([100, 98.00])) and signal("A", hb([100, 97.99])) and not signal("C", hb([100, 97.5])) and signal("C", hb([100, 97.49]))
    assert not signal("A", [Bar(T0, 1, 1, 1, 100), Bar(T0 + 2 * HOUR, 1, 1, 1, 90)])        # missing hour is never bridged


def bm(prices, t):
    out = {}
    for y, c in prices.items(): m = Market(y); m.load("1h", hb(c, t - len(c) * HOUR)); m.last = c[-1]; out[y] = m
    return out


def test_midas_exit_then_reentry_timing_and_pnl():
    assert net(100, 98) == pytest.approx(-11.47, abs=.005) and net(1, 1) == pytest.approx(-1.4978, abs=.001)
    b = Benchmark("A"); t = T0; mk = bm({"BTCUSDT": [100, 97.9]}, t); m = mk["BTCUSDT"]; log = []; em = lambda *a: log.append(a)
    def scan(at, fresh=True):
        if fresh: m.trade_ts = at - 500
        b.scan(at, mk, em)
    scan(t + 20_000); assert not b.pos; scan(t + 80_000); assert b.pos["BTCUSDT"][1] == t + 80_000
    m.load("1h", hb([100, 97.9, 97.9, 97.9, 97.9, 95.0], t - 2 * HOUR)); f = t + 4 * HOUR
    scan(f + 20_000); assert not log; scan(f + 81_000); assert len(log) == 1 and not b.pos          # exit, then skip until the next scan
    scan(f + 141_000); assert b.pos["BTCUSDT"][1] == f + 141_000


def test_midas_capacity_and_daily_halt():
    y = ("BTCUSDT", "DOGEUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT"); mk = bm({k: [100, 97] for k in y}, T0)
    def go(pnl):
        b = Benchmark("A"); b.scan(T0 + 1000, mk, None); b.day_pnl = pnl
        for m in mk.values(): m.trade_ts = T0 + 60_000
        b.scan(T0 + 61_000, mk, None); return sorted(b.pos)
    assert go(-199.99) == ["BTCUSDT", "DOGEUSDT", "ETHUSDT"] and go(-200) == []
