from __future__ import annotations

import os
import time as time_module
from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo

import requests


MOSCOW = ZoneInfo("Europe/Moscow")
MOEX_ISS = "https://iss.moex.com/iss/engines"


def market_for_instrument(instrument: str) -> str:
    suffix = instrument.rsplit("@", 1)[-1].upper() if "@" in instrument else ""
    return "futures" if suffix in {"FORTS", "RTSX", "RUSX"} else "stock"


class MoexTradingCalendar:
    """Fail-closed calendar based on MOEX ISS engine timetable and daily exceptions."""

    def __init__(self, session=None, timeout: int = 12):
        self.session = session or requests.Session()
        if hasattr(self.session, "headers"):
            self.session.headers.update({
                "Accept": "application/json",
                "User-Agent": "moex-portfolio-system/1.0",
            })
        self.timeout = timeout
        self._cache: dict[tuple[str, int], dict] = {}

    @staticmethod
    def _table(payload: dict, name: str) -> list[dict]:
        table = payload.get(name) or {}
        columns = table.get("columns") or []
        rows = table.get("data") or []
        return [dict(zip(columns, values)) for values in rows if len(values) == len(columns)]

    @staticmethod
    def _as_date(value) -> date | None:
        if not value:
            return None
        try:
            return date.fromisoformat(str(value)[:10])
        except ValueError:
            return None

    @staticmethod
    def _as_time(value) -> time | None:
        if not value:
            return None
        try:
            return time.fromisoformat(str(value))
        except ValueError:
            return None

    def _load_year(self, market: str, year: int) -> dict:
        key = (market, year)
        if key in self._cache:
            return self._cache[key]
        url = f"{MOEX_ISS}/{market}.json"
        response = None
        verify = (
            os.getenv("MOEX_CA_BUNDLE")
            or os.getenv("REQUESTS_CA_BUNDLE")
            or True
        )
        for attempt in range(3):
            try:
                response = self.session.get(
                    url,
                    params={"iss.only": "engine,timetable,dailytable"},
                    timeout=self.timeout,
                    verify=verify,
                )
                response.raise_for_status()
                break
            except (requests.exceptions.ConnectionError, requests.exceptions.Timeout):
                if attempt == 2:
                    raise
                time_module.sleep(0.25 * (attempt + 1))
        if response is None:
            raise RuntimeError("MOEX trading calendar request did not return a response")
        headers = getattr(response, "headers", {}) or {}
        body = (getattr(response, "text", "") or "").strip()
        try:
            payload = response.json()
        except ValueError as exc:
            detail = "empty body" if not body else f"non-JSON body={' '.join(body[:300].split())!r}"
            raise ValueError(
                f"MOEX {market} engine schedule returned {detail} "
                f"(HTTP {getattr(response, 'status_code', 'unknown')}, "
                f"Content-Type={headers.get('Content-Type', '')!r}, "
                f"URL={getattr(response, 'url', url)})"
            ) from exc

        weekly_rows = self._table(payload, "timetable")
        daily_rows = self._table(payload, "dailytable")
        if not weekly_rows:
            raise ValueError(f"MOEX {market} engine schedule has no weekly timetable")
        weekly: dict[int, list[dict]] = {}
        for row in weekly_rows:
            try:
                weekday = int(row.get("week_day"))
            except (TypeError, ValueError):
                continue
            if 1 <= weekday <= 7:
                weekly.setdefault(weekday, []).append(row)
        if not weekly:
            raise ValueError(f"MOEX {market} engine schedule has no usable weekdays")

        daily: dict[date, dict] = {}
        for row in daily_rows:
            day = self._as_date(row.get("date"))
            if day and day.year == year:
                daily[day] = row
        result = {"weekly": weekly, "daily": daily}
        self._cache[key] = result
        return result

    @staticmethod
    def _parse_timestamp(value: str | datetime) -> datetime:
        if isinstance(value, datetime):
            parsed = value
        else:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(MOSCOW)

    def is_open_at(self, timestamp: str | datetime, market: str) -> bool:
        market = market.lower()
        if market not in {"stock", "futures"}:
            raise ValueError(f"Unsupported MOEX market: {market}")
        local = self._parse_timestamp(timestamp)
        schedule = self._load_year(market, local.year)
        day_row = schedule["daily"].get(local.date())
        if day_row is not None:
            try:
                if int(day_row.get("is_work_day")) != 1:
                    return False
            except (TypeError, ValueError):
                return False
            day_start = self._as_time(day_row.get("start_time"))
            day_stop = self._as_time(day_row.get("stop_time"))
            intervals = [(day_start, day_stop)] if day_start and day_stop else []
        else:
            intervals = []
        if not intervals:
            weekday_rows = schedule["weekly"].get(local.isoweekday(), [])
            for row in weekday_rows:
                try:
                    if int(row.get("is_work_day")) != 1:
                        continue
                except (TypeError, ValueError):
                    continue
                start = self._as_time(row.get("start_time"))
                stop = self._as_time(row.get("stop_time"))
                if start and stop:
                    intervals.append((start, stop))
        current = local.time().replace(tzinfo=None)
        return any(start <= current < stop for start, stop in intervals)


def is_moex_session_timestamp(timestamp: str | datetime, instrument: str,
                              calendar: MoexTradingCalendar) -> bool:
    return calendar.is_open_at(timestamp, market_for_instrument(instrument))
