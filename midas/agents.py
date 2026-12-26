"""The six officers. Every number they publish is read from live state; when a source is down they say so.

Fast path = this deterministic code. The optional LLM (intel.py) only labels headlines and writes research notes."""
import hashlib
import json
import secrets
from collections import deque

from .market import correlation
from .strategies import Proposal, _up

STABLE = {"USDC", "FDUSD", "TUSD", "DAI", "USDP", "EUR", "BUSD", "USD1", "USDE", "AEUR", "EURI", "XUSD", "BFUSD", "PAXG", "XAUT", "RLUSD", "U", "GBP", "AUD", "TRY", "BRL"}


def tradeable(sym):
    b = sym[:-4]
    return sym.endswith("USDT") and sym.isascii() and b not in STABLE and not any(b.endswith(x) and len(b) > 5 for x in ("UP", "DOWN", "BULL", "BEAR"))


# US shares and funds seen as Binance bStocks. An explicit list, because ARB and SHIB also end in B.
SHARES = set("AAPL ABNB ADBE AGPU ALAB AMAT AMC AMD AMZN ANT AOI APP ARM ASML AVGO BABA COIN COST CRCL CRWV DELL DIS GME GOOGL HOOD IBM INTC IREN JPM KO LLY MCD META MRVL MSFT MSTR MU NFLX NVDA ORCL PLTR PYPL QQQ RDDT SBUX SMCI SNDK SOXL SPCX SPY TQQQ TSLA TSM UBER UNH V WMT XOM "
             "AAOI ASTS BMNR BNC CBRS CYPH DRAM EWY FRHC INTW LITE MINIMAX MRNA MUU MVLL NBIS RKLB SNXX SOXS SQQQ USAR".split())      # second line added 26 December 2026: listed since, and missing until then


def tokenised(sym): return sym[-5:] == "BUSDT" and sym[:-5] in SHARES


def pct(x, d=2): return "n/a" if x is None else f"{x * 100:+.{d}f}%"


def px(x):
    return f"{x:,.2f}" if x >= 100 else f"{x:.4f}" if x >= 1 else f"{x:.8f}".rstrip("0")


class Scout:
    name = "SCOUT"

    def __init__(s, e):
        s.e = e
        s.hist = {}             # symbol -> deque[(ts, close, quote_vol_24h)]
        s.seen = {}
        s.rank = []
        s.live = {}             # symbol -> latest qualified finding
        s.updates = 0
        s.watch = deque()       # opportunities being followed to see what they became
        s.status = "waiting for market data"

    def on_tickers(s, now, rows):
        s.updates += len(rows)
        out = []
        for sym, c, qv in rows:
            if not tradeable(sym) or c <= 0: continue
            h = s.hist.get(sym)
            if h is None: h = s.hist[sym] = deque(maxlen=320)
            h.append((now, c, qv))
            if qv < s.e.cfg.min_quote_volume or len(h) < 30: continue
            base = qv / 1440
            i = 0
            r60 = r300 = dv = None
            for t, pc, pq in reversed(h):
                if r60 is None and now - t >= 60_000: r60 = c / pc - 1; dv = (qv - pq + base) / base
                if now - t >= 300_000: r300 = c / pc - 1; break
            if r60 is None: continue
            sc = abs(r60) * 100 + 0.6 * abs(r300 or 0) * 100 + 0.25 * max(0.0, (dv or 0) - 1)
            out.append((sc, sym, c, r60, r300, dv, qv))
        out.sort(reverse=True)
        s.rank = [dict(symbol=o[1], score=round(o[0], 2), price=o[2], ret_1m=o[3], ret_5m=o[4], vol_ratio=o[5], qv24=o[6]) for o in out[:25]]
        s.status = f"scanning {len(s.hist)} markets"
        for r in s.rank[:3]:
            if r["score"] >= 2.5: s.flag(now, r["symbol"], "mover", r["score"], r["price"],
                                        f"{r['symbol'][:-4]} {pct(r['ret_1m'])} in 1m, {pct(r['ret_5m'])} in 5m; volume about {r['vol_ratio']:.1f}x its 24h average rate.", r)

    def scan(s, m, now, closed):
        """Precise checks on markets with full trade and book streams."""
        p = m.last
        if "1m" in closed:
            x = m.tf["1m"]
            v, r = x.vol_ratio(60), x.ret(1)
            if v and x.ready() and v >= 4 and abs(r) * p > 0.8 * x.atr:
                s.flag(now, m.sym, "volume", v, p, f"{m.sym[:-4]} 1m volume {v:.1f}x its 60-minute average, price {pct(r)}.", dict(vol_ratio=v, ret_1m=r))
            y = m.tf["5m"]
            sw = y.swing(48, 0) if y.ready() else None
            if sw and p > sw[0]: s.flag(now, m.sym, "breakout", 3, p, f"{m.sym[:-4]} trading above its 4h high {px(sw[0])}.", dict(level=sw[0]))
            if sw and p < sw[1]: s.flag(now, m.sym, "breakdown", 3, p, f"{m.sym[:-4]} trading below its 4h low {px(sw[1])}.", dict(level=sw[1]))
        if m.big and now - m.big[-1][0] < 1500:
            t, q, b = m.big[-1]
            if q > 250_000: s.flag(now, m.sym, "large_trade", 2, p, f"{m.sym[:-4]} single {'buy' if b else 'sell'} of ${q:,.0f}.", dict(usd=q, buy=b))
        if m.real_book and m.depth_ema and m.depth_usd < 0.25 * m.depth_ema:
            s.flag(now, m.sym, "liquidity", 2, p, f"{m.sym[:-4]} near-touch bids fell to {m.depth_usd / m.depth_ema:.0%} of normal.", dict(depth_usd=m.depth_usd))

    def flag(s, now, sym, kind, score, price, text, data):
        s.live[sym] = (now, kind, score, text)
        if now - s.seen.get((sym, kind), -1e18) < 600_000: return
        s.seen[(sym, kind)] = now
        oid = secrets.token_hex(6)
        s.e.db.put("opportunities", id=oid, run=s.e.run, ts=now, symbol=sym, kind=kind, score=score, price=price, data=data, traded=0, missed=0)
        s.e.counts["opportunities"] += 1
        s.watch.append([oid, now, sym, price, price, price])
        s.e.say(s.name, text, now, sym, kind="find", data=data)

    def price(s, sym):
        m = s.e.markets.get(sym)
        if m and m.last: return m.last
        h = s.hist.get(sym)
        return h[-1][1] if h else None

    def follow(s, now):
        """One hour later, record what each opportunity did and whether the desk missed it."""
        for w in s.watch:
            p = s.price(w[2])
            if p: w[4] = max(w[4], p); w[5] = min(w[5], p)
        while s.watch and now - s.watch[0][1] >= 3_600_000:
            oid, ts, sym, p0, hi, lo = s.watch.popleft()
            traded = any(t0 >= ts and sy == sym for t0, sy in s.e.recent_entries)
            up = hi / p0 - 1
            missed = int(up >= 0.02 and not traded)
            s.e.db.run("update opportunities set max_up=?,max_down=?,traded=?,missed=? where id=?", (up, lo / p0 - 1, int(traded), missed, oid))
            if missed:
                s.e.counts["missed"] += 1
                s.e.say(s.name, f"Missed: {sym[:-4]} rose as much as {pct(up)} in the hour after it was flagged. No strategy bought it.", now, sym, kind="miss")

    def vote(s, m):
        x = m.tf["1m"]
        v = x.vol_ratio(20)
        if v is None: return None, "not enough bars"
        r = x.ret(3) or 0
        z = r * m.last / x.atr if x.atr else 0
        sc = max(-1.0, min(1.0, z / 3 * min(1.5, v / 2)))
        return sc, f"1m volume {v:.1f}x, 3m move {pct(r)}"


class Charts:
    name = "CHARTS"

    def __init__(s, e):
        s.e = e
        s.status = "waiting for bars"

    def vote(s, m):
        n = t = 0
        for tf in ("1m", "5m", "15m", "1h"):
            x = m.tf[tf]
            if not x.ready(50): continue
            n += 3
            t += (1 if x.ema[9] > x.ema[21] else -1) + (1 if x.prev_close > x.ema[50] else -1) + (1 if x.hist > 0 else -1)
        if n < 9: return None, "not enough history"
        return t / n, f"{(t + n) // 2} of {n} trend readings bullish across 1m-1h"

    def propose(s, st, m, now, ctx):
        """Turn a strategy signal into a full proposal with costs counted before anyone votes on it."""
        if not m.bids or not m.asks: return None
        sig = st.signal(m, ctx)
        if not sig: return None
        stop, targets, hold, trail, trail_r, invalid, ev = sig
        entry = m.ask
        if stop <= 0 or stop >= entry: return None
        stop = s._avoid_crowd(m, stop)
        reward = sum((t / entry - 1) * f for t, f in targets) * 1e4
        cost = 2 * s.e.cfg.taker_fee_bps + m.spread_bps
        return Proposal(id=secrets.token_hex(6), ts=now, strategy=st.pid, name=st.name, symbol=m.sym, entry=entry, stop=stop, targets=targets,
                        hold_ms=hold, trail=trail, trail_after=trail_r, invalid=invalid, evidence=ev, gross_bps=reward, cost_bps=cost,
                        net_bps=reward - cost, risk_bps=(1 - stop / entry) * 1e4 + cost)

    def _avoid_crowd(s, m, stop):
        """Stops parked exactly at an obvious low get swept with everyone else's, so sit slightly beyond it."""
        y = m.tf["5m"]
        sw = y.swing(12, 0)
        if sw and y.atr and abs(stop - sw[1]) < 0.15 * y.atr:
            return sw[1] - 0.25 * y.atr
        return stop


class Skeptic:
    """Independent risk officer. Issues single-use tickets; the broker refuses any entry without one."""
    name = "SKEPTIC"

    def __init__(s, e):
        s.e = e
        s.cfg = e.cfg
        s.tickets = {}
        s.vetoes = {}
        s.status = "armed"

    # The ticket binds symbol, strategy, prices and size. Changing any of them voids the approval.
    @staticmethod
    def _digest(p, pf, notional):
        return hashlib.sha256(json.dumps([p.id, p.strategy, p.symbol, p.entry, p.stop, p.targets, pf, notional]).encode()).hexdigest()

    def redeem(s, ticket, p, pf, notional):
        return ticket is not None and s.tickets.pop(ticket, None) == s._digest(p, pf, notional)

    def size(s, pf, p):
        """Largest order that loses no more than risk_per_trade at the stop, costs included, within cash and position caps."""
        c = s.cfg
        by_risk = pf.eq * c.risk_per_trade / ((p.risk_bps + (c.stop_slip_bps if c.v3 and pf.id == "S" else 0)) / 1e4)
        cash = pf.cash - s.e.broker.pending_notional(pf) * (1 + c.taker_fee_bps / 1e4)
        return max(0.0, min(by_risk, pf.eq * c.max_position_pct, cash / (1 + c.taker_fee_bps / 1e4) * 0.999))

    def review(s, p, pf, st, m, notional, now, news, senti):
        c, v = s.cfg, []
        add = lambda code, why: v.append((code, why))
        if s.e.stopped: add("EMERGENCY_STOP", s.e.stopped)
        if pf.halt: add("PORTFOLIO_HALT", f"{pf.halt} loss limit reached")
        if not m.live_ready: add("DATA_GAP", "market history is being repaired after a disconnect")
        if now - m.book_ts > c.max_book_age_ms: add("STALE_BOOK", f"order book is {(now - m.book_ts) / 1000:.1f}s old")
        if now - m.trade_ts > c.max_trade_age_ms: add("STALE_TRADES", f"last trade {(now - m.trade_ts) / 1000:.0f}s ago")
        if m.spread_bps is None or m.spread_bps > c.max_spread_bps: add("WIDE_SPREAD", f"spread {m.spread_bps or 0:.1f} bps, limit {c.max_spread_bps:g}")
        q, avg = m.walk("buy", notional=notional, haircut=c.book_haircut) if notional else (0, None)
        slip = (avg / p.entry - 1) * 1e4 if avg else 0.0
        p.slip_bps = slip
        if notional < c.min_notional: add("NO_CAPITAL", "no free cash within position limits")
        elif not avg or q * avg < 0.5 * notional: add("THIN_BOOK", f"visible depth covers ${(q * (avg or 0)):,.0f} of ${notional:,.0f}")
        elif slip > c.max_slippage_bps: add("SLIPPAGE", f"expected slippage {slip:.1f} bps")
        net, risk = p.net_bps - 2 * slip, p.risk_bps + 2 * slip
        p.rr = net / risk if risk > 0 else 0
        p.breakeven = risk / (risk + net) if net > 0 else 1.0
        if net < c.min_net_reward_bps: add("COSTS_EAT_PROFIT", f"target {p.gross_bps:.0f} bps gross is {net:.0f} bps after {p.cost_bps + 2 * slip:.0f} bps of costs")
        elif p.rr < c.min_net_rr: add("POOR_RISK_REWARD", f"net reward to risk {p.rr:.2f}, need {c.min_net_rr:g}")
        y = m.tf["5m"]
        if y.atr and y.atr / p.entry > c.max_atr_pct: add("EXCESS_VOLATILITY", f"5m ATR is {y.atr / p.entry:.1%} of price")
        if st.id == "C" and p.evidence.get("close_position", 1) < 0.6: add("FALSE_BREAKOUT", "breakout bar closed well off its high")
        if st.id in "BCF" and m.tf["1h"].ready(50) and m.tf["1h"].ema[21] < m.tf["1h"].ema[50] and p.entry < m.tf["1h"].ema[50]: add("AGAINST_TREND", "1h trend is down")
        if m.real_book and m.depth_ema and m.depth_usd < 0.35 * m.depth_ema: add("LIQUIDITY_TRAP", f"bid depth is {m.depth_usd / m.depth_ema:.0%} of normal")
        if m.real_book and m.flow and m.imb_ema < -0.5: add("BOOK_AGAINST", f"book imbalance {m.imb_ema:+.2f}")
        if st.id == "E" and not p.evidence.get("confirmed"): add("UNVERIFIED_NEWS", "single unofficial source")
        v3 = c.v3 and pf.id == "S"          # V3 rules bind the shared account only; the original accounts stay unchanged as controls
        if v3 and getattr(news, "http", None) is not None and not any(x["last"] and now - x["last"] < 900_000 for x in news.src.values()): add("NEWS_BLIND", "no news source has answered in 15 minutes, so bad news could be missed")
        bad = news.bearish(m.sym, now)
        if bad: add("NEGATIVE_NEWS", f"{bad['source']}: {bad['title'][:80]}")
        if senti.manipulation(m): add("MANIPULATION_RISK", senti.manipulation(m))
        if p.symbol in pf.pos or s.e.broker.has(pf, p.symbol): add("ALREADY_IN", "position already open")
        if len(pf.pos) + s.e.broker.n_pending(pf) >= c.max_positions: add("MAX_POSITIONS", f"{c.max_positions} positions open")
        pf.entries = [t for t in pf.entries if now - t < 3_600_000]
        if len(pf.entries) >= st.max_hour: add("OVERTRADING", f"{st.max_hour} entries in the last hour")
        if v3:
            if tokenised(m.sym): add("TOKENISED_SHARE", "tokenised shares are kept out of the crypto accounts")
            held = set(pf.pos) | {k for k, l in s.e.broker.pending.items() if any(o["pf"] is pf and o["side"] == "buy" for o in l)}
            r = m.returns(); n = 0
            for k in held - {p.symbol}:         # filled AND unfilled; an unknown correlation counts as correlated
                x = correlation(r, s.e.markets[k].returns()) if k in s.e.markets else None
                n += x is None or x > c.corr_limit
            if n >= c.max_correlated: add("CORRELATED", f"{n} open or pending positions move with it")
        elif not v and pf.pos:
            r = m.returns()
            n = sum(1 for k in pf.pos if k in s.e.markets and (correlation(r, s.e.markets[k].returns()) or 0) > c.corr_limit)
            if n >= c.max_correlated: add("CORRELATED", f"{n} open positions move with it")
        for code, _ in v if pf.id not in ("S", "XM") else (): s.vetoes[code] = s.vetoes.get(code, 0) + 1
        if v: return None, v
        t = secrets.token_hex(16)
        s.tickets.clear()               # approvals are for immediate use only
        s.tickets[t] = s._digest(p, pf.id, notional)
        return t, []


class Chief:
    name = "CHIEF"

    def __init__(s, e):
        s.e = e
        s.status = "supervising"

    def decide(s, p, votes, vetoes):
        """BUY / WAIT / SKIP / HOLD. A veto always ends it: there is no code path from vetoed to BUY."""
        codes = {c for c, _ in vetoes}
        if "ALREADY_IN" in codes: return "HOLD", "Already holding it; the existing position stands."
        if codes & {"STALE_BOOK", "STALE_TRADES", "DATA_GAP"}: return "WAIT", "Waiting for fresh data."
        if vetoes: return "SKIP", "Skeptic's veto stands."
        soft = [votes[k][0] for k in ("news", "sentiment") if votes[k][0] is not None]
        if soft and sum(soft) / len(soft) < -0.35: return "SKIP", "News and sentiment contradict the chart."
        return "BUY", "Approved."

    def manage(s, pf, pos, m, now):
        """Run on every book update. Returns (action, qty, reason, reference price) or None."""
        b = m.bid
        if b is None or pos.closing: return None
        if b > pos.hi: pos.hi = b
        if b < pos.lo: pos.lo = b
        if b <= pos.stop:
            return "EXIT", pos.qty, "stop" if pos.stop <= pos.stop0 else "trailing stop", pos.stop
        if pos.targets and b >= pos.targets[0][0]:
            t, f = pos.targets[0]
            return "SELL", pos.qty if len(pos.targets) == 1 else min(pos.qty, pos.qty0 * f), "target", t
        if now - pos.entry_ts >= pos.hold_ms: return "EXIT", pos.qty, "time limit", b
        r = pos.entry - pos.stop0
        if pos.trail and pos.hi >= pos.entry + pos.trail_after * r:
            cost = pos.entry * 2.2 * s.e.cfg.taker_fee_bps / 1e4
            pos.raise_stop(max(pos.hi - pos.trail, pos.entry + cost if pos.hi >= pos.entry + 1.5 * r + cost else 0))
        return None

    def thesis_broken(s, pos, m, closed):
        if not pos.invalid or pos.closing or "5m" not in closed: return None
        y = m.tf["5m"]
        if pos.invalid == "ema5m" and y.ema[9] < y.ema[21] and y.prev_close < y.ema[21]: return "momentum faded (5m EMA9 crossed below EMA21)"
        if pos.invalid.startswith("level:") and y.prev_close < float(pos.invalid[6:]): return "price closed back below the breakout level"
        return None
