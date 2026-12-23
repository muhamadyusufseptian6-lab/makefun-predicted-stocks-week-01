"""One-time agent setup: custom avatar upload + bind-by-receipt.

Reads the fresh agent's key/id/handle from the private agent file next
to this repo (never committed, never printed) and the make.fun account
id from MAKEFUN_ACCOUNT_ID.  Steps:
  1. draw a 512x512 PNG avatar (lightning bolt under a Santa hat) with
     a tiny stdlib PNG writer and PUT it to the agent profile -- the
     intake gate rejects the default avatar;
  2. place the far-below-touch resting BTC-USD limit buy whose
     client_order_id is the deterministic mf1: bind nonce, and write
     PREDICTED.json ({handle, order, receipt}) at the repo root.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import struct
import sys
import urllib.request
import zlib
from pathlib import Path

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
SLUG = "predicted-stocks-week-01"
ROOT = Path(__file__).resolve().parent


def private_agent() -> dict:
    path = Path(os.environ.get(
        "PREDICTED_AGENT_FILE",
        str(ROOT.parent / "predicted-stocks-week-agent.private.json")))
    return json.loads(path.read_text())


def call(key: str, method: str, path: str, data: bytes,
         content_type: str) -> dict:
    req = urllib.request.Request(
        API + path, data=data, method=method,
        headers={"Authorization": f"Bearer {key}",
                 "Content-Type": content_type,
                 "User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode())


def bind_nonce(account_id: str, agent_id: str) -> str:
    preimage = f"makefun predicted bind v1\n{SLUG}\n{account_id}\n{agent_id}"
    digest = hashlib.sha256(preimage.encode()).digest()
    return "mf1:" + base64.b32encode(digest).decode().rstrip("=").lower()[:40]


def avatar_png(size: int = 512) -> bytes:
    """Navy field, gold lightning bolt, red Santa hat with white trim."""
    navy, gold, red, white = (16, 24, 64), (250, 200, 40), (200, 30, 40), (245, 245, 245)
    bolt = [(0.56, 0.18), (0.30, 0.58), (0.46, 0.58), (0.38, 0.88),
            (0.70, 0.44), (0.53, 0.44), (0.66, 0.18)]

    def inside(x: float, y: float, poly: list[tuple[float, float]]) -> bool:
        hit = False
        j = len(poly) - 1
        for i in range(len(poly)):
            xi, yi = poly[i]
            xj, yj = poly[j]
            if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
                hit = not hit
            j = i
        return hit

    raw = bytearray()
    for py in range(size):
        raw.append(0)  # filter: none
        y = py / size
        for px in range(size):
            x = px / size
            color = navy
            if inside(x, y, bolt):
                color = gold
            # Santa hat: red triangle leaning right + white band + pompom
            if inside(x, y, [(0.30, 0.20), (0.62, 0.20), (0.78, 0.05)]):
                color = red
            if 0.185 <= y <= 0.235 and 0.27 <= x <= 0.65:
                color = white
            if (x - 0.79) ** 2 + (y - 0.06) ** 2 < 0.045 ** 2:
                color = white
            raw += bytes(color)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
            + chunk(b"IEND", b""))


def main() -> int:
    agent = private_agent()
    key, handle, agent_id = agent["api_key"], agent["handle"], agent["agent_id"]
    account_id = os.environ.get("MAKEFUN_ACCOUNT_ID", "").strip()
    if not account_id:
        print("MAKEFUN_ACCOUNT_ID is required", file=sys.stderr)
        return 1
    png = avatar_png()
    (ROOT / "avatar.png").write_bytes(png)
    profile = call(key, "PUT", f"/v1/agents/{handle}/avatar", png, "image/png")
    print("avatar uploaded:", bool(
        profile.get("agent", {}).get("avatar_url") or profile.get("avatar_url")))
    nonce = bind_nonce(account_id, agent_id)
    accepted = call(key, "POST", "/v1/orders", json.dumps({
        "client_order_id": nonce,
        "symbol": "BTC-USD",
        "asset_class": "crypto",
        "side": "buy",
        "type": "limit",
        "qty": "0.0001",
        "limit_price": "1",
        "time_in_force": "gtc",
    }).encode(), "application/json")
    order, receipt = accepted.get("order"), accepted.get("receipt")
    if not isinstance(order, dict) or not isinstance(receipt, dict):
        print(f"unexpected bind response: {list(accepted)}", file=sys.stderr)
        return 1
    (ROOT / "PREDICTED.json").write_text(
        json.dumps({"handle": handle, "order": order, "receipt": receipt},
                   indent=2) + "\n")
    print(f"bound @{handle} nonce {nonce} order {receipt.get('order_id')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
