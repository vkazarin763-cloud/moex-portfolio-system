"""Morning inventory shock and delayed news study."""

from datetime import datetime, timezone, timedelta
from .study import (
    load,
    LOTS,
    H,
    MSK,
    report,
    median,
    FinamReadOnlyClient,
    normalize_news_item,
)


def events(now):
    client = FinamReadOnlyClient.from_env()
    client.authenticate()
    news = set()
    counts = [0, 0, 0]
    for i in range(1, 8):
        end = now.astimezone(MSK).replace(
            hour=18, minute=0, second=0, microsecond=0
        ) - timedelta(days=i)
        if end.weekday() >= 5:
            continue
        page = client.get_news_history(end - 8 * H, end, page_size=100)
        counts[0] += len(page["items"])
        for item in page["items"]:
            n = normalize_news_item(item)
            if n.deleted or not n.published_at or not n.received_at:
                continue
            t = max(n.published_at, n.received_at).astimezone(MSK)
            if not end - 8 * H <= t < end:
                continue
            counts[1] += 1
            for symbol in n.symbols:
                s = symbol.split("@")[0]
                if s in LOTS:
                    news.add((s, t.replace(minute=0, second=0, microsecond=0)))
                    counts[2] += 1
    print("news_audit", counts)
    return news


def opening_signals(data, news, t):
    gaps = {}
    for s in LOTS:
        a = data.get(s, {})
        prev = max((u for u in a if u < t and u.hour == 17), default=None)
        if not prev or t - prev > 4 * timedelta(days=1) or t not in a:
            continue
        p, v = a[t]
        if p * v >= 12500000 and LOTS[s] * p <= 12500:
            gaps[s] = p / a[prev][0] - 1
    if len(gaps) < 8:
        return {}
    market = median(gaps.values())
    out = {}
    for m in ("gap_up", "gap_down", "reclaim", "reject", "tagged"):
        scores = {}
        for s, g in gaps.items():
            a = data[s]
            gap = g - market
            if m == "gap_up" and gap > 0.005:
                scores[s] = gap
            if m == "gap_down" and gap < -0.005:
                scores[s] = -gap
            if t + H not in a:
                continue
            rebound = a[t + H][0] / a[t][0] - 1
            if m == "reclaim" and gap < -0.005 and rebound > 0:
                scores[s] = -gap
            if m == "reject" and gap > 0.005 and rebound < 0:
                scores[s] = gap
            if m == "tagged" and ((s, t) in news or (s, t + H) in news):
                scores[s] = rebound
        if not scores:
            continue
        s = max(scores, key=scores.get)
        out[m] = s
    return out


def opening(data, news):
    logs = {m: [] for m in ("gap_up", "gap_down", "reclaim", "reject", "tagged")}
    for t in sorted({t for s in LOTS for t in data.get(s, {}) if t.hour == 10}):
        for m, s in opening_signals(data, news, t).items():
            a = data[s]
            signal = t if m.startswith("gap") else t + H
            if any(signal + i * H not in a for i in range(1, 6)):
                continue
            qty = int(12500 / (LOTS[s] * a[signal][0])) * LOTS[s]
            x, y = [qty * a[signal + i * H][0] for i in (1, 5)]
            if qty and x <= 15000:
                logs[m].append(
                    (signal, s, y, x) if m == "reject" else (signal, s, x, y)
                )
    logs["gap_short"] = [(t, s, y, x) for t, s, x, y in logs["gap_up"]]
    return logs


if __name__ == "__main__":
    now = datetime.now(timezone.utc).replace(microsecond=0)
    news = events(now)
    for end in (now, datetime(2026, 11, 22, 17, tzinfo=timezone.utc)):
        data, _ = load(end, include_news=False)
        for m, rows in opening(data, news).items():
            cost = 12 if m in ("reject", "gap_short") else 10
            print("RESULT", end.date(), m, report(rows, cost), report(rows, 2 * cost))
