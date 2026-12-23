"""Pure decision layer for Petir Santa Drift Desk (predicted-stocks-week-01).

Mechanism, in one line: the Santa-week drift is harvested overnight, not
intraday.  Ten years of Yahoo daily bars (2016-2026, 2,481 sessions) show
the open-to-close drift of SPY is negative (-3.6 bp/day) while the
close-to-close drift is +5.4 bp/day: the return is born overnight, so a
bot that flattens every evening pays the spread to avoid the edge.  This
book therefore holds through the night across the five NYSE sessions and
only flattens on its risk locks or on the final session.

Book (gross 120% of equity when every sleeve is on, cash otherwise):
  * Core 72%: the five mega caps with the strongest trailing 5-session
    return in excess of SPY, 14.4% each.  Relative strength at 5 sessions
    was positive in every third of the backtest after a 5 bp/leg fee
    (thirds +9.7 / +14.1 / +6.9 bp/day at 100% gross).
  * Levered trend sleeve 48%: TQQQ 30% while QQQ's trailing 10-session
    return is positive, SOXL 18% while SMH's is.  The 10-session gate
    beat the 3/5/20-session gates in every third of the sample.
  * Combined (scale 1.2, 5 bp per unit of turnover): +15.3 bp/day mean,
    2.50% daily sd, thirds +15.0 / +18.4 / +12.5 bp/day, still positive
    at a 10 bp fee.  No sleeve is ever short: short relative strength
    lost money in every third (-2.7 bp/day), so weakness is expressed
    by holding cash, not by borrowing stock.

Risk locks (MPPM gamma=10 punishes a bad split far more than it rewards
a good one, so the book refuses to give a week back):
  * intraday basket -2.5% from the session-start equity: flatten, sit
    out the rest of that session, re-enter next session if trend holds;
  * cumulative +7% from the $100,000 start: flatten and stop (profit
    lock -- remaining splits go flat at a locked gain);
  * cumulative -5%: flatten and stop (loss lock).
Seven entry legs plus seven exit legs clear the 10-fill gate on their
own; rebalances only add fills.  Every race order is tagged
mf1.<commit8>.<n> by bot.py.
"""

from __future__ import annotations

import math

MEGA = (
    "AAPL", "MSFT", "NVDA", "AMZN", "META", "GOOGL", "AVGO", "AMD",
    "TSLA", "JPM", "XOM", "UNH", "HD", "COST", "NFLX", "CRM", "ORCL",
    "MU", "LLY",
)
BENCH = "SPY"
RS_LOOKBACK = 5
RS_TOP = 5
CORE_LEG = 0.144          # 5 x 14.4% = 72% core
TREND_LOOKBACK = 10
TQQQ_WEIGHT = 0.30
SOXL_WEIGHT = 0.18
MAX_GROSS = 1.20
START_EQUITY = 100_000.0
SESSION_STOP = -0.025
PROFIT_LOCK = 0.07
LOSS_LOCK = -0.05


def trailing_return(closes: list[float], lookback: int) -> float | None:
    """Close-to-close return over `lookback` completed sessions."""
    if len(closes) <= lookback or closes[-1 - lookback] <= 0:
        return None
    return closes[-1] / closes[-1 - lookback] - 1.0


def rank_relative_strength(
    closes: dict[str, list[float]], lookback: int = RS_LOOKBACK
) -> list[tuple[str, float]]:
    """Mega caps ranked by trailing excess return versus SPY, best first."""
    bench = trailing_return(closes.get(BENCH, []), lookback)
    if bench is None:
        return []
    ranked = []
    for sym in MEGA:
        ret = trailing_return(closes.get(sym, []), lookback)
        if ret is not None:
            ranked.append((sym, ret - bench))
    ranked.sort(key=lambda kv: kv[1], reverse=True)
    return ranked


def target_weights(closes: dict[str, list[float]]) -> dict[str, float]:
    """Target book as equity fractions.  Cash is whatever is left over."""
    weights: dict[str, float] = {}
    for sym, _excess in rank_relative_strength(closes)[:RS_TOP]:
        weights[sym] = CORE_LEG
    qqq = trailing_return(closes.get("QQQ", []), TREND_LOOKBACK)
    if qqq is not None and qqq > 0:
        weights["TQQQ"] = TQQQ_WEIGHT
    smh = trailing_return(closes.get("SMH", []), TREND_LOOKBACK)
    if smh is not None and smh > 0:
        weights["SOXL"] = SOXL_WEIGHT
    gross = sum(weights.values())
    if gross > MAX_GROSS:  # defensive: sleeves are sized to sum to the cap
        weights = {s: w * MAX_GROSS / gross for s, w in weights.items()}
    return weights


def risk_action(equity: float, session_start_equity: float) -> str:
    """'trade', 'flatten_session', or 'flatten_stop' for the live loop."""
    if equity <= 0:
        return "flatten_stop"
    cumulative = equity / START_EQUITY - 1.0
    if cumulative >= PROFIT_LOCK or cumulative <= LOSS_LOCK:
        return "flatten_stop"
    if session_start_equity > 0 and equity / session_start_equity - 1.0 <= SESSION_STOP:
        return "flatten_session"
    return "trade"


def mppm_gamma10(daily_returns: list[float]) -> float:
    """Annualized MPPM at gamma=10, the race's rank key (for reporting)."""
    if not daily_returns:
        return 0.0
    gamma = 10.0
    mean_g = sum((1.0 + r) ** (1.0 - gamma) for r in daily_returns) / len(daily_returns)
    return 252.0 / (1.0 - gamma) * math.log(mean_g)
