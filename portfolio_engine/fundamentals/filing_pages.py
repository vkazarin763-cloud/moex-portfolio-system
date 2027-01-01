"""Historical source review. No forecast, independent opinion or eligibility."""
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path

SOURCE = Path(__file__).parents[1]/"data/filing-pages-20261231.json"
PIN = "74bdd36fb7acf48edae3d812e513d147f6623ca50d29b6d9db07aae2facd6c23"


def ledger():
    raw = SOURCE.read_bytes()
    if sha256(raw).hexdigest() != PIN:
        raise ValueError("source revision")
    d = json.loads(raw)
    for row in d["rows"]:
        for m in row["metrics"]:
            pct = Decimal(100)*(m["current"]-m["prior"])/m["prior"]
            if pct.quantize(Decimal("0.01")) != Decimal(m["change_pct"]):
                raise ValueError("comparison")
    return d


# Later context only. Anchor hashes identify the older document reviewed above.
# HTML captures and numerical anchor checks: Actions 53206503692 job 164765334057.
# This conservative packet cutoff is NOT the original publication/availability.
CONTEXT_AT = "2027-01-01T22:05:16+00:00"


def later_context(row, cutoff):
    if cutoff < datetime.fromisoformat(CONTEXT_AT):
        return None
    notes = {
        ("YDEX", "fe165824b6ca1905391fc560839a59cc43b8cd5efabd42730c7900759182e4ed"): dict(
            url="https://ir.yandex.ru/financial-releases?report=q3&year=2026",
            html_sha256="16cfcb359ceb36a08940687d9e491d815be951963a6c199b583d85dbb2204e94",
            captured_at="2027-01-01T22:04:06.836457+00:00", published="2026-10-29",
            scope="Yandex group unaudited IFRS release with adjusted management measures",
            quarter=dict(revenue=410.6, revenue_prior=366.1, profit=42.5, profit_prior=34.6,
                         adjusted_ebitda=87.8, adjusted_ebitda_prior=78.1,
                         adjusted_profit=45.9, adjusted_profit_prior=44.7),
            nine_months=dict(revenue=1169.6, investments=115),
            at_period_end=dict(cash_equivalents_and_short_deposits=318.2,
                               adjusted_net_debt_to_adjusted_ltm_ebitda_x=0.005),
            pending="CFO and investment reconciliation, subsequent guidance and disruptions"),
        ("HNFG", "90450b472a7169edf865188a161d4dd4e9eb5b892e4defba2bc67b53e7fcf82a"): dict(
            url="https://ir.henderson.ru/press-releases/tpost/049ci4a3t1-henderson-v-3-kvartale-2026-prodemonstri?amp=true",
            html_sha256="6057a5a3e546ec2121c1b658472dc612ed51a1b4edfe905339b63d1ed3cb1606",
            captured_at="2027-01-01T22:04:08.236021+00:00", published="2026-10-15",
            scope="ООО ТАМИ И КО, preliminary HENDERSON operating release including VAT",
            quarter=dict(sales_including_vat=7.2, sales_yoy_pct=5.0, own_sales_yoy_pct=7.6,
                         own_traffic_yoy_pct=7.3, own_units_yoy_pct=10.4, marketplace_yoy_pct=-13.6),
            pending="VAT and perimeter bridge to IFRS, margins, inventory and cash"),
        ("MRKP", "00dce4916631c3a2f651a2d36e4c532beb8416ec6eee887ec8c49913191faf2d"): dict(
            url="https://e-disclosure.ru/portal/event.aspx?EventId=66I-A8gQdn06X8sWXzZMjOA-B-B",
            html_sha256=None, captured_at=None, published="2026-11-26", message_clock_zone_unknown="11:55",
            scope="Россети Центр и Приволжье issuer message on unaudited consolidated IFRS, indexed text",
            nine_months=dict(revenue=124.7, revenue_yoy_pct=7.5, profit=21.3, profit_yoy_pct=26,
                             ebitda=44.1, ebitda_yoy_pct=13.4, transmission=115.8,
                             transmission_prior=106.7, operating_expenses=98.3, opex_yoy_pct=5.5),
            pending="Original bytes, tariff and loss costs, capex, CFO and debt"),
    }
    note = notes.get((row["ticker"], row["pdf_sha256"]))
    if note:
        return dict(**note, observed_at=CONTEXT_AT, period_end="2026-09-30",
                    comparison_end="2025-09-30", money_unit="RUB_billion",
                    diagnostic_only=True, current=False, gate_pass=False, execution_allowed=False)


def review(pair, ticker, document, cutoff):
    if not pair or cutoff < datetime.fromisoformat(document["observed_at"]):
        return None
    row = next((r for r in document["rows"] if r["ticker"] == ticker),None)
    if not row:
        return None
    from .filing_pairs import record_revision
    packet, source = pair["packet"], pair["source"]
    if (packet["ticker"] != ticker or pair["packet_sha256"] != record_revision(packet)
            or source["diagnostic_only"] is not True or source["url"] != row["source_url"]
            or source["period_end"] != row["period_end"] or len(packet["facts"]) != 2):
        return None
    for fact in packet["facts"]:
        data = fact["data"]
        for obj in (source,packet,data):
            for field in ("scope","comparison_end","ticker"):
                if field in obj and obj[field] != row[field]:
                    return None
        if (data["pdf_sha256"] != row["pdf_sha256"] or data["source_url"] != row["source_url"]
                or data["period_end"] != row["period_end"] or data["unit"] != "million RUB"):
            return None
        # Different lines (CFO, profit vs attributable profit) are not interchangeable.
        for m in row["metrics"]:
            if data["metric"] == m["name"]:
                factor = 1000 if row["unit"] == "RUB_thousand" else 1
                if any(Decimal(data[k])*factor != m[k] for k in ("current","prior")):
                    return None
    return dict(status="historical_document_review_only",observed_at=document["observed_at"],
                page_facts=row,later_context=later_context(row, cutoff),
                route="lender_margin_and_credit_losses" if ticker=="ZAYM"
                else "verify_scope_and_recurring_income",independent_review=False,
                current=False,execution_allowed=False,gate_pass=False)


if __name__ == "__main__":
    data = ledger()
    print(json.dumps(dict(historical_documents=len(data["rows"]),
                     comparisons=sum(len(r["metrics"]) for r in data["rows"]),
                     eligible=0,verified_valuations=0)))
