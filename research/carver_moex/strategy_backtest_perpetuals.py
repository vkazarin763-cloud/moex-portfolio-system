"""One-contract strategy screening for MOEX perpetual futures with verified funding where available."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from statistics import mean, stdev

from research.carver_moex.strategy_backtest import _signals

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


def run_perpetual_backtest(
    payload: dict,
    cost_scenarios=COST_SCENARIOS,
    funding_payload: dict | None = None,
) -> dict:
    instruments = payload.get("daily_bars", {})
    funding_by_date: dict[str, float] | None = None
    funding_audit = None
    if funding_payload is not None:
        if funding_payload.get("instrument") != "IMOEXF":
            raise ValueError("Funding payload must contain exact IMOEXF history")
        observations = funding_payload.get("observations")
        if not isinstance(observations, list) or not observations:
            raise ValueError("Funding payload has no observations")
        funding_by_date = {}
        last_date = ""
        for row in observations:
            day = str(row.get("date") or "")
            rate = row.get("swap_rate")
            if not day or day <= last_date:
                raise ValueError("Funding dates must be unique and ascending")
            if rate is None:
                raise ValueError(f"Funding SWAPRATE is missing for {day}")
            funding_by_date[day] = float(rate)
            last_date = day
        funding_audit = {
            "instrument": "IMOEXF",
            "rows": len(funding_by_date),
            "from": min(funding_by_date),
            "to": max(funding_by_date),
            "source": funding_payload.get("source", "MOEX ISS"),
            "funding_field": "SWAPRATE",
            "face_unit": "RUB",
            "lot_volume": 10.0,
            "conversion": "cashflow_rub = -position × SWAPRATE × LOTVOLUME",
        }
    metadata = payload.get("metadata", {})
    results = []
    summaries = []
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
        instrument_funding = None
        non_settlement_bar_dates = []
        if secid == "IMOEXF" and funding_by_date is not None:
            description = metadata.get(secid, {}).get("description", [])
            description_values = {
                str(row.get("name")): str(row.get("value"))
                for row in description if row.get("name") is not None
            }
            face_unit = description_values.get("FACEUNIT", "").upper()
            perpetual_flag = description_values.get("PERPETUAL_FUTURES", "")
            if face_unit not in {"RUB", "RUR", "SUR"} or perpetual_flag != "1":
                raise ValueError(
                    "IMOEXF funding field SWAPRATE requires MOEX metadata confirming "
                    f"RUB face unit and perpetual status; got FACEUNIT={face_unit!r}, "
                    f"PERPETUAL_FUTURES={perpetual_flag!r}"
                )
            if values["lot_volume"] != 10.0:
                raise ValueError(
                    f"IMOEXF expected MOEX lot volume 10 for SWAPRATE conversion, "
                    f"got {values['lot_volume']}"
                )
            funding_end = max(funding_by_date)
            future_bar_dates = [day for day in dates if day > funding_end]
            if future_bar_dates:
                requested_till = str(funding_payload.get("requested_till") or "")
                if not requested_till or dates[-1] != requested_till:
                    raise ValueError(
                        "IMOEXF funding coverage incomplete: candles extend beyond "
                        "the last official settlement date without a current-date boundary"
                    )
                from datetime import date
                unexpected_future = [
                    day for day in future_bar_dates[:-1]
                    if date.fromisoformat(day).weekday() < 5
                ]
                if unexpected_future:
                    raise ValueError(
                        f"IMOEXF funding coverage incomplete after last settlement: "
                        f"{unexpected_future[:10]}"
                    )
                bars = [row for row in bars if str(row["begin"])[:10] <= funding_end]
            dates = [str(row["begin"])[:10] for row in bars]
            if not dates or dates[0] < min(funding_by_date):
                raise ValueError("IMOEXF candle history begins before verified funding coverage")
            missing_funding = [day for day in dates if day not in funding_by_date]
            from datetime import date
            unexpected_missing = [
                day for day in missing_funding
                if date.fromisoformat(day).weekday() < 5
            ]
            if unexpected_missing:
                raise ValueError(
                    f"IMOEXF funding coverage incomplete on weekday settlement dates: "
                    f"{len(unexpected_missing)} missing; first={unexpected_missing[:10]}"
                )
            non_settlement_bar_dates = missing_funding
            instrument_funding = funding_by_date
        signals = _signals([
            {**row, "date": str(row["begin"])[:10],
             "adjusted_close": float(row["close"]),
             "adjusted_high": float(row["high"]),
             "adjusted_low": float(row["low"])}
            for row in bars
        ])
        oos_start = max(61, int(len(bars) * 0.60))
        summaries.append({
            "secid": secid,
            "period": {"from": dates[0], "to": dates[-1]},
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
                               start=1, sample="full",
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
    return {
        "schema_version": 1,
        "status": ("partially_funding_adjusted" if funding_audit and any(x["secid"] == "IMOEXF" for x in summaries) else "preliminary_screening_excluding_funding"),
        "source": "MOEX ISS daily candles and exact RFUD instrument metadata",
        "instruments": summaries,
        "execution_model": "Close signal; one-day lag; one contract; close-to-close P/L; final liquidation cost.",
        "funding_audit": funding_audit,
        "cost_model": {
            "tick_cost_scenarios_per_side": list(cost_scenarios),
            "finam_futures_buy_rate": 0.0,
            "finam_futures_sell_rate": FINAM_FUTURES_SELL_RATE,
            "finam_fee_basis": "0.08% of raw price multiplied by MOEX LOTVOLUME; working assumption from user",
            "funding": ("IMOEXF: daily cashflow = -position × SWAPRATE × contract lot volume; "
                        "CNYRUBF/USDRUBF funding remains excluded." if funding_audit else
                        "NOT INCLUDED: run with verified public MOEX ISS funding history to include IMOEXF."),
        },
        "results": results,
        "limitations": [
            "This is an independent strategy proxy, not a reproduction of Robert Carver's proprietary book rules.",
            "Funding is included only for IMOEXF when the verified ISS history is supplied; funding for CNYRUBF and USDRUBF remains excluded and can materially change their P/L.",
            "IMOEXF funding history is retrieved from the public MOEX ISS history endpoint; no paid data was accessed.",
            "Finam fee rate is a user-supplied working assumption; actual tariff basis and exchange charges are not independently verified.",
            "Tick-cost scenarios are proxies, not observed historical bid/ask or slippage.",
            "No margin, financing beyond funding, taxes, position sizing or portfolio diversification.",
            "One-contract P/L is not account return. No profitability claim.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", default="carver-moex-perpetual-raw.json")
    parser.add_argument("--output", default="carver-moex-perpetual-strategy-backtest.json")
    parser.add_argument("--funding", default=None, help="Verified IMOEXF funding JSON from fetch_imoexf_funding")
    args = parser.parse_args()
    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    funding_payload = json.loads(Path(args.funding).read_text(encoding="utf-8")) if args.funding else None
    report = run_perpetual_backtest(payload, funding_payload=funding_payload)
    Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"instruments": report["instruments"], "results": report["results"]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
