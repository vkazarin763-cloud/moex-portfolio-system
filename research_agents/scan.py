from __future__ import annotations

import json
from pathlib import Path

from .graph import build_graph


OUTPUT = Path("langgraph_market_universe.json")


def run() -> dict:
    result = build_graph().invoke({})
    report = {
        "scanner": "langgraph_independent_market_scanner",
        "mode": "read_only_universe_probe",
        "status": result.get("status", "ERROR"),
        "created_at": result.get("created_at"),
        "counts": result.get("counts", {}),
        "instruments": result.get("instruments", []),
        "capabilities_used": {
            "finam_active_instrument_directory": True,
            "quotes": False,
            "historical_candles": False,
            "ai_agents": False,
            "telegram": False,
            "virtual_trades": False,
            "real_orders_enabled": False,
        },
    }
    OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "scanner": report["scanner"],
        "mode": report["mode"],
        "status": report["status"],
        "counts": report["counts"],
        "real_orders_enabled": False,
    }, ensure_ascii=False))
    return report


if __name__ == "__main__":
    run()
