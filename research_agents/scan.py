from __future__ import annotations

import json
import os
from pathlib import Path

from signal_hub.finam_marketdata import FinamMarketData
from .discovery import scan_history
from .agent_review import review_candidates
from .graph import build_graph
from .storage import connect_database, load_scan_offset, persist_scan_result, rotate_universe
from .adaptive_shadow_ledger import run_adaptive_shadow_experiment


OUTPUT = Path("langgraph_market_discovery.json")


def run() -> dict:
    client = FinamMarketData()
    universe = build_graph(client_factory=lambda: client).invoke({})
    instruments = universe.get("instruments", [])
    with connect_database() as connection:
        start_offset = load_scan_offset(connection, instruments)
        scan_instruments = rotate_universe(instruments, start_offset)
        history = scan_history(client, scan_instruments, budget_seconds=390)
        agent_review = review_candidates(history)
        candidates_by_symbol = {item.get("symbol"): item for item in history.get("candidates", [])}
        for observation in history.get("filter_observations", []):
            reviewed = candidates_by_symbol.get(observation.get("symbol"))
            if reviewed:
                decision = reviewed.get("agent_review") or {}
                observation["agent_review_status"] = decision.get("status")
                observation["agent_review_reasons"] = decision.get("reasons", [])[:5]
        history["filter_stage_counts"]["ai_reviewed"] = agent_review.get("reviewed", 0)
        history["filter_stage_counts"]["ai_approved"] = agent_review.get("approved", 0)
        history["filter_stage_counts"]["ai_rejected"] = agent_review.get("rejected", 0)
        history["filter_stage_counts"]["ai_blocked_before_review"] = agent_review.get("blocked_before_ai", 0)
        history["filter_stage_counts"]["ai_deferred"] = agent_review.get("deferred", 0)
        report = {
            "scanner": "langgraph_independent_market_scanner",
            "mode": history["mode"],
            "universe": {
                "status": universe.get("status", "ERROR"),
                "counts": universe.get("counts", {}),
                "metadata_diagnostics": universe.get("metadata_diagnostics", {}),
            },
            "history_discovery": history,
            "agent_review": agent_review,
            "real_orders_enabled": False,
        }
        run_id = int(os.environ["GITHUB_RUN_ID"])
        report["persistence"] = {
            "provider": "supabase_postgres",
            "status": "saved",
            "run_id": run_id,
            "rotation_start_offset": start_offset,
            "next_offset": (start_offset + history["instruments_scanned"]) % max(1, len(instruments)),
        }
        try:
            report["adaptive_shadow_experiment"] = run_adaptive_shadow_experiment(report, client)
        except Exception as exc:
            report["adaptive_shadow_experiment"] = {
                "status": "error",
                "error": f"{type(exc).__name__}: {str(exc)[:180]}",
                "real_orders_enabled": False,
            }
        persist_scan_result(
            connection, run_id, report, start_offset, len(instruments), instruments
        )
        report["persistence"] = {
            "provider": "supabase_postgres",
            "status": "saved",
            "run_id": run_id,
            "rotation_start_offset": start_offset,
            "next_offset": (start_offset + history["instruments_scanned"]) % max(1, len(instruments)),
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
        "agent_review": agent_review,
        "adaptive_shadow_experiment": report.get("adaptive_shadow_experiment"),
        "supabase_persisted": True,
        "real_orders_enabled": False,
    }, ensure_ascii=False))
    return report


if __name__ == "__main__":
    run()
