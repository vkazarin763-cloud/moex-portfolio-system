from __future__ import annotations

import argparse
import json
import os
import sqlite3
import urllib.error
import urllib.request
import uuid
from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo
from pathlib import Path
from typing import Any

from .core import review_candidate
from .groq import GroqReviewer
from .gigachat import GigaChatReviewer
from .providers import FallbackAIReviewer
from ..ledger import count_independent_sources
from ..signal_filter import secondary_review_threshold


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
            raw_body = response.read().decode("utf-8", errors="replace")
            try:
                body = json.loads(raw_body)
            except ValueError as exc:
                excerpt = raw_body[:400].replace(secret, "[redacted]")
                raise RuntimeError(
                    f"Gateway returned invalid JSON (HTTP {response.status}): {excerpt}"
                ) from exc
            if response.status >= 300 or not body.get("ok"):
                detail = str(body.get("error") or body.get("message") or "")[:400]
                detail = detail.replace(secret, "[redacted]")
                suffix = f": {detail}" if detail else ""
                raise RuntimeError(f"Gateway rejected delivery (HTTP {response.status}){suffix}")
            return body
    except urllib.error.HTTPError as exc:
        raw_body = exc.read().decode("utf-8", errors="replace")[:400]
        raw_body = raw_body.replace(secret, "[redacted]")
        suffix = f": {raw_body}" if raw_body else ""
        raise RuntimeError(f"Gateway HTTP {exc.code}{suffix}") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        reason = str(getattr(exc, "reason", exc))[:300].replace(secret, "[redacted]")
        raise RuntimeError(f"Gateway connection failed: {reason}") from exc


def _review_tier(item: dict[str, Any]) -> str | None:
    """Select primary candidates and a tightly gated secondary AI-review queue."""
    score = int(item.get("score") or 0)
    decision = str(item.get("decision") or "")
    if decision == "immediate" and score >= 70:
        return "primary"
    try:
        age_hours = float(item.get("signal_age_hours"))
    except (TypeError, ValueError):
        return None
    plan = item.get("trade_plan") or {}
    if (decision == "digest"
            and score >= secondary_review_threshold(item.get("instrument"))
            and 0 <= age_hours <= 12 and plan.get("available") is True):
        return "secondary"
    return None


def _deduplicate_candidates_with_audit(
    items: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], int, list[dict[str, Any]]]:
    """Keep the highest-ranked candidate per instrument/direction and explain every collapse.

    Candidates must already be sorted best-first. Signals without an instrument
    are kept separately by signal_id rather than being collapsed together.
    """
    unique: list[dict[str, Any]] = []
    winners: dict[tuple[str, str], dict[str, Any]] = {}
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for item in items:
        instrument = str(item.get("instrument") or "").strip().upper()
        direction = str(item.get("direction") or "").strip().upper()
        if instrument and direction in {"LONG", "SHORT"}:
            key = (instrument, direction)
        else:
            key = ("signal_id", str(item.get("signal_id") or ""))
        if key not in winners:
            winners[key] = item
            unique.append(item)
            groups[key] = []
        else:
            groups[key].append(item)

    def describe(item: dict[str, Any]) -> dict[str, Any]:
        return {
            "signal_id": item.get("signal_id"),
            "instrument": item.get("instrument"),
            "direction": item.get("direction"),
            "score": item.get("score"),
            "published_at": item.get("published_at"),
            "review_tier": item.get("review_tier"),
        }

    audit = []
    for key, collapsed in groups.items():
        if not collapsed:
            continue
        winner = winners[key]
        audit.append({
            "deduplication_key": {"instrument": key[0], "direction": key[1]},
            "rule": "same_normalized_instrument_and_direction_keep_highest_ranked",
            "kept": describe(winner),
            "collapsed": [describe(item) for item in collapsed],
            "collapsed_count": len(collapsed),
        })
    return unique, sum(len(group) for group in groups.values()), audit


def _deduplicate_candidates(items: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """Backward-compatible wrapper for callers that only need aggregate counts."""
    unique, duplicates, _ = _deduplicate_candidates_with_audit(items)
    return unique, duplicates



MOSCOW = ZoneInfo("Europe/Moscow")


def _token_usage_report(database_path: Path, reviewer: Any | None,
                        run_id: str) -> dict[str, Any]:
    """Persist API-reported token usage and summarize the current Moscow day."""
    now = datetime.now(timezone.utc)
    providers = {"groq": [], "gigachat": []}
    if reviewer is not None:
        for provider_name, attribute in (("groq", "primary"), ("gigachat", "fallback")):
            provider = getattr(reviewer, attribute, None)
            events = getattr(provider, "usage_events", []) if provider is not None else []
            providers[provider_name] = list(events or [])

    db = sqlite3.connect(database_path)
    try:
        db.execute("""CREATE TABLE IF NOT EXISTS agent_token_usage (
            run_id TEXT NOT NULL,
            recorded_at TEXT NOT NULL,
            provider TEXT NOT NULL,
            requests INTEGER NOT NULL,
            usage_missing_requests INTEGER NOT NULL,
            prompt_tokens INTEGER,
            completion_tokens INTEGER,
            total_tokens INTEGER,
            PRIMARY KEY(run_id, provider)
        )""")
        run_summary: dict[str, Any] = {}
        for provider_name, events in providers.items():
            valid = [event for event in events if isinstance(event, dict)]
            missing = sum(event.get("total_tokens") is None for event in valid)
            token_fields: dict[str, int | None] = {}
            for field in ("prompt_tokens", "completion_tokens", "total_tokens"):
                values = [event.get(field) for event in valid if event.get(field) is not None]
                token_fields[field] = sum(int(value) for value in values) if values else None
            db.execute("""
                INSERT OR REPLACE INTO agent_token_usage
                    (run_id,recorded_at,provider,requests,usage_missing_requests,
                     prompt_tokens,completion_tokens,total_tokens)
                VALUES(?,?,?,?,?,?,?,?)
            """, (run_id, now.isoformat(), provider_name, len(valid), missing,
                  token_fields["prompt_tokens"], token_fields["completion_tokens"],
                  token_fields["total_tokens"]))
            run_summary[provider_name] = {
                "requests": len(valid),
                "usage_missing_requests": missing,
                **token_fields,
            }

        moscow_day_start = datetime.combine(
            now.astimezone(MOSCOW).date(), time.min, tzinfo=MOSCOW
        ).astimezone(timezone.utc).isoformat()
        rows = db.execute("""
            SELECT provider, SUM(requests), SUM(usage_missing_requests),
                   SUM(prompt_tokens), SUM(completion_tokens), SUM(total_tokens)
            FROM agent_token_usage
            WHERE recorded_at >= ?
            GROUP BY provider
        """, (moscow_day_start,)).fetchall()
        today: dict[str, Any] = {
            name: {
                "requests": 0, "usage_missing_requests": 0,
                "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0,
            } for name in ("groq", "gigachat")
        }
        for row in rows:
            today[row[0]] = {
                "requests": int(row[1] or 0),
                "usage_missing_requests": int(row[2] or 0),
                "prompt_tokens": int(row[3] or 0),
                "completion_tokens": int(row[4] or 0),
                "total_tokens": int(row[5] or 0),
            }

        def totals(values: dict[str, dict[str, Any]]) -> dict[str, int]:
            return {
                field: sum(int(values[name][field] or 0) for name in values)
                for field in ("requests", "usage_missing_requests", "prompt_tokens",
                              "completion_tokens", "total_tokens")
            }

        db.commit()
        return {
            "run_id": run_id,
            "run": run_summary,
            "run_total": totals(run_summary),
            "today_moscow": today,
            "today_total": totals(today),
            "source": "provider_reported_usage",
        }
    finally:
        db.close()


def run(preview_path: Path, database_path: Path, output_path: Path) -> dict[str, Any]:
    run_id = uuid.uuid4().hex
    preview = json.loads(preview_path.read_text(encoding="utf-8"))
    items = preview.get("items") or []
    candidates = []
    for item in items:
        tier = _review_tier(item)
        if tier:
            candidates.append({**item, "review_tier": tier})
    candidates.sort(key=lambda item: (int(item.get("score") or 0),
                                     str(item.get("published_at") or "")), reverse=True)
    shortlisted_total = len(candidates)
    candidates, duplicate_candidates_collapsed, deduplication_groups = (
        _deduplicate_candidates_with_audit(candidates)
    )
    unique_candidates_total = len(candidates)
    try:
        review_limit = max(1, min(10, int(os.getenv("AGENT_MAX_REVIEWS_PER_RUN", "10"))))
    except ValueError:
        review_limit = 10
    candidates = candidates[:review_limit]
    result: dict[str, Any] = {
        "mode": "read_only_agent_review",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "shortlisted": shortlisted_total,
        "unique_candidates": unique_candidates_total,
        "duplicate_candidates_collapsed": duplicate_candidates_collapsed,
        "deduplication_groups": deduplication_groups,
        "review_limit": review_limit,
        "deferred_for_token_budget": max(0, unique_candidates_total - len(candidates)),
        "reviewed": 0,
        "approved": 0, "rejected": 0, "delivered": 0,
        "delivery_failures": 0, "delivery_errors": [],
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
        result["token_usage"] = _token_usage_report(database_path, None, run_id)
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
                "review_tier": item.get("review_tier", "primary"),
                "market_context": item.get("market_context") or {},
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
                "score": decision.score, "review_tier": item.get("review_tier", "primary"),
                "consensus": decision.consensus,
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
                    message = str(exc)[:500]
                    secret = os.environ.get("AGENT_GATEWAY_SECRET", "")
                    if secret:
                        message = message.replace(secret, "[redacted]")
                    item_result["delivery_error"] = {
                        "type": type(exc).__name__, "message": message,
                    }
                    result["delivery_failures"] += 1
                    result["delivery_errors"].append({
                        "signal_id": row["signal_id"],
                        "instrument": row["instrument"],
                        "error_type": type(exc).__name__,
                        "message": message,
                    })
            result["items"].append(item_result)
    finally:
        db.close()
    result["status"] = "completed" if result["gateway_configured"] else "reviewed_no_gateway"
    result["token_usage"] = _token_usage_report(database_path, reviewer, run_id)
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    decision_diagnostics = []
    rejection_reason_counts: dict[str, int] = {}
    for item_result in result["items"]:
        opinions = item_result.get("opinions") or []
        ai_opinions = [opinion for opinion in opinions
                       if str(opinion.get("agent") or "").startswith("ai_reviewer")]
        decision_diagnostics.append({
            "signal_id": item_result.get("signal_id"),
            "instrument": item_result.get("instrument"),
            "direction": item_result.get("direction"),
            "status": item_result.get("status"),
            "reasons": item_result.get("reasons") or [item_result.get("reason")],
            "ai_opinions": ai_opinions,
        })
        for reason in item_result.get("reasons") or [item_result.get("reason")]:
            if reason:
                rejection_reason_counts[str(reason)] = rejection_reason_counts.get(str(reason), 0) + 1
    console_summary = {k: v for k, v in result.items() if k != "items"}
    console_summary["candidate_decisions"] = decision_diagnostics
    console_summary["rejection_reason_counts"] = rejection_reason_counts
    print(json.dumps(console_summary, ensure_ascii=False))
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
