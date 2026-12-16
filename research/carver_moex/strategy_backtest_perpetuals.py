"""One-contract strategy screening for MOEX perpetual futures with verified funding where available."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from statistics import mean, stdev

from research.carver_moex.strategy_backtest import _signals
from research.carver_moex.carver_ewmac import EWMAC_RULES, calculate_ewmac_forecasts
from research.carver_moex.carver_forecast_combination import build_pooled_weekly_fdm
from research.carver_moex.carver_subsystem_returns import build_subsystem_correlation_audit

FINAM_FUTURES_SELL_RATE = 0.0008
COST_SCENARIOS = (0.5, 1.0, 2.0)


def contract_values(market_security: dict) -> dict:
    min_step = float(market_security["MINSTEP"])
    step_price = float(market_security["STEPPRICE"])
    lot_volume = float(market_security["LOTVOLUME"])
    if min_step <= 0 or step_price <= 0 or lot_volume <= 0:
        raise ValueError("MINSTEP, STEPPRICE and LOTVOLUME must be positive")
    return {
        "point_value_rub": step_price / min_step,
        "tick_value_rub": step_price,
        "lot_volume": lot_volume,
    }


def _sell_fee_rub(raw_price: float, sell_units: int, lot_volume: float,
                  sell_rate: float = FINAM_FUTURES_SELL_RATE) -> float:
    """User-supplied 0.08% sell fee on contract turnover in RUB."""
    return max(int(sell_units), 0) * raw_price * lot_volume * sell_rate


def _metrics(name: str, bars: list[dict], signal: list[int], *,
             point_value: float, tick_value: float, lot_volume: float,
             cost_ticks_per_side: float, start: int, sample: str,
             funding_by_date: dict[str, float] | None = None) -> dict:
    pos = [0] * len(bars)
    for i in range(1, len(bars)):
        pos[i] = int(signal[i - 1])

    gross, tick_costs, finam_costs, funding_pnl, net = [], [], [], [], []
    equity = [0.0]
    for i in range(start, len(bars)):
        previous, current = pos[i - 1], pos[i]
        raw_price = float(bars[i]["close"])
        pnl = current * (raw_price - float(bars[i - 1]["close"])) * point_value
        turnover = abs(current - previous)
        sell_units = max(previous - current, 0)
        tick_cost = turnover * cost_ticks_per_side * tick_value
        finam_cost = _sell_fee_rub(raw_price, sell_units, lot_volume)
        gross.append(pnl)
        tick_costs.append(tick_cost)
        finam_costs.append(finam_cost)
        trade_date = str(bars[i]["begin"])[:10]
        if funding_by_date is not None and trade_date not in funding_by_date:
            from datetime import date
            if date.fromisoformat(trade_date).weekday() < 5:
                raise ValueError(f"Missing IMOEXF funding for weekday settlement session {trade_date}")
        funding_cashflow = (
            -current * float(funding_by_date[trade_date]) * lot_volume
            if funding_by_date is not None and trade_date in funding_by_date else 0.0
        )
        funding_pnl.append(funding_cashflow)
        net.append(pnl - tick_cost - finam_cost + funding_cashflow)
        equity.append(equity[-1] + net[-1])

    # Final liquidation: close long = sell; close short = buy.
    if start < len(pos) and pos[-1] != 0 and net:
        raw_price = float(bars[-1]["close"])
        final_sell_units = max(pos[-1], 0)
        final_fee = _sell_fee_rub(raw_price, final_sell_units, lot_volume)
        final_tick = abs(pos[-1]) * cost_ticks_per_side * tick_value
        tick_costs[-1] += final_tick
        finam_costs[-1] += final_fee
        net[-1] -= final_tick + final_fee
        equity[-1] -= final_tick + final_fee

    peak = max_dd = 0.0
    for value in equity:
        peak = max(peak, value)
        max_dd = max(max_dd, peak - value)
    daily_std = stdev(net) if len(net) > 1 else 0.0
    return {
        "sample": sample,
        "strategy": name,
        "cost_ticks_per_side": cost_ticks_per_side,
        "position_changes": sum(1 for i in range(start, len(pos)) if pos[i] != pos[i - 1]),
        "turnover_units_including_final_exit": sum(abs(pos[i] - pos[i - 1]) for i in range(start, len(pos))) + (abs(pos[-1]) if net and pos[-1] else 0),
        "active_days": sum(bool(x) for x in pos[start:]),
        "gross_pnl_rub_per_contract": round(sum(gross), 2),
        "funding_pnl_rub_per_contract": round(sum(funding_pnl), 2),
        "estimated_tick_cost_rub_per_contract": round(sum(tick_costs), 2),
        "estimated_finam_sell_commission_rub_per_contract": round(sum(finam_costs), 2),
        "estimated_cost_rub_per_contract": round(sum(tick_costs) + sum(finam_costs), 2),
        "net_pnl_rub_per_contract": round(sum(net), 2),
        "max_drawdown_rub_per_contract": round(max_dd, 2),
        "annualized_daily_sharpe": round(mean(net) / daily_std * math.sqrt(252), 3) if daily_std else 0.0,
        "win_days_pct": round(100 * sum(x > 0 for x in net) / len(net), 2) if net else 0.0,
    }



def build_carver_ewmac_forecast_history(bars: list[dict]) -> dict:
    """Build six-rule Carver EWMAC forecast history and equal-weight combination."""
    closes = [float(row["close"]) for row in bars]
    calculated = calculate_ewmac_forecasts(closes)
    rule_keys = [f"ewmac_{fast}_{slow}" for fast, slow in EWMAC_RULES]
    history = []
    for index, bar in enumerate(bars):
        rule_values = {key: calculated["rules"][key]["capped_forecast"][index] for key in rule_keys}
        available = [value for value in rule_values.values() if value is not None]
        combined = sum(float(value) for value in available) / len(rule_keys) if len(available) == len(rule_keys) else None
        history.append({
            "date": str(bar["begin"])[:10],
            "rule_forecasts": rule_values,
            "combined_forecast": round(combined, 8) if combined is not None else None,
        })
    valid = [row for row in history if row["combined_forecast"] is not None]
    last = history[-1] if history else None
    return {
        "method": calculated["method"],
        "combination": "Equal-weight arithmetic mean of six individually scaled and capped EWMAC forecasts; only emitted when all six are available.",
        "forecast_cap_per_rule": calculated["forecast_cap"],
        "forecast_target_abs_mean_per_rule": calculated["forecast_scale_target_abs_mean"],
        "volatility_span": calculated["volatility_span"],
        "rule_parameters": [
            {"name": f"ewmac_{fast}_{slow}", "fast_span": fast, "slow_span": slow, "forecast_scalar": scalar}
            for (fast, slow), scalar in EWMAC_RULES.items()
        ],
        "valid_combined_forecast_days": len(valid),
        "first_valid_combined_date": valid[0]["date"] if valid else None,
        "last_combined_forecast": last["combined_forecast"] if last else None,
        "last_rule_forecasts": last["rule_forecasts"] if last else {},
        "history": history,
        "positions_generated": False,
        "limitations": [
            "Forecast combination only; no contract sizing, volatility target, or portfolio allocation.",
            "Fixed rule scalars are the author's public Table 49 example values, not recalibrated on this short MOEX sample.",
            "Perpetual contract closes are used directly; no expiry stitching is required for these instruments.",
        ],
    }

def run_perpetual_backtest(
    payload: dict,
    cost_scenarios=COST_SCENARIOS,
    funding_payload: dict | None = None,
) -> dict:
    instruments = payload.get("daily_bars", {})
    funding_by_instrument: dict[str, dict[str, float]] = {}
    funding_audits: dict[str, dict] = {}
    funding_payloads = {}
    if funding_payload is not None:
        funding_payloads = funding_payload.get("instruments") or {funding_payload.get("instrument"): funding_payload}
        if not funding_payloads or None in funding_payloads:
            raise ValueError("Funding payload must contain instrument histories")
        for funding_secid, item in funding_payloads.items():
            if item.get("instrument") != funding_secid:
                raise ValueError(f"{funding_secid} funding SECID mismatch")
            observations = item.get("observations")
            if not isinstance(observations, list) or not observations:
                raise ValueError(f"{funding_secid} funding payload has no observations")
            by_date = {}
            last_date = ""
            for row in observations:
                day = str(row.get("date") or "")
                rate = row.get("swap_rate")
                if not day or day <= last_date or rate is None:
                    raise ValueError(f"{funding_secid} funding dates/rates invalid at {day}")
                by_date[day] = float(rate)
                last_date = day
            funding_by_instrument[funding_secid] = by_date
            funding_audits[funding_secid] = {
                "instrument": funding_secid, "rows": len(by_date),
                "from": min(by_date), "to": max(by_date),
                "source": item.get("source", "MOEX ISS"),
                "funding_field": item.get("funding_field_used", "SWAPRATE"),
                "face_unit": item.get("face_unit"),
                "lot_volume": float(item.get("lot_volume", 0)),
            }
    metadata = payload.get("metadata", {})
    results = []
    summaries = []
    carver_ewmac_reports = []
    audit_bars_by_instrument = {}
    for secid, bars in instruments.items():
        if len(bars) < 100:
            raise ValueError(f"{secid}: at least 100 daily bars are required")
        dates = [str(row["begin"])[:10] for row in bars]
        if dates != sorted(dates) or len(set(dates)) != len(dates):
            raise ValueError(f"{secid}: bars must have unique ascending dates")
        if any(float(row["close"]) <= 0 for row in bars):
            raise ValueError(f"{secid}: raw closes must be positive")
        rows = metadata.get(secid, {}).get("market_security", [])
        if not rows:
            raise ValueError(f"{secid}: missing exact MOEX contract metadata")
        spec = rows[0]
        if spec.get("SECID") != secid or spec.get("BOARDID") != "RFUD":
            raise ValueError(f"{secid}: exact SECID/primary board metadata mismatch")
        values = contract_values(spec)
        instrument_funding = funding_by_instrument.get(secid)
        non_settlement_bar_dates = []
        if instrument_funding is not None:
            audit = funding_audits[secid]
            description = metadata.get(secid, {}).get("description", [])
            desc = {str(r.get("name")): str(r.get("value")) for r in description if r.get("name") is not None}
            # FACEUNIT is the settlement currency (RUB) for all three
            # instruments. The funding audit's face_unit records the base
            # currency represented by the lot for FX contracts.
            expected_settlement_unit = "RUB"
            expected_funding_unit = {"IMOEXF": "RUB", "CNYRUBF": "CNY", "USDRUBF": "USD"}.get(secid)
            expected_lot = {"IMOEXF": 10.0, "CNYRUBF": 1000.0, "USDRUBF": 1000.0}.get(secid)
            if (expected_funding_unit is None
                    or desc.get("FACEUNIT", "").upper() != expected_settlement_unit
                    or desc.get("PERPETUAL_FUTURES") != "1"):
                raise ValueError(f"{secid} FACEUNIT/PERPETUAL_FUTURES metadata mismatch")
            if (values["lot_volume"] != expected_lot
                    or audit["lot_volume"] != expected_lot
                    or audit["face_unit"] != expected_funding_unit):
                raise ValueError(f"{secid} funding lot/base-currency mismatch")
            funding_end = max(instrument_funding)
            future_dates = [day for day in dates if day > funding_end]
            if future_dates:
                requested_till = str(funding_payloads[secid].get("requested_till") or "")
                if not requested_till or dates[-1] != requested_till:
                    raise ValueError(f"{secid} funding coverage ends before candle history")
                from datetime import date
                if any(date.fromisoformat(day).weekday() < 5 for day in future_dates[:-1]):
                    raise ValueError(f"{secid} weekday funding gap after last settlement")
                bars = [row for row in bars if str(row["begin"])[:10] <= funding_end]
            dates = [str(row["begin"])[:10] for row in bars]
            funding_start = min(instrument_funding)
            funding_start_index = next(
                (i for i, day in enumerate(dates) if day >= funding_start), None
            )
            if funding_start_index is None:
                raise ValueError(f"{secid} candle history does not overlap funding coverage")
            # Keep pre-funding candles for causal indicator warm-up, but exclude
            # their P/L, costs and positions from the funding-adjusted sample.
            covered_dates = dates[funding_start_index:]
            missing = [day for day in covered_dates if day not in instrument_funding]
            from datetime import date
            missing_weekdays = [day for day in missing if date.fromisoformat(day).weekday() < 5]
            if missing_weekdays:
                raise ValueError(f"{secid} funding coverage incomplete; weekday dates missing: {missing_weekdays[:10]}")
            non_settlement_bar_dates = missing
        else:
            funding_start_index = 1
        audit_bars_by_instrument[secid] = bars
        # Independent book-method forecast track, separate from proxy P/L.
        carver_ewmac_reports.append({"secid": secid, **build_carver_ewmac_forecast_history(bars)})
        signals = _signals([
            {**row, "date": str(row["begin"])[:10],
             "adjusted_close": float(row["close"]),
             "adjusted_high": float(row["high"]),
             "adjusted_low": float(row["low"])}
            for row in bars
        ])
        funded_span = max(1, len(bars) - funding_start_index)
        oos_start = min(len(bars) - 1, funding_start_index + max(61, int(funded_span * 0.60)))
        summaries.append({
            "secid": secid,
            "period": {"from": dates[funding_start_index] if instrument_funding is not None else dates[0], "to": dates[-1]},
            "indicator_warmup_from": dates[0] if instrument_funding is not None else None,
            "bars": len(bars),
            **values,
            "min_step": float(spec["MINSTEP"]),
            "step_price": float(spec["STEPPRICE"]),
            "finam_sell_rate_assumption": FINAM_FUTURES_SELL_RATE,
            "out_of_sample_start": dates[oos_start],
            "funding_included": instrument_funding is not None,
            "bars_without_funding_settlement": non_settlement_bar_dates,
        })
        for strategy, signal in signals.items():
            for cost in cost_scenarios:
                results.append({
                    "secid": secid,
                    **_metrics(strategy, bars, signal,
                               point_value=values["point_value_rub"],
                               tick_value=values["tick_value_rub"],
                               lot_volume=values["lot_volume"],
                               cost_ticks_per_side=float(cost),
                               start=funding_start_index, sample="full",
                               funding_by_date=instrument_funding),
                })
                results.append({
                    "secid": secid,
                    **_metrics(strategy, bars, signal,
                               point_value=values["point_value_rub"],
                               tick_value=values["tick_value_rub"],
                               lot_volume=values["lot_volume"],
                               cost_ticks_per_side=float(cost),
                               start=oos_start, sample="out_of_sample_last_40pct",
                               funding_by_date=instrument_funding),
                })
    # Research-only FDM: six EWMAC rule weights are explicit equal-weight
    # placeholders pending confirmation of the exact book weighting inputs.
    rule_names = [f"ewmac_{fast}_{slow}" for fast, slow in EWMAC_RULES]
    provisional_rule_weights = {name: 1.0 / len(rule_names) for name in rule_names}
    pooled_fdm = build_pooled_weekly_fdm(
        carver_ewmac_reports, rule_names, provisional_rule_weights
    )
    for report in carver_ewmac_reports:
        report["weekly_pooled_fdm"] = pooled_fdm.get(report["secid"], [])
        report["fdm_method"] = (
            "Last available daily capped forecasts per ISO week, pooled across "
            "instruments; expanding correlation uses prior instrument-week rows only; "
            "negative correlations floored at zero; EWMA smoothing span 125 business-day "
            "equivalent, approximated on weekly observations (about 25 weeks); "
            "multiplier capped at 2.5."
        )
        report["rule_weights"] = provisional_rule_weights
        report["rule_weights_status"] = "PROVISIONAL_EQUAL_WEIGHTS_NOT_VERIFIED_AS_FINAL_BOOK_WEIGHTS"
        report["positions_generated"] = False

    carver_subsystem_returns = None
    if len(instruments) >= 2 and funding_payloads and all(secid in funding_payloads for secid in instruments):
        carver_subsystem_returns = build_subsystem_correlation_audit(
            audit_bars_by_instrument,
            metadata,
            funding_payloads,
            carver_ewmac_reports,
            summaries,
            cost_ticks_per_side=1.0,
        )

    return {
        "schema_version": 1,
        "status": ("fully_funding_adjusted" if summaries and all(x["funding_included"] for x in summaries) else "partially_funding_adjusted" if funding_audits else "preliminary_screening_excluding_funding"),
        "source": "MOEX ISS daily candles and exact RFUD instrument metadata",
        "instruments": summaries,
        "execution_model": "Close signal; one-day lag; one contract; close-to-close P/L; final liquidation cost.",
        "funding_audit": funding_audits,
        "cost_model": {
            "tick_cost_scenarios_per_side": list(cost_scenarios),
            "finam_futures_buy_rate": 0.0,
            "finam_futures_sell_rate": FINAM_FUTURES_SELL_RATE,
            "finam_fee_basis": "0.08% of raw price multiplied by MOEX LOTVOLUME; working assumption from user",
            "funding": ("Daily cashflow for each supplied instrument = -position × SWAPRATE × exact MOEX LOTVOLUME." if funding_audits else "NOT INCLUDED: run with verified public MOEX ISS funding histories."),
        },
        "results": results,
        "carver_ewmac_forecasts": carver_ewmac_reports,
        "carver_subsystem_returns": carver_subsystem_returns,
        "carver_subsystem_returns_status": ("research_diagnostic_only" if carver_subsystem_returns is not None else "skipped_requires_at_least_two_instruments" if len(instruments) < 2 else "skipped_requires_complete_funding_history"),
        "limitations": [
            "Legacy results are independent proxies, not Carver results. The separate EWMAC section contains forecasts only, not positions or P/L.",
            "Funding is included only for instruments with complete verified ISS history and validated FACEUNIT/LOTVOLUME metadata.",
            "Funding histories are retrieved from public MOEX ISS history endpoints; no paid data was accessed.",
            "Finam fee rate is a user-supplied working assumption; actual tariff basis and exchange charges are not independently verified.",
            "Tick-cost scenarios are proxies, not observed historical bid/ask or slippage.",
            "Pooled weekly FDM is a research forecast-combination diagnostic only; provisional equal rule weights are not approved book parameters and no positions are generated.",
            "No margin, financing beyond funding, taxes or position sizing.",
            "One-contract P/L is not account return. No profitability claim.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", default="carver-moex-perpetual-raw.json")
    parser.add_argument("--output", default="carver-moex-perpetual-strategy-backtest.json")
    parser.add_argument("--funding", nargs="+", default=None, help="Verified MOEX funding JSON files, one per instrument")
    args = parser.parse_args()
    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    funding_payload = None
    if args.funding:
        items = [json.loads(Path(path).read_text(encoding="utf-8")) for path in args.funding]
        funding_payload = {"instruments": {item["instrument"]: item for item in items}}
    report = run_perpetual_backtest(payload, funding_payload=funding_payload)
    Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"instruments": report["instruments"], "results": report["results"]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
