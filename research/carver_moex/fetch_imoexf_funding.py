"""Download the public MOEX IMOEXF daily funding export for research.

The exchange's export is a CSV endpoint linked from the IMOEXF trading-results
page. Values are preserved exactly as published; this module does not apply
the contract lot multiplier or infer funding for missing sessions.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import statistics
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any

import requests

EXPORT_URL = "https://www.moex.com/ru/derivatives/contractresults-exp.aspx"
START_DATE = date(2023, 11, 14)


def _detect_delimiter(sample: str) -> str:
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t").delimiter
    except csv.Error:
        return ","


def parse_funding_csv(payload: str) -> dict[str, Any]:
    payload = payload.lstrip("\ufeff")
    sample = payload[:8192]
    delimiter = _detect_delimiter(sample)
    reader = csv.DictReader(io.StringIO(payload), delimiter=delimiter)
    if not reader.fieldnames:
        raise ValueError("MOEX export has no CSV header")

    fields = [str(name).strip() for name in reader.fieldnames]
    funding_field = next(
        (
            original
            for original, normalized in zip(reader.fieldnames, fields)
            if "swaprate" in normalized.lower().replace("_", "").replace(" ", "")
            or "фандинг" in normalized.lower()
        ),
        None,
    )
    if funding_field is None:
        raise ValueError(f"Funding column not found; CSV headers: {fields}")

    date_field = next(
        (
            original
            for original, normalized in zip(reader.fieldnames, fields)
            if normalized.lower() in {"tradedate", "trade date", "date", "дата"}
        ),
        None,
    )
    rows = []
    for row in reader:
        value = (row.get(funding_field) or "").strip()
        if not value or value in {"-", "—"}:
            continue
        normalized_value = value.replace(" ", "").replace(",", ".")
        try:
            numeric_value = float(normalized_value)
        except ValueError:
            continue
        rows.append(
            {
                "date": (row.get(date_field) or "").strip() if date_field else None,
                "swap_rate_raw": numeric_value,
                "source_row": {str(k): v for k, v in row.items()},
            }
        )

    if not rows:
        raise ValueError("Funding column exists, but no numeric funding observations were found")

    values = [item["swap_rate_raw"] for item in rows]
    return {
        "delimiter": delimiter,
        "headers": fields,
        "funding_field": funding_field,
        "date_field": date_field,
        "row_count_with_funding": len(rows),
        "min_swap_rate_raw": min(values),
        "max_swap_rate_raw": max(values),
        "mean_swap_rate_raw": statistics.fmean(values),
        "observations": rows,
    }


def download_export(start: date, end: date, output_dir: Path) -> dict[str, Any]:
    if start < START_DATE:
        raise ValueError(f"IMOEXF history starts no earlier than {START_DATE.isoformat()}")
    if end < start:
        raise ValueError("End date must not precede start date")

    params = {
        "day1": start.strftime("%Y%m%d"),
        "day2": end.strftime("%Y%m%d"),
        "code": "IMOEXF",
    }
    session = requests.Session()
    session.headers.update({"User-Agent": "moex-carver-research/1.0"})
    last_error: Exception | None = None
    response = None
    for attempt in range(5):
        try:
            response = session.get(EXPORT_URL, params=params, timeout=(15, 90))
            response.raise_for_status()
            break
        except requests.RequestException as exc:
            last_error = exc
            if attempt == 4:
                raise
            delay = 5 * (2 ** attempt)
            print(f"MOEX export attempt {attempt + 1}/5 failed: {exc}; retrying in {delay}s", flush=True)
            time.sleep(delay)
    if response is None:
        raise RuntimeError(f"MOEX export request failed: {last_error}")

    output_dir.mkdir(parents=True, exist_ok=True)
    csv_path = output_dir / "imoexf-funding-raw.csv"
    json_path = output_dir / "imoexf-funding-audit.json"
    # Preserve the exact response even when the exchange changes its export
    # format, so the failed run remains diagnosable from its artifact.
    csv_path.write_bytes(response.content)

    text = response.content.decode(response.encoding or "utf-8-sig", errors="replace")
    preview = " ".join(text[:500].split())
    try:
        if "<html" in text[:1000].lower() or "<!doctype" in text[:1000].lower():
            raise ValueError("response is HTML, not CSV")
        parsed = parse_funding_csv(text)
    except ValueError as exc:
        raise ValueError(
            f"MOEX export could not be parsed: {exc}; HTTP={response.status_code}; "
            f"content-type={response.headers.get('Content-Type')}; "
            f"bytes={len(response.content)}; final_url={response.url}; "
            f"response_preview={preview!r}"
        ) from exc

    report = {
        "source_url": response.url,
        "instrument": "IMOEXF",
        "requested_from": start.isoformat(),
        "requested_till": end.isoformat(),
        "http_status": response.status_code,
        "content_type": response.headers.get("Content-Type"),
        "csv_bytes": len(response.content),
        "funding_unit_note": (
            "Raw SwapRate values are preserved as returned. No lot multiplier "
            "or sign transformation is applied pending schema/settlement validation."
        ),
        **{key: value for key, value in parsed.items() if key != "observations"},
        "observations": parsed["observations"],
    }
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if key != "observations"}, ensure_ascii=False, indent=2))
    print(f"Saved raw CSV: {csv_path}")
    print(f"Saved audit JSON: {json_path}")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-date", default=START_DATE.isoformat())
    parser.add_argument("--to-date", default=date.today().isoformat())
    parser.add_argument("--output-dir", default=".")
    args = parser.parse_args()
    start = date.fromisoformat(args.from_date)
    end = date.fromisoformat(args.to_date)
    download_export(start, end, Path(args.output_dir))
    return 0


if __name__ == "__main__":
    sys.exit(main())
