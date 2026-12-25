import random

import pytest
from midas.db import DB
from midas.report import build, markdown
from midas.v3 import fading

DAY = 8.64e7; T0 = 1.79e12


def rows(mean, n=60, sd=5, seed=1):
    r = random.Random(seed); return [(T0 + i * DAY / 2, r.gauss(mean, sd)) for i in range(n)]


def test_expected_figures_come_from_the_recorded_research():
    e = fading.expected(); assert e == {"G": 3.0, "MP": 17.3, "MQ": 17.3, "B": -1.7, "C": -1.8, "D": -7.9}


def test_verdicts():
    j = lambda *a, **k: fading.judge(rows(*a, **k), 17.3)["status"]
    assert j(17) == "on track" and j(-5) == "fading" and j(17, n=19) == "collecting" and j(-20, n=12) == "collecting"
    assert j(2, sd=120, seed=1) in ("watch", "on track") and fading.judge([], 17.3)["status"] == "collecting"
    assert fading.judge([(T0 + i * DAY, 2.0 + (150 if i % 2 else -150)) for i in range(60)], 17.3)["status"] == "watch"      # below half, but it could be luck


def test_a_healthy_strategy_rarely_sets_it_off():
    n = sum(any(fading.judge(rows(17.3, 110, 120, s)[:k], 17.3)["status"] == "fading" for k in range(20, 111, 5)) for s in range(200)); assert n < 30
    assert fading.judge([(T0 + i, -50.0 - i % 2) for i in range(60)], 17.3)["status"] == "collecting"      # one bad day is not a trend


def test_only_recent_trades_count():
    assert fading.judge(rows(40, 200) + [(t + 200 * DAY, x) for t, x in rows(-5)], 17.3)["status"] == "fading"


def test_report_reads_trades_and_changes_nothing():
    db = DB(":memory:"); db.put("runs", id="r", mode="live_paper", started=T0)
    for i, (t, bp) in enumerate(rows(-5)): db.put("trades", id=f"t{i}", run="r", portfolio="MP", symbol="BTCUSDT", entry_ts=t, exit_ts=t + 1.44e7, qty=.025, entry=100_000, exit=100_000, gross=2500 * bp / 1e4, fees=2.25, net=0, reason="x", data={}, review={})
    db.flush(); before = db.con.total_changes; f = {x["id"]: x for x in fading.check(db)}
    assert f["MP"]["status"] == "fading" and f["MP"]["live"] == pytest.approx(sum(x for _, x in rows(-5)) / 60) and f["MQ"]["status"] == "collecting" and f["B"]["status"] == "no edge"
    d = build(db, T0, T0 + 60 * DAY); assert any(x.startswith("Fading: 4-hour signal ") for x in d["findings"]) and "| 4-hour signal | +17.3 |" in markdown(d) and db.con.total_changes == before
