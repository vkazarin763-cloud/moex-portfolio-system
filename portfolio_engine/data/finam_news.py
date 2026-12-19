"""Strict normalization for Finam GetNewsHistory payloads."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import math
from typing import Any


class FinamNewsError(ValueError):
    pass


@dataclass(frozen=True)
class FinamNewsEvent:
    news_id: int
    version: int
    source: str
    title: str
    text: str
    published_at: datetime | None
    received_at: datetime | None
    url: str
    language: str
    symbols: tuple[str, ...]
    deleted: bool
    source_version: int


def _timestamp(value: Any, field: str) -> datetime | None:
    if value is None:
        return None
    # Finam's REST JSON may expose protobuf Timestamp as RFC3339 text,
    # while some gateways return the {seconds, nanos} representation.
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            raise FinamNewsError(f"{field} contains an invalid RFC3339 timestamp") from None
        if parsed.tzinfo is None:
            raise FinamNewsError(f"{field} timestamp must include a timezone")
        return parsed.astimezone(timezone.utc)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if not math.isfinite(value):
            raise FinamNewsError(f"{field} contains an invalid epoch value")
        try:
            return datetime.fromtimestamp(value, timezone.utc)
        except (OverflowError, OSError, ValueError):
            raise FinamNewsError(f"{field} is outside supported datetime range") from None
    if not isinstance(value, dict):
        raise FinamNewsError(f"{field} must be an RFC3339 string or timestamp object")
    seconds, nanos = value.get("seconds"), value.get("nanos", 0)
    if seconds is None:
        raise FinamNewsError(f"{field}.seconds is required")
    try:
        seconds_i, nanos_i = int(seconds), int(nanos)
    except (TypeError, ValueError):
        raise FinamNewsError(f"{field} contains invalid epoch values") from None
    if not 0 <= nanos_i <= 999_999_999:
        raise FinamNewsError(f"{field}.nanos is outside the valid range")
    try:
        return datetime.fromtimestamp(seconds_i + nanos_i / 1_000_000_000, timezone.utc)
    except (OverflowError, OSError, ValueError):
        raise FinamNewsError(f"{field} is outside supported datetime range") from None


def normalize_news_item(raw: dict[str, Any]) -> FinamNewsEvent:
    if not isinstance(raw, dict):
        raise FinamNewsError("news item must be an object")
    try:
        news_id, version = int(raw["id"]), int(raw["version"])
    except (KeyError, TypeError, ValueError):
        raise FinamNewsError("news item requires numeric id and version") from None
    if news_id < 0 or version < 1:
        raise FinamNewsError("news id/version is invalid")
    symbols = raw.get("symbols", [])
    if not isinstance(symbols, list) or not all(isinstance(s, str) and s for s in symbols):
        raise FinamNewsError("news symbols must be a list of non-empty strings")
    deleted = raw.get("deleted", False)
    if not isinstance(deleted, bool):
        raise FinamNewsError("news deleted flag must be boolean")
    title, text = raw.get("title", ""), raw.get("text", "")
    if not isinstance(title, str) or not isinstance(text, str):
        raise FinamNewsError("news title and text must be strings")
    if deleted:
        title, text = "", ""
    return FinamNewsEvent(
        news_id=news_id, version=version,
        source=str(raw.get("source") or ""),
        title=title, text=text,
        published_at=_timestamp(raw.get("published_at"), "published_at"),
        received_at=_timestamp(raw.get("received_at"), "received_at"),
        url=str(raw.get("url") or ""),
        language=str(raw.get("language") or ""),
        symbols=tuple(dict.fromkeys(symbols)),
        deleted=deleted,
        source_version=int(raw.get("source_version") or 0),
    )


def normalize_news_page(payload: dict[str, Any]) -> tuple[tuple[FinamNewsEvent, ...], str]:
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        raise FinamNewsError("news history response must contain an items list")
    events = [normalize_news_item(item) for item in payload["items"]]
    # Keep the latest version per source/id, including deletions, so consumers
    # can invalidate an earlier assessment when an item is withdrawn.
    latest: dict[tuple[str, int], FinamNewsEvent] = {}
    for event in events:
        key = (event.source, event.news_id)
        if key not in latest or event.version > latest[key].version:
            latest[key] = event
    ordered = tuple(sorted(
        latest.values(),
        key=lambda e: (e.published_at or datetime.min.replace(tzinfo=timezone.utc), -e.news_id),
        reverse=True,
    ))
    cursor = payload.get("next_cursor", "")
    if not isinstance(cursor, str):
        raise FinamNewsError("next_cursor must be a string")
    return ordered, cursor
