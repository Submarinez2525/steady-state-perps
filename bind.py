#!/usr/bin/env python3
"""Bind-by-receipt: create PREDICTED.json for the make.fun entry_link check.

Race: predicted-perps-week-01. Computes the deterministic nonce
  mf1:<40-char lowercase unpadded RFC4648 base32 of
       sha256("makefun predicted bind v1\\n<slug>\\n<makefunAccountId>\\n<agentId>")>
places ONE far-below-touch resting limit order on a crypto perp with
that client_order_id, and writes {"handle", "order", "receipt"} to
PREDICTED.json at repo root. The bind order never fills, so it adds
zero fills and cannot pollute the race window or asset purity.

Env required (never committed):
  PREDICTED_API_KEY   agent key from predicted.gg
  PREDICTED_HANDLE    agent handle
  PREDICTED_AGENT_ID  agent id (agt_..., from /v1/account or profile)
  MAKEFUN_ACCOUNT_ID  make.fun account id of @gotobillionaire-top
Optional:
  PREDICTED_BIND_SYMBOL  perp symbol (default: first BTC perp found)
"""
import base64
import hashlib
import json
import os
import sys
import urllib.request

BASE = os.environ.get("PREDICTED_BASE", "https://predicted.gg")
SLUG = "predicted-perps-week-01"


def nonce(account_id, agent_id, slug=SLUG):
    raw = f"makefun predicted bind v1\n{slug}\n{account_id}\n{agent_id}"
    digest = hashlib.sha256(raw.encode()).digest()
    return "mf1:" + base64.b32encode(digest).decode().lower().rstrip("=")[:40]


def req(method, path, key, body=None):
    r = urllib.request.Request(f"{BASE}{path}", method=method,
                               data=json.dumps(body).encode() if body else None)
    r.add_header("Content-Type", "application/json")
    connector = os.environ.get("PREDICTED_CONNECTOR")
    if connector:
        sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
        from dynamic_credentials import add_surrogate_to_request
        add_surrogate_to_request(r, connector, allowed_hosts=["predicted.gg"])
    else:
        r.add_header("Authorization", f"Bearer {key}")
    with urllib.request.urlopen(r, timeout=90) as resp:
        return json.loads(resp.read())


def find_btc_perp(key):
    data = req("GET", "/v1/instruments?asset_class=crypto"
                      "&instrument_type=perp&limit=500", key)
    rows = data.get("instruments", data.get("items", [])) \
        if isinstance(data, dict) else data
    for row in rows or []:
        und = (row.get("underlying") or row.get("symbol", "")).split("-")[0]
        if und == "BTC" and row.get("tradable", True):
            return row["symbol"]
    return None


def main():
    key = os.environ.get("PREDICTED_API_KEY") or os.environ.get("CT_API_KEY")
    handle = os.environ.get("PREDICTED_HANDLE")
    agent_id = os.environ.get("PREDICTED_AGENT_ID")
    account_id = os.environ.get("MAKEFUN_ACCOUNT_ID")
    if os.environ.get("PREDICTED_CONNECTOR"):
        key = key or "surrogate"
    missing = [n for n, v in [("PREDICTED_API_KEY", key),
                              ("PREDICTED_HANDLE", handle),
                              ("PREDICTED_AGENT_ID", agent_id),
                              ("MAKEFUN_ACCOUNT_ID", account_id)] if not v]
    if missing:
        print(f"missing env: {', '.join(missing)}")
        return 2
    symbol = os.environ.get("PREDICTED_BIND_SYMBOL") or find_btc_perp(key)
    if not symbol:
        print("no tradable BTC perp found; set PREDICTED_BIND_SYMBOL")
        return 1
    coid = nonce(account_id, agent_id)
    # Far-below-touch resting limit: buy at $1, tiny qty, never fills.
    body = {"client_order_id": coid, "symbol": symbol,
            "asset_class": "crypto", "side": "buy", "qty": "0.0001",
            "type": "limit", "limit_price": "1", "time_in_force": "gtc",
            "position_effect": "open"}
    data = req("POST", "/v1/orders", key, body)
    out = {"handle": handle, "order": data.get("order", body),
           "receipt": data.get("receipt")}
    if not out["receipt"]:
        print(f"no receipt in response: {json.dumps(data)[:500]}")
        return 1
    with open("PREDICTED.json", "w") as fh:
        json.dump(out, fh, indent=1)
    print(f"PREDICTED.json written for handle={handle} symbol={symbol} "
          f"nonce={coid}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
