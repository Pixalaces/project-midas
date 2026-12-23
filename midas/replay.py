"""Historical replay (real recorded data) and synthetic tests. Both feed the live engine code.

Neither has a real order book, so spread and depth are ASSUMED and flagged in every report; strategies that need order flow
or a book (A, F, H) and news (E) are reported as not evaluable rather than given a made-up result."""
import csv
import io
import random
import zipfile

from .market import Bar


def book(p, spread_bps, depth_usd):
    h = p * spread_bps / 2e4
    st = p * 1e-4
    lv = [depth_usd / p * w for w in (.15, .2, .3, .35)]
    return [(p - h - i * st, q) for i, q in enumerate(lv)], [(p + h + i * st, q) for i, q in enumerate(lv)]


def bars_csv(path, tcol="timestamp"):
    """1-minute bars: timestamp(ms or s or ISO),open,high,low,close,volume. Pure facts, no filling of gaps."""
    from datetime import datetime, timezone
    out = []
    with open(path) as f:
        for r in csv.DictReader(f):
            t = r[tcol]
            try: t = float(t)
            except ValueError:
                d = datetime.fromisoformat(t.replace("Z", "+00:00")); t = (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()
            if t < 1e11: t *= 1000
            o, h, l, c, v = (float(r[k]) for k in ("open", "high", "low", "close", "volume"))
            out.append(Bar(int(t), o, h, l, c, v, v * (h + l + c) / 3, 0.0, 1))
    return out


def bars_db(db, sym):
    return [Bar(int(r["t"]), r["o"], r["h"], r["l"], r["c"], r["v"], r["qv"], r["bqv"], r["n"]) for r in db.all("select * from bars1m where symbol=? order by t", (sym,))]


def aggtrades(path):
    """Binance public aggTrades file (csv or zip) -> (ts, price, qty, taker_bought)."""
    if path.endswith(".zip"):
        z = zipfile.ZipFile(path); f = io.TextIOWrapper(z.open(z.namelist()[0]))
    else: f = open(path)
    for r in csv.reader(f):
        if not r[0].isdigit(): continue
        yield float(r[5]) if len(r[5]) < 15 else float(r[5]) / 1000, float(r[1]), float(r[2]), r[6].lower() != "true"


def play_bars(e, series, spread_bps=1.0, depth_usd=400_000.0, flush_every=20_000):
    """series: {symbol: [Bar 1m]}. Order inside each bar is open, LOW, high, close: the unkind order for a long position.

    Each price is shown twice, a second apart, so an order can never fill at a better price than the one that triggered it."""
    if not isinstance(depth_usd, dict): depth_usd = {k: depth_usd for k in series}
    ev = sorted((b.t, k, b) for k, l in series.items() for b in l)
    n = 0
    last_min = None
    for t, k, b in ev:
        if last_min is not None and t != last_min: e.tick(last_min + 59_900)
        last_min = t
        for off, p in ((0, b.o), (1000, b.o), (20_000, b.l), (21_000, b.l), (40_000, b.h), (41_000, b.h), (57_000, b.c), (58_500, b.c)):
            ts = t + off
            bi, a = book(p, spread_bps, depth_usd[k])
            e.on_book(k, ts, bi, a, ts)
            e.on_trade(k, ts, p, b.v / 8, True, ts)
        n += 1
        if n % flush_every == 0: e.db.flush()
    if last_min: e.tick(last_min + 60_000)
    e.db.flush()
    return n


def play_trades(e, sym, trades, depth_usd=50_000.0):
    """Real trade-by-trade replay. Bid and ask are inferred from the last sell and last buy; depth is assumed."""
    bid = ask = None
    sec = None
    n = 0
    for ts, p, q, buy in trades:
        if buy: ask = p; bid = min(bid or p, p)
        else: bid = p; ask = max(ask or p, p)
        if ask <= bid: ask = bid * 1.0001 if buy is False else ask; bid = ask * 0.9999 if ask <= bid else bid
        s = ts // 1000
        if sec is not None and s != sec: e.tick(ts)
        sec = s
        lv = [depth_usd * w for w in (.15, .2, .3, .35)]
        e.on_book(sym, ts, [(bid * (1 - i * 1e-4), v / bid) for i, v in enumerate(lv)], [(ask * (1 + i * 1e-4), v / ask) for i, v in enumerate(lv)], ts)
        e.on_trade(sym, ts, p, q, buy, ts)
        n += 1
        if n % 50_000 == 0: e.db.flush()
    e.db.flush()
    return n


def random_walk(n=20_000, seed=1, vol=0.0006, drift=0.0, p=100.0, t0=1_700_000_040_000):
    """Synthetic bars with NO predictable pattern. A desk that profits here has a bug."""
    r = random.Random(seed); out = []
    for i in range(n):
        o = p; path = [o]
        for _ in range(4): p *= 1 + r.gauss(drift, vol); path.append(p)
        v = 1000 * r.lognormvariate(0, 0.7)
        out.append(Bar(t0 + i * 60_000, o, max(path), min(path), p, v, v * p, 0, 1))
    return out
