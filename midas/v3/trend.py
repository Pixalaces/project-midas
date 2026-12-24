"""The slow trend rule, exactly as registered: BTC daily close against its 28, 50, 100 and 200-day means, a quarter of the 25% cap for each one it is above.

Own 10,000 ledger. Market orders into the visible book, normal fees. It obeys the same daily-loss and drawdown stops as every other account.
Nothing is bought on missing or old daily data."""
DAY = 86_400_000
WINDOWS = (28, 50, 100, 200)
SYM = "BTCUSDT"


def weight(closes, cap=0.25): return sum(closes[-1] > sum(closes[-n:]) / n for n in WINDOWS) / 4 * cap


class TrendAccount:
    id, name = "MT", "Slow trend rule"
    KEEP = ("cash", "qty", "cost", "fees", "realised", "wins", "losses", "log", "peak", "max_dd", "day", "day_start", "halt", "target", "asof", "start_price", "acted", "since")

    def __init__(s, cfg):
        s.cfg = cfg; s.cash = s.peak = s.eq = s.day_start = cfg.start_cash; s.qty = s.cost = s.fees = s.realised = s.max_dd = 0.0; s.wins = s.losses = 0
        s.log = []; s.day = s.halt = s.target = s.asof = s.start_price = s.acted = s.since = None

    @property
    def pos(s): return {SYM: (s.cost / s.qty, s.since)} if s.qty else {}
    @property
    def trades(s): return s.log

    def load(s, bars, now):
        """bars: [(open time, close)] daily. Accepts only 200 unbroken closed days ending yesterday."""
        b = [x for x in bars if x[0] + DAY <= now][-200:]
        if len(b) < 200 or b[-1][0] != now // DAY * DAY - DAY or any(y[0] - x[0] != DAY for x, y in zip(b, b[1:])) or not all(c > 0 for _, c in b): return False
        s.target, s.asof = weight([c for _, c in b], s.cfg.max_position_pct), b[-1][0]; return True

    def stale(s, now): return s.asof is None or s.asof != now // DAY * DAY - DAY

    def _trade(s, m, side, now, why, usd=None):
        f = s.cfg.taker_fee_bps / 1e4
        if side == "buy": q, px = m.walk("buy", notional=min(usd, s.cash / (1 + f)), haircut=s.cfg.book_haircut)
        else: q, px = m.walk("sell", qty=s.qty if usd is None else min(s.qty, usd / m.bid), haircut=s.cfg.book_haircut)
        if not q or q * px < s.cfg.min_notional: return False
        fee = q * px * f; s.fees += fee
        if side == "buy": s.since = s.since or now; s.cash -= q * px + fee; s.qty += q; s.cost += q * px + fee; net = None
        else:
            part = s.cost * q / s.qty; net = q * px - fee - part; s.cash += q * px - fee; s.cost -= part; s.qty -= q; s.realised += net; s.wins += net > 0; s.losses += net <= 0
            if s.qty * px < 0.01: s.qty = s.cost = 0.0; s.since = None
        s.log.append(dict(ts=now, side=side, qty=q, price=px, fee=fee, net=net, why=why)); return True

    def scan(s, now, markets, emit=None):
        m = markets.get(SYM)
        if not m or not m.bid or not m.live_ready or now - m.book_ts > s.cfg.max_book_age_ms: return
        s.mark(markets); s.start_price = s.start_price or m.last
        d = now // DAY
        if d != s.day:
            s.day, s.day_start = d, s.eq
            if s.halt == "daily": s.halt = None; s.acted = None
        if not s.halt: s.halt = "drawdown" if 1 - s.eq / s.peak >= s.cfg.max_drawdown else "daily" if 1 - s.eq / s.day_start >= s.cfg.max_daily_loss else None
        if s.halt:
            if s.qty: s._trade(m, "sell", now, s.halt + " loss limit")
            return
        if s.stale(now) or s.target == s.acted: return
        gap = s.target * s.eq - s.qty * m.bid; n = len(s.log)       # repeats each minute until the whole change is done
        why = f"above {round(s.target / s.cfg.max_position_pct * 4)} of 4 averages"
        if abs(gap) < max(s.cfg.min_notional, .002 * s.eq): s.acted = s.target
        elif gap > 0: s._trade(m, "buy", now, why, gap)
        else: s._trade(m, "sell", now, why, None if s.target == 0 else -gap)
        if len(s.log) > n: s.mark(markets)

    def close(s, now, markets):
        m = markets.get(SYM); s.acted = None
        if s.qty and m and m.bid and now - m.book_ts <= s.cfg.max_book_age_ms: s._trade(m, "sell", now, "emergency stop")

    def mark(s, markets):
        m = markets.get(SYM); px = (m.bid or m.last) if m else None
        if s.qty and not px: return
        s.eq = s.cash + (s.qty * px * (1 - s.cfg.taker_fee_bps / 1e4) if s.qty else 0); s.peak = max(s.peak, s.eq); s.max_dd = max(s.max_dd, 1 - s.eq / s.peak)

    def dump(s): return {k: getattr(s, k) for k in s.KEEP}
    def restore(s, d): s.__dict__.update(d); s.eq = s.cash + s.cost

    def stats(s):
        n = s.wins + s.losses
        return dict(id=s.id, name=s.name, equity=s.eq, cash=s.cash, net=s.eq - s.cfg.start_cash, realised=s.realised, gross=None, fees=s.fees, trades=n, wins=s.wins, losses=s.losses, win_rate=s.wins / n if n else None,
                    profit_factor=None, expectancy=None, avg_r=None, max_dd=s.max_dd, open=int(s.qty > 0), halt=s.halt, benchmark=True)

    def view(s, markets):
        m = markets.get(SYM); p = m.last if m else None
        return s.stats() | dict(target=s.target, asof=s.asof, invested=s.qty * p / s.eq if p and s.eq else 0, log=s.log[-20:], btc_since_start=p / s.start_price - 1 if p and s.start_price else None)
