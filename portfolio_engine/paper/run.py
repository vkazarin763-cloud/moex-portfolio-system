"""Operational entry points. No order transport or external notifications."""
import argparse
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal
import json
from pathlib import Path

from .book import cycle, initial
from .market import fresh, eligible
from .store import request
from .strategy import require


def research():
    from ..fundamentals.current_market_cycle import disclosures, load, attempt, primary_refresh_registry
    baseline,_ = load("portfolio_engine/data/research_baseline_2026_12_19.json")
    return dict(at=datetime.now(timezone.utc).isoformat(), reports=primary_refresh_registry.build(),
                discovery=attempt(lambda: disclosures(baseline)))


def execute(mode):
    now = datetime.now(timezone.utc)
    if mode == "research":
        Path("research.json").write_text(json.dumps(research(),allow_nan=False))
        return
    if mode == "save-research":
        revision, previous = request("research")
        data = json.loads(Path("research.json").read_text())
        require(fresh(data["at"], now, 1800), "old research")
        data["changed"] = [t for t,r in data["reports"]["rows"].items()
                           if r != previous.get("reports",{}).get("rows",{}).get(t)]
        request("research", revision, data)
        print("PAPER research", data["reports"]["recalculated_count"], data["discovery"]["status"])
        return
    if mode == "news":
        from .news import refresh
        revision, old = request("news")
        data = refresh(old)
        request("news", revision, data)
        print("PAPER news", data["events"], len(data["watch"]), len(data["reviews"]),data["unavailable"])
        return
    market = json.loads(Path("observation.json").read_text())
    require(fresh(market["observed"], now, 120), "expired observation")
    rev, book = request("book")
    _, verified = request("verified")
    _, news = request("news")
    _, report = request("research")
    monitor_rev,_ = request("monitor")
    usable = any(eligible(q,now) for q in market["quotes"].values())
    active = mode == "rebalance" and usable and fresh(report.get("at"),now,8*86400)
    if active:
        require(report["reports"]["recalculated_count"] > 0, "source_gap")
    result, decisions = cycle(book if rev else initial(Decimal("1000000")), market,
                              verified, news, now, active)
    summary = dict(at=now.isoformat(), mode=mode, quotes=len(market["quotes"]), usable=usable,
                   rebalance_enabled=active, reasons=dict(Counter(d["reason"] for d in decisions.values())),
                   errors=market["errors"], holdings=len(result["positions"]), book_revision=rev)
    if usable:
        result["decisions"] = decisions
        request("book",rev,result)
        summary.update(book_revision=rev+1, benchmarks=result["benchmarks"], equity=result["equity"])
    request("monitor",monitor_rev,summary)
    print("PAPER monitor", summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode",choices=("research","save-research","news","monitor","rebalance"))
    execute(parser.parse_args().mode)
