import unittest
from datetime import date, timedelta

from research.autonomous_agent.strategy_batch import build_hypothesis_signals, HYPOTHESES


class StrategyBatchTests(unittest.TestCase):
    def rows(self, closes):
        return [{"adjusted_close": float(value)} for value in closes]

    def test_batch_has_distinct_pre_registered_families(self):
        self.assertEqual(set(HYPOTHESES), {
            "trend_20", "trend_60", "breakout_20", "mean_reversion_20"
        })
        self.assertEqual(len({x["family"] for x in HYPOTHESES.values()}), 3)

    def test_signals_are_flat_until_lookback_is_available(self):
        signals = build_hypothesis_signals(self.rows([100 + i for i in range(80)]))
        for values in signals.values():
            self.assertTrue(all(value == 0 for value in values[:20]))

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


if __name__ == "__main__":
    unittest.main()
