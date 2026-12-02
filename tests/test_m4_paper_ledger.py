import tempfile
import unittest
from pathlib import Path

from scripts.m4_paper_ledger import (
    PaperLedgerError, load_state, new_state, rebalance, save_state,
)


class M4PaperLedgerTests(unittest.TestCase):
    def setUp(self):
        self.state = new_state(100_000, fee_bps=5, slippage_bps=5)

    def test_non_finite_inputs_are_rejected(self):
        with self.assertRaises(PaperLedgerError):
            new_state(float("nan"))
        with self.assertRaises(PaperLedgerError):
            rebalance(
                self.state, signal_date="2026-11-30", session_date="2026-12-01",
                target_weights={"AAA": float("nan")}, open_prices={"AAA": 100},
                lot_sizes={"AAA": 1},
            )

    def test_signal_fills_only_on_a_later_session_and_respects_lots(self):
        result = rebalance(
            self.state,
            signal_date="2026-11-30",
            session_date="2026-12-01",
            target_weights={"AAA": 0.5},
            open_prices={"AAA": 100},
            lot_sizes={"AAA": 10},
            close_prices={"AAA": 102},
        )
        self.assertEqual(result["holdings"]["AAA"] % 10, 0)
        self.assertGreater(result["holdings"]["AAA"], 0)
        self.assertEqual(result["last_mark"]["date"], "2026-12-01")
        self.assertFalse(result["execution_enabled"])

    def test_same_session_is_idempotent(self):
        args = dict(
            signal_date="2026-11-30", session_date="2026-12-01",
            target_weights={"AAA": 0.5}, open_prices={"AAA": 100},
            lot_sizes={"AAA": 1},
        )
        first = rebalance(self.state, **args)
        second = rebalance(first, **args)
        self.assertEqual(first, second)

    def test_same_signal_cannot_be_filled_twice(self):
        first = rebalance(
            self.state, signal_date="2026-11-30", session_date="2026-12-01",
            target_weights={"AAA": 0.5}, open_prices={"AAA": 100},
            lot_sizes={"AAA": 1},
        )
        second = rebalance(
            first, signal_date="2026-11-30", session_date="2026-12-02",
            target_weights={"AAA": 0.5}, open_prices={"AAA": 101},
            lot_sizes={"AAA": 1},
        )
        self.assertEqual(first["holdings"], second["holdings"])
        self.assertEqual(second["last_mark"]["date"], "2026-12-02")
        self.assertTrue(any(x["event"] == "signal_already_processed" for x in second["ledger"]))

    def test_signal_on_or_after_fill_date_is_rejected(self):
        with self.assertRaises(PaperLedgerError):
            rebalance(
                self.state, signal_date="2026-12-01", session_date="2026-12-01",
                target_weights={}, open_prices={}, lot_sizes={},
            )

    def test_out_of_order_session_and_stale_new_signal_are_rejected(self):
        first = rebalance(
            self.state, signal_date="2026-11-30", session_date="2026-12-02",
            target_weights={"AAA": 0.2}, open_prices={"AAA": 100},
            lot_sizes={"AAA": 1},
        )
        with self.assertRaises(PaperLedgerError):
            rebalance(
                first, signal_date="2026-11-30", session_date="2026-12-01",
                target_weights={}, open_prices={"AAA": 100}, lot_sizes={"AAA": 1},
            )
        with self.assertRaises(PaperLedgerError):
            rebalance(
                first, signal_date="2026-11-30", session_date="2026-12-03",
                target_weights={}, open_prices={"AAA": 100}, lot_sizes={"AAA": 1},
            )

    def test_short_weights_are_rejected(self):
        with self.assertRaises(PaperLedgerError):
            rebalance(
                self.state, signal_date="2026-11-30", session_date="2026-12-01",
                target_weights={"AAA": -0.2}, open_prices={"AAA": 100},
                lot_sizes={"AAA": 1},
            )

    def test_cash_never_goes_negative_when_buys_are_too_large(self):
        # Gross exposure above 100% is rejected before any fill is attempted.
        with self.assertRaises(PaperLedgerError):
            rebalance(
                self.state, signal_date="2026-11-30", session_date="2026-12-01",
                target_weights={"AAA": 0.7, "BBB": 0.7},
                open_prices={"AAA": 100, "BBB": 100},
                lot_sizes={"AAA": 10, "BBB": 10},
            )
        # A valid 100% target remains affordable after fee and slippage.
        valid = rebalance(
            self.state, signal_date="2026-11-30", session_date="2026-12-01",
            target_weights={"AAA": 1.0}, open_prices={"AAA": 100},
            lot_sizes={"AAA": 10},
        )
        self.assertGreaterEqual(valid["cash"], 0)

    def test_costs_are_charged_on_buys_and_sells(self):
        first = rebalance(
            self.state, signal_date="2026-11-30", session_date="2026-12-01",
            target_weights={"AAA": 0.5}, open_prices={"AAA": 100},
            lot_sizes={"AAA": 1},
        )
        self.assertLess(first["cash"] + first["holdings"]["AAA"] * 100, 100_000)
        second = rebalance(
            first, signal_date="2026-12-01", session_date="2026-12-02",
            target_weights={}, open_prices={"AAA": 110},
            lot_sizes={"AAA": 1},
        )
        self.assertEqual(second["holdings"], {})
        self.assertGreater(second["cash"], first["cash"])

    def test_state_round_trips_atomically(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state" / "paper.json"
            save_state(path, self.state)
            loaded = load_state(path)
            self.assertEqual(loaded, self.state)
            self.assertFalse(path.with_name(path.name + ".tmp").exists())


if __name__ == "__main__":
    unittest.main()
