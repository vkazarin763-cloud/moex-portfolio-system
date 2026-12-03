#!/usr/bin/env python3
"""Incremental, read-only MOEX candle store updater.

Canonical hourly/daily CSVs are merged by candle timestamp. New overlapping
MOEX rows replace old rows so corrections are reconciled without re-downloading
the full historical window on every run.
"""
from __future__ import annotations

import argparse
import csv
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

try:
    from scripts.multi_timeframe_data import INTERVALS, fetch_candles, load_candidates
except ModuleNotFoundError:
    from multi_timeframe_data import INTERVALS, fetch_candles, load_candidates

FIELDS = ["begin", "open", "high", "low", "close", "volume"]


def read_store(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    return rows


def merge_candles(existing: list[dict[str, Any]], incoming: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deduplicate by begin; incoming rows win to reconcile exchange corrections."""
    merged: dict[str, dict[str, Any]] = {}
    for row in existing:
        stamp = str(row.get("begin") or "").strip()
        if stamp:
            merged[stamp] = {key: row[key] for key in FIELDS}
    for row in incoming:
        stamp = str(row.get("begin") or "").strip()
        if stamp:
            merged[stamp] = {key: row[key] for key in FIELDS}
    return [merged[key] for key in sorted(merged)]


def write_store(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def incremental_start(
    path: Path, backfill_days: int, overlap_days: int, today: date,
    history_days: int = 0,
) -> str:
    rows = read_store(path)
    if history_days > 0:
        target_start = (today - timedelta(days=history_days)).isoformat()
        if not rows:
            return target_start
        earliest = min(str(row["begin"])[:10] for row in rows)
        if earliest > target_start:
            return target_start
    if not rows:
        return (today - timedelta(days=backfill_days)).isoformat()
    last = max(str(row["begin"])[:10] for row in rows)
    last_date = date.fromisoformat(last)
    return (last_date - timedelta(days=overlap_days)).isoformat()


def update_store(max_instruments: int, backfill_days: int, overlap_days: int,
                 data_dir: Path, today: date | None = None,
                 history_days: int = 0) -> dict[str, Any]:
    today = today or date.today()
    end = today.isoformat()
    candidates = load_candidates(limit=max_instruments)
    instruments: list[dict[str, Any]] = []
    earliest: date | None = None
    marker_path = data_dir / "_history_extension.json"
    marker: dict[str, Any] = {}
    if marker_path.exists():
        try:
            marker = json.loads(marker_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            marker = {}
    completed = set(marker.get("completed_symbols", [])) if marker.get("target_history_days") == history_days else set()

    for item in candidates:
        symbol = item["symbol"]
        entry: dict[str, Any] = {
            "symbol": symbol, "engine": item["engine"],
            "market": item["market"], "board": item["board"],
        }
        try:
            timeframe_meta: dict[str, Any] = {}
            for timeframe in ("hourly", "daily"):
                path = data_dir / f"{symbol}_{timeframe}.csv"
                old = read_store(path)
                extend_this_symbol = history_days > 0 and symbol not in completed
                start = incremental_start(
                    path, backfill_days, overlap_days, today,
                    history_days if extend_this_symbol else 0,
                )
                result = fetch_candles(item, INTERVALS[timeframe], start, end)
                combined = merge_candles(old, result["candles"])
                write_store(path, combined)
                if combined:
                    first_day = date.fromisoformat(str(combined[0]["begin"])[:10])
                    earliest = first_day if earliest is None else min(earliest, first_day)
                timeframe_meta[timeframe] = {
                    "requested_from": start,
                    "requested_till": end,
                    "fetched_valid_candles": result["valid_candle_count"],
                    "stored_candles": len(combined),
                    "stored_first_candle": combined[0]["begin"] if combined else None,
                    "stored_last_candle": combined[-1]["begin"] if combined else None,
                    "invalid_ohlcv_rows": result["invalid_ohlcv_rows"],
                    "duplicate_timestamps_in_fetch": result["duplicate_timestamps"],
                    "page_limit_reached": result["page_limit_reached"],
                }
            entry["hourly_sample"] = {"valid_candle_count": timeframe_meta["hourly"]["stored_candles"]}
            entry["daily_sample"] = {"valid_candle_count": timeframe_meta["daily"]["stored_candles"]}
            entry["updates"] = timeframe_meta
            entry["status"] = "ok" if all(
                timeframe_meta[t]["stored_candles"] > 0 and not timeframe_meta[t]["page_limit_reached"]
                for t in ("hourly", "daily")
            ) else "incomplete_data"
        except Exception as exc:
            entry["status"] = "fetch_error"
            entry["error"] = f"{type(exc).__name__}: {exc}"
        instruments.append(entry)
        if entry["status"] == "ok" and history_days > 0:
            completed.add(symbol)
            marker_path.parent.mkdir(parents=True, exist_ok=True)
            marker_path.write_text(json.dumps({
                "target_history_days": history_days,
                "target_start_date": (today - timedelta(days=history_days)).isoformat(),
                "completed_symbols": sorted(completed),
                "updated_at": end,
            }, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"symbol": symbol, "status": entry["status"], "updates": entry.get("updates")}, ensure_ascii=False))

    start = earliest.isoformat() if earliest else (today - timedelta(days=backfill_days)).isoformat()
    return {
        "run_date": end,
        "source": "https://iss.moex.com/iss",
        "read_only": True,
        "execution_enabled": False,
        "live_trading": False,
        "storage": "versioned GitHub Release asset; canonical CSVs in archive",
        "update_mode": "historical_extension_or_incremental",
        "history_extension": {
            "target_history_days": history_days,
            "target_start_date": (today - timedelta(days=history_days)).isoformat() if history_days else None,
            "completed_symbols": len(completed),
            "requested_symbols": len(candidates),
            "complete": history_days == 0 or len(completed) >= len(candidates),
            "state_file": str(marker_path),
        },
        "overlap_calendar_days": overlap_days,
        "requested_window": {"from": start, "till": end, "calendar_days": (today - date.fromisoformat(start)).days + 1},
        "selection": {"probed": len(candidates), "probe_limit": max_instruments},
        "instruments": instruments,
        "limitations": [
            "A requested multi-year history extension fetches from the target start date only for symbols not yet marked complete; per-symbol progress is persisted in the archive.",
            "After historical extension is complete, subsequent runs fetch only from each stored last candle date minus overlap days.",
            "Incoming overlapping candles replace stored rows with the same timestamp.",
            "Weekly/monthly bars are derived locally from the stored daily history.",
            "MOEX weekend session attribution must be normalized using the official calendar before weekly/monthly backtests.",
            "No strategy returns are calculated and no broker or order endpoint is accessed."
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-instruments", type=int, default=40)
    parser.add_argument("--backfill-days", type=int, default=365)
    parser.add_argument("--overlap-days", type=int, default=10)
    parser.add_argument("--history-days", type=int, default=0,
                        help="Extend stored history to this total calendar-day depth; resumable per symbol.")
    parser.add_argument("--data-dir", default="reports/multi_timeframe_candles")
    parser.add_argument("--report", default="reports/multi_timeframe_data_probe.json")
    args = parser.parse_args()
    if min(args.max_instruments, args.backfill_days, args.overlap_days) < 1 or args.history_days < 0:
        parser.error("positive limits required; --history-days must be zero or greater")
    report = update_store(
        args.max_instruments, args.backfill_days, args.overlap_days,
        Path(args.data_dir), history_days=args.history_days,
    )
    out = Path(args.report)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    with (out.parent / "multi_timeframe_data_probe.csv").open("w", newline="", encoding="utf-8") as handle:
        fields = ["symbol", "status", "hourly_stored", "daily_stored", "hourly_fetched", "daily_fetched"]
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in report["instruments"]:
            updates = row.get("updates", {})
            writer.writerow({
                "symbol": row["symbol"], "status": row["status"],
                "hourly_stored": updates.get("hourly", {}).get("stored_candles", 0),
                "daily_stored": updates.get("daily", {}).get("stored_candles", 0),
                "hourly_fetched": updates.get("hourly", {}).get("fetched_valid_candles", 0),
                "daily_fetched": updates.get("daily", {}).get("fetched_valid_candles", 0),
            })
    print(json.dumps({"status": "complete", "instruments": len(report["instruments"]), "window": report["requested_window"]}, ensure_ascii=False))
    return 0 if all(row["status"] == "ok" for row in report["instruments"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
