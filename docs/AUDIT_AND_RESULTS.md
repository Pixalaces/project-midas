# Audit, results and costs (23 December 2026)

## 1. Existing system

No earlier MIDAS code was available. The hourly rules A-E are rebuilt from their written specification as frozen benchmarks and pass its three regression tests. The Lofty strategies are not included: no code or description was available.

## 2. The video

A 59-second TikTok by @ashtonv.ai. Useful ideas kept: separate roles, a group chat, and a Skeptic able to block a trade (its example fails a trade for 1.4:1 reward to risk and a stop placed where everyone else's is; both checks exist here).

It is not evidence of profit. The $87 to $8,391 in 18 hours claim is labelled "self-reported" on screen, other panels are labelled "example", and it ends by asking for a comment to receive the setup. That gain would be about 96 times the stake.

## 3. What was tested, and what was not

| Item | Status |
|---|---|
| Automated tests | 39 passed |
| Full app against a fake exchange, including cut connections, a hard kill and restart | Passed |
| Processing speed | 0.013 ms median, 0.020 ms P95, 0.033 ms P99 per message; about 78,000 messages a second |
| Historical replay on real data | Done, below |
| **Live exchange connection** | **Not tested.** The build workspace blocks exchange sites |
| **Docker image build** | **Not tested.** Docker Hub is blocked in the build workspace |
| **News, sentiment, Telegram and AI against the real services** | **Not tested** |
| **18-hour live test** | **Not run.** Starts by itself on the first live data |

Processing speed is measured inside the program with generated messages. It excludes the internet, which will dominate at tens to hundreds of milliseconds. Faster languages or servers would not help strategies that hold for minutes to days.

## 4. Historical replay (real prices, assumed spread and depth)

BTC perpetual, 1-minute bars, 31 Dec 2021 to 1 Feb 2022, 750 hours, a falling market:

| Strategy | Net USDT | Trades | Wins | Before fees | Fees | Avg R |
|---|---|---|---|---|---|---|
| Breakout | -129.04 | 37 | 8 | +53.12 | 182.16 | -0.27 |
| Mean reversion | -171.08 | 10 | 2 | -121.54 | 49.54 | -0.70 |
| Momentum | -497.19 | 62 | 13 | -187.30 | 303.03 | -0.44 |
| Trend following | -1.26 | 0 closed | | | | |
| Control: random entries | -551.14 | 76 | 22 | -178.27 | 368.62 | -0.40 |
| MIDAS rule A | -30.75 | 11 | 5 | -14.32 | 16.43 | |
| MIDAS rule B | -2.62 | 8 | 5 | +9.39 | 12.01 | |
| MIDAS rule C | -16.79 | 6 | 3 | -7.82 | 8.96 | |
| MIDAS rule E | +0.43 | 1 | 1 | +1.94 | 1.50 | |

MIDAS rules use 500 USDT per trade against up to 2,500 for the desk, so compare them per dollar traded, not in total.

**No strategy has shown an edge.** Per trade, Momentum and Mean reversion did worse than random entries. Breakout did better than random but fees ate it.

Scalping, news, consensus and order-book strategies cannot be judged from this data. Their zeros are blanks.

Rejected ideas followed to the end averaged -0.49R (140 ideas), so the Skeptic was saving money in this sample.

Four shorter trade-by-trade replays (ETH, APE, PEPE and one file whose coin is not named) produced 8 closed desk trades in total, 1 of them a win. Too few to mean anything. On PEPE all five ideas were rejected because one price tick is about 11 bps.

**Strategy lab:** 56 variants of B, C, D and G were tried on the BTC month. All were rejected, and the final holdout was never opened.

Limits: one coin and one bearish month for the main test, perpetual prices standing in for spot, and assumed 1 bp spread.

Sources: BTC and ETH files from the nautilus_trader repository; the others from the freqtrade repository's test data. The data files are not redistributed here.

## 5. Where I disagree with the brief

1. **Scalping and order-book trading will probably lose.** A round trip costs about 20 bps in fees. A move over seconds to minutes is usually smaller. Speed does not fix this; lower fees would.
2. **18 hours proves the plumbing, not the profit.** Judge strategies after at least 100 trades each, over weeks.
3. **Six LLM agents would be slower, dearer and harder to verify.** Here they are code with an optional AI reader.
4. **Eight strategies compete, so one will look good by luck.** Compare with the random control before believing a leader.

## 6. Running cost

| Item | US$ per month |
|---|---|
| DigitalOcean server, 1 GB, Sydney | 6.00 |
| Market data, news, dashboard address and HTTPS | 0 |
| Optional AI headline reading, capped at 0.50 a day | 0 to 15 |

Memory was 56 MB in a short run with 8 markets, so 1 GB leaves plenty of room.
