from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

from .ledger import Ledger
from .option_strategy_parser import resolve_moex_underlying
from .options import parse_option_idea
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
    saved = 0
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

            page_saved = 0
            for signal in signals or []:
                raw_text = signal.get("raw_text", "")
                # Never place parsed option ideas into the stock/futures fast lane.
                if parse_option_idea(raw_text):
                    skipped_options += 1
                    continue
                instrument = str(signal.get("instrument") or "").upper()
                direction = signal.get("direction")
                if (direction not in {"LONG", "SHORT"}
                        or "@" not in instrument
                        or instrument.rsplit("@", 1)[-1] not in {"MISX", "FORTS", "RTSX", "RUSX"}):
                    skipped_non_trade += 1
                    continue
                ledger.save_signal(signal)
                saved += 1
                page_saved += 1

            page_results.append({
                "source": source, "url": url, "status": "ok",
                "candidates": len(signals or []), "actionable_saved": page_saved,
            })

    ledger.close()
    report = {
        "mode": "fast_external_signals_only",
        "scope": "MOEX stocks and futures; options excluded",
        "started_at": started.isoformat(),
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "sources": list(FAST_SOURCES),
        "pages_total": len(pages),
        "pages_ok": sum(item["status"] == "ok" for item in page_results),
        "pages_with_errors": len(errors),
        "actionable_signals_seen_and_saved": saved,
        "option_candidates_skipped": skipped_options,
        "non_trade_candidates_skipped": skipped_non_trade,
        "errors": errors,
        "pages": sorted(page_results, key=lambda item: (item["source"], item["url"])),
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    with open("fast-collection-summary.json", "w", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
