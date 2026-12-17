"""Fetch verified adjacent MIX futures histories from MOEX ISS for cross-instrument research.

Read-only data acquisition and roll audit only. No strategy P/L is calculated here.
Expiry dates are explicit and sourced from official MOEX contract pages.
"""
from __future__ import annotations

import json
import time
from datetime import date, timedelta, datetime, timezone
from pathlib import Path

from research.carver_moex.history_audit import fetch_daily_candles, audit_candles
from research.carver_moex.roll_audit import audit_roll_calendar
from research.carver_moex.continuous_series import build_back_adjusted_continuous_series

# Official MOEX contract history for MIX (MOEX Russia Index futures).
# Expiry dates are explicit, not inferred from contract ticker suffixes.
CONTRACTS = [
    {"secid": "MXH4", "expiry_date": "2024-03-21"},
    {"secid": "MXM4", "expiry_date": "2024-06-20"},
    {"secid": "MXU4", "expiry_date": "2024-09-19"},
    {"secid": "MXZ4", "expiry_date": "2024-12-19"},
    {"secid": "MXH5", "expiry_date": "2025-03-20"},
    {"secid": "MXM5", "expiry_date": "2025-06-19"},
    {"secid": "MXU5", "expiry_date": "2025-09-18"},
    {"secid": "MXZ5", "expiry_date": "2025-12-18"},
    {"secid": "MXH6", "expiry_date": "2026-03-19"},
    {"secid": "MXM6", "expiry_date": "2026-06-18"},
    {"secid": "MXU6", "expiry_date": "2026-09-17"},
    {"secid": "MXZ6", "expiry_date": "2026-12-17"},
    {"secid": "MXH7", "expiry_date": "2027-03-18"},
    {"secid": "MXM7", "expiry_date": "2027-06-17"},
    {"secid": "MXU7", "expiry_date": "2027-09-16"},
    {"secid": "MXZ7", "expiry_date": "2027-12-16"},
]

OUTPUT_PREFIX = "carver-mix-2024-2027"


def _write_checkpoint(bars: dict[str, list[dict]], quality: list[dict]) -> None:
    downloaded = [item["secid"] for item in CONTRACTS if item["secid"] in bars]
    raw = {
        "schema_version": 1,
        "source": "MOEX ISS",
        "underlying": "MIX / MOEX Russia Index futures",
        "contracts": CONTRACTS,
        "downloaded_contracts": downloaded,
        "daily_bars": bars,
    }
    Path(f"{OUTPUT_PREFIX}-raw.json").write_text(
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
            "No strategy P/L is calculated by this acquisition script.",
        ],
    }
    Path(f"{OUTPUT_PREFIX}-audit.json").write_text(
        json.dumps(partial, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def main() -> int:
    bars: dict[str, list[dict]] = {}
    quality: list[dict] = []
    for index, contract in enumerate(CONTRACTS):
        ticker = contract["secid"]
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
    Path(f"{OUTPUT_PREFIX}-continuous.json").write_text(
        json.dumps(continuous, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    report = {
        "schema_version": 1,
        "source": "MOEX ISS",
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": "complete",
        "underlying": "MIX / MOEX Russia Index futures",
        "contract_history_quality": quality,
        "roll_audit": roll,
        "continuous_series": {
            "method": continuous["method"],
            "bar_count": continuous["bar_count"],
            "first_date": continuous["first_date"],
            "last_date": continuous["last_date"],
            "roll_count": continuous["roll_count"],
            "output": f"{OUTPUT_PREFIX}-continuous.json",
        },
        "contract_parameters_source": "https://www.moex.com/en/derivatives/futures-on-indices/mxz6",
        "known_contract_parameters": {
            "contract_size_lots": 1,
            "price_tick": 25,
            "tick_value_rub": 25,
            "status": "MOEX-published reference; validate effective dates for historical contracts before P/L",
        },
        "limitations": [
            "Official MOEX contract expiry dates are explicit inputs, not inferred.",
            "Tick parameters above are not assumed valid for every historical period without effective-date verification.",
            "Daily OHLCV does not reveal executable bid/ask spread or actual roll slippage.",
            "No strategy P/L, broker commission, margin, or account return is calculated.",
        ],
    }
    Path(f"{OUTPUT_PREFIX}-audit.json").write_text(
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
