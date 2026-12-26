import asyncio, json, random
import pytest
from midas.agents import tokenised
from midas.v3.gated import DAY, FEE, SLIP, Gated, weights
from test_v3 import T0, desk

NOW = T0 // DAY * DAY + 300_000


def series(drift, seed, n=170):
    r = random.Random(seed); p = 100.0; o = []
    for _ in range(n): p *= 1 + drift + r.gauss(0, .02); o.append((p, 5e6 + seed))
    return o


def market(drift): return {("BTCUSDT" if i == 0 else f"C{i}USDT"): series(drift, i) for i in range(40)}


class Get:
    """Stand-in for Binance's public endpoints."""
    def __init__(s, bars): s.b, s.day, s.old, s.calls = bars, NOW // DAY * DAY, 0, 0
    async def __call__(s, path, **p):
        s.calls += 1
        if path.endswith("24hr"): return [dict(symbol=k, quoteVolume=str(v[-1][1])) for k, v in s.b.items()]
        if path.endswith("bookTicker"): return [dict(symbol=k, bidPrice=str(v[-1][0]), askPrice=str(v[-1][0] * 1.0002)) for k, v in s.b.items()]
        if "startTime" in p: return [[1_700_000_000_000]]
        v = s.b[p["symbol"]]; return [[s.day - (len(v) - i + s.old) * DAY, "0", "0", "0", str(c), "0", 0, str(q)] for i, (c, q) in enumerate(v)] + [[s.day, "0", "0", "0", "1", "0", 0, "1"]]      # today's unfinished bar must be ignored


def make(drift):
    e = desk(0, ("BTCUSDT",)); g = Get(market(drift)); return e, g, Gated(e, g)


def test_gate_and_limits():
    w, f = weights(market(.004)); assert f["gate"] and f["coins"] == 30 and 0 < sum(w.values()) <= 1 + 1e-9
    w, f = weights(market(-.004)); assert not f["gate"] and w == {}
    b = market(.004); b["BTCUSDT"] = series(-.01, 0); assert weights(b)[0] == {}                       # Bitcoin alone shuts it
    b = {k: v[-100:] for k, v in market(.004).items()}; assert weights(b)[0] == {}                       # too little history


def test_trades_once_a_day_never_borrows_and_adds_up():
    e, g, a = make(.004); asyncio.run(a.step(NOW)); n = len(a.log); assert n > 5 and a.cash >= -1e-6 and a.fees > 0
    asyncio.run(a.step(NOW + 60_000)); assert len(a.log) == n                                            # one rebalance a day
    invested = sum(h["qty"] * h["last"] for h in a.held.values()); assert a.eq == pytest.approx(a.cash + invested * (1 - FEE - SLIP)) and 9900 < a.eq < 10_000
    e.db.flush(); z = Gated(e, g); assert z.dump() == a.dump() and json.dumps(a.view())                                # survives a restart
    e.stopped = "test"; asyncio.run(a.step(NOW + 120_000)); assert not a.held and a.cash == pytest.approx(10_000 + a.realised) and a.realised < 0
    assert all(p["net"] == p["net"] for p in e.positions())


def test_closed_gate_sells_everything_and_old_data_does_nothing():
    e, g, a = make(.004); asyncio.run(a.step(NOW)); assert a.held; g.b = market(-.004); g.day += DAY; asyncio.run(a.step(NOW + DAY)); assert not a.held and a.done == (NOW + DAY) // DAY
    e, g, a = make(.004); g.old = 1
    with pytest.raises(ValueError): asyncio.run(a.step(NOW))
    assert not a.log and a.done is None


def test_stops_for_good_after_a_25_percent_fall():
    e, g, a = make(.004); asyncio.run(a.step(NOW))
    a.cash -= 2600; asyncio.run(a.step(NOW + 60_000)); assert a.halt == "drawdown" and not a.held; k = len(a.log); g.day += DAY; asyncio.run(a.step(NOW + DAY)); assert len(a.log) == k


def test_newer_share_tokens_are_recognised(): assert all(tokenised(x + "BUSDT") for x in ("NBIS", "SQQQ", "RKLB", "MUU")) and not any(tokenised(x) for x in ("BNBUSDT", "ARBUSDT", "SHIBUSDT", "TRBUSDT", "BBUSDT"))
