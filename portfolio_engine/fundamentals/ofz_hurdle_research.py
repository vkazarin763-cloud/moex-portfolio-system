"""Conditional holding-period comparison against dated government zero yields.

No present-value estimate is interpreted as a future exit price. No expected
return, probability, ranking, trade, position change or price prediction.
A synthetic maturity-matched OFZ curve observation is not an executable bond
quote or the realised RGBITR total return benchmark.
"""
import argparse
from datetime import date, datetime, timezone
from decimal import Decimal as D, InvalidOperation
from hashlib import sha256
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from urllib.request import urlopen
from zoneinfo import ZoneInfo

MOSCOW = ZoneInfo("Europe/Moscow")
HEX = re.compile(r"[a-f0-9]{64}")
HORIZONS = (1, 2, 3, 5)
RISK_MARGINS_PP = (3, 5, 8)
CASES = ("downside", "base", "upside")
TENORS = ("0.25", "0.50", "0.75", "1.00", "2.00", "3.00", "5.00", "7.00", "10.00", "15.00", "20.00", "30.00")
CONVENTION_URL = "https://bondguide.moex.com/articles/debt-market/46"
MAX_RAW = 2_000_000


def number(value):
    if isinstance(value, bool):
        raise ValueError("boolean_numeric")
    try:
        n = D(str(value))
    except (InvalidOperation, TypeError, ValueError) as err:
        raise ValueError("invalid_numeric") from err
    if not n.is_finite():
        raise ValueError("nonfinite_numeric")
    return n


def rounded(n):
    return str(number(n).quantize(D("0.0001")))


def timestamp(value):
    t = datetime.fromisoformat(value)
    if t.utcoffset() is None:
        raise ValueError("naive_timestamp")
    return t


def source_url(day):
    return "https://www.cbr.ru/hd_base/zcyc_params/zcyc/?DateTo="+day.strftime("%d.%m.%Y")


class CurveTable(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows = []
        self.selected = []
        self.row = None
        self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "input":
            vals = dict(attrs)
            if vals.get("name") == "UniDbQuery.To":
                self.selected.append(vals.get("value"))
        if tag == "tr":
            self.row = []
        if tag in ("td", "th") and self.row is not None:
            self.cell = []

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None and self.row is not None:
            self.row.append(" ".join("".join(self.cell).split()))
            self.cell = None
        if tag == "tr" and self.row is not None:
            self.rows.append(self.row)
            self.row = None


def canonical_curve_digest(day, rates):
    raw = json.dumps({"curve_date": day.isoformat(), "yield_pct": rates},
                     ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(raw.encode()).hexdigest()


def parse_curve(raw, day, retrieved_at):
    if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_RAW:
        raise ValueError("curve_size")
    seen = timestamp(retrieved_at)
    if seen.astimezone(MOSCOW).date() < day:
        raise ValueError("curve_retrieved_before_observation")
    p = CurveTable()
    p.feed(raw.decode("utf8"))
    if p.selected != [day.strftime("%d.%m.%Y")]:
        raise ValueError("curve_date_mismatch")
    heads = [r for r in p.rows if r and r[0] == "Срок до погашения, лет"]
    vals = [r for r in p.rows if r and r[0] == "Доходность, % годовых"]
    if len(heads) != 1 or len(vals) != 1 or tuple(heads[0][1:]) != TENORS or len(vals[0]) != len(TENORS)+1:
        raise ValueError("curve_table_identity")
    rates = {tenor: str(number(rate)) for tenor, rate in zip(TENORS, vals[0][1:])}
    result = dict(research_only=True, trading_enabled=False, curve_date=day.isoformat(),
                  currency="RUB", rate_unit="percent_effective_annual",
                  source_url=source_url(day), raw_sha256=sha256(raw).hexdigest(),
                  canonical_table_sha256=canonical_curve_digest(day, rates), retrieved_at=retrieved_at,
                  source_status="primary_html_verified_at_retrieval", convention_source_url=CONVENTION_URL,
                  yield_pct=rates)
    validate_curve(result)
    return result


def validate_curve(curve):
    require_paper(curve)
    day = date.fromisoformat(curve["curve_date"])
    if (curve["currency"] != "RUB" or curve["rate_unit"] != "percent_effective_annual"
            or curve["source_url"] != source_url(day) or curve["convention_source_url"] != CONVENTION_URL
            or curve["source_status"] != "primary_html_verified_at_retrieval"
            or not HEX.fullmatch(curve["raw_sha256"])
            or timestamp(curve["retrieved_at"]).astimezone(MOSCOW).date() < day):
        raise ValueError("curve_lineage")
    rates = curve["yield_pct"]
    if set(rates) != set(TENORS) or any(not D("-99") < number(x) < D(100) for x in rates.values()):
        raise ValueError("curve_invalid_rates")
    if curve["canonical_table_sha256"] != canonical_curve_digest(day, rates):
        raise ValueError("curve_table_digest_mismatch")
    return day


def fetch_curve(day):
    # Narrow fixed public primary endpoint; no redirect, no date substitution.
    url = source_url(day)
    with urlopen(url, timeout=16) as response:
        if response.geturl() != url:
            raise ValueError("unexpected_curve_redirect")
        raw = response.read(MAX_RAW+1)
    return parse_curve(raw, day, datetime.now(timezone.utc).isoformat())


def require_paper(*objects):
    for obj in objects:
        if obj.get("research_only") is not True or obj.get("trading_enabled") is not False:
            raise ValueError("paper_only")


def reference_table(curve):
    validate_curve(curve)
    rows = []
    for h in HORIZONS:
        y = number(curve["yield_pct"][f"{h:.2f}"])
        rows.append(dict(horizon_years=h, government_zero_yield_pct=rounded(y),
            frictionless_terminal_multiplier=rounded((1+y/100)**h),
            hurdle_sensitivities=[
                dict(extra_required_return_pp=pp, hurdle_annual_pct=rounded(y+pp),
                     required_net_terminal_multiplier=rounded((1+(y+pp)/100)**h))
                for pp in RISK_MARGINS_PP]))
    return rows


def terminal_comparison(case, price, buy_pct, sell_pct, h, curve):
    if case.get("status") != "explicit_hypothesis_not_forecast" or not str(case.get("rationale", "")).strip():
        raise ValueError("explicit_hypothesis_required")
    terminal = number(case["exit_price_rub_per_share"])
    distributions = number(case["cumulative_cash_distributions_rub_per_share"])
    if min(terminal, distributions) < 0:
        raise ValueError("negative_cashflow")
    initial = price*(1+buy_pct/100)
    ending = terminal*(1-sell_pct/100)+distributions
    if initial <= 0 or ending < 0:
        raise ValueError("invalid_cash_basis")
    multiple = ending/initial
    annual = (multiple**(D(1)/h)-1)*100
    y = number(curve["yield_pct"][f"{h:.2f}"])
    return dict(case=case["case"], horizon_years=h,
                initial_cost_rub_per_share=rounded(initial),
                conditional_terminal_cash_rub_per_share=rounded(ending),
                conditional_total_return_pct=rounded((multiple-1)*100),
                conditional_annualized_return_pct=rounded(annual),
                reference_annual_pct=rounded(y),
                annual_excess_over_reference_pp=rounded(annual-y),
                annual_excess_over_risk_hurdle_pp=[
                    dict(extra_required_return_pp=pp, excess_pp=rounded(annual-y-pp))
                    for pp in RISK_MARGINS_PP])


def validate_packet(packet, row, paper_position, market_date, review_date, paper_hash, valuation_hash, forward_source, forward_hash):
    require_paper(packet)
    if forward_source is None or forward_hash is None:
        raise ValueError('forward_model_file_required')
    require_paper(forward_source)
    if forward_source.get('as_of') != market_date.isoformat() or not any(r.get('issuer') == row['issuer'] and packet.get('ticker') in r.get('tickers',[r.get('ticker')]) for r in forward_source.get('rows',[])):
        raise ValueError('forward_model_identity_or_date')
    if (packet.get("currency") != "RUB" or packet.get("basis") != "nominal_before_tax_cash_distributions_not_reinvested"
            or packet.get("status") != "explicit_terminal_hypotheses_not_forecast"
            or packet.get("as_of") != market_date.isoformat() or market_date != review_date
            or packet.get("issuer") != row["issuer"] or packet.get("ticker") != row["tickers"][0]
            or packet.get("paper_sha256") != paper_hash or packet.get("valuation_sha256") != valuation_hash
            or not HEX.fullmatch(packet.get("forward_model_source_sha256", ""))
            or packet["forward_model_source_sha256"] != forward_hash
            or packet.get("exit_basis") != "future_exit_hypothesis_not_current_present_value"
            or packet.get("probabilities") is not None):
        raise ValueError("terminal_packet_identity_or_basis")
    h = packet["horizon_years"]
    if type(h) is not int or h not in HORIZONS:
        raise ValueError("unsupported_horizon")
    # Exact calendar-year maturity convention, no implicit interpolation.
    try:
        expected_date = market_date.replace(year=market_date.year+h)
    except ValueError:
        raise ValueError("unsupported_calendar_anniversary")
    if packet.get("exit_date") != expected_date.isoformat():
        raise ValueError("exit_horizon_mismatch")
    a,b = map(number, [packet["entry_fee_pct"], packet["exit_fee_pct"]])
    if not (0 <= a < 100 and 0 <= b < 100):
        raise ValueError("fee_basis")
    cases = packet["cases"]
    if not isinstance(cases,list) or tuple(x["case"] for x in cases) != CASES:
        raise ValueError("exact_case_set")
    price = number(paper_position["mark"])
    if price <= 0 or number(packet["model_mark_rub_per_share"]) != price:
        raise ValueError("model_mark_mismatch")
    return h, a, b, price, cases


def build(valuation, paper, curve, paper_hash, valuation_hash, packets=None, forward_source=None, forward_hash=None):
    require_paper(valuation, paper, curve)
    observed = timestamp(paper["observed_at"])
    market_date = observed.astimezone(MOSCOW).date()
    review_date = date.fromisoformat(valuation["as_of"])
    day = validate_curve(curve)
    if (timestamp(valuation["paper_observed_at"]) != observed
            or timestamp(paper["book"]["last"]) != observed
            or review_date < market_date or day != market_date):
        raise ValueError("valuation_paper_curve_date_mismatch")
    if not HEX.fullmatch(paper_hash) or not HEX.fullmatch(valuation_hash):
        raise ValueError("source_hash")
    positions = paper["book"]["positions"]
    stale = set(paper["book"]["stale_marks"])
    if not stale <= set(positions):
        raise ValueError("stale_identity")
    rows = valuation["rows"]
    tickers = [t for r in rows for t in r["tickers"]]
    if (len(tickers) != len(set(tickers)) or set(tickers) != set(positions)
            or len(rows) != len({r["issuer"] for r in rows})
            or len(rows) != valuation["summary"]["issuers"]):
        raise ValueError("valuation_paper_universe_mismatch")
    packets = packets or {}
    if set(packets)-{r["issuer"] for r in rows}:
        raise ValueError("unexpected_packet_issuer")
    out = []
    for row in rows:
        blockers = list(row.get("blockers", []))
        if (row.get("approved") is not False or row.get("eligible") is not False
                or row.get("verified_fair_value_rub") is not None):
            raise ValueError("unapproved_research_valuation_required")
        if row.get("status") != "conditional_only":
            blockers.append("existing_valuation_withheld")
        if review_date != market_date:
            blockers.append("review_date_differs_from_market_date")
        pos = None
        if len(row["tickers"]) != 1:
            blockers.append("multiple_share_classes_unreconciled")
        else:
            t = row["tickers"][0]
            pos = positions[t]
            if pos.get("issuer") != row["issuer"]:
                blockers.append("paper_position_issuer_unreconciled")
            qty = number(pos["qty"])
            if qty == 0:
                raise ValueError("zero_position")
            if qty < 0:
                blockers.append("short_position_borrow_margin_not_modeled")
            try:
                age = (observed-timestamp(pos["mark_at"])).total_seconds()
                if not 0 <= age <= 120 or pos.get("mark_fresh") is not True or t in stale:
                    blockers.append("stale_or_unsynchronized_model_mark")
            except (TypeError, KeyError, ValueError):
                blockers.append("model_mark_timestamp_unavailable")
        packet = packets.get(row["issuer"])
        if packet is None:
            blockers.append("future_terminal_cash_hypothesis_missing")
        results = []
        if not blockers:
            try:
                h,buy,sell,price,cases = validate_packet(packet,row,pos,market_date,review_date,paper_hash,valuation_hash,forward_source,forward_hash)
                results = [terminal_comparison(c,price,buy,sell,h,curve) for c in cases]
            except (ValueError, KeyError, TypeError, ArithmeticError, AttributeError) as e:
                blockers.append("terminal_packet_invalid:"+str(e)[:120])
        out.append(dict(issuer=row["issuer"], tickers=row["tickers"], status="conditional_only" if results else "withheld",
                        blockers=list(dict.fromkeys(blockers)), conditional_cases=results,
                        expected_return_pct=None, recommendation=None, approved=False, eligible=False))
    return dict(research_only=True, trading_enabled=False, market_date=market_date.isoformat(),
                reviewed_on=review_date.isoformat(), paper_observed_at=paper["observed_at"],
                paper_sha256=paper_hash, valuation_sha256=valuation_hash, curve=curve,
                horizon_matched_reference=reference_table(curve), rows=out,
                summary=dict(issuers=len(out), conditional_comparisons=sum(bool(r["conditional_cases"]) for r in out),
                             withheld=sum(not r["conditional_cases"] for r in out), verified_expected_returns=0),
                limitations=["Government zero curve is date-level only (publication time unavailable), a synthetic RUB maturity reference, not a quoted trade or a guarantee.",
                    "Reference is gross before tax and frictionless; conditional equity terminal net of explicit entry/exit fee percentages, before tax, no cash reinvestment.",
                    "Three extra return margins 3/5/8 pp are author-selected sensitivities, not a calibrated equity risk premium, Sharpe ratio or risk forecast.",
                    "Current discounted values are never used as future exit prices; future terminal hypotheses and cash distributions must be explicit and source-linked.",
                    "Model marks are not executable quotes; shorts, stale marks, ambiguous share rights and unsupported inputs withheld.",
                    "No ranking, probabilities, portfolio decision, expected return or advice; no transaction."])


def load(path):
    raw = path.read_bytes()
    return json.loads(raw), sha256(raw).hexdigest()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--valuation", type=Path, required=True)
    p.add_argument("--paper", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--packets", type=Path)
    p.add_argument("--forward-source", type=Path)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--curve", type=Path)
    g.add_argument("--fetch-curve", action="store_true")
    args = p.parse_args()
    v,vh = load(args.valuation)
    paper,ph = load(args.paper)
    try:
        c = load(args.curve)[0] if args.curve else fetch_curve(timestamp(paper["observed_at"]).astimezone(MOSCOW).date())
        packets = load(args.packets)[0] if args.packets else {}
        forward, fh = load(args.forward_source) if args.forward_source else (None,None)
        result = build(v,paper,c,ph,vh,packets,forward,fh)
    except (ValueError, KeyError, TypeError, OSError, ArithmeticError) as e:
        # A failed primary-source refresh cannot silently use a stale or synthetic rate.
        result = dict(research_only=True, trading_enabled=False, status="blocked", blocker=str(e)[:180],
                      horizon_matched_reference=[], rows=[], summary={"verified_expected_returns":0})
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
    print("OFZ HURDLE RESEARCH",result.get("summary"),result.get("blocker"))


if __name__ == "__main__":
    main()
