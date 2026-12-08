from __future__ import annotations

import argparse
import json

from .ledger import Ledger
from .parser import parse_signal
from .sources import PUBLIC_SOURCES, collect_all
from .bcs_research import BCS_RECOMMENDATIONS_URL, collect_bcs_research
from .tpulse_research import TPULSE_FEED_URL, collect_tpulse_research
from .tpulse_profiles import collect_public_author_profiles
from .research_archive import ResearchArchive
from .finam_sync import sync_finam_prices
from .finam_marketdata import FinamMarketData
import os


def main() -> None:
    parser = argparse.ArgumentParser(description="MOEX External Signal Hub (read-only)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init")
    ingest = sub.add_parser("ingest-text")
    ingest.add_argument("--source", required=True)
    ingest.add_argument("--url", required=True)
    ingest.add_argument("--text", required=True)
    ingest.add_argument("--author")
    ingest.add_argument("--published-at")
    collect = sub.add_parser("collect-public")
    collect.add_argument("--source", action="append", choices=sorted(PUBLIC_SOURCES))
    bcs_research = sub.add_parser("collect-bcs-research")
    bcs_research.add_argument("--url", default=BCS_RECOMMENDATIONS_URL)
    bcs_research.add_argument("--limit", type=int, default=20)
    bcs_research.add_argument("--archive", default="data/source_research.sqlite3")
    tpulse_research = sub.add_parser("collect-tpulse-research")
    tpulse_research.add_argument("--url", default=TPULSE_FEED_URL)
    tpulse_research.add_argument("--limit", type=int, default=50)
    tpulse_research.add_argument("--archive", default="data/tpulse_research.sqlite3")
    tpulse_profiles = sub.add_parser("collect-tpulse-profiles")
    tpulse_profiles.add_argument("--url", default=TPULSE_FEED_URL)
    tpulse_profiles.add_argument("--max-profiles", type=int, default=5)
    tpulse_profiles.add_argument("--max-scrolls", type=int, default=5)
    tpulse_profiles.add_argument("--max-posts-per-profile", type=int, default=25)
    tpulse_profiles.add_argument("--archive", default="data/tpulse_research.sqlite3")
    open_paper = sub.add_parser("open-paper")
    open_paper.add_argument("--signal-id", required=True)
    open_paper.add_argument("--observed-at", required=True)
    open_paper.add_argument("--price", type=float, required=True)
    open_paper.add_argument("--price-source", required=True)
    mark = sub.add_parser("mark")
    mark.add_argument("--instrument", required=True)
    mark.add_argument("--observed-at", required=True)
    mark.add_argument("--price", type=float, required=True)
    mark.add_argument("--price-source", required=True)
    close_paper = sub.add_parser("close-paper")
    close_paper.add_argument("--signal-id", required=True)
    close_paper.add_argument("--observed-at", required=True)
    close_paper.add_argument("--price", type=float, required=True)
    close_paper.add_argument("--reason", required=True)
    sub.add_parser("sync-finam")
    sub.add_parser("reset-paper-statistics")
    sub.add_parser("report")
    args = parser.parse_args()

    # Keep research-only collection completely separate from the live signal ledger.
    if args.command == "collect-tpulse-research":
        archive = ResearchArchive(args.archive)
        try:
            result = collect_tpulse_research(archive, url=args.url, limit=args.limit)
            print(json.dumps(result, ensure_ascii=False, indent=2))
        finally:
            archive.close()
        return

    if args.command == "collect-tpulse-profiles":
        archive = ResearchArchive(args.archive)
        try:
            result = collect_public_author_profiles(
                archive,
                feed_url=args.url,
                max_profiles=args.max_profiles,
                max_scrolls=args.max_scrolls,
                max_posts_per_profile=args.max_posts_per_profile,
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
        finally:
            archive.close()
        return

    if args.command == "collect-bcs-research":
        archive = ResearchArchive(args.archive)
        try:
            result = collect_bcs_research(archive, url=args.url, limit=args.limit)
            print(json.dumps(result, ensure_ascii=False, indent=2))
        finally:
            archive.close()
        return

    ledger = Ledger()
    if args.command == "ingest-text":
        signal = parse_signal(args.source, args.url, args.text, args.published_at, args.author)
        ledger.save_signal(signal.to_dict())
        print(json.dumps(signal.to_dict(), ensure_ascii=False, indent=2))
    elif args.command == "collect-public":
        print(json.dumps(collect_all(ledger, args.source), ensure_ascii=False, indent=2))
    elif args.command == "open-paper":
        opened = ledger.open_virtual_trade(args.signal_id, args.observed_at, args.price, args.price_source)
        print(json.dumps({"opened": opened, "signal_id": args.signal_id}, ensure_ascii=False))
    elif args.command == "mark":
        updated = ledger.mark_to_market(args.instrument, args.observed_at, args.price, args.price_source)
        print(json.dumps({"updated_open_trades": updated}, ensure_ascii=False))
    elif args.command == "close-paper":
        closed = ledger.close_virtual_trade(args.signal_id, args.observed_at, args.price, args.reason)
        print(json.dumps({"closed": closed, "signal_id": args.signal_id}, ensure_ascii=False))
    elif args.command == "sync-finam":
        print(json.dumps(sync_finam_prices(ledger), ensure_ascii=False, indent=2))
    elif args.command == "reset-paper-statistics":
        print(json.dumps(ledger.archive_virtual_statistics(), ensure_ascii=False, indent=2))
    elif args.command == "report":
        finam_client = None
        if os.getenv("FINAM_API_SECRET"):
            try:
                finam_client = FinamMarketData()
                finam_client._load_assets()
            except Exception:
                finam_client = None
        print(json.dumps({**ledger.report(finam_client), **ledger.option_report()},
                         ensure_ascii=False, indent=2))
    else:
        print(f"Initialized {ledger.path}")
    ledger.close()


if __name__ == "__main__":
    main()
