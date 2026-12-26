"""R1, the regime-gated trend rule, exactly as fixed in docs/v3/PLAN_2026-12-26.md. An experiment on its own 10,000 paper ledger.

Once a day, on closed daily bars: the 30 most traded coins; each weighted by how many of its 20, 50 and 100-day averages it is above, divided by its volatility;
scaled to 20% volatility a year; never above 100% invested; all cash unless Bitcoin is above its 100-day average and over half the coins are above their 50-day average.
It passed its historical marks only narrowly. It is here to be proven or killed, not because it is known to work. No other account reads or shares anything here."""
import asyncio
import math

from ..agents import tokenised, tradeable

DAY = 86_400_000; TOP, MIN_DAYS, MIN_VOLUME, TARGET, STOP = 30, 120, 1e6, .20, .25
FEE, SLIP = .0010, .0005           # a side, as registered: 0.15% in all
Y2026 = 1_767_225_600_000


def mean(x): return sum(x) / len(x)


def weights(bars):
    """bars: coin -> [(close, quote volume)] of closed days, oldest first, all ending on the same day. Returns (weights, facts)."""
    b = {k: v for k, v in bars.items() if len(v) >= MIN_DAYS}; med = {}
    for k, v in b.items(): q = sorted(x[1] for x in v[-30:]); med[k] = (q[14] + q[15]) / 2
    u = [k for k in sorted(med, key=lambda k: -med[k])[:TOP] if med[k] > MIN_VOLUME]; c = {k: [x[0] for x in b[k]] for k in u}
    ret = {k: [y / x - 1 for x, y in zip(c[k][-61:], c[k][-60:])] for k in u}
    def sd(x, d): m = mean(x); return math.sqrt(sum((y - m) ** 2 for y in x) / (len(x) - d))
    inv = {k: 1 / sd(ret[k][-30:], 1) for k in u if sd(ret[k][-30:], 1) > 0}; tot = sum(inv.values())
    if not tot or "BTCUSDT" not in b: return {}, dict(coins=len(u), breadth=0, btc=None, gate=False)
    w = {k: sum(c[k][-1] > mean(c[k][-n:]) for n in (20, 50, 100)) / 3 * inv[k] / tot for k in inv}; s = sum(w.values())
    vol = sd([sum(w[k] * ret[k][i] for k in w) for i in range(60)], 0) * math.sqrt(365) if s else 0; f = min(TARGET / vol, 1 / s) if vol else 0
    breadth = sum(c[k][-1] > mean(c[k][-50:]) for k in u) / len(u); z = [x[0] for x in b["BTCUSDT"]]; btc = z[-1] / mean(z[-100:]) - 1; gate = btc > 0 and breadth > .5
    return ({k: v * f for k, v in w.items() if v} if gate else {}), dict(coins=len(u), breadth=breadth, btc=btc, gate=gate)


class Gated:
    id, name = "MR", "Gated trend rule"
    KEEP = ("cash", "held", "fees", "realised", "wins", "losses", "log", "peak", "max_dd", "halt", "done", "facts", "eq", "start")

    def __init__(s, e, get):
        s.e, s.get = e, get; s.cash = s.peak = s.eq = e.cfg.start_cash; s.held = {}; s.fees = s.realised = s.max_dd = 0.0; s.wins = s.losses = 0; s.log = []; s.halt = s.done = s.start = None; s.facts = {}; s.status = "starting"; s.acted = None
        d = e.db.get("bench:MR"); d and s.__dict__.update(d); e.bench.append(s)

    @property
    def pos(s): return {k: (v["cost"] / v["qty"], v["since"]) for k, v in s.held.items()}
    @property
    def trades(s): return s.log
    @property
    def qty(s): return 0
    def scan(s, *a): pass
    def dump(s): return {k: getattr(s, k) for k in s.KEEP}

    def mark(s, *a):
        v = s.cash
        for k, h in s.held.items(): h["last"] = s.e.scout.price(k) or h["last"]; v += h["qty"] * h["last"] * (1 - FEE - SLIP)
        s.eq = v; s.peak = max(s.peak, v); s.max_dd = max(s.max_dd, 1 - v / s.peak)
        if not s.halt and 1 - v / s.peak >= STOP: s.halt = "drawdown"

    async def daily(s, now):
        """Daily bars for the 100 most traded coins today. Any gap or stale series drops that coin; a missing Bitcoin stops the day."""
        end = now // DAY * DAY; t = await s.get("/api/v3/ticker/24hr"); L = sorted((x for x in t if tradeable(x["symbol"]) and not tokenised(x["symbol"])), key=lambda x: -float(x["quoteVolume"]))[:100]; out = {}
        for x in L:
            y = x["symbol"]
            if y[-5:] == "BUSDT":           # share tokens end in B and were all listed in 2026: same exclusion as the historical test
                f = await s.get("/api/v3/klines", symbol=y, interval="1d", startTime=0, limit=1)
                if not f or int(f[0][0]) >= Y2026: continue
            k = [(int(q[0]), float(q[4]), float(q[7])) for q in await s.get("/api/v3/klines", symbol=y, interval="1d", limit=170)]; k = [q for q in k if q[0] < end]
            if k and k[-1][0] == end - DAY and all(b[0] - a[0] == DAY for a, b in zip(k, k[1:])) and all(q[1] > 0 for q in k): out[y] = [q[1:] for q in k]
        if "BTCUSDT" not in out or len(out) < TOP: raise ValueError(f"daily history is incomplete: {len(out)} coins")
        return out

    def trade(s, want, quotes, now, why):
        """Move to the wanted money per coin at the quoted price plus slippage. Sells first, so buys never borrow."""
        for k in list(s.held):
            h = s.held[k]; bid = quotes[k][0] * (1 - SLIP); t = want.get(k, 0); gap = h["qty"] * bid - t
            if gap < s.e.cfg.min_notional and t: continue
            q = h["qty"] if not t else gap / bid; f = q * bid * FEE; part = h["cost"] * q / h["qty"]; net = q * bid - f - part; s.cash += q * bid - f; s.fees += f; s.realised += net; s.wins += net > 0; s.losses += net <= 0; h["qty"] -= q; h["cost"] -= part
            s.log.append(dict(ts=now, side="sell", symbol=k, usd=q * bid, price=bid, net=net, why=why)); s.e.db.put("trades", id=f"MR{k}{int(now)}", run=s.e.run, portfolio="MR", symbol=k, entry_ts=h["since"], exit_ts=now, qty=q, entry=part / q, exit=bid, gross=net + f, fees=f, net=net, reason=why, data={}, review={})
            if not t: del s.held[k]
        for k, t in want.items():
            ask = quotes[k][1] * (1 + SLIP); h = s.held.get(k); gap = min(t - (h["qty"] * ask if h else 0), s.cash / (1 + FEE))
            if gap < s.e.cfg.min_notional: continue
            f = gap * FEE; s.cash -= gap + f; s.fees += f; h = s.held.setdefault(k, dict(qty=0.0, cost=0.0, since=now, last=ask)); h["qty"] += gap / ask; h["cost"] += gap + f; h["last"] = ask; s.log.append(dict(ts=now, side="buy", symbol=k, usd=gap, price=ask, net=None, why=why))
        s.log = s.log[-200:]

    async def quotes(s, coins):
        d = {x["symbol"]: (float(x["bidPrice"]), float(x["askPrice"])) for x in await s.get("/api/v3/ticker/bookTicker")}; q = {k: d[k] for k in coins}
        if any(not 0 < b < a or a / b > 1.02 for b, a in q.values()): raise ValueError("a quote is missing, crossed or too wide")
        return q

    async def step(s, now):
        before = s.dump() | dict(held={k: dict(v) for k, v in s.held.items()}, log=list(s.log)); s.mark()
        if s.e.stopped or s.halt:
            if s.held: s.trade({}, await s.quotes(s.held), now, "emergency stop" if s.e.stopped else "25% fall from peak")
            s.status = "stopped"
        elif s.done != now // DAY and now % DAY > 120_000:
            w, facts = weights(await s.daily(now)); q = await s.quotes(set(w) | set(s.held)); now = max(now, s.e.now or now)
            for k in s.held: s.held[k]["last"] = q[k][0]
            eq = s.cash + sum(h["qty"] * q[k][0] for k, h in s.held.items()); s.trade({k: v * eq for k, v in w.items()}, q, now, "daily rebalance" if w else "market gate closed"); s.done, s.facts, s.start = now // DAY, facts | dict(target=sum(w.values()), at=now), s.start or now; s.mark(); s.status = "invested" if s.held else "in cash"
            s.e.say("CHIEF", f"Gated trend rule: market gate {'open' if facts['gate'] else 'closed'}, {facts['breadth']:.0%} of {facts['coins']} coins above their 50-day average, Bitcoin {facts['btc'] * 100:+.1f}% from its 100-day average. Wants {sum(w.values()):.0%} invested.", now)
        if s.dump() != before: s.e.db.set("bench:MR", s.dump())

    async def loop(s, clock):
        last = None
        while True:
            try: await s.step(clock()); last = None; wait = 60
            except Exception as x:
                s.status = "waiting: " + repr(x)[:120]; wait = 300
                if repr(x) != last: s.e.error("gated", repr(x), clock()); last = repr(x)
            await asyncio.sleep(wait)

    def stats(s):
        n = s.wins + s.losses
        return dict(id=s.id, name=s.name, equity=s.eq, cash=s.cash, net=s.eq - s.e.cfg.start_cash, realised=s.realised, gross=None, fees=s.fees, trades=n, wins=s.wins, losses=s.losses, win_rate=s.wins / n if n else None, profit_factor=None, expectancy=None, avg_r=None, max_dd=s.max_dd, open=len(s.held), halt=s.halt, benchmark=True)

    def view(s): return s.stats() | dict(status=s.status, facts=s.facts, since=s.start, log=s.log[-12:], invested=sum(h["qty"] * h["last"] for h in s.held.values()) / s.eq if s.eq else 0)
