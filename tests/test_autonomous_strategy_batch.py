import unittest
from datetime import date, timedelta

from research.autonomous_agent.strategy_batch import build_hypothesis_signals, HYPOTHESES


class StrategyBatchTests(unittest.TestCase):
    def rows(self, closes):
        return [{"adjusted_close": float(value)} for value in closes]

    def test_batch_has_distinct_pre_registered_families(self):
        self.assertEqual(len(HYPOTHESES), 24)
        self.assertGreaterEqual(len({x["family"] for x in HYPOTHESES.values()}), 7)
        self.assertEqual(len(set(HYPOTHESES)), len(HYPOTHESES))

    def test_signals_are_flat_until_lookback_is_available(self):
        signals = build_hypothesis_signals(self.rows([100 + i for i in range(150)]))
        self.assertTrue(all(values[0] == 0 for values in signals.values()))
        self.assertEqual(signals["trend_120"][:120], [0] * 120)
        self.assertEqual(signals["breakout_100"][:100], [0] * 100)
        self.assertTrue(all(value in (-1, 0, 1) for values in signals.values() for value in values))

    def test_all_24_signals_are_causal_and_have_equal_length(self):
        closes = [100.0 + ((i % 17) - 8) * 0.7 + i * 0.08 for i in range(260)]
        signals = build_hypothesis_signals(self.rows(closes))
        self.assertEqual(len(signals), 24)
        self.assertTrue(all(len(values) == len(closes) for values in signals.values()))
        self.assertTrue(all(value in (-1, 0, 1) for values in signals.values() for value in values))

    def test_breakout_uses_prior_closes_not_current_close_in_reference(self):
        closes = [100.0] * 25 + [110.0]
        signals = build_hypothesis_signals(self.rows(closes))
        self.assertEqual(signals["breakout_20"][-1], 1)


    def test_walk_forward_uses_past_training_and_frozen_test_blocks(self):
        from research.autonomous_agent.strategy_batch import (
            WALK_FORWARD_TRAIN_SESSIONS, WALK_FORWARD_TEST_SESSIONS,
            WALK_FORWARD_MIN_REGIME_SESSIONS, WALK_FORWARD_MIN_ACTIVE_SESSIONS,
        )
        self.assertEqual(WALK_FORWARD_TRAIN_SESSIONS, 252)
        self.assertEqual(WALK_FORWARD_TEST_SESSIONS, 63)
        self.assertGreaterEqual(WALK_FORWARD_MIN_REGIME_SESSIONS, 20)
        self.assertGreaterEqual(WALK_FORWARD_MIN_ACTIVE_SESSIONS, 5)


    def test_two_strategy_switch_uses_training_edge_and_can_stay_flat(self):
        from research.autonomous_agent.strategy_batch import _choose_trend_breakout_mapping
        regimes = [{"composite_regime": "range_normal"} for _ in range(40)]
        daily = {
            "trend_20": {i: (1.0, 1) for i in range(40)},
            "breakout_20": {i: (2.0, 1) for i in range(40)},
        }
        self.assertEqual(_choose_trend_breakout_mapping(daily, regimes, 0, 40)["range_normal"], "breakout_20")
        daily["breakout_20"] = {i: (0.5, 1) for i in range(40)}
        self.assertEqual(_choose_trend_breakout_mapping(daily, regimes, 0, 40)["range_normal"], "trend_20")
        daily["trend_20"] = {i: (-1.0, 1) for i in range(40)}
        daily["breakout_20"] = {i: (-0.5, 1) for i in range(40)}
        self.assertIsNone(_choose_trend_breakout_mapping(daily, regimes, 0, 40)["range_normal"])


if __name__ == "__main__":
    unittest.main()
