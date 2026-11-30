#!/usr/bin/env python3
"""M3 long-only cross-sectional portfolio simulation. Public MOEX ISS only."""
from __future__ import annotations
import csv, json, math, sys
from datetime import date
from pathlib import Path
from m2_backtest import (
    MAX_INSTRUMENTS, MIN_BARS, FEE_BPS, SLIPPAGE_BPS,
    audit_price_data, load_candidates, load_history, strategy_positions,
)

MAX_HOLDINGS = 10
MAX_WEIGHT = 0.10
MIN_COMMON_DATES = 250
COST_RATE = (FEE_BPS + SLIPPAGE_BPS) / 10000.0


def load_clean_histories():
    histories = {}
    quality = {}
    for item in load_candidates()[:MAX_INSTRUMENTS]:
        bars = load_history(item)
        if len(bars) < MIN_BARS:
            continue
        audit = audit_price_data(item["symbol"], bars)
        quality[item["symbol"]] = audit
        if audit["status"] != "no_flags":
            continue
        histories[item["symbol"]] = bars
        print(f"M3 INCLUDE {item['symbol']}: {len(bars)} bars")
    return histories, quality


def common_panel(histories):
    if not histories:
        raise RuntimeError("No quality-approved histories for M3")
    date_sets = [set(b["date"] for b in bars) for bars in histories.values()]
    common = sorted(set.intersection(*date_sets))
    if len(common) < MIN_COMMON_DATES:
        raise RuntimeError(f"Only {len(common)} common dates; need {MIN_COMMON_DATES}")
    prices = {s: {b["date"]: b["close"] for b in bars} for s, bars in histories.items()}
    return common, prices


def target_weights(symbols, histories, date_index, day, max_holdings=MAX_HOLDINGS):
    candidates = []
    for symbol in symbols:
        bars = histories[symbol]
        by_date = date_index[symbol]
        idx = by_date.get(day)
        if idx is None or idx < 20:
            continue
        pos = strategy_positions(bars[:idx + 1], "donchian_20")[-1]
        if pos <= 0:
            continue
        # Cross-sectional tie-breaker: trailing 20-observation momentum.
        close = bars[idx]["close"]
        prior = bars[idx - 20]["close"]
        momentum = close / prior - 1 if prior > 0 else -1
        candidates.append((momentum, symbol))
    candidates.sort(key=lambda x: (-x[0], x[1]))
    selected = [s for _, s in candidates[:max_holdings]]
    if not selected:
        return {}
    weight = min(MAX_WEIGHT, 1.0 / len(selected))
    return {s: weight for s in selected}


def calc_metrics(returns, turnover, holdings):
    if not returns:
        raise RuntimeError("No portfolio return observations")
    equity = 1.0
    peak = 1.0
    max_dd = 0.0
    for r in returns:
        equity *= 1 + r
        peak = max(peak, equity)
        max_dd = min(max_dd, equity / peak - 1)
    avg = sum(returns) / len(returns)
    variance = sum((x - avg) ** 2 for x in returns) / len(returns)
    sd = math.sqrt(variance)
    vol = sd * math.sqrt(252)
    sharpe = avg / sd * math.sqrt(252) if sd else 0.0
    years = len(returns) / 252
    cagr = equity ** (1 / years) - 1 if years > 0 and equity > 0 else -1.0
    return {
        "observations": len(returns), "total_return": round(equity - 1, 6),
        "cagr": round(cagr, 6), "max_drawdown": round(max_dd, 6),
        "annualized_volatility": round(vol, 6), "sharpe": round(sharpe, 4),
        "average_daily_turnover": round(sum(turnover) / len(turnover), 6),
        "average_holdings": round(sum(holdings) / len(holdings), 3),
        "positive_days": sum(x > 0 for x in returns),
    }


def run_portfolio(histories):
    symbols = sorted(histories)
    dates, prices = common_panel(histories)
    date_index = {s: {b["date"]: i for i, b in enumerate(histories[s])} for s in symbols}
    weights = {}
    portfolio_returns, benchmark_returns, turnovers, holding_counts = [], [], [], []
    asset_returns = {s: [] for s in symbols}
    previous = {}
    for i in range(len(dates) - 1):
        day, next_day = dates[i], dates[i + 1]
        target = target_weights(symbols, histories, date_index, day)
        turnover = sum(abs(target.get(s, 0.0) - previous.get(s, 0.0)) for s in symbols)
        gross = 0.0
        benchmark = 0.0
        for s in symbols:
            r = prices[s][next_day] / prices[s][day] - 1
            asset_returns[s].append(r)
            gross += target.get(s, 0.0) * r
            benchmark += r / len(symbols)
        portfolio_returns.append(gross - turnover * COST_RATE)
        benchmark_returns.append(benchmark - (COST_RATE if i == 0 else 0.0))
        turnovers.append(turnover)
        holding_counts.append(len(target))
        previous = target
    metrics = calc_metrics(portfolio_returns, turnovers, holding_counts)
    benchmark_metrics = calc_metrics(benchmark_returns, [0.0] * len(benchmark_returns), [len(symbols)] * len(benchmark_returns))
    # Pairwise Pearson correlations of asset daily returns on the same common calendar.
    correlations = []
    for i, a in enumerate(symbols):
        xa = asset_returns[a]
        ma = sum(xa) / len(xa)
        for b in symbols[i + 1:]:
            xb = asset_returns[b]
            mb = sum(xb) / len(xb)
            cov = sum((x - ma) * (y - mb) for x, y in zip(xa, xb)) / len(xa)
            va = sum((x - ma) ** 2 for x in xa) / len(xa)
            vb = sum((y - mb) ** 2 for y in xb) / len(xb)
            corr = cov / math.sqrt(va * vb) if va > 0 and vb > 0 else None
            if corr is not None:
                correlations.append(corr)
    return {
        "calendar": {"start": dates[0], "end": dates[-1], "common_dates": len(dates)},
        "portfolio": metrics,
        "equal_weight_buy_hold_benchmark": benchmark_metrics,
        "diversification": {
            "instruments": len(symbols),
            "pairwise_correlation_count": len(correlations),
            "mean_pairwise_correlation": round(sum(correlations) / len(correlations), 4) if correlations else None,
            "max_pairwise_correlation": round(max(correlations), 4) if correlations else None,
        },
        "daily": [{"date": dates[i + 1], "portfolio_return": round(portfolio_returns[i], 8),
                   "benchmark_return": round(benchmark_returns[i], 8),
                   "turnover": round(turnovers[i], 6), "holdings": holding_counts[i]}
                  for i in range(len(portfolio_returns))],
    }


def main():
    histories, quality = load_clean_histories()
    if len(histories) < 3:
        raise RuntimeError(f"Only {len(histories)} quality-approved instruments; need at least 3")
    result = run_portfolio(histories)
    report = {
        "run_date": date.today().isoformat(), "source": "public MOEX ISS daily candles",
        "read_only": True, "execution_enabled": False,
        "method": {
            "strategy": "Donchian20 long-only active signals; cross-sectional ranking by 20-observation momentum",
            "selection": f"Up to {MAX_HOLDINGS} simultaneous holdings; equal weight; max {MAX_WEIGHT:.0%} per instrument; remaining capital stays in cash",
            "rebalance": "Daily close-to-close target-weight rebalance; signal at close t, return starts after close t",
            "costs": {"fee_bps": FEE_BPS, "slippage_bps": SLIPPAGE_BPS, "applied_to": "absolute portfolio weight turnover"},
            "universe": "Up to 40 M1 eligible shares ranked by recent turnover; only >=500-bar histories with no unresolved M2 raw-price audit flags included",
            "calendar": "Intersection of all included instrument dates; no forward-filled missing prices",
            "limitations": [
                "Raw prices; corporate-action and dividend adjustment not verified.",
                "No market impact, taxes, financing, borrow, or cash yield modeled.",
                "This is a research simulation, not paper execution or a live-ready strategy.",
                "Universe is bounded to the M2 sample, not the complete MOEX share catalogue.",
            ],
        },
        "selection": {"candidate_cap": MAX_INSTRUMENTS, "included_symbols": sorted(histories),
                      "included_count": len(histories),
                      "quality_audit": {s: {"status": q["status"], "event_count": q["event_count"]}
                                        for s, q in quality.items()}},
        **result,
    }
    out = Path("reports")
    out.mkdir(exist_ok=True)
    (out / "m3_portfolio.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    fields = ["date", "portfolio_return", "benchmark_return", "turnover", "holdings"]
    with (out / "m3_portfolio_daily.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(report["daily"])
    summary = {k: v for k, v in report.items() if k != "daily"}
    print("M3 SUMMARY:", json.dumps(summary, ensure_ascii=False))
    print("RESULT: PASS — read-only portfolio simulation completed")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"RESULT: FAIL — {type(exc).__name__}: {exc}", file=sys.stderr)
        raise
