"""Deterministic calendar aggregation of validated MOEX daily candles."""
from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta
from typing import Any


class BarAggregationError(ValueError):
    pass


def _session_date(row: dict[str, Any]) -> date:
    value = row.get("date") or row.get("begin")
    if value is None:
        raise BarAggregationError("Daily candle is missing date/begin")
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError as exc:
        raise BarAggregationError(f"Invalid daily candle date: {value!r}") from exc


def _validated_daily_rows(rows: list[dict[str, Any]]) -> list[tuple[date, dict[str, Any]]]:
    parsed: list[tuple[date, dict[str, Any]]] = []
    seen: set[date] = set()
    for row in rows:
        day = _session_date(row)
        if day in seen:
            raise BarAggregationError(f"Duplicate daily candle date: {day.isoformat()}")
        seen.add(day)
        try:
            opening, high, low, close = (
                float(row[key]) for key in ("open", "high", "low", "close")
            )
            volume = float(row.get("volume") or 0)
        except (KeyError, TypeError, ValueError) as exc:
            raise BarAggregationError(f"Missing/invalid OHLCV for {day.isoformat()}") from exc
        values = (opening, high, low, close, volume)
        if any(value != value or value in (float("inf"), float("-inf")) for value in values):
            raise BarAggregationError(f"Non-finite OHLCV for {day.isoformat()}")
        if min(opening, high, low, close) <= 0 or volume < 0:
            raise BarAggregationError(f"Non-positive price or negative volume for {day.isoformat()}")
        if low > min(opening, close) or high < max(opening, close) or low > high:
            raise BarAggregationError(f"Invalid OHLC range for {day.isoformat()}")
        parsed.append((day, {
            "open": opening, "high": high, "low": low,
            "close": close, "volume": volume,
        }))
    parsed.sort(key=lambda item: item[0])
    return parsed


def _period_key(day: date, timeframe: str) -> tuple[str, date, date]:
    if timeframe == "weekly":
        start = day - timedelta(days=day.weekday())
        end = start + timedelta(days=6)
        return start.isoformat(), start, end
    if timeframe == "monthly":
        start = day.replace(day=1)
        end = day.replace(day=calendar.monthrange(day.year, day.month)[1])
        return start.strftime("%Y-%m"), start, end
    raise BarAggregationError(f"Unsupported aggregation timeframe: {timeframe}")


def aggregate_daily_bars(
    daily_rows: list[dict[str, Any]],
    timeframe: str,
    as_of: date | str | None = None,
    exclude_incomplete: bool = True,
) -> list[dict[str, Any]]:
    """Aggregate daily OHLCV into weekly/monthly bars; never invent missing sessions.

    A period containing the as_of date is treated as incomplete and excluded by
    default. Exchange holidays are naturally represented by fewer observed rows.
    """
    if timeframe not in {"weekly", "monthly"}:
        raise BarAggregationError("timeframe must be 'weekly' or 'monthly'")
    if isinstance(as_of, str):
        try:
            as_of_date = date.fromisoformat(as_of)
        except ValueError as exc:
            raise BarAggregationError(f"Invalid as_of date: {as_of!r}") from exc
    else:
        as_of_date = as_of or date.today()

    parsed = _validated_daily_rows(daily_rows)
    groups: dict[str, dict[str, Any]] = {}
    for day, values in parsed:
        key, period_start, period_end = _period_key(day, timeframe)
        if exclude_incomplete and period_start <= as_of_date <= period_end:
            continue
        if period_start > as_of_date:
            continue
        if key not in groups:
            groups[key] = {
                "period": key,
                "period_start": period_start.isoformat(),
                "period_end": period_end.isoformat(),
                "open": values["open"],
                "high": values["high"],
                "low": values["low"],
                "close": values["close"],
                "volume": values["volume"],
                "observed_daily_sessions": 1,
                "source": "derived_from_validated_daily_ISS_candles",
            }
        else:
            group = groups[key]
            group["high"] = max(group["high"], values["high"])
            group["low"] = min(group["low"], values["low"])
            group["close"] = values["close"]
            group["volume"] += values["volume"]
            group["observed_daily_sessions"] += 1
    return [groups[key] for key in sorted(groups)]
