"""Central risk manager for the shared account. Independent of every agent: agents can ask, never change a limit.

Room is reserved in one database transaction BEFORE an order exists, so two orders can never both use the same room.
Every order update carries an event id; replaying it does nothing. State is rebuilt from disk after a restart."""
import dataclasses as dc
import math
import sqlite3
import threading


@dc.dataclass(frozen=True)          # frozen: no code can alter a limit at run time
class Limits:
    gross: float = 1.00             # never above equity, so never leveraged
    asset: float = 0.25
    strategy: float = 0.50
    positions: int = 4
    correlated: int = 2
    corr: float = 0.85
    daily_loss: float = 0.03
    drawdown: float = 0.10
    max_age_ms: float = 3000.0
    future_ms: float = 1000.0


LIVE = ("reserved", "partial", "open")


class RiskManager:
    def __init__(s, path=":memory:", limits=Limits(), corr=lambda a, b: None):
        s.limits, s.corr = limits, corr
        s.lock = threading.RLock()
        s.con = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        s.con.executescript("""create table if not exists orders(id text primary key, strategy text, symbol text, reserved real, filled real default 0, closed real default 0, status text, ts real);
          create table if not exists events(id text primary key, order_id text, kind text, amount real, ts real, outcome text);""")

    def _rows(s): return s.con.execute(f"select id,strategy,symbol,reserved,filled,closed,status from orders where status in {LIVE}").fetchall()

    def exposure(s):
        """Money at work or promised: unfilled reservation plus filled minus sold."""
        out = {}
        for i, st, sy, res, fi, cl, status in s._rows():
            v = (max(res, fi) if status in ("reserved", "partial") else fi) - cl
            if v > 1e-9: out[i] = (st, sy, v)
        return out

    def reserve(s, oid, strategy, symbol, amount, equity, now, book_ts, day_pnl=0.0, peak=None):
        """Returns (approved, reasons). The same order id always gets the same answer and is never counted twice."""
        with s.lock:
            s.con.execute("begin immediate")
            try:
                r = s.con.execute("select status from orders where id=?", (oid,)).fetchone()
                if r: s.con.execute("commit"); return r[0] in LIVE, ["DUPLICATE_ORDER"]
                L, why = s.limits, []
                ok = lambda x: isinstance(x, (int, float)) and math.isfinite(x)
                if not (ok(amount) and ok(equity) and amount > 0 and equity > 0): why.append("BAD_NUMBERS")
                elif not (ok(book_ts) and ok(now)): why.append("MISSING_DATA")
                else:
                    if now - book_ts > L.max_age_ms: why.append("STALE_BOOK")
                    if book_ts - now > L.future_ms: why.append("BAD_TIMESTAMP")
                    e = s.exposure().values()
                    if sum(v for _, _, v in e) + amount > L.gross * equity + 1e-6: why.append("GROSS_LIMIT")
                    if sum(v for _, y, v in e if y == symbol) + amount > L.asset * equity + 1e-6: why.append("ASSET_LIMIT")
                    if any(y == symbol for _, y, _ in e): why.append("SAME_OPPORTUNITY")
                    if sum(v for t, _, v in e if t == strategy) + amount > L.strategy * equity + 1e-6: why.append("STRATEGY_LIMIT")
                    if len(e) >= L.positions: why.append("MAX_POSITIONS")
                    n = 0
                    for y in {y for _, y, _ in e if y != symbol}:
                        c = s.corr(symbol, y); n += c is None or c > L.corr            # unknown counts as correlated
                    if n >= L.correlated: why.append("CORRELATED")
                    if day_pnl <= -L.daily_loss * equity: why.append("DAILY_LOSS")
                    if peak and 1 - equity / peak >= L.drawdown: why.append("DRAWDOWN")
                s.con.execute("insert into orders(id,strategy,symbol,reserved,status,ts) values(?,?,?,?,?,?)", (oid, strategy, symbol, amount if ok(amount) else 0, "refused" if why else "reserved", now if ok(now) else 0))
                s.con.execute("commit"); return not why, why
            except BaseException: s.con.execute("rollback"); raise

    def event(s, eid, oid, kind, amount=0.0, now=0.0):
        """kind: fill (cumulative cost so far), done (no more fills), cancel, sell (cumulative cost sold), close. Safe to repeat or reorder."""
        with s.lock:
            s.con.execute("begin immediate")
            try:
                if s.con.execute("select 1 from events where id=?", (eid,)).fetchone(): s.con.execute("commit"); return "duplicate"
                r = s.con.execute("select reserved,filled,closed,status from orders where id=?", (oid,)).fetchone(); out = "ok"
                if not r or r[3] == "refused": out = "unknown order"
                else:
                    res, fi, cl, st = r
                    if kind == "fill":
                        if amount > res * 1.002 + 1e-6: out = "overfill"           # booked, because it happened, but reported as a violation
                        fi = max(fi, amount)                                       # cumulative, so an older message cannot reduce it
                        st = "partial" if st == "reserved" else "open" if st == "cancelled" else st
                    elif kind in ("done", "cancel"): st = ("open" if fi > 0 else "cancelled") if st in ("reserved", "partial") else st
                    elif kind == "sell": cl = max(cl, min(amount, fi))
                    elif kind == "close": cl, st = fi, "closed"
                    if st == "open" and fi > 0 and cl >= fi - 1e-9: st = "closed"
                    s.con.execute("update orders set filled=?,closed=?,status=? where id=?", (fi, cl, st, oid))
                s.con.execute("insert into events values(?,?,?,?,?,?)", (eid, oid, kind, amount, now, out)); s.con.execute("commit"); return out
            except BaseException: s.con.execute("rollback"); raise

    def recover(s, working=()):
        """After a restart: release reservations whose order no longer exists. Filled amounts always stay counted."""
        gone = [i for i, *_, st in s._rows() if st in ("reserved", "partial") and i not in set(working)]
        for i in gone: s.event("recover:" + i, i, "cancel")
        return gone

    def report(s, equity, returns=None):
        e = s.exposure(); g = sum(v for *_, v in e.values()); by = lambda k: {x: round(sum(v[2] for v in e.values() if v[k] == x), 2) for x in {v[k] for v in e.values()}}
        d = dict(gross=g, gross_pct=g / equity, per_asset=by(1), per_strategy=by(0), concentration=sum((v / g) ** 2 for *_, v in e.values()) if g else 0.0)
        if returns: 
            n = min(map(len, (returns[y] for _, y, _ in e.values()))) if e else 0
            p = sorted(sum(v / equity * returns[y][-n + i] for _, y, v in e.values()) for i in range(n)); k = max(1, int(n * .025))
            if n >= 40: m = sum(p) / n; d.update(volatility=(sum((x - m) ** 2 for x in p) / n) ** .5, expected_shortfall_97_5=-sum(p[:k]) / k)
        return d
