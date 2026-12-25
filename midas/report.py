"""Performance reports built only from the database. Elapsed runtime counts recorded heartbeats, not the calendar."""
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone

from .v3 import fading

LABEL = {"test_feed": "TEST FEED (plumbing test against a fake exchange, invented prices)", "live_paper": "LIVE PAPER TRADING (real-time market data, simulated money)", "replay": "HISTORICAL REPLAY (real recorded data, assumed spread and depth)", "synthetic": "SYNTHETIC TEST (invented data, proves nothing about markets)"}


def uptime(hb):
    """Milliseconds actually covered by heartbeats at most 90s apart, and the gaps."""
    up, gaps = 0.0, []
    for a, b in zip(hb, hb[1:]):
        if b - a <= 90_000: up += b - a
        else: gaps.append((a, b - a))
    return up, gaps


def build(db, t0, t1, names=None):
    db.flush()
    q = lambda s, *a: db.all(s, (t0, t1) + a)
    mode = db.all("select mode from runs order by started desc limit 1")[0]["mode"]
    hb = [r["ts"] for r in q("select ts from heartbeats where ts>=? and ts<=? order by ts")]
    up, gaps = uptime(hb)
    ev = q("select coalesce(sum(events),0) e, max(markets) m from heartbeats where ts>=? and ts<=?")[0]
    tr = q("select * from trades where exit_ts>=? and exit_ts<=?")
    desk = [t for t in tr if not t["portfolio"].startswith(("M", "Z", "S", "X"))]
    pr = q("select strategy,decision,vetoes,data,shadow_r,shadow_net from proposals where strategy!='Z' and strategy not like 'X%' and ts>=? and ts<=?")
    op = q("select count(*) n, coalesce(sum(missed),0) missed from opportunities where ts>=? and ts<=?")[0]
    st = []
    for pid in {r["portfolio"] for r in q("select distinct portfolio from equity where ts>=? and ts<=?")} | {t["portfolio"] for t in tr}:
        e = [r["equity"] for r in q("select equity from equity where ts>=? and ts<=? and portfolio=? order by ts", pid)]
        x = [t for t in tr if t["portfolio"] == pid]
        pk = dd = 0.0
        for v in e: pk = max(pk, v); dd = max(dd, 1 - v / pk)
        w = [t["net"] for t in x if t["net"] > 0]; l = [-t["net"] for t in x if t["net"] <= 0]
        st.append(dict(id=pid, name=(names or {}).get(pid, pid), net=e[-1] - e[0] if e else sum(t["net"] for t in x), trades=len(x), wins=len(w), gross=sum(t["gross"] for t in x), fees=sum(t["fees"] for t in x), profit_factor=sum(w) / sum(l) if l and sum(l) else None, max_dd=dd,
                       avg_r=sum(t["r"] for t in x if t["r"] is not None) / len(x) if x and x[0]["r"] is not None else None))
    st.sort(key=lambda s: -s["net"])
    vet = Counter(); vr = defaultdict(list)
    for p in pr:
        c = json.loads(p["vetoes"])
        for k in c: vet[k] += 1
        if c and p["shadow_r"] is not None: vr[c[0]].append(p["shadow_r"])
    ag = defaultdict(lambda: [0, 0])
    for t in desk:
        for a, ok in (json.loads(t["review"]) or {}).get("agent_right", {}).items(): ag[a][0] += ok; ag[a][1] += 1
    sh = [p["shadow_r"] for p in pr if p["shadow_r"] is not None]
    er = Counter(r["kind"] for r in q("select kind from errors where ts>=? and ts<=?"))
    act = [s for s in st if s["trades"] and s["id"] in "ABCDEFGH"]
    n = len(desk); w = sum(t["net"] > 0 for t in desk)
    d = dict(mode=mode, label=LABEL[mode], t0=t0, t1=t1, elapsed_h=up / 3.6e6, wall_h=(t1 - t0) / 3.6e6, gaps=len(gaps), gap_minutes=sum(g for _, g in gaps) / 6e4, events=ev["e"], markets=ev["m"] or 0, opportunities=op["n"], missed=op["missed"],
             proposals=len(pr), approved=sum(p["decision"] == "BUY" for p in pr), rejected=sum(p["decision"] != "BUY" for p in pr), trades=n, wins=w, losses=n - w, gross=sum(t["gross"] for t in desk), fees=sum(t["fees"] for t in desk), net=sum(t["net"] for t in desk),
             max_dd=max((s["max_dd"] for s in st if s["id"] in "ABCDEFGH"), default=0), best=act[0]["name"] if act else None, worst=act[-1]["name"] if act else None, strategies=st, vetoes=vet.most_common(), agents={k: dict(right=v[0], of=v[1]) for k, v in ag.items()},
             skeptic=dict(resolved=len(sh), avg_r=sum(sh) / len(sh) if sh else None, would_win=sum(x > 0 for x in sh), by={k: dict(n=len(v), avg_r=sum(v) / len(v)) for k, v in vr.items()}), errors=dict(er),
             llm_usd=q("select coalesce(sum(usd),0) u from llm_usage where ts>=? and ts<=?")[0]["u"])
    d["fading"] = fading.check(db, t1) if mode == "live_paper" else []
    d["findings"] = findings(d) + fading.lines(d["fading"])
    return d


def findings(d):
    f = []
    h = max(d["elapsed_h"], 1e-9)
    if d["mode"] != "live_paper": f.append("This is not live evidence. Do not use it to judge future profit.")
    if d["mode"] != "live_paper": f.append("Not evaluable here: scalping, consensus, news and order-book strategies need live order flow or news, so their zero is a blank, not a result.")
    if d["trades"] < 100: f.append(f"Only {d['trades']} closed trades. Differences between strategies are mostly luck at this size; at least 100 per strategy is a sensible minimum.")
    if d["trades"] and d["gross"] > 0 > d["net"]: f.append(f"Signals made {d['gross']:.2f} before costs and lost {-d['net']:.2f} after: fees are the problem, not direction.")
    if d["proposals"]:
        if d["vetoes"]: f.append(f"Main bottleneck: {d['vetoes'][0][0]} blocked {d['vetoes'][0][1]} of {d['proposals']} proposals.")
    elif d["opportunities"]: f.append("Scout found movement but no strategy's entry rules were met. The bottleneck is signals, not the Skeptic.")
    s = d["skeptic"]
    if s["resolved"] >= 20: f.append(f"Rejected ideas would have averaged {s['avg_r']:+.2f}R, so the Skeptic is {'protecting capital' if s['avg_r'] < 0 else 'blocking profitable ideas and its limits need review'}.")
    z = next((x for x in d["strategies"] if x["id"] == "Z" and x["trades"]), None)
    if z:
        zr = z["avg_r"] or 0
        b = [f"{x['name']} ({x['avg_r']:+.2f}R)" for x in d["strategies"] if x["id"] in "ABCDEFGH" and x["trades"] and x["avg_r"] is not None and x["avg_r"] <= zr]
        if b: f.append(f"Did no better per trade than random entries ({zr:+.2f}R): " + ", ".join(b) + ".")
    if d["gaps"]: f.append(f"{d['gaps']} interruption(s), {d['gap_minutes']:.0f} minutes without data.")
    return f


def markdown(d):
    iso = lambda t: datetime.fromtimestamp(t / 1000, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    p = lambda x, f="{:.1%}": "n/a" if x is None else f.format(x)
    L = [f"# MIDAS performance report", "", f"**{d['label']}**", "", f"{iso(d['t0'])} to {iso(d['t1'])}", "", "| Measure | Value |", "|---|---|"]
    for k, v in [("Actual running time", f"{d['elapsed_h']:.2f} h of {d['wall_h']:.2f} h"), ("Markets monitored", d["markets"]), ("Market events processed", f"{d['events']:,}"), ("Opportunities identified", d["opportunities"]), ("Missed opportunities", d["missed"]), ("Trade proposals", d["proposals"]), ("Approved", d["approved"]), ("Rejected", d["rejected"]),
                 ("Trades closed", d["trades"]), ("Winning / losing", f"{d['wins']} / {d['losses']}"), ("Gross profit", f"{d['gross']:+.2f} USDT"), ("Fees", f"{d['fees']:.2f} USDT"), ("Net profit", f"{d['net']:+.2f} USDT"), ("Largest strategy drawdown", p(d["max_dd"], "{:.2%}")), ("Best strategy", d["best"] or "n/a"), ("Worst strategy", d["worst"] or "n/a"), ("AI cost", f"US${d['llm_usd']:.4f}")]:
        L.append(f"| {k} | {v} |")
    L += ["", "Totals cover strategies A-H only. The random control and frozen MIDAS benchmarks are listed separately below.", "", "## Strategies", "", "| Strategy | Net USDT | Trades | Wins | Gross | Fees | Profit factor | Avg R | Max drawdown |", "|---|---|---|---|---|---|---|---|---|"]
    for s in d["strategies"]: L.append(f"| {s['name']} | {s['net']:+.2f} | {s['trades']} | {s['wins']} | {s['gross']:+.2f} | {s['fees']:.2f} | {p(s['profit_factor'], '{:.2f}')} | {p(s['avg_r'], '{:+.2f}')} | {s['max_dd']:.2%} |")
    L += ["", "## Skeptic", "", f"{d['skeptic']['resolved']} rejected ideas were followed to their end; average {p(d['skeptic']['avg_r'], '{:+.2f}R')}, {d['skeptic']['would_win']} would have won.", "", "| Veto | Times | Rejected ideas' average |", "|---|---|---|"]
    for k, n in d["vetoes"]: L.append(f"| {k} | {n} | {p(d['skeptic']['by'].get(k, {}).get('avg_r'), '{:+.2f}R')} |")
    L += ["", "## Agents", "", "How often each agent's lean at entry matched the result:", ""] + ([f"- {k.capitalize()}: {v['right']} of {v['of']}" for k, v in d["agents"].items()] or ["- No closed trades with agent opinions."])
    if d["fading"]:
        L += ["", "## Fading check", "", f"Average per trade before fees, in hundredths of a percent, over each strategy's last {fading.RECENT} trades. A verdict needs {fading.MIN_TRADES} trades on {fading.MIN_DAYS} different days.", "", "| Strategy | Historical test | Live | Trades | Verdict |", "|---|---|---|---|---|"]
        for x in d["fading"]: L.append(f"| {x['name']} | {x['test']:+.1f} | {p(x['live'], '{:+.1f}')} | {p(x['trades'], '{}')} | {'no edge to fade' if x['status'] == 'no edge' else x['status']} |")
    L += ["", "## Failures", ""] + ([f"- {k}: {n}" for k, n in d["errors"].items()] or ["- None recorded."])
    L += ["", "## Findings", ""] + [f"- {x}" for x in d["findings"]]
    return "\n".join(L) + "\n"
