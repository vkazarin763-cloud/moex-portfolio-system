"""Synthetic-only reproducible CLI demonstration."""
import json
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


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as d:
        reports = [run(json.dumps(fixture(i)).encode(), Path(d)/"synthetic.db") for i in range(3)]
        print(json.dumps(reports, indent=2))
