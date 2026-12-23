# MIDAS performance report

**HISTORICAL REPLAY (real recorded data, assumed spread and depth)**

2024-10-18 00:00 UTC to 2024-10-18 23:59 UTC

| Measure | Value |
|---|---|
| Actual running time | 23.98 h of 23.98 h |
| Markets monitored | 1 |
| Market events processed | 90,684 |
| Opportunities identified | 28 |
| Missed opportunities | 0 |
| Trade proposals | 2 |
| Approved | 1 |
| Rejected | 1 |
| Trades closed | 1 |
| Winning / losing | 0 / 1 |
| Gross profit | -12.22 USDT |
| Fees | 4.99 USDT |
| Net profit | -17.21 USDT |
| Largest strategy drawdown | 0.17% |
| Best strategy | Momentum trading |
| Worst strategy | Momentum trading |
| AI cost | US$0.0000 |

Totals cover strategies A-H only. The random control and frozen MIDAS benchmarks are listed separately below.

## Strategies

| Strategy | Net USDT | Trades | Wins | Gross | Fees | Profit factor | Avg R | Max drawdown |
|---|---|---|---|---|---|---|---|---|
| MIDAS rule E (frozen) | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| MIDAS rule B (frozen) | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| MIDAS rule D (frozen) | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| MIDAS rule C (frozen) | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| Mean reversion | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| Control: random entries | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| Order book imbalance | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| MIDAS rule A (frozen) | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| High-frequency scalping | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| News-driven trading | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| Multi-agent consensus | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| Breakout trading | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| Trend following | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| Momentum trading | -17.21 | 1 | 0 | -12.22 | 4.99 | 0.00 | -1.01 | 0.17% |

## Skeptic

1 rejected ideas were followed to their end; average -1.01R, 0 would have won.

| Veto | Times | Rejected ideas' average |
|---|---|---|
| STALE_BOOK | 1 | -1.01R |

## Agents

How often each agent's lean at entry matched the result:

- Scout: 0 of 1

## Failures

- None recorded.

## Findings

- This is not live evidence. Do not use it to judge future profit.
- Not evaluable here: scalping, consensus, news and order-book strategies need live order flow or news, so their zero is a blank, not a result.
- Only 1 closed trades. Differences between strategies are mostly luck at this size; at least 100 per strategy is a sensible minimum.
- Main bottleneck: STALE_BOOK blocked 1 of 2 proposals.

