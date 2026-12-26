"""Event-driven core. Live feed, tick replay, bar replay and synthetic tests all run through this same code."""
import math
import time
import traceback
import uuid
from collections import deque

from . import __version__
from .agents import Charts, Chief, Scout, Skeptic, pct, px
from .benchmark import Benchmark
from .broker import Broker, Portfolio, Position, uid
from .learning import Shadow, review
from .market import Market
from .strategies import ALL

DAY = 86_400_000


class Hist:
    """Log-bucketed latency histogram (about 4% resolution), constant memory."""

    def __init__(s): s.b = {}; s.n = 0; s.max = 0.0

    def add(s, ms):
        k = int(math.log(max(ms, 1e-4)) * 25)
        s.b[k] = s.b.get(k, 0) + 1; s.n += 1
        if ms > s.max: s.max = ms

    def q(s, *qs):
        if not s.n: return [None] * len(qs)
        out, c, it = [], 0, iter(sorted(s.b.items()))
        k, v = next(it); c = v
        for q in qs:
            while c < q * s.n:
                k, v = next(it); c += v
            out.append(math.exp((k + 0.5 if k >= 0 else k - 0.5) / 25))
        return out

    def json(s):
        a = s.q(.5, .95, .99)
        return dict(p50=a[0], p95=a[1], p99=a[2], max=s.max if s.n else None, n=s.n)


class Quiet:
    """Stands in for News/Sentiment when a run has no such data. It abstains; it never invents a reading."""

    def __init__(s, name): s.name = name; s.status = "not available in this run"
    def vote(s, m): return None, "no data source in this run"
    def catalyst(s, sym, now): return None
    def bearish(s, sym, now): return None
    def manipulation(s, m): return None
    def snapshot(s): return dict(status=s.status)


class Engine:
    def __init__(s, cfg, db, mode="live_paper", strategies=None, news=None, sentiment=None, benchmarks=True, notify=None, flow=True):
        s.cfg, s.db, s.mode, s.flow = cfg, db, mode, flow
        s.run = uuid.uuid4().hex[:10]
        s.markets = {}
        s.now = 0.0
        s.started = time.time() * 1000
        s.stopped = db.get("stopped")
        s.notify = notify or (lambda kind, text: None)
        s.counts = dict(events=0, opportunities=0, proposals=0, approved=0, rejected=0, fills=0, missed=0, errors=0)
        s.lat = dict(feed=Hist(), process=Hist(), decide=Hist(), loop=Hist())
        s.chat = deque(maxlen=300); s.chat_seq = 0
        s.recent_entries = deque(maxlen=500)
        s.trade_times = deque(maxlen=5000)
        s.scout, s.charts, s.skeptic, s.chief = Scout(s), Charts(s), Skeptic(s), Chief(s)
        s.news = news or Quiet("NEWS"); s.sentiment = sentiment or Quiet("SENTIMENT")
        s.broker = Broker(cfg, s.skeptic, s._fill)
        s.shadow = Shadow(db)
        s.strats = strategies if strategies is not None else [c() for c in ALL.values()]
        s.pf = {}
        for st in s.strats:
            p = s.pf[st.pid] = Portfolio(st.pid, st.name, cfg.start_cash)
            d = db.get("pf:" + st.pid)
            if d: p.restore(d)
        s.paused = frozenset(x.strip() for x in cfg.paused.split(",") if x.strip())
        was = db.get("paused") or []
        if (was[-1][1] if was else "") != cfg.paused: db.set("paused", was + [[time.time() * 1000, cfg.paused]])     # dated, so results before and after are never mixed up
        for k in s.paused & set(s.pf): s.pf[k].paused = True
        s.risk = None
        if cfg.v3:
            from .v3.shared import attach
            attach(s, db)
        s.oneshot = None
        if cfg.one_shot:
            from .v3.oneshot import OneShot
            s.oneshot = OneShot(s, db)
        s.bench = [Benchmark(r) for r in "ABCDE"] if benchmarks else []
        for b in s.bench:
            d = db.get("bench:" + b.id)
            if d: b.restore(d)
        s.trend = None
        if cfg.v3 and benchmarks:
            from .v3.trend import TrendAccount
            s.trend = TrendAccount(cfg); d = db.get("bench:MT"); d and s.trend.restore(d); s.bench.append(s.trend)
        s.cool = {}; s.said = {}; s.dirty = set(); s.last_min = s.last_sec = 0
        s.day = None
        s.ctx = dict(news=s.news, votes=s.votes, now=0)
        db.put("runs", id=s.run, mode=mode, started=s.started, version=__version__, config=cfg.json())

    # ---------------------------------------------------------------- group chat
    def say(s, agent, text, now, symbol=None, kind="info", thread=None, data=None):
        s.chat_seq += 1
        m = dict(seq=s.chat_seq, ts=now, agent=agent, text=text, symbol=symbol, kind=kind, thread=thread)
        s.chat.append(m)
        s.db.put("chat", run=s.run, ts=now, agent=agent, kind=kind, symbol=symbol, thread=thread, text=text, data=data or {})

    def error(s, kind, detail, now=None):
        s.counts["errors"] += 1
        s.db.put("errors", run=s.run, ts=now or time.time() * 1000, kind=kind, detail=str(detail)[:2000])

    # ---------------------------------------------------------------- events
    def market(s, sym):
        m = s.markets.get(sym)
        if m is None:
            m = s.markets[sym] = Market(sym, s.flow)
            m.real_book = s.flow
        return m

    def on_trade(s, sym, ts, p, q, buy, now):
        m = s.market(sym)
        s.counts["events"] += 1; s.now = now
        closed = m.on_trade(ts, p, q, buy)
        if s.risk and sym in s.shared.maker.live: s.shared.maker.on_trade(sym, p, q, buy, now)
        if closed: s._closed(m, closed, now)

    def on_book(s, sym, ts, bids, asks, now):
        m = s.market(sym)
        s.counts["events"] += 1; s.now = now
        m.on_book(ts, bids, asks)
        if not bids or not asks: return
        if s.broker.pending.get(sym): s.broker.on_book(m, now)
        for pf in s.pf.values():
            pos = pf.pos.get(sym)
            if pos is not None:
                a = s.chief.manage(pf, pos, m, now)
                if a: s._sell(pf, pos, a[1], a[2], a[0], a[3], now)
        if sym in s.shadow.open: s.shadow.on_price(m, now)

    def on_tickers(s, now, rows):
        s.counts["events"] += len(rows)
        s.scout.on_tickers(now, rows)

    def tick(s, now):
        """Once a second: close quiet bars, check limits, save state."""
        s.now = now
        for m in list(s.markets.values()):
            c = m.roll(now)
            if c: s._closed(m, c, now)
        for pf in s.pf.values(): s._limits(pf, now)
        for pid in s.dirty: s.db.set("pf:" + pid, s.pf[pid].dump())
        s.dirty.clear()
        if now // 60_000 != s.last_min:
            s.last_min = now // 60_000
            s._minute(now)

    def _minute(s, now):
        if s.risk: s.shared.minute(now)
        for b in s.bench:
            n = (len(b.pos), len(b.trades), getattr(b, "halt", None), getattr(b, "acted", None), getattr(b, "day", None))
            if s.stopped and b is s.trend: b.close(now, s.markets)
            else: b.scan(now, s.markets, s._bench_trade)
            b.mark(s.markets)
            if (len(b.pos), len(b.trades), getattr(b, "halt", None), getattr(b, "acted", None), getattr(b, "day", None)) != n: s.db.set("bench:" + b.id, b.dump())
            s.db.put("equity", run=s.run, ts=now, portfolio=b.id, equity=b.eq, cash=b.cash, dd=b.max_dd)
        for pf in s.pf.values():
            s.db.put("equity", run=s.run, ts=now, portfolio=pf.id, equity=pf.eq, cash=pf.cash, dd=1 - pf.eq / pf.peak)
            s.dirty.add(pf.id)
        s.scout.follow(now)
        s.said = {k: v for k, v in s.said.items() if now - v < 900_000}

    def _bench_trade(s, b, sym, t0, t1, buy, sell, n):
        s.db.put("trades", id=uid(), run=s.run, portfolio=b.id, symbol=sym, entry_ts=t0, exit_ts=t1, qty=500 / buy, entry=buy, exit=sell,
                 gross=500 * (sell / buy - 1), fees=500 * (sell / buy - 1) - n, net=n, reason="time limit", data={}, review={})

    # ---------------------------------------------------------------- limits
    def _limits(s, pf, now):
        d = now // DAY
        pf.mark(s.markets)
        if pf.day != d:
            pf.day, pf.day_start = d, pf.eq
            if pf.halt == "daily": pf.halt = None; s.say("SKEPTIC", f"{pf.name}: new UTC day, daily loss limit reset.", now, kind="risk")
            s.dirty.add(pf.id)
        if pf.halt: 
            if pf.pos: s.flatten(pf, pf.halt + " loss limit", now)
            return
        if 1 - pf.eq / pf.peak >= s.cfg.max_drawdown: pf.halt = "drawdown"
        elif 1 - pf.eq / pf.day_start >= s.cfg.max_daily_loss: pf.halt = "daily"
        if pf.halt:
            t = f"{pf.name}: {pf.halt} loss limit hit at {pf.eq:,.2f} USDT. Closing positions and blocking entries" + (" until you resume it." if pf.halt == "drawdown" else " until the next UTC day.")
            s.say("SKEPTIC", t, now, kind="risk"); s.notify("risk", t)
            s.flatten(pf, pf.halt + " loss limit", now); s.dirty.add(pf.id)

    def flatten(s, pf, why, now):
        for l in s.broker.pending.values():
            l[:] = [o for o in l if not (o["pf"] is pf and o["side"] == "buy")]
        for pos in list(pf.pos.values()):
            m = s.markets.get(pos.symbol)
            if not pos.closing: s._sell(pf, pos, pos.qty, why, "EXIT", (m.bid if m and m.bid else pos.entry), now)

    def emergency_stop(s, why, now=None):
        now = now or s.now or time.time() * 1000
        s.stopped = why
        s.db.set("stopped", why)
        s.broker.cancel_entries()
        for pf in s.pf.values(): s.flatten(pf, "emergency stop", now)
        s.say("SKEPTIC", f"EMERGENCY STOP: {why}. All entries blocked; open paper positions are being closed.", now, kind="risk")
        s.notify("risk", "EMERGENCY STOP: " + why)

    def resume(s, pid=None, now=None):
        now = now or time.time() * 1000
        own = next((b for b in s.bench if b.id == pid and hasattr(b, "halt")), None)
        if own:
            own.halt = own.acted = None; own.peak = own.day_start = own.eq; s.db.set("bench:" + pid, own.dump()); s.say("CHIEF", f"{own.name} resumed by the CEO.", now, kind="risk")
        elif pid:
            pf = s.pf[pid]; pf.halt = None; pf.peak = pf.day_start = pf.eq; s.dirty.add(pid)
            s.say("CHIEF", f"{pf.name} resumed by the CEO. Drawdown now measured from {pf.eq:,.2f}.", now, kind="risk")
        else:
            s.stopped = None; s.db.set("stopped", None)
            s.say("CHIEF", "Emergency stop released by the CEO.", now, kind="risk")

    # ---------------------------------------------------------------- decisions
    def votes(s, m):
        return dict(scout=s.scout.vote(m), news=s.news.vote(m), sentiment=s.sentiment.vote(m), charts=s.charts.vote(m))

    def _closed(s, m, closed, now):
        s.scout.scan(m, now, closed)
        if "1m" in closed and s.mode == "live_paper":
            b = m.tf["1m"].bars[-1]
            s.db.put("bars1m", True, symbol=m.sym, t=b.t, o=b.o, h=b.h, l=b.l, c=b.c, v=b.v, qv=b.qv, bqv=b.bqv, n=b.n)
        if "5m" in closed:
            for pf in s.pf.values():
                pos = pf.pos.get(m.sym)
                why = pos and s.chief.thesis_broken(pos, m, closed)
                if why: s._sell(pf, pos, pos.qty, why, "EXIT", m.bid or m.last, now)
        for st in s.strats:
            if st.on in closed and now >= s.cool.get((st.pid, m.sym), 0): s._consider(st, m, now)

    def _consider(s, st, m, now):
        t0 = time.perf_counter()
        s.ctx["now"] = now
        try: p = s.charts.propose(st, m, now, s.ctx)
        except Exception as e:
            s.error("strategy", f"{st.pid} {m.sym}: {e!r}\n{traceback.format_exc()}", now)
            s.cool[(st.pid, m.sym)] = now + 600_000
            return
        if p is None: return
        pf = s.pf[st.pid]
        votes = s.votes(m)
        p.votes = {k: v[0] for k, v in votes.items()}
        notional = s.skeptic.size(pf, p)
        ticket, vetoes = s.skeptic.review(p, pf, st, m, notional, now, s.news, s.sentiment)
        decision, why = s.chief.decide(p, votes, vetoes)
        passed = decision == "BUY"
        if passed and st.pid in s.paused: vetoes = [("STRATEGY_PAUSED", "new trades in this account are suspended")]; decision, why = s.chief.decide(p, votes, vetoes)
        if decision == "BUY":
            s.broker.buy(pf, p, notional, ticket, now)
            pf.entries.append(now)
            s.counts["approved"] += 1
        if s.risk and pf.id in ALL and pf.id != "Z":
            s.shared.offer(st, p, m, votes, now, passed)
            p.snapshot = s.shared.snapshot(m, pf, p, now)
        if s.oneshot: s.oneshot.offer(st, p, m, votes, now)          # last, so it cannot affect any other account
        s.lat["decide"].add((time.perf_counter() - t0) * 1000)
        s.counts["proposals"] += 1
        codes = [c for c, _ in vetoes]
        if decision != "BUY":
            s.counts["rejected"] += 1
            if decision != "HOLD": s.shadow.add(p, codes or ["CHIEF_SKIP"], notional or s.cfg.start_cash * 0.1)
        s.cool[(st.pid, m.sym)] = now + (st.cooldown if decision == "BUY" else min(st.cooldown, 300_000))
        s.db.put("proposals", id=p.id, run=s.run, ts=now, strategy=st.pid, symbol=m.sym, decision=decision, vetoes=codes, data=p.public())
        for k, v in votes.items():
            s.db.put("assessments", proposal=p.id, run=s.run, ts=now, agent=k.upper(), stance="abstain" if v[0] is None else "for" if v[0] > 0.1 else "against" if v[0] < -0.1 else "neutral", score=v[0], data=v[1])
        s.db.put("assessments", proposal=p.id, run=s.run, ts=now, agent="SKEPTIC", stance="veto" if vetoes else "pass", score=None, data=[f"{a}: {b}" for a, b in vetoes])
        key = (st.pid, codes[0] if codes else p.id)
        if now - s.said.get(key, -1e18) < 600_000: return       # repeated identical vetoes stay in the database, not the chat
        s.said[key] = now
        c = m.sym[:-4]
        f = lambda v: "abstains, " + v[1] if v[0] is None else f"{v[0]:+.2f}, {v[1]}"
        s.say("SCOUT", f"{c}: {f(votes['scout'])}.", now, m.sym, thread=p.id)
        s.say("NEWS", f"{c}: {f(votes['news'])}.", now, m.sym, thread=p.id)
        s.say("SENTIMENT", f"{c}: {f(votes['sentiment'])}.", now, m.sym, thread=p.id)
        s.say("CHARTS", f"{st.name}: long {c} at {px(p.entry)}, stop {px(p.stop)}, target {' then '.join(px(t) for t, _ in p.targets)}. {p.gross_bps:.0f} bps gross, {p.net_bps:.0f} after costs.", now, m.sym, "proposal", p.id, p.public())
        s.say("SKEPTIC", (f"Risk checks passed. Net reward to risk {p.rr:.2f}, needs to win {p.breakeven:.0%} of the time to break even." if not vetoes else "Against. " + "; ".join(b[0].upper() + b[1:] for _, b in vetoes[:3]) + "."), now, m.sym, "pass" if not vetoes else "veto", p.id)
        s.say("CHIEF", f"{decision}. " + (f"Paper order for ${notional:,.0f}, risking ${notional * p.risk_bps / 1e4:,.2f}." if decision == "BUY" else why), now, m.sym, decision.lower(), p.id)

    def _sell(s, pf, pos, qty, reason, action, ref, now):
        if s.broker.sell(pf, pos, qty, reason, now, ref):
            s.dirty.add(pf.id)
            if pf.id in ALL or len(s.strats) < 12:
                s.say("CHIEF", f"{action} {pos.symbol[:-4]} ({pf.name}): {reason}.", now, pos.symbol, action.lower(), pos.proposal)

    # ---------------------------------------------------------------- fills
    def _fill(s, o, f, now):
        pf = o["pf"]; s.dirty.add(pf.id)
        if s.risk and pf is s.shared.pf: s.shared.on_fill(o, f, now)
        if o["side"] == "buy":
            p = o["prop"]
            if f is None:
                s.say("CHIEF", f"{p.symbol[:-4]} order expired unfilled: the price moved past the limit.", now, p.symbol, "missed", p.id); return
            pos = Position(id=uid(), symbol=p.symbol, strategy=pf.id, proposal=p.id, qty=f["qty"], qty0=f["qty"], entry=f["px"], entry_ts=now, stop=p.stop, stop0=p.stop,
                           targets=[list(t) for t in p.targets], trail=p.trail, trail_after=p.trail_after, hold_ms=p.hold_ms, fees=f["fee"], gross=0.0, exit_val=0.0, exit_qty=0.0,
                           hi=f["px"], lo=f["px"], votes=p.votes, evidence=p.evidence, invalid=p.invalid, closing=None)
            pos.risk_usd = pos.qty * (pos.entry - pos.stop) + 2 * f["fee"]
            pf.cash -= f["qty"] * f["px"] + f["fee"]; pf.pos[p.symbol] = pos
            if pf.id != "XM": s.recent_entries.append((now, p.symbol))
            s.trade_times.append(now)
        else:
            pos = o["pos"]
            pos.qty -= f["qty"]; pos.exit_qty += f["qty"]; pos.exit_val += f["qty"] * f["px"]
            pos.gross += f["qty"] * (f["px"] - pos.entry); pos.fees += f["fee"]
            pf.cash += f["qty"] * f["px"] - f["fee"]
            if not f["partial"]: pos.closing = None
        pf.fees += f["fee"]; s.counts["fills"] += 1
        s.db.put("fills", run=s.run, ts=now, portfolio=pf.id, symbol=pos.symbol, side=o["side"], qty=f["qty"], price=f["px"], fee=f["fee"], slip_bps=f["slip"], latency_ms=now - o["ts"],
                 reason=o.get("reason", "entry"), trade=pos.id, partial=int(f["partial"]))
        if o["side"] == "buy":
            t = f"Paper position opened: {pos.symbol[:-4]} {pos.qty:.6g} at {px(pos.entry)} ({pf.name})" + (", partly filled" if f["partial"] else "") + "."
            s.say("CHIEF", t, now, pos.symbol, "fill", pos.proposal); s.notify("trade", t)
            return
        if f["partial"]: return
        if o["reason"] == "target" and pos.targets: pos.targets.pop(0)
        if pos.qty > pos.qty0 * 1e-6 and pos.qty * f["px"] > 1: return
        pf.pos.pop(pos.symbol)
        net = pos.gross - pos.fees
        d = pos.entry - pos.stop0
        r = net / pos.risk_usd if pos.risk_usd > 0 else 0
        pf.net += net; pf.gross += pos.gross; pf.sum_r += r; pf.n_r += 1
        if net > 0: pf.wins += 1; pf.gross_win += net
        else: pf.losses += 1; pf.gross_loss -= net
        rv = review(pos, o["reason"], net, r, (pos.hi - pos.entry) / d if d > 0 else 0, (pos.lo - pos.entry) / d if d > 0 else 0)
        s.db.put("trades", id=pos.id, run=s.run, portfolio=pf.id, symbol=pos.symbol, entry_ts=pos.entry_ts, exit_ts=now, qty=pos.qty0, entry=pos.entry, exit=pos.exit_val / pos.exit_qty,
                 gross=pos.gross, fees=pos.fees, net=net, r=r, reason=o["reason"], mfe_r=rv["mfe_r"], mae_r=rv["mae_r"], data=dict(votes=pos.votes, evidence=pos.evidence), review=rv)
        s.trade_times.append(now)
        t = f"Closed {pos.symbol[:-4]} ({pf.name}): {net:+.2f} USDT net, {r:+.2f}R, {pos.fees:.2f} in fees. {rv['why']}"
        s.say("CHIEF", t, now, pos.symbol, "win" if net > 0 else "loss", pos.proposal); s.notify("trade", t)

    # ---------------------------------------------------------------- views
    def leaderboard(s):
        r = [p.stats() for p in s.pf.values()] + [b.stats() for b in s.bench]
        return sorted(r, key=lambda x: -x["net"])

    def totals(s):
        p = [x.stats() for x in s.pf.values() if x.id not in ("Z", "S") and x.id[0] != "X"]
        n = sum(x["trades"] for x in p); w = sum(x["wins"] for x in p)
        gl = sum(s.pf[x["id"]].gross_loss for x in p); gw = sum(s.pf[x["id"]].gross_win for x in p)
        return dict(balance=sum(x["equity"] for x in p), start=sum(s.pf[x["id"]].start for x in p), net=sum(x["net"] for x in p), realised=sum(x["realised"] for x in p),
                    gross=sum(x["gross"] for x in p), fees=sum(x["fees"] for x in p), trades=n, wins=w, losses=n - w, win_rate=w / n if n else None,
                    profit_factor=gw / gl if gl else None, max_dd=max((x["max_dd"] for x in p), default=0), open=sum(x["open"] for x in p))

    def positions(s):
        out = []
        for pf in s.pf.values():
            for p in pf.pos.values():
                m = s.markets.get(p.symbol); b = (m and (m.bid or m.last)) or p.entry
                out.append(dict(portfolio=pf.id, name=pf.name, symbol=p.symbol, qty=p.qty, entry=p.entry, price=b, stop=p.stop, target=p.targets[0][0] if p.targets else None,
                                since=p.entry_ts, net=p.gross + p.qty * (b - p.entry) - p.fees - p.qty * b * s.cfg.taker_fee_bps / 1e4, closing=p.closing))
        for b in s.bench:
            for y, (e, t) in b.pos.items():
                l = s.markets[y].last if y in s.markets and s.markets[y].last else e
                k = b.held[y]["qty"] if hasattr(b, "held") else b.qty if hasattr(b, "halt") else 500 / e
                if hasattr(b, "held"): l = b.held[y]["last"]
                out.append(dict(portfolio=b.id, name=b.name, symbol=y, qty=k, entry=e, price=l, stop=None, target=None, since=t, net=k * (l - e), closing=None))
        return out
