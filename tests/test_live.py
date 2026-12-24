"""Real process, real sockets, fake exchange: startup, reconnection, crash recovery, sign-in and controls."""
import asyncio, os, signal, socket, subprocess, sys
import aiohttp, pytest
from aiohttp import web
from fake_exchange import Fake
from midas.db import DB
from midas.intel import NewsDesk, parse_feed
from midas.config import Config
from midas import replay
from midas.lab import promote, walk_forward
from midas.report import uptime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def port():
    with socket.socket() as s: s.bind(("127.0.0.1", 0)); return s.getsockname()[1]


async def until(f, t=40):
    for _ in range(t * 5):
        try:
            x = await f()
            if x: return x
        except (aiohttp.ClientError, OSError): pass
        await asyncio.sleep(.2)
    raise AssertionError("timed out")


def test_live_process(tmp_path):
    async def go():
        fx = Fake(vol=4e-4); run = web.AppRunner(fx.app, shutdown_timeout=1); await run.setup(); fp, ap = port(), port(); await web.TCPSite(run, "127.0.0.1", fp).start()
        env = {**os.environ, "MIDAS_DATA_DIR": str(tmp_path), "MIDAS_PORT": str(ap), "MIDAS_INTEL": "0", "MIDAS_V3": "1", "MIDAS_SETUP_CODE": "abc123", "NO_PROXY": "127.0.0.1", "MIDAS_REST_BASE": f"http://127.0.0.1:{fp}", "MIDAS_WS_BASE": f"ws://127.0.0.1:{fp}/stream"}
        start = lambda: subprocess.Popen([sys.executable, "-m", "midas", "run"], cwd=ROOT, env=env)
        p = start(); u = f"http://127.0.0.1:{ap}"; O = {"Origin": u}
        try:
            async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)) as h:
                async def post(path, d, hd=O):
                    async with h.post(u + path, json=d, headers=hd) as r: return r.status, await r.json()
                async def st():
                    async with h.ws_connect(u + "/ws", headers=O) as w:
                        while True:
                            d = (await w.receive(timeout=10)).json()
                            if d["type"] == "state": return d
                await until(lambda: h.get(u + "/healthz"))
                async with h.get(u + "/api/history?kind=trades") as r: assert r.status == 401
                assert (await post("/api/stop", {}))[0] == 401
                assert (await post("/api/login", dict(code="wrong", password="a" * 12)))[0] == 403 and (await post("/api/login", dict(code="abc123", password="short")))[0] == 400
                assert (await post("/api/login", dict(code="abc123", password="correct horse")))[0] == 200
                assert (await post("/api/stop", {}, {"Origin": "https://evil.example"}))[0] == 403
                async def ready():
                    s = await st(); return s if s["markets"] and all(m["ready"] and m["spread"] for m in s["markets"]) and s["markets_scanned"] >= 8 else None
                s = await until(ready); assert s["mode"] == "test_feed" and s["counts"]["errors"] == 0 and "USDCUSDT" not in [m["symbol"] for m in s["markets"]]
                for w in list(fx.ws): await w.close()                                   # cut every connection
                async def again():
                    x = await st(); return x if all(c["up"] and c["drops"] >= 1 for c in x["conns"]) and all(m["ready"] for m in x["markets"]) else None
                x = await until(again); assert x["counts"]["events"] > s["counts"]["events"]
                assert (await post("/api/stop", {}))[0] == 200; await asyncio.sleep(1.5)
                p.send_signal(signal.SIGKILL); p.wait(); p = start()                       # hard crash
                async def back(): x = await st(); return x if x["stopped"] else None
                assert (await until(back))["stopped"] == "pressed by the CEO"                  # cookie, password and stop all survived
                assert (await post("/api/resume", {}))[0] == 200 and (await st())["stopped"] is None
                async def trend(): 
                    async with h.get(u + "/api/v3") as r: x = await r.json(); return x if x["trend"]["target"] is not None else None
                x = await until(trend); assert x["on"] and x["backup"]["ok"] and {v["id"] for v in x["variants"]} == {"F", "XN", "XS", "XB"} and x["shared"]["start"if False else "equity"] > 9000 and not [e for e in [x["shared"]["unreconciled"]] if e]
                async with h.get(u + "/api/report?hours=1&format=md") as r: assert "TEST FEED" in await r.text()
                async with h.get(u + "/api/chart?symbol=BTCUSDT&tf=1h") as r: assert len((await r.json())["bars"]) > 100
            p.send_signal(signal.SIGTERM); assert p.wait(15) == 0
        finally:
            if p.poll() is None: p.kill()
            await run.cleanup()
    asyncio.run(go())


def test_news_confirmation_dates_and_matching():
    d = NewsDesk(DB(":memory:"), known=lambda: ["SOLUSDT", "ONEUSDT", "BTCUSDT"]); now = 1e12
    a = d.add("CoinDesk", .8, "Solana ETF approved by regulators in landmark decision", "", now - 60_000, now); assert not a["confirmed"] and a["symbols"] == ["SOLUSDT"] and a["direction"] > 0
    assert d.catalyst("SOLUSDT", now)["confirmed"] is False
    d.add("Reddit r/CryptoCurrency", .3, "Solana ETF approved by regulators landmark", "", now, now); assert not a["confirmed"]       # crowd cannot confirm
    d.add("The Block", .8, "Regulators approved Solana ETF in landmark decision today", "", now, now); assert a["confirmed"]
    assert d.add("CoinDesk", .8, "From the future", "", now + 600_000, now) is None and d.symbols("ONE thing to know") == set()
    assert d.catalyst("SOLUSDT", now + 1_200_000) is None                                                                                  # stale
    d.add("SEC", 1.0, "SEC charges Bitcoin firm with fraud", "", now, now); assert d.bearish("BTCUSDT", now) and not d.catalyst("BTCUSDT", now)
    with pytest.raises(ValueError): parse_feed(b'<?xml version="1.0"?><!DOCTYPE a [<!ENTITY x "y">]><rss/>')
    assert parse_feed(b"<rss><channel><item><title>T</title><pubDate>Tue, 22 Dec 2026 10:00:00 GMT</pubDate></item><item><title>undated</title></item></channel></rss>")[0][0] == "T"


def test_uptime_counts_only_recorded_time():
    up, gaps = uptime([0, 30_000, 60_000, 3_600_000, 3_630_000]); assert up == 90_000 and len(gaps) == 1


def test_lab_rejects_noise_and_guards_promotion(tmp_path):
    j = DB(str(tmp_path / "j.db")); r = walk_forward(Config(), {"BTCUSDT": replay.random_walk(9000, 21)}, "C", j, folds=2, min_trades=3)
    assert r["status"] == "rejected"
    if "id" in r:
        with pytest.raises(SystemExit): promote(j, r["id"])
