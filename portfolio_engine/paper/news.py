"""Private, bounded review. AI can never clear the event veto."""
import json
import os
import re
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path

from ..data.finam_current_news import mentions, topics
from ..data.finam_news_review import call
from ..execution.finam_readonly import FinamAPIError, FinamReadOnlyClient
from .news_window import Coverage, collect
from .market import checkpoint


def review(packet, disabled):
    for provider in ("groq", "gigachat"):
        if provider in disabled:
            continue
        try:
            # Single-threaded runner. Restore standard trust before database calls.
            original = os.environ.get("REQUESTS_CA_BUNDLE")
            try:
                if provider == "gigachat" and os.getenv("PAPER_GIGA_CA"):
                    os.environ["REQUESTS_CA_BUNDLE"] = os.environ["PAPER_GIGA_CA"]
                rows, model = call([packet], provider)
            finally:
                if original is None:
                    os.environ.pop("REQUESTS_CA_BUNDLE", None)
                else:
                    os.environ["REQUESTS_CA_BUNDLE"] = original
            return dict(provider=provider, model=model, **{k:rows[0][k] for k in
                        ("impact","importance","horizon","evidence_id")})
        except Exception as exc:
            if str(exc) == "Provider moderation":
                return {"deferred":True}
            status = re.fullmatch(r"(?:OAuth|Chat) HTTP [0-9]{3}", str(exc))
            print("PAPER provider unavailable", provider, status.group() if status else type(exc).__name__)
            disabled.add(provider)
    return None


def refresh(previous):
    client = FinamReadOnlyClient.from_env()
    now = datetime.now(timezone.utc)
    start = now-timedelta(days=3)
    blocked = json.loads((Path(__file__).parents[1]/"data/news_moderation_exclusions.json").read_text())
    excluded = {(x["source"],x["news_id"]) for x in blocked["results"]}
    universe = {i["secid"] for i in checkpoint()["identity"]["instruments"]}
    cache, watch, disabled = {}, set(), set()
    budget = 1
    try:
        client.authenticate()
        coverage = collect(client, start, now)
    except FinamAPIError:
        coverage = Coverage((), False, 0, 0, 6, "auth_error")
    events = coverage.events
    if not coverage.complete:
        # Never clear an event veto or spend AI budget on incomplete coverage.
        watch.update(previous.get("watch", []))
        cache.update(previous.get("reviews", {}))
        budget = 0
    for event in events:
        if event.deleted or not event.published_at or not start <= event.published_at <= now:
            continue
        linked = set(mentions(event.title)) | {s[:-5] for s in event.symbols if s.endswith("@MISX")}
        linked &= universe
        if not linked:
            continue
        watch.update(linked)
        if (event.source,event.news_id) in excluded or not topics(event.title):
            continue
        raw = (event.title+"\n"+event.text)[:2400]
        key = sha256(f"{event.source}/{event.news_id}/{event.version}/{raw}".encode()).hexdigest()
        result = previous.get("reviews",{}).get(key)
        if not result and budget and event.source in ("finam","events","depositary"):
            budget -= 1
            result = review(dict(id=key[:12],tickers=sorted(linked),
                            fragments={str(k):raw[k:k+180] for k in range(0,len(raw),180)}), disabled)
        if result:
            cache[key] = dict(result, tickers=sorted(linked))
    if not coverage.complete:
        print("::warning::PAPER news coverage incomplete; rebalance remains blocked", coverage.reason)
    return dict(at=now.isoformat(),complete=coverage.complete,watch=sorted(watch),reviews=cache,
                unavailable=sorted(disabled),events=len(events),
                coverage=dict(start=start.isoformat(), end=now.isoformat(), pages=coverage.pages,
                              windows=coverage.windows, total_windows=coverage.total_windows,
                              reason=coverage.reason))
