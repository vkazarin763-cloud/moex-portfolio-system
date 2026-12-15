"""Carver instrument-return correlation estimator, matching public pysystemtrade defaults.

Input series are daily subsystem P/L. The implementation converts them to cumulative
index levels, forward-fills, samples weekly (Sunday week end), differences the index,
then estimates expanding exponentially weighted correlations (span 25, min 20).
Negative correlations are floored at zero. This is a research diagnostic; no IDM
or portfolio weights are generated here.
"""
from __future__ import annotations

import math
from datetime import date, timedelta
from statistics import mean


FREQUENCY_DAYS = 7
EWMA_SPAN = 25
MIN_PERIODS = 20
DM_MAX = 2.5


def _weekly_index_returns(series: dict[str, float]) -> dict[str, float]:
    if not series:
        return {}
    dates = sorted(series)
    if len(set(dates)) != len(dates):
        raise ValueError("daily P/L dates must be unique")
    cumulative = 0.0
    levels = {}
    for day in dates:
        value = float(series[day])
        if not math.isfinite(value):
            raise ValueError(f"non-finite daily P/L on {day}")
        cumulative += value
        levels[day] = cumulative

    first = date.fromisoformat(dates[0])
    last = date.fromisoformat(dates[-1])
    # pandas resample("W").last(): Sunday-ending calendar weeks.
    first_sunday = first + timedelta(days=(6 - first.weekday()) % 7)
    last_sunday = last + timedelta(days=(6 - last.weekday()) % 7)
    weekly_levels = {}
    cursor = first_sunday
    latest_level = None
    date_index = 0
    while cursor <= last_sunday:
        while date_index < len(dates) and date.fromisoformat(dates[date_index]) <= cursor:
            latest_level = levels[dates[date_index]]
            date_index += 1
        if latest_level is not None:
            weekly_levels[cursor.isoformat()] = latest_level
        cursor += timedelta(days=7)

    result = {}
    previous = None
    for week, level in weekly_levels.items():
        if previous is not None:
            result[week] = level - previous
        previous = level
    return result


def _ewma_pair_corr(x: list[float], y: list[float], span: int, min_periods: int) -> float | None:
    if len(x) != len(y):
        raise ValueError("paired series lengths differ")
    alpha = 2.0 / (span + 1.0)
    decay = 1.0 - alpha
    sw = sw2 = sx = sy = sxx = syy = sxy = 0.0
    count = 0
    answer = None
    for left, right in zip(x, y):
        sw = 1.0 + decay * sw
        sw2 = 1.0 + decay * decay * sw2
        sx = left + decay * sx
        sy = right + decay * sy
        sxx = left * left + decay * sxx
        syy = right * right + decay * syy
        sxy = left * right + decay * sxy
        count += 1
        if count < min_periods:
            answer = None
            continue
        vx = sxx / sw - (sx / sw) ** 2
        vy = syy / sw - (sy / sw) ** 2
        cov = sxy / sw - (sx / sw) * (sy / sw)
        denom = math.sqrt(max(vx, 0.0) * max(vy, 0.0))
        answer = cov / denom if denom > 0 else None
    return answer


def build_instrument_correlation_history(
    daily_pnl_by_instrument: dict[str, dict[str, float]],
    *,
    span: int = EWMA_SPAN,
    min_periods: int = MIN_PERIODS,
    floor_at_zero: bool = True,
) -> dict:
    if span <= 0 or min_periods <= 1:
        raise ValueError("span must be positive and min_periods must exceed one")
    instruments = sorted(daily_pnl_by_instrument)
    if len(instruments) < 2:
        raise ValueError("at least two instruments are required")
    if any(not values for values in daily_pnl_by_instrument.values()):
        raise ValueError("each instrument requires non-empty daily P/L history")
    weekly = {name: _weekly_index_returns(values) for name, values in daily_pnl_by_instrument.items()}
    all_weeks = sorted(set().union(*(set(values) for values in weekly.values())))
    history = []
    for end_index, week in enumerate(all_weeks):
        row = {"date": week, "correlations": {}, "observation_counts": {}}
        for left in instruments:
            row["correlations"][left] = {}
            row["observation_counts"][left] = {}
            for right in instruments:
                common = [
                    day for day in all_weeks[: end_index + 1]
                    if day in weekly[left] and day in weekly[right]
                ]
                x = [weekly[left][day] for day in common]
                y = [weekly[right][day] for day in common]
                count = len(common)
                corr = _ewma_pair_corr(x, y, span, min_periods) if count >= min_periods else None
                if corr is not None and floor_at_zero and left != right:
                    corr = max(0.0, corr)
                if left == right and corr is not None:
                    corr = 1.0
                row["correlations"][left][right] = round(corr, 8) if corr is not None else None
                row["observation_counts"][left][right] = count
        # Match pysystemtrade's cleaning: active pairs with missing estimates
        # use the average available off-diagonal correlation; inactive pairs
        # use the boring 0.99 fallback. Flooring is applied after cleaning.
        active = {
            name for name in instruments
            if any(day <= week for day in weekly[name])
        }
        available = [
            row["correlations"][left][right]
            for i, left in enumerate(instruments)
            for right in instruments[i + 1:]
            if row["correlations"][left][right] is not None
        ]
        average_corr = sum(available) / len(available) if available else 0.99
        for left in instruments:
            for right in instruments:
                value = row["correlations"][left][right]
                if value is None:
                    value = average_corr if left in active and right in active else 0.99
                if left == right:
                    value = 1.0
                elif floor_at_zero:
                    value = max(0.0, value)
                row["correlations"][left][right] = round(value, 8)
        history.append(row)
    # correlation_over_time() defaults to annual fitting intervals (12M/365D).
    # It estimates from an expanding history, then holds each estimate until
    # the next annual fitting boundary. The first period has no estimate and
    # uses the 0.99 boring-correlation fallback.
    daily_dates = sorted(set().union(*(set(values) for values in daily_pnl_by_instrument.values())))
    first_day = date.fromisoformat(daily_dates[0])
    last_day = date.fromisoformat(daily_dates[-1])
    boundaries = [last_day]
    while boundaries[-1] - timedelta(days=365) >= first_day:
        boundaries.append(boundaries[-1] - timedelta(days=365))
    boundaries.reverse()
    snapshots = []
    if boundaries:
        start_boundary = boundaries[0]
        fallback = {
            left: {right: (1.0 if left == right else 0.99) for right in instruments}
            for left in instruments
        }
        snapshots.append({
            "date": start_boundary.isoformat(),
            "fit_end_exclusive": start_boundary.isoformat(),
            "correlations": fallback,
            "observation_counts": {
                left: {right: 0 for right in instruments} for left in instruments
            },
            "no_data_fallback": True,
        })
        for boundary in boundaries[1:-1]:
            eligible = [
                row for row in history
                if row["date"] < boundary.isoformat()
            ]
            if eligible:
                selected = eligible[-1]
                snapshots.append({
                    "date": boundary.isoformat(),
                    "fit_end_exclusive": boundary.isoformat(),
                    "correlations": selected["correlations"],
                    "observation_counts": selected["observation_counts"],
                    "no_data_fallback": False,
                })
    return {
        "method": "Daily subsystem P/L -> cumulative index -> forward-filled Sunday weekly index levels -> weekly differences -> expanding EWMA Pearson correlation (span 25 weekly observations, min 20); annual expanding refits (365D), held between refits.",
        "frequency": "W (Sunday week-end)",
        "refit_frequency": "365D (pysystemtrade correlation_over_time default interval_frequency=12M)",
        "ewma_span_weekly_observations": span,
        "minimum_weekly_observations": min_periods,
        "cleaning": "Matches public pysystemtrade missing-correlation cleaning: average available off-diagonal correlation for active pairs; 0.99 fallback for inactive pairs or when no estimate exists.",
        "floor_at_zero": floor_at_zero,
        "weekly_history": history,
        "history": snapshots,
        "latest": snapshots[-1] if snapshots else None,
        "positions_or_idm_generated": False,
    }
