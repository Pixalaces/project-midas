"""Everything the V3 page shows. Slow parts are calculated off the event loop and kept for ten minutes."""
import asyncio
import json
import os
import time
from pathlib import Path

from ..report import uptime
from . import fading
from .forensic import audit

RESEARCH = json.loads((Path(__file__).parent / "research_results.json").read_text())
TARGET_DAYS = 90
_memo = {}


def leans(db, t0):
    """Average result of ideas when each agent leaned for, against, or had no view. Rejected ideas use their followed result."""
    r = db.all("select a.agent, a.stance, count(*) n, avg(p.shadow_r) r from proposals p join assessments a on a.proposal=p.id where p.ts>=? and a.ts>=? and p.shadow_r is not null and p.strategy!='Z' and p.strategy not like 'X%' and a.agent!='SKEPTIC' group by 1,2", (t0, t0))
    out = {}
    for x in r: out.setdefault(x["agent"], {})[x["stance"]] = dict(n=x["n"], avg_r=x["r"])
    return out


def slow(e, a):
    db = e.db; now = time.time() * 1000; t0 = db.get("v3_start") or now
    up, gaps = uptime([x["ts"] for x in db.all("select ts from heartbeats where ts>=? order by ts", (t0,))])
    d = dict(run=dict(start=t0, days=up / 8.64e7, target=TARGET_DAYS, gaps=len(gaps), gap_minutes=sum(g for _, g in gaps) / 6e4), leans=leans(db, max(t0, now - 7 * 8.64e7)), maker=e.shared.maker.summary(db), backup=db.get("v3_backup"), fading=fading.check(db), paused=db.get("v3_paused"), futures_start=db.get("v3_futures_start"), risk_events=e.risk.con.execute("select outcome,count(*) from events group by 1").fetchall())
    f = db.get("v3_forensic"); b = d["backup"] or {}
    if not f and b.get("path"):
        p = os.path.join(os.path.dirname(os.path.abspath(db.path)), b["path"]); end = db.get("test_done")
        f = dict(sha256=b["sha256"]) | {k: dict(zip(("figures", "failed"), audit(p, until=u))) for k, u in (("first test", end), ("whole original record", 9e15)) if u}; db.set("v3_forensic", f)
    d["forensic"] = f
    return d


async def build(e, a):
    m = _memo.get(id(e))
    if not m or time.time() - m[0] > 600: m = _memo[id(e)] = (time.time(), asyncio.ensure_future(asyncio.to_thread(slow, e, a)))
    try: d = await asyncio.shield(m[1])
    except Exception: _memo.pop(id(e), None); raise
    pf, sh = e.shared.pf, e.shared; liq, stuck = sh.liquidation(); L = e.risk.limits
    ret = {k: list(e.markets[k].returns().values()) for k in pf.pos if k in e.markets}; ok = len(ret) == len(pf.pos)
    return dict(on=True, **d, shared=pf.stats() | dict(liquidation=liq, unsold=stuck, refused=sorted(sh.refused.items(), key=lambda x: -x[1])[:10], taken=sh.taken, unreconciled=sh.unreconciled), risk=e.risk.report(pf.eq, ret if ok and ret else None),
                limits=dict(gross=L.gross, asset=L.asset, strategy=L.strategy, positions=L.positions, correlated=L.correlated, daily=L.daily_loss, drawdown=L.drawdown), trend=e.trend.view(e.markets) if e.trend else None,
                variants=[e.pf[k].stats() for k in ("F", "XN", "XS", "XB") if k in e.pf], control=e.pf["Z"].stats() if "Z" in e.pf else None, futures=e.futures.view(e.db) if getattr(e, "futures", None) else None, oneshot=e.oneshot.view() if e.oneshot else None, gated=e.gated.view() if getattr(e, "gated", None) else None, news_live=len(e.news.live()) if hasattr(e.news, "live") else None, research=RESEARCH)
