"""One-shot isolated Carver research data pipeline.

Selects the currently liquid FORTS contracts and audits their actual daily candle
history for a caller-supplied date range. It does not construct continuous futures,
backtest strategies, place orders, or connect to production scanners.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from research.carver_moex.history_audit import audit_candles, fetch_daily_candles
from research.carver_moex.universe_selector import select_liquid_contracts


def run_research_pipeline(
    from_date: str,
    till_date: str,
    *,
    limit: int = 12,
    min_trades: int = 100,
    max_quote_age_minutes: int = 20,
    selector_kwargs: dict | None = None,
    candle_fetcher=fetch_daily_candles,
) -> dict:
    """Select a live research universe and audit each selected contract's candles."""
    selected = select_liquid_contracts(
        limit=limit,
        min_trades=min_trades,
        max_quote_age_minutes=max_quote_age_minutes,
        **(selector_kwargs or {}),
    )
    reports = []
    for contract in selected["selected"]:
        ticker = contract["secid"]
        candles = candle_fetcher(ticker, from_date, till_date)
        reports.append({
            "live_contract": contract,
            "history_audit": audit_candles(ticker, candles),
        })
    return {
        "schema_version": 1,
        "pipeline": "isolated_carver_moex_data_research",
        "source": "MOEX ISS",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "history_range": {"from": from_date, "till": till_date},
        "universe_selection": selected,
        "contract_history_audits": reports,
        "research_warnings": [
            "The live turnover ranking is a session snapshot, not a permanent universe.",
            "A current expiry is not a continuous futures history.",
            "Expired-contract chaining and roll adjustment must be designed and audited "
            "before any historical strategy backtest.",
            "No strategy performance or profitability is inferred by this pipeline.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-date", required=True)
    parser.add_argument("--till-date", required=True)
    parser.add_argument("--limit", type=int, default=12)
    parser.add_argument("--min-trades", type=int, default=100)
    parser.add_argument("--max-quote-age-minutes", type=int, default=20)
    parser.add_argument("--output", default="carver-moex-research-data.json")
    args = parser.parse_args()
    result = run_research_pipeline(
        args.from_date,
        args.till_date,
        limit=args.limit,
        min_trades=args.min_trades,
        max_quote_age_minutes=args.max_quote_age_minutes,
    )
    output = Path(args.output)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "output": str(output),
        "selected_contracts": len(result["universe_selection"]["selected"]),
        "audited_contracts": len(result["contract_history_audits"]),
        "tickers": [
            item["live_contract"]["secid"]
            for item in result["contract_history_audits"]
        ],
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
