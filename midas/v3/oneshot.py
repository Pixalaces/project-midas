"""One paper trade of a fixed size on the next mean reversion idea, on its own account. Then it stops for good.

It keeps the strategy's own stop, target and time limit, and the Skeptic's checks. Only the size differs, which is why it is kept apart:
it shares no money, limits or statistics with any other account."""
import copy

from ..agents import tokenised
from ..broker import Portfolio

ID = "XM"           # X accounts are left out of the desk's totals and agent statistics


class OneShot:
    source = "D"    # mean reversion

    def __init__(s, e, db):
        s.e, s.size, s.skipped = e, e.cfg.one_shot, {}
        s.pf = Portfolio(ID, f"One-off {s.size:,.0f} mean reversion", e.cfg.start_cash); d = db.get("pf:" + ID)
        if d: s.pf.restore(d)
        e.pf[ID] = s.pf

    def status(s):
        if s.pf.pos: return "trade open"
        if s.pf.wins + s.pf.losses: return "finished"
        return "order sent" if s.e.broker.n_pending(s.pf) else "waiting"

    def offer(s, st, p, m, votes, now):
        if st.pid != s.source or s.status() != "waiting": return
        e = s.e; q = copy.copy(p); q.id = ID + p.id
        t, v = e.skeptic.review(q, s.pf, st, m, s.size, now, e.news, e.sentiment); codes = [c for c, _ in v]
        if tokenised(m.sym): codes.append("TOKENISED_SHARE")
        got, avg = m.walk("buy", notional=s.size, haircut=e.cfg.book_haircut, limit=q.entry * (1 + e.cfg.max_entry_slip_bps / 1e4))
        if not got or got * avg < .995 * s.size: codes.append("TOO_SMALL_FOR_SIZE")       # wait for a coin that can take the whole order
        if not codes and e.chief.decide(q, votes, v)[0] != "BUY": codes = ["CHIEF_SKIP"]
        for c in codes: s.skipped[c] = s.skipped.get(c, 0) + 1
        if codes: return
        e.broker.buy(s.pf, q, s.size, t, now); s.pf.entries.append(now)
        e.say("CHIEF", f"One-off trade: paper order for ${s.size:,.0f} of {m.sym[:-4]}, risking about ${s.size * q.risk_bps / 1e4:,.2f}.", now, m.sym, "buy", q.id)

    def view(s):
        x = next(iter(s.pf.pos.values()), None)
        return s.pf.stats() | dict(status=s.status(), size=s.size, symbol=x and x.symbol, entry=x and x.entry, stop=x and x.stop, target=x and x.targets and x.targets[0][0], cost=x and x.qty * x.entry, skipped=sorted(s.skipped.items(), key=lambda y: -y[1])[:6])
