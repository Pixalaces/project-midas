# Project MIDAS: six-agent paper-trading desk

Simulated money only. The package contains no exchange login, API key field, signing code or order endpoint, and a test enforces that.

## Run it

**On a server (recommended):** see `deploy/cloud-init.sh`. Ubuntu 24.04, 1 GB RAM is enough. It installs Docker, HTTPS, automatic restarts and automatic updates whose tests must pass.

**On a PC with Docker:**

1. Copy `.env.example` to `.env` and set `MIDAS_SETUP_CODE` to a long random value.
2. `docker compose up -d --build`
3. Open http://127.0.0.1:8090, enter the code and choose a password.

**Without Docker (Python 3.12+):** `pip install -r requirements.txt`, set `MIDAS_SETUP_CODE`, then `python -m midas run`.

The PC must stay awake for the 18-hour test. Sleep shows up as an interruption, and does not count as running time.

## Commands

| Command | Purpose |
|---|---|
| `python -m midas run` | Live paper desk and dashboard |
| `python -m midas report --hours 18` | Report from recorded data |
| `python -m midas replay --bars BTCUSDT=file.csv` | Historical replay, 1-minute bars |
| `python -m midas replay --trades BTCUSDT=file.zip` | Replay of a Binance aggTrades file |
| `python -m midas lab --db data/live.db --symbols BTCUSDT,ETHUSDT` | Walk-forward test of new variants |
| `python -m midas promote <id>` | Run a validated version beside the original |
| `python -m midas bench` | Processing speed on this machine |
| `python -m pytest -q` | Test suite |

## How a trade happens

1. **Scout** watches every USDT market's price each second, and 24 markets trade by trade with order books.
2. A strategy's rules fire. **Charts** turns that into entry, stop, targets, holding time and return after costs.
3. **News** and **Sentiment** vote, or abstain if they have no data.
4. **Skeptic** runs its checks. Passing issues a single-use ticket bound to that exact order.
5. **Chief** decides. The broker refuses any entry without a valid ticket, so no code path overrides a veto.
6. The order waits 250 ms, then fills against the visible book, taking at most half of displayed size. It may fill partly or not at all.
7. On closing, the result is reviewed. Rejected ideas are followed to their end too, to test whether the Skeptic helps.

Time-critical work is ordinary code. AI is optional: it only labels headline direction, runs under a daily budget, and cannot confirm news, size or approve anything.

## Design choices to know about

- **Long only.** Spot trading without leverage has no short side. SELL means taking profit at a target; EXIT means closing.
- **Strategy Z** enters at random. A strategy that cannot beat it has shown no skill.
- **MIDAS rules A-E** run unchanged with their own rules: no stop loss and a fixed cost formula. The six-agent limits do not apply to them.
- **Fees** default to 10 bps per side. Check your own tier and set `MIDAS_TAKER_FEE_BPS`.
- **AI prices** in `config.py` are assumptions. Set them from the current price list before relying on the cost meter.

## Layout

`engine.py` core, `agents.py` officers, `strategies.py` A-H and Z, `broker.py` fills, `benchmark.py` MIDAS A-E, `feed.py` exchange data, `intel.py` news and sentiment, `learning.py` reviews, `lab.py` validation, `report.py`, `server.py` and `web/` dashboard.
