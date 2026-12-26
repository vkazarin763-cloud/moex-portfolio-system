import copy
import json
import sys
import unittest
from pathlib import Path
from portfolio_engine.paper.candidate_relative_report import inspect

NOW="2026-12-26T12:00:00+00:00"
END="2027-12-26T12:00:00+00:00"
def scenario(values):
    return dict(as_of=NOW,horizon_end=END,return_basis="RUB_nominal_total_return_pct",returns=values)
def position(t,i,s,returns,**extra):
    return dict(ticker=t,issuer=i,sector=s,evidence_status="synthetic_reviewed",
                quote_fresh=True,delayed=False,quote_at=NOW,bid="100",ask="100.1",
                daily_turnover_rub="5000000",**scenario(returns),**extra)
def fixture():
    return dict(research_only=True,trading_enabled=False,kind="synthetic_fixture",as_of=NOW,
        horizon_end=END,nav="100000",policy=dict(one_way_max_pct_nav="3",
        max_fraction_daily_turnover=".01",sector_cap_pct="25",issuer_cap_pct="10",
        max_gross_pct="100",extra_hurdle_pp="3",min_improvement_pp="2",
        buy_fee_pct=".03",sell_fee_pct=".31",exit_fee_pct=".31",extra_slippage_pct=".1"),
        benchmarks=dict(cash=scenario(["0","0","0"]),ofz=scenario(["12","13","14"])),
        held=[position("TEST_LONG","A","power",["3","6","9"],weight_pct_nav="8"),
              position("TEST_SHORT","B","metal",["1","2","3"],weight_pct_nav="-3")],
        candidates=[position("TEST_CAND","C","software",["24","30","45"])])
def rows(p):
    return inspect(p)["comparisons"]
class Relative(unittest.TestCase):
    def test_candidate(self):
        r=inspect(fixture())
        self.assertEqual(r["conditional_candidates"],1)
        self.assertEqual(r["comparisons"][0]["one_way_budget_ceiling_pct_nav"],"3.0000")
        self.assertEqual(r["comparisons"][0]["model_cost_pct"],"0.9500")
        self.assertEqual(r["comparisons"][1]["reasons"],["short_frozen"])
        self.assertFalse(r["weight_changes"]); self.assertFalse(r["execution_allowed"])
        self.assertEqual(r["orders"],[])
    def test_real_blocked(self):
        p=fixture();p["kind"]="real";self.assertEqual(inspect(p)["conditional_candidates"],0)
    def test_live_disabled(self):
        p=fixture();p["trading_enabled"]=True
        with self.assertRaises(ValueError): inspect(p)
    def test_uncertainty(self):
        p=fixture();p["held"][0]["returns"]=["3","6","23"]
        self.assertEqual(rows(p)[0]["reasons"],["uncertainty_or_cost"])
    def test_hurdle(self):
        p=fixture();p["benchmarks"]["ofz"]["returns"]=["24","25","26"]
        self.assertEqual(rows(p)[0]["reasons"],["cash_ofz_hurdle"])
    def test_quote(self):
        p=fixture();p["candidates"][0]["quote_at"]="2026-12-26T11:57:59+00:00"
        self.assertEqual(rows(p)[0]["reasons"],["stale_or_future_quote"])
    def test_liquidity(self):
        p=fixture();p["candidates"][0]["daily_turnover_rub"]="1000"
        self.assertEqual(rows(p)[0]["one_way_budget_ceiling_pct_nav"],"0.0100")
    def test_wide_spread(self):
        p=fixture();p["candidates"][0]["ask"]="101"
        self.assertEqual(rows(p)[0]["reasons"],["wide_spread"])
    def test_cap(self):
        p=fixture();p["held"].append(position("TEST_HOLD","C","software",["3","6","9"],weight_pct_nav="10"))
        self.assertEqual(next(r for r in rows(p) if r["held"]=="TEST_LONG")["reasons"],["no_capacity"])
    def test_horizon(self):
        p=fixture();p["candidates"][0]["horizon_end"]="2028-12-26T12:00:00+00:00"
        self.assertEqual(rows(p)[0]["reasons"],["basis_or_horizon"])
    def test_duplicate(self):
        p=fixture();p["candidates"].append(copy.deepcopy(p["held"][0]))
        with self.assertRaises(ValueError):inspect(p)
    def test_reproducibility(self):
        p=fixture(); original=copy.deepcopy(p)
        self.assertEqual(inspect(p),inspect(p));self.assertEqual(p,original)
    def test_nonfinite(self):
        p=fixture();p["candidates"][0]["bid"]="NaN"
        self.assertEqual(rows(p)[0]["reasons"],["nonfinite"])
    def test_insufficient_evidence(self):
        p=fixture();p["candidates"][0]["evidence_status"]="unverified"
        self.assertEqual(rows(p)[0]["reasons"],["insufficient_evidence"])
if __name__=="__main__":
    if len(sys.argv)==2:
        Path(sys.argv[1]).write_text(json.dumps(fixture()))
    else: unittest.main()
