#!/usr/bin/env python3
"""Read-only MOEX stock-market trading-date calendar adapter.

The stock calendar distinguishes ordinary trading dates, holidays, transferred
working days, and weekend additional sessions (ДСВД). Weekend sessions are
attributed by MOEX to the next regular trading date; never infer that date by
adding one or two calendar days.
"""
from __future__ import annotations

import argparse
import json
import traceback
import urllib.error
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from typing import Any

try:
    from scripts.multi_timeframe_data import get_json, table_rows
except ModuleNotFoundError:  # direct execution: python scripts/multi_timeframe_calendar.py
    from multi_timeframe_data import get_json, table_rows


class CalendarError(ValueError):
    pass


def parse_stock_calendar(payload: dict[str, Any]) -> dict[str, Any]:
    rows = table_rows(payload, "off_days")
    if not rows:
        raise CalendarError("MOEX stock calendar returned no off_days rows")

    by_date: dict[str, dict[str, Any]] = {}
    mapping: dict[str, str | None] = {}
    counts: Counter[str] = Counter()

    for row in rows:
        raw_day = row.get("tradedate")
        try:
            day = date.fromisoformat(str(raw_day))
        except (TypeError, ValueError) as exc:
            raise CalendarError(f"Invalid calendar tradedate: {raw_day!r}") from exc
        day_key = day.isoformat()
        if day_key in by_date:
            raise CalendarError(f"Duplicate stock calendar date: {day_key}")

        reason = str(row.get("reason") or "").strip().upper()
        if reason not in {"W", "N", "T", "H"}:
            raise CalendarError(f"Unknown MOEX stock calendar reason {reason!r} on {day_key}")

        session_raw = row.get("trade_session_date")
        session_date: date | None = None
        if session_raw not in (None, ""):
            try:
                session_date = date.fromisoformat(str(session_raw))
            except ValueError as exc:
                raise CalendarError(
                    f"Invalid trade_session_date {session_raw!r} on {day_key}"
                ) from exc

        is_traded_raw = row.get("is_traded")
        is_traded = None if is_traded_raw in (None, "") else int(is_traded_raw)

        if reason == "W":
            if session_date is None:
                raise CalendarError(f"Weekend session {day_key} has no MOEX trade_session_date")
            if session_date <= day:
                raise CalendarError(
                    f"Weekend session {day_key} must map to a later trading date, got {session_date}"
                )
            mapped = session_date.isoformat()
        elif reason in {"N", "T"}:
            if is_traded not in (None, 1):
                raise CalendarError(f"Trading date {day_key} has is_traded={is_traded!r}")
            mapped = day_key
        else:  # H — official holiday; it is not itself a regular trading date.
            if is_traded == 1:
                raise CalendarError(f"Holiday {day_key} unexpectedly has is_traded=1")
            mapped = None

        by_date[day_key] = {
            "tradedate": day_key,
            "reason": reason,
            "is_traded": is_traded,
            "trade_session_date": session_date.isoformat() if session_date else None,
            "mapped_trading_date": mapped,
        }
        mapping[day_key] = mapped
        counts[reason] += 1

    return {
        "calendar_rows": len(rows),
        "reason_counts": dict(sorted(counts.items())),
        "date_mapping": mapping,
        "rows": [by_date[key] for key in sorted(by_date)],
        "source": "MOEX ISS /iss/calendars/stock.json",
        "read_only": True,
        "execution_enabled": False,
    }


def fetch_stock_calendar(start: str, end: str) -> dict[str, Any]:
    try:
        start_date = date.fromisoformat(start)
        end_date = date.fromisoformat(end)
    except ValueError as exc:
        raise CalendarError("Calendar range must use ISO dates") from exc
    if end_date < start_date:
        raise CalendarError("Calendar end must not precede start")
    # MOEX documents both the stock-specific endpoint and the combined
    # calendar endpoint. Prefer stock-specific data; if ISS returns an empty
    # or non-JSON response, fall back to the combined endpoint and project
    # its stock_* fields into the same schema.
    rows: list[dict[str, Any]] = []
    cursor = start_date
    stock_endpoint_error: Exception | None = None

    def calendar_json(path: str, params: dict[str, str]) -> dict[str, Any]:
        # apim.moex.com calendar endpoints require an authorized bearer token.
        # The public ISS developer manual documents anonymous ISS access over HTTP;
        # try that first, then HTTPS as a fallback.
        errors: list[str] = []
        for base_url in ("http://iss.moex.com/iss", "https://iss.moex.com/iss"):
            try:
                return get_json(path, params, base_url=base_url)
            except Exception as exc:
                errors.append(f"{base_url}: {type(exc).__name__}: {exc}")
        raise CalendarError("All official MOEX ISS hosts failed: " + " | ".join(errors))

    try:
        while cursor <= end_date:
            year_end = min(end_date, date(cursor.year, 12, 31))
            payload = calendar_json("/calendars/stock.json", {
                "from": cursor.isoformat(),
                "till": year_end.isoformat(),
                "show_all_days": "1",
                "iss.only": "off_days",
            })
            rows.extend(table_rows(payload, "off_days"))
            cursor = year_end + timedelta(days=1)
    except Exception as exc:
        stock_endpoint_error = exc
        rows = []
        cursor = start_date

    if stock_endpoint_error is not None:
        while cursor <= end_date:
            year_end = min(end_date, date(cursor.year, 12, 31))
            payload = calendar_json("/calendars.json", {
                "from": cursor.isoformat(),
                "till": year_end.isoformat(),
                "show_all_days": "1",
                "iss.only": "off_days",
            })
            combined_rows = table_rows(payload, "off_days")
            rows.extend({
                "tradedate": row.get("tradedate"),
                "is_traded": row.get("stock_workday"),
                "trade_session_date": row.get("stock_trade_session_date"),
                "reason": row.get("stock_reason"),
            } for row in combined_rows)
            cursor = year_end + timedelta(days=1)
        if not rows:
            raise CalendarError(
                f"Both MOEX calendar endpoints failed; stock endpoint: {stock_endpoint_error}"
            ) from stock_endpoint_error

    report = parse_stock_calendar({
        "off_days": {
            "columns": ["tradedate", "is_traded", "trade_session_date", "reason"],
            "data": [[row.get(key) for key in
                      ("tradedate", "is_traded", "trade_session_date", "reason")]
                     for row in rows],
        }
    })
    expected_days = (end_date - start_date).days + 1
    report["requested_window"] = {"from": start, "till": end, "calendar_days": expected_days}
    report["coverage_complete"] = report["calendar_rows"] == expected_days
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--from-date", default=(date.today() - timedelta(days=365)).isoformat())
    parser.add_argument("--till-date", default=(date.today() + timedelta(days=10)).isoformat())
    parser.add_argument("--output", default="reports/moex_stock_calendar.json")
    args = parser.parse_args()
    output = Path(args.output)
    diagnostic = output.with_name("moex_calendar_diagnostic.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        report = fetch_stock_calendar(args.from_date, args.till_date)
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        summary = {
            "status": "success",
            "requested_window": report["requested_window"],
            "calendar_rows": report["calendar_rows"],
            "coverage_complete": report["coverage_complete"],
            "reason_counts": report["reason_counts"],
            "weekend_mappings": [row for row in report["rows"] if row["reason"] == "W"][:20],
            "read_only": True,
            "execution_enabled": False,
        }
        diagnostic.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(summary, ensure_ascii=False))
        if not report["coverage_complete"]:
            raise CalendarError("MOEX stock calendar did not cover every requested calendar date")
        return 0
    except Exception as exc:
        details: dict[str, Any] = {
            "status": "error",
            "command": "python scripts/multi_timeframe_calendar.py",
            "exception_type": type(exc).__name__,
            "error": str(exc),
            "traceback": traceback.format_exc(),
            "read_only": True,
            "execution_enabled": False,
        }
        root_cause = exc
        while getattr(root_cause, "__cause__", None) is not None:
            root_cause = root_cause.__cause__
        if isinstance(root_cause, urllib.error.HTTPError):
            details.update({
                "http_status": root_cause.code,
                "http_reason": root_cause.reason,
                "request_url": root_cause.url,
                "response_body": root_cause.read(2000).decode("utf-8", errors="replace"),
            })
        elif isinstance(root_cause, urllib.error.URLError):
            details["url_error_reason"] = str(root_cause.reason)
        if root_cause is not exc:
            details["root_cause"] = f"{type(root_cause).__name__}: {root_cause}"
        diagnostic.write_text(json.dumps(details, ensure_ascii=False, indent=2), encoding="utf-8")
        print("MOEX_CALENDAR_DIAGNOSTIC=" + json.dumps(details, ensure_ascii=False))
        raise


if __name__ == "__main__":
    raise SystemExit(main())
