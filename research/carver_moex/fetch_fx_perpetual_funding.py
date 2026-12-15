"""Download public MOEX ISS historical funding for currency perpetual futures."""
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

BASE_URL = "https://iss.moex.com/iss/history/engines/futures/markets/forts/securities"
INSTRUMENTS = {
    "CNYRUBF": {"face_unit": "CNY", "lot_volume": 1000.0},
    "USDRUBF": {"face_unit": "USD", "lot_volume": 1000.0},
}
PAGE_SIZE = 100
REQUIRED_COLUMNS = {"BOARDID", "TRADEDATE", "SECID", "SWAPRATE"}


def _records(block: dict) -> list[dict[str, Any]]:
    columns = block.get("columns") or []
    return [dict(zip(columns, row)) for row in block.get("data") or []]


def parse_iss_page(payload: dict) -> tuple[list[dict[str, Any]], int]:
    history = payload.get("history")
    if not isinstance(history, dict):
        raise ValueError("MOEX ISS response has no history block")
    missing = REQUIRED_COLUMNS - set(history.get("columns") or [])
    if missing:
        raise ValueError(f"MOEX ISS history is missing required columns: {sorted(missing)}")
    rows = _records(history)
    cursor = _records(payload.get("history.cursor") or {})
    if not cursor or "TOTAL" not in cursor[0]:
        raise ValueError("MOEX ISS response has no history.cursor TOTAL")
    return rows, int(cursor[0]["TOTAL"])


def download_instrument(secid: str, start: date, end: date,
                        session: requests.Session) -> dict[str, Any]:
    if secid not in INSTRUMENTS:
        raise ValueError(f"Unsupported currency perpetual: {secid}")
    if end < start:
        raise ValueError("End date must not precede start date")
    url = f"{BASE_URL}/{secid}.json"
    all_rows: list[dict[str, Any]] = []
    total = None
    offset = 0
    while total is None or offset < total:
        params = {
            "from": start.isoformat(), "till": end.isoformat(),
            "iss.meta": "off", "iss.only": "history,history.cursor",
            "start": offset, "limit": PAGE_SIZE,
        }
        for attempt in range(5):
            try:
                response = session.get(url, params=params, timeout=(15, 90))
                response.raise_for_status()
                page, page_total = parse_iss_page(response.json())
                break
            except (requests.RequestException, ValueError) as exc:
                if attempt == 4:
                    raise RuntimeError(f"{secid} funding page {offset} failed: {exc}") from exc
                delay = 3 * (2 ** attempt)
                print(f"{secid} funding retry {attempt + 1}/5 in {delay}s: {exc}", flush=True)
                time.sleep(delay)
        if total is None:
            total = page_total
        elif total != page_total:
            raise ValueError(f"{secid} ISS total changed during pagination: {total} -> {page_total}")
        if not page:
            raise ValueError(f"{secid} returned empty page at offset {offset}, total={total}")
        all_rows.extend(page)
        print(f"{secid} funding: fetched {len(all_rows)}/{total}", flush=True)
        offset += len(page)
        if len(page) < PAGE_SIZE and offset < total:
            raise ValueError(f"{secid} page ended early at {offset}, total={total}")

    observations = []
    for row in all_rows:
        if row.get("SECID") != secid or row.get("BOARDID") != "RFUD":
            raise ValueError(f"{secid} unexpected SECID/BOARDID: {row.get('SECID')}/{row.get('BOARDID')}")
        day = str(row.get("TRADEDATE") or "")
        if not day or not start.isoformat() <= day <= end.isoformat():
            raise ValueError(f"{secid} invalid/out-of-range TRADEDATE: {day!r}")
        rate = row.get("SWAPRATE")
        if rate is None:
            raise ValueError(f"{secid} SWAPRATE is null on {day}")
        curr = row.get("SWAPRATE_CURR")
        observations.append({
            "date": day, "swap_rate": float(rate),
            "swap_rate_curr": None if curr is None else float(curr),
            "board": row["BOARDID"], "secid": row["SECID"],
        })
    dates = [item["date"] for item in observations]
    if not observations or dates != sorted(dates) or len(set(dates)) != len(dates):
        raise ValueError(f"{secid} funding dates are empty, unsorted, or duplicated")
    if len(observations) != total:
        raise ValueError(f"{secid} received {len(observations)} rows but ISS reports {total}")
    values = [item["swap_rate"] for item in observations]
    curr_values = [item["swap_rate_curr"] for item in observations if item["swap_rate_curr"] is not None]
    spec = INSTRUMENTS[secid]
    return {
        "schema_version": 1,
        "source": "Official MOEX ISS historical trading results",
        "source_url": url,
        "instrument": secid,
        "board": "RFUD",
        "requested_from": start.isoformat(),
        "requested_till": end.isoformat(),
        "rows_total": total,
        "rows_received": len(observations),
        "first_date": dates[0], "last_date": dates[-1],
        "unique_dates": len(set(dates)),
        "swaprate_non_null": len(values),
        "swaprate_curr_non_null": len(curr_values),
        "swaprate_min": min(values), "swaprate_max": max(values),
        "swaprate_mean": statistics.fmean(values),
        "swaprate_curr_min": min(curr_values) if curr_values else None,
        "swaprate_curr_max": max(curr_values) if curr_values else None,
        "face_unit": spec["face_unit"],
        "lot_volume": spec["lot_volume"],
        "funding_field_used": "SWAPRATE",
        "funding_conversion": "-position × SWAPRATE × LOTVOLUME, RUB",
        "observations": observations,
        "unit_note": (
            "MOEX official perpetual FX specification defines the contract lot as "
            f"{spec['lot_volume']:g} {spec['face_unit']} and end-of-day VM adjustment "
            "as SwapRate × Lot in RUB. SWAPRATE_CURR is preserved for audit only; "
            "it is not substituted for SWAPRATE."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-date", default="2023-11-14")
    parser.add_argument("--to-date", default=date.today().isoformat())
    parser.add_argument("--output-dir", default=".")
    args = parser.parse_args()
    start, end = date.fromisoformat(args.from_date), date.fromisoformat(args.to_date)
    session = requests.Session()
    session.headers.update({"User-Agent": "moex-carver-research/1.0"})
    output = Path(args.output_dir)
    output.mkdir(parents=True, exist_ok=True)
    for secid in INSTRUMENTS:
        report = download_instrument(secid, start, end, session)
        raw_path = output / f"{secid.lower()}-funding-raw.json"
        audit_path = output / f"{secid.lower()}-funding-audit.json"
        raw_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        audit = {key: value for key, value in report.items() if key != "observations"}
        audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(audit, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
