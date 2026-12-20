"""Finite read-only Finam sample. Only derived statistics leave the runner."""

from datetime import datetime, timedelta, timezone
from statistics import median
import math, requests
from portfolio_engine.execution.finam_readonly import FinamReadOnlyClient
from portfolio_engine.data.finam_news import normalize_news_item

MSK = timezone(timedelta(hours=3))
H = timedelta(hours=1)
LOTS = dict(
    SBER=10,
    GAZP=10,
    LKOH=1,
    ROSN=1,
    TATN=1,
    NVTK=1,
    GMKN=10,
    CHMF=1,
    ALRS=10,
    MOEX=10,
    YDEX=1,
    VTBR=1,
)
FUT = ["SBERF", "GAZPF", "SRH7", "GZH7", "IMOEXF", "CNYRUBF", "BRF7"]
MODES = "control pulse volume washout rotation adaptive oil fx news basis".split()


def number(x):
    v = float(x["value"] if isinstance(x, dict) else x)
    if not math.isfinite(v) or v <= 0:
        raise ValueError
    return v


def bars(raw, now):
    out = {}
    for b in raw:
        t = datetime.fromisoformat(b["timestamp"].replace("Z", "+00:00")).astimezone(
            MSK
        )
        if t + H > now or t.weekday() > 4 or not 10 <= t.hour <= 17:
            continue
        if t in out:
            raise ValueError
        if not b.get("volume") or str(b["volume"]) == "0":
            continue
        out[t] = (number(b["close"]), number(b["volume"]))
    return out


def load(now, include_news=True, *, received=None, symbols=None):
    c = FinamReadOnlyClient.from_env()
    token = c.authenticate().access_token
    headers = {"Authorization": "Bearer " + token}
    base = "https://api.finam.ru/v1/"
    quotas = requests.get(base + "usage", headers=headers, timeout=10).json()["quotas"]
    if not any(
        q["name"] == "MarketDataService.bars" and int(q["remaining"]) >= 40
        for q in quotas
    ):
        raise RuntimeError("quota")
    data = {}
    for s in symbols or list(LOTS) + FUT:
        code = s + ("@MISX" if s in LOTS else "@RTSX")
        r = requests.get(
            base + "instruments/" + code + "/bars",
            headers=headers,
            timeout=10,
            params={
                "timeframe": "TIME_FRAME_H1",
                "interval.start_time": (now - timedelta(days=28)).isoformat(),
                "interval.end_time": now.isoformat(),
            },
        )
        if received is not None:
            received[s] = datetime.now(MSK).isoformat()
        if r.status_code == 429:
            raise RuntimeError("quota")
        try:
            data[s] = bars(r.json()["bars"], now)
        except (ValueError, TypeError, KeyError):
            print("unavailable", s, r.status_code)
    news = set()
    if not include_news:
        print("coverage", {s: len(a) for s, a in data.items()})
        return data, news
    for s in LOTS:
        try:
            page = c.get_news_history(
                now - timedelta(days=27), now, symbols=(s + "@MISX",), page_size=100
            )
            for item in page["items"]:
                n = normalize_news_item(item)
                if n.deleted or not n.published_at or not n.received_at:
                    continue
                t = max(n.published_at, n.received_at).astimezone(MSK)
                news.add((s, t.replace(minute=0, second=0, microsecond=0)))
        except Exception as e:
            print("news unavailable", type(e).__name__)
            break
    print("coverage", {s: len(a) for s, a in data.items()}, "news_hours", len(news))
    return data, news


def change(a, t):
    if t in a and t - H in a:
        return a[t][0] / a[t - H][0] - 1


def picks(data, news, t):
    candidates = {m: [] for m in MODES}
    ret = {s: change(a, t) for s, a in data.items()}
    active = [s for s in LOTS if ret.get(s) is not None]
    if len(active) < 8:
        return {}
    market = median(ret[s] for s in active)
    for s in active:
        a = data[s]
        p, v = a[t]
        hist = [a[u][1] for u in sorted(a) if u < t and u.hour == t.hour][-10:]
        if len(hist) < 5 or v * p < 12_500_000 or p * LOTS[s] > 12500:
            continue
        rv = v / median(hist)
        excess = ret[s] - market

        def add(m, score):
            candidates[m].append((score, s))

        add("control", v * p)
        if excess > 0.004:
            add("pulse", excess)
            if rv >= 2:
                add("volume", excess)
            if market > 0:
                add("adaptive", excess)
        if excess < -0.004:
            add("rotation", -excess)
            if rv >= 2:
                add("washout", -excess)
            if market <= 0:
                add("adaptive", -excess)
        if (s, t) in news and ret[s] > 0:
            add("news", ret[s])
        if s in ("LKOH", "TATN", "ROSN", "NVTK"):
            for m, f in [("oil", "BRF7"), ("fx", "CNYRUBF")]:
                if (ret.get(f) or 0) > 0.002:
                    add(m, ret[f] - ret[s])
        f = s + "F"
        if ret.get(f) is not None and ret[f] - ret[s] > 0.002:
            add("basis", ret[f] - ret[s])
    return {m: max(v)[1] for m, v in candidates.items() if v}


def replay(data, news):
    end = {}
    logs = {m: [] for m in MODES}
    times = sorted({t for s in LOTS for t in data.get(s, {}) if 11 <= t.hour <= 14})
    for t in times:
        for m, s in picks(data, news, t).items():
            if m in end and t < end[m]:
                continue
            end[m] = t + 3 * H
            a = data[s]
            if any(t + i * H not in a for i in (1, 2, 3)):
                continue
            entry = a[t + H][0]
            qty = int(12500 / (a[t][0] * LOTS[s])) * LOTS[s]
            if qty * entry > 15000:
                continue
            logs[m].append((t, s, qty * entry, qty * a[t + 3 * H][0]))
    return logs, times


def report(rows, cost):
    net = [b - a - (b + a) * cost / 10000 for _, _, a, b in rows]
    peak = equity = 50000
    dd = 0
    for x in net:
        equity += x
        peak = max(peak, equity)
        dd = max(dd, 1 - equity / peak)
    return [
        len(net),
        sum(x > 0 for x in net),
        round(sum(net), 2),
        round(dd * 100, 3),
        round(sum(net) - max(net, default=0), 2),
    ]


if __name__ == "__main__":
    now = datetime.now(timezone.utc).replace(microsecond=0)
    data, news = load(now)
    logs, times = replay(data, news)
    if not times:
        raise ValueError("no aligned bars")
    print("sample", times[0], times[-1])
    for m, rows in logs.items():
        print(
            "RESULT",
            m,
            report(rows, 10),
            report(rows, 20),
            report([r for r in rows if r[0] >= now - timedelta(days=7)], 10),
        )
    t = now.astimezone(MSK).replace(minute=0, second=0, microsecond=0) - H
    print(
        "paper",
        picks(data, news, t) if t in times else "outside window or missing bars",
    )
