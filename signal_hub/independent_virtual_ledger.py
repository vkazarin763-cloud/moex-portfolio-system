from __future__ import annotations

import base64
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests

from .finam_marketdata import FinamMarketData

STATE_PATH = "data/independent_virtual_trades.json"
API_VERSION = "2022-11-28"
MAX_LEDGER_QUOTE_AGE_SECONDS = 15 * 60


def _quote_is_fresh(observed_at: str, now: datetime,
                    max_age_seconds: int = MAX_LEDGER_QUOTE_AGE_SECONDS) -> bool:
    """Reject stale or implausibly future-dated quotes for virtual position updates."""
    try:
        parsed = datetime.fromisoformat(str(observed_at).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        age = (now - parsed.astimezone(timezone.utc)).total_seconds()
        return -120 <= age <= max_age_seconds
    except (TypeError, ValueError, OverflowError):
        return False


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _instrument_kind(symbol: str) -> str:
    mic = symbol.rpartition("@")[2].upper()
    return "stock" if mic == "MISX" else "future"


def _contract_multiplier(details: dict[str, Any]) -> float | None:
    """Accept only an explicit, positive contract multiplier from Finam metadata."""
    containers = [details]
    for key in ("future_details", "derivative_details", "contract_details"):
        value = details.get(key)
        if isinstance(value, dict):
            containers.append(value)
    keys = ("contract_size", "contract_multiplier")
    for item in containers:
        for key in keys:
            value = item.get(key)
            if isinstance(value, dict):
                value = value.get("value")
            try:
                parsed = float(value)
            except (TypeError, ValueError, OverflowError):
                continue
            if parsed > 0:
                return parsed
    return None


def _load_state(session: requests.Session, repo: str, token: str) -> tuple[dict[str, Any], str | None]:
    url = f"https://api.github.com/repos/{repo}/contents/{quote(STATE_PATH)}"
    response = session.get(url, params={"ref": "main"}, timeout=20)
    if response.status_code == 404:
        return {"schema_version": 1, "trades": [], "updated_at": None}, None
    response.raise_for_status()
    payload = response.json()
    raw = base64.b64decode(payload["content"]).decode("utf-8")
    state = json.loads(raw)
    if state.get("schema_version") != 1 or not isinstance(state.get("trades"), list):
        raise RuntimeError("Independent virtual ledger state has an unsupported schema")
    return state, payload["sha"]


def _save_state(session: requests.Session, repo: str, token: str,
                state: dict[str, Any], sha: str | None) -> None:
    url = f"https://api.github.com/repos/{repo}/contents/{quote(STATE_PATH)}"
    body = {
        "message": "Update independent scanner virtual trade ledger",
        "content": base64.b64encode(
            (json.dumps(state, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        ).decode("ascii"),
        "branch": "main",
    }
    if sha:
        body["sha"] = sha
    response = session.put(url, json=body, timeout=30)
    response.raise_for_status()


def _fee_rate(kind: str) -> float:
    return 0.0028 if kind == "stock" else 0.0008


def _turnover(price: float, kind: str, multiplier: float) -> float:
    return price * (1.0 if kind == "stock" else multiplier)


def _commission(price: float, kind: str, multiplier: float, opening: bool, side: str) -> float:
    # User's Finam tariff: stocks buy 0%, sell 0.28%; futures buy 0%, sell 0.08%.
    is_sell = (side == "LONG" and not opening) or (side == "SHORT" and opening)
    return _turnover(price, kind, multiplier) * (_fee_rate(kind) if is_sell else 0.0)


def _close_reason(price: float, side: str, stop: float, targets: list[float]) -> str | None:
    if side == "LONG":
        if price <= stop:
            return "STOP"
        if price >= targets[2]:
            return "TP3"
    else:
        if price >= stop:
            return "STOP"
        if price <= targets[2]:
            return "TP3"
    return None


def _gross_pnl(entry: float, exit_price: float, side: str, kind: str, multiplier: float) -> float:
    direction = 1.0 if side == "LONG" else -1.0
    return (exit_price - entry) * direction * (1.0 if kind == "stock" else multiplier)



def _performance_summary(trades: list[dict[str, Any]], now: datetime) -> dict[str, Any]:
    """Build transparent realized and marked performance stats without changing trade decisions."""
    groups: dict[str, dict[str, Any]] = {}

    def bucket() -> dict[str, Any]:
        return {
            "trades": 0, "open": 0, "closed": 0, "wins": 0, "losses": 0,
            "realized_gross_pnl": 0.0, "realized_net_pnl": 0.0,
            "winning_net_pnl": 0.0, "losing_net_pnl_abs": 0.0,
            "net_r_values": [], "exit_reasons": {"STOP": 0, "TP3": 0},
            "target_reached": {"TP1": 0, "TP2": 0, "TP3": 0},
            "open_marked_net_pnl": 0.0, "open_fresh_marks": 0,
            "open_stale_or_missing_marks": 0,
        }

    overall = bucket()
    for trade in trades:
        kind = str(trade.get("instrument_type") or "unknown")
        group = groups.setdefault(kind, bucket())
        for stats in (overall, group):
            stats["trades"] += 1
            for target in ("TP1", "TP2", "TP3"):
                if target in (trade.get("targets_reached") or []):
                    stats["target_reached"][target] += 1

        if trade.get("status") == "closed":
            net = float(trade.get("net_pnl") or 0.0)
            gross = float(trade.get("gross_pnl") or 0.0)
            risk = abs(float(trade.get("entry") or 0.0) - float(trade.get("stop") or 0.0))
            risk *= float(trade.get("contract_multiplier") or 1.0) * float(trade.get("quantity") or 1)
            for stats in (overall, group):
                stats["closed"] += 1
                stats["realized_gross_pnl"] += gross
                stats["realized_net_pnl"] += net
                reason = str(trade.get("exit_reason") or "OTHER")
                stats["exit_reasons"].setdefault(reason, 0)
                stats["exit_reasons"][reason] += 1
                if net > 0:
                    stats["wins"] += 1
                    stats["winning_net_pnl"] += net
                elif net < 0:
                    stats["losses"] += 1
                    stats["losing_net_pnl_abs"] += abs(net)
                if risk > 0:
                    stats["net_r_values"].append(net / risk)
        elif trade.get("status") == "open":
            for stats in (overall, group):
                stats["open"] += 1
            observed_at = trade.get("last_quote_at")
            fresh = bool(observed_at and _quote_is_fresh(observed_at, now))
            if fresh and trade.get("last_price") is not None:
                price = float(trade["last_price"])
                gross_open = _gross_pnl(
                    float(trade["entry"]), price, trade["direction"], kind,
                    float(trade.get("contract_multiplier") or 1.0),
                ) * float(trade.get("quantity") or 1)
                close_fee = _commission(
                    price, kind, float(trade.get("contract_multiplier") or 1.0),
                    False, trade["direction"],
                ) * float(trade.get("quantity") or 1)
                marked_net = gross_open - float(trade.get("opening_commission") or 0.0) - close_fee
                for stats in (overall, group):
                    stats["open_marked_net_pnl"] += marked_net
                    stats["open_fresh_marks"] += 1
            else:
                for stats in (overall, group):
                    stats["open_stale_or_missing_marks"] += 1

    def finalize(stats: dict[str, Any]) -> dict[str, Any]:
        closed = stats["closed"]
        wins = stats["wins"]
        losses = stats["losses"]
        net_values = stats.pop("net_r_values")
        win_amount = stats.pop("winning_net_pnl")
        loss_amount = stats.pop("losing_net_pnl_abs")
        stats["win_rate_percent"] = round(wins / closed * 100, 2) if closed else None
        stats["average_net_pnl_per_closed_trade"] = (
            round(stats["realized_net_pnl"] / closed, 8) if closed else None
        )
        stats["profit_factor"] = (
            round(win_amount / loss_amount, 4) if loss_amount else (
                None if not win_amount else "unbounded_no_losses"
            )
        )
        stats["average_net_R"] = round(sum(net_values) / len(net_values), 4) if net_values else None
        for key in ("realized_gross_pnl", "realized_net_pnl", "open_marked_net_pnl"):
            stats[key] = round(stats[key], 8)
        return stats

    return {
        "version": "1.0",
        "scope": "independent Finam scanner virtual trades only; commissions included in net results",
        "closed_trade_metrics_only": "win rate, profit factor and average net R use closed trades only",
        "overall": finalize(overall),
        "by_instrument_type": {kind: finalize(stats) for kind, stats in sorted(groups.items())},
        "updated_at": now.isoformat(),
    }

def run() -> dict[str, Any]:
    token = os.getenv("GITHUB_TOKEN", "").strip()
    repo = os.getenv("GITHUB_REPOSITORY", "").strip()
    if not token or not repo:
        raise RuntimeError("GITHUB_TOKEN and GITHUB_REPOSITORY are required for persistent ledger storage")

    monitor_only = os.getenv("INDEPENDENT_LEDGER_MONITOR_ONLY", "").strip().lower() in {"1", "true", "yes"}
    report_path = Path(os.getenv("MARKET_SCAN_OUTPUT", "market-scan-shadow.json"))
    report = {} if monitor_only else json.loads(report_path.read_text(encoding="utf-8"))
    client = FinamMarketData()
    client.authenticate()

    session = requests.Session()
    session.headers.update({
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": API_VERSION,
    })
    state, state_sha = _load_state(session, repo, token)
    now = _now()
    trades = state["trades"]
    open_trades = [trade for trade in trades if trade.get("status") == "open"]

    # Refresh and close existing positions first. Missing quotes leave trades unchanged.
    closed = 0
    refreshed = 0
    stale_quotes = 0
    for trade in open_trades:
        try:
            quote = client.latest_quote(trade["instrument"])
            if not _quote_is_fresh(quote.get("observed_at"), now):
                stale_quotes += 1
                trade["last_quote_error"] = "Stale Finam quote; position unchanged"
                continue
            price = float(quote["price"])
            targets = [float(x) for x in trade["targets"]]
            reached = list(trade.get("targets_reached") or [])
            for index, target in enumerate(targets, start=1):
                touched = price >= target if trade["direction"] == "LONG" else price <= target
                label = f"TP{index}"
                if touched and label not in reached:
                    reached.append(label)
            trade["targets_reached"] = reached
            reason = _close_reason(price, trade["direction"], float(trade["stop"]), targets)
            trade["last_price"] = price
            trade["last_quote_at"] = quote["observed_at"]
            trade.pop("last_quote_error", None)
            trade["updated_at"] = now.isoformat()
            trade["gross_unrealized_pnl"] = round(
                _gross_pnl(float(trade["entry"]), price, trade["direction"],
                           trade["instrument_type"], float(trade["contract_multiplier"])), 8
            )
            refreshed += 1
            if reason:
                opening_fee = float(trade["opening_commission"])
                closing_fee = _commission(price, trade["instrument_type"],
                                           float(trade["contract_multiplier"]), False,
                                           trade["direction"])
                gross = _gross_pnl(float(trade["entry"]), price, trade["direction"],
                                   trade["instrument_type"], float(trade["contract_multiplier"]))
                trade.update({
                    "status": "closed", "exit_price": price, "exit_at": now.isoformat(),
                    "exit_reason": reason, "closing_commission": round(closing_fee, 8),
                    "gross_pnl": round(gross, 8),
                    "net_pnl": round(gross - opening_fee - closing_fee, 8),
                })
                closed += 1
        except Exception as exc:
            trade["last_quote_error"] = f"{type(exc).__name__}: {str(exc)[:160]}"

    # The standalone monitor must never open positions; it only refreshes existing ledger trades.
    existing = {(t.get("instrument"), t.get("direction")) for t in trades
                if t.get("status") == "open"}
    existing_signal_ids = {t.get("trade_id") for t in trades}
    opened = 0
    skipped = {"duplicate_or_already_open": 0, "invalid_plan": 0,
               "future_multiplier_unavailable": 0, "future_metadata_error": 0}
    reviews = [] if monitor_only else (report.get("agent_reviews") or [])
    for review in reviews:
        if review.get("status") != "approved":
            continue
        instrument = str(review.get("instrument") or "")
        side = str(review.get("direction") or "").upper()
        key = (instrument, side)
        if not instrument or side not in {"LONG", "SHORT"}:
            skipped["invalid_plan"] += 1
            continue
        if key in existing:
            skipped["duplicate_or_already_open"] += 1
            continue
        plan = review.get("trade_plan") or {}
        try:
            if plan.get("available") is not True:
                raise ValueError("trade plan unavailable")
            entry, stop = float(plan["entry"]), float(plan["stop"])
            targets = [float(x) for x in plan["targets"][:3]]
            if entry <= 0 or stop <= 0 or len(targets) != 3 or any(x <= 0 for x in targets):
                raise ValueError("invalid levels")
            kind = _instrument_kind(instrument)
            multiplier = 1.0
            if kind == "future":
                try:
                    details = client.asset_details(instrument)
                except Exception:
                    skipped["future_metadata_error"] += 1
                    continue
                multiplier = _contract_multiplier(details)
                if multiplier is None:
                    skipped["future_multiplier_unavailable"] += 1
                    continue
            fee = _commission(entry, kind, multiplier, True, side)
            identity = f"{instrument}|{side}|{str(report.get('created_at') or '')[:13]}"
            trade_id = __import__("hashlib").sha256(identity.encode("utf-8")).hexdigest()
            if trade_id in existing_signal_ids:
                skipped["duplicate_or_already_open"] += 1
                continue
            trades.append({
                "trade_id": trade_id, "source": "independent_finam_ai_scanner",
                "instrument": instrument, "instrument_type": kind, "direction": side,
                "status": "open", "opened_at": now.isoformat(),
                "signal_created_at": report.get("created_at"),
                "entry": entry, "stop": stop, "targets": targets, "targets_reached": [],
                "contract_multiplier": multiplier, "quantity": 1,
                "opening_commission": round(fee, 8), "closing_commission": None,
                "last_price": entry, "last_quote_at": None,
                "gross_unrealized_pnl": 0.0, "gross_pnl": None, "net_pnl": None,
                "exit_price": None, "exit_at": None, "exit_reason": None,
                "real_orders_enabled": False,
            })
            existing.add(key)
            opened += 1
        except (KeyError, TypeError, ValueError, OverflowError):
            skipped["invalid_plan"] += 1

    state["updated_at"] = now.isoformat()
    state["last_run_id"] = os.getenv("GITHUB_RUN_ID")
    state["trades"] = trades
    performance = _performance_summary(trades, now)
    state["performance"] = performance
    _save_state(session, repo, token, state, state_sha)

    ledger_report = {
        "storage": STATE_PATH, "opened_this_run": opened, "closed_this_run": closed,
        "performance": performance,
        "open_positions": sum(t.get("status") == "open" for t in trades),
        "closed_positions": sum(t.get("status") == "closed" for t in trades),
        "quotes_refreshed": refreshed, "stale_quotes_skipped": stale_quotes,
        "quote_freshness_limit_seconds": MAX_LEDGER_QUOTE_AGE_SECONDS,
        "skipped": skipped,
        "commissions": {
            "stocks_sell": "0.28%", "futures_sell": "0.08%",
            "buy": "0%", "options": "excluded",
        },
        "tracking_frequency": "standalone monitor invocation" if monitor_only else "each independent scanner workflow run",
        "monitor_only": monitor_only,
        "real_orders_enabled": False,
    }
    if not monitor_only:
        report["independent_virtual_ledger"] = ledger_report
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(ledger_report, ensure_ascii=False))
    return ledger_report


if __name__ == "__main__":
    run()
