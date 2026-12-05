from __future__ import annotations

from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo

import requests


MOSCOW = ZoneInfo("Europe/Moscow")
MOEX_ISS = "https://iss.moex.com/iss/calendars"


def market_for_instrument(instrument: str) -> str:
    suffix = instrument.rsplit("@", 1)[-1].upper() if "@" in instrument else ""
    return "futures" if suffix in {"FORTS", "RTSX", "RUSX"} else "stock"


class MoexTradingCalendar:
    """Fail-closed MOEX trading calendar and session-time validator.

    Calendar dates are loaded from MOEX ISS for the relevant market/year.
    If the official calendar cannot be read or has no row for a date, that
    timestamp is not considered tradable.
    """

    def __init__(self, session=None, timeout: int = 12):
        self.session = session or requests.Session()
        if hasattr(self.session, "headers"):
            self.session.headers.update({"Accept": "application/json", "User-Agent": "moex-portfolio-system/1.0"})
        self.timeout = timeout
        self._cache: dict[tuple[str, int], dict[date, dict]] = {}

    def _load_year(self, market: str, year: int) -> dict[date, dict]:
        key = (market, year)
        if key in self._cache:
            return self._cache[key]
        response = self.session.get(
            f"{MOEX_ISS}/{market}.json",
            params={
                "from": f"{year}-01-01",
                "till": f"{year}-12-31",
                "show_all_days": 1,
                "iss.only": "off_days",
            },
            timeout=self.timeout,
        )
        response.raise_for_status()
        headers = getattr(response, "headers", {}) or {}
        content_type = headers.get("Content-Type", "")
        body = response.text.strip()
        status_code = getattr(response, "status_code", "unknown")
        response_url = getattr(response, "url", f"{MOEX_ISS}/{market}.json")
        if not body:
            raise ValueError(
                f"MOEX {market} calendar returned an empty body "
                f"(HTTP {status_code}, Content-Type={content_type!r}, URL={response_url})"
            )
        try:
            payload = response.json()
        except ValueError as exc:
            preview = " ".join(body[:300].split())
            raise ValueError(
                f"MOEX {market} calendar returned non-JSON content "
                f"(HTTP {status_code}, Content-Type={content_type!r}, "
                f"URL={response_url}, body={preview!r})"
            ) from exc
        table = payload.get("off_days") or {}
        columns = table.get("columns") or []
        rows = table.get("data") or []
        if not columns or not rows:
            raise ValueError(f"MOEX {market} calendar returned no daily rows for {year}")
        result: dict[date, dict] = {}
        for values in rows:
            if len(values) != len(columns):
                continue
            row = dict(zip(columns, values))
            raw_day = row.get("tradedate")
            if not raw_day:
                continue
            result[date.fromisoformat(str(raw_day)[:10])] = row
        if not result:
            raise ValueError(f"MOEX {market} calendar has no usable dates for {year}")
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
        rows = self._load_year(market, local.year)
        row = rows.get(local.date())
        if not row:
            return False
        try:
            if int(row.get("is_traded")) != 1:
                return False
        except (TypeError, ValueError):
            return False

        reason = str(row.get("reason") or "").upper()
        current = local.time().replace(tzinfo=None)
        if reason == "W":
            # Additional weekend session (ДСВД): stock market opens at 10:00
            # after the 09:50-10:00 opening auction; futures opens at 10:00.
            start, end = time(10, 0), time(19, 0)
        elif local.weekday() < 5 or reason == "T":
            # Since 14 Sep 2026: 06:50-07:00 opening auction, continuous
            # morning trading 07:00-09:00, main 09:00-19:00, evening
            # 19:00-23:50. Use actual trade periods, not the auction.
            start, end = time(7, 0), time(23, 50)
        else:
            # A weekend date without an explicit MOEX weekend/transfer flag
            # is not assumed to be tradable.
            return False
        return start <= current < end


def is_moex_session_timestamp(timestamp: str | datetime, instrument: str,
                              calendar: MoexTradingCalendar) -> bool:
    return calendar.is_open_at(timestamp, market_for_instrument(instrument))
