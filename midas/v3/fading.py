"""Fading alarm: is a strategy making less per trade live than its historical test promised? Read-only. It never touches a trade, a size or a limit.

Compared before fees, in hundredths of a percent of the money traded, so account size and fee level cannot distort it. Only a strategy whose test made
money before fees can fade; the rest are listed as having nothing to lose. The bar is deliberately high, because a handful of bad trades is normal."""
import json
import math
from collections import defaultdict
from pathlib import Path

TESTS = {"Trend following (original)": ("G",), "4-hour model (LightGBM)": ("MP", "MQ"), "Momentum": ("B",), "Breakout": ("C",), "Mean reversion": ("D",)}
NAMES = {"B": "Momentum", "C": "Breakout", "D": "Mean reversion", "G": "Trend following", "MP": "4-hour signal", "MQ": "4-hour signal, aggressive"}
RECENT, MIN_TRADES, MIN_DAYS, SURE = 60, 20, 10, 2.5


def expected():
    t = {x["name"]: float(x["gross"].replace("−", "-")) for x in json.loads((Path(__file__).parent / "research_results.json").read_text())["tests"] if x["name"] in TESTS}
    return {p: t[k] for k, ids in TESTS.items() for p in ids}


def judge(rows, test):
    """rows: (entry time in ms, result before fees in bp), newest last. Trades entered on one day move together, so days, not trades, set the margin of error."""
    rows = rows[-RECENT:]; n = len(rows); days = defaultdict(float)
    if not n: return dict(status="collecting", trades=0, live=None, margin=None)
    m = sum(x for _, x in rows) / n
    for t, x in rows: days[int(t // 8.64e7)] += x - m
    k = len(days)
    if n < MIN_TRADES or k < MIN_DAYS: return dict(status="collecting", trades=n, live=m, margin=None)
    margin = SURE * math.sqrt(sum(v * v for v in days.values()) * k / (k - 1)) / n
    status = "on track" if m >= test / 2 else "fading" if m + margin < test else "watch"
    return dict(status=status, trades=n, live=m, margin=margin)


def check(db, until=9e15):
    out = []
    for pid, test in expected().items():
        if test <= 0: out.append(dict(id=pid, name=NAMES[pid], test=test, status="no edge", trades=None, live=None, margin=None)); continue
        r = db.all("select entry_ts t, gross/(qty*entry)*1e4 bp from trades where portfolio=? and exit_ts<=? and qty*entry>0 order by exit_ts desc limit ?", (pid, until, RECENT))
        out.append(dict(id=pid, name=NAMES[pid], test=test) | judge([(x["t"], x["bp"]) for x in reversed(r)], test))
    return out


def lines(f):
    """Plain sentences for the report's findings: only real alarms."""
    return [f"Fading: {x['name']} made {x['live']:+.1f} bp per trade before fees over its last {x['trades']} trades, against {x['test']:+.1f} in its historical test. That gap is bigger than normal bad luck usually explains." for x in f if x["status"] == "fading"]
