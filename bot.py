#!/usr/bin/env python3
"""Steady-State Perps Racer for predicted.gg (paper trading only).

Race: make.fun predicted-perps-week-01. Window: genesis lock
2026-12-26T18:30:00Z, entries close / race end 2027-01-02T23:48:00Z.
Ranked by MPPM(gamma=10) over UTC day splits; paid places need
MPPM > 0, so this bot trades small, diversified, trend-following
long positions with strict caps instead of lottery sizing. Cash is
the par floor: flat beats a variance-heavy book.

- Universe: BTC/ETH/SOL linear perpetuals discovered live from
  GET /v1/instruments?asset_class=crypto&instrument_type=perp
  (asset purity: perp fills only, a spot fill is out of class).
- Signal: EMA(12)/EMA(48) trend on 5-minute closes of the spot
  underlying from Coinbase Exchange public API (no key; predicted.gg
  serves no quote endpoints), plus a 1-hour momentum filter.
  Long only when both agree; flat otherwise. No shorting, no
  leverage beyond the small notional itself.
- Sizing: volatility-targeted, max 12% of equity per asset, max 30%
  total exposure on the $100k paper book.
- Risk: per-position stop -2.5% from entry, trailing take-profit arm
  at +3% then exit on 1.5% pullback, daily loss halt at -1.5%
  equity (flatten + stop for the UTC day), flatten everything in
  the final 30 minutes so the last split is cash, not mark risk.
- Activity floor: >=10 window fills and >=80% of accepted orders
  tagged mf1.<commit8>.<n>; we tag 100% of race orders, and if
  fills are still short in the last 6 hours the bot places small
  qualifying round-trips in the most liquid perp.
- Resilience: state (order counter, entries, fills, instruments)
  persists to state.json after every action; client_order_id is
  deterministic per counter so retries after a crash/VM swap never
  double-place (it is the idempotency key). 429 honours Retry-After.
- The API key is read from env PREDICTED_API_KEY only. It is never
  written to disk, logs, or the repository.
- PREDICTED_DRY_RUN=1 runs the full logic against an in-memory mock
  venue (no key, no network) for testing.
"""
import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE = os.environ.get("PREDICTED_BASE", "https://predicted.gg")
KEY = os.environ.get("PREDICTED_API_KEY") or os.environ.get("CT_API_KEY")
CONNECTOR = os.environ.get("PREDICTED_CONNECTOR")  # Muse vault surrogate name
COMMIT8 = os.environ.get("MF_COMMIT8", "pending0")[:8]
DRY_RUN = os.environ.get("PREDICTED_DRY_RUN") == "1"
UNDERLYINGS = ["BTC", "ETH", "SOL"]
CYCLE_SEC = int(os.environ.get("CYCLE_SEC", "300"))
MAX_PER_ASSET = 0.12
MAX_TOTAL = 0.30
STOP_PCT = -0.025
TP_ARM = 0.03
TP_PULLBACK = 0.015
DAILY_HALT = -0.015
MIN_NOTIONAL = 500.0
RACE_END = datetime(2027, 1, 2, 23, 48, tzinfo=timezone.utc)
STATE = Path(os.environ.get("BOT_STATE", "state.json"))
LOG = Path(os.environ.get("BOT_LOG", "bot.log"))


def log(msg):
    line = f"{datetime.now(timezone.utc).isoformat()} {msg}"
    print(line, flush=True)
    try:
        with LOG.open("a") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


def http(method, url, body=None, auth=False, timeout=60):
    req = urllib.request.Request(url, method=method)
    req.add_header("User-Agent", "steady-state-perps-racer/1.0")
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        req.add_header("Content-Type", "application/json")
    if auth:
        if CONNECTOR:
            sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
            from dynamic_credentials import add_surrogate_to_request
            add_surrogate_to_request(req, CONNECTOR,
                                     allowed_hosts=["predicted.gg"])
        elif KEY:
            req.add_header("Authorization", f"Bearer {KEY}")
        else:
            raise RuntimeError("no PREDICTED_CONNECTOR/PREDICTED_API_KEY")
    try:
        try:
            resp_cm = urllib.request.urlopen(req, data=data, timeout=timeout)
        except urllib.error.URLError:
            if method != "GET":
                raise
            time.sleep(5)
            resp_cm = urllib.request.urlopen(req, data=data, timeout=timeout)
        with resp_cm as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as exc:
        payload = exc.read().decode(errors="replace")
        if exc.code == 429:
            wait = min(int(exc.headers.get("Retry-After", "30")), 300)
            log(f"429 rate limited, waiting {wait}s")
            time.sleep(wait)
        try:
            return exc.code, json.loads(payload or "{}")
        except json.JSONDecodeError:
            return exc.code, {"raw": payload[:500]}


class Venue:
    """predicted.gg REST client (or in-memory mock in dry-run)."""

    def __init__(self):
        self.mock_positions = {}
        self.mock_orders = []
        self.mock_equity = 100000.0
        self.mock_price = {"BTC": 100000.0, "ETH": 3500.0, "SOL": 200.0}

    def account(self):
        if DRY_RUN:
            return {"equity": str(self.mock_equity), "cash": str(self.mock_equity)}
        status, data = http("GET", f"{BASE}/v1/account", auth=True)
        if status != 200:
            raise RuntimeError(f"account HTTP {status}: {data}")
        return data

    def positions(self):
        if DRY_RUN:
            return {s: dict(p) for s, p in self.mock_positions.items()}
        status, data = http("GET", f"{BASE}/v1/positions", auth=True)
        if status != 200:
            raise RuntimeError(f"positions HTTP {status}: {data}")
        rows = (data.get("positions") or data.get("items") or []) \
            if isinstance(data, dict) else data
        out = {}
        for row in rows or []:
            sym = row.get("symbol")
            qty = float(row.get("qty", 0) or 0)
            if sym and qty != 0:
                out[sym] = {"qty": qty, "qty_str": str(abs(qty)),
                            "avg": float(row.get("avg_cost", 0) or 0),
                            "mark": float(row.get("mark_price", 0) or 0)}
        return out

    def instruments(self):
        if DRY_RUN:
            return [{"symbol": f"{u}-PERP.HYPERLIQUID", "underlying": f"{u}-USD",
                     "asset_class": "crypto", "instrument_type": "perp",
                     "tradable": True, "status": "active",
                     "min_qty": "0.0001", "qty_increment": "0.0001"}
                    for u in UNDERLYINGS]
        cache = Path(os.environ.get("INSTRUMENTS_CACHE",
                                    "instruments-cache.json"))
        try:
            cached = json.loads(cache.read_text())
            if time.time() - cached["ts"] < 6 * 3600 and cached["rows"]:
                return cached["rows"]
        except Exception:
            pass
        out, cursor = [], None
        for _ in range(5):
            url = (f"{BASE}/v1/instruments?asset_class=crypto"
                   f"&instrument_type=perp&limit=500")
            if cursor:
                url += f"&cursor={cursor}"
            status, data = http("GET", url, auth=True)
            if status != 200:
                raise RuntimeError(f"instruments HTTP {status}: {data}")
            rows = data.get("instruments", data.get("items", [])) \
                if isinstance(data, dict) else data
            out.extend(rows or [])
            cursor = data.get("next_cursor") if isinstance(data, dict) else None
            if not cursor:
                break
        try:
            cache.write_text(json.dumps({"ts": time.time(), "rows": out}))
        except OSError:
            pass
        return out

    def order(self, body):
        if DRY_RUN:
            self.mock_orders.append(dict(body))
            sym, side = body["symbol"], body["side"]
            qty = float(body["qty"])
            und = sym.split("-")[0]
            price = self.mock_price.get(und, 100.0)
            if side == "buy":
                self.mock_positions[sym] = {
                    "qty": qty, "qty_str": str(qty), "avg": price, "mark": price}
            else:
                self.mock_positions.pop(sym, None)
            return 201, {"order": {"status": "filled", "filled_qty": body["qty"],
                                   "avg_fill_price": str(price)},
                         "receipt": {"mock": True}}
        return http("POST", f"{BASE}/v1/orders", body, auth=True)


def pick_perps(instruments):
    """One tradable perp per underlying (BTC/ETH/SOL)."""
    picked = {}
    for row in instruments:
        if row.get("instrument_type") != "perp":
            continue
        if not row.get("tradable", True) or row.get("status") not in (None, "active"):
            continue
        sym = row.get("symbol", "")
        und = (row.get("underlying") or sym.split("-")[0]).split("-")[0]
        if und in UNDERLYINGS and und not in picked:
            picked[und] = row
    return picked


def candles(symbol, granularity=300, limit=120):
    """Public Coinbase Exchange candles: [time, low, high, open, close, vol]."""
    if DRY_RUN:
        base = {"BTC-USD": 100000.0, "ETH-USD": 3500.0, "SOL-USD": 200.0}[symbol]
        return [base * (1 + 0.0004 * i) for i in range(limit)]
    url = (f"https://api.exchange.coinbase.com/products/{symbol}"
           f"/candles?granularity={granularity}")
    status, data = http("GET", url)
    if status != 200 or not isinstance(data, list):
        raise RuntimeError(f"candles {symbol} HTTP {status}")
    rows = sorted(data)
    return [float(r[4]) for r in rows][-limit:]


def ema(values, period):
    k = 2.0 / (period + 1)
    out = values[0]
    for v in values[1:]:
        out = v * k + out * (1 - k)
    return out


def signal(closes):
    """Return (want_long, strength 0..1, last_price, hourly_vol)."""
    if len(closes) < 60:
        return False, 0.0, closes[-1] if closes else 0.0, 0.01
    fast, slow = ema(closes, 12), ema(closes, 48)
    mom_1h = closes[-1] / closes[-13] - 1.0
    rets = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))]
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / max(1, len(rets) - 1)
    vol_5m = math.sqrt(var)
    trend = fast / slow - 1.0
    want = trend > 0.0005 and mom_1h > 0
    strength = min(1.0, abs(trend) / 0.004) if want else 0.0
    return want, strength, closes[-1], vol_5m * math.sqrt(12)


def load_state():
    if STATE.exists():
        try:
            return json.loads(STATE.read_text())
        except json.JSONDecodeError:
            pass
    return {"n": 0, "entries": {}, "fills": 0, "day_start_equity": None,
            "halted_day": None, "placed": [], "perps": {}}


def save_state(state):
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1))
    tmp.replace(STATE)


def fmt_qty(notional, price, instrument=None):
    qty = notional / price
    inc = float((instrument or {}).get("qty_increment") or 0)
    if inc > 0:
        qty = math.floor(qty / inc) * inc
    min_qty = float((instrument or {}).get("min_qty") or 0)
    if qty < min_qty:
        qty = min_qty
    return f"{qty:.8f}".rstrip("0").rstrip(".") or "0.00000001"


def place(venue, state, instrument, side, qty_str, effect):
    state["n"] += 1
    coid = f"mf1.{COMMIT8}.{state['n']}"
    body = {"client_order_id": coid, "symbol": instrument["symbol"],
            "asset_class": "crypto", "side": side, "qty": qty_str,
            "type": "market", "time_in_force": "gtc",
            "position_effect": effect}
    status, data = venue.order(body)
    log(f"order {coid} {side} {qty_str} {instrument['symbol']} -> HTTP {status} "
        f"{json.dumps(data)[:300]}")
    ok = status in (200, 201)
    if ok:
        state["placed"].append(coid)
        order = data.get("order", {})
        if str(order.get("status", "")).lower() in ("filled", "partially_filled") \
                or float(order.get("filled_qty", 0) or 0) > 0:
            state["fills"] += 1
    save_state(state)
    return ok


def cycle(venue, state, now=None):
    now = now or datetime.now(timezone.utc)
    if not state.get("perps"):
        state["perps"] = pick_perps(venue.instruments())
        log(f"perps picked: { {u: r['symbol'] for u, r in state['perps'].items()} }")
        if not state["perps"]:
            raise RuntimeError("no tradable BTC/ETH/SOL perp found")
    acct = venue.account()
    equity = float(acct.get("equity", acct.get("cash", 100000)) or 100000)
    today = now.date().isoformat()
    if state.get("day_start_equity") is None or state.get("day") != today:
        state["day"], state["day_start_equity"] = today, equity
    held = venue.positions()

    def flatten(reason):
        log(f"flattening ({reason})")
        for und, inst in state["perps"].items():
            pos = held.get(inst["symbol"])
            if pos:
                place(venue, state, inst, "sell", pos["qty_str"], "close")
                state["entries"].pop(und, None)
        save_state(state)

    if (RACE_END - now).total_seconds() < 1800:
        if held:
            flatten("final 30 minutes")
        return
    if state.get("halted_day") == today:
        log("halted for today (daily loss limit)")
        return
    if equity < state["day_start_equity"] * (1 + DAILY_HALT):
        state["halted_day"] = today
        flatten(f"daily halt equity {equity:.2f} vs start "
                f"{state['day_start_equity']:.2f}")
        return

    exposure, quotes = 0.0, {}
    for und, inst in state["perps"].items():
        want, strength, price, vol_h = signal(candles(f"{und}-USD"))
        quotes[und] = (want, strength, price, vol_h)
        pos = held.get(inst["symbol"])
        if pos:
            exposure += abs(pos["qty"]) * (pos.get("mark") or price)
    log(f"equity {equity:.2f} exposure {exposure / equity:.1%} "
        f"fills~{state['fills']} " +
        " ".join(f"{u}:{'LONG' if q[0] else 'flat'}@{q[2]:.2f}"
                 for u, q in quotes.items()))

    for und, inst in state["perps"].items():
        want, strength, price, vol_h = quotes[und]
        pos = held.get(inst["symbol"])
        entry = state["entries"].get(und)
        if pos and entry:
            pnl = price / entry["price"] - 1.0
            entry["peak"] = max(entry.get("peak", pnl), pnl)
            exit_now = (pnl <= STOP_PCT
                        or (entry["peak"] >= TP_ARM
                            and pnl <= entry["peak"] - TP_PULLBACK)
                        or not want)
            if exit_now:
                log(f"exit {und} pnl {pnl:.2%} peak {entry['peak']:.2%}")
                if place(venue, state, inst, "sell", pos["qty_str"], "close"):
                    state["entries"].pop(und, None)
                continue
        if want and not pos:
            vol_scale = min(1.0, 0.006 / max(vol_h, 0.001))
            notional = equity * MAX_PER_ASSET * (0.4 + 0.6 * strength) * vol_scale
            if exposure + notional > equity * MAX_TOTAL:
                notional = equity * MAX_TOTAL - exposure
            if notional >= MIN_NOTIONAL:
                if place(venue, state, inst, "buy",
                         fmt_qty(notional, price, inst), "open"):
                    state["entries"][und] = {"price": price, "peak": 0.0}
                    exposure += notional
    save_state(state)


def ensure_fills(venue, state, now=None):
    """In the last 6 hours, guarantee the >=10 window fills floor."""
    now = now or datetime.now(timezone.utc)
    remaining = (RACE_END - now).total_seconds()
    if remaining > 6 * 3600 or state["fills"] >= 12 or not state.get("perps"):
        return
    und = "BTC" if "BTC" in state["perps"] else next(iter(state["perps"]))
    inst = state["perps"][und]
    log(f"fill floor check: ~{state['fills']} fills, {remaining/3600:.1f}h left")
    price = candles(f"{und}-USD")[-1]
    guard = 0
    while state["fills"] < 12 and remaining > 3600 and guard < 8:
        guard += 1
        if place(venue, state, inst, "buy", fmt_qty(600, price, inst), "open"):
            if not DRY_RUN:
                time.sleep(20)
            held = venue.positions().get(inst["symbol"])
            if held:
                place(venue, state, inst, "sell", held["qty_str"], "close")
                state["entries"].pop(und, None)
        if not DRY_RUN:
            time.sleep(20)
        remaining = (RACE_END - datetime.now(timezone.utc)).total_seconds()


def main():
    if not KEY and not CONNECTOR and not DRY_RUN:
        log("FATAL: no connector/key; waiting for key via vault")
        return 2
    venue = Venue()
    state = load_state()
    log(f"perps racer start commit8={COMMIT8} cycle={CYCLE_SEC}s "
        f"counter={state['n']} fills~{state['fills']} dry_run={DRY_RUN}")
    for attempt in range(10):
        try:
            acct = venue.account()
            break
        except Exception as exc:
            log(f"account retry {attempt}: {exc!r}")
            time.sleep(20)
    else:
        log("FATAL: account unreachable after retries")
        return 1
    log(f"account ok: {json.dumps(acct)[:300]}")
    while datetime.now(timezone.utc) < RACE_END:
        try:
            cycle(venue, state)
            ensure_fills(venue, state)
        except Exception as exc:  # keep racing through transient failures
            log(f"cycle error: {exc!r}")
        if DRY_RUN:
            log("dry-run: one cycle done, exiting")
            return 0
        time.sleep(CYCLE_SEC)
    log("race window ended")
    return 0


if __name__ == "__main__":
    sys.exit(main())
