"""Exploratory contrarian paper signals, never connected to order routing."""

from .study import (
    load,
    report,
    datetime,
    timezone,
    H,
    MSK,
    LOTS,
    change,
    median,
    picks,
    timedelta,
)
from collections import Counter


def extra(data, news, t):
    out = {}
    base = picks(data, news, t)
    if "volume" in base:
        out["fade"] = base["volume"]
    if "pulse" in base:
        out["fade_all"] = base["pulse"]
    for s in ["SBERF", "GAZPF"]:
        a = data.get(s, {})
        r = change(a, t)
        if r is None:
            continue
        hist = [a[u][1] for u in sorted(a) if u < t and u.hour == t.hour][-10:]
        if len(hist) < 5:
            continue
        if r > 0.004 and a[t][1] > median(hist):
            out["short_" + s] = s
        if r < -0.004 and a[t][1] > median(hist):
            out["long_" + s] = s
        idx = change(data.get("IMOEXF", {}), t)
        if idx is not None and idx > 0.002 and r < 0:
            out["lag_" + s] = s
    for s in LOTS:
        a = data.get(s, {})
        r = change(a, t)
        if r is None or a[t][0] * a[t][1] < 12500000:
            continue
        if any(
            s == ticker and t - timedelta(hours=18) <= stamp <= t
            for ticker, stamp in news
        ):
            out.setdefault("headline_up" if r > 0 else "headline_down", s)
    return out


def sample(data, news):
    modes = ["fade", "fade_all", "headline_up", "headline_down"] + [
        m + s for s in ("SBERF", "GAZPF") for m in ("short_", "long_", "lag_")
    ]
    logs = {m: [] for m in modes}
    until = {}
    times = sorted({t for a in data.values() for t in a if 11 <= t.hour <= 14})
    for t in times:
        for m, s in extra(data, news, t).items():
            if m in until and until[m] > t:
                continue
            until[m] = t + 3 * H
            a = data[s]
            if any(t + i * H not in a for i in (1, 2, 3)):
                continue
            qty = 100 if s not in LOTS else int(12500 / (a[t][0] * LOTS[s])) * LOTS[s]
            x, y = [qty * a[t + i * H][0] for i in (1, 3)]
            if not qty or x > (40000 if s not in LOTS else 15000):
                continue
            short = m.startswith(("fade", "short_"))
            logs[m].append((t, s, y, x) if short else (t, s, x, y))
    return logs


if __name__ == "__main__":
    now = datetime.now(timezone.utc).replace(microsecond=0)
    data, news = load(now)
    for m, rows in sample(data, news).items():
        cost = 5 if m.endswith("F") else 12 if m.startswith("fade") else 10
        print(
            "RESULT",
            m,
            report(rows, cost),
            report(rows, 2 * cost),
            report([r for r in rows if r[0] >= now - timedelta(days=7)], cost),
            dict(Counter(r[1] for r in rows)),
        )
    t = now.astimezone(MSK).replace(minute=0, second=0, microsecond=0) - H
    print(
        "paper",
        (
            extra(data, news, t)
            if 11 <= t.hour <= 14 and t.weekday() < 5
            else "outside window"
        ),
    )
