"""A local stand-in for Binance's public endpoints, used ONLY to test plumbing. Its prices are invented."""
import asyncio
import math
import random
import time

import orjson
from aiohttp import web

SYMS = {"BTCUSDT": 47000.0, "ETHUSDT": 1560.0, "SOLUSDT": 59.0, "XRPUSDT": .78, "DOGEUSDT": .0494, "ADAUSDT": .41, "LINKUSDT": 12.2, "AVAXUSDT": 14.1, "USDCUSDT": 1.0}
IV = {"1m": 60_000, "5m": 300_000, "15m": 900_000, "1h": 3_600_000, "4h": 14_400_000, "1d": 86_400_000}


class Fake:
    def __init__(s, seed=5, vol=1e-4):
        s.r = random.Random(seed); s.p = dict(SYMS); s.vol = vol; s.ws = set(); s.connects = 0; s.fail_rest = False; s.mute = False
        s.app = web.Application(); s.app.add_routes([web.get("/api/v3/time", s.time), web.get("/api/v3/ticker/24hr", s.tick), web.get("/api/v3/klines", s.kl), web.get("/stream", s.stream)])

    async def time(s, r): return web.json_response(dict(serverTime=int(time.time() * 1000)))
    async def tick(s, r): return web.json_response([dict(symbol=k, lastPrice=str(v), quoteVolume="90000000") for k, v in s.p.items()])

    async def kl(s, r):
        if s.fail_rest: return web.Response(status=503)
        q = r.query; iv = IV[q["interval"]]; n = int(q["limit"]); now = int(time.time() * 1000); t0 = now // iv * iv; p = s.p[q["symbol"]]
        rr = random.Random(q["symbol"] + q["interval"]); sd = 0.0005 * math.sqrt(iv / 60_000); c = [p]
        for _ in range(n): c.append(c[-1] * (1 + rr.gauss(0, sd)))
        c.reverse(); out = []
        for i in range(n):
            o, z = c[i], c[i + 1]
            out.append([t0 - (n - 1 - i) * iv, str(o), str(max(o, z) * (1 + sd / 2)), str(min(o, z) * (1 - sd / 2)), str(z), "50", 0, str(50 * z), 20, "25", str(25 * z), "0"])
        return web.json_response(out)

    async def stream(s, r):
        ws = web.WebSocketResponse(); await ws.prepare(r); s.connects += 1; s.ws.add(ws)
        sub = set((r.query.get("streams") or "").split("/")) - {""}

        async def pump():
            i = 0
            while not ws.closed:
                await asyncio.sleep(0.05); i += 1
                if s.mute: continue
                now = int(time.time() * 1000)
                if "!miniTicker@arr" in sub:
                    if i % 20 == 0: await ws.send_bytes(b"") if False else await ws.send_str(orjson.dumps(dict(stream="!miniTicker@arr", data=[dict(e="24hrMiniTicker", E=now, s=k, c=str(v), q="90000000") for k, v in s.p.items()])).decode())
                    continue
                for k in s.p:
                    y = k.lower()
                    if y + "@aggTrade" not in sub: continue
                    s.p[k] *= 1 + s.r.gauss(0, s.vol); p = s.p[k]
                    await ws.send_str(orjson.dumps(dict(stream=y + "@depth20@100ms", data=dict(lastUpdateId=i, bids=[[str(p * (1 - 2e-5 - j * 5e-5)), str(9000 / p)] for j in range(20)], asks=[[str(p * (1 + 2e-5 + j * 5e-5)), str(9000 / p)] for j in range(20)]))).decode())
                    await ws.send_str(orjson.dumps(dict(stream=y + "@aggTrade", data=dict(e="aggTrade", E=now, T=now, s=k, a=i, p=str(p), q=str(s.r.random() * 900 / p), m=s.r.random() < .5))).decode())
        t = asyncio.create_task(pump())
        async for m in ws:
            d = orjson.loads(m.data)
            (sub.update if d["method"] == "SUBSCRIBE" else sub.difference_update)(d["params"]); await ws.send_str(orjson.dumps(dict(result=None, id=d["id"])).decode())
        t.cancel(); s.ws.discard(ws); return ws


if __name__ == "__main__":
    web.run_app(Fake(vol=6e-4).app, port=9100, print=None)
