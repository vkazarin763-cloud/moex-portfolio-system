"""Read-only, offline WATCH cohort and closed-bar observation adapter.

A digest is an integrity check, not a proof of provider authenticity. The
operator must obtain the receipt separately from an authorized GitHub run or
market-data capture. No market data is downloaded here and no order is formed.
"""
from collections import Counter
from datetime import date, time, timedelta, timezone
from hashlib import sha256
from io import BytesIO
import os
import stat
import math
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
    require(len(raw)<=MAX_FILE, "file_size")
    def finite(token):
        number=float(token)
        require(math.isfinite(number), "nonfinite_json")
        return number
    return json.loads(raw, parse_float=finite, object_pairs_hook=unique_object, parse_constant=invalid)


def read_file(path, private=False):
    fd=os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as file:
        info=os.fstat(fd)
        require(stat.S_ISREG(info.st_mode), "regular_file_required")
        if private:
            require(info.st_uid==os.getuid() and not info.st_mode & 0o077 and info.st_nlink==1,
                    "private_output_required")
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
            and type(r["workflow_id"]) is int and r["workflow_id"] == 461639256 and r["head_branch"] == "main"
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
    if "observed_at" in journal:
        require(stamp(journal["observed_at"]) == observed, "journal_clock")
    positions, open_rows = paper["book"]["positions"], journal["open_positions"]
    require(isinstance(positions, dict) and isinstance(open_rows, list)
            and len(positions) == len(open_rows) <= 100, "universe")
    by_ticker = {}
    for row in open_rows:
        ticker = row["ticker"]
        require(bool(NAME.fullmatch(ticker)) and ticker not in by_ticker and ticker in positions, "identity")
        pos = positions[ticker]
        direction = row["direction"]
        require(pos.get("ticker",ticker)==ticker and pos.get("direction",direction)==direction
                and row.get("execution_allowed",False) is False, "journal_identity")
        if "opened_at" in pos:
            require(stamp(pos["opened_at"])==stamp(row["opened_at"]), "journal_entry_clock")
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


# Coarse public dates, never session ordinals or a source of bar boundaries.
MSK = timezone(timedelta(hours=3))
FIRST = date(2026,12,30)
LAST = date(2027,1,10)
SOURCES = ("https://www.moex.com/n107479?nt=106", "https://www.moex.com/n106462?nt=111",
           "https://www.moex.com/n107090",
           "https://www.finam.ru/publications/item/grafik-raboty-finama-i-osobennosti-torgov-v-novogodnie-prazdniki-20261219-0900/",
           "https://api.finam.ru/getting-started/chto-delat-kogda-api-otvechaet-ne-tak/svechi-i-torgovye-sessii/")


def holiday(day):
    if day == FIRST:
        return "unknown"  # only the RUSFARIND gap is pinned here
    if FIRST < day <= date(2027,1,3):
        return "closed"
    if date(2027,1,4) <= day <= LAST:
        return "additional" if day.day in (7,9,10) else "standard"
    return None


def preflight(day_text, response="not_requested", index="IMOEX"):
    day=date.fromisoformat(day_text)
    kind=holiday(day)
    require(kind and day.isoformat()==day_text,"outside_calendar_scope")
    require(response in ("not_requested","outage","empty","present"),"response")
    require(index in ("IMOEX","RUSFARIND"),"index")
    bounds={"standard":["06:50","23:50"],"additional":["09:50","19:00"]}.get(kind)
    absent=index=="RUSFARIND" or kind=="closed"
    index_state="not_calculated" if absent else (
        "separate_series_unknown" if kind=="additional" else "window_unknown")
    # response describes the stock feed only. No successful fetch is inferred.
    if kind=="closed":
        reason="unexpected_stock_data" if response=="present" else "market_closed"
    elif response=="outage":
        reason="provider_outage"
    elif response=="empty":
        reason="coverage_unknown"
    elif index!="IMOEX":
        reason="wrong_index"
    elif kind=="additional":
        reason="additional_index_and_session_unknown"
    else:
        reason="board_and_index_windows_unknown"
    return dict(schema="swing-calendar-preflight/1",date_msk=day_text,market=kind,
                equity_outer_bounds_msk=bounds,board="TQBR",board_intervals=None,
                economic_session=None,reference=index,index_state=index_state,
                rusfarind="not_calculated",stock_response=response,reason=reason,
                status="CLOSED" if reason=="market_closed" else "UNKNOWN",
                required_closed_bars={("D1" if r[5]==1440 else "H1" if r[5]==60 else "M15"):r[0]
                                      for r in RULES.values()},
                finam_d1="calendar_day_unmapped",sources=SOURCES,
                trade_enabled=False,entry_eligible=0,paper_fills=0,api_calls=0)


def external_calendar_issue(mode,table,now,provider):
    """Reject contradictions even in an otherwise internally consistent bundle."""
    if mode=="medium_2_8w" and provider=="FINAM":
        return "finam_calendar_day_unmapped"
    expected=expected_bars(mode,table,now)
    if not expected:
        return "insufficient_closed_bars"
    first_session=expected[0][0]
    covered=set()
    unresolved=False
    for session,slots in table:
        if session<first_session:
            continue
        for a,b in slots:
            local=a.astimezone(MSK)
            day=local.date()
            last=(b-timedelta(microseconds=1)).astimezone(MSK).date()
            if day!=last and (holiday(day) or holiday(last)):
                return "cross_date_interval_unknown"
            covered.add(day)
            kind=holiday(day)
            if kind=="closed":
                return "market_closed_conflict"
            if kind=="additional":
                return "additional_index_and_session_unknown"
            if kind=="standard" and (local.time()<time(6,50) or b.astimezone(MSK).date()!=day
                                     or b.astimezone(MSK).time()>time(23,50)):
                return "outside_equity_envelope"
            if kind:
                unresolved=True
    # Contiguous ordinal numbers alone cannot prove the absence of holiday gaps.
    start=expected[0][1].astimezone(MSK).date()
    stop=now.astimezone(MSK).date()
    for i in range((LAST-FIRST).days+1):
        day=FIRST+timedelta(days=i)
        if start<=day<=stop and holiday(day) in ("standard","additional") and day not in covered:
            return "holiday_coverage_unknown"
    return "board_and_index_windows_unknown" if unresolved else None


def calendar_table(rows, now, external=False):
    """Explicit contiguous session ordinals and nonoverlapping continuous intervals."""
    require(isinstance(rows, list) and 1 <= len(rows) <= 120, "calendar_size")
    table = []
    for row in rows:
        require(set(row) == {"session", "intervals"} and type(row["session"]) is int
                and row["session"] > 0 and isinstance(row["intervals"],list) and 1 <= len(row["intervals"]) <= 8, "calendar_row")
        slots = []
        for pair in row["intervals"]:
            require(isinstance(pair, list) and len(pair) == 2, "calendar_interval")
            start, end = map(capture_time if external else stamp, pair)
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

def capture_time(value):
    # datetime.fromisoformat truncates finer precision, which can backdate receipt.
    require(isinstance(value,str) and re.fullmatch(
        r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)",value),
        "unsupported_capture_precision")
    return stamp(value)


def validate_frame(mode, bars, table, session, now, known, external=False, available=None):
    cutoff = available or now
    expected = expected_bars(mode, table, now)
    count = RULES[mode][0]
    if not isinstance(bars, list) or len(bars) != count or len(expected) != count:
        return "insufficient_closed_bars"
    if expected[-1][0] != session - int(mode=="medium_2_8w"):
        return "bar_session_mismatch"
    if any(right[0]-left[0]>1 for left,right in zip(expected,expected[1:])):
        return "session_gap"
    fields = BAR_FIELDS | {"index_start"} if external else BAR_FIELDS
    prior_seq = None
    for bar, (s, a, b) in zip(bars, expected):
        if not isinstance(bar,dict) or set(bar) != fields or type(bar["session"]) is not int or bar["session"] != s:
            return "bar_schema"
        if type(bar["seq"]) is not int or bar["seq"]<0 or (prior_seq is not None and bar["seq"] != prior_seq + 1):
            return "sequence_gap"
        if external and prior_seq is None and bar["seq"]!=0:
            return "sequence_origin"
        prior_seq = bar["seq"]
        if external:
            for key in ("start","end","index_start","index_end","known_at","index_known_at"):
                capture_time(bar[key])
        if (external and stamp(bar["index_start"])!=a) or stamp(bar["start"]) != a or stamp(bar["end"]) != b or stamp(bar["index_end"]) != b:
            return "calendar_or_index_alignment"
        if not b <= stamp(bar["known_at"]) <= cutoff or not b <= stamp(bar["index_known_at"]) <= cutoff:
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
    require(packet.get("source_kind")=="synthetic", "external_receipt_required")
    return _observe(cohort,packet)


def _observe(cohort, packet, external=False, available=None, provider=None):
    validate_cohort(cohort)
    require(set(packet) == {"schema","source_kind","source_receipt_sha256","cohort_sha256",
                            "at","calendar","frames","price_unit","volume_unit"}, "packet_fields")
    require(packet["schema"] == ("swing-bars/2" if external else "swing-bars/1") and packet["source_kind"] == ("externally_captured" if external else "synthetic")
            and bool(HEX.fullmatch(packet["source_receipt_sha256"])) and packet["cohort_sha256"] == signature(cohort),
            "packet_scope")
    require(packet["price_unit"] == "kopecks" and packet["volume_unit"] == "shares", "packet_units")
    now, known = stamp(packet["at"]), stamp(cohort["captured_at"])
    require(now >= known, "retroactive_observation")
    require(isinstance(packet["frames"],dict) and set(packet["frames"]) <= set(cohort["candidates"]),
            "unknown_ticker")
    table, session = calendar_table(packet["calendar"], now, external)
    issues = {m:external_calendar_issue(m,table,now,provider) for m in RULES} if external else {}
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
                    reason = issues.get(mode) or validate_frame(mode,bars,table,session,now,known,external,available)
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


def observe_external(cohort_raw, bars_raw, calendar_raw, receipt_raw, pin):
    """The caller supplies an independently retained receipt hash. No provider authentication."""
    require(all(len(raw)<=MAX_FILE for raw in (cohort_raw,bars_raw,calendar_raw))
            and len(receipt_raw)<=8192 and sha256(receipt_raw).hexdigest()==pin, "receipt_pin")
    r=decode(receipt_raw)
    require(set(r)=={"schema","provider","board","index","calendar_source","available_at",
                     "cohort_sha256","bars_sha256","calendar_sha256","coverage"}
            and r["schema"]=="swing-capture/1" and r["provider"] in ("MOEX_ISS","FINAM")
            and r["board"]=="TQBR" and r["index"]=="IMOEX"
            and r["calendar_source"]=="MOEX", "capture_identity")
    for key,raw in (("cohort",cohort_raw),("bars",bars_raw),("calendar",calendar_raw)):
        require(sha256(raw).hexdigest()==r[key+"_sha256"], "capture_digest")
    c,p,cal=map(decode,(cohort_raw,bars_raw,calendar_raw))
    validate_cohort(c)
    require(set(cal)=={"schema","sessions"} and cal["schema"]=="swing-calendar/1",
            "calendar_schema")
    require("calendar" not in p and "source_receipt_sha256" not in p
            and p.pop("index_unit",None)=="index_points_e4", "capture_fields")
    available=capture_time(r["available_at"])
    require(capture_time(c["captured_at"])<=available<=capture_time(p["at"]), "capture_clock")
    coverage=r["coverage"]
    require(isinstance(coverage,dict) and set(coverage)==set(c["candidates"])==set(p["frames"]),
            "capture_universe")
    for ticker,modes in coverage.items():
        require(isinstance(modes,dict) and set(modes)==set(p["frames"][ticker])<=set(RULES),
                "capture_modes")
        for mode,n in modes.items():
            bars=p["frames"][ticker][mode]
            require(type(n) is int and isinstance(bars,list) and n==len(bars)<=RULES[mode][0],
                    "capture_count")
    report=_observe(c,dict(p,calendar=cal["sessions"],source_receipt_sha256=pin),True,available,r["provider"])
    report.update(receipt_sha256=pin,available_at=available.isoformat(),
                  calendar_status="UNKNOWN",index_alignment="UNKNOWN")
    return report
