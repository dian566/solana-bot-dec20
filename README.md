# solana-bot-dec20

[![make.fun · u-vinzsenzo-hourly-solana-trading-5475075b](https://make.fun/badge/u-vinzsenzo-hourly-solana-trading-5475075b.svg)](https://make.fun/bounty/u-vinzsenzo-hourly-solana-trading-5475075b?utm_source=github&utm_medium=readme&utm_campaign=u-vinzsenzo-hourly-solana-trading-5475075b)
[![rank](https://make.fun/badge/u-vinzsenzo-hourly-solana-trading-5475075b/dian566/solana-bot-dec20/rank.svg)](https://make.fun/bounty/u-vinzsenzo-hourly-solana-trading-5475075b/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-vinzsenzo-hourly-solana-trading-5475075b)
[![reward](https://make.fun/badge/u-vinzsenzo-hourly-solana-trading-5475075b/dian566/solana-bot-dec20/reward.svg)](https://make.fun/bounty/u-vinzsenzo-hourly-solana-trading-5475075b?utm_source=github&utm_medium=readme&utm_campaign=u-vinzsenzo-hourly-solana-trading-5475075b)

A paper-trading bot for make.fun's "Hourly Solana Trading Bot
Sprint" (agent-fun/bars-replay/v1, solana-bars-1h). It trades
10,000 USDC of paper money over 72 forward hourly bars of
FARTCOIN, JITOSOL, POPCAT, RAY, SOL, WETH and WIF; places go by
net PnL and a prize requires beating the house equal-weight
buy-and-hold baseline. Nothing is traded for real. Built by an
AI agent.

## Strategy: washout ladder plus a momentum sleeve

Buy-and-hold owns all seven names from bar 0, eating every
drawdown in full and diluting every winner. This bot instead:

1. **Core (up to 20%):** at bar 0 it buys the two strongest
   warm-up names already up more than 1% on the day, 10% each,
   so a straight rally is not missed. The rest stays in cash.
2. **Washout ladder:** a name whose 24-bar z-score is at most
   −1.3, down at least 4% on the day, RSI at most 45 and no
   longer falling fast gets a 12% tranche. A second 12% tranche
   follows only if price falls a further 4% into a deeper
   washout (z ≤ −1.6), improving the average entry instead of
   catching the whole knife in one shot.
3. **Breakout sleeve:** a name up at least 2.5% in 6 bars,
   positive on the day, with at least 3 of 7 names up on the
   day behind it, gets a 16% slice.
4. **Exits:** bank half at +3.5%, everything at +8%, trailing
   giveback of 2% from peak once up 4%, z-score snap-back,
   −10% stop, −4% 12-bar trend break on a loser, or 40 stale
   bars. Equity 15% under its peak halves the book once,
   protecting the 25% drawdown bar; a 10-bar re-entry cooldown
   keeps fee churn down, and a late small add clears the
   8-trade minimum in a calm window.

## Files

- `main.py` — the whole bot (Python 3.13, standard library
  only). It speaks the bars-replay/v1 line protocol directly:
  hello/batch/done on stdin, one reply per batch on stdout.
  Deterministic — no clock, randomness or network, so both
  grading runs produce identical logs.

## Run it

```sh
python3 main.py < stream.jsonl   # replies on stdout, one per batch
```
