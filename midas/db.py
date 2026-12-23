"""SQLite (WAL) journal. Writes are queued and flushed off the event loop every 0.5s."""
import json
import os
import sqlite3
import threading
import time

SCHEMA = """
create table if not exists runs(id text primary key, mode text, started real, ended real, version text, config text);
create table if not exists chat(id integer primary key, run text, ts real, agent text, kind text, symbol text, thread text, text text, data text);
create table if not exists opportunities(id text primary key, run text, ts real, symbol text, kind text, score real, price real, data text, max_up real, max_down real, traded int, missed int);
create table if not exists proposals(id text primary key, run text, ts real, strategy text, symbol text, decision text, vetoes text, data text, shadow_r real, shadow_net real, shadow_exit text);
create table if not exists assessments(proposal text, run text, ts real, agent text, stance text, score real, data text);
create table if not exists fills(id integer primary key, run text, ts real, portfolio text, symbol text, side text, qty real, price real, fee real, slip_bps real, latency_ms real, reason text, trade text, partial int);
create table if not exists trades(id text primary key, run text, portfolio text, symbol text, entry_ts real, exit_ts real, qty real, entry real, exit real, gross real, fees real, net real, r real, reason text, mfe_r real, mae_r real, data text, review text);
create table if not exists equity(run text, ts real, portfolio text, equity real, cash real, dd real);
create table if not exists errors(id integer primary key, run text, ts real, kind text, detail text);
create table if not exists heartbeats(run text, ts real, events int, markets int, data text);
create table if not exists news(id text primary key, ts_pub real, ts_seen real, source text, tier real, title text, link text, direction real, confirmed int, kind text, symbols text, method text);
create table if not exists llm_usage(ts real, model text, tin int, tout int, usd real, purpose text);
create table if not exists bars1m(symbol text, t real, o real, h real, l real, c real, v real, qv real, bqv real, n int, primary key(symbol,t)) without rowid;
create table if not exists versions(id text primary key, ts real, strategy text, params text, status text, evidence text);
create table if not exists holdouts(dataset text, strategy text, ts real, primary key(dataset,strategy));
create table if not exists kv(k text primary key, v text);
create index if not exists i_chat on chat(ts);
create index if not exists i_eq on equity(portfolio, ts);
create index if not exists i_tr on trades(exit_ts);
create index if not exists i_pr on proposals(ts);
create index if not exists i_hb on heartbeats(ts);
"""


class DB:
    def __init__(s, path):
        if path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        s.path = path
        s.con = sqlite3.connect(path, check_same_thread=False, timeout=30)
        if path != ":memory:":
            os.chmod(path, 0o600)
        s.con.execute("pragma journal_mode=wal"); s.con.execute("pragma synchronous=normal")
        s.con.executescript(SCHEMA)
        s.lock = threading.Lock()
        s.q = []
        s.failures = 0
        s.flush_ms = 0.0

    def put(s, table, replace=False, **row):
        for k, v in row.items():
            if isinstance(v, (dict, list, tuple)): row[k] = json.dumps(v, default=str)
        s.q.append((f"insert {'or replace ' if replace else ''}into {table}({','.join(row)}) values({','.join('?' * len(row))})", tuple(row.values())))

    def run(s, sql, args=()):
        s.q.append((sql, args))

    def set(s, k, v):
        s.put("kv", True, k=k, v=json.dumps(v, default=str))

    def flush(s):
        if not s.q: return
        t0 = time.perf_counter()
        with s.lock:
            q, s.q = s.q, []
            try:
                with s.con:
                    for sql, a in q: s.con.execute(sql, a)
                s.failures = 0
            except sqlite3.Error:
                s.q = q + s.q          # keep the rows; the engine halts entries if this persists
                s.failures += 1
                raise
        s.flush_ms = (time.perf_counter() - t0) * 1000

    def all(s, sql, args=()):
        with s.lock:
            c = s.con.execute(sql, args)
            n = [d[0] for d in c.description]
            return [dict(zip(n, r)) for r in c.fetchall()]

    def get(s, k, default=None):
        r = s.all("select v from kv where k=?", (k,))
        return json.loads(r[0]["v"]) if r else default

    def close(s):
        s.flush(); s.con.close()
