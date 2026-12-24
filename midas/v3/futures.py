"""Paper futures accounts for the 4-hour Bitcoin signal. Prices, depth and funding come from Hyperliquid's PUBLIC data endpoint.

No wallet, key, login or order code exists here. Position value never exceeds the account, so there is no leverage.
Costs: base taker fee both ways, the visible book (half its size), and the real hourly funding rate."""
import asyncio

import aiohttp
import orjson

from .signal4h import features, model, predict

INFO = "https://api.hyperliquid.xyz/info"
HOLD, STEP, HOUR, DAY = 14_400_000, 1_800_000, 3_600_000, 86_400_000
FEE = 0.00045
SCHEMA = "create table if not exists signal4h(ts real primary key, pred real, fired int, spot real, after_4h real)"


class FuturesAccount:
    KEEP = ("cash", "qty", "entry", "since", "fees", "funding", "gross", "realised", "wins", "losses", "log", "peak", "max_dd", "day", "day_start", "halt", "eq", "paid_to", "open_fee", "open_funding")

    def __init__(s, cfg, pid, name, size, daily, drawdown):
        assert 0 < size <= 1, "leverage is not allowed"
        s.cfg, s.id, s.name, s.size, s.daily, s.drawdown = cfg, pid, name, size, daily, drawdown
        s.cash = s.eq = s.peak = s.day_start = cfg.start_cash; s.qty = s.entry = s.fees = s.funding = s.gross = s.realised = s.max_dd = s.open_fee = s.open_funding = 0.0; s.wins = s.losses = 0; s.log = []; s.since = s.day = s.halt = s.paid_to = None

    @property
    def pos(s): return {"BTCUSDT": (s.entry, s.since)} if s.qty else {}
    @property
    def trades(s): return s.log
    def scan(s, *a): pass
    def mark(s, *a): pass
    def close(s, *a): pass

    def value(s, bid): return s.cash + s.qty * (bid - s.entry) - s.qty * bid * FEE

    def limits(s, bid, now):
        s.eq = s.value(bid) if s.qty else s.cash
        if now // DAY != s.day:
            s.day, s.day_start = now // DAY, s.eq
            if s.halt == "daily": s.halt = None
        s.peak = max(s.peak, s.eq); s.max_dd = max(s.max_dd, 1 - s.eq / s.peak)
        if not s.halt: s.halt = "drawdown" if 1 - s.eq / s.peak >= s.drawdown else "daily" if 1 - s.eq / s.day_start >= s.daily else None

    def open(s, asks, now):
        want = s.eq * s.size / (1 + FEE); got = cost = 0.0
        for p, q in asks:
            t = min(q * s.cfg.book_haircut, (want - cost) / p)
            if t <= 0: break
            got += t; cost += t * p
        if cost < s.cfg.min_notional: return False
        s.qty, s.entry, s.since, s.paid_to = got, cost / got, now, now // HOUR * HOUR; s.open_fee, s.open_funding = cost * FEE, 0.0; s.cash -= s.open_fee; s.fees += s.open_fee; return True

    def pay(s, rates, mark):
        """rates: [(hour ms, rate)]. A positive rate means buyers pay sellers. Each hour is charged once."""
        for t, r in sorted(rates):
            h = t // HOUR * HOUR
            if s.qty and h > s.paid_to and h > s.since: x = s.qty * mark * r; s.cash -= x; s.funding += x; s.open_funding += x; s.paid_to = h

    def shut(s, bids, now, why):
        left, val = s.qty, 0.0
        for p, q in bids:
            t = min(q * s.cfg.book_haircut, left); left -= t; val += t * p
            if left <= s.qty * 1e-9: break
        if left > s.qty * 1e-6: return None                     # not enough buyers shown: try again on the next look
        px = val / s.qty; g = s.qty * (px - s.entry); f = val * FEE; net = g - f - s.open_fee - s.open_funding; s.cash += g - f; s.fees += f; s.gross += g; s.realised += net; s.wins += net > 0; s.losses += net <= 0
        r = dict(entry_ts=s.since, exit_ts=now, qty=s.qty, entry=s.entry, exit=px, gross=g, fees=f + s.open_fee, funding=s.open_funding, net=net, why=why); s.log = (s.log + [r])[-200:]; s.qty = s.entry = 0.0; s.since = None; s.eq = s.cash; s.peak = max(s.peak, s.eq); s.max_dd = max(s.max_dd, 1 - s.eq / s.peak); return r

    def dump(s): return {k: getattr(s, k) for k in s.KEEP}
    def restore(s, d): s.__dict__.update(d)

    def stats(s):
        n = s.wins + s.losses
        return dict(id=s.id, name=s.name, equity=s.eq, cash=s.cash, net=s.eq - s.cfg.start_cash, realised=s.realised, gross=s.gross, fees=s.fees, trades=n, wins=s.wins, losses=s.losses, win_rate=s.wins / n if n else None, profit_factor=None,
                    expectancy=s.realised / n if n else None, avg_r=None, max_dd=s.max_dd, open=int(s.qty > 0), halt=s.halt, benchmark=True)


class Desk:
    """Runs both accounts. One signal, two sizes."""

    def __init__(s, e, http, get):
        s.e, s.http, s.get = e, http, get; c = e.cfg
        s.accounts = [FuturesAccount(c, "MP", "4-hour signal", 0.25, c.max_daily_loss, c.max_drawdown), FuturesAccount(c, "MQ", "4-hour signal, aggressive", 1.0, 0.05, 0.25)]
        for a in s.accounts:
            d = e.db.get("bench:" + a.id); d and a.restore(d); e.bench.append(a)
        e.db.run(SCHEMA); s.status = "starting"; s.pred = s.at = s.price = s.rate = None; s.tried = 0
        if not e.db.get("v3_futures_start"): e.db.set("v3_futures_start", e.now or __import__("time").time() * 1000)

    async def info(s, **b):
        async with s.http.post(INFO, json=b, timeout=aiohttp.ClientTimeout(total=10)) as r:
            r.raise_for_status(); return orjson.loads(await r.read())

    async def book(s, now):
        d = await s.info(type="l2Book", coin="BTC"); f = lambda l: [(float(x["px"]), float(x["sz"])) for x in l]; b, a = map(f, d["levels"])
        if not b or not a or b[0][0] >= a[0][0] or abs(now - d["time"]) > 15_000: raise ValueError("futures book is empty, crossed or old")
        s.price = (b[0][0], a[0][0]); return b, a

    async def signal(s, now):
        async def kl(iv, n, end=None):
            r = await s.get("/api/v3/klines", symbol="BTCUSDT", interval=iv, limit=n, **({"endTime": end} if end else {})); return [(int(x[0]), float(x[1]), float(x[2]), float(x[3]), float(x[4]), float(x[7])) for x in r]
        m2, five, q, h, h4, d = await asyncio.gather(kl("1m", 1000), kl("5m", 1000), kl("15m", 1000), kl("1h", 1000), kl("4h", 1000), kl("1d", 200)); m1 = await kl("1m", 600, m2[0][0] - 1)
        ms = {"1m": 60_000, "5m": 300_000, "15m": 900_000, "1h": HOUR, "4h": HOLD, "1d": DAY}; at = now // STEP * STEP
        k = {y: [x for x in b if x[0] + ms[y] <= at] for y, b in {"1m": m1 + m2, "5m": five, "15m": q, "1h": h, "4h": h4, "1d": d}.items()}
        return predict(features(k, at)), k["1m"][-1][4], h

    async def step(s, now):
        e = s.e; held = [a for a in s.accounts if a.qty]; before = [a.dump() for a in s.accounts]; at = now // STEP * STEP
        if held:
            b, _ = await s.book(now)
            if any(now // HOUR * HOUR > a.paid_to for a in held):
                r = [(int(x["time"]), float(x["fundingRate"])) for x in await s.info(type="fundingHistory", coin="BTC", startTime=int(min(a.paid_to for a in held)))]
                for a in held: a.pay(r, b[0][0])
                if r: s.rate = r[-1][1]
            for a in held:
                a.limits(b[0][0], now); why = "emergency stop" if e.stopped else a.halt + " loss limit" if a.halt else "4 hours up" if now - a.since >= HOLD else None
                t = why and a.shut(b, now, why)
                if t:
                    e.db.put("trades", id=f"{a.id}{int(now)}", run=e.run, portfolio=a.id, symbol="BTCUSDT", entry_ts=t["entry_ts"], exit_ts=now, qty=t["qty"], entry=t["entry"], exit=t["exit"], gross=t["gross"], fees=t["fees"] + t["funding"], net=t["net"], reason=why, data=dict(funding=t["funding"], market="futures"), review={})
                    e.say("CHIEF", f"Closed BTC futures ({a.name}): {t['net']:+.2f} USDT net after fees and funding. {why.capitalize()}.", now, "BTCUSDT", "win" if t["net"] > 0 else "loss")
        else:
            for a in s.accounts: a.limits(0, now)
        if s.at != at and 5000 < now - at < 300_000 and now - s.tried >= 30_000:
            s.tried = now; s.pred, spot, hours = await s.signal(now); s.at = at; fired = s.pred > model()["threshold"]
            e.db.put("signal4h", True, ts=at, pred=s.pred, fired=int(fired), spot=spot, after_4h=None); e.db.run("update signal4h set after_4h=?/spot-1 where ts=? and after_4h is null", (spot, at - HOLD))
            if fired and not e.stopped:
                free = [a for a in s.accounts if not a.qty and not a.halt]
                if free:
                    await asyncio.sleep(e.cfg.latency_ms / 1000); _, k = await s.book(now)
                    for a in free:
                        if a.open(k, now): e.say("CHIEF", f"Opened BTC futures ({a.name}): ${a.qty * a.entry:,.0f} at {a.entry:,.0f}, no leverage. Closes in 4 hours.", now, "BTCUSDT", "fill")
        s.status = "running"
        for a, o in zip(s.accounts, before):
            if a.dump() != o: e.db.set("bench:" + a.id, a.dump())

    async def loop(s, clock):
        last = None
        try: await s.book(clock())          # say straight away whether the futures price feed can be reached
        except Exception as x: s.e.error("futures", repr(x), clock())
        while True:
            try: await s.step(clock()); last = None
            except Exception as x:
                s.status = "waiting: " + repr(x)[:120]
                if repr(x) != last: s.e.error("futures", repr(x), clock()); last = repr(x)
            await asyncio.sleep(20)

    def view(s, db):
        r = db.all("select fired, count(*) n, avg(after_4h)*1e4 bp from signal4h where after_4h is not null group by fired")
        return dict(status=s.status, pred_bp=None if s.pred is None else s.pred * 1e4, need_bp=model()["threshold"] * 1e4, at=s.at, price=s.price, funding=s.rate, accounts=[a.stats() | dict(funding=a.funding, since=a.since, size=a.size, daily=a.daily, drawdown=a.drawdown, log=a.log[-10:]) for a in s.accounts], outcomes={("fired" if x["fired"] else "quiet"): dict(n=x["n"], bp=x["bp"]) for x in r})
