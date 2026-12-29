"""Run with python3 -I -S -B from a clean pinned checkout. No persistence."""
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if __name__ == "__main__":
    sys.path.append(str(HERE.parent))

from portfolio_lab import finam_source as source

# 838cda36 public_research_checkpoint_2026_12_20.json, audit.reference().
IDENTITY = {"SBER":"RU0009029540", "GAZP":"RU0007661625"}
STATUS = frozenset("""
secret_absent closed_or_outside_window quota session no_session route parameters
budget rate_limit http_error network schema schedule clock news_conflict news_incomplete
identity decimal units stale_or_future diagnostic_only
""".split())


def probe():
    day = source.now().astimezone(source.MSK).date().isoformat()
    entry = json.loads((HERE/"finam-calendar.json").read_bytes()).get(day)
    if not entry:
        return dict(status="outside_calendar",calls=0)
    if day!="2026-12-28" or entry["verification"]!="existing_december_observation":
        return dict(status="calendar_unverified",calls=0)
    calendar = dict(source=entry["sources"][0],days={day:entry["window"]})
    data = source.observe(calendar,IDENTITY,{"quotes":{}},{},source.news_window)
    status = data["status"]
    news = data["news"]
    ages = {}
    for k in source.PILOT:
        if k in data["quotes"]:
            clock = source.parse_time(data["clock"])
            ages[k] = [int((clock-source.parse_time(data["quotes"][k][field])).total_seconds())
                       for field in ("at","bid_time","ask_time")]
    return dict(status=status if status in STATUS else "blocked",calls=int(data["calls"]),
                quota_reason=data["quota_reason"] if data.get("quota_reason") in source.QUOTA_REASONS else "unknown",
                quota_missing_reset=int(data.get("quota_missing_reset",0)),
                quota_ok=data.get("quota_ok") is True,schedules=int(data.get("schedule_count",0)),
                identities_and_quotes_checked=len(ages),quote_bid_ask_age_s=ages,
                depth_unit="unknown",market_open_verified=False,news_complete=news["complete"] is True,
                news_count=len(news.get("events",[])),execution=False)


def main():
    os.environ.pop("SSLKEYLOGFILE",None)
    try:
        output = json.dumps(probe(),sort_keys=True,allow_nan=False)
    except Exception:
        output = '{"status":"internal_error"}'
    finally:
        os.environ.pop("FINAM_API_SECRET",None)
    print(output)
    return 1 if "internal_error" in output else 0


if __name__ == "__main__":
    sys.exit(main())
