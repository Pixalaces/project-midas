"""The unattended live process: feed, desks, dashboard, heartbeat, reports and watchdog."""
import asyncio
import os
import signal
import time
from urllib.parse import urlsplit

import aiohttp
from aiohttp import web

from .config import Config
from .db import DB
from .engine import Engine
from .feed import Feed
from .intel import LLM, NewsDesk, SentimentDesk
from .lab import promoted
from .notify import Telegram
from .report import build, markdown, uptime
from .server import Server, process_stats
from .strategies import ALL
from .v3.variants import without_agents



def official(cfg):
    """Only Binance's own public hosts may be labelled live."""
    return all(urlsplit(u).hostname in ("data-api.binance.vision", "api.binance.com", "data-stream.binance.vision", "stream.binance.com") and u.split(":")[0] in ("https", "wss") for u in (cfg.rest_base, cfg.ws_base))


class App:
    def __init__(s, cfg):
        s.cfg = cfg; s.test = None; s.tg = s.llm = s.feed = None
        s.exit = asyncio.Event(); s.code = 0; s.boot = time.time()

    def conns(s):
        now = time.time()
        return [dict(name=k, up=c["up"], drops=c["drops"], age=now - c["last"] if c["last"] else None) for k, c in s.feed.conn.items()] if s.feed else []

    def healthy(s):
        if s.engine.stopped: return True, "emergency stop is on"
        if time.time() - s.boot < 180: return True, "starting"
        if s.feed and time.time() - s.feed.last_data > 60: return False, "no market data for over a minute"
        if s.engine.db.failures: return False, "database writes are failing"
        return True, "ok"

    async def run(s):
        live = os.path.join(s.cfg.data_dir, "live.db"); note = None
        if s.cfg.v3:
            from .v3.backup import before_v3
            note = before_v3(live)
            if not note["ok"]: s.cfg.v3 = 0; print("V3 stays off:", note["why"], flush=True)     # never start V3 without a verified copy of the original records
        db = DB(live)
        if note: db.set("v3_backup", note)
        if s.cfg.v3 and not db.get("v3_start"): db.set("v3_start", time.time() * 1000)
        async with aiohttp.ClientSession(trust_env=True, connector=aiohttp.TCPConnector(limit=40)) as http:
            s.tg = Telegram(http, db)
            s.llm = LLM(s.cfg, db, http, db.get("llm_key") or os.environ.get("ANTHROPIC_API_KEY", ""))
            news = NewsDesk(db, http, lambda: s.engine.scout.hist or s.engine.markets)
            senti = SentimentDesk(db, http, news)
            s.engine = e = Engine(s.cfg, db, "live_paper" if official(s.cfg) else "test_feed", [c() for c in ALL.values()] + (without_agents() if s.cfg.v3 else []) + promoted(db), news, senti, notify=s.tg)
            news.engine = senti.engine = e
            s.feed = f = Feed(e, http)
            srv = Server(s)
            runner = web.AppRunner(srv.web, access_log=None); await runner.setup()
            await web.TCPSite(runner, s.cfg.host, s.cfg.port).start()
            n = sum(len(p.pos) for p in e.pf.values())
            e.say("CHIEF", "Desk online in paper mode." + (f" Recovered {n} open position{'s' * (n > 1)} from the database." if n else ""), f.now(), kind="system")
            s.tg("system", "Desk started." + (f" Recovered {n} open positions." if n else ""))
            loop = asyncio.get_running_loop()
            for g in (signal.SIGTERM, signal.SIGINT): loop.add_signal_handler(g, s.exit.set)
            jobs = [s.ticker(), s.flusher(), s.heartbeat(), srv.broadcast(), s.tg.loop(), f.start()]
            if s.cfg.intel: jobs += [news.loop(f.now, s.llm), senti.loop(lambda: f.deep), senti.liquidations()]
            else: news.status = senti.status = "switched off"
            e.futures = None
            if e.trend:
                jobs.append(s.daily_closes())
                if s.cfg.intel:
                    from .v3.futures import Desk
                    e.futures = Desk(e, http, f.get); jobs.append(e.futures.loop(f.now))
                    from .v3.gated import Gated
                    e.gated = Gated(e, f.get); jobs.append(e.gated.loop(f.now))
            tasks = [asyncio.create_task(s.guard(j)) for j in jobs]
            await s.exit.wait()
            for t in tasks: t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            e.tick(f.now())
            db.run("update runs set ended=? where id=?", (time.time() * 1000, e.run))
            await runner.cleanup(); db.close()
        return s.code

    async def guard(s, job):
        """A crashed background job ends the process so the supervisor restarts everything cleanly from the database."""
        try: await job
        except asyncio.CancelledError: raise
        except Exception as x:
            import traceback; traceback.print_exc()
            s.engine.error("crash", f"{job.__qualname__}: {x!r}\n{traceback.format_exc()}"); s.code = 1; s.exit.set()

    async def ticker(s):
        bad = 0
        while True:
            await asyncio.sleep(1 - time.time() % 1)
            try: s.engine.tick(s.feed.now()); bad = 0
            except Exception as x:
                bad += 1; s.engine.error("tick", repr(x))
                if bad == 5: s.engine.emergency_stop("five consecutive engine errors")
            if time.time() - max(s.feed.last_data, s.boot) > s.cfg.watchdog_s:
                s.engine.error("watchdog", "no market data; restarting"); s.tg("system", "No market data for five minutes. Restarting."); s.code = 1; s.exit.set()

    async def daily_closes(s):
        """Fetch BTC's official daily closes soon after each UTC midnight. Until they arrive the trend account does nothing."""
        while True:
            now = s.feed.now()
            if s.engine.trend.stale(now):
                try:
                    r = await s.feed.get("/api/v3/klines", symbol="BTCUSDT", interval="1d", limit=210)
                    if not s.engine.trend.load([(int(x[0]), float(x[4])) for x in r], now): raise ValueError("daily history is incomplete")
                except Exception as x: s.engine.error("trend", repr(x), now)
            await asyncio.sleep(60 if s.engine.trend.stale(s.feed.now()) else 20)

    async def flusher(s):
        while True:
            await asyncio.sleep(0.5)
            try: await asyncio.to_thread(s.engine.db.flush)
            except Exception as x:
                print("database:", x, flush=True)
                if s.engine.db.failures == 10 and not s.engine.stopped: s.engine.emergency_stop("database writes are failing")

    async def heartbeat(s):
        e, db = s.engine, s.engine.db
        last = 0; day = int(time.time() // 86400)
        while True:
            await asyncio.sleep(30)
            now = time.time() * 1000
            if time.time() - s.feed.last_data < 45 and s.feed.msgs:
                n = e.counts["events"]
                db.put("heartbeats", run=e.run, ts=now, events=n - last, markets=len(e.scout.hist), data=dict(process_stats(), lat={k: h.json() for k, h in e.lat.items()})); last = n
                if not db.get("test_start"): db.set("test_start", now)
            t0 = db.get("test_start")
            if t0:
                done = db.get("test_done")
                up, gaps = uptime([r["ts"] for r in await asyncio.to_thread(db.all, "select ts from heartbeats where ts>=? order by ts", (t0,))]) if not done else (s.cfg.test_hours * 3.6e6, [])
                s.test = dict(start=t0, hours=up / 3.6e6, target=s.cfg.test_hours, gaps=len(gaps), done=bool(done))
                if not done and up >= s.cfg.test_hours * 3.6e6: await s.report(t0, now, "test-18h"); db.set("test_done", now)
            if int(time.time() // 86400) != day:
                day = int(time.time() // 86400); await s.report(now - 86_400_000, now, time.strftime("daily-%Y-%m-%d", time.gmtime(time.time() - 3600)))
                db.run("delete from bars1m where t<?", (now - s.cfg.keep_bars_days * 86_400_000,)); db.run("delete from equity where ts<? and cast(ts/60000 as int)%60!=0", (now - 14 * 86_400_000,)); db.run("delete from chat where ts<?", (now - 60 * 86_400_000,))

    async def report(s, t0, t1, name):
        d = await asyncio.to_thread(build, s.engine.db, t0, t1, {x["id"]: x["name"] for x in s.engine.leaderboard()})
        p = os.path.join(s.cfg.data_dir, "reports"); os.makedirs(p, exist_ok=True)
        with open(os.path.join(p, name + ".md"), "w") as f: f.write(markdown(d))
        s.engine.db.set("report:" + name, d)
        t = f"{name}: {d['elapsed_h']:.1f}h running, {d['trades']} trades closed, net {d['net']:+.2f} USDT after {d['fees']:.2f} in fees.\n" + "\n".join("- " + x for x in d["findings"][:5])
        s.engine.say("CHIEF", t.split("\n")[0], t1, kind="report"); s.tg("report", t)


def main(cfg=None):
    return asyncio.run(App(cfg or Config.load()).run())
