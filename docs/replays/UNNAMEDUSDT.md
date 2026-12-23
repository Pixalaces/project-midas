# MIDAS performance report

**HISTORICAL REPLAY (real recorded data, assumed spread and depth)**

2024-01-28 23:55 UTC to 2024-02-01 11:21 UTC

| Measure | Value |
|---|---|
| Actual running time | 83.43 h of 83.43 h |
| Markets monitored | 1 |
| Market events processed | 587,064 |
| Opportunities identified | 120 |
| Missed opportunities | 0 |
| Trade proposals | 20 |
| Approved | 7 |
| Rejected | 13 |
| Trades closed | 7 |
| Winning / losing | 1 / 6 |
| Gross profit | -36.72 USDT |
| Fees | 34.92 USDT |
| Net profit | -71.64 USDT |
| Largest strategy drawdown | 0.77% |
| Best strategy | Breakout trading |
| Worst strategy | Momentum trading |
| AI cost | US$0.0000 |

Totals cover strategies A-H only. The random control and frozen MIDAS benchmarks are listed separately below.

## Strategies

| Strategy | Net USDT | Trades | Wins | Gross | Fees | Profit factor | Avg R | Max drawdown |
|---|---|---|---|---|---|---|---|---|
| High-frequency scalping | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| MIDAS rule E (frozen) | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| MIDAS rule B (frozen) | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| MIDAS rule C (frozen) | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| Mean reversion | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| Order book imbalance | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| News-driven trading | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| MIDAS rule D (frozen) | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| Multi-agent consensus | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| MIDAS rule A (frozen) | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| Trend following | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| Breakout trading | -5.52 | 2 | 1 | +4.50 | 10.01 | 0.76 | -0.04 | 0.32% |
| Control: random entries | -50.53 | 3 | 0 | -35.59 | 14.94 | 0.00 | -1.00 | 0.51% |
| Momentum trading | -66.13 | 5 | 0 | -41.22 | 24.91 | 0.00 | -0.88 | 0.77% |

## Skeptic

11 rejected ideas were followed to their end; average -0.87R, 1 would have won.

| Veto | Times | Rejected ideas' average |
|---|---|---|
| POOR_RISK_REWARD | 8 | -0.71R |
| AGAINST_TREND | 5 | -1.01R |
| STALE_BOOK | 3 | -1.00R |
| ALREADY_IN | 1 | n/a |
| FALSE_BREAKOUT | 1 | n/a |

## Agents

How often each agent's lean at entry matched the result:

- Scout: 1 of 6
- Charts: 1 of 7

## Failures

- None recorded.

## Findings

- This is not live evidence. Do not use it to judge future profit.
- Not evaluable here: scalping, consensus, news and order-book strategies need live order flow or news, so their zero is a blank, not a result.
- Only 7 closed trades. Differences between strategies are mostly luck at this size; at least 100 per strategy is a sensible minimum.
- Main bottleneck: POOR_RISK_REWARD blocked 8 of 20 proposals.

