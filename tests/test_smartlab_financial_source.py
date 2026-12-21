import unittest
from portfolio_engine.fundamentals.smartlab_financial_source import normalize

class SmartlabTests(unittest.TestCase):
    def row(self, **changes):
        return dict(ticker="GAZP", period="FY2025", standard="IFRS",
                    currency="RUB", unit="billion RUB", field="fcf",
                    value="-1.25", source_url="https://smart-lab.ru/q/GAZP/f/",
                    retrieved_at="2026-12-20", **{}) | changes

    def test_negative_and_units(self):
        result = normalize(self.row())
        self.assertEqual(result["value_rub"], "-1250000000.00")
        self.assertFalse(result["eligible_for_valuation"])
        self.assertEqual(result["status"], "secondary_unverified")

    def test_invalid_metadata(self):
        for changes in ({"period": ""}, {"unit": "unknown"}, {"ticker": "OTHER"},
                        {"value": "NaN"}, {"standard": "unknown"},
                        {"source_url": "https://example.com/"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                normalize(self.row(**changes))

if __name__ == "__main__":
    unittest.main()
