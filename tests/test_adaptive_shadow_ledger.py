import unittest
from datetime import datetime, timezone

from research_agents.adaptive_shadow_ledger import _process_bar, _summary


def make_trade():
    return {
        "direction": "LONG", "instrument_type": "stock",
        "contract_multiplier": 1.0, "entry": 100.0, "stop": 90.0,
        "targets": [110.0, 120.0, 130.0], "remaining": 1.0,
        "gross_realized": 0.0, "opening_commission": 0.0,
        "closing_commission": 0.0, "net_realized_partial": 0.0,
        "status": "open", "targets_filled": [],
        "trail_active": False, "trail_stop": None,
    }


def bar(high, low, open_price=100.0, close=105.0):
    return {
        "timestamp": datetime(2026, 12, 14, 10, tzinfo=timezone.utc),
        "open": open_price, "high": high, "low": low, "close": close,
    }


class AdaptiveShadowLedgerTests(unittest.TestCase):
    def test_stop_has_priority_when_same_bar_crosses_stop_and_target(self):
        trade = make_trade()
        _process_bar(trade, bar(high=111.0, low=89.0), atr=2.0)
        self.assertEqual(trade["status"], "closed")
        self.assertEqual(trade["exit_reason"], "STOP")
        self.assertEqual(trade["remaining"], 0.0)

    def test_partial_targets_and_runner_activation(self):
        trade = make_trade()
        _process_bar(trade, bar(high=111.0, low=99.0), atr=2.0)
        self.assertAlmostEqual(trade["remaining"], 2.0 / 3.0)
        self.assertEqual(trade["targets_filled"], ["TP1"])
        _process_bar(trade, bar(high=121.0, low=105.0), atr=2.0)
        self.assertAlmostEqual(trade["remaining"], 1.0 / 3.0)
        self.assertEqual(trade["targets_filled"], ["TP1", "TP2"])
        self.assertTrue(trade["trail_active"])
        self.assertEqual(trade["trail_stop"], 117.0)

    def test_tp3_closes_remaining_quantity_and_summary_counts_net(self):
        trade = make_trade()
        _process_bar(trade, bar(high=111.0, low=99.0), atr=2.0)
        _process_bar(trade, bar(high=121.0, low=105.0), atr=2.0)
        _process_bar(trade, bar(high=131.0, low=118.0), atr=2.0)
        self.assertEqual(trade["status"], "closed")
        self.assertEqual(trade["exit_reason"], "TP3")
        self.assertEqual(trade["remaining"], 0.0)
        summary = _summary([trade])
        self.assertEqual(summary["closed"], 1)
        self.assertEqual(summary["wins"], 1)
        self.assertFalse(summary["real_orders_enabled"])


if __name__ == "__main__":
    unittest.main()
