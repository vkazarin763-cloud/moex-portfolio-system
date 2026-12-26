"""Explicit, pinned TQBR session windows. No weekday inference for market data."""
import hashlib
import json
from datetime import date, timedelta
from zoneinfo import ZoneInfo

MSK = ZoneInfo("Europe/Moscow")


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def windows(calendar, stamp):
    if not calendar.get("source") or not calendar.get("days"):
        raise ValueError("calendar provenance required")
    days = {}
    for key, pair in sorted(calendar["days"].items()):
        day = date.fromisoformat(key)
        if day.isoformat() != key or (days and day != last + timedelta(days=1)):
            raise ValueError("calendar must include closed dates")
        last = day
        if pair is None:
            days[key] = None
            continue
        start, end = map(stamp, pair)
        if start >= end or any(t.astimezone(MSK).date() != day for t in (start, end)):
            raise ValueError("invalid session bounds")
        days[key] = (start, end)
    return days


def transition(s, assets, now, state, parse):
    day = now.astimezone(MSK).date().isoformat()
    calendar = s.get("calendar")
    if calendar:
        days = windows(calendar, parse)
    elif s["mode"] == "synthetic":
        days = {day: (now, now)}
    else:
        days = {}
    old = state.get("session")
    event = dict(date=day, previous=old, changed=False, missed=[], status="unknown")
    if day not in days:
        return event, "calendar_unknown"
    window = days[day]
    if window is None:
        event["status"] = "closed"
        return event, "closed"
    start, end = window
    if calendar and not start <= now < end:
        event["status"] = "outside_window"
        return event, "outside_window"
    event.update(status="open", changed=day != old)
    if day != old:
        if old:
            event["missed"] = [k for k,v in days.items() if v and old < k < day]
            state["missed"] = state.get("missed", 0) + len(event["missed"])
        state["session"] = day
        state["observed_sessions"] = state.get("observed_sessions", 0) + 1
    if calendar:
        for asset in assets.values():
            q = asset.get("quote")
            if q and not start <= parse(q["at"]) <= now:
                return event, "quote_outside_session"
    return event, None
