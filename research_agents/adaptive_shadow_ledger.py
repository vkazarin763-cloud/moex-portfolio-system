from __future__ import annotations

import base64
import hashlib
import json
import os
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

import requests

from signal_hub.technical_confirmation import _clean_closed_bars

STATE_PATH = "data/adaptive_market_regime_shadow.json"
API_VERSION = "2022-11-28"


def _time(value: Any) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def _atr(bars: list[dict[str, Any]], period: int = 14) -> float | None:
    if len(bars) < period + 1:
        return None
    values = []
    for index in range(1, len(bars)):
        bar, previous = bars[index], bars[index - 1]
        values.append(max(
            bar["high"] - bar["low"],
            abs(bar["high"] - previous["close"]),
            abs(bar["low"] - previous["close"]),
        ))
    value = sum(values[-period:]) / period
    return value if value > 0 else None


def _fee_rate(kind: str) -> float:
    return 0.0028 if kind == "stock" else 0.0008


def _fee(price: float, trade: dict[str, Any], opening: bool, quantity: float) -> float:
    is_sell = (trade["direction"] == "LONG" and not opening) or (
        trade["direction"] == "SHORT" and opening
    )
    if not is_sell:
        return 0.0
    multiplier = 1.0 if trade["instrument_type"] == "stock" else float(trade["contract_multiplier"])
    return price * multiplier * _fee_rate(trade["instrument_type"]) * quantity


def _load_state(session: requests.Session, repo: str) -> tuple[dict[str, Any], str | None]:
    url = f"https://api.github.com/repos/{repo}/contents/{quote(STATE_PATH)}"
    response = session.get(url, params={"ref": "main"}, timeout=20)
    if response.status_code == 404:
        return {"schema_version": 1, "trades": [], "updated_at": None}, None
    response.raise_for_status()
    payload = response.json()
    state = json.loads(base64.b64decode(payload["content"]).decode("utf-8"))
    if state.get("schema_version") != 1 or not isinstance(state.get("trades"), list):
        raise RuntimeError("Adaptive shadow ledger has unsupported schema")
    return state, payload["sha"]


def _save_state(session: requests.Session, repo: str, state: dict[str, Any], sha: str | None) -> None:
    url = f"https://api.github.com/repos/{repo}/contents/{quote(STATE_PATH)}"
    body = {
        "message": "Update isolated adaptive market-regime shadow ledger",
        "content": base64.b64encode(
            (json.dumps(state, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        ).decode("ascii"),
        "branch": "main",
    }
    if sha:
        body["sha"] = sha
    response = session.put(url, json=body, timeout=30)
    response.raise_for_status()


def _close(trade: dict[str, Any], price: float, quantity: float,
           reason: str, timestamp: str) -> None:
    quantity = min(float(quantity), float(trade["remaining"]))
    if quantity <= 0:
        return
    sign = 1.0 if trade["direction"] == "LONG" else -1.0
    multiplier = 1.0 if trade["instrument_type"] == "stock" else float(trade["contract_multiplier"])
    trade["gross_realized"] += (price - float(trade["entry"])) * sign * multiplier * quantity
    trade["closing_commission"] += _fee(price, trade, False, quantity)
    trade["remaining"] = round(float(trade["remaining"]) - quantity, 10)
    closed_quantity = 1.0 - trade["remaining"]
    trade["net_realized_partial"] = (
        trade["gross_realized"] - float(trade["opening_commission"]) * closed_quantity
        - trade["closing_commission"]
    )
    trade["last_exit_reason"] = reason
    if trade["remaining"] <= 1e-9:
        trade["remaining"] = 0.0
        trade["status"] = "closed"
        trade["exit_reason"] = reason
        trade["exit_at"] = timestamp
        trade["net_realized"] = (
            trade["gross_realized"] - trade["opening_commission"]
            - trade["closing_commission"]
        )


def _stop_fill(bar: dict[str, Any], direction: str, stop: float) -> float:
    return min(stop, bar["open"]) if direction == "LONG" else max(stop, bar["open"])


def _seed(state: dict[str, Any], report: dict[str, Any], client) -> int:
    known = {item.get("trade_id") for item in state["trades"]}
    added = 0
    history = report.get("history_discovery") or {}
    for candidate in history.get("candidates") or []:
        review = candidate.get("agent_review") or {}
        plan = candidate.get("trade_plan") or {}
        if review.get("status") != "approved" or plan.get("available") is not True:
            continue
        try:
            symbol = str(candidate["symbol"]).upper()
            direction = str(candidate["direction"]).upper()
            if direction not in {"LONG", "SHORT"} or not plan.get("market_regime"):
                continue
            entry, stop = float(plan["entry"]), float(plan["stop"])
            targets = [float(x) for x in plan["targets"][:3]]
            atr = float(plan["atr_h1_14"])
            if entry <= 0 or stop <= 0 or atr <= 0 or len(targets) != 3:
                continue
            if direction == "LONG" and not (stop < entry < targets[0] < targets[1] < targets[2]):
                continue
            if direction == "SHORT" and not (stop > entry > targets[0] > targets[1] > targets[2] > 0):
                continue
            identity = "|".join((symbol, direction, str(history.get("created_at") or "")))
            trade_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()
            if trade_id in known:
                continue
            kind = "stock" if str(candidate.get("instrument_type", "")).lower() == "stock" or symbol.endswith("@MISX") else "future"
            multiplier = 1.0
            if kind == "future":
                from signal_hub.independent_virtual_ledger import _contract_multiplier
                details = client.asset_details(symbol)
                verified = _contract_multiplier(details)
                if verified is None:
                    continue
                multiplier = float(verified)
            trade = {
                "trade_id": trade_id, "instrument": symbol, "instrument_type": kind,
                "direction": direction, "opened_at": plan.get("quote_at") or history.get("created_at"),
                "entry": entry, "stop": stop, "targets": targets,
                "market_regime": plan["market_regime"],
                "plan_method": plan.get("method"),
                "target_distance_pct": plan.get("target_distance_pct"),
                "contract_multiplier": multiplier,
                "opening_commission": _fee(entry, {
                    "direction": direction, "instrument_type": kind,
                    "contract_multiplier": multiplier,
                }, True, 1.0),
                "remaining": 1.0, "gross_realized": 0.0,
                "closing_commission": 0.0, "net_realized_partial": 0.0,
                "status": "open", "targets_filled": [],
                "trail_active": False, "trail_stop": None,
                "last_processed_h1_at": None, "last_mark": entry,
                "created_from_run_id": report.get("persistence", {}).get("run_id"),
                "real_orders_enabled": False,
            }
            state["trades"].append(trade)
            known.add(trade_id)
            added += 1
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
    return added


def _process_bar(trade: dict[str, Any], bar: dict[str, Any], atr: float) -> None:
    if trade.get("status") != "open":
        return
    direction = trade["direction"]
    stamp = bar["timestamp"].isoformat()
    trade["last_mark"] = bar["close"]
    stop = float(trade["trail_stop"] if trade.get("trail_active") else trade["stop"])
    hit = bar["low"] <= stop if direction == "LONG" else bar["high"] >= stop
    if hit:
        _close(trade, _stop_fill(bar, direction, stop), trade["remaining"],
               "TRAIL_STOP" if trade.get("trail_active") else "STOP", stamp)
        return

    sign = 1.0 if direction == "LONG" else -1.0
    for index, target in enumerate(trade["targets"], start=1):
        label = f"TP{index}"
        reached = bar["high"] >= target if direction == "LONG" else bar["low"] <= target
        if not reached or label in trade["targets_filled"]:
            continue
        quantity = trade["remaining"] if index == 3 else min(1.0 / 3.0, trade["remaining"])
        _close(trade, float(target), quantity, label, stamp)
        trade["targets_filled"].append(label)
        if trade["status"] != "open":
            return
        if index == 2:
            trade["trail_active"] = True
            trade["trail_extreme"] = bar["high"] if direction == "LONG" else bar["low"]
            trade["trail_stop"] = (
                trade["trail_extreme"] - 2.0 * atr if direction == "LONG"
                else trade["trail_extreme"] + 2.0 * atr
            )
            return


def _summary(trades: list[dict[str, Any]]) -> dict[str, Any]:
    closed = [item for item in trades if item.get("status") == "closed"]
    open_items = [item for item in trades if item.get("status") == "open"]
    net = [float(item.get("net_realized") or 0.0) for item in closed]
    return {
        "total": len(trades), "open": len(open_items), "closed": len(closed),
        "wins": sum(value > 0 for value in net),
        "losses": sum(value < 0 for value in net),
        "win_rate_percent": round(sum(value > 0 for value in net) / len(closed) * 100, 2) if closed else None,
        "realized_net_pnl": round(sum(net), 8),
        "partial_realized_net_pnl_open": round(sum(float(x.get("net_realized_partial") or 0) for x in open_items), 8),
        "by_regime": {
            regime: {
                "trades": sum(x.get("market_regime", {}).get("name") == regime for x in trades),
                "closed": sum(x.get("market_regime", {}).get("name") == regime and x.get("status") == "closed" for x in trades),
            }
            for regime in ("strong_trend", "trend", "range", "transition", "unknown")
        },
        "exit_reasons": {
            reason: sum(x.get("exit_reason") == reason for x in closed)
            for reason in ("STOP", "TP3", "TRAIL_STOP")
        },
        "real_orders_enabled": False,
    }


def _fetch_h1(client, symbol: str, start: datetime, end: datetime) -> list[dict[str, Any]]:
    time.sleep(0.32)
    for attempt in range(4):
        try:
            return client.historical_bars(symbol, "TIME_FRAME_H1", start, end)
        except requests.HTTPError as exc:
            response = getattr(exc, "response", None)
            if getattr(response, "status_code", None) != 429 or attempt >= 3:
                raise
            retry_after = getattr(response, "headers", {}).get("Retry-After")
            try:
                delay = max(1.0, float(retry_after))
            except (TypeError, ValueError):
                delay = float(2 ** (attempt + 1))
            time.sleep(min(delay, 12.0))
    raise RuntimeError("Adaptive shadow H1 retry loop exhausted")


def run_adaptive_shadow_experiment(report: dict[str, Any], client) -> dict[str, Any]:
    """Track only AI-approved adaptive plans in a separate, read-only virtual ledger."""
    token = os.getenv("GITHUB_TOKEN", "").strip()
    repo = os.getenv("GITHUB_REPOSITORY", "").strip()
    if not token or not repo:
        return {"status": "skipped_missing_github_state_auth", "real_orders_enabled": False}
    session = requests.Session()
    session.headers.update({
        "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": API_VERSION,
    })
    state, sha = _load_state(session, repo)
    before_state = json.dumps(state, sort_keys=True, ensure_ascii=False)
    seeded = _seed(state, report, client)
    now = datetime.now(timezone.utc)
    refreshed = stale = errors = 0
    for trade in [item for item in state["trades"] if item.get("status") == "open"]:
        try:
            opened = _time(trade.get("opened_at")) or (now - timedelta(days=30))
            raw = _fetch_h1(
                client, trade["instrument"],
                max(opened - timedelta(days=30), now - timedelta(days=30)), now,
            )
            bars, quality = _clean_closed_bars(raw, timeframe="H1", now=now)
            if not bars or now - (bars[-1]["timestamp"] + timedelta(hours=1)) > timedelta(hours=3):
                stale += 1
                trade["last_h1_status"] = "stale_or_missing"
                continue
            post_entry_bars = [bar for bar in bars if bar["timestamp"] >= opened]
            last = _time(trade.get("last_processed_h1_at"))
            new_bars = [bar for bar in post_entry_bars if last is None or bar["timestamp"] > last]
            trade["h1_data_quality"] = quality
            for bar in new_bars:
                history = [item for item in bars if item["timestamp"] <= bar["timestamp"]]
                atr = _atr(history)
                if atr is None:
                    continue
                _process_bar(trade, bar, atr)
                if trade.get("trail_active") and trade.get("status") == "open":
                    if trade["direction"] == "LONG":
                        trade["trail_extreme"] = max(float(trade["trail_extreme"]), bar["high"])
                        trade["trail_stop"] = max(float(trade["trail_stop"]), trade["trail_extreme"] - 2.0 * atr)
                    else:
                        trade["trail_extreme"] = min(float(trade["trail_extreme"]), bar["low"])
                        trade["trail_stop"] = min(float(trade["trail_stop"]), trade["trail_extreme"] + 2.0 * atr)
                trade["last_processed_h1_at"] = bar["timestamp"].isoformat()
            trade["last_h1_status"] = "tracking"
            trade["last_closed_h1_at"] = bars[-1]["timestamp"].isoformat()
            trade["last_mark"] = bars[-1]["close"]
            refreshed += 1
        except Exception as exc:
            trade["last_data_error"] = f"{type(exc).__name__}: {str(exc)[:180]}"
            errors += 1
    state["summary"] = _summary(state["trades"])
    changed = json.dumps(state, sort_keys=True, ensure_ascii=False) != before_state
    if changed:
        state["updated_at"] = now.isoformat()
        state["last_run_id"] = os.getenv("GITHUB_RUN_ID")
        _save_state(session, repo, state, sha)
    return {
        "status": "saved" if changed else "unchanged", "storage": STATE_PATH, "seeded_this_run": seeded,
        "open_trades_refreshed": refreshed, "stale_h1_skipped": stale,
        "data_errors": errors, "summary": state["summary"],
        "real_orders_enabled": False, "telegram_enabled": False,
    }
