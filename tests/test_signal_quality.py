import unittest

from signal_hub.signal_quality import calculate_signal_quality_score


class SignalQualityScoreTests(unittest.TestCase):
    def test_full_evidence_scores_one_hundred(self):
        candidate = {
            "technical_confirmation": {
                "h1_confirmed": True,
                "trend_confirmed": True,
                "liquidity_metrics": {"spread_pct": 0.0, "active_h1_ratio": 1.0},
            },
            "trade_plan": {"quote_age_seconds": 0, "reward_risk": [1.5, 2.0, 3.0],
                           "cost_analysis": {"available": True, "tp1_net_positive": True,
                                             "net_reward_risk": [1.0, 1.5, 2.0]}},
            "market_context": {"reliable": True, "aligned": True},
        }
        review = {"analyst_support_count": 2}
        result = calculate_signal_quality_score(candidate, review)
        self.assertEqual(result["score"], 100)
        self.assertEqual(result["version"], "quality-v1")
        self.assertEqual(result["components"]["trade_plan_net_reward_risk_after_costs"], 12.0)

    def test_missing_evidence_does_not_receive_points(self):
        result = calculate_signal_quality_score({}, {})
        self.assertEqual(result["score"], 0)
        self.assertTrue(all(value == 0 for value in result["components"].values()))

    def test_score_is_bounded_and_context_is_not_inferred(self):
        candidate = {
            "technical_confirmation": {
                "h1_confirmed": True,
                "trend_confirmed": True,
                "liquidity_metrics": {"spread_pct": -1, "active_h1_ratio": 5},
            },
            "trade_plan": {"quote_age_seconds": -10, "reward_risk": [9, 9, 9]},
            "market_context": {"reliable": True, "aligned": False},
        }
        result = calculate_signal_quality_score(candidate, {"analyst_support_count": 9})
        self.assertLessEqual(result["score"], 85)
        self.assertEqual(result["components"]["market_context_alignment"], 0)


if __name__ == "__main__":
    unittest.main()
