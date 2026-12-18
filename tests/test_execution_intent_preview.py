from __future__ import annotations

import unittest
from datetime import datetime, timezone

from signal_hub.execution_intent_preview import prepare_execution_intent_preview


NOW = datetime(2026, 12, 6, 8, 0, tzinfo=timezone.utc)
BASE = {
    "signal_id": "sig-001",
    "instrument": "SBER@MISX",
    "instrument_type": "stock",
    "direction": "LONG",
    "order_type": "limit",
    "quantity_lots": 2,
    "signal_price": "278.50",
    "limit_price": "278.40",
    "stop_loss": "270.00",
    "take_profit": "295.00",
    "time_in_force": "day",
    "published_at": "2026-12-06T07:30:00Z",
}


class ExecutionIntentPreviewTests(unittest.TestCase):
    def test_long_maps_to_buy_and_is_preview_only(self):
        result = prepare_execution_intent_preview(BASE, now=NOW)
        self.assertEqual(result.side, "buy")
        self.assertEqual(result.status, "preview_only")
        self.assertFalse(result.broker_submission_implemented)
        self.assertEqual(result.quantity_lots, 2)

    def test_short_maps_to_sell_and_reverses_levels(self):
        signal = {
            **BASE, "direction": "SHORT", "signal_price": "100",
            "limit_price": "99", "stop_loss": "105", "take_profit": "90",
            "instrument": "Si-3.27@FORTS", "instrument_type": "future",
        }
        self.assertEqual(prepare_execution_intent_preview(signal, now=NOW).side, "sell")

    def test_market_order_does_not_accept_limit_price(self):
        with self.assertRaisesRegex(ValueError, "limit_price must be omitted"):
            prepare_execution_intent_preview({**BASE, "order_type": "market"}, now=NOW)

    def test_rejects_fractional_quantity_and_unqualified_symbol(self):
        with self.assertRaisesRegex(ValueError, "whole number"):
            prepare_execution_intent_preview({**BASE, "quantity_lots": 1.5}, now=NOW)
        with self.assertRaisesRegex(ValueError, "qualified exchange symbol"):
            prepare_execution_intent_preview({**BASE, "instrument": "SBER"}, now=NOW)

    def test_rejects_stale_signal_and_wrong_side_stop(self):
        with self.assertRaisesRegex(ValueError, "freshness window"):
            prepare_execution_intent_preview({**BASE, "published_at": "2020-01-01T00:00:00Z"}, now=NOW)
        with self.assertRaisesRegex(ValueError, "wrong side"):
            prepare_execution_intent_preview({**BASE, "stop_loss": "280"}, now=NOW)

    def test_requires_utc_timestamp(self):
        with self.assertRaisesRegex(ValueError, "UTC timestamp"):
            prepare_execution_intent_preview({**BASE, "published_at": "2026-12-06T07:30:00+03:00"}, now=NOW)


if __name__ == "__main__":
    unittest.main()
