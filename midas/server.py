"""Dashboard API. Everything needs a signed-in session; every change needs a same-origin POST."""
import asyncio
import hashlib
import hmac
import os
import secrets
import time
from pathlib import Path

import orjson
from aiohttp import WSMsgType, web

from .agents import pct
from .benchmark import SYMS
from .report import build, markdown

WEB = Path(__file__).parent / "web"
js = lambda d, status=200: web.Response(body=orjson.dumps(d, default=str, option=orjson.OPT_NON_STR_KEYS), content_type="application/json", status=status)


class Auth:
    def __init__(s, db):
        s.db = db
        s.off = os.environ.get("MIDAS_NO_AUTH") == "1"
        s.code = os.environ.get("MIDAS_SETUP_CODE", "")
        s.fail = []
        k = db.get("cookie_key")
        if not k: k = secrets.token_hex(32); db.set("cookie_key", k); db.flush()
        s.key = k.encode()

    def hash(s, pw, salt): return hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=2 ** 14, r=8, p=1).hex()
    def has(s): return bool(s.db.get("password"))

    def set(s, pw):
        salt = secrets.token_hex(16); s.db.set("password", [salt, s.hash(pw, salt)]); s.db.flush()

    def check(s, pw):
        salt, h = s.db.get("password"); return hmac.compare_digest(h, s.hash(pw, salt))

    def token(s):
        t = str(int(time.time()) + 30 * 86400); return t + "." + hmac.new(s.key, t.encode(), "sha256").hexdigest()

    def ok(s, req):
        if s.off: return True
        t, _, sig = req.cookies.get("midas", "").partition(".")
        return t.isdigit() and int(t) > time.time() and hmac.compare_digest(sig, hmac.new(s.key, t.encode(), "sha256").hexdigest())

    def throttled(s):
        now = time.time(); s.fail = [t for t in s.fail if now - t < 300]; return len(s.fail) >= 10


def process_stats():
    try:
        with open("/proc/self/status") as f: rss = next(int(l.split()[1]) / 1024 for l in f if l.startswith("VmRSS"))
        return dict(rss_mb=round(rss), load=os.getloadavg()[0], cpu_s=time.process_time())
    except (OSError, StopIteration): return {}


class Server:
    def __init__(s, app):
        s.a = app; s.e = app.engine; s.db = app.engine.db
        s.auth = Auth(s.db); s.clients = {}
        s.ev = []; s.cpu = None
        w = web.Application(middlewares=[s.guard], client_max_size=100_000)
        w.add_routes([web.get("/", s.index), web.get("/healthz", s.health), web.get("/api/auth", s.auth_state), web.post("/api/login", s.login), web.post("/api/logout", s.logout), web.get("/ws", s.ws), web.get("/api/chart", s.chart), web.get("/api/history", s.history),
                      web.get("/api/report", s.report), web.get("/api/v3", s.v3), web.post("/api/stop", s.stop), web.post("/api/resume", s.resume), web.get("/api/settings", s.settings), web.post("/api/settings", s.save), web.post("/api/telegram-test", s.tg_test)])
        s.web = w

    @web.middleware
    async def guard(s, req, handler):
        if req.method == "POST":
            o = req.headers.get("Origin")
            if not o or o.split("://", 1)[-1] != req.host: return js(dict(error="Cross-site request refused."), 403)
        if req.path not in ("/", "/healthz", "/api/auth", "/api/login") and not s.auth.ok(req): return js(dict(error="Sign in first."), 401)
        r = await handler(req)
        if not r.prepared:
            r.headers.update({"X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store",
                              "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; connect-src 'self' ws: wss:; img-src 'self' data:; frame-ancestors 'none'"})
        return r

    async def index(s, r): return web.Response(body=(WEB / "index.html").read_bytes(), content_type="text/html", charset="utf-8")

    async def health(s, r):
        ok, why = s.a.healthy(); return js(dict(ok=ok, why=why), 200 if ok else 503)

    async def auth_state(s, r): return js(dict(signed_in=s.auth.ok(r), needs_setup=not s.auth.off and not s.auth.has()))

    async def login(s, r):
        if s.auth.throttled(): return js(dict(error="Too many attempts. Wait five minutes."), 429)
        d = await r.json(); pw = str(d.get("password", ""))[:200]
        if not s.auth.has():
            if not s.auth.code or not hmac.compare_digest(str(d.get("code", "")).encode(), s.auth.code.encode()): s.auth.fail.append(time.time()); return js(dict(error="That setup code is not right."), 403)
            if len(pw) < 10: return js(dict(error="Use at least 10 characters."), 400)
            await asyncio.to_thread(s.auth.set, pw)
        elif not await asyncio.to_thread(s.auth.check, pw): s.auth.fail.append(time.time()); return js(dict(error="Wrong password."), 403)
        x = js(dict(ok=True))
        x.set_cookie("midas", s.auth.token(), max_age=30 * 86400, httponly=True, samesite="Strict", secure=r.headers.get("X-Forwarded-Proto") == "https")
        return x

    async def logout(s, r): x = js(dict(ok=True)); x.del_cookie("midas"); return x

    # ---------------------------------------------------------------- live state
    def state(s):
        e, a = s.e, s.a
        now = time.time() * 1000; nw = e.now or now
        s.ev.append((time.time(), e.counts["events"], e.scout.updates, time.process_time())); s.ev = s.ev[-31:]
        dt = s.ev[-1][0] - s.ev[0][0] or 1
        rate = lambda i: (s.ev[-1][i] - s.ev[0][i]) / dt
        tr = [t for t in e.trade_times if nw - t < 3_600_000]
        m = [dict(symbol=x.sym, price=x.last, spread=x.spread_bps, imbalance=x.imb_ema, depth=x.depth_usd, ready=x.live_ready, ret=x.tf["5m"].ret(12), vol=x.tf["1m"].vol_ratio(60)) for x in list(e.markets.values()) if x.last]
        ag = [dict(id="SCOUT", status=e.scout.status), dict(id="NEWS", status=e.news.status), dict(id="SENTIMENT", status=e.sentiment.status), dict(id="CHARTS", status=f"{sum(x.live_ready and x.tf['5m'].ready() for x in e.markets.values())} of {len(e.markets)} markets with full history"),
              dict(id="SKEPTIC", status="EMERGENCY STOP" if e.stopped else f"{e.counts['rejected']} rejected, {e.counts['approved']} passed"), dict(id="CHIEF", status=f"{sum(len(p.pos) for p in e.pf.values())} positions managed")]
        ok, why = a.healthy()
        return dict(type="state", mode=e.mode, now=now, started=e.started, stopped=e.stopped, healthy=ok, health=why, totals=e.totals(), board=e.leaderboard(), positions=e.positions(), agents=ag, markets=m, movers=e.scout.rank[:12],
                    counts=e.counts, trades_minute=sum(nw - t < 60_000 for t in tr), trades_hour=len(tr), events_s=rate(1), scans_s=rate(2), cpu=rate(3), proc=process_stats(), markets_scanned=len(e.scout.hist),
                    latency={k: h.json() for k, h in e.lat.items()}, vetoes=sorted(e.skeptic.vetoes.items(), key=lambda x: -x[1])[:12], shadow=e.shadow.summary(), conns=a.conns(), news=e.news.snapshot(), sentiment=e.sentiment.snapshot(),
                    test=a.test, db_ms=s.db.flush_ms, telegram=dict(on=bool(a.tg and a.tg.c.get("token")), error=a.tg.error if a.tg else None), llm=dict(on=bool(a.llm and a.llm.key), spent=a.llm.spent if a.llm else 0, cap=e.cfg.llm_daily_usd, error=a.llm.error if a.llm else None),
                    limits=dict(risk=e.cfg.risk_per_trade, daily=e.cfg.max_daily_loss, dd=e.cfg.max_drawdown), latency_assumed=e.cfg.latency_ms, fee_bps=e.cfg.taker_fee_bps)

    async def broadcast(s):
        while True:
            t = time.perf_counter(); await asyncio.sleep(1)
            s.e.lat["loop"].add(max(0.01, (time.perf_counter() - t - 1) * 1000))
            if not s.clients: s.state() if int(time.time()) % 5 == 0 else None; continue
            b = orjson.dumps(s.state(), default=str, option=orjson.OPT_NON_STR_KEYS).decode()
            for ws, seq in list(s.clients.items()):
                try:
                    c = [m for m in s.e.chat if m["seq"] > seq]
                    async with asyncio.timeout(5):
                        if c: await ws.send_str(orjson.dumps(dict(type="chat", items=c), default=str).decode()); s.clients[ws] = c[-1]["seq"]
                        await ws.send_str(b)
                except Exception: s.clients.pop(ws, None); await ws.close()

    async def ws(s, r):
        o = r.headers.get("Origin", "")
        if o.split("://", 1)[-1] != r.host: return js(dict(error="Cross-site request refused."), 403)
        ws = web.WebSocketResponse(heartbeat=25, compress=True); await ws.prepare(r)
        if len(s.clients) >= 20: await ws.close(); return ws
        s.clients[ws] = 0
        try:
            async for m in ws:
                if m.type == WSMsgType.ERROR: break
        finally: s.clients.pop(ws, None)
        return ws

    async def chart(s, r):
        m = s.e.markets.get(r.query.get("symbol", "BTCUSDT")); tf = r.query.get("tf", "5m")
        if not m or tf not in m.tf: return js(dict(error="Not monitored."), 404)
        x = m.tf[tf]; b = [y.row() for y in x.last(160)] + ([x.cur.row()] if x.cur else [])
        t0 = b[0][0] if b else 0
        f = await asyncio.to_thread(s.db.all, "select ts,portfolio,side,price,reason from fills where symbol=? and ts>=? order by ts desc limit 60", (m.sym, t0))
        lv = [dict(kind=k, price=v) for p in s.e.positions() if p["symbol"] == m.sym for k, v in (("entry", p["entry"]), ("stop", p["stop"]), ("target", p["target"])) if v]
        poc = x.volume_poc(); bb = x.bbands()
        return js(dict(symbol=m.sym, tf=tf, ms=x.ms, bars=b, fills=f, levels=lv[:9], ind=dict(rsi=x.rsi, macd=x.hist, ema21=x.ema[21], ema50=x.ema[50], atr=x.atr, vwap=x.vwap if tf in ("1m", "5m", "15m") else None, bb=bb, poc=poc)))

    async def history(s, r):
        k = r.query.get("kind")
        sql = dict(trades="select * from trades order by exit_ts desc limit 200", rejected="select id,ts,strategy,symbol,decision,vetoes,data,shadow_r from proposals where decision!='BUY' order by ts desc limit 150", errors="select ts,kind,detail from errors order by ts desc limit 100",
                   opportunities="select * from opportunities order by ts desc limit 100", news="select ts_pub,source,title,link,direction,confirmed,symbols,kind,method from news order by ts_pub desc limit 60", versions="select id,ts,strategy,params,status from versions order by ts desc limit 50",
                   equity="select cast(ts/600000 as int)*600000 t, sum(e) v from (select ts, portfolio, avg(equity) e from equity where length(portfolio)=1 and portfolio not in ('Z','S') group by cast(ts/600000 as int), portfolio) group by t order by t desc limit 1000").get(k)
        if not sql: return js(dict(error="Unknown."), 404)
        rows = await asyncio.to_thread(s.db.all, sql)
        for x in rows:
            for c in ("vetoes", "data", "review", "symbols", "params"):
                if isinstance(x.get(c), str): x[c] = orjson.loads(x[c])
        return js(rows)

    async def report(s, r):
        h = min(24 * 90, max(0.1, float(r.query.get("hours", 24)))); now = time.time() * 1000
        d = await asyncio.to_thread(build, s.db, now - h * 3.6e6, now, {x["id"]: x["name"] for x in s.e.leaderboard()})
        return web.Response(text=markdown(d), content_type="text/markdown") if r.query.get("format") == "md" else js(d)

    async def v3(s, r):
        if not s.e.risk: return js(dict(on=False))
        from .v3.view import build as view
        return js(await view(s.e, s.a))

    # ---------------------------------------------------------------- controls
    async def stop(s, r): s.e.emergency_stop("pressed by the CEO"); return js(dict(ok=True))

    async def resume(s, r):
        d = await r.json(); pid = d.get("portfolio")
        if pid and pid not in s.e.pf and not any(b.id == pid and hasattr(b, "halt") for b in s.e.bench): return js(dict(error="No such portfolio."), 404)
        s.e.resume(pid); return js(dict(ok=True))

    async def settings(s, r):
        t = s.db.get("telegram", {}) or {}
        return js(dict(telegram=dict(set=bool(t.get("token")), chat=t.get("chat", ""), kinds=t.get("kinds", {})), llm=dict(set=bool(s.a.llm and s.a.llm.key), model=s.e.cfg.llm_model, cap=s.e.cfg.llm_daily_usd)))

    async def save(s, r):
        d = await r.json()
        if "telegram" in d:
            o = s.db.get("telegram", {}) or {}; n = d["telegram"]
            o.update(chat=str(n.get("chat", ""))[:64], kinds={k: bool(v) for k, v in (n.get("kinds") or {}).items() if k in ("trade", "risk", "report", "system")})
            tok = str(n.get("token") or "").strip()
            if tok:
                if not all(c.isalnum() or c in ":_-" for c in tok) or len(tok) > 100: return js(dict(error="That does not look like a bot token."), 400)
                o["token"] = tok
            s.db.set("telegram", o); s.db.flush(); s.a.tg and s.a.tg.reload()
        if "llm_key" in d:
            k = str(d["llm_key"]).strip()[:300]; s.db.set("llm_key", k); s.db.flush()
            if s.a.llm: s.a.llm.key = k
        return js(dict(ok=True))

    async def tg_test(s, r):
        if not s.a.tg or not s.a.tg.c.get("token"): return js(dict(error="Add a bot token and chat ID first."), 400)
        return js(dict(ok=True)) if await s.a.tg.send("Test message. Notifications are working.") else js(dict(error=s.a.tg.error), 502)
