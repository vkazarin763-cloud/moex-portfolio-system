"""Private, bounded review. AI can never clear the event veto."""
import json
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path

from ..data.finam_current_news import mentions, topics
from ..data.finam_news_review import call
from ..execution.finam_readonly import FinamReadOnlyClient
from .market import checkpoint


def review(packet, disabled):
    for provider in ("groq", "gigachat"):
        if provider in disabled:
            continue
        try:
            rows, model = call([packet], provider)
            return dict(provider=provider, model=model, **{k:rows[0][k] for k in
                        ("impact","importance","horizon","evidence_id")})
        except Exception as exc:
            if str(exc) == "Provider moderation":
                return {"deferred":True}
            disabled.add(provider)
    return None


def refresh(previous):
    client = FinamReadOnlyClient.from_env()
    client.authenticate()
    now = datetime.now(timezone.utc)
    start = now-timedelta(days=3)
    blocked = json.loads((Path(__file__).parents[1]/"data/news_moderation_exclusions.json").read_text())
    excluded = {(x["source"],x["news_id"]) for x in blocked["results"]}
    universe = {i["secid"] for i in checkpoint()["identity"]["instruments"]}
    cache, watch, disabled = {}, set(), set()
    budget = 2
    events = client.get_all_news_history(start,now,max_pages=15,page_size=100)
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
    return dict(at=now.isoformat(),complete=True,watch=sorted(watch),reviews=cache,
                unavailable=sorted(disabled),events=len(events))
