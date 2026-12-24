"""One realistic client-style account that all strategies compete for, plus the fuller record of every idea."""
import copy
import time

from ..agents import tokenised
from ..broker import Portfolio
from ..market import correlation
from .maker import MakerStudy
from .risk import RiskManager


class Shared:
    def __init__(s, e, db):
        s.e = e; s.pf = Portfolio("S", "Shared account", e.cfg.start_cash); d = db.get("pf:S")
        if d: s.pf.restore(d)
        e.pf["S"] = s.pf
        path = ":memory:" if db.path == ":memory:" else db.path + ".risk"
        s.risk = RiskManager(path, corr=lambda a, b: correlation(e.markets[a].returns(), e.markets[b].returns()) if a in e.markets and b in e.markets else None)
        s.risk.recover()                    # simulated orders in flight do not survive a restart
        held = {p.proposal for p in s.pf.pos.values()}
        for i in set(s.risk.exposure()) - held: s.risk.event("reconcile:" + i, i, "close")
        was = db.get("v3_paused") or []
        if (was[-1][1] if was else "") != e.cfg.v3_paused: db.set("v3_paused", was + [[time.time() * 1000, e.cfg.v3_paused]])       # dated, so results before and after are never mixed up
        s.unreconciled = [i for i in held if i not in s.risk.exposure()]
        s.refused, s.taken = (db.get("v3_counts") or ({}, {})); s.k = 0; s.maker = MakerStudy(db); db.run("create index if not exists i_as on assessments(proposal)")

    def offer(s, st, p, m, votes, now, approved=False):
        """Every idea is judged afresh for the shared account, whatever the strategy's own account did. First come, first served."""
        e, pf = s.e, s.pf
        q = copy.copy(p); q.id = "S" + p.id; n = e.skeptic.size(pf, q)
        if st.pid in e.cfg.v3_paused.split(","):
            s.refused["STRATEGY_PAUSED"] = s.refused.get("STRATEGY_PAUSED", 0) + 1
            if approved and n: s.maker.add(q.id, m, n, now)
            return
        got = False; t, v = e.skeptic.review(q, pf, st, m, n, now, e.news, e.sentiment); codes = [c for c, _ in v]
        if not v and s.e.chief.decide(q, votes, v)[0] != "BUY": codes = ["CHIEF_SKIP"]
        elif not v:
            ok, codes = s.risk.reserve(q.id, st.pid, p.symbol, n, pf.eq, now, m.book_ts, pf.eq - pf.day_start, pf.peak)
            got = ok
            if ok: e.broker.buy(pf, q, n, t, now); pf.entries.append(now); s.taken[st.pid] = s.taken.get(st.pid, 0) + 1
        for c in codes: s.refused[c] = s.refused.get(c, 0) + 1
        if (approved or got) and n: s.maker.add(q.id, m, n, now)

    def minute(s, now):
        """Release room held for orders that were cancelled without a message, for example by a loss limit or the emergency stop."""
        b = s.e.broker.pending.values(); s.risk.recover({o["prop"].id for l in b for o in l if o["pf"] is s.pf and o["side"] == "buy"})
        s.maker.tick(s.e.markets, now); s.e.db.set("v3_counts", [s.refused, s.taken])

    def on_fill(s, o, f, now):
        if o["side"] == "buy":
            i = o["prop"].id
            if f: s.risk.event(f"{i}:fill", i, "fill", f["qty"] * f["px"], now)
            s.risk.event(f"{i}:done", i, "done", 0, now)
        elif f:
            p = o["pos"]; s.k += 1; sold = (p.exit_qty + f["qty"]) * p.entry
            s.risk.event(f"{p.proposal}:sell:{sold:.8f}", p.proposal, "close" if not f["partial"] and p.qty - f["qty"] <= p.qty0 * 1e-6 else "sell", sold, now)

    def liquidation(s, pf=None):
        """What the account would fetch if sold now into the visible book, exit fees included. Never higher than the marked value."""
        pf = pf or s.pf; v = pf.cash; short = 0.0
        for p in pf.pos.values():
            m = s.e.markets.get(p.symbol); q, px = m.walk("sell", qty=p.qty, haircut=s.e.cfg.book_haircut) if m else (0, None)
            v += q * (px or 0) * (1 - s.e.cfg.taker_fee_bps / 1e4); short += (p.qty - q) * p.entry
        return v, short

    def snapshot(s, m, pf, p, now):
        x = m.tf; one = x["1m"]; d = lambda t: (m.last - x[t].ema[21]) / x[t].atr if x[t].atr and x[t].ema[21] else None
        h1, h4 = x["1h"], x["4h"]; up = lambda t: None if not t.ready(50) else t.ema[21] > t.ema[50]
        reg = {(True, True): "up", (False, False): "down"}.get((up(h1), up(h4)), "mixed") if up(h1) is not None and up(h4) is not None else "unknown"
        return dict(spread_bps=m.spread_bps, ret_1m=one.ret(1), ret_5m=one.ret(5), ret_15m=one.ret(15), ret_60m=one.ret(60), vol_ratio_1m=one.vol_ratio(60), vol_ratio_5m=x["5m"].vol_ratio(20), imbalance=m.imb_ema if m.real_book else None,
                    depth_usd=m.depth_usd if m.real_book else None, regime=reg, atr_5m=x["5m"].atr, atr_1h=h1.atr, ema_dist={t: d(t) for t in ("5m", "15m", "1h")}, rsi={t: x[t].rsi for t in ("1m", "5m", "15m", "1h")},
                    exposure=pf.exposure() / pf.eq, open=len(pf.pos), book_age_ms=now - m.book_ts, trade_age_ms=now - m.trade_ts, tokenised=tokenised(m.sym), news_sources_live=len(s.e.news.live()) if hasattr(s.e.news, "live") else None, version="v3.0")


def attach(e, db):
    e.shared = Shared(e, db); e.risk = e.shared.risk
