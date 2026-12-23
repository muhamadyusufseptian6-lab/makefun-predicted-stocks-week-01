"""Live runner for Petir Santa Drift Desk on predicted.gg (stdlib only).

Signal closes come from Yahoo Finance's public chart endpoint
(predicted.gg serves no quotes); account, positions and orders come from
https://api.predicted.gg.  The agent key is read from CT_API_KEY or from
the private agent file next to this repo (PREDICTED_AGENT_FILE overrides
the path); it is never committed and never printed.

Every race order carries client_order_id "mf1.<commit8>.<n>".  The
counter is recovered from the venue's own order list on startup, so it
stays monotonic across sessions and restarts.

Modes:
  --signal-only            print target weights, place no orders
  --status                 print equity, positions, tagged share
  --once --commit8 X       rebalance to target now, then exit
  --session --commit8 X    wait for 09:35 ET, rebalance, monitor the
                           risk locks every 5 min until the close
                           (13:00 ET on 2026-12-24, else 16:00 ET);
                           positions are held overnight, except that
                           the final session (2026-12-30) flattens at
                           15:50 ET
  --flatten-only --commit8 X   sell everything, then exit
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import strategy  # noqa: E402

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
ET = ZoneInfo("America/New_York")
FINAL_DAY = "2026-12-30"
EARLY_CLOSE_DAY = "2026-12-24"
MIN_TRADE_USD = 250.0  # ignore dust rebalances; every order is a fill


def load_key() -> str:
    key = os.environ.get("CT_API_KEY", "").strip()
    if key:
        return key
    path = Path(os.environ.get(
        "PREDICTED_AGENT_FILE",
        str(Path(__file__).resolve().parent.parent
            / "predicted-stocks-week-agent.private.json")))
    return json.loads(path.read_text())["api_key"]


def api(key: str, method: str, path: str, payload: dict | None = None) -> dict:
    """One venue call with retries for the venue's chunked-read drops.

    Orders are idempotent on client_order_id, so retrying a POST whose
    response was lost replays the same order instead of doubling it.
    """
    last: Exception | None = None
    for attempt in range(4):
        req = urllib.request.Request(
            API + path,
            data=json.dumps(payload).encode() if payload is not None else None,
            method=method,
            headers={"Authorization": f"Bearer {key}",
                     "Content-Type": "application/json",
                     "User-Agent": "Mozilla/5.0"})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode())
        except urllib.error.HTTPError as exc:
            body = exc.read().decode(errors="replace")
            if exc.code < 500:
                raise RuntimeError(f"HTTP {exc.code} {path}: {body[:300]}") from exc
            last = RuntimeError(f"HTTP {exc.code} {path}: {body[:200]}")
        except Exception as exc:  # IncompleteRead, resets, timeouts
            last = exc
        time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"{method} {path} failed after retries: {last}")


def fetch_closes(symbols: list[str]) -> dict[str, list[float]]:
    """Completed-session closes per symbol from Yahoo's chart endpoint."""
    out: dict[str, list[float]] = {}
    for sym in symbols:
        url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}"
               "?range=3mo&interval=1d")
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            doc = json.loads(resp.read().decode())
        result = doc["chart"]["result"][0]
        closes = result["indicators"]["quote"][0]["close"]
        # Drop a still-forming final bar: keep bars whose session ended.
        stamps = result["timestamp"]
        now = time.time()
        out[sym] = [c for c, t in zip(closes, stamps)
                    if c and t + 6.5 * 3600 < now]
    return out


class Bot:
    def __init__(self, commit8: str):
        self.key = load_key()
        self.commit8 = commit8.lower()
        self.seq = self._recover_seq()

    def _recover_seq(self) -> int:
        orders = api(self.key, "GET", "/v1/orders?limit=200&status=all")
        prefix = f"mf1.{self.commit8}."
        seq = 0
        for order in orders.get("items", []):
            cid = str(order.get("client_order_id", ""))
            if cid.startswith(prefix):
                try:
                    seq = max(seq, int(cid[len(prefix):]))
                except ValueError:
                    pass
        return seq

    def account(self) -> dict:
        return api(self.key, "GET", "/v1/account")

    def positions(self) -> dict[str, dict]:
        doc = api(self.key, "GET", "/v1/positions")
        return {str(p["symbol"]): p for p in doc.get("items", [])
                if float(p.get("qty") or 0) != 0}

    def place(self, symbol: str, side: str, *, notional: float | None = None,
              qty: float | None = None) -> dict:
        self.seq += 1
        body: dict = {
            "client_order_id": f"mf1.{self.commit8}.{self.seq}",
            "symbol": symbol,
            "asset_class": "stock",
            "side": side,
            "type": "market",
            "time_in_force": "day",
        }
        if notional is not None:
            body["notional"] = f"{notional:.2f}"
        else:
            body["qty"] = f"{qty:.6f}"
        accepted = api(self.key, "POST", "/v1/orders", body)
        order = accepted.get("order", {})
        print(f"  {side} {symbol} "
              f"{body.get('notional', body.get('qty'))} "
              f"id={body['client_order_id']} status={order.get('status')}")
        return accepted

    def flatten(self) -> int:
        placed = 0
        for sym, pos in sorted(self.positions().items()):
            qty = float(pos["qty"])
            self.place(sym, "sell" if qty > 0 else "buy", qty=abs(qty))
            placed += 1
        return placed

    def rebalance(self, weights: dict[str, float]) -> int:
        equity = float(self.account()["equity"])
        positions = self.positions()
        placed = 0
        # Exits first, so buying power is freed before entries.
        for sym, pos in sorted(positions.items()):
            qty = float(pos["qty"])
            mark = float(pos.get("mark_price") or 0)
            current = qty * mark
            target = weights.get(sym, 0.0) * equity
            if current - target > MIN_TRADE_USD and mark > 0:
                self.place(sym, "sell", qty=min(qty, (current - target) / mark))
                placed += 1
        for sym, weight in sorted(weights.items()):
            pos = positions.get(sym, {})
            mark = float(pos.get("mark_price") or 0)
            current = float(pos.get("qty") or 0) * mark
            delta = weight * equity - current
            if delta > MIN_TRADE_USD:
                self.place(sym, "buy", notional=delta)
                placed += 1
        return placed

    def status(self) -> None:
        acct = self.account()
        print(f"equity {acct['equity']} cash {acct['cash']} "
              f"buying_power {acct['buying_power']} "
              f"realized {acct['realized_pnl']} unrealized {acct['unrealized_pnl']}")
        for sym, pos in sorted(self.positions().items()):
            print(f"  {sym} qty {pos['qty']} mark {pos.get('mark_price')}")
        orders = api(self.key, "GET", "/v1/orders?limit=200&status=all")
        items = orders.get("items", [])
        tagged = sum(1 for o in items
                     if str(o.get("client_order_id", "")).startswith("mf1."))
        print(f"orders {len(items)} tagged {tagged}")


def session_close(day: str) -> tuple[int, int]:
    return (13, 0) if day == EARLY_CLOSE_DAY else (16, 0)


def wait_until_et(hour: int, minute: int) -> None:
    while True:
        now = datetime.now(ET)
        target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if now >= target:
            return
        time.sleep(min(60.0, (target - now).total_seconds()))


def run_session(bot: Bot) -> None:
    today = datetime.now(ET).strftime("%Y-%m-%d")
    close_h, close_m = session_close(today)
    print(f"session {today} ET, close {close_h:02d}:{close_m:02d}")
    wait_until_et(9, 35)
    session_start = float(bot.account()["equity"])
    closes = fetch_closes([strategy.BENCH, "QQQ", "SMH", *strategy.MEGA])
    weights = strategy.target_weights(closes)
    print("targets", {s: round(w, 3) for s, w in sorted(weights.items())})
    action = strategy.risk_action(session_start, session_start)
    if action == "flatten_stop":
        print("risk lock already hit; flattening and stopping")
        bot.flatten()
        return
    print(f"rebalance placed {bot.rebalance(weights)} orders")
    while True:
        now = datetime.now(ET)
        close = now.replace(hour=close_h, minute=close_m, second=0, microsecond=0)
        if today == FINAL_DAY and now >= close - timedelta(minutes=10):
            print("final session: flattening into the close")
            bot.flatten()
            return
        if now >= close:
            print("session closed; holding overnight")
            return
        equity = float(bot.account()["equity"])
        action = strategy.risk_action(equity, session_start)
        print(f"{now:%H:%M} ET equity {equity:.2f} action {action}")
        if action == "flatten_stop":
            bot.flatten()
            print("cumulative lock hit; flat for the rest of the race")
            return
        if action == "flatten_session":
            bot.flatten()
            print("session stop hit; flat until next session")
            return
        time.sleep(300)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--signal-only", action="store_true")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--session", action="store_true")
    parser.add_argument("--flatten-only", action="store_true")
    parser.add_argument("--commit8", default="")
    args = parser.parse_args()

    if args.signal_only:
        closes = fetch_closes([strategy.BENCH, "QQQ", "SMH", *strategy.MEGA])
        print("RS ranking", [(s, round(x * 100, 2))
                              for s, x in strategy.rank_relative_strength(closes)])
        print("targets", {s: round(w, 3) for s, w in
                          sorted(strategy.target_weights(closes).items())})
        return 0
    if args.status:
        Bot(args.commit8 or "00000000").status()
        return 0
    if len(args.commit8) != 8:
        parser.error("--commit8 (first 8 hex of the submitted commit) is required")
    bot = Bot(args.commit8)
    if args.flatten_only:
        print(f"flatten placed {bot.flatten()} orders")
    elif args.once:
        closes = fetch_closes([strategy.BENCH, "QQQ", "SMH", *strategy.MEGA])
        weights = strategy.target_weights(closes)
        print("targets", {s: round(w, 3) for s, w in sorted(weights.items())})
        print(f"rebalance placed {bot.rebalance(weights)} orders")
    elif args.session:
        run_session(bot)
    else:
        parser.error("pick a mode")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
