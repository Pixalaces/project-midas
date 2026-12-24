"""One verified, read-only copy of the original database, made before V3 ever runs. It is never overwritten."""
import hashlib
import os
import shutil
import sqlite3
import time


def before_v3(live):
    keep = live.replace(".db", "") + "-before-v3.db"
    if not os.path.exists(live): return dict(ok=True, path=None, why="new installation, nothing to copy")
    try:
        if not os.path.exists(keep):
            size = sum(os.path.getsize(live + x) for x in ("", "-wal") if os.path.exists(live + x)); free = shutil.disk_usage(os.path.dirname(os.path.abspath(live))).free
            if free < 2 * size + 2e9: return dict(ok=False, why=f"not enough disk space: {free / 1e9:.1f} GB free")
            t = keep + ".part"; os.path.exists(t) and os.remove(t); a = sqlite3.connect(live); b = sqlite3.connect(t); a.backup(b, pages=20000)
            n = lambda c: [c.execute(f"select count(*) from {x}").fetchone()[0] for x in ("trades", "fills", "proposals", "equity")]; same = n(a) == n(b); good = b.execute("pragma quick_check").fetchone()[0] == "ok"; b.execute("pragma journal_mode=delete"); a.close(); b.close()
            if not (same and good): os.remove(t); return dict(ok=False, why="the copy did not match the original")
            os.chmod(t, 0o400); os.rename(t, keep)
        h = hashlib.sha256()
        with open(keep, "rb") as f:
            while x := f.read(1 << 20): h.update(x)
        return dict(ok=True, path=os.path.basename(keep), size=os.path.getsize(keep), sha256=h.hexdigest(), made=os.path.getmtime(keep) * 1000, checked=time.time() * 1000)
    except (OSError, sqlite3.Error) as x: return dict(ok=False, why=repr(x))
