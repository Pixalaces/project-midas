import pytest
from midas import replay
from midas.config import Config
from midas.db import DB
from midas.engine import Engine
from midas.strategies import MeanReversion, Momentum
from test_core import T0, lv, prop
from test_v3 import desk, series

Y = "DOGEUSDT"
NV = dict(news=(None, ""), sentiment=(None, ""))


def shot(db=None, strats=None):
    e = desk(1, (Y, "BNBUSDT"), strats or [MeanReversion()]); e.cfg.one_shot = 5000.0
    from midas.v3.oneshot import OneShot
    e.oneshot = OneShot(e, db or e.db); return e


def offer(e, y=Y, i=0, now=T0, st=None):
    st = st or e.strats[0]; p = prop(e.markets[y], stop=.98, tgt=1.05, strategy=st.pid, id=f"p{i}"); e.oneshot.offer(st, p, e.markets[y], NV, now)


def book(e, y, p, t, q=1000.0): e.on_trade(y, t, p, 1, True, t); e.on_book(y, t, *lv(p, q), t)


def test_places_5000_once_keeps_the_strategys_exits_and_never_trades_again():
    e = shot(); offer(e); assert e.oneshot.status() == "order sent"; offer(e, "BNBUSDT", 1); assert e.broker.n_pending(e.oneshot.pf) == 1
    book(e, Y, 100, T0 + 300); x = e.oneshot.pf.pos[Y]; assert x.qty * x.entry == pytest.approx(5000, rel=1e-3) and x.stop == pytest.approx(98, rel=1e-3) and x.hold_ms == 3.6e6
    offer(e, "BNBUSDT", 2, T0 + 300); assert e.broker.n_pending(e.oneshot.pf) == 0
    book(e, Y, 97.9, T0 + 600); book(e, Y, 97.9, T0 + 1000); assert e.oneshot.status() == "finished" and -125 < e.oneshot.pf.net < -100
    offer(e, "BNBUSDT", 3, T0 + 1000); assert e.broker.n_pending(e.oneshot.pf) == 0 and e.oneshot.view()["trades"] == 1


def test_finished_and_open_survive_a_restart():
    e = shot(); offer(e); book(e, Y, 100, T0 + 300); e.db.set("pf:XM", e.oneshot.pf.dump()); e.db.flush(); f = shot(e.db); assert f.oneshot.status() == "trade open"
    book(e, Y, 97.9, T0 + 600); book(e, Y, 97.9, T0 + 1000); e.db.set("pf:XM", e.oneshot.pf.dump()); e.db.flush(); f = shot(e.db); assert f.oneshot.status() == "finished"
    offer(f); assert f.broker.n_pending(f.oneshot.pf) == 0


def test_unfilled_order_keeps_waiting():
    e = shot(); offer(e); book(e, Y, 103, T0 + 300); assert e.oneshot.status() == "waiting" and e.oneshot.pf.cash == 10_000


def test_only_mean_reversion_thin_books_and_vetoes_are_respected():
    e = shot(strats=[MeanReversion(), Momentum()]); offer(e, st=e.strats[1]); assert e.oneshot.status() == "waiting" and not e.oneshot.skipped
    book(e, Y, 100, T0, q=3); offer(e); assert e.oneshot.status() == "waiting" and "TOO_SMALL_FOR_SIZE" in e.oneshot.skipped
    book(e, Y, 100, T0); e.stopped = "x"; offer(e); assert e.oneshot.status() == "waiting" and "EMERGENCY_STOP" in e.oneshot.skipped


def test_every_other_account_is_unchanged():
    out = []
    for n in (0.0, 5000.0):
        e = Engine(Config(v3=1, one_shot=n), DB(":memory:"), "synthetic", benchmarks=False, flow=False); replay.play_bars(e, series()); e.tick(e.now); assert e.counts["errors"] == 0; out.append(e)
    a, b = out; assert "XM" not in a.pf and b.oneshot.pf.n_r == 1
    assert {k: v.stats() for k, v in a.pf.items()} == {k: v.stats() for k, v in b.pf.items() if k != "XM"} and a.totals() == b.totals() and a.skeptic.vetoes == b.skeptic.vetoes
