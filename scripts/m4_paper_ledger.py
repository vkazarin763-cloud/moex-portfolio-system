#!/usr/bin/env python3
"""M4 paper-only portfolio ledger primitives.

This module never connects to a broker and never submits orders. It simulates
long-only fills at the next session's observed open, with explicit fees and
slippage. Signals must be dated before the fill session to prevent look-ahead.
"""
from __future__ import annotations

import json
import os
from copy import deepcopy
from datetime import date
from math import floor, isfinite
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1


class PaperLedgerError(ValueError):
    """Raised when a paper-ledger input violates its safety contract."""


def new_state(initial_cash: float, fee_bps: float = 5.0,
              slippage_bps: float = 5.0) -> dict[str, Any]:
    if not isfinite(float(initial_cash)) or initial_cash <= 0:
        raise PaperLedgerError("initial_cash must be a finite positive number")
    if (not isfinite(float(fee_bps)) or not isfinite(float(slippage_bps))
            or fee_bps < 0 or slippage_bps < 0):
        raise PaperLedgerError("fee and slippage assumptions must be finite and non-negative")
    return {
        "schema_version": SCHEMA_VERSION,
        "execution_mode": "paper_only",
        "execution_enabled": False,
        "initial_cash": float(initial_cash),
        "cash": float(initial_cash),
        "fee_bps": float(fee_bps),
        "slippage_bps": float(slippage_bps),
        "holdings": {},
        "processed_sessions": [],
        "processed_signals": [],
        "ledger": [],
        "last_mark": None,
    }


def _positive_number(value: Any, label: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise PaperLedgerError(f"{label} must be numeric") from exc
    if not isfinite(result) or result <= 0:
        raise PaperLedgerError(f"{label} must be finite and positive")
    return result


def _signal_key(signal_date: str, target_weights: dict[str, float]) -> str:
    canonical = json.dumps(target_weights, sort_keys=True, separators=(",", ":"))
    return f"{signal_date}|{canonical}"


def rebalance(
    state: dict[str, Any],
    *,
    signal_date: str,
    session_date: str,
    target_weights: dict[str, float],
    open_prices: dict[str, float],
    lot_sizes: dict[str, int],
    close_prices: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Apply one signal at a later session open; return a new state copy.

    Target weights are long-only fractions of NAV. Orders are rounded down to
    whole lots. Sells are processed before buys. If cash is insufficient, buys
    are reduced to the affordable whole-lot quantity; no margin is assumed.
    """
    result = deepcopy(state)
    if result.get("schema_version") != SCHEMA_VERSION:
        raise PaperLedgerError("unsupported paper-ledger schema version")
    if result.get("execution_mode") != "paper_only" or result.get("execution_enabled") is not False:
        raise PaperLedgerError("paper ledger safety flags are invalid")
    try:
        date.fromisoformat(signal_date)
        date.fromisoformat(session_date)
    except (TypeError, ValueError) as exc:
        raise PaperLedgerError("signal_date and session_date must be ISO dates") from exc
    if signal_date >= session_date:
        raise PaperLedgerError("signal_date must be earlier than session_date")
    if session_date in result["processed_sessions"]:
        return result
    if result["processed_sessions"] and session_date <= result["processed_sessions"][-1]:
        raise PaperLedgerError("session_date must move forward chronologically")
    if not isinstance(target_weights, dict):
        raise PaperLedgerError("target_weights must be a mapping")

    clean_weights: dict[str, float] = {}
    for symbol, raw_weight in target_weights.items():
        try:
            weight = float(raw_weight)
        except (TypeError, ValueError) as exc:
            raise PaperLedgerError(f"invalid target weight for {symbol!r}") from exc
        if not symbol or not isfinite(weight) or weight < 0 or weight > 1:
            raise PaperLedgerError(f"invalid target weight for {symbol!r}")
        if weight > 0:
            clean_weights[str(symbol)] = weight
    if sum(clean_weights.values()) > 1.0000001:
        raise PaperLedgerError("target weights cannot exceed 100% gross exposure")

    signal_key = _signal_key(signal_date, clean_weights)
    if signal_key in result["processed_signals"]:
        result["processed_sessions"].append(session_date)
        result["ledger"].append({
            "event": "signal_already_processed",
            "signal_date": signal_date,
            "session_date": session_date,
        })
        marks = close_prices or open_prices
        marked_value = 0.0
        for symbol, quantity in result["holdings"].items():
            if symbol not in marks:
                raise PaperLedgerError(f"missing mark price for holding {symbol}")
            marked_value += int(quantity) * _positive_number(marks[symbol], f"mark price for {symbol}")
        result["last_mark"] = {
            "date": session_date,
            "cash": round(float(result["cash"]), 8),
            "holdings_value": round(marked_value, 8),
            "nav": round(float(result["cash"]) + marked_value, 8),
            "holdings": dict(sorted(result["holdings"].items())),
        }
        result["ledger"].append({"event": "session_mark", **result["last_mark"]})
        return result
    if result["processed_sessions"] and signal_date < result["processed_sessions"][-1]:
        raise PaperLedgerError("stale signal: signal_date predates the last processed session")

    symbols = sorted(set(result["holdings"]) | set(clean_weights))
    for symbol in symbols:
        if symbol not in open_prices or symbol not in lot_sizes:
            raise PaperLedgerError(f"missing open price or lot size for {symbol}")
        _positive_number(open_prices[symbol], f"open price for {symbol}")
        lot = lot_sizes[symbol]
        if not isinstance(lot, int) or lot < 1:
            raise PaperLedgerError(f"lot size for {symbol} must be a positive integer")

    open_px = {s: float(open_prices[s]) for s in symbols}
    nav_at_open = float(result["cash"]) + sum(
        int(qty) * open_px[s] for s, qty in result["holdings"].items()
    )
    if nav_at_open <= 0:
        raise PaperLedgerError("portfolio NAV at session open must be positive")

    desired_qty: dict[str, int] = {}
    for symbol in symbols:
        lot = lot_sizes[symbol]
        raw_qty = nav_at_open * clean_weights.get(symbol, 0.0) / open_px[symbol]
        desired_qty[symbol] = floor(raw_qty / lot) * lot

    fee_rate = float(result["fee_bps"]) / 10000.0
    slip_rate = float(result["slippage_bps"]) / 10000.0
    fills = []

    # Reduce exposure first, releasing cash before any purchases.
    for symbol in symbols:
        current = int(result["holdings"].get(symbol, 0))
        target = desired_qty[symbol]
        quantity = max(0, current - target)
        lot = lot_sizes[symbol]
        quantity = (quantity // lot) * lot
        if quantity == 0:
            continue
        fill_price = open_px[symbol] * (1 - slip_rate)
        notional = quantity * fill_price
        fee = notional * fee_rate
        result["cash"] += notional - fee
        remaining = current - quantity
        if remaining:
            result["holdings"][symbol] = remaining
        else:
            result["holdings"].pop(symbol, None)
        fill = {
            "event": "paper_fill", "session_date": session_date,
            "signal_date": signal_date, "symbol": symbol, "side": "SELL",
            "quantity": quantity, "fill_price": round(fill_price, 8),
            "fee": round(fee, 8), "notional": round(notional, 8),
        }
        fills.append(fill)

    # Add exposure only after sells; never borrow cash or create short positions.
    for symbol in symbols:
        current = int(result["holdings"].get(symbol, 0))
        target = desired_qty[symbol]
        quantity = max(0, target - current)
        lot = lot_sizes[symbol]
        affordable_lots = floor(
            float(result["cash"]) /
            (lot * open_px[symbol] * (1 + slip_rate) * (1 + fee_rate))
        )
        quantity = min(quantity, affordable_lots * lot)
        if quantity == 0:
            continue
        fill_price = open_px[symbol] * (1 + slip_rate)
        notional = quantity * fill_price
        fee = notional * fee_rate
        total_cost = notional + fee
        if total_cost > result["cash"] + 1e-8:
            raise PaperLedgerError("internal cash constraint violated")
        result["cash"] -= total_cost
        result["holdings"][symbol] = current + quantity
        fill = {
            "event": "paper_fill", "session_date": session_date,
            "signal_date": signal_date, "symbol": symbol, "side": "BUY",
            "quantity": quantity, "fill_price": round(fill_price, 8),
            "fee": round(fee, 8), "notional": round(notional, 8),
        }
        fills.append(fill)

    result["ledger"].extend(fills)
    result["processed_sessions"].append(session_date)
    result["processed_signals"].append(signal_key)

    marks = close_prices or open_prices
    marked_value = 0.0
    for symbol, quantity in result["holdings"].items():
        if symbol not in marks:
            raise PaperLedgerError(f"missing mark price for holding {symbol}")
        marked_value += int(quantity) * _positive_number(marks[symbol], f"mark price for {symbol}")
    result["last_mark"] = {
        "date": session_date,
        "cash": round(float(result["cash"]), 8),
        "holdings_value": round(marked_value, 8),
        "nav": round(float(result["cash"]) + marked_value, 8),
        "holdings": dict(sorted(result["holdings"].items())),
    }
    result["ledger"].append({"event": "session_mark", **result["last_mark"]})
    return result


def save_state(path: str | Path, state: dict[str, Any]) -> None:
    """Atomically persist state to avoid partially-written JSON on interruption."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".tmp")
    temporary.write_text(
        json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    os.replace(temporary, target)


def load_state(path: str | Path) -> dict[str, Any]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if payload.get("schema_version") != SCHEMA_VERSION:
        raise PaperLedgerError("unsupported paper-ledger schema version")
    if payload.get("execution_mode") != "paper_only" or payload.get("execution_enabled") is not False:
        raise PaperLedgerError("state is not marked paper-only")
    return payload
