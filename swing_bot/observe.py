"""Read-only, offline WATCH cohort and closed-bar observation adapter.

A digest is an integrity check, not a proof of provider authenticity. The
operator must obtain the receipt separately from an authorized GitHub run or
market-data capture. No market data is downloaded here and no order is formed.
"""
from collections import Counter
from datetime import timedelta
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import json
import re
from zipfile import ZipFile
from .engine import NAME, RULES, require, signal, signature, stamp

PAPER = "experimental-paper.json"
JOURNAL = "experimental-trade-journal.json"
HEX = re.compile(r"[0-9a-f]{64}")
COMMIT = re.compile(r"[0-9a-f]{40}")
MAX_AGE = timedelta(hours=24)
MAX_FILE = 16_000_000


def unique_object(items):
    result = {}
    for k, v in items:
        require(k not in result, "duplicate_key")
        result[k] = v
    return result


def decode(raw):
    def invalid(_):
        raise ValueError("nonfinite_json")
    return json.loads(raw, object_pairs_hook=unique_object, parse_constant=invalid)


def read_file(path):
    with Path(path).open("rb") as file:
        raw = file.read(MAX_FILE + 1)
    require(len(raw) <= MAX_FILE, "file_size")
    return raw


def member(archive, name):
    require(archive.namelist().count(name) == 1, "archive_member")
    info = archive.getinfo(name)
    require(info.file_size <= MAX_FILE, "member_size")
    return decode(archive.read(info))


def paper_only(obj):
    require(obj["research_only"] is True and obj["trading_enabled"] is False, "paper_scope")


def validate_receipt(r):
    # This is intentionally a *separate* trusted receipt, not archive metadata.
    require(set(r) == {"repo", "workflow_id", "run_id", "run_attempt", "head_sha",
                       "head_branch", "conclusion", "artifact_id", "artifact_name",
                       "sha256", "created_at"}, "receipt_fields")
    require(r["repo"] == "vkazarin763-cloud/moex-portfolio-system"
            and r["workflow_id"] == 461639256 and r["head_branch"] == "main"
            and r["conclusion"] == "success" and r["artifact_name"] == "linked-readiness",
            "receipt_identity")
    require(all(type(r[k]) is int and r[k] > 0 for k in ("run_id", "run_attempt", "artifact_id"))
            and bool(COMMIT.fullmatch(r["head_sha"])) and bool(HEX.fullmatch(r["sha256"])),
            "receipt_values")
    stamp(r["created_at"])


def import_cohort(raw, receipt, captured_at):
    """Import source identity/direction only; never export quantities, prices or entry rationale."""
    validate_receipt(receipt)
    require(len(raw) <= MAX_FILE and sha256(raw).hexdigest() == receipt["sha256"], "archive_digest")
    known = stamp(captured_at)
    with ZipFile(BytesIO(raw)) as z:
        paper, journal = member(z, PAPER), member(z, JOURNAL)
    paper_only(paper); paper_only(journal)
    require(paper.get("status") == "indicative_paper_pilot", "paper_status")
    observed = stamp(paper["observed_at"])
    require(observed <= stamp(receipt["created_at"]) <= known, "source_time")
    positions, open_rows = paper["book"]["positions"], journal["open_positions"]
    require(isinstance(positions, dict) and isinstance(open_rows, list)
            and len(positions) == len(open_rows) <= 100, "universe")
    by_ticker = {}
    for row in open_rows:
        ticker = row["ticker"]
        require(bool(NAME.fullmatch(ticker)) and ticker not in by_ticker and ticker in positions, "identity")
        pos = positions[ticker]
        direction = row["direction"]
        signed, units = pos["qty"], row["qty"]
        require(type(signed) is int and signed != 0 and type(units) is int and units == abs(signed)
                and direction == ("LONG" if signed > 0 else "SHORT"), "journal_mismatch")
        require(pos["execution_allowed"] is False and stamp(row["opened_at"]) <= observed, "paper_position")
        by_ticker[ticker] = {"direction": direction, "thesis": "WATCH", "known_at": known.isoformat()}
    require(set(by_ticker) == set(positions), "universe_mismatch")
    cohort = {"schema": "swing-watch/1", "research_only": True, "trade_enabled": False,
              "receipt": receipt, "source_observed_at": observed.isoformat(),
              "captured_at": known.isoformat(), "candidates": by_ticker}
    return cohort


def cohort_summary(cohort):
    validate_cohort(cohort)
    return {"schema": "swing-watch-summary/1", "research_only": True, "trade_enabled": False,
            "source_observed_at": cohort["source_observed_at"], "captured_at": cohort["captured_at"],
            "source_sha256": cohort["receipt"]["sha256"], "cohort_sha256": signature(cohort),
            "candidate_count": len(cohort["candidates"]),
            "directions": dict(Counter(r["direction"] for r in cohort["candidates"].values())),
            "entry_eligible": 0, "source_age_ok": stamp(cohort["captured_at"])-stamp(cohort["source_observed_at"]) <= MAX_AGE}


def validate_cohort(c):
    require(set(c) == {"schema", "research_only", "trade_enabled", "receipt", "source_observed_at",
                       "captured_at", "candidates"}, "cohort_fields")
    require(c["schema"] == "swing-watch/1" and c["research_only"] is True and c["trade_enabled"] is False,
            "cohort_scope")
    validate_receipt(c["receipt"])
    require(stamp(c["source_observed_at"]) <= stamp(c["receipt"]["created_at"]) <= stamp(c["captured_at"]),
            "cohort_time")
    require(isinstance(c["candidates"], dict) and len(c["candidates"]) <= 100, "cohort_size")
    for ticker, row in c["candidates"].items():
        require(bool(NAME.fullmatch(ticker)) and set(row) == {"direction", "thesis", "known_at"}
                and row["direction"] in ("LONG", "SHORT") and row["thesis"] == "WATCH"
                and stamp(row["known_at"]) == stamp(c["captured_at"]), "cohort_candidate")


def calendar_table(rows, now):
    """Explicit contiguous session ordinals and nonoverlapping continuous intervals."""
    require(isinstance(rows, list) and 1 <= len(rows) <= 120, "calendar_size")
    table = []
    for row in rows:
        require(set(row) == {"session", "intervals"} and type(row["session"]) is int
                and row["session"] > 0 and 1 <= len(row["intervals"]) <= 8, "calendar_row")
        slots = []
        for pair in row["intervals"]:
            require(isinstance(pair, list) and len(pair) == 2, "calendar_interval")
            start, end = map(stamp, pair)
            require(start.second == end.second == start.microsecond == end.microsecond == 0
                    and start < end <= start + timedelta(days=1), "calendar_interval_time")
            require(not slots or slots[-1][1] <= start, "calendar_overlap")
            slots.append((start, end))
        if table:
            require(row["session"] == table[-1][0] + 1 and table[-1][1][-1][1] <= slots[0][0],
                    "calendar_gap_or_overlap")
        table.append((row["session"], slots))
    active = [s for s, slots in table if any(a <= now < b for a,b in slots)]
    require(len(active) == 1 and table[-1][0] == active[0], "outside_current_session")
    return table, active[0]


def expected_bars(mode, table, now):
    count, _, _, _, _, minutes, _, _ = RULES[mode]
    expected = []
    for session, slots in table:
        if minutes == 1440:
            start, end = slots[0][0], slots[-1][1]
            if end <= now:
                expected.append((session, start, end))
        else:
            width = timedelta(minutes=minutes)
            for start, close in slots:
                while start + width <= min(close, now):
                    expected.append((session, start, start + width))
                    start += width
    return expected[-count:]


BAR_FIELDS = {"seq", "session", "start", "end", "known_at", "index_end", "index_known_at",
              "open", "high", "low", "close", "volume", "index"}

def validate_frame(mode, bars, table, session, now, known):
    expected = expected_bars(mode, table, now)
    count = RULES[mode][0]
    if not isinstance(bars, list) or len(bars) != count or len(expected) != count:
        return "insufficient_closed_bars"
    prior_seq = None
    for bar, (s, a, b) in zip(bars, expected):
        if set(bar) != BAR_FIELDS or type(bar["session"]) is not int or bar["session"] != s:
            return "bar_schema"
        if type(bar["seq"]) is not int or (prior_seq is not None and bar["seq"] != prior_seq + 1):
            return "sequence_gap"
        prior_seq = bar["seq"]
        if stamp(bar["start"]) != a or stamp(bar["end"]) != b or stamp(bar["index_end"]) != b:
            return "calendar_or_index_alignment"
        if not b <= stamp(bar["known_at"]) <= now or not b <= stamp(bar["index_known_at"]) <= now:
            return "data_not_available_at_observation"
        if not all(type(bar[k]) is int and bar[k] > 0 for k in ("open","high","low","close","volume","index")):
            return "bar_units_or_price"
        if not bar["low"] <= min(bar["open"],bar["close"]) <= max(bar["open"],bar["close"]) <= bar["high"]:
            return "bad_ohlc"
    if known > now:
        return "candidate_not_known"
    return None


def observe(cohort, packet):
    """Report pattern diagnostics, not orders, prices, targets or recommendations."""
    validate_cohort(cohort)
    require(set(packet) == {"schema","source_kind","source_receipt_sha256","cohort_sha256",
                            "at","calendar","frames","price_unit","volume_unit"}, "packet_fields")
    require(packet["schema"] == "swing-bars/1" and packet["source_kind"] in ("synthetic", "externally_captured")
            and bool(HEX.fullmatch(packet["source_receipt_sha256"])) and packet["cohort_sha256"] == signature(cohort),
            "packet_scope")
    require(packet["price_unit"] == "kopecks" and packet["volume_unit"] == "shares", "packet_units")
    now, known = stamp(packet["at"]), stamp(cohort["captured_at"])
    require(now >= known, "retroactive_observation")
    require(isinstance(packet["frames"],dict) and set(packet["frames"]) <= set(cohort["candidates"]),
            "unknown_ticker")
    table, session = calendar_table(packet["calendar"], now)
    reasons = {m:Counter() for m in RULES}
    stale = now-stamp(cohort["source_observed_at"]) > MAX_AGE
    for ticker,row in cohort["candidates"].items():
        frames = packet["frames"].get(ticker,{})
        require(isinstance(frames,dict) and set(frames) <= set(RULES), "unknown_mode")
        for mode in RULES:
            if stale:
                reason = "stale_cohort"
            else:
                bars = frames.get(mode,[])
                try:
                    reason = validate_frame(mode,bars,table,session,now,known)
                    if reason is None:
                        if packet["source_kind"] == "externally_captured":
                            reason = "structure_valid_external_unverified"
                        else:
                            _, reason = signal(mode,row["direction"],bars,now,session)
                            if reason == "confirmed":
                                reason = "watch_pattern_present"
                except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
                    reason = "malformed_frame"
            reasons[mode][reason] += 1
    return {"schema":"swing-observation/1","research_only":True,"trade_enabled":False,
            "paper_fills":0,"entry_eligible":0,"source_kind":packet["source_kind"],
            "external_provenance_verified":False,"cohort_sha256":signature(cohort),
            "at":now.isoformat(),"candidates":len(cohort["candidates"]),
            "modes":{m:dict(v) for m,v in reasons.items()},
            "limitations":["WATCH_ONLY","EXTERNAL_CALENDAR_AND_SOURCE_VALIDATION_REQUIRED",
                           "COST_BORROW_CORPORATE_ACTIONS_UNVERIFIED"]}
