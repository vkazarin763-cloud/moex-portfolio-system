"""Synthetic-only reproducible CLI demonstration."""
import argparse
import json
from datetime import date, timedelta
import tempfile
from copy import deepcopy
from pathlib import Path

from .__main__ import run


def fixture(minute, names=("AAA", "BBB", "CCC")):
    base = json.loads(Path(__file__).with_name("synthetic.json").read_text())
    t = f"2025-01-15T10:{minute:02}:00+00:00"
    base["as_of"] = base["indices"]["at"] = base["quote"]["at"] = t
    asset = {k:base.pop(k) for k in ("assessment","evidence","quote","volatility_bps")}
    del base["symbol"], base["fee_bps"]
    base["tariff"] = dict(source="fixture", verified=True, at=t,
                          expires="2025-01-15T11:00:00Z", buy_bps=4, sell_bps=8)
    base["assets"] = {k: deepcopy(asset) for k in names}
    for i, a in enumerate(base["assets"].values()):
        a["assessment"]["score"] = 95-i
    base["assets"][names[0]]["quote"]["depth_lots"] = 2
    if minute:
        base["regime"] = "stress"
    return base


def forward(db):
    """Twenty session intervals with two snapshots per open date."""
    calendar = dict(source="synthetic weekday fixture", days={})
    for offset in range(31):
        day = date(2025, 1, 17) + timedelta(days=offset)
        k = day.isoformat()
        calendar["days"][k] = [k+"T09:00:00Z", k+"T16:00:00Z"] if day.weekday() < 5 else None
    opened = [d for d, v in calendar["days"].items() if v]
    for n, day in enumerate(opened):
        for minute in (0, 1):
            s = json.loads(json.dumps(fixture(minute)).replace("2025-01-15", day))
            s["calendar"] = calendar
            s["indices"]["IMOEX"] += n
            yield run(json.dumps(s).encode(), db)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--forward", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as d:
        db = Path(d)/"synthetic.db"
        if args.forward:
            reports = [r for r in forward(db) if r["session"]["changed"] and
                       r["session"]["elapsed_since_start"] in (0, 5, 20)]
        else:
            reports = [run(json.dumps(fixture(i)).encode(), db) for i in range(3)]
        print(json.dumps(reports, indent=2))
