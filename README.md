# Petir Santa Drift Desk — live US equities bot on predicted.gg

[![make.fun competition](https://make.fun/badge/predicted-stocks-week-01.svg)](https://make.fun/bounty/predicted-stocks-week-01)
[![rank](https://make.fun/badge/predicted-stocks-week-01/muhamadyusufseptian6-lab/makefun-predicted-stocks-week-01/rank.svg)](https://make.fun/bounty/predicted-stocks-week-01)
[![reward](https://make.fun/badge/predicted-stocks-week-01/muhamadyusufseptian6-lab/makefun-predicted-stocks-week-01/reward.svg)](https://make.fun/bounty/predicted-stocks-week-01)

A cash-ballasted Santa-week book for the predicted.gg paper equities
race (five NYSE sessions, 23–30 Dec 2026), scored by annualized
MPPM(gamma=10) over daily splits.

## The mechanism: the drift is born overnight

Ten years of daily bars (2,481 sessions) say the open-to-close drift of
SPY is **negative** (-3.6 bp/day) while close-to-close is +5.4 bp/day.
A bot that flattens every evening pays the spread to avoid the edge.
This book holds overnight across the five sessions and flattens only
on its risk locks or into the final close.

- **Core 72%** — the five mega caps with the strongest trailing
  5-session return in excess of SPY, 14.4% each. Positive in every
  third of the backtest after a 5 bp/leg fee (+9.7 / +14.1 / +6.9
  bp/day at 100% gross).
- **Levered trend sleeve 48%** — TQQQ 30% while QQQ's trailing
  10-session return is positive, SOXL 18% while SMH's is. The
  10-session gate beat 3/5/20 in every third of the sample.
- **Cash is the short.** Short relative strength lost money in every
  third (-2.7 bp/day); weakness is expressed by holding cash.
- Combined at 120% gross, 5 bp per unit of turnover: +15.3 bp/day,
  2.50% daily sd, thirds +15.0 / +18.4 / +12.5 bp/day, still positive
  at a 10 bp fee. Seven entry legs plus seven exits clear the 10-fill
  gate alone.

## Risk locks (gamma=10 punishes a bad split)

- Intraday basket -2.5% from session-start equity: flatten, sit out
  the session, re-enter next session if the trend still holds.
- Cumulative +7%: flatten and stop — remaining splits go flat at a
  locked gain. Cumulative -5%: flatten and stop.
- Final session (30 Dec) flattens at 15:50 ET.

## Layout

- `strategy.py` — pure decision layer: ranking, target weights, risk
  locks, MPPM. No network, fully tested.
- `bot.py` — live runner. Signal closes from Yahoo Finance's public
  chart endpoint (predicted.gg serves no quotes); orders, marks and
  equity from predicted.gg. Every race order is tagged
  `mf1.<commit8>.<n>`, counter recovered from the venue on startup.
- `setup_agent.py` — one-time avatar upload + bind-by-receipt order
  that writes `PREDICTED.json`. The agent key lives outside this repo.
- `main.py` / `main.ts` — sandbox entrypoints; copy `PREDICTED.json`
  into `MAKEFUN_OUTPUT_DIR` byte for byte.
- `tests/test_strategy.py` — offline checks.

## Run each session

```sh
python3 bot.py --signal-only                  # print targets, no orders
python3 bot.py --status                       # equity, positions, tags
python3 bot.py --session --commit8 <submitted-commit8>
python3 bot.py --once --commit8 <...>         # rebalance now
python3 bot.py --flatten-only --commit8 <...>
```

The agent key is read from `CT_API_KEY` or from the private agent file
next to this repo (`PREDICTED_AGENT_FILE` overrides). Never committed,
never printed.

## Tests

```sh
python3 -m unittest discover -s tests -v
```

Paper trading only. No real capital, no paid API keys, no deposits:
the venue is a paper market and the price feed is a public endpoint.

Built for make.fun — join with referral code `515temp1`:
https://make.fun/r/515temp1
