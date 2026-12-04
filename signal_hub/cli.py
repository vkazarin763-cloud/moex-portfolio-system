from __future__ import annotations

import argparse
import json
from pathlib import Path

from .ledger import Ledger
from .parser import parse_signal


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
    sub.add_parser("report")
    args = parser.parse_args()
    ledger = Ledger()
    if args.command == "ingest-text":
        signal = parse_signal(args.source, args.url, args.text, args.published_at, args.author)
        ledger.save_signal(signal.to_dict())
        print(json.dumps(signal.to_dict(), ensure_ascii=False, indent=2))
    elif args.command == "report":
        print(json.dumps(ledger.report(), ensure_ascii=False, indent=2))
    else:
        print(f"Initialized {ledger.path}")
    ledger.close()


if __name__ == "__main__":
    main()
