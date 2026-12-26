import copy
import unittest
from decimal import Decimal as D
from portfolio_engine.fundamentals import domrf_consensus_research as m

def fixture():
    return {"rows":[{"issuer":m.ISSUER,"effective_period":"2026-09-30","evidence":[{
      "kind":"financial_historical","unit":"RUB million; pct fields are percentages",
      "source_refs":[{"period":"2026-09-30","pdf_sha256":m.Q3_REF},{"period":"2025-12-31","pdf_sha256":m.FY_REF}],
      "fields":{"group_profit":["86307","62280"],"owner_profit":["86183","62186"],"owner_equity":["505013"]},
      "historical_ttm":{"group_profit":"112846"}}]}]}

class DOMRFTests(unittest.TestCase):
    def test_exact_historical_comparison(self):
        r=m.report(fixture())["consensus_history"]
        self.assertEqual((r["sample_count"],r["published_rounded_mean_mln"],r["actual_minus_published_mean_mln"]),(13,"86325","-18"))
        self.assertTrue(r["in_range"])
        self.assertEqual(r["status"],"historical_comparison_not_bot_prediction")

    def test_frozen_nowcast(self):
        r=m.report(fixture())["forward_group_profit_nowcast"]
        self.assertEqual(r["oct_increment_mln"],"10547")
        self.assertEqual(r["nov_increment_mln"],"10242")
        self.assertEqual(r["fy26_scenarios_mln"]["base"],"117490.5")
        self.assertEqual(r["fy26_seasonal_naive_mln"],"117382")
        self.assertFalse(r["management_guidance_is_consensus"])
        self.assertIsNone(r["event_specific_market_consensus"])

    def test_share_bridge_and_safety(self):
        r=m.report(fixture())
        s=r["share_class_diagnostic"]
        self.assertEqual(s["group_vs_owner_diff_mln"],"124")
        self.assertEqual(D(s["q3_group_profit_per_share"]).quantize(D(".1")),D("479.8"))
        self.assertNotEqual(s["q3_group_profit_per_share"],s["q3_owner_profit_per_share"])
        self.assertFalse(s["ordinary_profit_and_common_equity_verified"])
        self.assertFalse(r["trading_enabled"])
        self.assertIsNone(s["fair_value"])

    def test_wrong_ledger_source(self):
        f=fixture()
        f["rows"][0]["evidence"][0]["source_refs"][0]["pdf_sha256"]="wrong"
        with self.assertRaises(ValueError): m.report(f)

    def test_wrong_currency(self):
        f=fixture();f["rows"][0]["evidence"][0]["unit"]="USD million"
        with self.assertRaises(ValueError): m.report(f)

    def test_future_or_post_period(self):
        with self.assertRaises(ValueError):m.nowcast(D(86307),D(88819),"2026-12-21T00:00:00+00:00")
        with self.assertRaises(ValueError):m.nowcast(D(86307),D(88819),"2027-01-01T00:00:00+00:00")
        with self.assertRaises(ValueError):m.historical_consensus(D(86307),"2026-10-26T14:00:00+03:00")

    def test_duplicate_issuer(self):
        f=fixture();f["rows"].append(copy.deepcopy(f["rows"][0]))
        with self.assertRaises(ValueError):m.report(f)

if __name__=="__main__": unittest.main()
