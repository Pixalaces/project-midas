"""All tunables. Override with environment variables MIDAS_<UPPERCASE_NAME>."""
import dataclasses as dc
import json
import os


@dc.dataclass
class Config:
    data_dir: str = "data"
    host: str = "0.0.0.0"
    port: int = 8090
    # --- markets
    core: tuple = ("BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "DOGEUSDT")
    deep_markets: int = 24          # markets with full trade + order-book streams
    hot_slots: int = 6              # of those, reserved for Scout promotions
    min_quote_volume: float = 5e6   # 24h USDT volume to be tradeable
    rest_base: str = "https://data-api.binance.vision"
    ws_base: str = "wss://data-stream.binance.vision/stream"
    # --- simulated money
    start_cash: float = 10_000.0
    taker_fee_bps: float = 10.0     # Binance spot base tier, per side
    latency_ms: float = 250.0       # simulated order travel time, on top of real processing
    max_entry_slip_bps: float = 8.0  # IOC limit distance above the quoted ask
    book_haircut: float = 0.5       # share of displayed size we assume we can actually take
    entry_timeout_ms: float = 3000.0
    min_notional: float = 10.0
    # --- risk (section 5 of the brief)
    risk_per_trade: float = 0.005
    max_daily_loss: float = 0.03
    max_drawdown: float = 0.10
    max_positions: int = 4
    max_position_pct: float = 0.25  # of equity, so 4 positions = 100%: never leveraged
    max_correlated: int = 2
    corr_limit: float = 0.85
    # --- skeptic thresholds
    max_spread_bps: float = 6.0
    max_slippage_bps: float = 6.0
    min_net_rr: float = 1.3
    min_net_reward_bps: float = 15.0
    max_atr_pct: float = 0.03       # 5m ATR / price
    max_book_age_ms: float = 3000.0
    max_trade_age_ms: float = 30_000.0
    # --- operations
    test_hours: float = 18.0
    watchdog_s: float = 300.0       # no market data this long -> exit so Docker restarts us
    keep_bars_days: int = 120
    intel: int = 1                  # 0 switches off news/sentiment polling (used by tests)
    v3: int = 0                     # 1 = MIDAS V3 risk fixes and shared account. 0 = the original system, unchanged
    v3_paused: str = ""             # strategies the shared account no longer takes NEW trades from, e.g. "B,C,F". Open trades finish normally
    paused: str = ""                # strategies whose OWN accounts take no new trades, e.g. "B,C,F". Open trades finish normally, ideas are still followed on paper as rejected ideas
    one_shot: float = 0.0           # size in USDT of ONE paper trade on the next mean reversion idea, on its own account. 0 = off
    stop_slip_bps: float = 10.0     # V3 only: allowance for a stop filling worse than its price
    # --- optional AI layer (research only, never on the fast path)
    llm_model: str = "claude-haiku-5-5"
    llm_daily_usd: float = 0.50
    llm_usd_in_per_m: float = 1.0   # ASSUMPTION: set from the current price list
    llm_usd_out_per_m: float = 5.0  # ASSUMPTION: set from the current price list

    @classmethod
    def load(cls, **over):
        kw = {}
        for f in dc.fields(cls):
            v = os.environ.get("MIDAS_" + f.name.upper())
            if v is not None and v != "":
                t = type(f.default)
                kw[f.name] = tuple(x.strip().upper() for x in v.split(",") if x.strip()) if t is tuple else t(float(v)) if t is int else t(v)
        kw.update(over)
        c = cls(**kw)
        c.validate()
        return c

    def validate(self):
        assert 0 < self.risk_per_trade <= 0.02, "risk_per_trade must be 0-2%"
        assert 0 < self.max_daily_loss <= 0.10 and 0 < self.max_drawdown <= 0.25
        assert self.max_positions * self.max_position_pct <= 1.0 + 1e-9, "limits would allow leverage"
        assert 0 <= self.one_shot <= self.start_cash * 0.99, "one_shot cannot exceed the account"
        assert self.taker_fee_bps >= 0 and 0 < self.book_haircut <= 1

    def json(self):
        return json.dumps(dc.asdict(self), sort_keys=True)
