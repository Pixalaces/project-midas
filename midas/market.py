"""Market state: bars on nine timeframes, indicators, order book. Pure deterministic code.

Only CLOSED bars feed the indicators, which is what rules out look-ahead."""
import math
from collections import deque

TF = {"1s": 1000, "5s": 5000, "15s": 15000, "1m": 60_000, "5m": 300_000, "15m": 900_000,
      "1h": 3_600_000, "4h": 14_400_000}
FAST = ("1s", "5s", "15s")
MAXLEN = {"1s": 600, "5s": 400, "15s": 400, "1m": 500, "5m": 400, "15m": 400, "1h": 1000, "4h": 400}


class Bar:
    __slots__ = ("t", "o", "h", "l", "c", "v", "qv", "bqv", "n")

    def __init__(s, t, o, h, l, c, v=0.0, qv=0.0, bqv=0.0, n=0):
        s.t, s.o, s.h, s.l, s.c, s.v, s.qv, s.bqv, s.n = t, o, h, l, c, v, qv, bqv, n

    def merge(s, b):
        if b.h > s.h: s.h = b.h
        if b.l < s.l: s.l = b.l
        s.c = b.c
        s.v += b.v; s.qv += b.qv; s.bqv += b.bqv; s.n += b.n

    def row(s):
        return [s.t, s.o, s.h, s.l, s.c, s.qv]


class Series:
    """Closed bars for one timeframe plus incrementally maintained indicators."""

    def __init__(s, tf):
        s.tf, s.ms = tf, TF[tf]
        s.reset()

    def reset(s):
        s.bars = deque(maxlen=MAXLEN[s.tf])
        s.cur = None
        s.count = 0
        s.ema = {9: None, 12: None, 21: None, 26: None, 50: None}
        s.sig = s.hist = s.prev_hist = None
        s.ag = s.al = s.atr = None
        s._seed = []
        s.prev_close = None
        s.day = None; s.vw_pv = s.vw_v = 0.0

    def close_bar(s, b):
        c, pc = b.c, s.prev_close
        for n, e in s.ema.items():
            s.ema[n] = c if e is None else e + (c - e) * 2 / (n + 1)
        macd = s.ema[12] - s.ema[26]
        s.sig = macd if s.sig is None else s.sig + (macd - s.sig) * 0.2
        s.prev_hist, s.hist = s.hist, macd - s.sig
        if pc is not None:
            ch = c - pc
            g, l = max(ch, 0.0), max(-ch, 0.0)
            tr = max(b.h - b.l, abs(b.h - pc), abs(b.l - pc))
            if s.atr is None:
                s._seed.append((g, l, tr))
                if len(s._seed) == 14:
                    s.ag, s.al, s.atr = (sum(x[i] for x in s._seed) / 14 for i in range(3))
                    s._seed = []
            else:
                s.ag += (g - s.ag) / 14; s.al += (l - s.al) / 14; s.atr += (tr - s.atr) / 14
        day = b.t // 86_400_000
        if day != s.day:
            s.day, s.vw_pv, s.vw_v = day, 0.0, 0.0
        s.vw_pv += (b.h + b.l + b.c) / 3 * b.v; s.vw_v += b.v
        s.prev_close = c
        s.bars.append(b)
        s.count += 1

    def ready(s, n=60):
        return s.count >= n and s.atr is not None

    @property
    def rsi(s):
        if s.ag is None: return None
        return 50.0 if s.ag == s.al == 0 else 100.0 - 100.0 / (1 + s.ag / s.al) if s.al else 100.0

    @property
    def vwap(s):
        return s.vw_pv / s.vw_v if s.vw_v else None

    def last(s, n):
        return [s.bars[i] for i in range(max(0, len(s.bars) - n), len(s.bars))]

    def bbands(s, n=20, k=2.0):
        b = s.last(n)
        if len(b) < n: return None
        m = sum(x.c for x in b) / n
        sd = math.sqrt(sum((x.c - m) ** 2 for x in b) / n)
        return m - k * sd, m, m + k * sd

    def vol_ratio(s, n=20):
        """Last closed bar's quote volume over the mean of the n bars before it."""
        b = s.last(n + 1)
        if len(b) < n + 1: return None
        base = sum(x.qv for x in b[:-1]) / n
        return b[-1].qv / base if base > 0 else None

    def swing(s, n=48, skip=1):
        """(highest high, lowest low) of n closed bars, excluding the most recent `skip`."""
        b = s.last(n + skip)
        b = b[:len(b) - skip] if skip else b
        if len(b) < n: return None
        return max(x.h for x in b), min(x.l for x in b)

    def volume_poc(s, n=120, bins=24):
        """Volume-profile point of control: the price bucket with the most traded value."""
        b = s.last(n)
        if len(b) < 20: return None
        lo, hi = min(x.l for x in b), max(x.h for x in b)
        if hi <= lo: return lo
        v = [0.0] * bins
        for x in b:
            v[min(bins - 1, int(((x.h + x.l + x.c) / 3 - lo) / (hi - lo) * bins))] += x.qv
        return lo + (v.index(max(v)) + 0.5) * (hi - lo) / bins

    def ret(s, n):
        if len(s.bars) <= n: return None
        return s.bars[-1].c / s.bars[-1 - n].c - 1


class Market:
    """Everything known about one symbol."""

    def __init__(s, sym, flow=True):
        s.sym = sym
        s.tf = {k: Series(k) for k in TF}
        s.bids = s.asks = ()
        s.book_ts = s.trade_ts = 0.0
        s.last = None
        s.sec = None
        s.imb = 0.0; s.imb_ema = 0.0; s.depth_usd = 0.0; s.depth_ema = None; s.spread_ema = None
        s.big_mean = 0.0; s.big = deque(maxlen=50)
        s.flow = flow               # False when replaying bars: no real order-flow data
        s.real_book = True
        s.live_ready = True         # cleared while a data gap is being repaired
        s.last_seen_sec = 0

    # ---- events
    def on_trade(s, ts, p, q, buy):
        """buy=True when the aggressor bought. Returns timeframes that closed."""
        closed = ()
        sec = int(ts // 1000) * 1000
        if s.sec is None or sec > s.sec.t:
            closed = s.roll(sec)
        s.last, s.trade_ts = p, max(ts, s.trade_ts)
        qv = p * q
        if s.sec is None:
            s.sec = Bar(sec, p, p, p, p)
        b = s.sec
        if p > b.h: b.h = p
        if p < b.l: b.l = p
        b.c = p; b.v += q; b.qv += qv; b.n += 1
        if buy: b.bqv += qv
        if qv > 50_000 and qv > 25 * s.big_mean > 0:
            s.big.append((ts, qv, buy))
        s.big_mean += (qv - s.big_mean) * 0.002 if s.big_mean else qv
        return closed

    def roll(s, now):
        """Close bars by the clock when no trade arrives to close them."""
        out = []
        if s.sec is not None and now >= s.sec.t + 1000:
            out += s._finish_second(now)
        for k, x in s.tf.items():
            if x.cur is not None and now >= x.cur.t + x.ms:
                b, x.cur = x.cur, None
                x.close_bar(b); out.append(k)
        return out

    def _finish_second(s, now):
        b, s.sec = s.sec, None
        out = []
        for k, x in s.tf.items():
            start = b.t // x.ms * x.ms
            c = x.cur
            if c is not None and c.t != start:
                x.cur = None; x.close_bar(c); out.append(k); c = None
            if c is None:
                x.cur = Bar(start, b.o, b.h, b.l, b.c, b.v, b.qv, b.bqv, b.n)
            else:
                c.merge(b)
            if max(b.t + 1000, now) >= start + x.ms:
                c, x.cur = x.cur, None
                x.close_bar(c); out.append(k)
        return out

    def load(s, tf, bars, current=None):
        x = s.tf[tf]; x.reset()
        for b in bars: x.close_bar(b)
        x.cur = current
        if bars and s.last is None: s.last = bars[-1].c

    def on_book(s, ts, bids, asks):
        s.bids, s.asks, s.book_ts = bids, asks, ts
        if not bids or not asks: return
        bv = av = 0.0
        w = 1.0
        for i in range(min(10, len(bids), len(asks))):
            bv += bids[i][1] * w; av += asks[i][1] * w; w *= 0.85
        s.imb = (bv - av) / (bv + av) if bv + av else 0.0
        s.imb_ema += (s.imb - s.imb_ema) * 0.05
        lim = bids[0][0] * 0.999
        d = sum(p * q for p, q in bids if p >= lim)
        s.depth_usd = d
        s.depth_ema = d if s.depth_ema is None else s.depth_ema + (d - s.depth_ema) * 0.002
        sp = (asks[0][0] - bids[0][0]) / bids[0][0] * 1e4
        s.spread_ema = sp if s.spread_ema is None else s.spread_ema + (sp - s.spread_ema) * 0.01

    # ---- derived
    @property
    def bid(s): return s.bids[0][0] if s.bids else None
    @property
    def ask(s): return s.asks[0][0] if s.asks else None
    @property
    def spread_bps(s):
        return (s.ask - s.bid) / s.bid * 1e4 if s.bids and s.asks else None

    def buy_share(s, seconds):
        """Aggressive buying as a share of traded value over recent seconds."""
        b = bq = 0.0
        cut = s.trade_ts - seconds * 1000
        for x in reversed(s.tf["1s"].bars):
            if x.t < cut: break
            b += x.bqv; bq += x.qv
        return b / bq if bq > 0 else None

    def walk(s, side, notional=None, qty=None, haircut=1.0, limit=None):
        """Walk the visible book. Returns (qty_filled, average_price)."""
        lv = s.asks if side == "buy" else s.bids
        got = cost = 0.0
        for p, q in lv:
            if limit is not None and (p > limit if side == "buy" else p < limit): break
            q *= haircut
            take = min(q, (notional - cost) / p if notional is not None else qty - got)
            if take <= 0: break
            got += take; cost += take * p
        return got, (cost / got if got else None)

    def returns(s, n=60):
        b = s.tf["1m"].last(n + 1)
        return {b[i].t: b[i].c / b[i - 1].c - 1 for i in range(1, len(b))}


def correlation(a, b, min_n=30):
    k = [t for t in a if t in b]
    n = len(k)
    if n < min_n: return None
    x, y = [a[t] for t in k], [b[t] for t in k]
    mx, my = sum(x) / n, sum(y) / n
    sx = math.sqrt(sum((v - mx) ** 2 for v in x)); sy = math.sqrt(sum((v - my) ** 2 for v in y))
    return sum((p - mx) * (q - my) for p, q in zip(x, y)) / (sx * sy) if sx and sy else None
