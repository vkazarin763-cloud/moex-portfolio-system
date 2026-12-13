from __future__ import annotations

import hashlib
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import requests

from signal_hub.technical_confirmation import _clean_closed_bars


HORIZONS = (1, 4, 24, 72)
MAX_SYMBOLS_PER_RUN = 15


def make_observation_key(observation: dict[str, Any]) -> str:
    raw = "|".join((
        str(observation.get("symbol") or ""),
        str(observation.get("direction") or ""),
        str(observation.get("trigger") or ""),
        str(observation.get("observed_h1_at") or ""),
    ))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def calculate_forward_outcomes(
    observation: dict[str, Any], closed_bars: list[dict[str, Any]]
) -> tuple[dict[str, Any], list[int]]:
    """Measure directional close return and MFE/MAE over completed H1 horizons."""
    observed = datetime.fromisoformat(
        str(observation["observed_h1_at"]).replace("Z", "+00:00")
    )
    if observed.tzinfo is None:
        observed = observed.replace(tzinfo=timezone.utc)
    observed = observed.astimezone(timezone.utc)
    reference = float(observation["reference_price"])
    if reference <= 0:
        return {}, []

    after = [
        bar for bar in closed_bars
        if bar.get("timestamp") and bar["timestamp"].astimezone(timezone.utc) > observed
    ]
    direction = str(observation["direction"]).upper()
    if direction not in {"LONG", "SHORT"}:
        return {}, []

    outcomes: dict[str, Any] = {}
    completed: list[int] = []
    for horizon in HORIZONS:
        if len(after) < horizon:
            continue
        window = after[:horizon]
        last_close = float(window[-1]["close"])
        if last_close <= 0:
            continue
        if direction == "LONG":
            close_return = (last_close / reference - 1.0) * 100.0
            favorable = (max(float(x["high"]) for x in window) / reference - 1.0) * 100.0
            adverse = (1.0 - min(float(x["low"]) for x in window) / reference) * 100.0
        else:
            close_return = (reference - last_close) / reference * 100.0
            favorable = (reference - min(float(x["low"]) for x in window)) / reference * 100.0
            adverse = (max(float(x["high"]) for x in window) - reference) / reference * 100.0
        outcomes[str(horizon)] = {
            "h1_bars": horizon,
            "as_of": window[-1]["timestamp"].isoformat(),
            "close_return_pct": round(close_return, 5),
            "max_favorable_pct": round(favorable, 5),
            "max_adverse_pct": round(adverse, 5),
            "close_price": round(last_close, 8),
        }
        completed.append(horizon)
    return outcomes, completed


def update_pending_outcomes(client, pending: list[dict[str, Any]], *, now=None,
                            request_spacing_seconds: float = 0.32,
                            max_symbols: int = MAX_SYMBOLS_PER_RUN) -> dict[str, Any]:
    """Refresh pending observations using completed Finam H1 bars only."""
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    current = current.astimezone(timezone.utc)

    by_symbol: dict[str, list[dict[str, Any]]] = {}
    for item in pending:
        by_symbol.setdefault(str(item["symbol"]), []).append(item)
    selected = list(by_symbol.items())[:max(0, max_symbols)]
    updates: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    last_request = 0.0

    for symbol, observations in selected:
        wait = request_spacing_seconds - (time.monotonic() - last_request)
        if last_request and wait > 0:
            time.sleep(wait)
        start_values = []
        for item in observations:
            stamp = datetime.fromisoformat(str(item["observed_h1_at"]).replace("Z", "+00:00"))
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            start_values.append(stamp.astimezone(timezone.utc))
        start = min(start_values) - timedelta(hours=2)
        try:
            raw = None
            for attempt in range(4):
                try:
                    raw = client.historical_bars(symbol, "TIME_FRAME_H1", start, current)
                    last_request = time.monotonic()
                    break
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
            bars, quality = _clean_closed_bars(raw or [], timeframe="H1", now=current)
            for item in observations:
                new_outcomes, completed = calculate_forward_outcomes(item, bars)
                updates.append({
                    "observation_key": item["observation_key"],
                    "outcomes": new_outcomes,
                    "completed_horizons": completed,
                    "checked": True,
                    "bars_available": len(bars),
                    "data_quality": quality,
                })
        except Exception as exc:
            errors.append({
                "symbol": symbol,
                "error": f"{type(exc).__name__}: {str(exc)[:180]}",
            })
            # Mark failed fetches as checked so one unavailable symbol cannot
            # monopolize the front of the pending queue on every scan.
            for item in observations:
                updates.append({
                    "observation_key": item["observation_key"],
                    "outcomes": {},
                    "completed_horizons": [],
                    "checked": True,
                    "fetch_error": f"{type(exc).__name__}: {str(exc)[:120]}",
                })
    return {
        "status": "updated" if updates else ("errors" if errors else "no_pending_observations"),
        "pending_observations": len(pending),
        "symbols_checked": len(selected),
        "observation_rows_checked": len(updates),
        "new_horizon_results": sum(len(x["completed_horizons"]) for x in updates),
        "errors": errors[:10],
        "updates": updates,
        "max_symbols_per_run": max_symbols,
        "real_orders_enabled": False,
    }
