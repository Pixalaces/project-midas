"""Simulated execution. Orders arrive late, walk the real visible book, pay fees, fill partially or not at all.

There is deliberately no exchange client, API key or signing code anywhere in this module or package."""
import uuid


def uid():
    return uuid.uuid4().hex[:12]


class Position:
    FIELDS = ("id", "symbol", "strategy", "proposal", "qty", "qty0", "entry", "entry_ts", "stop", "stop0", "targets",
              "trail", "trail_after", "hold_ms", "fees", "gross", "exit_val", "exit_qty", "hi", "lo", "risk_usd", "votes", "evidence", "invalid", "closing")

    def __init__(s, **k):
        for f in s.FIELDS: setattr(s, f, k.get(f))

    def raise_stop(s, p):
        """The only way a stop moves. It can never be widened."""
        if p > s.stop:
            s.stop = p
            return True
        return False

    def dump(s): return {f: getattr(s, f) for f in s.FIELDS}


class Portfolio:
    def __init__(s, pid, name, cash):
        s.id, s.name = pid, name
        s.start = s.cash = s.peak = s.day_start = cash
        s.day = None
        s.pos = {}
        s.paused = False            # set from the configuration at start, never restored from disk
        s.halt = None               # None | 'daily' | 'drawdown'
        s.max_dd = 0.0
        s.eq = cash
        s.wins = s.losses = 0
        s.gross_win = s.gross_loss = s.fees = s.net = s.gross = 0.0
        s.sum_r = 0.0; s.n_r = 0
        s.entries = []              # recent entry timestamps

    def mark(s, markets):
        v = s.cash
        for p in s.pos.values():
            m = markets.get(p.symbol)
            v += p.qty * ((m.bid or m.last) if m and (m.bid or m.last) else p.entry)
        s.eq = v
        s.peak = max(s.peak, v)
        s.max_dd = max(s.max_dd, 1 - v / s.peak)
        return v

    def exposure(s): return sum(p.qty * p.entry for p in s.pos.values())

    def dump(s):
        d = {k: v for k, v in s.__dict__.items() if k not in ("pos", "paused")}
        d["pos"] = [p.dump() for p in s.pos.values()]
        return d

    def restore(s, d):
        pos = d.pop("pos")
        s.__dict__.update(d)
        s.pos = {p["symbol"]: Position(**p) for p in pos}
        for p in s.pos.values(): p.closing = None

    def stats(s):
        n = s.wins + s.losses
        return dict(id=s.id, name=s.name, equity=s.eq, cash=s.cash, net=s.eq - s.start, realised=s.net, gross=s.gross, fees=s.fees,
                    trades=n, wins=s.wins, losses=s.losses, win_rate=s.wins / n if n else None,
                    profit_factor=s.gross_win / s.gross_loss if s.gross_loss else None,
                    expectancy=s.net / n if n else None, avg_r=s.sum_r / s.n_r if s.n_r else None,
                    max_dd=s.max_dd, open=len(s.pos), halt=s.halt, paused=s.paused)


class Broker:
    """Matches pending simulated orders against incoming books."""

    def __init__(s, cfg, skeptic, on_fill):
        s.cfg, s.skeptic, s.on_fill = cfg, skeptic, on_fill
        s.pending = {}              # symbol -> [order]
        s.missed = 0

    def has(s, pf, sym):
        return any(o["pf"] is pf and o["side"] == "buy" for o in s.pending.get(sym, ()))

    def pending_notional(s, pf):
        return sum(o["notional"] for l in s.pending.values() for o in l if o["pf"] is pf and o["side"] == "buy")

    def n_pending(s, pf):
        return sum(1 for l in s.pending.values() for o in l if o["pf"] is pf and o["side"] == "buy")

    def buy(s, pf, prop, notional, ticket, now):
        """Entries are impossible without a one-time ticket issued by the Skeptic for exactly this order."""
        if not s.skeptic.redeem(ticket, prop, pf.id, notional):
            raise PermissionError("entry rejected: no valid Skeptic ticket")
        s.pending.setdefault(prop.symbol, []).append(dict(
            pf=pf, side="buy", prop=prop, notional=notional, ts=now, due=now + s.cfg.latency_ms,
            limit=prop.entry * (1 + s.cfg.max_entry_slip_bps / 1e4), ref=prop.entry))

    def sell(s, pf, pos, qty, reason, now, ref):
        """Exits never need permission. One working exit per position at a time."""
        if pos.closing: return False
        pos.closing = reason
        s.pending.setdefault(pos.symbol, []).append(dict(
            pf=pf, side="sell", pos=pos, qty=min(qty, pos.qty), reason=reason, ts=now, due=now + s.cfg.latency_ms, ref=ref))
        return True

    def cancel_entries(s):
        for k in s.pending: s.pending[k] = [o for o in s.pending[k] if o["side"] == "sell"]

    def on_book(s, m, now):
        l = s.pending.get(m.sym)
        if not l: return
        keep = []
        fee = s.cfg.taker_fee_bps / 1e4
        for o in l:
            if now < o["due"]:
                keep.append(o); continue
            if o["side"] == "buy":
                if now - o["due"] > s.cfg.entry_timeout_ms:
                    s.missed += 1; s.on_fill(o, None, now); continue
                budget = min(o["notional"], o["pf"].cash / (1 + fee))
                q, px = m.walk("buy", notional=budget, haircut=s.cfg.book_haircut, limit=o["limit"])
                if not q or q * px < s.cfg.min_notional:
                    s.missed += 1; s.on_fill(o, None, now); continue
                s.on_fill(o, dict(qty=q, px=px, fee=q * px * fee, slip=(px / o["ref"] - 1) * 1e4, partial=q * px < budget * 0.995), now)
            else:
                q, px = m.walk("sell", qty=o["qty"], haircut=s.cfg.book_haircut)
                if not q:
                    keep.append(o); continue
                left = o["qty"] - q
                partial = left > o["qty"] * 1e-6
                s.on_fill(o, dict(qty=q if partial else o["qty"], px=px, fee=q * px * fee, slip=(1 - px / o["ref"]) * 1e4, partial=partial), now)
                if partial:
                    o["qty"] = left; keep.append(o)
        s.pending[m.sym] = keep
