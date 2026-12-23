"""The existing MIDAS hourly rules A-E, frozen exactly as specified in the 22 Dec 2026 review, each on its own 10,000 ledger.

They keep their own rules (no stop loss, 500 per entry, fixed cost formula) so they stay a fair, unchanged yardstick.
The six-agent risk limits do NOT apply here."""
from datetime import datetime, timezone

SYMS = ("BTCUSDT", "DOGEUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT")     # alphabetical priority
K = .9995 * .999 / (1.0005 * 1.001)
HOUR = 3_600_000
HOLD = dict(A=4, B=4, C=12, D=24, E=12)


def net(buy, sell): return 500 * (sell / buy * K - 1)


def signal(rule, bars):
    """bars: closed hourly bars, oldest first. Compared as close < k*prev to avoid the 98/100-1 float trap."""
    if len(bars) < 2 or bars[-1].t - bars[-2].t != HOUR: return False
    b, p = bars[-1], bars[-2]
    below = lambda x: round(b.c * 1000, 9) < round((1000 - x * 10) * p.c, 9)
    if rule == "A": return below(2)
    if rule == "C": return below(2.5)
    if rule == "B":
        w = bars[-169:-1]
        return len(w) == 168 and below(1.5) and b.v > 2 * sum(x.v for x in w) / 168
    w = bars[-721:-1]
    if len(w) < 720: return False
    m = sum(x.c for x in w) / 720
    return below(3) and b.c >= m if rule == "D" else below(2) and b.c < m


class Benchmark:
    def __init__(s, rule):
        s.rule, s.id = rule, "M" + rule
        s.name = f"MIDAS rule {rule} (frozen)"
        s.cash = 10_000.0; s.pos = {}; s.seen = {}; s.day = None; s.day_pnl = 0.0
        s.trades = []; s.eq = s.peak = 10_000.0; s.max_dd = 0.0

    def scan(s, now, markets, emit):
        """Call once a minute."""
        d = datetime.fromtimestamp(now / 1000, timezone.utc).date().isoformat()
        if d != s.day: s.day, s.day_pnl = d, 0.0
        for y in SYMS:
            m = markets.get(y)
            if not m or m.last is None: continue
            fresh = now - m.trade_ts <= 30_000 and m.live_ready
            bars = list(m.tf["1h"].bars)
            close = bars[-1].t + HOUR if bars else 0
            live = bool(bars) and now <= close + 180_000 and signal(s.rule, bars)
            if live: s.seen.setdefault((y, close), now)      # noted even while still holding
            if y in s.pos:
                buy, ts = s.pos[y]
                if fresh and m.trade_ts > ts + HOLD[s.rule] * HOUR:
                    n = net(buy, m.last); s.pos.pop(y)
                    s.cash += 500 + n; s.day_pnl += n
                    s.trades.append((y, ts, now, buy, m.last, n)); emit(s, y, ts, now, buy, m.last, n)
                continue                    # exit then skip this symbol until the next scan
            if not (live and fresh and s.seen[(y, close)] < m.trade_ts <= now): continue
            if len(s.pos) >= 3 or s.day_pnl <= -200: continue
            s.pos[y] = (m.last, now); s.cash -= 500
        s.seen = {k: v for k, v in s.seen.items() if now - k[1] < HOUR}

    def mark(s, markets):
        s.eq = s.cash + sum(500 + net(b, markets[y].last or b) for y, (b, _) in s.pos.items())
        s.peak = max(s.peak, s.eq); s.max_dd = max(s.max_dd, 1 - s.eq / s.peak)

    def dump(s): return dict(cash=s.cash, pos=s.pos, day=s.day, day_pnl=s.day_pnl, trades=s.trades, peak=s.peak, max_dd=s.max_dd)

    def restore(s, d):
        s.__dict__.update(d); s.pos = {k: tuple(v) for k, v in s.pos.items()}; s.trades = [tuple(t) for t in s.trades]

    def stats(s):
        n = [t[5] for t in s.trades]
        w, l = [x for x in n if x > 0], [x for x in n if x <= 0]
        return dict(id=s.id, name=s.name, equity=s.eq, cash=s.cash, net=s.eq - 10_000, realised=sum(n), gross=None, fees=None, trades=len(n), wins=len(w), losses=len(l),
                    win_rate=len(w) / len(n) if n else None, profit_factor=sum(w) / -sum(l) if l and sum(l) else None,
                    expectancy=sum(n) / len(n) if n else None, avg_r=None, max_dd=s.max_dd, open=len(s.pos), halt=None, benchmark=True)
