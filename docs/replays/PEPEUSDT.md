# MIDAS performance report

**HISTORICAL REPLAY (real recorded data, assumed spread and depth)**

2024-10-27 00:00 UTC to 2024-10-27 23:59 UTC

| Measure | Value |
|---|---|
| Actual running time | 23.98 h of 23.98 h |
| Markets monitored | 1 |
| Market events processed | 114,458 |
| Opportunities identified | 27 |
| Missed opportunities | 0 |
| Trade proposals | 5 |
| Approved | 0 |
| Rejected | 5 |
| Trades closed | 0 |
| Winning / losing | 0 / 0 |
| Gross profit | +0.00 USDT |
| Fees | 0.00 USDT |
| Net profit | +0.00 USDT |
| Largest strategy drawdown | 0.00% |
| Best strategy | n/a |
| Worst strategy | n/a |
| AI cost | US$0.0000 |

Totals cover strategies A-H only. The random control and frozen MIDAS benchmarks are listed separately below.

## Strategies

| Strategy | Net USDT | Trades | Wins | Gross | Fees | Profit factor | Avg R | Max drawdown |
|---|---|---|---|---|---|---|---|---|
| Trend following | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| Momentum trading | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| MIDAS rule A (frozen) | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| High-frequency scalping | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| Multi-agent consensus | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| MIDAS rule C (frozen) | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| Control: random entries | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| Order book imbalance | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| News-driven trading | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| MIDAS rule B (frozen) | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| MIDAS rule D (frozen) | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| MIDAS rule E (frozen) | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| Mean reversion | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| Breakout trading | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |

## Skeptic

4 rejected ideas were followed to their end; average -0.70R, 1 would have won.

| Veto | Times | Rejected ideas' average |
|---|---|---|
| WIDE_SPREAD | 5 | -1.04R |
| STALE_BOOK | 2 | -0.36R |

## Agents

How often each agent's lean at entry matched the result:

- No closed trades with agent opinions.

## Failures

- None recorded.

## Findings

- This is not live evidence. Do not use it to judge future profit.
- Not evaluable here: scalping, consensus, news and order-book strategies need live order flow or news, so their zero is a blank, not a result.
- Only 0 closed trades. Differences between strategies are mostly luck at this size; at least 100 per strategy is a sensible minimum.
- Main bottleneck: WIDE_SPREAD blocked 5 of 5 proposals.

