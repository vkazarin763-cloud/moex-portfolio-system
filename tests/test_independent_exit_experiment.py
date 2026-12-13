import unittest
from datetime import datetime, timezone

from signal_hub.independent_exit_experiment import (
    _atr, _initial_variant, _process_bar, _commission, _summary,
    _history_window, _bars_after_entry,
)


class ExitExperimentTests(unittest.TestCase):
    def trade(self, side="LONG"):
        entry = 100.0
        return {
            "entry": entry, "direction": side, "instrument_type": "stock",
            "contract_multiplier": 1.0, "opening_commission": 0.0,
            "stop": 99.8 if side == "LONG" else 100.2,
            "targets": [101.5, 102.5, 104.0],
            "original_stop": 99.8 if side == "LONG" else 100.2,
            "original_targets": [101.5, 102.5, 104.0],
            "atr_h1_14": 0.5,
        }

    def test_h1_history_window_includes_pre_entry_atr_context(self):
        opened = datetime(2026, 12, 13, 10, 40, tzinfo=timezone.utc)
        now = datetime(2026, 12, 13, 10, 45, tzinfo=timezone.utc)
        start, end = _history_window(opened, now)
        self.assertLess(start, opened)
        self.assertLess(start, end)
        self.assertEqual(end, now)

    def test_only_post_entry_h1_bars_are_processed(self):
        opened = datetime(2026, 12, 13, 10, 40, tzinfo=timezone.utc)
        before = {"timestamp": datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc)}
        after = {"timestamp": datetime(2026, 12, 13, 11, 0, tzinfo=timezone.utc)}
        self.assertEqual(_bars_after_entry([before, after], opened), [after])

    def test_minimum_stop_expands_too_tight_stop_to_one_atr(self):
        trade = self.trade()
        variant = _initial_variant(trade, "atr_min_stop_runner")
        self.assertAlmostEqual(variant["risk_distance"], 0.5)
        self.assertAlmostEqual(variant["stop"], 99.5)

    def test_runner_takes_partial_profits_and_activates_trailing_stop(self):
        trade = self.trade()
        variant = _initial_variant(trade, "atr_min_stop_runner")
        bar1 = {
            "open": 100.0, "high": 101.0, "low": 100.2, "close": 100.9,
            "timestamp": datetime(2026, 12, 1, tzinfo=timezone.utc),
        }
        _process_bar(trade, variant, bar1, 0.5)
        self.assertAlmostEqual(variant["remaining"], 2 / 3)
        self.assertIn("TP1", variant["targets_filled"])
        bar2 = {
            "open": 101.5, "high": 103.0, "low": 101.2, "close": 102.8,
            "timestamp": datetime(2026, 12, 1, 1, tzinfo=timezone.utc),
        }
        _process_bar(trade, variant, bar2, 0.5)
        self.assertAlmostEqual(variant["remaining"], 1 / 3)
        self.assertTrue(variant["trail_active"])
        self.assertIn("TP2", variant["targets_filled"])

    def test_stop_wins_when_same_bar_hits_stop_and_target(self):
        trade = self.trade()
        variant = _initial_variant(trade, "atr_min_stop_runner")
        bar = {
            "open": 100.0, "high": 102.0, "low": 98.5, "close": 101.0,
            "timestamp": datetime(2026, 12, 1, tzinfo=timezone.utc),
        }
        _process_bar(trade, variant, bar, 0.5)
        self.assertEqual(variant["status"], "closed")
        self.assertEqual(variant["exit_reason"], "STOP")
        self.assertEqual(variant["remaining"], 0.0)
        self.assertEqual(variant["targets_filled"], [])

    def test_fees_follow_existing_finam_tariff(self):
        self.assertAlmostEqual(_commission(100, "stock", 1, True, "SHORT"), 0.28)
        self.assertAlmostEqual(_commission(100, "stock", 1, False, "LONG"), 0.28)
        self.assertAlmostEqual(_commission(1000, "future", 10, True, "SHORT"), 8.0)
        self.assertEqual(_commission(1000, "future", 10, False, "SHORT"), 0.0)

    def test_baseline_preserves_existing_stop_and_targets(self):
        trade = self.trade()
        variant = _initial_variant(trade, "baseline_tp3")
        self.assertEqual(variant["stop"], trade["stop"])
        self.assertEqual(variant["targets"], trade["targets"])

    def test_summary_separates_variants(self):
        trades = [{
            "baseline_tp3": {"status": "closed", "net_realized": -1.0,
                "risk_cash": 1.0, "exit_reason": "STOP", "targets_filled": []},
            "atr_min_stop_runner": {"status": "open"},
        }]
        summary = _summary(trades)
        self.assertEqual(summary["baseline_tp3"]["closed"], 1)
        self.assertEqual(summary["baseline_tp3"]["realized_net_pnl"], -1.0)
        self.assertEqual(summary["atr_min_stop_runner"]["open"], 1)


if __name__ == "__main__":
    unittest.main()
