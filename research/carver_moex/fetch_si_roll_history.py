"""Fetch verified adjacent Si futures histories from MOEX ISS for the Carver research PR.

Read-only utility. Expiries are explicit and sourced from official MOEX contract
pages; never infer expiry dates from ticker suffixes. Writes raw input and audit
reports for later inspection. No production integrations or orders.
"""
from __future__ import annotations

import json
import time
from datetime import date, timedelta, datetime, timezone
from pathlib import Path

from research.carver_moex.history_audit import fetch_daily_candles, audit_candles
from research.carver_moex.roll_audit import audit_roll_calendar
from research.carver_moex.continuous_series import build_back_adjusted_continuous_series

# Last trading/expiry dates checked against official MOEX contract specifications.
CONTRACTS = [
    {"secid": "SiU3", "expiry_date": "2023-09-21"},
    {"secid": "SiZ3", "expiry_date": "2023-12-21"},
    {"secid": "SiH4", "expiry_date": "2024-03-21"},
    {"secid": "SiM4", "expiry_date": "2024-06-20"},
    {"secid": "SiU4", "expiry_date": "2024-09-19"},
    {"secid": "SiZ4", "expiry_date": "2024-12-19"},
    {"secid": "SiH5", "expiry_date": "2025-03-20"},
    {"secid": "SiM5", "expiry_date": "2025-06-19"},
    {"secid": "SiU5", "expiry_date": "2025-09-18"},
    {"secid": "SiZ5", "expiry_date": "2025-12-18"},
    {"secid": "SiH6", "expiry_date": "2026-03-19"},
    {"secid": "SiM6", "expiry_date": "2026-06-18"},
    {"secid": "SiU6", "expiry_date": "2026-09-17"},
    {"secid": "SiZ6", "expiry_date": "2026-12-17"},
    {"secid": "SiH7", "expiry_date": "2027-03-18"},
]


def _write_checkpoint(bars: dict[str, list[dict]], quality: list[dict]) -> None:
    """Persist every completed contract so a later timeout cannot erase progress."""
    downloaded = [item["secid"] for item in CONTRACTS if item["secid"] in bars]
    raw = {
        "schema_version": 1,
        "source": "MOEX ISS",
        "contracts": CONTRACTS,
        "downloaded_contracts": downloaded,
        "daily_bars": bars,
    }
    Path("carver-si-2023-2027-raw.json").write_text(
        json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    partial = {
        "schema_version": 1,
        "source": "MOEX ISS",
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": "partial" if len(downloaded) < len(CONTRACTS) else "complete",
        "downloaded_contracts": downloaded,
        "missing_contracts": [item["secid"] for item in CONTRACTS if item["secid"] not in bars],
        "contract_history_quality": quality,
        "roll_audit": None,
        "limitations": [
            "Partial checkpoint only; no roll conclusions until all contracts are fetched.",
            "Daily OHLCV does not reveal executable bid/ask spread or actual roll slippage.",
            "Historical ISS availability may vary by endpoint and subscription entitlement.",
        ],
    }
    Path("carver-si-2023-2026-audit.json").write_text(
        json.dumps(partial, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def main() -> int:
    bars: dict[str, list[dict]] = {}
    quality: list[dict] = []
    for index, contract in enumerate(CONTRACTS):
        ticker = contract["secid"]
        if ticker in bars:
            continue
        expiry = date.fromisoformat(contract["expiry_date"])
        start = (
            date.fromisoformat(CONTRACTS[index - 1]["expiry_date"]) - timedelta(days=20)
            if index else expiry - timedelta(days=20)
        )
        end = expiry + timedelta(days=1)
        rows = fetch_daily_candles(ticker, start.isoformat(), end.isoformat())
        bars[ticker] = rows
        quality.append(audit_candles(ticker, rows))
        _write_checkpoint(bars, quality)
        print(f"{ticker}: {len(rows)} daily candles ({start}..{end}); checkpoint saved", flush=True)
        time.sleep(1.0)

    payload = {"contracts": CONTRACTS, "daily_bars": bars}
    roll = audit_roll_calendar(payload)
    continuous = build_back_adjusted_continuous_series(CONTRACTS, bars, roll)
    Path("carver-si-2023-2026-continuous.json").write_text(
        json.dumps(continuous, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    report = {
        "schema_version": 1,
        "source": "MOEX ISS",
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": "complete",
        "contract_history_quality": quality,
        "roll_audit": roll,
        "continuous_series": {
            "method": continuous["method"],
            "bar_count": continuous["bar_count"],
            "first_date": continuous["first_date"],
            "last_date": continuous["last_date"],
            "roll_count": continuous["roll_count"],
            "output": "carver-si-2023-2026-continuous.json",
        },
        "limitations": [
            "The contract list and expiry dates are explicit research inputs, not inferred.",
            "Daily OHLCV does not reveal executable bid/ask spread or actual roll slippage.",
            "Raw close gaps are not transaction costs or strategy P/L.",
            "Historical ISS availability may vary by endpoint and subscription entitlement.",
            "This report does not construct an adjusted continuous futures series.",
        ],
    }
    Path("carver-si-2023-2026-audit.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f'continuous series: {continuous["bar_count"]} bars ({continuous["first_date"]}..{continuous["last_date"]})', flush=True)
    for item in roll["roll_pairs"]:
        gap = item["same_day_price_gap"]
        gap_text = "n/a" if not gap else f'{gap["percent_of_outgoing"]:.2f}%'
        print(
            f'{item["outgoing_secid"]}->{item["incoming_secid"]}: '
            f'overlap={item["overlap_sessions"]}, '
            f'crossover={item["volume_crossover_candidate"]}, '
            f'roll={item["proposed_roll_date"]}, close_gap={gap_text}',
            flush=True,
        )
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
