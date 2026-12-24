"""Bounded, paginated Finam news coverage for the strict paper portfolio."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from time import monotonic

from ..data.finam_news import FinamNewsError, FinamNewsEvent, normalize_news_page
from ..execution.finam_readonly import FinamAPIError


@dataclass(frozen=True)
class Coverage:
    events: tuple[FinamNewsEvent, ...]
    complete: bool
    pages: int
    windows: int
    total_windows: int
    reason: str | None = None


def collect(client, start, end, *, max_pages=60, max_seconds=180, window_hours=12):
    """Cover the entire original interval or explicitly fail closed.

    Each window starts with its own cursor; overlap one second to protect
    boundaries. Latest source/id versions including deletions win across pages.
    Newest windows first, strict global page and time budget, no partial
    result is ever labelled complete.
    """
    if start.tzinfo is None or end.tzinfo is None or start >= end:
        raise ValueError("invalid news interval")
    if not 1 <= max_pages <= 100 or not 1 <= max_seconds <= 300 or not 1 <= window_hours <= 24:
        raise ValueError("invalid coverage budget")
    start, end = start.astimezone(timezone.utc), end.astimezone(timezone.utc)
    intervals = []
    right = end
    while right > start:
        left = max(start, right-timedelta(hours=window_hours))
        query_left = max(start, left-timedelta(seconds=1))
        intervals.append((query_left, right))
        right = left
        if len(intervals) > 168:
            raise ValueError("too many windows")
    deadline = monotonic() + max_seconds
    latest = {}
    pages = windows = 0

    def result(complete, reason=None):
        ordered = tuple(sorted(latest.values(),
            key=lambda e: (e.published_at or datetime.min.replace(tzinfo=timezone.utc), -e.news_id),
            reverse=True))
        return Coverage(ordered, complete, pages, windows, len(intervals), reason)

    for left, right in intervals:
        cursor = ""
        seen = set()
        while True:
            if pages >= max_pages:
                return result(False, "page_budget")
            if monotonic() >= deadline:
                return result(False, "time_budget")
            pages += 1
            try:
                payload = client.get_news_history(left, right, page_size=100, cursor=cursor)
                events, next_cursor = normalize_news_page(payload)
            except (FinamAPIError, FinamNewsError):
                return result(False, "provider_or_data_error")
            for event in events:
                key = event.source, event.news_id
                if key not in latest or event.version > latest[key].version:
                    latest[key] = event
            if not next_cursor:
                windows += 1
                break
            if next_cursor == cursor or next_cursor in seen:
                return result(False, "repeated_cursor")
            seen.add(next_cursor)
            cursor = next_cursor
    return result(True)
