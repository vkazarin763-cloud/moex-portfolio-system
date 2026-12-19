import unittest
from datetime import datetime, timezone
from decimal import Decimal as D

from portfolio_engine.downside_screen import DownsideSnapshot, assess_downside


NOW = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)


def snapshot(**overrides):
    values = dict(
        secid="TEST", observed_at=NOW, price=D("90"), peak_20d=D("100"),
        return_5d_pct=D("-4"), return_20d_pct=D("-12"),
        benchmark_return_20d_pct=D("-3"), volume_ratio_20d=D("1.6"),
        spread_pct=D("0.3"), quote_age_seconds=30,
        negative_fundamental_evidence=True, negative_news_catalyst=False,
        positive_counter_catalyst=False,
    )
    values.update(overrides)
    return DownsideSnapshot(**values)


class DownsideScreenTests(unittest.TestCase):
    def test_confirmed_fundamental_downtrend_is_research_candidate(self):
        result = assess_downside(snapshot())
        self.assertTrue(result.eligible_for_research)
        self.assertGreaterEqual(result.score, D("60"))
        self.assertIn("negative_fundamental_evidence", result.reasons)

    def test_drawdown_alone_is_not_enough(self):
        result = assess_downside(snapshot(
            negative_fundamental_evidence=False,
            negative_news_catalyst=False,
        ))
        self.assertFalse(result.eligible_for_research)
        self.assertIn("no_fundamental_or_news_catalyst", result.exclusions)

    def test_positive_counter_catalyst_blocks_candidate(self):
        result = assess_downside(snapshot(positive_counter_catalyst=True))
        self.assertFalse(result.eligible_for_research)
        self.assertIn("positive_counter_catalyst_present", result.exclusions)

    def test_stale_quote_blocks_candidate(self):
        result = assess_downside(snapshot(quote_age_seconds=181))
        self.assertFalse(result.eligible_for_research)
        self.assertIn("stale_quote", result.exclusions)

    def test_wide_spread_blocks_candidate(self):
        result = assess_downside(snapshot(spread_pct=D("2.0")))
        self.assertFalse(result.eligible_for_research)
        self.assertIn("spread_too_wide", result.exclusions)

    def test_missing_relative_weakness_blocks_candidate(self):
        result = assess_downside(snapshot(benchmark_return_20d_pct=D("-15")))
        self.assertFalse(result.eligible_for_research)
        self.assertIn("no_material_relative_weakness", result.exclusions)

    def test_invalid_naive_timestamp_rejected(self):
        with self.assertRaises(ValueError):
            snapshot(observed_at=datetime(2026, 12, 18, 12))


if __name__ == "__main__":
    unittest.main()
