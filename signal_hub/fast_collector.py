from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

from .ledger import Ledger
from .collection_audit import ensure_schema, record_candidate, rolling_24h_report
from .options import parse_option_idea
from .parser import target_parse_status
from .sources import PUBLIC_SOURCES, collect_page

# Only public stock/futures signal feeds. Dedicated option feeds are deliberately
# excluded; mixed feeds are additionally screened before anything is stored.
FAST_SOURCES = (
    "smart-lab",
    "tradingview",
    "etpinvest",
    "fast-signals",
    "telegram-futures",
    "telegram-signals-moex",
)
MAX_WORKERS = 8
REQUEST_TIMEOUT_SECONDS = 12


def _instrument_class(instrument: str | None) -> str:
    """Classify parsed MOEX instruments for diagnostics only; never changes eligibility."""
    market = str(instrument or "").upper().rsplit("@", 1)[-1]
    if market == "MISX":
        return "stocks"
    if market in {"FORTS", "RTSX", "RUSX"}:
        return "futures"
    return "unresolved"


def _duplicate_observation_breakdown(
    duplicate_candidates: int,
    repeat_observations: int,
    cross_source_confirmations: int,
) -> dict[str, int]:
    """Split duplicate observations without treating them as new unique signals."""
    same_page = repeat_observations
    cross_source = cross_source_confirmations
    other = max(0, duplicate_candidates - same_page - cross_source)
    return {
        "total_duplicate_observations": duplicate_candidates,
        "same_source_same_page_repeats": same_page,
        "cross_source_confirmations": cross_source,
        "other_duplicate_observations": other,
    }


def _collect_one(source: str, url: str) -> tuple[str, str, list[dict] | None, str | None]:
    try:
        # Keep each request bounded so a slow public page cannot stall the cycle.
        signals = collect_page(source, url, timeout=REQUEST_TIMEOUT_SECONDS)
        return source, url, signals, None
    except Exception as exc:
        return source, url, None, str(exc)[:300]


def main() -> None:
    started = datetime.now(timezone.utc)
    pages = [(name, url) for name in FAST_SOURCES for url in PUBLIC_SOURCES[name]]
    ledger = Ledger()
    ensure_schema(ledger.db)
    saved = 0
    new_unique = 0
    duplicate_candidates = 0
    repeat_observations = 0
    cross_source_confirmations = 0
    direction_counts = {"LONG": 0, "SHORT": 0}
    source_stats = {
        name: {"candidates": 0, "actionable": 0, "new_unique": 0,
               "duplicates": 0, "same_source_same_page_repeats": 0,
               "other_duplicate_observations": 0, "cross_source_confirmations": 0,
               "LONG": 0, "SHORT": 0, "signals_with_provider_targets": 0,
               "candidates_with_targets": 0, "candidates_without_target_marker": 0,
               "candidates_with_unparsed_target_marker": 0, "pages_ok": 0,
               "rejected_missing_instrument": 0, "rejected_invalid_direction": 0,
               "rejected_unsupported_market": 0,
               "instrument_class_counts": {"stocks": 0, "futures": 0, "unresolved": 0}}
        for name in FAST_SOURCES
    }
    skipped_options = 0
    skipped_non_trade = 0
    errors = []
    page_results = []

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = [pool.submit(_collect_one, source, url) for source, url in pages]
        for future in as_completed(futures):
            source, url, signals, error = future.result()
            if error:
                errors.append({"source": source, "url": url, "error": error})
                page_results.append({"source": source, "url": url, "status": "error"})
                continue

            source_stats[source]["pages_ok"] += 1
            page_saved = 0
            page_new_unique = 0
            page_duplicates = 0
            page_repeat_observations = 0
            page_cross_source_confirmations = 0
            page_directions = {"LONG": 0, "SHORT": 0}
            page_rejections = {"options": 0, "missing_instrument": 0,
                               "unsupported_market": 0, "invalid_direction": 0}
            for signal in signals or []:
                raw_text = signal.get("raw_text", "")
                # Never place parsed option ideas into the stock/futures fast lane.
                if parse_option_idea(raw_text):
                    skipped_options += 1
                    page_rejections["options"] += 1
                    continue

                source_stats[source]["candidates"] += 1
                target_status = target_parse_status(
                    raw_text, signal.get("target_prices") or []
                )
                if target_status == "recognized":
                    source_stats[source]["candidates_with_targets"] += 1
                elif target_status == "marker_unparsed":
                    source_stats[source]["candidates_with_unparsed_target_marker"] += 1
                else:
                    source_stats[source]["candidates_without_target_marker"] += 1

                instrument = str(signal.get("instrument") or "").upper()
                instrument_class = _instrument_class(instrument)
                source_stats[source]["instrument_class_counts"][instrument_class] += 1
                direction = signal.get("direction")
                review_reasons = []
                if target_status == "marker_unparsed":
                    review_reasons.append("unparsed_target_marker")
                if not instrument or "@" not in instrument:
                    review_reasons.append("missing_instrument")
                elif instrument.rsplit("@", 1)[-1] not in {"MISX", "FORTS", "RTSX", "RUSX"}:
                    review_reasons.append("unsupported_market")
                if direction not in {"LONG", "SHORT"}:
                    review_reasons.append("invalid_direction")

                actionable = not any(
                    reason in {"missing_instrument", "unsupported_market", "invalid_direction"}
                    for reason in review_reasons
                )
                record_candidate(
                    ledger.db,
                    source=source,
                    source_url=str(signal.get("source_url") or url),
                    signal=signal,
                    actionable=actionable,
                    review_reasons=review_reasons,
                    observed_at=started.isoformat(),
                )

                if "missing_instrument" in review_reasons:
                    page_rejections["missing_instrument"] += 1
                    source_stats[source]["rejected_missing_instrument"] += 1
                    skipped_non_trade += 1
                    continue
                if "unsupported_market" in review_reasons:
                    page_rejections["unsupported_market"] += 1
                    source_stats[source]["rejected_unsupported_market"] += 1
                    skipped_non_trade += 1
                    continue
                if "invalid_direction" in review_reasons:
                    page_rejections["invalid_direction"] += 1
                    source_stats[source]["rejected_invalid_direction"] += 1
                    skipped_non_trade += 1
                    continue
                result = ledger.save_signal(signal)
                saved += 1
                page_saved += 1
                direction_counts[direction] += 1
                page_directions[direction] += 1
                source_stats[source]["actionable"] += 1
                source_stats[source][direction] += 1
                if signal.get("target_prices"):
                    source_stats[source]["signals_with_provider_targets"] += 1
                if result.get("status") == "new":
                    new_unique += 1
                    source_stats[source]["new_unique"] += 1
                    page_new_unique += 1
                else:
                    duplicate_candidates += 1
                    source_stats[source]["duplicates"] += 1
                    page_duplicates += 1
                if result.get("observation_repeat"):
                    repeat_observations += 1
                    page_repeat_observations += 1
                elif result.get("cross_source_confirmed"):
                    cross_source_confirmations += 1
                    page_cross_source_confirmations += 1
                    source_stats[source]["cross_source_confirmations"] += 1

            page_results.append({
                "source": source, "url": url, "status": "ok",
                "candidates": len(signals or []), "actionable_saved": page_saved,
                "new_unique_signals": page_new_unique,
                "duplicate_candidates": page_duplicates,
                "repeat_observations_same_page": page_repeat_observations,
                "cross_source_confirmations": page_cross_source_confirmations,
                "LONG": page_directions["LONG"], "SHORT": page_directions["SHORT"],
                "rejected_by_reason": page_rejections,
            })

    # Keep only compact per-source counters from the latest collection cycle.
    # Raw publication text is already retained with accepted signals; rejected
    # candidates are not copied into a second unbounded archive.
    ledger.db.execute("""
        CREATE TABLE IF NOT EXISTS source_take_profit_audit (
            source TEXT PRIMARY KEY,
            observed_at TEXT NOT NULL,
            candidates INTEGER NOT NULL,
            actionable INTEGER NOT NULL,
            with_targets INTEGER NOT NULL,
            without_target_marker INTEGER NOT NULL,
            marker_unparsed INTEGER NOT NULL,
            rejected_missing_instrument INTEGER NOT NULL,
            rejected_invalid_direction INTEGER NOT NULL,
            rejected_unsupported_market INTEGER NOT NULL
        )
    """)
    for source, stats in source_stats.items():
        if stats["pages_ok"] == 0:
            continue
        ledger.db.execute("""
            INSERT INTO source_take_profit_audit
                (source,observed_at,candidates,actionable,with_targets,
                 without_target_marker,marker_unparsed,rejected_missing_instrument,
                 rejected_invalid_direction,rejected_unsupported_market)
            VALUES(?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(source) DO UPDATE SET
                observed_at=excluded.observed_at,candidates=excluded.candidates,
                actionable=excluded.actionable,with_targets=excluded.with_targets,
                without_target_marker=excluded.without_target_marker,
                marker_unparsed=excluded.marker_unparsed,
                rejected_missing_instrument=excluded.rejected_missing_instrument,
                rejected_invalid_direction=excluded.rejected_invalid_direction,
                rejected_unsupported_market=excluded.rejected_unsupported_market
        """, (
            source, started.isoformat(), stats["candidates"], stats["actionable"],
            stats["candidates_with_targets"], stats["candidates_without_target_marker"],
            stats["candidates_with_unparsed_target_marker"],
            stats["rejected_missing_instrument"], stats["rejected_invalid_direction"],
            stats["rejected_unsupported_market"],
        ))
    rolling_audit = rolling_24h_report(ledger.db)
    ledger.db.commit()
    ledger.close()
    report = {
        "mode": "fast_external_signals_only",
        "scope": "MOEX stocks and futures; options excluded",
        "rolling_24h_collection_audit": rolling_audit,
        "started_at": started.isoformat(),
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "sources": list(FAST_SOURCES),
        "pages_total": len(pages),
        "pages_ok": sum(item["status"] == "ok" for item in page_results),
        "pages_with_errors": len(errors),
        # Legacy field retained for compatibility; it counts observations passed
        # through validation, including duplicates, not unique signal records.
        "actionable_signal_candidates_accepted": saved,
        "actionable_observations_processed": saved,
        "new_unique_signals": new_unique,
        "duplicate_candidates": duplicate_candidates,
        "repeat_observations_same_source_and_page": repeat_observations,
        "new_cross_source_confirmations": cross_source_confirmations,
        "duplicate_observation_breakdown": _duplicate_observation_breakdown(
            duplicate_candidates, repeat_observations, cross_source_confirmations
        ),
        "distinct_direction_counts": direction_counts,
        "source_statistics": source_stats,
        "instrument_class_counts": {
            market: sum(stats["instrument_class_counts"][market] for stats in source_stats.values())
            for market in ("stocks", "futures", "unresolved")
        },
        "instrument_class_counts_by_source": {
            source: stats["instrument_class_counts"] for source, stats in source_stats.items()
        },
        "provider_take_profit_coverage": {
            "signals_with_provider_targets": sum(
                stats["signals_with_provider_targets"] for stats in source_stats.values()
            ),
            "signals_without_provider_targets": sum(
                stats["actionable"] - stats["signals_with_provider_targets"]
                for stats in source_stats.values()
            ),
            "by_source": {
                name: {
                    "actionable": stats["actionable"],
                    "with_targets": stats["signals_with_provider_targets"],
                    "without_targets": stats["actionable"] - stats["signals_with_provider_targets"],
                    "all_candidates": stats["candidates"],
                    "candidate_text_with_targets": stats["candidates_with_targets"],
                    "candidate_text_without_target_marker": stats["candidates_without_target_marker"],
                    "candidate_text_with_unparsed_target_marker": stats["candidates_with_unparsed_target_marker"],
                    "rejected_missing_instrument": stats["rejected_missing_instrument"],
                    "rejected_invalid_direction": stats["rejected_invalid_direction"],
                    "rejected_unsupported_market": stats["rejected_unsupported_market"],
                }
                for name, stats in source_stats.items()
            },
        },
        "option_candidates_skipped": skipped_options,
        "non_trade_candidates_skipped": skipped_non_trade,
        "rejected_by_reason": {
            reason: sum(page.get("rejected_by_reason", {}).get(reason, 0) for page in page_results)
            for reason in ("options", "missing_instrument", "unsupported_market", "invalid_direction")
        },
        "errors": errors,
        "pages": sorted(page_results, key=lambda item: (item["source"], item["url"])),
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    with open("fast-collection-summary.json", "w", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
