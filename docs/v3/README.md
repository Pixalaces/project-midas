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
