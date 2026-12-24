# MIDAS V3: research and risk branch

Paper only. This branch is not deployed; the live server follows `main`. With `MIDAS_V3=0` (default) the original system's trades are unchanged.

**Result: no tested strategy or model shows a statistically credible profit after costs.** V3 improves risk control, not returns.

- `midas/v3/risk.py`: central risk manager. Reserves room before an order exists; frozen limits; survives restarts; ignores repeated events.
- `midas/v3/shared.py`: one shared account that all strategies compete for, beside the original accounts.
- `midas/v3/forensic.py`: read-only reconciliation of a copy of a live database.
- `midas/v3/research.py`, `ml.py`: fast historical copy of strategies B, C, D, G and the control, plus walk-forward models. Matched 93 of 109 entries of the original engine and came out 7 to 10 bps kinder than it, so read its results as optimistic.
- `midas/v3/registry.py`: learning database and append-only experiment log.
- `docs/v3/run_*.py`: the scripts as run (paths are local to the research machine; data is not included).

Only the slow trend rule was registered before its holdout was opened. All other experiments were exploratory. The Bitcoin holdout (July 2025 to December 2026) has been used once and must not be reused.
