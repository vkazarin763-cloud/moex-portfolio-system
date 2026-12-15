import unittest
from unittest.mock import patch

from research.carver_moex.research_pipeline import run_research_pipeline


class ResearchPipelineTests(unittest.TestCase):
    def test_selects_then_audits_each_contract_without_strategy_claims(self):
        universe = {
            "selected": [
                {"secid": "SiZ6", "turnover_rub": 1000},
                {"secid": "GDZ6", "turnover_rub": 900},
            ],
            "rejected_counts": {},
        }
        bars = [
            {"begin": "2026-01-05", "open": 10, "close": 11,
             "high": 12, "low": 9, "volume": 100}
        ]
        seen = []

        def fetcher(ticker, start, end):
            seen.append((ticker, start, end))
            return bars

        with patch(
            "research.carver_moex.research_pipeline.select_liquid_contracts",
            return_value=universe,
        ):
            result = run_research_pipeline(
                "2026-01-01", "2026-12-14",
                selector_kwargs={"now": None, "session": object()},
                candle_fetcher=fetcher,
            )
        self.assertEqual([x[0] for x in seen], ["SiZ6", "GDZ6"])
        self.assertEqual(len(result["contract_history_audits"]), 2)
        self.assertIn("not a continuous futures history", " ".join(result["research_warnings"]))
        self.assertNotIn("strategy_returns", result)


if __name__ == "__main__":
    unittest.main()
