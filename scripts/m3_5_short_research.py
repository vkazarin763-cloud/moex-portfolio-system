#!/usr/bin/env python3
"""M3.5 hypothetical SHORT and LONG/SHORT portfolio research; public MOEX ISS only."""
from __future__ import annotations
import csv, json, sys
from pathlib import Path
from datetime import date
try:
    from m3_portfolio import MAX_INSTRUMENTS, MIN_BARS, FEE_BPS, SLIPPAGE_BPS, audit_price_data, load_candidates, load_history, common_panel, strategy_positions, calc_metrics, COST_RATE
except ImportError:
    from scripts.m3_portfolio import MAX_INSTRUMENTS, MIN_BARS, FEE_BPS, SLIPPAGE_BPS, audit_price_data, load_candidates, load_history, common_panel, strategy_positions, calc_metrics, COST_RATE

MAX_SIDE_HOLDINGS = 10
MAX_NAME_WEIGHT = 0.10
BORROW_RATES = (0.05, 0.15, 0.30)


def load_clean_histories():
    histories, quality = {}, {}
    for item in load_candidates()[:MAX_INSTRUMENTS]:
        bars = load_history(item)
        if len(bars) < MIN_BARS:
            continue
        audit = audit_price_data(item["symbol"], bars)
        quality[item["symbol"]] = audit
        if audit["status"] == "no_flags":
            histories[item["symbol"]] = bars
            print(f"M3.5 INCLUDE {item['symbol']}: {len(bars)} bars")
    return histories, quality


def signal_candidates(symbols, histories, indexes, day):
    longs, shorts = [], []
    for symbol in symbols:
        idx = indexes[symbol].get(day)
        if idx is None or idx < 20:
            continue
        bars = histories[symbol]
        pos = strategy_positions(bars[:idx + 1], "donchian_20")[-1]
        momentum = bars[idx]["close"] / bars[idx - 20]["close"] - 1
        if pos > 0:
            longs.append((momentum, symbol))
        elif pos < 0:
            shorts.append((momentum, symbol))
    longs.sort(key=lambda x: (-x[0], x[1]))
    shorts.sort(key=lambda x: (x[0], x[1]))
    return [s for _, s in longs[:MAX_SIDE_HOLDINGS]], [s for _, s in shorts[:MAX_SIDE_HOLDINGS]]


def build_targets(long_names, short_names, mode):
    if mode == "long_short":
        longs, shorts = long_names[:5], short_names[:5]
        lw = min(MAX_NAME_WEIGHT, 0.5 / len(longs)) if longs else 0.0
        sw = min(MAX_NAME_WEIGHT, 0.5 / len(shorts)) if shorts else 0.0
        return {**{s: lw for s in longs}, **{s: -sw for s in shorts}}
    if mode == "long_only":
        names, sign = long_names, 1.0
    elif mode == "short_only":
        names, sign = short_names, -1.0
    else:
        raise ValueError(f"Unknown mode: {mode}")
    if not names:
        return {}
    weight = min(MAX_NAME_WEIGHT, 1.0 / len(names))
    return {s: sign * weight for s in names}


def evaluate_targets(rows, prices, targets, borrow_rate):
    returns, turnovers, holdings, short_exposures, gross_exposures = [], [], [], [], []
    previous = {}
    for (day, next_day), target in zip(rows, targets):
        turnover = sum(abs(target.get(s, 0.0) - previous.get(s, 0.0)) for s in target.keys() | previous.keys())
        gross = sum(w * (prices[s][next_day] / prices[s][day] - 1) for s, w in target.items())
        short_exposure = sum(-w for w in target.values() if w < 0)
        returns.append(gross - turnover * COST_RATE - short_exposure * borrow_rate / 252.0)
        turnovers.append(turnover)
        holdings.append(sum(w != 0 for w in target.values()))
        short_exposures.append(short_exposure)
        gross_exposures.append(sum(abs(w) for w in target.values()))
        previous = target
    metrics = calc_metrics(returns, turnovers, holdings)
    metrics.update({
        "average_gross_exposure": round(sum(gross_exposures) / len(gross_exposures), 6),
        "average_short_exposure": round(sum(short_exposures) / len(short_exposures), 6),
        "average_daily_borrow_cost": round(sum(x * borrow_rate / 252.0 for x in short_exposures) / len(short_exposures), 8),
        "annual_borrow_rate_assumption": borrow_rate,
    })
    return metrics, returns, turnovers, holdings


def run_research(histories):
    symbols = sorted(histories)
    dates, prices = common_panel(histories)
    indexes = {s: {b["date"]: i for i, b in enumerate(histories[s])} for s in symbols}
    n = len(dates)
    if n < 300:
        raise RuntimeError(f"Need >=300 common dates; got {n}")
    modes = ("long_only", "short_only", "long_short")
    windows = []
    aggregate = {m: {r: [[], [], []] for r in BORROW_RATES} for m in modes}
    for k in range(3):
        start, end = n * k // 3, n * (k + 1) // 3
        rows, targets_by_mode = [], {m: [] for m in modes}
        for i in range(start, min(end, n - 1)):
            day, next_day = dates[i], dates[i + 1]
            longs, shorts = signal_candidates(symbols, histories, indexes, day)
            rows.append((day, next_day))
            for mode in modes:
                targets_by_mode[mode].append(build_targets(longs, shorts, mode))
        window = {"window": k + 1, "start": rows[0][0], "end": rows[-1][1], "variants": {}}
        for mode in modes:
            window["variants"][mode] = {}
            for rate in BORROW_RATES:
                metrics, rs, ts, hs = evaluate_targets(rows, prices, targets_by_mode[mode], rate)
                window["variants"][mode][f"borrow_{int(rate*100)}pct"] = metrics
                bucket = aggregate[mode][rate]
                bucket[0].extend(rs); bucket[1].extend(ts); bucket[2].extend(hs)
        windows.append(window)
    aggregate_metrics = {mode: {f"borrow_{int(rate*100)}pct": calc_metrics(*aggregate[mode][rate]) for rate in BORROW_RATES} for mode in modes}
    return {"calendar": {"start": dates[0], "end": dates[-1], "common_dates": n},
            "aggregate_oos": aggregate_metrics, "windows": windows}


def main():
    histories, quality = load_clean_histories()
    if len(histories) < 3:
        raise RuntimeError(f"Only {len(histories)} quality-approved instruments; need at least 3")
    result = run_research(histories)
    report = {
        "run_date": date.today().isoformat(), "source": "public MOEX ISS daily candles",
        "research_only": True, "read_only": True, "execution_enabled": False,
        "sample_symbols": sorted(histories),
        "quality_audit": {s: {"status": q["status"], "event_count": q["event_count"]} for s, q in quality.items()},
        "method": {
            "signal": "Donchian20 breakout direction; 20-observation momentum ranks candidates; signal at close t, returns start close t to close t+1.",
            "long_only": "Up to 10 positive-breakout shares; long gross exposure up to 100%; max 10% absolute weight per name.",
            "short_only": "Up to 10 negative-breakout shares; short gross exposure up to 100%; max 10% absolute weight per name.",
            "long_short": "Up to five longs and five shorts; each side targets up to 50% gross exposure; max 10% absolute weight per name.",
            "costs": {"fee_bps": FEE_BPS, "slippage_bps": SLIPPAGE_BPS, "applied_to": "absolute signed-weight turnover"},
            "borrow_sensitivity": "Illustrative 5%, 15%, 30% annual financing assumptions charged daily on short exposure; not broker quotes.",
            "validation": "Three chronological non-overlapping OOS windows; each starts flat; same clean share sample and common-date calendar."
        },
        "limitations": [
            "SHORT results are hypothetical; no locate/borrow availability, account eligibility, recalls, margin, forced buy-ins, or broker fee schedule is verified.",
            "Borrow scenarios are illustrative and do not establish that any instrument can be borrowed at those rates.",
            "Dividends owed on borrowed shares, taxes, market impact, and cash yield are not modeled.",
            "Raw prices; corporate actions and dividend adjustments are unverified.",
            "Only the existing quality-approved M3 share sample is tested, not the full MOEX catalogue.",
            "This is not paper trading or a live-ready strategy."
        ],
        **result
    }
    out = Path("reports"); out.mkdir(exist_ok=True)
    (out / "m3_5_short_research.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    fields = ["window", "mode", "borrow_scenario", "total_return", "cagr", "max_drawdown", "sharpe", "average_daily_turnover"]
    with (out / "m3_5_short_research_summary.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields); writer.writeheader()
        for w in report["windows"]:
            for mode, scenarios in w["variants"].items():
                for scenario, metrics in scenarios.items():
                    writer.writerow({"window": w["window"], "mode": mode, "borrow_scenario": scenario,
                                     **{key: metrics.get(key) for key in fields[3:]}})
    print("M3.5 AGGREGATE:", json.dumps(report["aggregate_oos"], ensure_ascii=False))
    print("M3.5 RESULT: PASS — hypothetical short research completed")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"M3.5 FAIL: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise
