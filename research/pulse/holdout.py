"""One untouched four-week check for the inverse opening rule."""

from .study import (
    load,
    report,
    datetime,
    timezone,
    FinamReadOnlyClient,
    normalize_news_item,
)
from .opening import opening
from collections import Counter

if __name__ == "__main__":
    data, _ = load(datetime(2026, 10, 25, 17, tzinfo=timezone.utc), include_news=False)
    rows = opening(data, set())["gap_short"]
    print("RESULT", "gap_short", report(rows, 12), report(rows, 24))
    c = FinamReadOnlyClient.from_env()
    c.authenticate()
    start = datetime(2026, 12, 18, 7, tzinfo=timezone.utc)
    end = start.replace(hour=15)
    page = c.get_news_history(start, end, page_size=100)
    counts = Counter()
    for item in page["items"]:
        n = normalize_news_item(item)
        counts["rows"] += 1
        counts["deleted"] += int(n.deleted)
        counts["tagged"] += bool(n.symbols)
        for key, t in [("pub", n.published_at), ("recv", n.received_at)]:
            counts[
                key
                + (
                    "_missing"
                    if not t
                    else "_inside" if start <= t < end else "_outside"
                )
            ] += 1
    print("audit", dict(counts))
