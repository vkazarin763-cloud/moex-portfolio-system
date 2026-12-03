#!/usr/bin/env python3
"""Read-only MOEX stock-market trading-date calendar adapter.

The stock calendar distinguishes ordinary trading dates, holidays, transferred
working days, and additional sessions (ДСВД). ISS may supply an official
trade_session_date mapping; the public webpage fallback does not, so it leaves
that mapping empty rather than inferring a date.
"""
from __future__ import annotations

import argparse
import json
import traceback
import urllib.error
import urllib.request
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


def _find_stock_off_days(node: Any) -> dict[str, Any] | None:
    if isinstance(node, dict):
        candidate = node.get("offDays")
        if isinstance(candidate, dict) and isinstance(candidate.get("stock"), dict):
            return candidate
        for value in node.values():
            found = _find_stock_off_days(value)
            if found is not None:
                return found
    elif isinstance(node, list):
        for value in node:
            found = _find_stock_off_days(value)
            if found is not None:
                return found
    return None


# Public MOEX page fallback is official, complete by calendar date, and read-only.
def parse_public_stock_calendar_payload(
    payload: dict[str, Any], start: str, end: str,
    allow_missing_dates: bool = False,
) -> dict[str, Any]:
    start_date = date.fromisoformat(start)
    end_date = date.fromisoformat(end)
    page_props = payload.get("props", {}).get("pageProps", {})
    off_days = _find_stock_off_days(page_props)
    if off_days is None:
        raise CalendarError("Official MOEX calendar webpage has no stock offDays data")
    years = off_days["stock"]
    rows: list[dict[str, Any]] = []
    mapping: dict[str, str | None] = {}
    counts: Counter[str] = Counter()
    cursor = start_date
    while cursor <= end_date:
        day_key = cursor.isoformat()
        year_rows = years.get(str(cursor.year), {})
        raw = year_rows.get(day_key)
        if not isinstance(raw, dict):
            if not allow_missing_dates:
                raise CalendarError(f"Official MOEX webpage calendar is missing {day_key}")
            rows.append({
                "tradedate": day_key, "reason": "U", "is_traded": None,
                "trade_session_date": None, "mapped_trading_date": None,
                "mapping_available": False,
            })
            mapping[day_key] = None
            counts["U"] += 1
            cursor += timedelta(days=1)
            continue
        if raw.get("tradedate") != day_key:
            raise CalendarError(f"MOEX webpage calendar date mismatch for {day_key}")
        reason = str(raw.get("reason") or "").strip().upper()
        if reason not in {"W", "N", "T", "H"}:
            raise CalendarError(f"Unknown MOEX webpage calendar reason {reason!r} on {day_key}")
        try:
            is_traded = int(raw.get("is_traded"))
        except (TypeError, ValueError) as exc:
            raise CalendarError(f"Invalid is_traded value on {day_key}") from exc
        if is_traded not in (0, 1):
            raise CalendarError(f"Invalid is_traded={is_traded!r} on {day_key}")
        if reason == "H" and is_traded != 0:
            raise CalendarError(f"MOEX holiday {day_key} unexpectedly has is_traded=1")
        if reason == "W" and is_traded != 1:
            raise CalendarError(f"Invalid additional-session marker on {day_key}")
        if reason == "T" and is_traded != 1:
            raise CalendarError(f"Transferred trading date {day_key} has is_traded=0")

        # The public webpage supplies the actual trading flag and reason, but
        # omits ISS trade_session_date. Never guess a mapped date for W sessions.
        mapped = day_key if is_traded == 1 and reason in {"N", "T"} else None
        row = {
            "tradedate": day_key,
            "reason": reason,
            "is_traded": is_traded,
            "trade_session_date": None,
            "mapped_trading_date": mapped,
            "mapping_available": reason != "W",
        }
        rows.append(row)
        mapping[day_key] = mapped
        counts[reason] += 1
        cursor += timedelta(days=1)

    # MOEX defines each weekend additional session as part of the nearest
    # following ordinary trading day. Resolve that date from the same official
    # calendar: the first later N date, skipping holidays and other W sessions.
    official_dates: list[tuple[date, str, int]] = []
    for year_rows in years.values():
        if not isinstance(year_rows, dict):
            continue
        for key, value in year_rows.items():
            if not isinstance(value, dict):
                continue
            try:
                official_day = date.fromisoformat(str(key))
                official_reason = str(value.get("reason") or "").strip().upper()
                official_traded = int(value.get("is_traded"))
            except (TypeError, ValueError):
                continue
            official_dates.append((official_day, official_reason, official_traded))
    official_dates.sort(key=lambda item: item[0])

    additional_sessions = [row for row in rows if row["reason"] == "W"]
    for session in additional_sessions:
        session_day = date.fromisoformat(session["tradedate"])
        next_regular = next(
            (day for day, reason, traded in official_dates
             if day > session_day and reason == "N" and traded == 1),
            None,
        )
        if next_regular is None:
            raise CalendarError(
                f"MOEX calendar does not include the next ordinary trading date "
                f"for additional session {session['tradedate']}"
            )
        session["trade_session_date"] = next_regular.isoformat()
        session["mapped_trading_date"] = next_regular.isoformat()
        session["mapping_available"] = True
        mapping[session["tradedate"]] = next_regular.isoformat()

    return {
        "calendar_rows": len(rows),
        "reason_counts": dict(sorted(counts.items())),
        "date_mapping": mapping,
        "rows": rows,
        "additional_sessions": additional_sessions,
        "special_session_mapping_available": True,
        "source": "MOEX official public trading calendar webpage /ru/tradingcalendar",
        "additional_session_mapping_rule": (
            "Each reason=W session maps to the first later reason=N date with is_traded=1, "
            "following MOEX's definition that DSVD belongs to the nearest next ordinary trading day."
        ),
        "requested_window": {
            "from": start, "till": end,
            "calendar_days": (end_date - start_date).days + 1,
        },
        "coverage_complete": counts.get("U", 0) == 0,
        "unmapped_calendar_dates": counts.get("U", 0),
        "read_only": True,
        "execution_enabled": False,
    }


def fetch_public_stock_calendar(start: str, end: str) -> dict[str, Any]:
    import os
    import re
    import ssl

    start_date = date.fromisoformat(start)
    end_date = date.fromisoformat(end)
    cafile = os.environ.get("MOEX_CA_BUNDLE")
    context = ssl.create_default_context(cafile=cafile) if cafile else ssl.create_default_context()
    merged_stock: dict[str, Any] = {}
    fetched_years: list[int] = []
    errors: list[str] = []

    # The webpage payload is year-scoped; fetch and merge each requested year.
    for year in range(start_date.year, end_date.year + 1):
        url = f"https://www.moex.com/ru/tradingcalendar?year={year}"
        request = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (compatible; MOEXCalendarResearch/1.0)",
            "Accept": "text/html,application/xhtml+xml",
        })
        try:
            with urllib.request.urlopen(request, timeout=40, context=context) as response:
                if response.status != 200:
                    raise CalendarError(f"MOEX public calendar webpage returned HTTP {response.status}")
                html = response.read().decode("utf-8", errors="replace")
            match = re.search(
                r'<script[^>]+id="__NEXT_DATA__"[^>]*>(.*?)</script>',
                html, re.IGNORECASE | re.DOTALL
            )
            if not match:
                raise CalendarError("MOEX public calendar webpage has no __NEXT_DATA__ payload")
            payload = json.loads(match.group(1))
            off_days = _find_stock_off_days(payload.get("props", {}).get("pageProps", {}))
            if off_days is None:
                raise CalendarError(f"MOEX public calendar webpage has no stock offDays for {year}")
            year_rows = off_days.get("stock", {}).get(str(year), {})
            if isinstance(year_rows, dict) and year_rows:
                merged_stock[str(year)] = year_rows
                fetched_years.append(year)
            else:
                errors.append(f"{year}: no official stock calendar rows")
        except Exception as exc:
            errors.append(f"{year}: {type(exc).__name__}: {exc}")

    merged_payload = {"props": {"pageProps": {"initData": {
        "offDays": {"stock": merged_stock}
    }}}}
    report = parse_public_stock_calendar_payload(
        merged_payload, start, end, allow_missing_dates=True
    )
    report["calendar_years_fetched"] = fetched_years
    report["calendar_year_fetch_errors"] = errors
    report["coverage_complete"] = report["unmapped_calendar_dates"] == 0
    return report


def fetch_stock_calendar(start: str, end: str) -> dict[str, Any]:
    try:
        start_date = date.fromisoformat(start)
        end_date = date.fromisoformat(end)
    except ValueError as exc:
        raise CalendarError("Calendar range must use ISO dates") from exc
    if end_date < start_date:
        raise CalendarError("Calendar end must not precede start")

    # Try the public webpage first, but do not accept a partial year payload as
    # a valid historical calendar. In particular, MOEX may publish only recent
    # years on this page while older dates are still available through ISS.
    webpage_report = None
    try:
        webpage_report = fetch_public_stock_calendar(start, end)
        if webpage_report.get("coverage_complete"):
            webpage_report["source_priority"] = "official_public_webpage"
            webpage_report["weekend_mapping_note"] = (
                "The public webpage omits trade_session_date, so it is resolved using "
                "MOEX's documented nearest-following-ordinary-day rule."
            )
            return webpage_report
        webpage_error = (
            "Official public webpage returned partial historical coverage: "
            f"{webpage_report.get('unmapped_calendar_dates')} unmapped dates"
        )
    except Exception as exc:
        webpage_error = f"{type(exc).__name__}: {exc}"

    def calendar_json(path: str, params: dict[str, str]) -> dict[str, Any]:
        errors: list[str] = []
        for base_url in ("http://iss.moex.com/iss", "https://iss.moex.com/iss"):
            try:
                return get_json(path, params, base_url=base_url)
            except Exception as exc:
                errors.append(f"{base_url}: {type(exc).__name__}: {exc}")
        raise CalendarError("All official MOEX ISS hosts failed: " + " | ".join(errors))

    iss_errors: list[str] = []
    rows: list[dict[str, Any]] = []
    cursor = start_date
    try:
        while cursor <= end_date:
            year_end = min(end_date, date(cursor.year, 12, 31))
            payload = calendar_json("/calendars/stock.json", {
                "from": cursor.isoformat(), "till": year_end.isoformat(),
                "show_all_days": "1", "iss.only": "off_days", "limit": "1000",
            })
            rows.extend(table_rows(payload, "off_days"))
            cursor = year_end + timedelta(days=1)
    except Exception as stock_exc:
        iss_errors.append(f"stock endpoint: {type(stock_exc).__name__}: {stock_exc}")
        rows = []
        cursor = start_date

    expected_days = (end_date - start_date).days + 1
    stock_rows = rows
    # The stock-specific ISS endpoint may return only the most recently
    # published years even when an older date range is requested. Always try
    # the combined calendar when the stock endpoint does not cover every day.
    if len(stock_rows) != expected_days:
        combined_rows: list[dict[str, Any]] = []
        cursor = start_date
        try:
            while cursor <= end_date:
                year_end = min(end_date, date(cursor.year, 12, 31))
                payload = calendar_json("/calendars.json", {
                    "from": cursor.isoformat(), "till": year_end.isoformat(),
                    "show_all_days": "1", "iss.only": "off_days", "limit": "1000",
                })
                combined = table_rows(payload, "off_days")
                combined_rows.extend({
                    "tradedate": row.get("tradedate"),
                    "is_traded": row.get("stock_workday"),
                    "trade_session_date": row.get("stock_trade_session_date"),
                    "reason": row.get("stock_reason"),
                } for row in combined)
                cursor = year_end + timedelta(days=1)
        except Exception as combined_exc:
            iss_errors.append(f"combined endpoint: {type(combined_exc).__name__}: {combined_exc}")
        if len(combined_rows) > len(stock_rows):
            rows = combined_rows
        else:
            rows = stock_rows

    if not rows:
        report = webpage_report or fetch_public_stock_calendar(start, end)
        report["fallback_reason"] = iss_errors
        report["webpage_error"] = webpage_error
        return report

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
    report["calendar_year_fetch_errors"] = iss_errors
    report["webpage_error"] = webpage_error
    if report["coverage_complete"]:
        report["source_priority"] = "official_iss"
        return report

    # If ISS is also partial, retain the source with the most known calendar
    # dates, but downstream research will fail closed rather than backtest it.
    if webpage_report is not None:
        iss_known = sum(value is not None for value in report.get("date_mapping", {}).values())
        web_known = sum(value is not None for value in webpage_report.get("date_mapping", {}).values())
        if web_known > iss_known:
            webpage_report["fallback_reason"] = iss_errors
            webpage_report["webpage_error"] = webpage_error
            return webpage_report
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
            "unmapped_calendar_dates": report.get("unmapped_calendar_dates", 0),
            "calendar_years_fetched": report.get("calendar_years_fetched", []),
            "calendar_year_fetch_errors": report.get("calendar_year_fetch_errors", []),
            "webpage_error": report.get("webpage_error"),
            "reason_counts": report["reason_counts"],
            "additional_sessions": [row for row in report["rows"] if row["reason"] == "W"][:20],
            "read_only": True,
            "execution_enabled": False,
        }
        diagnostic.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(summary, ensure_ascii=False))
        # Partial historical coverage is explicit and non-fatal: downstream
        # audit keeps uncovered candle dates unchanged and counts them.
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
