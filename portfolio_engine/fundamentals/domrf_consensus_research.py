"""Reviewed DOMRF consensus and near-term group earnings nowcast, no trading."""
import argparse
import hashlib
import json
from datetime import datetime
from decimal import Decimal as D
from pathlib import Path
from statistics import median

ASOF = "2026-12-26T09:21:09+00:00"
LEDGER_SHA = "29808f46efbb08a358cdb1485eb2be972a673bf47ff1ad8d75c985997eca9c6c"
ISSUER = "INN:7729355614"
SCOPE = "IFRS consolidated group net profit, RUB million"
# Facts transcribed from the issuer's public disclosures reviewed 26 December.
# HTTP 403 prevented raw HTML acquisition; these readings are not raw-byte verified.
SOURCES = {
    "consensus": {"url":"https://www.e-disclosure.ru/portal/event.aspx?eventid=AzTKIpDwj0mB-AaH07HfgSQ-B-B","published":"2026-10-26T13:31:00+03:00","message_id":"3818165","kind":"issuer_published_independent_consensus","raw_sha256":None},
    "q3": {"url":"https://e-disclosure.ru/portal/event.aspx?EventId=DzHiZY5B3E2t35bhlcPFUw-B-B","published":"2026-10-29T10:08:00+03:00","message_id":"3819705","kind":"issuer_results","raw_sha256":None},
    "m10": {"url":"https://www.e-disclosure.ru/portal/event.aspx?EventId=cLB-ALJY3aU6vHUtGrixTqw-B-B","published":"2026-11-25T09:49:00+03:00","message_id":"3829132","kind":"issuer_results","raw_sha256":None},
    "m11": {"url":"https://www.e-disclosure.ru/portal/event.aspx?eventid=wcaUZUA7y0W5psf5EZAM-CA-B-B","published":"2026-12-22T10:05:00+03:00","message_id":"3839613","kind":"issuer_results_and_management_guidance","raw_sha256":None},
    "shares": {"url":"https://www.moex.com/a9444","as_of":"2026-09-30","kind":"exchange_security_listing","raw_sha256":None},
}
CONSENSUS = (85405, 85451, 86224, 86227, 86236, 86310, 86329, 86364, 86437, 86470, 86630, 87009, 87134)
SHARES = 179_888_718
M10 = D("96854")
M11 = D("107096")
M11_PRIOR = D("78533")
MANAGEMENT_TARGET = D("117000")
Q3_REF = "e7180633f4f7f8d78d2e2f66d897d0eb3f69651b00067080c2c98a08322e88ed"
FY_REF = "b0aabace375f1bb40859b96d49c299297bcfde29253031bdc0409f1c920b20de"


def iso(value):
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        raise ValueError("timezone required")
    return dt


def evidence(row):
    if row["issuer"] != ISSUER or row["effective_period"] != "2026-09-30":
        raise ValueError("issuer or period mismatch")
    rows = [e for e in row["evidence"] if e["kind"] == "financial_historical"]
    if len(rows) != 1:
        raise ValueError("ambiguous financial evidence")
    packet = rows[0]
    if packet["unit"] != "RUB million; pct fields are percentages":
        raise ValueError("unit mismatch")
    refs = {e["period"]:e["pdf_sha256"] for e in packet["source_refs"]}
    if refs != {"2026-09-30":Q3_REF,"2025-12-31":FY_REF}:
        raise ValueError("source revision or scope mismatch")
    fields = packet["fields"]
    q3, prior = map(D, fields["group_profit"])
    owner, owner_prior = map(D, fields["owner_profit"])
    ttm = D(packet["historical_ttm"]["group_profit"])
    fy25 = ttm - q3 + prior
    if (q3, prior, owner, owner_prior, fy25) != (D(86307),D(62280),D(86183),D(62186),D(88819)):
        raise ValueError("unexpected archived anchors")
    return q3, owner, fy25, D(fields["owner_equity"][0])


def historical_consensus(q3, asof=ASOF):
    cutoff = iso(asof)
    if not iso(SOURCES["consensus"]["published"]) < iso(SOURCES["q3"]["published"]) <= cutoff:
        raise ValueError("consensus/actual chronological boundary")
    avg = D(sum(CONSENSUS))/len(CONSENSUS)
    rounded = avg.quantize(D("1"))
    return {"period":"2026-09-30","scope":SCOPE,"sample_count":len(CONSENSUS),
            "mean_mln_exact":str(avg),"published_rounded_mean_mln":str(rounded),
            "median_mln":str(median(CONSENSUS)),"range_mln":[min(CONSENSUS),max(CONSENSUS)],
            "actual_mln":str(q3),"actual_minus_published_mean_mln":str(q3-rounded),
            "surprise_pct":str((q3/rounded-1)*100),
            "in_range":min(CONSENSUS)<=q3<=max(CONSENSUS),
            "status":"historical_comparison_not_bot_prediction"}


def nowcast(q3, fy25, asof=ASOF):
    cutoff = iso(asof)
    if not iso(SOURCES["m11"]["published"]) <= cutoff < iso("2027-01-01T00:00:00+03:00"):
        raise ValueError("nowcast cannot be recreated after its vintage window")
    recent = ((M10-q3)+(M11-M10))/2
    seasonal = fy25-M11_PRIOR
    if recent <= 0 or seasonal <= 0:
        raise ValueError("invalid level")
    stress, base, upside = [M11+recent*f for f in (D(".8"),D(1),D("1.2"))]
    return {"as_of":asof,"period":"FY2026","scope":SCOPE,"status":"frozen_unfinished_period_nowcast",
            "m11_actual_mln":str(M11),"m10_actual_mln":str(M10),
            "oct_increment_mln":str(M10-q3),"nov_increment_mln":str(M11-M10),
            "seasonal_december_prior_mln":str(seasonal),
            "december_recent_mean_mln":str(recent),"december_needed_for_guidance_mln":str(MANAGEMENT_TARGET-M11),
            "fy26_seasonal_naive_mln":str(M11+seasonal),"fy26_scenarios_mln":{"stress":str(stress),"base":str(base),"upside":str(upside)},
            "illustrative_stress_fraction":"0.2","management_guidance_mln":str(MANAGEMENT_TARGET),
            "management_guidance_is_consensus":False,"event_specific_market_consensus":None,
            "evaluation_status":"future_actual_pending","calibration":None}


def report(ledger):
    rows = [row for row in ledger["rows"] if row["issuer"] == ISSUER]
    if len(rows) != 1:
        raise ValueError("duplicate or missing issuer")
    q3, owner, fy25, eq = evidence(rows[0])
    # Simple EPS bridge, not an ordinary or diluted EPS verification.
    ratio = D(1_000_000)/SHARES
    return {"research_only":True,"trading_enabled":False,"as_of":ASOF,"ticker":"DOMRF",
            "source_review_mode":"issuer_disclosure_web_transcription_and_hash_pinned_archived_financials",
            "sources":SOURCES,"sources_raw_html_verified":False,
            "archived_pdf_sha256":[Q3_REF,FY_REF],
            "consensus_history":historical_consensus(q3),
            "forward_group_profit_nowcast":nowcast(q3,fy25),
            "share_class_diagnostic":{"ordinary_shares_exchange_q3":SHARES,"q3_group_profit_per_share":str(q3*ratio),
            "q3_owner_profit_per_share":str(owner*ratio),"m11_group_profit_per_share":str(M11*ratio),
            "issuer_reported_q3_eps":"479.8","issuer_reported_m11_eps":"595.3",
            "q3_owner_equity_mln":str(eq),"group_vs_owner_diff_mln":str(q3-owner),
            "ordinary_profit_and_common_equity_verified":False,
            "regulatory_capital_verified":False,"fair_value":None},
            "limitations":["Web transcription reviewed; source HTML returned HTTP 403 to local fetch.",
                           "FY25 group profit derived only from hash-pinned TTM bridge.",
                           "Group profit and owner profit are distinct; share count and reported EPS are not common-equity rights verification.",
                           "The FY26 nowcast uses latest cumulative disclosure, not actual year-end results or price forecast.",
                           "No portfolio weights, positions, price targets, or securities orders."]}
    

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ledger",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    raw=args.ledger.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=LEDGER_SHA:
        raise ValueError("historical ledger hash mismatch")
    out=report(json.loads(raw))
    value=(json.dumps(out,ensure_ascii=False,sort_keys=True,indent=2)+"\n").encode()
    if args.output.exists() and args.output.read_bytes()!=value:
        raise ValueError("refusing to overwrite published vintage")
    if not args.output.exists():
        args.output.write_bytes(value)
    print("DOMRF",out["consensus_history"]["actual_minus_published_mean_mln"],out["forward_group_profit_nowcast"]["fy26_scenarios_mln"],"sha256",hashlib.sha256(value).hexdigest())


if __name__=="__main__":
    main()
