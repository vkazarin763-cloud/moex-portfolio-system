"""Audit bid/ask crossing bounds on existing Finam research snapshots."""

import json, sys, zipfile
from collections import defaultdict


def audit(path):
    series = defaultdict(list)
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            if not name.endswith(("strict.jsonl", "confirmed.jsonl")):
                continue
            for line in z.read(name).splitlines():
                r = json.loads(line)
                series[r["status"], r["pair"]].append(r)
    for (status, pair), rows in sorted(series.items()):
        valid = []
        for r in sorted(rows, key=lambda x: x["observed_at_ms"]):
            t = r["observed_at_ms"]
            stamps = r["source_book_ms"]
            if (
                not all(0 <= t - u <= 1000 for u in stamps)
                or abs(stamps[0] - stamps[1]) > 500
            ):
                continue
            a, b, c, d = [
                float(r[k]) for k in ("left_bid", "left_ask", "right_bid", "right_ask")
            ]
            if 0 < a <= b and 0 < c <= d:
                valid.append((t, c - b, d - a, (a + b + c + d) / 4))
        edges = []
        for t, bid, ask, p in valid:
            for u, b2, a2, _ in valid:
                if 30000 <= u - t <= 90000:
                    edges.append(10000 * max(b2 - ask, bid - a2) / p)
                    break
        print(
            status,
            pair,
            len(rows),
            len(valid),
            len(edges),
            round(max(edges), 3) if edges else None,
        )


if __name__ == "__main__":
    for path in sys.argv[1:]:
        audit(path)
