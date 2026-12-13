from __future__ import annotations

import base64
import hashlib
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests

from .finam_marketdata import FinamMarketData
from .technical_confirmation import _clean_closed_bars

STATE_PATH = "data/independent_exit_experiment.json"
API_VERSION = "2022-11-28"
MAX_BAR_AGE = timedelta(hours=3)
MIN_STOP_ATR = 1.0
TRAIL_ATR = 2.0
MAX_STOP_ATR = 2.5


def _parse_time(value: Any) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def _atr(bars: list[dict[str, Any]], period: int = 14) -> float | None:
    if len(bars) < period + 1:
        return None
    ranges = []
    for index in range(1, len(bars)):
        bar, previous = bars[index], bars[index - 1]
        ranges.append(max(
            bar["high"] - bar["low"],
            abs(bar["high"] - previous["close"]),
            abs(bar["low"] - previous["close"]),
        ))
    value = sum(ranges[-period:]) / period
    return value if value > 0 else None


def _history_window(opened_at: datetime, now: datetime) -> tuple[datetime, datetime]:
    """Fetch pre-entry candles for ATR while keeping the request bounded."""
    if opened_at.tzinfo is None:
        opened_at = opened_at.replace(tzinfo=timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    end = now.astimezone(timezone.utc)
    entry = opened_at.astimezone(timezone.utc)
    start = max(entry - timedelta(days=30), end - timedelta(days=30))
    if start >= end:
        start = end - timedelta(days=30)
    return start, end


def _bars_after_entry(bars: list[dict[str, Any]], opened_at: datetime) -> list[dict[str, Any]]:
    """Only candles that began at/after entry may affect MFE, MAE or exits."""
    entry = opened_at.astimezone(timezone.utc) if opened_at.tzinfo else opened_at.replace(tzinfo=timezone.utc)
    return [bar for bar in bars if bar["timestamp"] >= entry]


def _fee_rate(kind: str) -> float:
    return 0.0028 if kind == "stock" else 0.0008


def _commission(price: float, kind: str, multiplier: float, opening: bool,
                side: str, quantity: float = 1.0) -> float:
    is_sell = (side == "LONG" and not opening) or (side == "SHORT" and opening)
    return price * (1.0 if kind == "stock" else multiplier) * (
        _fee_rate(kind) if is_sell else 0.0
    ) * quantity


def _gross(entry: float, exit_price: float, side: str, multiplier: float,
           quantity: float) -> float:
    direction = 1.0 if side == "LONG" else -1.0
    return (exit_price - entry) * direction * multiplier * quantity


def _initial_variant(trade: dict[str, Any], model: str) -> dict[str, Any]:
    entry = float(trade["entry"])
    original_stop = float(trade["stop"])
    side = trade["direction"]
    multiplier = float(trade.get("contract_multiplier") or 1.0)
    atr = float(trade["atr_h1_14"])
    original_risk = abs(entry - original_stop)
    if model == "baseline_tp3":
        stop = original_stop
        targets = [float(x) for x in trade["targets"]]
    else:
        risk = max(original_risk, MIN_STOP_ATR * atr)
        if risk > MAX_STOP_ATR * atr:
            return {"status": "skipped", "reason": "ATR stop exceeds maximum risk"}
        stop = entry - risk if side == "LONG" else entry + risk
        sign = 1.0 if side == "LONG" else -1.0
        targets = [entry + sign * risk * r for r in (1.5, 2.5, 4.0)]
    risk_cash = abs(entry - stop) * multiplier
    return {
        "status": "open", "model": model, "stop": stop, "targets": targets,
        "remaining": 1.0, "gross_realized": 0.0, "closing_commission": 0.0,
        "opening_commission": float(trade["opening_commission"]),
        "net_realized": None, "exit_reason": None, "exit_at": None,
        "risk_cash": risk_cash, "risk_distance": abs(entry - stop),
        "targets_filled": [], "trail_stop": None, "trail_active": False,
        "extreme_since_trail": None, "last_mark": entry,
        "max_favorable_R": 0.0, "max_adverse_R": 0.0,
        "partial_realized_net": 0.0,
    }


def _close_quantity(variant: dict[str, Any], trade: dict[str, Any],
                    price: float, quantity: float, reason: str,
                    timestamp: str) -> None:
    quantity = min(float(quantity), float(variant["remaining"]))
    if quantity <= 0:
        return
    gross = _gross(float(trade["entry"]), price, trade["direction"],
                   float(trade.get("contract_multiplier") or 1.0), quantity)
    fee = _commission(price, trade["instrument_type"],
                      float(trade.get("contract_multiplier") or 1.0),
                      False, trade["direction"], quantity)
    variant["gross_realized"] += gross
    variant["closing_commission"] += fee
    variant["remaining"] = round(variant["remaining"] - quantity, 10)
    closed_quantity = 1.0 - variant["remaining"]
    variant["partial_realized_net"] = (
        variant["gross_realized"]
        - float(variant["opening_commission"]) * closed_quantity
        - variant["closing_commission"]
    )
    if variant["remaining"] <= 1e-9:
        variant["remaining"] = 0.0
        variant["status"] = "closed"
        variant["exit_reason"] = reason
        variant["exit_at"] = timestamp
        variant["net_realized"] = (
            variant["gross_realized"] - variant["opening_commission"]
            - variant["closing_commission"]
        )


def _bar_stop_fill(bar: dict[str, Any], side: str, stop: float) -> float:
    # Model adverse opening gaps rather than assuming a fill at the stop price.
    if side == "LONG":
        return min(stop, bar["open"])
    return max(stop, bar["open"])


def _process_bar(trade: dict[str, Any], variant: dict[str, Any],
                 bar: dict[str, Any], atr: float) -> None:
    if variant.get("status") != "open":
        return
    side = trade["direction"]
    stamp = bar["timestamp"].isoformat()
    variant["last_mark"] = bar["close"]
    entry = float(trade["entry"])
    risk_distance = float(variant["risk_distance"])
    if side == "LONG":
        favorable = max(0.0, bar["high"] - entry)
        adverse = max(0.0, entry - bar["low"])
    else:
        favorable = max(0.0, entry - bar["low"])
        adverse = max(0.0, bar["high"] - entry)
    if risk_distance > 0:
        variant["max_favorable_R"] = max(
            float(variant.get("max_favorable_R") or 0.0), favorable / risk_distance
        )
        variant["max_adverse_R"] = max(
            float(variant.get("max_adverse_R") or 0.0), adverse / risk_distance
        )

    active_stop = variant.get("trail_stop") if variant.get("trail_active") else None
    stop = float(active_stop if active_stop is not None else variant["stop"])
    stop_hit = bar["low"] <= stop if side == "LONG" else bar["high"] >= stop
    if stop_hit:
        fill = _bar_stop_fill(bar, side, stop)
        _close_quantity(variant, trade, fill, variant["remaining"],
                        "TRAIL_STOP" if active_stop is not None else "STOP", stamp)
        return

    if variant["model"] == "baseline_tp3":
        for index, target in enumerate(variant["targets"][:2], start=1):
            target_hit = bar["high"] >= target if side == "LONG" else bar["low"] <= target
            label = f"TP{index}"
            if target_hit and label not in variant["targets_filled"]:
                variant["targets_filled"].append(label)
        target = float(variant["targets"][2])
        target_hit = bar["high"] >= target if side == "LONG" else bar["low"] <= target
        if target_hit:
            _close_quantity(variant, trade, target, variant["remaining"], "TP3", stamp)
        return

    # Conservative sequencing: a stop is checked before any target in the same H1 bar.
    for index, target in enumerate(variant["targets"][:2], start=1):
        label = f"TP{index}"
        target_hit = bar["high"] >= target if side == "LONG" else bar["low"] <= target
        if target_hit and label not in variant["targets_filled"]:
            _close_quantity(variant, trade, float(target), 1.0 / 3.0, label, stamp)
            variant["targets_filled"].append(label)
            if variant["status"] != "open":
                return
            if index == 2:
                variant["trail_active"] = True
                variant["extreme_since_trail"] = bar["high"] if side == "LONG" else bar["low"]
                variant["trail_stop"] = (
                    variant["extreme_since_trail"] - TRAIL_ATR * atr
                    if side == "LONG"
                    else variant["extreme_since_trail"] + TRAIL_ATR * atr
                )
    # Once TP2 is paid, trail the final third using closed H1 extremes.
    if variant.get("trail_active") and variant["remaining"] > 0:
        if side == "LONG":
            variant["extreme_since_trail"] = max(
                float(variant["extreme_since_trail"]), bar["high"]
            )
            candidate = variant["extreme_since_trail"] - TRAIL_ATR * atr
            variant["trail_stop"] = max(float(variant["trail_stop"]), candidate)
        else:
            variant["extreme_since_trail"] = min(
                float(variant["extreme_since_trail"]), bar["low"]
            )
            candidate = variant["extreme_since_trail"] + TRAIL_ATR * atr
            variant["trail_stop"] = min(float(variant["trail_stop"]), candidate)


def _load_state(session: requests.Session, repo: str, token: str):
    url = f"https://api.github.com/repos/{repo}/contents/{quote(STATE_PATH)}"
    response = session.get(url, params={"ref": "main"}, timeout=20)
    if response.status_code == 404:
        return {"schema_version": 1, "trades": [], "updated_at": None}, None
    response.raise_for_status()
    payload = response.json()
    state = json.loads(base64.b64decode(payload["content"]).decode("utf-8"))
    if state.get("schema_version") != 1 or not isinstance(state.get("trades"), list):
        raise RuntimeError("Exit experiment state has unsupported schema")
    return state, payload["sha"]


def _save_state(session: requests.Session, repo: str, token: str,
                state: dict[str, Any], sha: str | None) -> None:
    url = f"https://api.github.com/repos/{repo}/contents/{quote(STATE_PATH)}"
    body = {
        "message": "Update isolated ATR runner exit experiment",
        "content": base64.b64encode(
            (json.dumps(state, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        ).decode("ascii"),
        "branch": "main",
    }
    if sha:
        body["sha"] = sha
    response = session.put(url, json=body, timeout=30)
    response.raise_for_status()


def _seed_trades(state: dict[str, Any], report: dict[str, Any], now: datetime, client: FinamMarketData | None) -> int:
    known = {item.get("experiment_id") for item in state["trades"]}
    added = 0
    for review in report.get("agent_reviews") or []:
        if review.get("status") != "approved":
            continue
        plan = review.get("trade_plan") or {}
        if plan.get("available") is not True:
            continue
        try:
            instrument = str(review["instrument"]).upper()
            side = str(review["direction"]).upper()
            if side not in {"LONG", "SHORT"}:
                continue
            entry, stop = float(plan["entry"]), float(plan["stop"])
            targets = [float(x) for x in plan["targets"][:3]]
            atr = float(plan["atr_h1_14"])
            if entry <= 0 or stop <= 0 or atr <= 0 or len(targets) != 3:
                continue
            if not all(float(x) > 0 for x in targets):
                continue
            identity = "|".join((instrument, side, str(report.get("created_at") or "")))
            experiment_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()
            if experiment_id in known:
                continue
            kind = "stock" if instrument.endswith("@MISX") else "future"
            multiplier = 1.0
            if kind == "future":
                if client is None:
                    continue
                from .independent_virtual_ledger import _contract_multiplier
                details = client.asset_details(instrument)
                verified_multiplier = _contract_multiplier(details)
                if verified_multiplier is None:
                    continue
                multiplier = verified_multiplier
            trade = {
                "experiment_id": experiment_id, "instrument": instrument,
                "instrument_type": kind, "direction": side,
                "opened_at": now.isoformat(), "entry": entry, "stop": stop,
                "targets": targets, "original_stop": stop,
                "original_targets": targets, "atr_h1_14": atr,
                "contract_multiplier": multiplier or 1.0,
                "opening_commission": _commission(
                    entry, kind, multiplier or 1.0, True, side
                ),
                "source_signal_created_at": report.get("created_at"),
                "real_orders_enabled": False,
            }
            trade["baseline_tp3"] = _initial_variant(trade, "baseline_tp3")
            trade["atr_min_stop_runner"] = _initial_variant(trade, "atr_min_stop_runner")
            state["trades"].append(trade)
            known.add(experiment_id)
            added += 1
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
    return added


def _summary(trades: list[dict[str, Any]]) -> dict[str, Any]:
    result = {}
    for model in ("baseline_tp3", "atr_min_stop_runner"):
        variants = [t[model] for t in trades if isinstance(t.get(model), dict)
                    and t[model].get("status") in {"open", "closed"}]
        closed = [v for v in variants if v.get("status") == "closed"]
        net = [float(v.get("net_realized") or 0.0) for v in closed]
        wins = sum(x > 0 for x in net)
        losses = sum(x < 0 for x in net)
        open_variants = [v for v in variants if v.get("status") == "open"]
        result[model] = {
            "trades": len(variants), "open": len(open_variants),
            "closed": len(closed), "wins": wins, "losses": losses,
            "win_rate_percent": round(wins / len(closed) * 100, 2) if closed else None,
            "realized_net_pnl": round(sum(net), 8),
            "partial_realized_net_pnl_open": round(sum(
                float(v.get("partial_realized_net") or 0.0) for v in open_variants
            ), 8),
            "open_remaining_quantity": round(sum(
                float(v.get("remaining") or 0.0) for v in open_variants
            ), 8),
            "average_max_favorable_R": round(sum(
                float(v.get("max_favorable_R") or 0.0) for v in variants
            ) / len(variants), 4) if variants else None,
            "average_max_adverse_R": round(sum(
                float(v.get("max_adverse_R") or 0.0) for v in variants
            ) / len(variants), 4) if variants else None,
            "average_net_R": round(sum(
                float(v["net_realized"]) / float(v["risk_cash"])
                for v in closed if float(v.get("risk_cash") or 0) > 0
            ) / max(1, sum(float(v.get("risk_cash") or 0) > 0 for v in closed)), 4) if closed else None,
            "exit_reasons": {
                reason: sum(v.get("exit_reason") == reason for v in closed)
                for reason in ("STOP", "TP3", "TRAIL_STOP")
            },
            "target_fills": {
                label: sum(label in (v.get("targets_filled") or []) for v in variants)
                for label in ("TP1", "TP2")
            },
        }
    return result


def run() -> dict[str, Any]:
    token = os.getenv("GITHUB_TOKEN", "").strip()
    repo = os.getenv("GITHUB_REPOSITORY", "").strip()
    if not token or not repo:
        raise RuntimeError("GITHUB_TOKEN and GITHUB_REPOSITORY are required")
    monitor_only = os.getenv("EXIT_EXPERIMENT_MONITOR_ONLY", "").lower() in {"1", "true", "yes"}
    report_path = Path(os.getenv("MARKET_SCAN_OUTPUT", "market-scan-shadow.json"))
    report = {} if monitor_only else json.loads(report_path.read_text(encoding="utf-8"))
    session = requests.Session()
    session.headers.update({
        "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": API_VERSION,
    })
    state, sha = _load_state(session, repo, token)
    now = datetime.now(timezone.utc)
    needs_seed = not monitor_only and bool(report.get("agent_reviews"))
    client = FinamMarketData() if needs_seed else None
    if client:
        client.authenticate()
    seeded = 0 if monitor_only else _seed_trades(state, report, now, client)

    open_trades = [t for t in state["trades"] if any(
        t.get(model, {}).get("status") == "open"
        for model in ("baseline_tp3", "atr_min_stop_runner")
    )]
    refreshed = 0
    stale = 0
    failures = 0
    if open_trades and client is None:
        client = FinamMarketData()
        client.authenticate()
    for trade in open_trades:
        try:
            opened_at = _parse_time(trade["opened_at"]) or (now - timedelta(days=30))
            start, end = _history_window(opened_at, now)
            raw = client.historical_bars(
                trade["instrument"], "TIME_FRAME_H1", start, end
            )
            bars, quality = _clean_closed_bars(raw, timeframe="H1", now=now)
            bars = [bar for bar in bars if start <= bar["timestamp"] < end]
            if not bars or now - (bars[-1]["timestamp"] + timedelta(hours=1)) > MAX_BAR_AGE:
                stale += 1
                continue
            # Pre-entry bars are retained only to calculate a valid ATR. They
            # must never contribute to MFE/MAE, targets or exits.
            post_entry_bars = _bars_after_entry(bars, opened_at)
            last_processed = _parse_time(trade.get("last_processed_h1_at"))
            new_bars = [bar for bar in post_entry_bars
                        if last_processed is None or bar["timestamp"] > last_processed]
            trade["h1_data_quality"] = quality
            trade.pop("last_data_error", None)
            if not new_bars:
                trade["h1_status"] = "awaiting_first_post_entry_closed_h1" if not post_entry_bars else "up_to_date"
                trade["last_closed_h1_at"] = bars[-1]["timestamp"].isoformat()
                trade["last_closed_h1"] = bars[-1]["close"]
                refreshed += 1
                continue
            for bar in new_bars:
                history = [item for item in bars if item["timestamp"] <= bar["timestamp"]]
                atr = _atr(history)
                if atr is None:
                    continue
                for model in ("baseline_tp3", "atr_min_stop_runner"):
                    _process_bar(trade, trade[model], bar, atr)
                trade["last_processed_h1_at"] = bar["timestamp"].isoformat()
            trade["h1_status"] = "tracking"
            trade["last_closed_h1_at"] = bars[-1]["timestamp"].isoformat()
            trade["last_closed_h1"] = bars[-1]["close"]
            refreshed += 1
        except Exception as exc:
            trade["last_data_error"] = f"{type(exc).__name__}: {str(exc)[:180]}"
            failures += 1

    state["updated_at"] = now.isoformat()
    state["last_run_id"] = os.getenv("GITHUB_RUN_ID")
    state["summary"] = _summary(state["trades"])
    _save_state(session, repo, token, state, sha)
    result = {
        "storage": STATE_PATH, "seeded_this_run": seeded,
        "open_trades_refreshed": refreshed, "stale_h1_skipped": stale,
        "data_errors": failures, "summary": state["summary"],
        "monitor_only": monitor_only, "real_orders_enabled": False,
        "rules": {
            "baseline": "existing initial stop and fixed TP3 full exit",
            "experimental": "minimum 1.0 ATR initial stop (maximum 2.5 ATR), one-third at 1.5R and 2.5R, final third trails by 2.0 ATR after TP2",
            "same_signal_and_entry": True, "commissions_included": True,
            "intrabar_conflict": "stop first; adverse opening gaps use opening price",
            "options": "excluded",
        },
    }
    print(json.dumps(result, ensure_ascii=False))
    return result


if __name__ == "__main__":
    run()
