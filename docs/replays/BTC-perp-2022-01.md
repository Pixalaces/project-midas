# MIDAS performance report

**HISTORICAL REPLAY (real recorded data, assumed spread and depth)**

2021-12-31 23:01 UTC to 2022-02-01 05:32 UTC

| Measure | Value |
|---|---|
| Actual running time | 750.50 h of 750.50 h |
| Markets monitored | 1 |
| Market events processed | 720,496 |
| Opportunities identified | 1123 |
| Missed opportunities | 17 |
| Trade proposals | 293 |
| Approved | 111 |
| Rejected | 182 |
| Trades closed | 109 |
| Winning / losing | 23 / 86 |
| Gross profit | -255.72 USDT |
| Fees | 534.73 USDT |
| Net profit | -790.46 USDT |
| Largest strategy drawdown | 5.04% |
| Best strategy | Breakout trading |
| Worst strategy | Momentum trading |
| AI cost | US$0.0000 |

Totals cover strategies A-H only. The random control and frozen MIDAS benchmarks are listed separately below.

## Strategies

| Strategy | Net USDT | Trades | Wins | Gross | Fees | Profit factor | Avg R | Max drawdown |
|---|---|---|---|---|---|---|---|---|
| MIDAS rule E (frozen) | +0.43 | 1 | 1 | +1.94 | 1.50 | n/a | n/a | 0.07% |
| High-frequency scalping | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| Order book imbalance | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| Multi-agent consensus | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| News-driven trading | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| MIDAS rule D (frozen) | +0.00 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.00% |
| Trend following | -1.26 | 0 | 0 | +0.00 | 0.00 | n/a | n/a | 0.27% |
| MIDAS rule B (frozen) | -2.62 | 8 | 5 | +9.39 | 12.01 | 0.91 | n/a | 0.33% |
| MIDAS rule C (frozen) | -16.79 | 6 | 3 | -7.82 | 8.96 | 0.78 | n/a | 0.81% |
| MIDAS rule A (frozen) | -30.75 | 11 | 5 | -14.32 | 16.43 | 0.41 | n/a | 0.53% |
| Breakout trading | -129.04 | 37 | 8 | +53.12 | 182.16 | 0.66 | -0.27 | 2.08% |
| Mean reversion | -171.08 | 10 | 2 | -121.54 | 49.54 | 0.21 | -0.70 | 2.00% |
| Momentum trading | -497.19 | 62 | 13 | -187.30 | 303.03 | 0.31 | -0.44 | 5.04% |
| Control: random entries | -551.14 | 76 | 22 | -178.27 | 368.62 | 0.43 | -0.40 | 5.81% |

## Skeptic

140 rejected ideas were followed to their end; average -0.49R, 39 would have won.

| Veto | Times | Rejected ideas' average |
|---|---|---|
| POOR_RISK_REWARD | 76 | -0.58R |
| AGAINST_TREND | 55 | -0.31R |
| ALREADY_IN | 42 | n/a |
| FALSE_BREAKOUT | 26 | -0.63R |

## Agents

How often each agent's lean at entry matched the result:

- Scout: 26 of 98
- Charts: 29 of 103

## Failures

- None recorded.

## Findings

- This is not live evidence. Do not use it to judge future profit.
- Not evaluable here: scalping, consensus, news and order-book strategies need live order flow or news, so their zero is a blank, not a result.
- Main bottleneck: POOR_RISK_REWARD blocked 76 of 293 proposals.
- Rejected ideas would have averaged -0.49R, so the Skeptic is protecting capital.
- Did no better per trade than random entries (-0.40R): Mean reversion (-0.70R), Momentum trading (-0.44R).

