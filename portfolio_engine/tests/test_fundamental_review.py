import unittest

from portfolio_engine.fundamentals.fundamental_review import build_packets,validate_response,review_with_fallback

def rows():
    return [dict(instrument="TEST",reporting_year=y,reporting_basis="IFRS",
                 source_sha256="a"*64,source_url="https://example.com/report.pdf",retrieved_at="2026-12-19T10:00:00+00:00",
                 currency="RUB",measurement_unit="million",metrics={"revenue":200+i*50,"net_income":20-i*5,
                 "total_assets":100,"equity":60,"total_debt":30,"operating_cash_flow":25},
                 review_status="verified_ifrs_sector_model_required",extraction_method="automatic",
                 eligible_for_quality_ranking=False,ranking_excluded_reason="mixed sector")
            for i,y in enumerate((2024,2025))]

class FundamentalReviewTests(unittest.TestCase):
    def test_limitations_and_strict_ids(self):
        packets=build_packets(rows())
        result=validate_response({"reviews":[{"instrument":"TEST","positive_fact_ids":["TEST_revenue_change"],
                       "negative_fact_ids":["TEST_net_income_change"]}]},packets)
        self.assertIn("mixed sector",result[0]["limitations"])
        self.assertEqual(result[0]["positive_facts"][0]["change_pct"],"25.00")
        with self.assertRaises(ValueError):
            validate_response({"reviews":[{"instrument":"TEST","positive_fact_ids":["TEST_net_income_change"],
                        "negative_fact_ids":[]}]},packets)
        with self.assertRaises(ValueError):
            validate_response({"reviews":[{"instrument":"TEST","positive_fact_ids":[],
                        "negative_fact_ids":[],"order":"buy"}]},packets)

    def test_fallback_only_on_failed_validation(self):
        packets=build_packets(rows())
        def invalid(_): return {"reviews":[]},"primary"
        def valid(_): return {"reviews":[{"instrument":"TEST","positive_fact_ids":[],"negative_fact_ids":[]}]},"fallback"
        result=review_with_fallback(packets,(("groq",invalid),("gigachat",valid)))
        self.assertEqual(result["provider"],"gigachat")
        self.assertFalse(result["trading_enabled"])
