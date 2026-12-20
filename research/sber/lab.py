"""Long-only daily research. No broker or order API."""

import csv
import hashlib
import io
import json
import math
import statistics
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import requests
from portfolio_engine.data.moex_iss import MOSCOW, MoexISSClient

ROOT = Path(__file__).parent
CACHE = ROOT / "cache"
SYMBOLS = ("SBER", "SBERP")
REV = "bff140ee0d626aec46fa85e2dfa9310d74c7c1db"
TODAY = datetime.now(MOSCOW).date()


def fetch(source, symbol):
    if source == "iss":
        bars = MoexISSClient().get_daily_candles(
            symbol,
            date_from="2024-01-01",
            date_till=str(TODAY - timedelta(days=1)),
            limit=100,
        )
        return {
            str(b.begin.astimezone(MOSCOW).date()): (float(b.close), float(b.volume))
            for b in bars
        }
    path = CACHE / f"{source}-{symbol}.csv"
    if not path.exists() or "refresh" in sys.argv:
        url = (
            f"https://raw.githubusercontent.com/WISEPLAT/shares_get_history_class/{REV}/csv_export_rus/D1/{symbol}_D1.csv"
            if source == "wise"
            else f"https://api.okama.io/api/ts/close/{symbol}.MOEX?period=D"
        )
        response = requests.get(url, timeout=60)
        response.raise_for_status()
        path.write_bytes(response.content)
    rows = csv.reader(io.StringIO(path.read_text()))
    header = next(rows)
    if header != (
        ["datetime", "open", "high", "low", "close", "volume"]
        if source == "wise"
        else ["date", symbol + ".MOEX"]
    ):
        raise ValueError(header)
    result = {}
    for row in rows:
        day = row[0]
        if day < "2010-01-01" or date.fromisoformat(day) >= TODAY:
            continue
        if "2022-02-26" <= day < "2022-03-24":
            continue
        if day in result:
            raise ValueError(day)
        result[day] = (
            (float(row[4]), float(row[5]))
            if source == "wise"
            else (float(row[1]), None)
        )
    return result


def dataset(source):
    a, b = [fetch(source, s) for s in SYMBOLS]
    days = sorted(a.keys() & b.keys())
    if len(days) < 253 or days[-1] != max(a) or days[-1] != max(b):
        raise ValueError("Incomplete history")
    rows = [(day, *a[day], *b[day]) for day in days]
    for day, p, v, q, w in rows:
        if not all(math.isfinite(x) and x > 0 for x in (p, q, v, w) if x is not None):
            raise ValueError(day)
    return rows


def signal(rows, i, mode, held=False):
    if mode == "breakout":
        prices = [r[1] for r in rows[i - 126 : i]]
        return rows[i][1] > (min(prices[-63:]) if held else max(prices))
    if mode == "hold":
        return True
    if rows[i][1] <= rows[i - 252][1]:
        return False
    if mode == "trend":
        return True
    ratios = [p / q for _, p, _, q, _ in rows[i - 59 : i + 1]]
    return ratios[-1] < statistics.median(ratios) * 0.98


def run(rows, start, end, mode, bp=10, deposit=50000):
    cash = peak = deposit
    units = trades = exposed = 0
    dd = fees = 0
    paused = False
    ledger = []
    cost = bp / 10000
    for i in range(253, len(rows)):
        day, price, volume, _, _ = rows[i]
        if not start <= day < end:
            continue
        previous = rows[i - 1]
        buy = not paused and signal(rows, i - 1, mode, bool(units))
        delta = 0
        if not buy:
            delta = -units
        elif not units:
            budget = min(
                cash * 0.25,
                previous[1] * previous[2] * 0.001 if previous[2] else cash * 0.25,
            )
            delta = 10 * int(budget / (10 * previous[1] * (1 + cost)))
            if delta * price * (1 + cost) > cash * 0.30:
                delta = 0
        if delta:
            fee = abs(delta) * price * cost
            cash -= delta * price + fee
            fees += fee
            units += delta
            trades += 1
        equity = cash + units * price
        peak = max(peak, equity)
        dd = max(dd, 1 - equity / peak)
        paused |= dd >= 0.12 and mode != "hold"
        exposed += bool(units)
        ledger.append(
            [day, delta, price, units, round(cash, 2), round(equity, 2), paused]
        )
    if not ledger:
        raise ValueError("No evaluation sessions")
    return (
        dict(
            first=ledger[0][0],
            last=ledger[-1][0],
            sessions=len(ledger),
            fills=trades,
            net_pct=round(100 * (equity / deposit - 1), 3),
            max_dd_pct=round(dd * 100, 3),
            costs=round(fees, 2),
            exposure_pct=round(100 * exposed / len(ledger), 1),
            halted=paused,
            shares=units,
        ),
        ledger,
    )


def paper(rows, path):
    last = date.fromisoformat(rows[-1][0])
    if not 1 <= (TODAY - last).days <= 4:
        raise ValueError("Stale or unfinished session")
    old = json.loads(path.read_text()) if path.exists() else None
    data = [list(r) for r in rows]
    if old and data[: len(old["history"])] != old["history"]:
        raise ValueError("Historical revision; review before continuing")
    start = old["start"] if old else str(last)
    # First observation produces a signal only. Never backfill pre-launch trades.
    live = [r for r in rows if r[0] > start]
    ledger = run(rows, live[0][0], "9999", "breakout")[1] if live else []
    wants = signal(
        rows, len(rows) - 1, "breakout", bool(ledger and ledger[-1][3])
    ) and not (ledger and ledger[-1][-1])
    state = dict(start=start, history=data, ledger=ledger, target=bool(wants))
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state))
    tmp.replace(path)
    print(last, "target_long", bool(wants), "latest", ledger[-1:])


if __name__ == "__main__":
    CACHE.mkdir(exist_ok=True)
    if sys.argv[1:2] == ["paper"]:
        source = sys.argv[2]
        if source not in ("iss", "okama"):
            raise ValueError(source)
        if source == "okama" and "refresh" not in sys.argv:
            raise ValueError("Use paper okama refresh")
        paper(dataset(source), CACHE / f"breakout-{source}.json")
    else:
        for source in ("wise", "okama"):
            rows = dataset(source)
            print(source, hashlib.sha256(json.dumps(rows).encode()).hexdigest())
            for start, end in [("2012", "2019"), ("2019", "2024"), ("2024", "2027")][
                : 2 + (source == "okama")
            ]:
                for mode in ("hold", "trend", "discount", "breakout"):
                    for bp in (10, 30):
                        stats, ledger = run(rows, start, end, mode, bp)
                        print(mode, bp, json.dumps(stats))
                        with (CACHE / f"{source}-{start}-{mode}-{bp}.csv").open(
                            "w"
                        ) as f:
                            csv.writer(f).writerows(ledger)
