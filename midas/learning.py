"""Post-trade review and the check on whether the Skeptic earns its keep."""


def review(pos, reason, net, r, mfe_r, mae_r):
    """Plain-language cause of the outcome, from recorded facts only."""
    if net > 0 and mfe_r > 0 and r / mfe_r < 0.4: why = "Won, but gave back most of its best gain."
    elif net > 0: why = "Thesis worked."
    elif pos.gross > 0: why = "Right direction, but costs were larger than the move."
    elif mfe_r >= 1: why = "Was more than 1R ahead before reversing: exit too loose."
    elif reason == "stop" and mfe_r < 0.25: why = "Never moved in favour: bad entry."
    elif reason == "time limit": why = "The expected move did not happen in time."
    else: why = "Thesis failed."
    agree = {}
    for k, v in (pos.votes or {}).items():
        if v is not None and abs(v) >= 0.1: agree[k] = (v > 0) == (net > 0)
    return dict(why=why, exit=reason, r=round(r, 3), mfe_r=round(mfe_r, 3), mae_r=round(mae_r, 3), agent_right=agree)


class Shadow:
    """Follow every vetoed idea to its stop, target or time limit, at the same costs, without trading it."""

    def __init__(s, db):
        s.db, s.open = db, {}
        s.n = 0; s.sum_r = 0.0; s.codes = {}

    def add(s, p, codes, notional):
        if sum(len(v) for v in s.open.values()) < 1000:
            s.open.setdefault(p.symbol, []).append((p, codes, notional, [0.0, 1.0, 0]))

    def on_price(s, m, now):
        l = s.open.get(m.sym)
        if not l: return
        b, keep = m.bid, []
        for it in l:
            p, codes, notional, st = it
            done = None
            if b <= p.stop: st[0] += st[1] * (b / p.entry - 1); done = "stop"
            elif b >= p.targets[st[2]][0]:
                t, f = p.targets[st[2]]
                st[0] += f * (t / p.entry - 1); st[1] -= f; st[2] += 1
                if st[2] == len(p.targets): done = "target"
            elif now - p.ts >= p.hold_ms: st[0] += st[1] * (b / p.entry - 1); done = "time"
            if not done: keep.append(it); continue
            net = st[0] * 1e4 - p.cost_bps
            r = net / p.risk_bps
            s.n += 1; s.sum_r += r
            for c in codes:
                a = s.codes.setdefault(c, [0, 0.0, 0]); a[0] += 1; a[1] += r; a[2] += r > 0
            s.db.run("update proposals set shadow_r=?,shadow_net=?,shadow_exit=? where id=?", (r, notional * net / 1e4, done, p.id))
        if keep: s.open[m.sym] = keep
        else: s.open.pop(m.sym)

    def summary(s):
        return dict(resolved=s.n, avg_r=s.sum_r / s.n if s.n else None, open=sum(len(v) for v in s.open.values()),
                    by_code={k: dict(n=v[0], avg_r=v[1] / v[0], would_win=v[2] / v[0]) for k, v in sorted(s.codes.items(), key=lambda x: -x[1][0])})
