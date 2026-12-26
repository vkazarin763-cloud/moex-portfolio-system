from copy import deepcopy
from datetime import date
from decimal import Decimal as D
import unittest

from portfolio_engine.fundamentals.ofz_hurdle_research import (
    TENORS, build, parse_curve, reference_table, validate_curve
)

DAY=date(2026,12,25)
OBS="2026-12-25T15:53:36+00:00"
SEEN="2026-12-26T02:53:04+00:00"
PH="a"*64
VH="b"*64
FH="c"*64
I="INN:1234567890"
RATES=("13.81","13.90","14.10","14.34","15.32","16.02","16.79","17.12","17.29","17.36","17.42","17.55")


def fixture_html(day="25.12.2026"):
    return ('<input name="UniDbQuery.To" value="'+day+'"><table><tr><th>Срок до погашения, лет</th>'+
        "".join("<th>"+x+"</th>" for x in TENORS)+"</tr><tr><td>Доходность, % годовых</td>"+
        "".join("<td>"+x+"</td>" for x in RATES)+"</tr></table>").encode()


def base():
    c=parse_curve(fixture_html(),DAY,SEEN)
    p=dict(research_only=True,trading_enabled=False,observed_at=OBS,book=dict(last=OBS,stale_marks=[],
        positions={"TEST":dict(issuer=I,qty=1,mark="100",mark_at=OBS,mark_fresh=True)}))
    v=dict(research_only=True,trading_enabled=False,as_of=DAY.isoformat(),paper_observed_at=OBS,
        summary={"issuers":1},rows=[dict(issuer=I,tickers=["TEST"],status="conditional_only",blockers=[],
          verified_fair_value_rub=None,approved=False,eligible=False,conditional_scenarios=[{"conditional_value_per_ordinary_share_rub":"999"}])])
    packet=dict(research_only=True,trading_enabled=False,currency="RUB",basis="nominal_before_tax_cash_distributions_not_reinvested",
        status="explicit_terminal_hypotheses_not_forecast",as_of=DAY.isoformat(),issuer=I,ticker="TEST",
        paper_sha256=PH,valuation_sha256=VH,forward_model_source_sha256=FH,
        exit_basis="future_exit_hypothesis_not_current_present_value",probabilities=None,model_mark_rub_per_share="100",
        horizon_years=1,exit_date="2027-12-25",entry_fee_pct="0.10",exit_fee_pct="0.28",cases=[
            dict(case=k,status="explicit_hypothesis_not_forecast",rationale="Synthetic unit test",
                exit_price_rub_per_share=x,cumulative_cash_distributions_rub_per_share="5")
            for k,x in zip(("downside","base","upside"),("80","130","150"))])
    f=dict(research_only=True,trading_enabled=False,as_of=DAY.isoformat(),rows=[dict(issuer=I,tickers=["TEST"])])
    return v,p,c,packet,f


class OfzHurdleTests(unittest.TestCase):
    def results(self, v,p,c,packet=None,f=None):
        return build(v,p,c,PH,VH,{I:packet} if packet else None,f,FH if f else None)

    def test_exact_primary_curve_and_hurdles(self):
        c=parse_curve(fixture_html(),DAY,SEEN)
        self.assertEqual(validate_curve(c),DAY)
        rs={r["horizon_years"]:r for r in reference_table(c)}
        self.assertEqual(rs[1]["government_zero_yield_pct"],"14.3400")
        self.assertEqual(rs[1]["hurdle_sensitivities"][1]["hurdle_annual_pct"],"19.3400")
        self.assertEqual(rs[3]["hurdle_sensitivities"][1]["hurdle_annual_pct"],"21.0200")
        self.assertEqual(rs[3]["hurdle_sensitivities"][1]["required_net_terminal_multiplier"],
                         str((D("1.2102")**3).quantize(D("0.0001"))))

    def test_curve_exact_date_and_digest(self):
        with self.assertRaisesRegex(ValueError,"date_mismatch"):
            parse_curve(fixture_html("24.12.2026"),DAY,SEEN)
        c=parse_curve(fixture_html(),DAY,SEEN)
        c["yield_pct"]["1.00"]="1"
        with self.assertRaisesRegex(ValueError,"table_digest"):
            validate_curve(c)
        with self.assertRaisesRegex(ValueError,"before_observation"):
            parse_curve(fixture_html(),DAY,"2026-12-24T00:00:00+00:00")

    def test_no_terminal_cash_packet_never_uses_present_value(self):
        v,p,c,packet,f=base()
        r=self.results(v,p,c)
        self.assertEqual(r["summary"]["conditional_comparisons"],0)
        self.assertIn("future_terminal_cash_hypothesis_missing",r["rows"][0]["blockers"])
        self.assertEqual(r["rows"][0]["conditional_cases"],[])
        self.assertIsNone(r["rows"][0]["expected_return_pct"])

    def test_conditional_math_with_fees_no_reinvestment(self):
        v,p,c,packet,f=base()
        r=self.results(v,p,c,packet,f)
        self.assertEqual(r["summary"]["conditional_comparisons"],1)
        self.assertEqual(r["summary"]["verified_expected_returns"],0)
        mid=r["rows"][0]["conditional_cases"][1]
        ending=D("130")*D("0.9972")+5
        ret=((ending/D("100.1"))-1)*100
        self.assertEqual(D(mid["conditional_terminal_cash_rub_per_share"]),ending)
        self.assertEqual(D(mid["conditional_annualized_return_pct"]),ret.quantize(D("0.0001")))
        self.assertEqual(D(mid["annual_excess_over_risk_hurdle_pp"][1]["excess_pp"]),
                         (ret-D("19.34")).quantize(D("0.0001")))
        self.assertIsNone(r["rows"][0]["recommendation"])

    def test_three_year_annualized_not_total(self):
        v,p,c,packet,f=base()
        packet["horizon_years"]=3
        packet["exit_date"]="2029-12-25"
        mid=self.results(v,p,c,packet,f)["rows"][0]["conditional_cases"][1]
        self.assertGreater(D(mid["conditional_total_return_pct"]),D(mid["conditional_annualized_return_pct"]))
        self.assertEqual(mid["reference_annual_pct"],"16.0200")

    def test_mismatch_and_future_scope_withheld(self):
        for key,value in [
            ("currency","USD"),("horizon_years",4),("exit_date","2027-12-24"),
            ("model_mark_rub_per_share","999"),("paper_sha256",VH),("entry_fee_pct","-1"),
            ("exit_basis","current_present_value"),("probabilities",[.3,.4,.3]),
            ("forward_model_source_sha256","d"*64)]:
            v,p,c,packet,f=base()
            packet[key]=value
            r=self.results(v,p,c,packet,f)
            self.assertEqual(r["summary"]["conditional_comparisons"],0,key)
            self.assertTrue(any(x.startswith("terminal_packet_invalid") for x in r["rows"][0]["blockers"]),key)
        v,p,c,packet,f=base()
        r=self.results(v,p,c,packet)
        self.assertEqual(r["summary"]["conditional_comparisons"],0)
        v,p,c,packet,f=base()
        f["as_of"]="2026-12-26"
        self.assertEqual(self.results(v,p,c,packet,f)["summary"]["conditional_comparisons"],0)

    def test_stale_short_and_valuation_blocked(self):
        for k,value in [("qty",-1),("mark_fresh",False),("mark_at","2026-12-25T15:50:00+00:00"),
                         ("issuer","INN:9999999999")]:
            v,p,c,packet,f=base()
            p["book"]["positions"]["TEST"][k]=value
            self.assertEqual(self.results(v,p,c,packet,f)["summary"]["conditional_comparisons"],0,k)
        v,p,c,packet,f=base()
        v["rows"][0]["status"]="withheld"
        self.assertEqual(self.results(v,p,c,packet,f)["summary"]["conditional_comparisons"],0)
        v,p,c,packet,f=base()
        v["as_of"]="2026-12-26"
        self.assertEqual(self.results(v,p,c,packet,f)["summary"]["conditional_comparisons"],0)

    def test_mixed_snapshot_and_trading_inputs_rejected(self):
        v,p,c,packet,f=base()
        p["trading_enabled"]=True
        with self.assertRaisesRegex(ValueError,"paper_only"):
            self.results(v,p,c)
        v,p,c,packet,f=base()
        v["paper_observed_at"]="2026-12-25T15:53:35+00:00"
        with self.assertRaisesRegex(ValueError,"date_mismatch"):
            self.results(v,p,c)
