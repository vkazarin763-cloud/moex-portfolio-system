#!/usr/bin/env python3
"""Daily cross-sectional strategy discovery against cash/deposit hurdles.

Read-only research on the persisted MOEX candle archive. No broker access,
orders, parameter optimization, or live execution.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

try:
    from scripts.multi_timeframe_strategy_research import load_calendar, read_rows, merge_daily_sessions
except ModuleNotFoundError:
    from multi_timeframe_strategy_research import load_calendar, read_rows, merge_daily_sessions

COST_PER_TURNOVER = 0.001  # 10 bp for each 100% of one-way portfolio turnover
REBALANCE_EVERY = 5
MAX_HOLDINGS = 10
MIN_COMMON_DATES = 900
MIN_UNIVERSE = 10
LOOKBACKS = {"momentum_60": 60, "momentum_120": 120,
             "mean_reversion_20": 20, "donchian_55": 55,
             "trend_50_200": 200}


def load_universe(data_dir: Path, calendar_path: Path) -> tuple[list[str], dict[str, dict[str, list[dict[str, Any]]]], dict[str, Any]]:
    mapping = load_calendar(calendar_path)
    files = sorted(data_dir.glob("*_daily.csv"))
    histories: dict[str, dict[str, list[dict[str, Any]]]] = {}
    exclusions: Counter[str] = Counter()
    audit_totals: Counter[str] = Counter()
    instrument_audit: dict[str, dict[str, int]] = {}
    for path in files:
        symbol = path.name.removesuffix("_daily.csv")
        try:
            rows, audit = read_rows(path, mapping)
        except ValueError:
            exclusions["duplicate_timestamps"] += 1
            continue
        instrument_audit[symbol] = {k: int(v) for k, v in audit.items() if isinstance(v, int)}
        for key, value in audit.items():
            if isinstance(value, int):
                audit_totals[key] += value
        if audit["invalid"] or audit["duplicates"]:
            exclusions["invalid_or_duplicate_rows"] += 1
            continue
        daily = merge_daily_sessions(rows)
        if len(daily) < 260:
            exclusions["insufficient_history"] += 1
            continue
        histories[symbol] = {"rows": daily}
    if len(histories) < MIN_UNIVERSE:
        raise SystemExit(f"Only {len(histories)} instruments have at least 260 clean daily bars; need {MIN_UNIVERSE}.")
    # Find the largest clean common-date panel without filling missing prices.
    # Remove only symbols that prevent a sufficiently long common comparison.
    removed_for_overlap: list[dict[str, Any]] = []
    common = set.intersection(*(set(x["date"] for x in item["rows"]) for item in histories.values()))
    while len(common) < MIN_COMMON_DATES and len(histories) > MIN_UNIVERSE:
        best_symbol, best_dates, best_key = None, set(), None
        for candidate in histories:
            others = [set(row["date"] for row in x["rows"]) for s, x in histories.items() if s != candidate]
            candidate_dates = set.intersection(*others) if others else set()
            candidate_key = (len(candidate_dates), -len(histories[candidate]["rows"]), candidate)
            if best_key is None or candidate_key > best_key:
                best_symbol, best_dates, best_key = candidate, candidate_dates, candidate_key
        if best_symbol is None or len(best_dates) < len(common):
            break
        removed_for_overlap.append({"symbol": best_symbol, "daily_bars": len(histories[best_symbol]["rows"])})
        histories.pop(best_symbol)
        common = best_dates
    dates = sorted(common)
    if len(dates) < MIN_COMMON_DATES:
        raise SystemExit(f"Only {len(dates)} common trading dates across {len(histories)} instruments; need {MIN_COMMON_DATES} dates and at least {MIN_UNIVERSE} instruments.")
    panel: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for symbol, item in histories.items():
        by_date = {x["date"]: x for x in item["rows"]}
        panel[symbol] = {"rows": [by_date[d] for d in dates]}
    return dates, panel, {"instrument_count": len(panel), "common_dates": len(dates), "minimum_common_dates": MIN_COMMON_DATES,
                          "first_date": dates[0], "last_date": dates[-1],
                          "removed_for_common_date_overlap": removed_for_overlap,
                          "audit_totals": dict(audit_totals),
                          "per_instrument_audit": instrument_audit,
                          "exclusions": dict(exclusions)}


def select_symbols(closes: dict[str, list[float]], highs: dict[str, list[float]],
                   index: int, strategy: str) -> list[str]:
    """Select names using information available at the completed prior close."""
    scores: list[tuple[float, str]] = []
    for symbol, values in closes.items():
        lookback = LOOKBACKS[strategy]
        if index < lookback:
            continue
        last = values[index]
        prior = values[index - lookback]
        if prior <= 0:
            continue
        momentum = last / prior - 1.0
        if strategy in ("momentum_60", "momentum_120"):
            if momentum > 0:
                scores.append((momentum, symbol))
        elif strategy == "mean_reversion_20":
            scores.append((momentum, symbol))
        elif strategy == "donchian_55":
            prior_high = max(highs[symbol][index - 55:index])
            if last > prior_high:
                scores.append((momentum, symbol))
        elif strategy == "trend_50_200":
            sma50 = statistics.fmean(values[index - 49:index + 1])
            sma200 = statistics.fmean(values[index - 199:index + 1])
            momentum50 = last / values[index - 50] - 1.0
            if last > sma200 and sma50 > sma200 and momentum50 > 0:
                scores.append((momentum50, symbol))
    reverse = strategy != "mean_reversion_20"
    scores.sort(key=lambda x: (x[0], x[1]), reverse=reverse)
    chosen = [symbol for _, symbol in scores[:MAX_HOLDINGS]]
    return chosen


def portfolio_returns(dates: list[str], panel: dict[str, dict[str, list[dict[str, Any]]]],
                      strategy: str, start: int, end: int) -> list[float]:
    symbols = sorted(panel)
    closes = {s: [x["close"] for x in panel[s]["rows"]] for s in symbols}
    highs = {s: [x["high"] for x in panel[s]["rows"]] for s in symbols}
    opens = {s: [x["open"] for x in panel[s]["rows"]] for s in symbols}
    weights: dict[str, float] = {}
    returns: list[float] = []
    for i in range(start, end - 1):
        cost = 0.0
        if (i - start) % REBALANCE_EVERY == 0:
            chosen = select_symbols(closes, highs, i - 1, strategy)
            target = {s: 1.0 / len(chosen) for s in chosen} if chosen else {}
            turnover = sum(abs(target.get(s, 0.0) - weights.get(s, 0.0))
                           for s in set(target) | set(weights))
            cost = COST_PER_TURNOVER * turnover
            weights = target
        gross = 0.0
        individual: dict[str, float] = {}
        for symbol, weight in weights.items():
            px0, px1 = opens[symbol][i], opens[symbol][i + 1]
            if px0 <= 0 or px1 <= 0:
                continue
            ret = px1 / px0 - 1.0
            individual[symbol] = ret
            gross += weight * ret
        net = gross - cost
        returns.append(net)
        denominator = 1.0 + gross
        if denominator > 0:
            weights = {s: w * (1.0 + individual.get(s, 0.0)) / denominator
                       for s, w in weights.items() if s in individual}
    # Charge liquidation at the end of the evaluated window.
    if weights and returns:
        returns[-1] -= COST_PER_TURNOVER * sum(abs(w) for w in weights.values())
    return returns


def equal_weight_buy_hold(panel: dict[str, dict[str, list[dict[str, Any]]]], start: int, end: int) -> list[float]:
    symbols = sorted(panel)
    weights = {s: 1.0 / len(symbols) for s in symbols}
    rows = {s: panel[s]["rows"] for s in symbols}
    out = []
    for i in range(start, end - 1):
        gross = sum(w * (rows[s][i + 1]["open"] / rows[s][i]["open"] - 1.0)
                    for s, w in weights.items())
        out.append(gross)
        denominator = 1.0 + gross
        weights = {s: w * (rows[s][i + 1]["open"] / rows[s][i]["open"]) / denominator
                   for s, w in weights.items()}
    if out:
        out[0] -= COST_PER_TURNOVER
        out[-1] -= COST_PER_TURNOVER
    return out


def calc_metrics(values: list[float], start_date: str, end_date: str) -> dict[str, Any]:
    if not values:
        return {"observations": 0, "total_return_pct": None, "cagr_pct": None,
                "max_drawdown_pct": None, "sharpe": None}
    equity, peak, max_dd = 1.0, 1.0, 0.0
    for r in values:
        equity *= 1.0 + r
        peak = max(peak, equity)
        max_dd = min(max_dd, equity / peak - 1.0)
    days = max((date.fromisoformat(end_date) - date.fromisoformat(start_date)).days, 1)
    years = days / 365.25
    mean = statistics.fmean(values)
    vol = statistics.pstdev(values) if len(values) > 1 else 0.0
    sharpe = mean / vol * math.sqrt(len(values) / years) if vol > 0 else None
    cagr = equity ** (1.0 / years) - 1.0 if equity > 0 else None
    return {"observations": len(values), "total_return_pct": (equity - 1.0) * 100.0,
            "cagr_pct": cagr * 100.0 if cagr is not None else None,
            "max_drawdown_pct": max_dd * 100.0, "sharpe": sharpe}


def deposit_metrics(start_date: str, end_date: str, annual_rate: float) -> dict[str, float]:
    years = (date.fromisoformat(end_date) - date.fromisoformat(start_date)).days / 365.25
    total = ((1.0 + annual_rate) ** years - 1.0) * 100.0
    return {"annual_rate_pct": annual_rate * 100.0, "total_return_pct": total}


def run(data_dir: Path, calendar_path: Path, output_dir: Path,
        deposit_rates: list[float]) -> dict[str, Any]:
    dates, panel, coverage = load_universe(data_dir, calendar_path)
    calendar_doc = json.loads(calendar_path.read_text(encoding="utf-8"))
    first_usable = max(LOOKBACKS.values()) + 1
    windows: list[tuple[str, int, int]] = [("full", first_usable, len(dates) - 1)]
    for year in sorted({date.fromisoformat(d).year for d in dates}):
        idx = [i for i, d in enumerate(dates) if date.fromisoformat(d).year == year]
        if len(idx) >= 100 and idx[0] > first_usable:
            windows.append((str(year), idx[0], idx[-1] + 1))
    results = []
    for period, start, end in windows:
        if end - start < 100:
            continue
        start_date, end_date = dates[start], dates[end - 1]
        for strategy in (*LOOKBACKS.keys(), "equal_weight_buy_hold"):
            values = (equal_weight_buy_hold(panel, start, end) if strategy == "equal_weight_buy_hold"
                      else portfolio_returns(dates, panel, strategy, start, end))
            metrics = calc_metrics(values, start_date, end_date)
            results.append({"period": period, "strategy": strategy,
                            "start_date": start_date, "end_date": end_date,
                            "rebalance_every_sessions": REBALANCE_EVERY,
                            "max_holdings": MAX_HOLDINGS,
                            "one_way_cost_bps": COST_PER_TURNOVER * 10000,
                            **metrics})
    deposit = []
    full_start, full_end = dates[first_usable], dates[-2]
    for rate in deposit_rates:
        deposit.append({"period": "full", "start_date": full_start, "end_date": full_end,
                        **deposit_metrics(full_start, full_end, rate)})
    report = {"run_date": date.today().isoformat(), "read_only": True,
              "live_trading": False, "broker_access": False,
              "data_source": "persisted MOEX ISS daily candles; official calendar session mapping",
              "coverage": coverage,
              "calendar": {"coverage_complete": bool(calendar_doc.get("coverage_complete", False)),
                           "unmapped_calendar_dates": calendar_doc.get("unmapped_calendar_dates", 0),
                           "policy": "official trade_session_date mapping where available; source weekday fallback otherwise; unmapped weekends excluded"},
              "method": {"signal": "formed on completed daily close; execution at next session open",
                         "portfolio": "long-only equal weight; up to 10 holdings",
                         "rebalance": f"every {REBALANCE_EVERY} common trading sessions",
                         "cost": "10 bps per 100% one-way portfolio turnover; includes entry and liquidation",
                         "parameter_optimization": False,
                         "universe": "intersection of clean stored daily histories; no forward fill",
                         "strategies": {
                             "momentum_60": "top 10 positive 60-session returns",
                             "momentum_120": "top 10 positive 120-session returns",
                             "mean_reversion_20": "10 largest negative 20-session returns",
                             "donchian_55": "close above prior 55-session high, ranked by 55-session return",
                             "trend_50_200": "close and SMA50 above SMA200; rank by positive 50-session return",
                             "equal_weight_buy_hold": "equal-weight buy-and-hold control"}},
              "deposit_hurdle_scenarios": deposit,
              "results": results,
              "limitations": ["Deposit rates are constant-rate sensitivity scenarios, not actual historical bank-offer data.",
                              "The tested universe is a bounded current eligible sample and may contain survivorship bias.",
                              "Corporate actions/dividends are not independently adjusted or verified.",
                              "Equal-weight portfolio results are hypothetical; taxes, account-specific fees and liquidity impact are not modeled.",
                              "The 2026 calendar-year window is partial if the dataset ends before year-end.",
                              "A common-date intersection may reduce the usable history and instrument count."]}
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "daily_strategy_discovery.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    with (output_dir / "daily_strategy_discovery.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(results[0]) if results else ["period", "strategy"])
        writer.writeheader()
        writer.writerows(results)
    print(json.dumps({"coverage": coverage, "results": len(results), "deposit_scenarios": len(deposit)}, ensure_ascii=False))
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", default="reports/multi_timeframe_candles")
    parser.add_argument("--calendar", default="reports/moex_stock_calendar.json")
    parser.add_argument("--output-dir", default="reports")
    parser.add_argument("--deposit-rates", default="0.10,0.15,0.20",
                        help="Annual constant-rate sensitivity scenarios, comma-separated fractions")
    args = parser.parse_args()
    rates = [float(x) for x in args.deposit_rates.split(",") if x.strip()]
    if any(not 0 <= x <= 1 for x in rates):
        raise SystemExit("Deposit-rate scenarios must be between 0 and 1.")
    run(Path(args.data_dir), Path(args.calendar), Path(args.output_dir), rates)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
