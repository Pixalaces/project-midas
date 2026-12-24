"""Learning database and tamper-evident experiment register.

observations: one row per opportunity, unique on (source, asset, strategy, ts), so the same event can never be counted twice.
experiments: append-only and hash-chained; editing or deleting an old result breaks verify()."""
import hashlib
import json
import sqlite3
import time

SCHEMA = """
create table if not exists datasets(id text primary key, created real, source text, asset text, t0 real, t1 real, rows int, sha256 text, role text, notes text);
create table if not exists observations(source text, asset text, strategy text, ts real, kind text check(kind in ('executed','hypothetical')), decision text, features text, feature_version text, regime text,
 prediction real, model text, outcome_gross real, outcome_net real, exit_ts real, mfe_r real, mae_r real, reason text, quality text, usable text, strategy_version text, primary key(source,asset,strategy,ts,kind));
create table if not exists models(id text primary key, created real, kind text, dataset text, features text, params text, role text check(role in ('candidate','challenger','champion','retired')), metrics text, artifact blob);
create table if not exists experiments(n integer primary key, ts real, name text, plan text, result text, trials int, prev text, hash text);
create trigger if not exists no_update before update on experiments begin select raise(abort,'experiments are append-only'); end;
create trigger if not exists no_delete before delete on experiments begin select raise(abort,'experiments are append-only'); end;
"""


class Registry:
    def __init__(s, path): s.con = sqlite3.connect(path); s.con.executescript(SCHEMA)

    @staticmethod
    def _h(prev, ts, name, plan, result, trials): return hashlib.sha256(json.dumps([prev, ts, name, plan, result, trials]).encode()).hexdigest()

    def experiment(s, name, plan, result, trials=1):
        r = s.con.execute("select hash from experiments order by n desc limit 1").fetchone(); prev = r[0] if r else "genesis"; ts = time.time()
        plan, result = json.dumps(plan, sort_keys=True, default=str), json.dumps(result, sort_keys=True, default=str)
        with s.con: s.con.execute("insert into experiments(ts,name,plan,result,trials,prev,hash) values(?,?,?,?,?,?,?)", (ts, name, plan, result, trials, prev, s._h(prev, ts, name, plan, result, trials)))

    def verify(s):
        prev = "genesis"
        for ts, name, plan, result, trials, p, h in s.con.execute("select ts,name,plan,result,trials,prev,hash from experiments order by n"):
            if p != prev or h != s._h(prev, ts, name, plan, result, trials): return False
            prev = h
        return True

    def trials(s): return s.con.execute("select coalesce(sum(trials),0) from experiments").fetchone()[0]

    def add(s, rows):
        """rows: dicts of observation columns. Returns how many were new; duplicates are ignored."""
        n = 0
        with s.con:
            for r in rows: n += s.con.execute(f"insert or ignore into observations({','.join(r)}) values({','.join('?' * len(r))})", tuple(r.values())).rowcount
        return n

    def promote(s, mid, checks):
        """Champion/challenger gate. Every named check must be literally True; one missing or failing check blocks promotion."""
        need = ("positive_net_ci", "beats_random_control", "survives_1_5x_cost", "forward_90_days", "min_500_trades", "calibrated", "human_approved")
        bad = [k for k in need if checks.get(k) is not True]
        if bad: raise PermissionError("promotion refused: " + ", ".join(bad))
        with s.con:
            s.con.execute("update models set role='retired' where role='champion'"); s.con.execute("update models set role='champion' where id=?", (mid,))
