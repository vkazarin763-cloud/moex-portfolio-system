"""Research-only contract. Synthetic checks never enter public observations."""
from datetime import datetime, timezone, timedelta
from pathlib import Path
import json
import unittest
from portfolio_engine.fundamentals.portfolio_readiness import cycle
from portfolio_engine.paper.strategy import research_check
from portfolio_engine.tests import test_paper


class LinkedCycle(unittest.TestCase):
    def setUp(self):
        root=Path("docs/portfolio/data")
        self.models=json.loads((root/"public-models.json").read_text())
        self.state=dict(progress=json.loads((root/"reprocessed.json").read_text()),index=[])
        self.now=datetime.fromisoformat(self.models["market_observed_at"])+timedelta(minutes=1)

    def test_partial_refresh_no_promotion(self):
        r=cycle(self.state,self.models,self.now)
        self.assertEqual(r["counts"]["scenarios"],16)
        self.assertEqual(r["counts"]["repricings"],48)
        self.assertEqual(r["counts"]["reviewed_returns"],0)
        self.assertEqual(r["counts"]["annual_forecasts"],1)
        self.assertEqual(r["counts"]["macro_translations"],2)
        self.assertEqual(r["counts"]["verified_valuations"],0)
        self.assertEqual(r["unmapped"],["VEON-RX"])
        first=next(iter(self.state["progress"].values()))
        first["issues"].append("new conflict")
        changed=cycle(self.state,self.models,self.now+timedelta(days=2),previous=r)
        self.assertEqual(changed["counts"]["cached"],216)
        self.assertIsNone(changed["macro"])
        self.assertEqual(changed["counts"]["macro_translations"],0)
        self.assertEqual(changed["blocks"]["macro_or_listing_stale"],259)

    def test_reject_cross_issuer_and_approval(self):
        first=next(iter(self.state["progress"].values()))
        first["approved"]=True
        with self.assertRaisesRegex(ValueError,"promotion"):
            cycle(self.state,self.models,self.now)
        first.update(approved=False,ticker="INVALID")
        with self.assertRaisesRegex(ValueError,"identity"):
            cycle(self.state,self.models,self.now)

    def test_duplicate_and_future(self):
        docs=self.state["progress"]
        sample=next(r for r in docs.values() if not r["issues"] and r["observations"])
        self.state["progress"]={"original":sample,"duplicate":sample}
        result=cycle(self.state,self.models,self.now)
        self.assertEqual(result["counts"]["normalized_documents"],1)
        sample["source"]["retrieved_at"]=(self.now+timedelta(days=1)).isoformat()
        result=cycle(self.state,self.models,self.now)
        self.assertEqual(result["counts"]["normalized_documents"],0)

    def test_verified_return_contract(self):
        f=test_paper.Paper()
        f.setUp()
        def check():
            return research_check("SBER",f.row["issuer_key"],f.market["quotes"],f.inputs["rows"],f.news,f.now)
        self.assertEqual(check(),dict(blocked=[],expected_return="0.4"))
        f.row["valuation_verified"]=False
        self.assertIsNone(check()["expected_return"])
        f.news["watch"]=["SBER"]
        self.assertIn("news_review",check()["blocked"])

    def test_driver_bridges_and_revision(self):
        report=cycle(self.state,self.models,self.now)
        projections={r["tickers"][0]:r["analysis"]["projection"] for r in report["issuers"].values()
                     if "projection" in r["analysis"]}
        self.assertEqual(set(projections),set("NVTK X5 SBER PHOR PLZL MTSS RTKM".split()))
        self.assertTrue(all(not p["eligible"] and p["outstanding"] is None for p in projections.values()))
        self.assertEqual(projections["PLZL"]["ordinary_minus_exchange"],"0.06")
        self.assertEqual(projections["X5"]["gap"],25575922)
        self.assertEqual(projections["X5"]["cases"][1]["projected"]["residual"],65084)
        self.assertEqual(projections["MTSS"]["ttm"]["oibda"],309.8)
        self.assertEqual(projections["SBER"]["cases"][1]["projected"]["closing_book"],440.3425)
        self.assertEqual(projections["SBER"]["calendar_2027"]["break_even_average_earning_asset_growth_pct"],"10.00")
        self.assertEqual(projections["NVTK"]["realized_price_sensitivity"][1]["projected"]["normalized_attributable_profit_ex_fx"],185.985)
        self.assertEqual(projections["NVTK"]["cases"][1]["projected"]["residual"],314.334)
        self.assertEqual(projections["PHOR"]["annual_proxy_minus_issuer_fcf"],4390)
        record=next(v for v in self.state["progress"].values() if v["ticker"]=="NVTK" and v["year"]==2025)
        record["observations"]["cfo"]["value"]+=1
        updated=cycle(self.state,self.models,self.now,previous=report)
        self.assertEqual(updated["counts"]["cached"],216)
        self.assertEqual(updated["issuers"][record["issuer"]]["analysis"]["projection"]["cases"],[])
        self.assertEqual(updated["counts"]["complete_forecasts"],0)

    def test_primary_economics(self):
        from portfolio_engine.fundamentals.annual_cash_forecast import economic_bridge
        report=cycle(self.state,self.models,self.now)
        analyses={r["tickers"][0]:r["analysis"] for r in report["issuers"].values() if "economics" in r["analysis"]}
        e={t:r["economics"] for t,r in analyses.items()}
        self.assertEqual(len(e),7)
        self.assertTrue(all(len(x["cases"])==3 and x["fair_value"] is None and not x["eligible"] for x in e.values()))
        self.assertEqual(e["PHOR"]["historical_wc"],-72699)
        self.assertEqual(e["PHOR"]["historical_after_financing"],-59754)
        self.assertEqual(e["PHOR"]["cases"][1]["projected"]["after_financing"],-14061.5)
        self.assertEqual(e["RTKM"]["reconciled_net"],740.515)
        self.assertEqual(e["RTKM"]["net_ex_lease"],563.494)
        self.assertEqual(e["MTSS"]["ttm_pbt_ex_sale"],76051.967)
        self.assertEqual(e["SBER"]["capital_buffer_to_target_pp"],0.4)
        self.assertEqual(e["PLZL"]["cases"][0]["projected"]["inventory_cash_use"],520)
        self.assertEqual(e["NVTK"]["cases"][1]["projected"]["cash_after_capex_fx_share_1"],314.334)
        x=e["X5"]
        self.assertEqual(x["historical_wc_neutral"],11308)
        self.assertFalse(x["sensitivity"]["approved"])
        for c in x["sensitivity"]["cases"]:
            self.assertAlmostEqual(c["per_june_share_rub"],c["conditional_equity_million_rub"]*1e6/245981180,delta=.006)
        for t,field in [("X5","own"),("PHOR","payables")]:
            facts=e[t]["inputs"]
            if t=="X5":
                facts[field]+=1
            else:
                facts[field][1]+=1
            with self.assertRaisesRegex(ValueError,"Inconsistent primary"):
                economic_bridge(t,analyses[t]["projection"],facts)

    def test_preliminary_observation_without_valuation(self):
        from portfolio_engine.fundamentals.portfolio_readiness import preliminary_observation
        report=cycle(self.state,self.models,self.now)
        observations={r["tickers"][0]:r["preliminary"] for r in report["issuers"].values()}
        self.assertEqual(observations["X5"]["business_trend"],"improving")
        self.assertEqual(observations["PHOR"]["business_trend"],"mixed")
        self.assertIsNone(observations["NVTK"]["business_trend"])
        self.assertEqual(observations["SBER"]["status"],"provisional_source")
        self.assertTrue(all(not r["eligible"] and r["direction"] is None and r["weight"] is None
                            for r in observations.values()))
        self.assertEqual(report["counts"]["reviewed_returns"],0)
        self.assertFalse(report["preliminary_observation"]["orders_enabled"])
        x=next(c for c in self.models["rows"] if c["ticker"]=="X5")
        stale=preliminary_observation(x,[],self.now+timedelta(days=365))
        self.assertEqual(stale["status"],"insufficient")
        import copy
        changed=copy.deepcopy(x)
        changed["financial_facts"][1]["source_url"]="https://example.invalid/another"
        conflict=preliminary_observation(changed,[],self.now)
        self.assertIsNone(conflict["business_trend"])
        self.assertIn("ambiguous_comparison",conflict["limitations"])
