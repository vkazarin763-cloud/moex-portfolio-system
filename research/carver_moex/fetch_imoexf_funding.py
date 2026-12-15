"""Download public MOEX ISS daily historical funding observations for IMOEXF.

The official ISS history endpoint exposes SWAPRATE and SWAPRATE_CURR. Pages
are fetched with verified TLS; raw values are preserved without guessing units.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any

import requests

ISS_URL = (
    "https://iss.moex.com/iss/history/engines/futures/markets/forts/"
    "securities/IMOEXF.json"
)
START_DATE = date(2023, 11, 14)
PAGE_SIZE = 100
REQUIRED_COLUMNS = {"BOARDID", "TRADEDATE", "SECID", "SWAPRATE"}


def _records(block: dict) -> list[dict[str, Any]]:
    columns = block.get("columns") or []
    return [dict(zip(columns, row)) for row in block.get("data") or []]


def parse_iss_page(payload: dict) -> tuple[list[dict[str, Any]], int]:
    history = payload.get("history")
    if not isinstance(history, dict):
        raise ValueError("MOEX ISS response has no history block")
    columns = set(history.get("columns") or [])
    missing = REQUIRED_COLUMNS - columns
    if missing:
        raise ValueError(f"MOEX ISS history is missing required columns: {sorted(missing)}")
    rows = _records(history)
    cursor_rows = _records(payload.get("history.cursor") or {})
    if not cursor_rows or "TOTAL" not in cursor_rows[0]:
        raise ValueError("MOEX ISS response has no history.cursor TOTAL")
    return rows, int(cursor_rows[0]["TOTAL"])


def download_history(
    start: date, end: date, output_dir: Path, *,
    session: requests.Session | None = None,
) -> dict[str, Any]:
    if start < START_DATE:
        raise ValueError(f"IMOEXF history starts no earlier than {START_DATE.isoformat()}")
    if end < start:
        raise ValueError("End date must not precede start date")

    client = session or requests.Session()
    client.headers.update({"User-Agent": "moex-carver-research/1.0"})
    all_rows: list[dict[str, Any]] = []
    total: int | None = None
    offset = 0

    while total is None or offset < total:
        params = {
            "from": start.isoformat(),
            "till": end.isoformat(),
            "iss.meta": "off",
            "iss.only": "history,history.cursor",
            "start": offset,
            "limit": PAGE_SIZE,
        }
        response = None
        for attempt in range(5):
            try:
                response = client.get(ISS_URL, params=params, timeout=(15, 90))
                response.raise_for_status()
                payload = response.json()
                page_rows, page_total = parse_iss_page(payload)
                break
            except (requests.RequestException, ValueError) as exc:
                if attempt == 4:
                    raise RuntimeError(
                        f"MOEX ISS funding page start={offset} failed: {exc}"
                    ) from exc
                delay = 3 * (2 ** attempt)
                print(
                    f"MOEX ISS page {offset} attempt {attempt + 1}/5 failed: "
                    f"{exc}; retrying in {delay}s",
                    flush=True,
                )
                time.sleep(delay)
        if response is None:
            raise RuntimeError(f"MOEX ISS funding page start={offset} returned no response")
        if total is None:
            total = page_total
        elif total != page_total:
            raise ValueError(f"MOEX ISS history total changed during pagination: {total} -> {page_total}")
        if not page_rows:
            raise ValueError(f"MOEX ISS returned an empty page at offset {offset} before total={total}")
        all_rows.extend(page_rows)
        print(
            f"IMOEXF funding history: fetched {len(all_rows)}/{total} rows",
            flush=True,
        )
        offset += len(page_rows)
        if len(page_rows) < PAGE_SIZE and offset < total:
            raise ValueError(
                f"MOEX ISS page ended early at {offset}, but cursor total is {total}"
            )

    observations = []
    for row in all_rows:
        if row.get("SECID") != "IMOEXF" or row.get("BOARDID") != "RFUD":
            raise ValueError(
                f"Unexpected instrument/board in funding history: "
                f"{row.get('SECID')}/{row.get('BOARDID')}"
            )
        trade_date = str(row.get("TRADEDATE") or "")
        if not trade_date:
            raise ValueError("MOEX ISS returned a row without TRADEDATE")
        if not (start.isoformat() <= trade_date <= end.isoformat()):
            raise ValueError(f"Out-of-range funding date: {trade_date}")
        raw = row.get("SWAPRATE")
        raw_curr = row.get("SWAPRATE_CURR")
        observations.append({
            "date": trade_date,
            "swap_rate": None if raw is None else float(raw),
            "swap_rate_curr": None if raw_curr is None else float(raw_curr),
            "board": row["BOARDID"],
            "secid": row["SECID"],
        })

    dates = [item["date"] for item in observations]
    if dates != sorted(dates):
        raise ValueError("MOEX ISS funding rows are not in ascending date order")
    if len(set(dates)) != len(dates):
        raise ValueError("MOEX ISS funding history contains duplicate trading dates")
    if len(observations) != total:
        raise ValueError(f"Fetched {len(observations)} rows but ISS cursor reports {total}")
    if not observations or observations[0]["date"] != start.isoformat():
        raise ValueError(
            f"Funding history does not start on requested first date {start.isoformat()}"
        )
    if any(item["swap_rate"] is None for item in observations):
        missing = [item["date"] for item in observations if item["swap_rate"] is None]
        raise ValueError(f"SWAPRATE is missing on {len(missing)} trading dates: {missing[:10]}")

    values = [float(item["swap_rate"]) for item in observations]
    curr_values = [float(item["swap_rate_curr"]) for item in observations
                   if item["swap_rate_curr"] is not None]
    report = {
        "schema_version": 1,
        "source": "Official MOEX ISS historical trading results",
        "source_url": ISS_URL,
        "instrument": "IMOEXF",
        "board": "RFUD",
        "requested_from": start.isoformat(),
        "requested_till": end.isoformat(),
        "rows_total": total,
        "rows_received": len(observations),
        "first_date": dates[0],
        "last_date": dates[-1],
        "unique_dates": len(set(dates)),
        "swaprate_non_null": len(values),
        "swaprate_curr_non_null": len(curr_values),
        "swaprate_min": min(values),
        "swaprate_max": max(values),
        "swaprate_mean": statistics.fmean(values),
        "swaprate_curr_min": min(curr_values) if curr_values else None,
        "swaprate_curr_max": max(curr_values) if curr_values else None,
        "face_unit": "RUB",
        "lot_volume": 10.0,
        "funding_field_used": "SWAPRATE",
        "funding_conversion": "-position × SWAPRATE × LOTVOLUME, RUB",
        "observations": observations,
        "unit_note": (
            "MOEX IMOEXF specification uses RUB face unit and lot volume 10. "
            "Raw SWAPRATE and SWAPRATE_CURR are preserved; the backtest applies "
            "SWAPRATE × exact MOEX LOTVOLUME after runtime metadata validation."
        ),
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    raw_path = output_dir / "imoexf-funding-raw.json"
    audit_path = output_dir / "imoexf-funding-audit.json"
    raw_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    audit = {key: value for key, value in report.items() if key != "observations"}
    audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(audit, ensure_ascii=False, indent=2))
    print(f"Saved raw ISS funding history: {raw_path}")
    print(f"Saved funding audit: {audit_path}")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-date", default=START_DATE.isoformat())
    parser.add_argument("--to-date", default=date.today().isoformat())
    parser.add_argument("--output-dir", default=".")
    args = parser.parse_args()
    download_history(
        date.fromisoformat(args.from_date),
        date.fromisoformat(args.to_date),
        Path(args.output_dir),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
