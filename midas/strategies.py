"""Eight competing long-only spot strategies, plus a random-entry control.

Each takes closed-bar state and returns (stop, [targets], hold_ms, trail, trail_after_R, invalidation, evidence) or None.
Long-only because the brief bans leverage and spot has no unleveraged short."""
import random

MIN = 60_000
H = 60 * MIN


class Proposal:
    def __init__(s, **k):
        s.__dict__.update(k)

    def public(s):
        return {k: v for k, v in s.__dict__.items() if not k.startswith("_")}


def _up(m, tf):
    x = m.tf[tf]
    return x.ready(50) and x.ema[21] > x.ema[50] and x.prev_close > x.ema[50]


class Strategy:
    id = "?"; name = "?"; on = "1m"; flow = False; cooldown = 10 * MIN; max_hour = 6
    params = {}

    def __init__(s, pid=None, **p):
        s.pid = pid or s.id
        s.p = {**s.params, **p}
        assert set(p) <= set(s.params), "unknown parameter"

    def signal(s, m, ctx): raise NotImplementedError


class Scalp(Strategy):
    id, name, on, flow, cooldown, max_hour = "A", "High-frequency scalping", "5s", True, MIN, 20
    params = dict(stop=2.0, target=3.5, buy=0.70)

    def signal(s, m, ctx):
        x, f = m.tf["15s"], m.tf["5s"]
        if not (x.ready(30) and f.ready(30)): return
        b = m.buy_share(15)
        if b is None or b < s.p["buy"] or m.imb_ema < 0.2 or f.ema[9] <= f.ema[21] or x.prev_close <= x.ema[9]: return
        a, p = x.atr, m.ask
        return p - s.p["stop"] * a, [(p + s.p["target"] * a, 1.0)], 3 * MIN, None, None, None, dict(buy_share_15s=b, book_imbalance=m.imb_ema)


class Momentum(Strategy):
    id, name, on = "B", "Momentum trading", "1m"
    params = dict(ret_atr=1.5, vol=2.0, stop=2.0, target=4.5)

    def signal(s, m, ctx):
        x, y = m.tf["1m"], m.tf["5m"]
        if not (x.ready() and y.ready(50)): return
        r, v, rsi = x.ret(5), x.vol_ratio(20), x.rsi
        if r is None or v is None or r * m.last < s.p["ret_atr"] * y.atr or v < s.p["vol"] or not 55 < rsi < 80: return
        if x.ema[9] <= x.ema[21] or y.ema[9] <= y.ema[21] or (x.vwap and m.last < x.vwap): return
        a, p = y.atr, m.ask
        return p - s.p["stop"] * a, [(p + s.p["target"] * a, 0.6), (p + 1.8 * s.p["target"] * a, 0.4)], 3 * H, 2.5 * a, 1.0, "ema5m", dict(ret_5m=r, vol_ratio_1m=v, rsi_1m=rsi)


class Breakout(Strategy):
    id, name, on, cooldown = "C", "Breakout trading", "5m", 30 * MIN
    params = dict(look=48, vol=2.0, stop=1.5, target=4.0)

    def signal(s, m, ctx):
        y = m.tf["5m"]
        if not y.ready(60): return
        sw, v = y.swing(s.p["look"], 1), y.vol_ratio(20)
        if not sw or v is None: return
        b, prev = y.bars[-1], y.bars[-2]
        if not (b.c > sw[0] >= prev.c and v >= s.p["vol"]): return
        a, p = y.atr, m.ask
        return min(sw[0], p) - s.p["stop"] * a, [(p + s.p["target"] * a, 0.5), (p + 2 * s.p["target"] * a, 0.5)], 6 * H, 3 * a, 1.0, "level:%r" % (sw[0] - a), dict(level=sw[0], vol_ratio_5m=v, close_position=(b.c - b.l) / (b.h - b.l) if b.h > b.l else 1)


class MeanReversion(Strategy):
    id, name, on, cooldown = "D", "Mean reversion", "5m", 30 * MIN
    params = dict(k=2.2, rsi=28.0, stop=2.0)

    def signal(s, m, ctx):
        y, h = m.tf["5m"], m.tf["1h"]
        if not (y.ready(60) and h.ready(50)): return
        bb = y.bbands(20, s.p["k"])
        if not bb or m.last >= bb[0] or y.rsi > s.p["rsi"]: return
        if h.prev_close < h.ema[50] - 2 * h.atr: return     # do not catch a collapsing market
        a, p = y.atr, m.ask
        return p - s.p["stop"] * a, [(bb[1], 1.0)], 3 * H, None, None, None, dict(rsi_5m=y.rsi, band_low=bb[0], band_mid=bb[1])


class News(Strategy):
    id, name, on, cooldown = "E", "News-driven trading", "5s", 60 * MIN
    params = dict(stop=2.0, target=5.0)

    def signal(s, m, ctx):
        n = ctx["news"].catalyst(m.sym, ctx["now"])
        x, y = m.tf["1m"], m.tf["5m"]
        if not n or not y.ready(50): return
        r = x.ret(2)
        if r is None or r <= 0: return      # price must agree with the headline
        a, p = y.atr, m.ask
        return p - s.p["stop"] * a, [(p + s.p["target"] * a, 0.6), (p + 2 * s.p["target"] * a, 0.4)], 4 * H, 2.5 * a, 1.0, None, dict(headline=n["title"], source=n["source"], confirmed=n["confirmed"], news_age_s=(ctx["now"] - n["ts_pub"]) / 1000, link=n["link"])


class Consensus(Strategy):
    id, name, on, flow, cooldown = "F", "Multi-agent consensus", "1m", True, 30 * MIN
    params = dict(score=0.5, stop=2.0, target=4.0)

    def signal(s, m, ctx):
        y = m.tf["5m"]
        if not y.ready(50): return
        v = ctx["votes"](m)
        live = {k: x[0] for k, x in v.items() if x[0] is not None}
        if len(live) < 3 or min(live.values()) < -0.3 or live.get("charts", 0) < 0.5 or live.get("scout", 0) < 0.3: return
        sc = sum(live.values()) / len(live)
        if sc < s.p["score"]: return
        a, p = y.atr, m.ask
        return p - s.p["stop"] * a, [(p + s.p["target"] * a, 0.5), (p + 2 * s.p["target"] * a, 0.5)], 6 * H, 2.5 * a, 1.0, "ema5m", dict(consensus=sc, votes=live, abstained=[k for k, x in v.items() if x[0] is None])


class Trend(Strategy):
    id, name, on, cooldown, max_hour = "G", "Trend following", "15m", 60 * MIN, 3
    params = dict(stop=2.5, trail=3.0, target=8.0)

    def signal(s, m, ctx):
        z = m.tf["15m"]
        if not (z.ready(60) and _up(m, "1h") and _up(m, "4h")): return
        b, pb = z.bars[-1], z.bars[-2]
        if not (b.c > z.ema[21] and pb.c <= z.ema[21] * 1.0005 and z.hist is not None and z.prev_hist is not None and z.hist > z.prev_hist): return
        a, p = z.atr, m.ask
        return p - s.p["stop"] * a, [(p + s.p["target"] * a, 1.0)], 72 * H, s.p["trail"] * a, 1.0, None, dict(trend_1h="up", trend_4h="up", macd_hist_15m=z.hist)


class Imbalance(Strategy):
    id, name, on, flow, cooldown, max_hour = "H", "Order book imbalance", "1s", True, MIN, 20
    params = dict(imb=0.55, buy=0.65, stop=2.0, target=3.5)

    def signal(s, m, ctx):
        x = m.tf["15s"]
        if not m.real_book or not x.ready(30) or m.imb_ema < s.p["imb"] or m.imb < s.p["imb"]: return
        b = m.buy_share(15)
        if b is None or b < s.p["buy"]: return
        a, p = x.atr, m.ask
        return p - s.p["stop"] * a, [(p + s.p["target"] * a, 1.0)], 2 * MIN, None, None, None, dict(book_imbalance=m.imb_ema, buy_share_15s=b, depth_usd=m.depth_usd)


class Placebo(Strategy):
    """Control group: random entries with Momentum's exits. A strategy that cannot beat this has shown no skill."""
    id, name, on, cooldown = "Z", "Control: random entries", "5m", 30 * MIN
    params = dict(rate=0.01, stop=2.0, target=4.5)

    def __init__(s, *a, **k):
        super().__init__(*a, **k)
        s.rng = random.Random(20261223)

    def signal(s, m, ctx):
        y = m.tf["5m"]
        if s.rng.random() > s.p["rate"] or not y.ready(50): return
        a, p = y.atr, m.ask
        return p - s.p["stop"] * a, [(p + s.p["target"] * a, 0.6), (p + 1.8 * s.p["target"] * a, 0.4)], 3 * H, 2.5 * a, 1.0, None, dict(random=True)


ALL = {c.id: c for c in (Scalp, Momentum, Breakout, MeanReversion, News, Consensus, Trend, Imbalance, Placebo)}
