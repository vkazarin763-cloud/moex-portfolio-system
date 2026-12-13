from __future__ import annotations

import json
from pathlib import Path

from signal_hub.finam_marketdata import FinamMarketData
from .discovery import scan_history
from .graph import build_graph


OUTPUT = Path("langgraph_market_discovery.json")


def run() -> dict:
    client = FinamMarketData()
    result = build_graph(client_factory=lambda: client).invoke({})
    history = scan_history(client, result.get("instruments", []), budget_seconds=900)
    report = {
        "scanner": "langgraph_independent_market_scanner",
        "mode": history["mode"],
        "universe": {
            "status": result.get("status", "ERROR"),
            "counts": result.get("counts", {}),
        },
        "history_discovery": history,
        "real_orders_enabled": False,
    }
    OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "scanner": report["scanner"],
        "mode": report["mode"],
        "universe_counts": report["universe"]["counts"],
        "scan_status": history["status"],
        "instruments_scanned": history["instruments_scanned"],
        "fresh_history": history["history_valid_and_fresh"],
        "candidates": history["candidates_count"],
        "errors": history["errors_count"],
        "real_orders_enabled": False,
    }, ensure_ascii=False))
    return report


if __name__ == "__main__":
    run()
