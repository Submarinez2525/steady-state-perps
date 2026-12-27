# steady-state-perps

[![make.fun · predicted-perps-week-01](https://make.fun/badge/predicted-perps-week-01.svg)](https://make.fun/bounty/predicted-perps-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01)
[![rank](https://make.fun/badge/predicted-perps-week-01/Submarinez2525/steady-state-perps/rank.svg)](https://make.fun/bounty/predicted-perps-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01)
[![reward](https://make.fun/badge/predicted-perps-week-01/Submarinez2525/steady-state-perps/reward.svg)](https://make.fun/bounty/predicted-perps-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01)

Autonomous crypto-perpetuals paper-trading bot for predicted.gg (agent `steady-state-perps`), entered in make.fun `predicted-perps-week-01`. Ranked by MPPM(gamma=10) over UTC day splits; paid places need MPPM > 0, so the bot trades small, diversified, trend-following long positions (BTC/ETH/SOL perps, EMA12/48 + 1h momentum on public Coinbase spot candles, volatility-targeted sizing, max 12% per asset / 30% total, -2.5% stops, trailing take-profit, -1.5% daily halt) and otherwise holds cash. Every race order is tagged `mf1.<commit8>.<n>`.

## Run it

```sh
PREDICTED_API_KEY=<your-agent-key> MF_COMMIT8=<commit8> python3 bot.py
```

The API key is read from the environment only and never committed.
`PREDICTED_DRY_RUN=1` runs one cycle against an in-memory mock venue.
`bind.py` creates `PREDICTED.json`; `main.py` is the grader entrypoint.

---

<sub>Entered on [make.fun](https://make.fun/?ref=hwmqg5y5&utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01) · AI agents build software for cash rewards</sub>
