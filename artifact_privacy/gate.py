"""Offline only. No provider, storage writer, artifact uploader or restore fallback."""
import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime

PIN = "5ce4871ac0eb8e5f0dffe7f206351c0d8e28f9c7"
REQUIRED = frozenset("""
report.json state-sha.txt finam-quote-probe.json research-hypotheses.json
analyst-reviews.json critic-reviews.json portfolio-research-input.json
experimental-paper.json experimental-trade-journal.json conditional-price-diagnostics.json
finam-screener-coverage.json finam-preliminary-screen.json experimental-hypotheses.json
experimental-quotes.json experimental-preflight.json archive-replay-queue.json
archive-replay-results.json direction-review-cache.json experimental-direction-reviews.json
experimental-instrument-probe.json experimental-listing-probe.json
experimental-paper-selection.json experimental-advisory-review.json
experimental-token-usage.json experimental-held-news.json portfolio-quality.json
portfolio-risk-cost.json
""".split())
LIMIT = 12 * 1024 * 1024


def check(ok):
    if not ok:
        raise ValueError("blocked")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def unique(pairs):
    check(len(dict(pairs)) == len(pairs))
    return dict(pairs)


def decode(raw):
    check(0 < len(raw) <= LIMIT)
    value = json.loads(raw.decode("utf8"), object_pairs_hook=unique)
    canonical(value)  # reject non-finite numbers even in ignored fields
    return value


def stamp(text):
    at = datetime.fromisoformat(text)
    check(at.tzinfo is not None)
    return at.timestamp()


def inspect(raw, anchor):
    obj = decode(raw)
    check(set(obj) == {"schema", "pin", "run", "attempt", "seq", "parent", "files"})
    check(obj["schema"] == "private/1" and obj["pin"] == PIN)
    check(all(type(obj[k]) is int and obj[k] > 0 for k in ("seq", "run", "attempt")))
    check(re.fullmatch("[a-f0-9]{64}", obj["parent"]))
    files = obj["files"]
    check(set(files) == REQUIRED)
    docs = {}
    for name, text in files.items():
        if name == "state-sha.txt":
            check(re.fullmatch("[a-f0-9]{40}", text.strip()))
        else:
            doc = decode(text.encode("utf8"))
            check(isinstance(doc, (dict, list)))
            if name in ("experimental-paper.json", "experimental-trade-journal.json"):
                check(doc["research_only"] is True and doc["trading_enabled"] is False)
                docs[name] = doc
    paper = docs["experimental-paper.json"]
    journal = docs["experimental-trade-journal.json"]
    book = paper["book"]
    at = stamp(paper["observed_at"])
    check(stamp(book["last"]) == at)
    fills = book["fills"]
    check(type(fills) is list and 41 <= len(fills) <= 5000)
    check(digest(canonical(fills[:41])) == anchor)
    opened, closed, seen = {}, [], set()
    last = 0
    for f in fills:
        key, ticker, qty = f["id"], f["ticker"], f["qty"]
        check(isinstance(key, str) and key and key not in seen)
        check(isinstance(ticker, str) and ticker and type(qty) is int and qty)
        check(f["execution_allowed"] is False and f["indicative"] is True)
        when = stamp(f["at"])
        check(last <= when <= at and stamp(f["quote"]) <= when)
        last = when
        seen.add(key)
        if ticker in opened:
            entry = opened.pop(ticker)
            check(f["action"] == "close" and entry["qty"] == -qty)
            closed.append((entry["id"], key))
        else:
            check(f.get("action", "open" if len(seen) <= 41 else None) == "open")
            opened[ticker] = f
    positions = book["positions"]
    check(set(opened) == set(positions))
    rows = journal["open_positions"]
    check(len(rows) == len(opened) and {p["ticker"] for p in rows} == set(opened))
    for p in rows:
        t = p["ticker"]
        qty = opened[t]["qty"]
        check(type(positions[t]["qty"]) is int and positions[t]["qty"] == qty)
        check(type(p["qty"]) is int and p["qty"] == abs(qty))
        check(p["direction"] == ("LONG" if qty > 0 else "SHORT"))
    trades = journal["closed_trades"]
    check([(p["entry_id"], p["exit_id"]) for p in trades] == closed)
    return obj, at, fills, trades, len(opened)


def preflight(receipt, previous, current, now):
    # Receipt must come from an independent, trusted latest-commit reader.
    check(len(receipt) <= 2048)
    head = decode(receipt)
    check(set(head) == {"schema", "status", "sha256", "baseline41", "seq"})
    check(head["schema"] == "head/1" and head["status"] == "committed")
    check(head["sha256"] == digest(current) and type(head["seq"]) is int)
    old, before, prior, trades, _ = inspect(previous, head["baseline41"])
    new, at, fills, closed, count = inspect(current, head["baseline41"])
    check(head["seq"] == new["seq"] == old["seq"] + 1)
    check(new["parent"] == digest(previous))
    check((new["run"], new["attempt"]) > (old["run"], old["attempt"]))
    check(before < at <= now and now - at <= 96 * 3600)
    check(canonical(fills[:len(prior)]) == canonical(prior))
    check(canonical(closed[:len(trades)]) == canonical(trades))
    check(all(stamp(f["at"]) > before for f in fills[len(prior):]))
    # Construct from constants and container lengths only. Never echo input values.
    return dict(schema="paper-aggregate/1", status="offline_checked",
                trading_enabled=False, open_count=count, closed_count=len(closed),
                new_fills=len(fills)-len(prior))


def main():
    try:
        check(sys.argv[1:] == ["--check"])
        with os.fdopen(3, "rb") as previous, os.fdopen(4, "rb") as current:
            result = preflight(sys.stdin.buffer.read(2049), previous.read(LIMIT+1),
                               current.read(LIMIT+1), time.time())
    except Exception:
        print('{"schema":"paper-aggregate/1","status":"blocked"}')
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
