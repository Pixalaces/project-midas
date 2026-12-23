import asyncio
import time
from collections import deque

import aiohttp


class Telegram:
    KINDS = ("trade", "risk", "report", "system")

    def __init__(s, http, db):
        s.http, s.db = http, db
        s.q = deque(maxlen=200); s.error = None; s.sent = 0
        s.reload()

    def reload(s): s.c = s.db.get("telegram", {}) or {}

    def __call__(s, kind, text):
        if s.c.get("token") and s.c.get("chat") and s.c.get("kinds", {}).get(kind, kind != "trade"): s.q.append(text[:3900])

    async def send(s, text):
        try:
            async with s.http.post(f"https://api.telegram.org/bot{s.c['token']}/sendMessage", json=dict(chat_id=s.c["chat"], text="MIDAS (paper)\n" + text), timeout=aiohttp.ClientTimeout(total=15)) as r:
                if r.status != 200: s.error = f"Telegram refused: {(await r.json()).get('description', r.status)}"; return False
            s.error = None; s.sent += 1; return True
        except Exception as x:
            s.error = f"Telegram unreachable: {type(x).__name__}"; return False        # never log the URL: it holds the token

    async def loop(s):
        while True:
            if s.q:
                b = [s.q.popleft() for _ in range(min(8, len(s.q)))]
                if not await s.send("\n\n".join(b)): await asyncio.sleep(30)
            await asyncio.sleep(3)
