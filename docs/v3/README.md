# MIDAS V3

Paper only. V3 is switched on in docker-compose.yml with `MIDAS_V3=1`. The original accounts and the random control trade exactly as before; a test proves it. Before V3 first starts, the original database is copied and verified; if that fails, V3 stays off.

**Result: no tested strategy or model shows a statistically credible profit after costs.** V3 improves risk control, not returns.

- `midas/v3/risk.py`: central risk manager. Reserves room before an order exists; frozen limits; survives restarts; ignores repeated events.
- `midas/v3/shared.py`: one shared account that all strategies compete for, beside the original accounts.
- `midas/v3/forensic.py`: read-only reconciliation of a copy of a live database.
- `midas/v3/research.py`, `ml.py`: fast historical copy of strategies B, C, D, G and the control, plus walk-forward models. Matched 93 of 109 entries of the original engine and came out 7 to 10 bps kinder than it, so read its results as optimistic.
- `midas/v3/registry.py`: learning database and append-only experiment log.
- `docs/v3/run_*.py`: the scripts as run (paths are local to the research machine; data is not included).

The slow trend rule, the transformer and the reinforcement-learning test were registered before their runs. All other experiments were exploratory. The Bitcoin holdout (July 2025 to December 2026) has been used once and must not be reused.

## Fading alarm (added 25 December 2026)

`fading.py` compares each strategy's last 60 live trades with its historical test, before fees. It says `fading` only when the live average is under half the test figure and the gap is more than 2.5 standard errors, `watch` when it is under half but could be luck. It needs 20 trades on 10 days. It shows in reports and on the V3 tab, and changes no trade.

## One-off trade (added 25 December 2026)

`oneshot.py` puts a fixed $5,000 of paper money on the next mean reversion idea that passes the Skeptic and whose order book can take the whole order, then stops for good. It has its own account (`XM`), outside the totals and the 90-day test. Set by `MIDAS_ONE_SHOT`.

## 4-hour signal (added 24 December 2026)

`signal4h.py` and `futures.py` run the frozen model on live Binance bars and trade two paper futures accounts at Hyperliquid's public prices, base taker fees and real funding. `MP` uses 25% per trade with the desk's normal limits (3% day, 10% drawdown). `MQ` uses 100% per trade, never more, with wider limits of its own (5% day, 25% drawdown). Existing accounts and limits are unchanged. At this cost level the historical edge was positive but not statistically proven.

## Suspension and gated trend rule (added 26 December 2026)

`MIDAS_PAUSED=B,C,F` stops new trades in the original momentum, breakout and consensus accounts. Their records stay and their ideas are still followed on paper. A test proves the random control and every other account trade identically with it on or off. `gated.py` is candidate R1 of `PLAN_2026-12-26.md` on its own paper account (`MR`). The share-token list in `agents.py` was missing 21 newer tokens, so the shared account could have bought them; fixed.
