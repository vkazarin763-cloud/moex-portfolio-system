"""One frozen MOEX research vintage. No execution or portfolio writes."""
import argparse
import json
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path

AS_OF = "2026-12-26T04:14:00+00:00"
CBR = "https://www.cbr.ru/press/PR?file=18122026_133000key.htm"
MEETING = "2027-02-12T13:30:00+03:00"


def instant(value):
    dt = datetime.fromisoformat(value)
    if dt.utcoffset() is None:
        raise ValueError("timezone required")
    return dt


def digest(obj):
    return sha256(json.dumps(obj, sort_keys=True, allow_nan=False).encode()).hexdigest()


def archive(path):
    # Extract the aggregate published record, never infer individual marks.
    line, = [s for s in path.read_text().splitlines()
             if s.startswith("First indicative portfolio verified:") and "50969052703" in s]
    if "RNFT MRKP UPRO MSRS ASTR. Equity 99993.7000 RUB, cash 91675.2500" not in line:
        raise ValueError("archive mismatch")
    return dict(source="PROJECT_STATE.md@e2373c7ee98c41f89a805e267f9a17c1f204fb86",
                run=50969052703, evidence_sha256=digest(line), known_at=AS_OF,
                holdings="RNFT MRKP UPRO MSRS ASTR".split(),
                equity_rub="99993.7000", cash_rub="91675.2500")


def calendar():
    common = dict(source=CBR, published_day="2026-12-18", known_at=AS_OF,
                  status="confirmed")
    return [
        dict(common, event="discussion_summary", start="2026-12-30T00:00:00+03:00",
             end="2026-12-31T00:00:00+03:00", precision="day"),
        dict(common, event="key_rate_bp", start=MEETING, end=MEETING, precision="minute"),
        dict(event="YDEX_FY26", source="https://ir.yandex.ru/events", known_at=AS_OF,
             status="estimated", precision="window", start="2027-02-08T00:00:00+03:00",
             end="2027-02-20T00:00:00+03:00", basis="analyst watch window only"),
    ]


def synthetic():
    def point(value):
        return dict(value=value, known_at=AS_OF, source="synthetic", event="key_rate_bp")
    return dict(driver_bp=point(-25), consensus_bp=point(1400),
                quote_kopecks=point(10000), cost_bp=point(10), borrow=None,
                exposure_bp=800, cash_bp=2000, gross_bp=8000)


def decide(book, sample=None):
    """Single cash-funded ASTR sleeve. Scenario inputs accepted in simulation only."""
    now = instant(AS_OF)
    events = calendar()
    for event in events:
        start, end = instant(event["start"]), instant(event["end"])
        if not (instant(event["known_at"]) <= now < start <= end):
            raise ValueError("invalid chronology")
        event["trigger"] = now+timedelta(days=7) <= start <= end <= now+timedelta(days=56)
    sim = sample is not None
    if sim:
        book = dict(known_at=AS_OF, source="synthetic", holdings=["ASTR"])
    if instant(book["known_at"]) > now or "ASTR" not in book["holdings"]:
        raise ValueError("invalid book")
    inputs = sample if sim else {}
    if sim and set(inputs) != set(synthetic()):
        raise ValueError("one sleeve only")
    for item in ("driver_bp", "consensus_bp", "quote_kopecks", "cost_bp"):
        if inputs.get(item) is not None and set(inputs[item]) != {"value", "known_at", "source", "event"}:
            raise ValueError("unexpected evidence")
    blocks = []
    for key in ("driver_bp", "consensus_bp", "quote_kopecks", "cost_bp"):
        p = inputs.get(key)
        if p is None:
            blocks.append("missing_"+key)
            continue
        age = now-instant(p["known_at"])
        if (age < timedelta() or p["event"] != "key_rate_bp" or p["source"] != "synthetic"
                or type(p["value"]) is not int or (key != "driver_bp" and p["value"] <= 0)):
            raise ValueError("invalid evidence")
        if key == "quote_kopecks" and age > timedelta(minutes=15):
            blocks.append("stale_quote")
    gap = forecast = None
    delta = 0
    anchor = 1400
    if inputs.get("driver_bp"):
        forecast = anchor + inputs["driver_bp"]["value"]
        if inputs.get("consensus_bp"):
            gap = forecast - inputs["consensus_bp"]["value"]
    if not events[1]["trigger"]:
        blocks.append("outside_window")
    if sim:
        held, cash, gross = (inputs[k] for k in ("exposure_bp", "cash_bp", "gross_bp"))
        if any(type(x) is not int for x in (held, cash, gross)) or not (
                0 <= held <= gross <= 10000 and cash+gross == 10000):
            raise ValueError("invalid long-only book")
        if gap and not blocks:
            delta = 50 if gap < 0 else -50
            if held+delta < 0:
                blocks.append("borrow_unknown" if inputs.get("borrow") is not True else "long_only")
            if held+delta > 1000 or gross+delta > 9500 or cash-delta < 500:
                blocks.append("risk_limit")
            if inputs["cost_bp"]["value"] > 30:
                blocks.append("cost_limit")
    if blocks:
        delta = 0
    cost = abs(delta)*inputs["cost_bp"]["value"]/10000 if delta else 0
    if delta and cash-delta-cost < 500:
        blocks.append("cash_after_cost")
        delta = cost = 0
    record = dict(version=1, paper_only=True, synthetic=sim, observed_at=AS_OF,
                  allocation_key=["synthetic" if sim else "archive", AS_OF, "ASTR"],
                  context_only=[dict(source="https://www.cbr.ru/press/event/?id=33098",
                                     known_at=AS_OF, series="household_12m_expectations_bp",
                                     november=1350, december=1380,
                                     channel="higher expectations may delay easing"),
                                dict(source="https://www.cbr.ru/content/document/file/193892/survey_pdf.pdf",
                                     known_at=AS_OF, excluded="annual average, wrong horizon")],
                  calendar=events, book=book, inputs=inputs, ticker="ASTR",
                  anchor_bp=dict(value=anchor, source=CBR, known_at=AS_OF),
                  assumptions=["Add scenario driver to last rate",
                               "Lower rate surprise supports growth equity via discount rate",
                               "12+ month thesis unchanged; constant residual book, zero cash yield"],
                  rate_scenario_bp=forecast, surprise_bp=gap, blockers=blocks,
                  control=dict(delta_bp=0, cost_nav_bp=0),
                  shadow=dict(delta_bp=delta, cost_nav_bp=cost),
                  result=None)
    return json.loads(json.dumps(dict(record, decision_sha256=digest(record))))


def deduplicate_decisions(records):
    """Deduplicate copies of one frozen paper decision, reject conflicting keys."""
    unique = {}
    for record in records:
        if record.get("paper_only") is not True:
            raise ValueError("not a paper decision")
        if record != decide(record["book"], record["inputs"] if record["synthetic"] else None):
            raise ValueError("changed decision")
        key = tuple(record["allocation_key"])
        old = unique.get(key)
        if old is not None and old["decision_sha256"] != record["decision_sha256"]:
            raise ValueError("conflicting duplicate allocation key")
        unique[key] = record
    return list(unique.values())


def settle(record, outcome, reviewed_at):
    """Separate result row. Rebuild frozen decision before attribution."""
    if record != decide(record["book"], record["inputs"] if record["synthetic"] else None):
        raise ValueError("changed decision")
    if not record["synthetic"] or record["blockers"]:
        raise ValueError("no eligible simulation")
    event = instant(outcome["released_at"])
    mark = instant(outcome["mark_at"])
    if (outcome["decision_sha256"] != record["decision_sha256"]
            or outcome["source"] != "synthetic" or event != instant(MEETING)
            or not event < mark <= instant(outcome["known_at"]) <= instant(reviewed_at)
            or mark != instant(AS_OF)+timedelta(days=365)):
        raise ValueError("unmatched or premature outcome")
    actual, price = outcome["rate_bp"], outcome["mark_kopecks"]
    if type(actual) is not int or type(price) is not int or price <= 0:
        raise ValueError("invalid outcome")
    shadow = record["shadow"]
    move = price/record["inputs"]["quote_kopecks"]["value"]-1
    control = record["inputs"]["exposure_bp"]*move
    excess = shadow["delta_bp"]*move-shadow["cost_nav_bp"]
    return dict(decision=record, reviewed_at=reviewed_at,
                result=dict(evidence=outcome, error_bp=record["rate_scenario_bp"]-actual,
                            control_nav_bp=control, shadow_nav_bp=control+excess,
                            excess_nav_bp=excess))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--synthetic", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    row = decide(None, synthetic()) if args.synthetic else decide(archive(Path("PROJECT_STATE.md")))
    with args.output.open("x") as f:
        json.dump(row, f, indent=2, sort_keys=True, allow_nan=False)
    print(row["synthetic"], row["blockers"], row["shadow"], row["decision_sha256"])


if __name__ == "__main__":
    main()
