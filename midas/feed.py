"""Live PUBLIC market data from Binance. Read-only: no key, no account, no order endpoint is referenced."""
import asyncio
import random
import time

import aiohttp
import orjson

from .agents import tradeable
from .benchmark import SYMS
from .market import TF, Bar

WARM = {"1m": 400, "5m": 400, "15m": 400, "1h": 1000, "4h": 400}


def kline_bars(rows):
    return [Bar(int(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5]), float(r[7]), float(r[10]), int(r[8])) for r in rows]


class Feed:
    def __init__(s, engine, session):
        s.e, s.cfg, s.http = engine, engine.cfg, session
        s.offset = 0.0                      # exchange clock minus ours, ms
        s.deep = []; s.hot = {}
        s.conn = {"all-markets": dict(up=False, since=None, drops=0, last=0.0), "deep": dict(up=False, since=None, drops=0, last=0.0)}
        s.ws = None; s.sub_id = 0
        s.warming = set()
        s.last_data = time.time()
        s.msgs = 0

    def now(s): return time.time() * 1000 + s.offset

    async def get(s, path, **params):
        async with s.http.get(s.cfg.rest_base + path, params=params, timeout=aiohttp.ClientTimeout(total=15)) as r:
            if r.status in (418, 429):
                await asyncio.sleep(float(r.headers.get("Retry-After", 30)))
            r.raise_for_status()
            return orjson.loads(await r.read())

    async def sync_clock(s):
        best = None
        for _ in range(3):
            a = time.time() * 1000
            t = (await s.get("/api/v3/time"))["serverTime"]
            b = time.time() * 1000
            if best is None or b - a < best[0]: best = (b - a, t + 0.5 - (a + b) / 2)
        s.offset = best[1]

    async def choose(s):
        rows = await s.get("/api/v3/ticker/24hr", type="MINI")
        top = sorted((r for r in rows if tradeable(r["symbol"]) and float(r["quoteVolume"]) >= s.cfg.min_quote_volume), key=lambda r: -float(r["quoteVolume"]))
        want = list(dict.fromkeys(list(SYMS) + list(s.cfg.core) + [y for pf in s.e.pf.values() for y in pf.pos] + [r["symbol"] for r in top]))
        s.deep = want[:max(len(s.cfg.core), s.cfg.deep_markets - s.cfg.hot_slots)]

    async def warm(s, sym):
        """Load history for one market. Until it finishes the Skeptic vetoes entries there (DATA_GAP)."""
        if sym in s.warming: return
        s.warming.add(sym)
        m = s.e.market(sym); m.live_ready = False
        try:
            for attempt in range(6):
                try:
                    res = await asyncio.gather(*(s.get("/api/v3/klines", symbol=sym, interval=tf, limit=n) for tf, n in WARM.items()))
                    now = s.now()
                    for tf, rows in zip(WARM, res):
                        b = kline_bars(rows)
                        done = [x for x in b if x.t + TF[tf] <= now]
                        m.load(tf, done, next((x for x in b if x.t + TF[tf] > now), None))
                    m.live_ready = True
                    return
                except Exception as x:
                    s.e.error("history", f"{sym}: {x!r}", s.now())
                    await asyncio.sleep(min(60, 2 ** attempt) + random.random())
        finally:
            s.warming.discard(sym)
            if not m.live_ready: asyncio.get_running_loop().call_later(120, lambda: asyncio.ensure_future(s.warm(sym)))

    async def warm_all(s):
        sem = asyncio.Semaphore(4)

        async def one(y):
            async with sem: await s.warm(y)
        await asyncio.gather(*(one(y) for y in s.deep))

    async def reconcile_hours(s):
        """Replace the benchmark markets' hourly bars with the exchange's official ones just after each hour."""
        while True:
            t = s.now(); await asyncio.sleep((3_600_000 - t % 3_600_000) / 1000 + 4)
            for y in SYMS:
                try:
                    now = s.now()
                    b = kline_bars(await s.get("/api/v3/klines", symbol=y, interval="1h", limit=1000))
                    m = s.e.markets[y]
                    if m.live_ready: m.load("1h", [x for x in b if x.t + 3_600_000 <= now], next((x for x in b if x.t + 3_600_000 > now), None))
                except Exception as x: s.e.error("history", f"hourly reconcile {y}: {x!r}", s.now())

    # ------------------------------------------------------------ sockets
    async def _socket(s, name, url, on_open, on_msg):
        back = 1.0
        c = s.conn[name]
        while True:
            try:
                async with s.http.ws_connect(url, heartbeat=20, max_msg_size=2 ** 24, receive_timeout=60) as ws:
                    c.update(up=True, since=time.time())
                    await on_open(ws, c["drops"])
                    async for msg in ws:
                        if msg.type == aiohttp.WSMsgType.TEXT:
                            t0 = time.perf_counter()
                            c["last"] = s.last_data = time.time(); s.msgs += 1
                            back = 1.0
                            try: on_msg(orjson.loads(msg.data))
                            except Exception as x: s.e.error("message", f"{name}: {x!r}", s.now())
                            s.e.lat["process"].add((time.perf_counter() - t0) * 1000)
                        elif msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR): break
                why = f"closed ({ws.close_code})"
            except asyncio.CancelledError: raise
            except Exception as x: why = repr(x)
            c.update(up=False); c["drops"] += 1
            s.e.error("connection", f"{name}: {why}; reconnecting in {back:.0f}s", s.now())
            await asyncio.sleep(back + random.random()); back = min(60, back * 2)

    async def _open_all(s, ws, drops): pass

    def _msg_all(s, d):
        d = d.get("data", d)
        if isinstance(d, list):
            s.e.on_tickers(s.now(), [(r["s"], float(r["c"]), float(r["q"])) for r in d])

    @staticmethod
    def _streams(sym):
        y = sym.lower(); return [y + "@aggTrade", y + "@depth20@100ms"]

    async def _open_deep(s, ws, drops):
        s.ws = ws
        await s._send("SUBSCRIBE", [x for y in s.deep for x in s._streams(y)])
        if drops:
            for y in s.deep: s.e.market(y).live_ready = False
            asyncio.ensure_future(s.warm_all())

    async def _send(s, method, params):
        s.sub_id += 1
        await s.ws.send_str(orjson.dumps(dict(method=method, params=params, id=s.sub_id)).decode())

    def _msg_deep(s, d):
        st = d.get("stream")
        if not st:
            if d.get("error"): s.e.error("connection", f"subscribe refused: {d['error']}", s.now())
            return
        x = d["data"]; now = s.now()
        if st.endswith("aggTrade"):
            s.e.lat["feed"].add(max(0.01, now - x["E"]))
            s.e.on_trade(x["s"], x["T"], float(x["p"]), float(x["q"]), not x["m"], now)
        else:
            s.e.on_book(st.split("@", 1)[0].upper(), now, [(float(p), float(q)) for p, q in x["bids"]], [(float(p), float(q)) for p, q in x["asks"]], now)

    async def promote(s):
        """Give the Scout's hottest movers full data streams, replacing the oldest idle promotion."""
        while True:
            await asyncio.sleep(20)
            try:
                for r in s.e.scout.rank[:s.cfg.hot_slots]:
                    y = r["symbol"]
                    if y in s.deep or r["score"] < 2.5 or r["qv24"] < s.cfg.min_quote_volume or not s.conn["deep"]["up"]: continue
                    if len(s.hot) >= s.cfg.hot_slots:
                        idle = [k for k, t in sorted(s.hot.items(), key=lambda a: a[1]) if time.time() - t > 1800 and k not in s.e.shadow.open and not s.e.broker.pending.get(k) and not any(k in p.pos for p in s.e.pf.values())]
                        if not idle: break
                        s.hot.pop(idle[0]); s.deep.remove(idle[0])
                        await s._send("UNSUBSCRIBE", s._streams(idle[0])); s.e.markets.pop(idle[0], None)
                    s.hot[y] = time.time(); s.deep.append(y)
                    await s._send("SUBSCRIBE", s._streams(y))
                    asyncio.ensure_future(s.warm(y))
                    s.e.say("SCOUT", f"Promoted {y[:-4]} to full order-book monitoring.", s.now(), y)
            except Exception as x: s.e.error("promote", repr(x), s.now())

    async def start(s):
        for a in range(1000):
            try:
                await s.sync_clock(); await s.choose(); break
            except Exception as x:
                s.e.error("connection", f"exchange unreachable: {x!r}", time.time() * 1000)
                await asyncio.sleep(min(60, 2 ** min(a, 6)))
        t = [s._socket("deep", s.cfg.ws_base, s._open_deep, s._msg_deep), s._socket("all-markets", s.cfg.ws_base + "?streams=!miniTicker@arr", s._open_all, s._msg_all),
             s.warm_all(), s.reconcile_hours(), s.promote(), s._clock()]
        await asyncio.gather(*t)

    async def _clock(s):
        while True:
            await asyncio.sleep(600)
            try: await s.sync_clock()
            except Exception as x: s.e.error("clock", repr(x), s.now())
