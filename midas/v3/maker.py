"""Would resting (maker) orders have done better? Follows a pretend resting buy for each approved idea. It never affects any account.

Pessimistic on purpose: we join the BACK of the queue shown at the best bid, cancellations ahead of us are ignored, and a touch is not a fill.
We fill only after sellers have traded through everyone ahead, or the price trades below our level."""

SCHEMA = "create table if not exists maker(id text primary key, ts real, symbol text, limit_px real, ask real, queue real, qty real, filled real, fill_ts real, after_5m_bps real, after_60m_bps real, taker_60m_bps real)"


class MakerStudy:
    def __init__(s, db, wait=60_000): s.db, s.wait, s.live = db, wait, {}; db.run(SCHEMA)

    def add(s, i, m, notional, now):
        if not m.real_book or not m.bids or not m.asks: return
        px, q = m.bids[0]; s.live.setdefault(m.sym, []).append(dict(id=i, ts=now, px=px, ask=m.asks[0][0], queue=q, left=q, qty=notional / px, filled=0.0, fill_ts=None, b5=None))

    def on_trade(s, sym, p, q, buy, now):
        for o in s.live.get(sym, ()):
            if now - o["ts"] > s.wait or o["filled"] >= o["qty"]: continue
            if p < o["px"]: o["filled"] = o["qty"]
            elif p == o["px"] and not buy:
                o["left"] -= q
                if o["left"] < 0: o["filled"] = min(o["qty"], -o["left"])
            if o["filled"] and not o["fill_ts"]: o["fill_ts"] = now

    def tick(s, markets, now):
        for y in list(s.live):
            m = markets.get(y); keep = []
            for o in s.live[y]:
                a = now - o["ts"]
                if m and m.bid and a >= 300_000 and o["b5"] is None: o["b5"] = m.bid
                if a < 3_600_000: keep.append(o); continue
                if a > 3_900_000 or not m or not m.bid: continue            # market no longer followed: no outcome is recorded rather than a guess
                f = lambda b, e: (b / e - 1) * 1e4 if b else None
                s.db.put("maker", True, id=o["id"], ts=o["ts"], symbol=y, limit_px=o["px"], ask=o["ask"], queue=o["queue"], qty=o["qty"], filled=o["filled"], fill_ts=o["fill_ts"], after_5m_bps=f(o["b5"], o["px"]), after_60m_bps=f(m.bid, o["px"]), taker_60m_bps=f(m.bid, o["ask"]))
            if keep: s.live[y] = keep
            else: del s.live[y]

    def summary(s, db):
        r = db.all("select filled>=qty*0.999 done, count(*) n, avg(after_60m_bps) after_60m, avg(taker_60m_bps) taker_60m from maker group by 1")
        a = next((x for x in r if x["done"]), None); b = next((x for x in r if not x["done"]), None); n = sum(x["n"] for x in r)
        return dict(n=n, following=sum(map(len, s.live.values())), fill_rate=a["n"] / n if a else 0 if n else None, filled=a, unfilled=b)
