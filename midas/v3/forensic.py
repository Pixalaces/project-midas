"""Rebuild every reported figure of a run from the raw tables of a COPY of the database and flag anything that does not reconcile.

python -m midas.v3.forensic copy-of-live.db"""
import json
import sqlite3
import sys


def audit(path, fee=0.001, start=10_000.0, until=9e15):
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True); c.row_factory = sqlite3.Row; q = lambda s, *a: [dict(r) for r in c.execute(s, a)]
    F, T, P = q("select * from fills where ts<=? order by id", until), q("select * from trades where portfolio not like 'M%' and exit_ts<=?", until), q("select id,strategy,decision,vetoes,shadow_r from proposals where ts<=?", until); out = {}; bad = []
    chk = lambda n, ok, d="": (out.__setitem__(n, "PASS" if ok else f"FAIL {d}"), ok or bad.append(n))
    by = {}
    for f in F: by.setdefault(f["trade"], []).append(f)
    chk("every fee is one flat rate on filled value", all(abs(f["fee"] - f["qty"] * f["price"] * fee) < 1e-6 for f in F))
    chk("no duplicate fills", len({(f["trade"], f["ts"], f["side"], f["qty"], f["price"]) for f in F}) == len(F))
    e = [t["id"] for t in T if abs(sum(f["qty"] * f["price"] * (1 if f["side"] == "sell" else -1) - f["fee"] for f in by.get(t["id"], [])) - t["net"]) > 1e-4]
    chk("each trade's net equals its own fills (fees counted once)", not e, e[:3])
    chk("quantity bought equals quantity sold on closed trades", all(abs(sum(f["qty"] * (1 if f["side"] == "buy" else -1) for f in by.get(t["id"], []))) <= 2e-6 * t["qty"] + 1 / t["entry"] for t in T))
    chk("fills are never before their decision", all(f["latency_ms"] >= 0 for f in F))
    own = [f for f in F if f["portfolio"] != "S"]; buys = [f for f in own if f["side"] == "buy"]; ap = [p for p in P if p["decision"] == "BUY"]; closed = {t["id"] for t in T if t["portfolio"] != "S"}
    out["approved"] = len(ap); out["filled entries"] = len(buys); out["expired unfilled or still working"] = len(ap) - len(buys); out["closed"] = len(closed); out["still open"] = len({f["trade"] for f in buys} - closed)
    chk("approved = closed + open + unfilled", len(ap) >= len(buys) == len(closed & {f["trade"] for f in buys}) + out["still open"])
    rj = [p for p in P if p["decision"] != "BUY"]; v = lambda p: json.loads(p["vetoes"])
    out["rejected"] = len(rj); out["rejected, already holding (never followed, by design)"] = sum(p["decision"] == "HOLD" for p in rj); out["rejected and followed to an end"] = sum(p["shadow_r"] is not None for p in rj)
    out["rejected and still being followed"] = sum(p["shadow_r"] is None and p["decision"] != "HOLD" for p in rj)
    out["trades losing more than 1R"] = sum((t["r"] or 0) < -1 for t in T); out["trades losing more than 0.5% of a 10,000 account"] = sum(t["net"] < -0.005 * start for t in T)
    return out, bad


if __name__ == "__main__":
    o, b = audit(sys.argv[1]); print(json.dumps(o, indent=1)); sys.exit(bool(b))
