from __future__ import annotations

import argparse
import json
import os
import sqlite3
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .core import review_candidate
from .groq import GroqReviewer
from .gigachat import GigaChatReviewer
from .providers import FallbackAIReviewer
from ..ledger import count_independent_sources


def _json_list(value: Any) -> list[Any]:
    try:
        parsed = json.loads(value or "[]")
        return parsed if isinstance(parsed, list) else []
    except (TypeError, ValueError):
        return []


def _gateway_send(url: str, secret: str, payload: dict[str, Any]) -> dict[str, Any]:
    request = urllib.request.Request(
        url.rstrip("/") + "/ingest/agent-signal",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-Signal-Ingest-Secret": secret},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            body = json.loads(response.read().decode("utf-8"))
            if response.status >= 300 or not body.get("ok"):
                raise RuntimeError(f"Gateway rejected delivery (HTTP {response.status})")
            return body
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Gateway HTTP {exc.code}") from exc


def _deduplicate_candidates(items: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """Keep the highest-ranked candidate per instrument and direction.

    Candidates must already be sorted best-first. Signals without an instrument
    are kept separately by signal_id rather than being collapsed together.
    """
    unique: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    duplicates = 0
    for item in items:
        instrument = str(item.get("instrument") or "").strip().upper()
        direction = str(item.get("direction") or "").strip().upper()
        if instrument and direction in {"LONG", "SHORT"}:
            key = (instrument, direction)
        else:
            key = ("signal_id", str(item.get("signal_id") or ""))
        if key in seen:
            duplicates += 1
            continue
        seen.add(key)
        unique.append(item)
    return unique, duplicates


def run(preview_path: Path, database_path: Path, output_path: Path) -> dict[str, Any]:
    preview = json.loads(preview_path.read_text(encoding="utf-8"))
    items = preview.get("items") or []
    candidates = [item for item in items
                  if item.get("decision") == "immediate" and int(item.get("score") or 0) >= 70]
    candidates.sort(key=lambda item: (int(item.get("score") or 0),
                                     str(item.get("published_at") or "")), reverse=True)
    shortlisted_total = len(candidates)
    candidates, duplicate_candidates_collapsed = _deduplicate_candidates(candidates)
    unique_candidates_total = len(candidates)
    try:
        review_limit = max(1, min(10, int(os.getenv("AGENT_MAX_REVIEWS_PER_RUN", "5"))))
    except ValueError:
        review_limit = 5
    candidates = candidates[:review_limit]
    result: dict[str, Any] = {
        "mode": "read_only_agent_review",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "shortlisted": shortlisted_total,
        "unique_candidates": unique_candidates_total,
        "duplicate_candidates_collapsed": duplicate_candidates_collapsed,
        "review_limit": review_limit,
        "deferred_for_token_budget": max(0, unique_candidates_total - len(candidates)),
        "reviewed": 0,
        "approved": 0, "rejected": 0, "delivered": 0,
        "provider_configured": bool(os.getenv("GROQ_API_KEY") or os.getenv("GIGACHAT_CREDENTIALS")),
        "ai_providers": {
            "groq": bool(os.getenv("GROQ_API_KEY")),
            "gigachat": bool(os.getenv("GIGACHAT_CREDENTIALS")),
        },
        "gateway_configured": (
            os.getenv("AGENT_DELIVERY_ENABLED", "").strip().lower() == "true"
            and bool(os.getenv("AGENT_GATEWAY_URL"))
            and bool(os.getenv("AGENT_GATEWAY_SECRET"))
        ),
        "items": [],
    }
    if not result["provider_configured"]:
        result["status"] = "skipped_no_ai_provider"
        output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({k: v for k, v in result.items() if k != "items"}, ensure_ascii=False))
        return result

    primary = GroqReviewer() if os.getenv("GROQ_API_KEY") else None
    fallback = GigaChatReviewer() if os.getenv("GIGACHAT_CREDENTIALS") else None
    reviewer = FallbackAIReviewer(primary=primary, fallback=fallback)
    db = sqlite3.connect(database_path)
    db.row_factory = sqlite3.Row
    db.execute("""CREATE TABLE IF NOT EXISTS agent_trade_plans (
        signal_id TEXT PRIMARY KEY, plan_json TEXT NOT NULL, created_at TEXT NOT NULL
    )""")
    try:
        for item in candidates:
            row = db.execute("SELECT * FROM signals WHERE signal_id=?",
                             (item.get("signal_id"),)).fetchone()
            if row is None:
                result["items"].append({"signal_id": item.get("signal_id"),
                                        "status": "rejected", "reason": "signal not found in ledger"})
                result["rejected"] += 1
                continue
            candidate = {
                "signal_id": row["signal_id"], "source": row["source"],
                "source_url": row["source_url"], "published_at": row["published_at"],
                "collected_at": row["collected_at"], "instrument": row["instrument"],
                "direction": row["direction"], "horizon": row["horizon"],
                "timeframe": row["timeframe"], "entry_text": row["entry_text"],
                "entry_price": (item.get("trade_plan") or {}).get("entry"),
                "stop_price": (item.get("trade_plan") or {}).get("stop"),
                "target_prices": (item.get("trade_plan") or {}).get("targets") or [],
                "trade_plan": item.get("trade_plan") or {"available": False, "reason": "plan missing from preview"},
                "raw_text": row["raw_text"], "completeness": row["completeness"],
                "parse_notes": _json_list(row["parse_notes"]),
                "technical_confirmation": item.get("technical_confirmation") or {},
                "independent_sources": count_independent_sources(db, row["signal_id"]),
                "filter_result": {"score": item.get("score"),
                                  "decision": item.get("decision")},
            }
            decision = review_candidate(candidate, reviewer)
            result["reviewed"] += 1
            if decision.status == "approved":
                result["approved"] += 1
                approved_plan = candidate.get("trade_plan") or {}
                if approved_plan.get("available"):
                    db.execute(
                        """INSERT OR IGNORE INTO agent_trade_plans(signal_id,plan_json,created_at)
                           VALUES(?,?,?)""",
                        (row["signal_id"], json.dumps(approved_plan, ensure_ascii=False),
                         datetime.now(timezone.utc).isoformat()),
                    )
                    db.commit()
            else:
                result["rejected"] += 1
            item_result: dict[str, Any] = {
                "signal_id": row["signal_id"], "status": decision.status,
                "instrument": row["instrument"], "direction": row["direction"],
                "score": decision.score, "consensus": decision.consensus,
                "reasons": list(decision.reasons),
                "opinions": [op.__dict__ for op in decision.opinions],
                "trade_plan": candidate["trade_plan"],
            }
            if decision.status == "approved" and result["gateway_configured"]:
                published_at = row["published_at"] or row["collected_at"]
                payload = {
                    "origin": "ai_agents", "signal_id": row["signal_id"],
                    "source": row["source"], "source_url": row["source_url"],
                    "published_at": published_at, "collected_at": row["collected_at"],
                    "instrument": row["instrument"], "direction": row["direction"],
                    "horizon": row["horizon"], "timeframe": row["timeframe"],
                    "entry_text": row["entry_text"],
                    "entry_price": candidate["trade_plan"].get("entry"),
                    "stop_price": candidate["trade_plan"].get("stop"),
                    "target_prices": candidate["trade_plan"].get("targets") or [],
                    "trade_plan": candidate["trade_plan"],
                    "completeness": row["completeness"],
                    "parse_notes": _json_list(row["parse_notes"]),
                    "score": decision.score, "decision": "ai_agents_approved",
                }
                try:
                    item_result["delivery"] = _gateway_send(
                        os.environ["AGENT_GATEWAY_URL"],
                        os.environ["AGENT_GATEWAY_SECRET"], payload,
                    )
                    result["delivered"] += 1
                except Exception as exc:
                    item_result["delivery_error"] = type(exc).__name__
            result["items"].append(item_result)
    finally:
        db.close()
    result["status"] = "completed" if result["gateway_configured"] else "reviewed_no_gateway"
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "items"}, ensure_ascii=False))
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Read-only MOEX multi-agent signal review")
    parser.add_argument("--preview", default="telegram-filter-preview.json")
    parser.add_argument("--database", default="data/signals.sqlite3")
    parser.add_argument("--output", default="agent-review-summary.json")
    args = parser.parse_args()
    run(Path(args.preview), Path(args.database), Path(args.output))


if __name__ == "__main__":
    main()
